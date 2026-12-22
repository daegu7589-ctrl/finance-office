import contextlib, csv, hashlib, io, json, os, random, tempfile, unittest
from datetime import date, datetime, timedelta, timezone
from unittest import mock

from finance.engine import __main__ as cli
from finance.engine import allocate, backtest, data, paper, research, trade, views
from finance.safety import ledger, risk_clamp

IPS = json.load(open(os.path.join(os.path.dirname(__file__), "..", "ips", "ips_v1.json"), encoding="utf-8"))
SYMS = list(IPS["universe"])


def raw(weeks=140, seed=1, drift=0.001, vol=0.012, end_partial=False, extra=()):
    """가짜 주간 시세. 금요일 날짜, 분기마다 분배금."""
    rng, out = random.Random(seed), {}
    days = [(date(2020, 1, 3) + timedelta(weeks=i)).isoformat() for i in range(weeks)]
    if end_partial:
        days[-1] = (date.fromisoformat(days[-2]) + timedelta(days=3)).isoformat()
    for s in SYMS + list(extra):
        v = 0.0002 if s == "BIL" else vol
        px, rows, adj = 100.0, [], 1.0
        for i, d in enumerate(days):
            o = px * (1 + rng.gauss(0, v / 4))
            div = 0.5 if i % 13 == 5 else 0.0
            c = o * (1 + drift + rng.gauss(0, v)) - div
            rows.append([d, o, c, div]); px = c
        f = 1.0
        for i in range(len(rows) - 1, -1, -1):
            rows[i].append(rows[i][2] * f)
            if i:
                f *= 1 - rows[i][3] / rows[i - 1][2]
        out[s] = [{"timestamp": r[0], "open": r[1], "close": r[2], "adjusted close": r[4], "volume": 5e7,
                   "dividend amount": r[3]} for r in rows]
    return out


def after(p, days=1):
    """자료 기준일 다음 날(토요일)."""
    d = p.dates[-1] if p.dates else "2022-01-01"
    return datetime.fromisoformat(d).replace(tzinfo=timezone.utc) + timedelta(days=days)


class TestClampFixes(unittest.TestCase):
    L = risk_clamp.Limits(stop_drawdown=.12, halve_drawdown=.08)
    META = {"SPY": {"role": "core", "group": "equity"}}

    def test_wrong_sign_or_unit_is_refused(self):
        for bad in (-0.13, 12, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                risk_clamp.apply({"SPY": .3, "CASH": .7}, self.META, self.L, drawdown=bad)
            with self.assertRaises(ValueError):
                risk_clamp.governor(None, self.L, drawdown=bad)

    def test_missing_lookthrough_is_loud(self):
        r = risk_clamp.apply({"SPY": .3, "CASH": .7}, self.META, self.L)
        self.assertTrue(any("투시" in a for a in r["alerts"]))
        with self.assertRaises(ValueError):
            risk_clamp.apply({"SPY": .3, "CASH": .7}, self.META, self.L, require_lookthrough=True)
        ok = risk_clamp.apply({"SPY": .3, "CASH": .7}, self.META, self.L, lookthrough={"SPY": {"AAPL": .08}})
        self.assertFalse(any("투시" in a for a in ok["alerts"]))


class TestData(unittest.TestCase):
    def test_partial_week_is_not_used_for_decisions(self):
        p = data.build(raw(end_partial=True))
        self.assertEqual(len(p.dates), 139)
        self.assertNotIn(p.pending["date"], p.dates)

    def test_bad_data_blocks(self):
        for kind in ("zero", "dup", "gap", "blank"):
            r = raw()
            if kind == "zero": r["SPY"][50]["close"] = 0
            if kind == "blank": r["SPY"][50]["open"] = ""
            if kind == "dup": r["SPY"].insert(50, dict(r["SPY"][50]))
            if kind == "gap": r["SPY"].pop(50)
            self.assertEqual(data.build(r).checks["verdict"], "BLOCKING", kind)

    def test_big_moves_are_flagged(self):
        r = raw(); r["EWY"][60]["dividend amount"] = 20
        p = data.build(r)
        self.assertEqual(p.checks["verdict"], "FLAGS")
        self.assertTrue(any(f["scope"] == "EWY" for f in p.checks["flags"]))

    def test_open_is_on_the_adjusted_scale(self):
        p = data.build(raw())
        for s in SYMS:
            for i in range(1, len(p.dates)):
                self.assertLess(abs(p.open[s][i] / p.close[s][i - 1] - 1), 0.03)


    def test_friday_holiday_week_is_complete_once_downloaded_on_saturday(self):
        self.assertTrue(data.week_done("2026-12-24", "2026-12-26"))
        self.assertFalse(data.week_done("2026-12-24", "2026-12-25"))
        self.assertFalse(data.week_done("2026-12-21", "2026-12-22"))
        self.assertTrue(data.week_done("2026-12-18", "2026-12-22"))


class TestDecide(unittest.TestCase):
    def setUp(self):
        self.p = data.build(raw())

    def test_future_data_does_not_change_the_decision(self):
        t = 100
        q = data.build(raw())
        for s in SYMS:
            for m in (q.close, q.open, q.raw_close):
                m[s][t + 1:] = [x * 5 for x in m[s][t + 1:]]
        for mp in IPS["models"]:
            a = allocate.decide(self.p, t, IPS, mp, allocate.new_state(), 1.0, rebalance=True)
            b = allocate.decide(q, t, IPS, mp, allocate.new_state(), 1.0, rebalance=True)
            self.assertEqual(a, b)

    def test_weights_always_sum_to_one_within_caps(self):
        for mp, m in IPS["models"].items():
            for t in range(60, 139, 7):
                w = allocate.decide(self.p, t, IPS, mp, allocate.new_state(), 1.0, rebalance=True)["target"]
                self.assertAlmostEqual(sum(w.values()), 1.0, 8)
                for s, x in w.items():
                    if s != "BIL":
                        self.assertLessEqual(x, (m["limits"]["max_core_item"] if s in m["core"] else .10) + 1e-9)

    def test_satellite_needs_both_signals(self):
        f = {s: {"momentum_excess": .1, "trend_gap": .1} for s in SYMS}
        f["GLD"]["trend_gap"] = -.01; f["VNQ"]["momentum_excess"] = -.01
        w, why = allocate.select(IPS, "growth", f)
        self.assertNotIn("GLD", w); self.assertNotIn("VNQ", w); self.assertIn("EEM", w)

    def test_stop_line_goes_to_cash_and_needs_approval(self):
        st = dict(allocate.new_state(), peak=1.0)
        d = allocate.decide(self.p, 100, IPS, "income", st, 0.87, rebalance=False)
        self.assertEqual(d["target"], {"BIL": 1.0}); self.assertTrue(d["trade"])
        d2 = allocate.decide(self.p, 101, IPS, "income", d["state"], 2.0, rebalance=True)
        self.assertEqual(d2["target"], {"BIL": 1.0})
        with self.assertRaises(ValueError):
            allocate.resume(d["state"], .87, " ")
        d3 = allocate.decide(self.p, 101, IPS, "income", allocate.resume(d["state"], .87, "ref"), .87, rebalance=True)
        self.assertLess(1 - d3["target"]["BIL"], 0.3)


class TestTrade(unittest.TestCase):
    PX = {"SPY": 100.0, "AGG": 50.0}
    KW = dict(adv={"SPY": 1e9, "AGG": 1e9}, max_adv_share=.01, allowed=SYMS, cost=.003)

    def order(self, **k):
        return dict({"id": "x", "symbol": "SPY", "side": "buy", "qty": 1, "ref_price": 100.0}, **k)

    def test_blocks(self):
        bad = [([self.order(symbol="TSLA")], {}), ([self.order(qty=1e6)], {}), ([self.order(side="sell")], {}),
               ([self.order(qty=11)], {}), ([self.order(), self.order()], {}), ([self.order(qty=-1)], {}),
               ([self.order()], {"halted": True}), ([self.order()], {"mode": "live"}),
               ([self.order()], {"seen_ids": {"x"}}), ([self.order()], {"checks_verdict": "BLOCKING"})]
        for orders, extra in bad:
            with self.assertRaises(trade.OrderBlocked, msg=str((orders, extra))):
                trade.pre_trade(orders, {}, 1000.0, **dict(self.KW, **extra))
        trade.pre_trade([self.order()], {}, 1000.0, **self.KW)
        big = [self.order(side="sell", qty=1e6)]
        with self.assertRaises(trade.OrderBlocked):
            trade.pre_trade(big, {"SPY": 1e6}, 0.0, **self.KW)
        trade.pre_trade(big, {"SPY": 1e6}, 0.0, stop_sale=True, **self.KW)

    def test_never_borrows_when_open_gaps_up(self):
        o = trade.plan({}, 1000.0, {"SPY": .5, "AGG": .5}, self.PX, band=.01, cost=.003, whole=False, key="k")
        b = trade.PaperBroker(1000.0)
        b.execute(o, {"SPY": 110.0, "AGG": 55.0})
        self.assertGreaterEqual(b.cash, -1e-9)

    def test_fee_accounting(self):
        b = trade.PaperBroker(1000.0, cost=.003)
        b.execute([self.order(qty=5)], self.PX)
        self.assertAlmostEqual(b.cash, 1000 - 500 - 1.5)
        b.execute([self.order(side="sell", qty=5)], self.PX)
        self.assertAlmostEqual(b.cash, 1000 - 3.0); self.assertEqual(b.positions, {})


class TestPaper(unittest.TestCase):
    def cycle(self, root, p, **k):
        k.setdefault("now", after(p))
        return paper.cycle(root, p, k.pop("ips", IPS), k.pop("mp", "growth"), cash=1e6, data_ref="t", **k)

    def test_weekly_cycles_match_the_backtest(self):
        """운용 경로(장부·주수·실제 가격·분배금)를 60주 돌린 평가액이 백테스트와 맞는지 본다."""
        p = data.build(raw(end_partial=False))
        with tempfile.TemporaryDirectory() as r:
            for t in range(75, 136):
                res = self.cycle(r, paper.panel_until(p, p.dates[t]))
                self.assertIn(res["status"], ("done",))
            navs = paper.Account(ledger.Ledger(r).replay()).navs
        bt = backtest.run(paper.panel_until(p, p.dates[135]), IPS, "growth", start=75)
        self.assertEqual([d for d, _ in navs], bt["dates"])
        for (d, n), m in zip(navs, bt["navs"]):
            self.assertLess(abs(n / 1e6 / m - 1), 0.004, d)

    def test_repeat_run_changes_nothing(self):
        p = data.build(raw(end_partial=True))
        with tempfile.TemporaryDirectory() as r:
            self.cycle(r, p); n = len(ledger.Ledger(r).replay())
            self.assertEqual(self.cycle(r, p)["status"], "already_decided")
            self.assertEqual(len(ledger.Ledger(r).replay()), n)

    def test_late_registration_is_marked(self):
        p = data.build(raw(end_partial=True))
        with tempfile.TemporaryDirectory() as r:
            self.cycle(r, p, now=after(p, 4))
            f = [x["payload"] for x in ledger.Ledger(r).replay() if x["kind"] == "fills"]
            self.assertTrue(f[0]["backdated"])
            self.assertIsNone(paper.status(r, p)["live_record_since"])

    def test_tampered_broker_halts(self):
        p = data.build(raw(end_partial=True))
        with tempfile.TemporaryDirectory() as r:
            self.cycle(r, p)
            b = paper._load(r); b["positions"]["SPY"] += 1
            paper._save(os.path.join(r, "broker.json"), b)
            with self.assertRaises(ledger.Halted):
                self.cycle(r, data.build(raw(end_partial=False)))
            self.assertTrue(ledger.Ledger(r).is_halted())
            with self.assertRaises(ledger.Halted):
                self.cycle(r, p)

    def test_blocking_data_and_live_mode_never_trade(self):
        bad = raw(); bad["SPY"].pop(50)
        with tempfile.TemporaryDirectory() as r:
            with self.assertRaises(trade.OrderBlocked):
                self.cycle(r, data.build(bad))
            self.assertTrue(ledger.Ledger(r).is_halted())
        with tempfile.TemporaryDirectory() as r:
            with self.assertRaises(trade.OrderBlocked):
                self.cycle(r, data.build(raw()), mode="live")

    def test_crash_sells_everything_then_waits_for_approval(self):
        p = data.build(raw(weeks=140))
        with tempfile.TemporaryDirectory() as r:
            self.cycle(r, paper.panel_until(p, p.dates[100]))
            q = data.build(raw(weeks=140))
            for s in SYMS:
                if s != "BIL":
                    for m in (q.close, q.open, q.raw_close, q.raw_open):
                        m[s][102:] = [x * .6 for x in m[s][102:]]
            for t in (101, 102):
                self.cycle(r, paper.panel_until(q, q.dates[t]))
            self.assertEqual(self.cycle(r, paper.panel_until(q, q.dates[103]))["status"], "halted")
            acc = paper.Account(ledger.Ledger(r).replay())
            self.assertEqual(set(acc.positions), {"BIL"})
            with self.assertRaises(ledger.LedgerError):
                paper.resume(r, "", paper.panel_until(q, q.dates[103]), after(paper.panel_until(q, q.dates[103])))
            with self.assertRaises(trade.OrderBlocked):   # 오래된 자료로 재개
                paper.resume(r, "approval-1", paper.panel_until(q, q.dates[90]), after(q))
            self.assertTrue(ledger.Ledger(r).is_halted())
            paper.resume(r, "approval-1", paper.panel_until(q, q.dates[103]), after(paper.panel_until(q, q.dates[103])))
            self.assertEqual(self.cycle(r, paper.panel_until(q, q.dates[104]))["status"], "done")


    def crashed(self):
        """앞 회차 뒤 시장이 40% 떨어진 자료."""
        p, q = data.build(raw(weeks=140)), data.build(raw(weeks=140))
        for s in SYMS:
            if s != "BIL":
                for m in (q.close, q.open, q.raw_close, q.raw_open):
                    m[s][102:] = [x * .6 for x in m[s][102:]]
        return p, q

    def test_stop_sale_survives_a_crash_while_recording(self):
        p, q = self.crashed()
        with tempfile.TemporaryDirectory() as r:
            self.cycle(r, paper.panel_until(p, p.dates[100]))
            self.cycle(r, paper.panel_until(q, q.dates[101]))
            real = ledger.Ledger.append

            def dies(led, kind, payload):
                if kind == "decision":
                    raise KeyboardInterrupt
                return real(led, kind, payload)
            with mock.patch.object(ledger.Ledger, "append", dies), self.assertRaises(KeyboardInterrupt):
                self.cycle(r, paper.panel_until(q, q.dates[102]))
            self.assertEqual(self.cycle(r, paper.panel_until(q, q.dates[102]))["status"], "done")
            self.assertEqual(self.cycle(r, paper.panel_until(q, q.dates[103]))["status"], "halted")
            self.assertEqual(set(paper.Account(ledger.Ledger(r).replay()).positions), {"BIL"})

    def test_policy_change_needs_approval(self):
        p, loose = data.build(raw()), json.loads(json.dumps(IPS))
        loose["models"]["growth"]["limits"]["stop_drawdown"] = .99
        with tempfile.TemporaryDirectory() as r:
            self.cycle(r, paper.panel_until(p, p.dates[100]))
            with self.assertRaises(trade.OrderBlocked):
                self.cycle(r, paper.panel_until(p, p.dates[101]), ips=loose)
            self.assertEqual(self.cycle(r, paper.panel_until(p, p.dates[101]), ips=loose, ips_approval="a")["status"], "done")

    def test_stale_data_is_refused(self):
        p = data.build(raw())
        with tempfile.TemporaryDirectory() as r, self.assertRaises(trade.OrderBlocked):
            self.cycle(r, p, now=after(p, 11))

    def test_missing_switch_file_means_halted(self):
        p = data.build(raw())
        with tempfile.TemporaryDirectory() as r:
            self.cycle(r, p)
            os.remove(os.path.join(r, "control.json"))
            with self.assertRaises(ledger.Halted):
                self.cycle(r, p)


    def test_broker_and_ledger_can_be_repaired_after_a_crash(self):
        p = data.build(raw(end_partial=True))
        with tempfile.TemporaryDirectory() as r:
            real = ledger.Ledger.append

            def dies(led, kind, payload):
                if kind == "fills":
                    raise KeyboardInterrupt
                return real(led, kind, payload)
            with mock.patch.object(ledger.Ledger, "append", dies), self.assertRaises(KeyboardInterrupt):
                self.cycle(r, p)
            with self.assertRaises(ledger.Halted):
                self.cycle(r, p)
            paper.resume(r, "a", p, after(p))
            self.cycle(r, p)
            fills = [x for x in ledger.Ledger(r).replay() if x["kind"] == "fills"]
            self.assertEqual(len(fills), 1)
            self.assertAlmostEqual(paper._load(r)["cash"], fills[0]["payload"]["cash"])

    def test_missing_last_record_is_noticed(self):
        p = data.build(raw(end_partial=True))
        with tempfile.TemporaryDirectory() as r:
            self.cycle(r, p)
            d = os.path.join(r, "records")
            os.remove(os.path.join(d, sorted(os.listdir(d))[-1]))
            with self.assertRaises(ledger.LedgerError):
                self.cycle(r, p)

    def test_split_in_the_fill_week_is_not_traded(self):
        p = data.build(raw(end_partial=True))
        p.pending["open"]["SPY"] /= 2
        with tempfile.TemporaryDirectory() as r:
            with self.assertRaises(ValueError):
                self.cycle(r, p)
            self.assertEqual(paper._load(r)["positions"], {})

    def test_future_dated_prices_are_refused(self):
        p = data.build(raw())
        with tempfile.TemporaryDirectory() as r, self.assertRaises(trade.OrderBlocked):
            self.cycle(r, p, now=after(p, -7))

    def test_every_product_has_a_lookthrough_row_or_fits_the_cap(self):
        """표에 없는 상품은 종목 하나로 보여 10%로 깎인다. 백테스트와 다른 비중이 나오지 않는지 본다."""
        base = os.path.join(os.path.dirname(__file__), "..", "ips")
        with open(os.path.join(base, "lookthrough_20261218.json"), encoding="utf-8") as f:
            table = json.load(f)["table"]
        for ips in [IPS] + TestSecondEdition.V2:
            p = data.build(raw(extra=[s for s in ips["universe"] if s not in SYMS]))
            for mp in ips["models"]:
                a, b = [allocate.decide(p, 100, ips, mp, allocate.new_state(), 1.0, rebalance=True, lookthrough=t)["target"]
                        for t in (None, table)]
                self.assertEqual(a, b, (ips["version"], mp))


class TestCommand(unittest.TestCase):
    def folder(self, root):
        """이번 주 날짜로 끝나는 시세 폴더를 만든다."""
        rows, today = raw(weeks=80), datetime.now(timezone.utc).date()
        friday = today - timedelta(days=(today.weekday() - 4) % 7 or 7)
        files = {}
        for s, rs in rows.items():
            for i, x in enumerate(rs):
                x["timestamp"] = (friday - timedelta(weeks=79 - i)).isoformat()
            with open(os.path.join(root, s + ".csv"), "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, rs[0].keys()); w.writeheader(); w.writerows(rs)
            with open(os.path.join(root, s + ".csv"), "rb") as f:
                files[s] = {"sha256": hashlib.sha256(f.read()).hexdigest()}
        self.manifest(root, {"retrieved": today.isoformat() + " 23:00", "files": files})
        return files

    def manifest(self, root, m):
        with open(os.path.join(root, "manifest.json"), "w", encoding="utf-8") as f:
            json.dump(m, f)

    def run_cmd(self, *a):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main(list(a))
        return code, json.loads(out.getvalue())

    def test_one_halted_mp_does_not_stop_the_other(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as r:
            self.folder(d)
            ledger.Ledger(os.path.join(r, "income")).halt("test")
            code, res = self.run_cmd("paper", "--data", d, "--root", r)
            self.assertEqual(code, 1)
            self.assertEqual(res["income"]["status"], "error")
            self.assertEqual(res["growth"]["status"], "done")

    def test_changed_or_unlisted_file_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            files = self.folder(d)
            with open(os.path.join(d, "SPY.csv"), "a", encoding="utf-8") as f:
                f.write("\n")
            with self.assertRaises(ValueError):
                data.load(d, SYMS)
            del files["SPY"]
            self.manifest(d, {"retrieved": "2026-12-22", "files": files})
            with self.assertRaises(ValueError):
                data.load(d, SYMS)


class TestViews(unittest.TestCase):
    def setUp(self):
        self.p = data.build(raw())
        self.v = {"id": "V1", "statement": "s", "p": .6, "made": self.p.dates[100], "start": self.p.dates[100],
                  "due": self.p.dates[113], "rule": {"type": "excess", "long": "SPY", "short": "BIL"}, "reason": "r",
                  "withdraw_if": "w", "sources": [{"url": "https://e.com", "published": "2020-01-01", "fact": "f"}]}

    def test_bad_views_are_refused(self):
        for k, x in (("p", 1.0), ("p", 60), ("sources", []), ("withdraw_if", ""), ("due", "2019-01-01"),
                     ("rule", {"type": "opinion"}),
                     ("sources", [{"url": "https://e.com", "published": "2099-01-01", "fact": "f"}])):
            with self.assertRaises(ValueError, msg=str((k, x))):
                views.validate(dict(self.v, **{k: x}), SYMS, self.v["start"])

    def test_scoring_waits_until_due(self):
        self.assertIsNone(views.resolve(self.v, paper.panel_until(self.p, self.p.dates[112]))["outcome"])
        self.assertIn(views.resolve(self.v, self.p)["outcome"], (0, 1))

    def test_views_cannot_be_rewritten_and_have_no_weight(self):
        old = paper.panel_until(self.p, self.v["start"])
        now = after(old)
        with tempfile.TemporaryDirectory() as r:
            self.assertEqual(paper.log_views(r, [self.v], old, SYMS, now), 1)
            self.assertEqual(paper.log_views(r, [self.v], old, SYMS, now), 0)
            with self.assertRaises(ValueError):
                paper.log_views(r, [dict(self.v, p=.9)], old, SYMS, now)
            with self.assertRaises(ValueError):   # 지난 날짜로 쓴 의견
                paper.log_views(r, [dict(self.v, id="V2")], self.p, SYMS, after(self.p))
            self.assertEqual(paper.score_views(r, self.p)["weight"], 0.0)


class TestStatistics(unittest.TestCase):
    def test_more_trials_raise_the_bar(self):
        rng = random.Random(3); nav = [1.0]
        for _ in range(500): nav.append(nav[-1] * (1 + rng.gauss(.001, .01)))
        cash = [0.0] * 500
        one = backtest.deflated_sharpe(nav, cash, [.1])["probability"]
        many = backtest.deflated_sharpe(nav, cash, [.02, .05, .1, .12, -.03])["probability"]
        self.assertGreater(one, many)

    def test_drawdown(self):
        self.assertAlmostEqual(backtest.max_drawdown([1, 2, 1, 3]), .5)


class TestSecondEdition(unittest.TestCase):
    V2 = [json.load(open(os.path.join(os.path.dirname(__file__), "..", "ips", f"ips_{t}.json"), encoding="utf-8"))
          for t in ("v2a", "v2b")]

    def test_empty_slots_go_back_to_the_backbone(self):
        for ips in self.V2:
            for mp, m in ips["models"].items():
                f = {s: {"momentum_excess": -.1, "trend_gap": .1} for s in ips["universe"]}
                w, _ = allocate.select(ips, mp, f)
                self.assertEqual({s: x for s, x in w.items() if x > 1e-9 and s != "BIL"}, m["core"])
                f.update({s: {"momentum_excess": .1, "trend_gap": .1} for s in m["satellite_candidates"]})
                w, why = allocate.select(ips, mp, f)
                self.assertAlmostEqual(sum(w.values()), 1.0)
                risky = sum(x for s, x in w.items() if s != "BIL")
                self.assertAlmostEqual(risky, sum(m["core"].values()))   # 위성이 들어와도 위험 자산 몫은 그대로
                self.assertEqual(sum(y["weight"] > 0 for y in why if y["role"] == "satellite"), m["satellite_slots"])

    def test_satellite_must_beat_the_backbone(self):
        ips = self.V2[1]
        f = {s: {"momentum_excess": .10, "trend_gap": .1} for s in ips["universe"]}
        f["GLD"] = {"momentum_excess": .11, "trend_gap": .1}
        w, _ = allocate.select(ips, "growth", f)
        self.assertIn("GLD", w)
        self.assertNotIn("EFA", w)

    def test_stand_in_prices_cannot_trade(self):
        p = data.build(raw())
        p.checks["proxies"] = {"VTI": "SPY"}
        with tempfile.TemporaryDirectory() as r, self.assertRaises(trade.OrderBlocked):
            paper.cycle(r, p, IPS, "growth", cash=1e6, data_ref="t", now=after(p))


if __name__ == "__main__":
    unittest.main()
