import copy, json, os, tempfile, unittest
from datetime import date, datetime, timedelta, timezone
from unittest import mock

from finance.engine import data, disclosure, overlay, prices, trial
from finance.engine.trade import OrderBlocked
from finance.safety import ledger

RULES = json.load(open(trial.RULES, encoding="utf-8"))
O, D = RULES["overlay"], RULES["disclosure"]


def bars(n, move=None, first="2027-01-01"):
    """move(i, s) = i번째 주 수익률. 시가는 앞 종가와 같다."""
    px, out = {s: 100.0 for s in O["symbols"]}, []
    for i in range(n + 1):
        d = (date.fromisoformat(first) + timedelta(weeks=i)).isoformat()
        o = dict(px)
        if i:
            px = {s: v * (1 + (move(i, s) if move else 0.0)) for s, v in px.items()}
        out.append({"date": d, "open": o, "close": dict(px), "dividend": {s: 0.0 for s in px}})
    return out


def panel(weeks=6, end="2027-01-08", split=False):
    raw = {}
    for s in O["symbols"]:
        rows = []
        for i in range(weeks):
            d = (date.fromisoformat(end) - timedelta(weeks=weeks - 1 - i)).isoformat()
            c = 50.0 if split and s == "SPY" and i == weeks - 1 else 100.0
            rows.append({"timestamp": d, "open": c, "close": c, "adjusted close": 100.0, "volume": 1e6, "dividend amount": 0})
        raw[s] = rows
    p = data.build(raw)
    p.checks["proxies"] = {}
    return p


SAT = datetime(2027, 1, 9, 3, tzinfo=timezone.utc)


class TestOverlay(unittest.TestCase):
    def test_exposure_is_sixty_forty_plus_twenty(self):
        w = O["arms"]["overlay"]
        self.assertAlmostEqual(w["SPY"] + w["VTI"] + w["RSST"], .6)
        self.assertAlmostEqual(w["AGG"] + w["BND"] + w["RSBT"], .4)
        self.assertAlmostEqual(w["RSST"] + w["RSBT"], .2)
        for arm in O["arms"].values():
            self.assertAlmostEqual(sum(arm.values()), 1.0)
            self.assertLessEqual(max(arm.values()), .30)

    def test_buys_at_next_open_and_pays_cost_once(self):
        v = overlay.simulate(bars(5), O, "bench")
        self.assertAlmostEqual(v[1], 100 * (1 - O["cost_per_side"]))
        self.assertAlmostEqual(v[5], v[1])

    def test_dividends_count(self):
        b = bars(2)
        b[2]["dividend"] = {s: 1.0 for s in O["symbols"]}
        v = overlay.simulate(b, O, "bench")
        self.assertAlmostEqual(v[2] / v[1], 1.01)

    def test_rebalances_only_after_quarter_end(self):
        up = lambda i, s: .01 if s in ("SPY", "VTI") else 0.0
        b = bars(14, up)   # 2027-01-01부터. 3월 마지막 주 다음 주는 2027-04-02
        free = dict(O, cost_per_side=0.0)
        v = overlay.simulate(b, free, "bench")
        r = [y / x - 1 for x, y in zip(v, v[1:])]
        q = next(i for i, x in enumerate(b) if x["date"] == "2027-04-02")
        self.assertGreater(r[q - 2], r[q - 3])
        self.assertAlmostEqual(r[q - 1], .006)

    def test_stop_twin_goes_to_cash_and_main_record_does_not(self):
        f = lambda i, s: 0.0 if s == "BIL" else (-.10 if i <= 4 else .05)
        b = bars(8, f)
        main, twin = overlay.simulate(b, O, "bench"), overlay.simulate(b, O, "bench", True)
        self.assertGreater(main[8], main[4])
        self.assertAlmostEqual(twin[8], twin[5])

    def test_halve_line_cuts_only_the_trend_funds(self):
        f = lambda i, s: 0.0 if s == "BIL" else (-.09 if i <= 2 else (-.05 if s in ("RSST", "RSBT") else 0.0))
        b = bars(4, f)
        a, c = overlay.simulate(b, O, "overlay"), overlay.simulate(b, O, "overlay", True)
        self.assertGreater(c[4] / c[2], a[4] / a[2] - 1e-3)
        self.assertAlmostEqual(c[4] / c[3] - 1, -.005, 3)

    def test_verdict_is_fixed_at_the_set_week(self):
        good = lambda i, s: (.004 if i % 2 else -.001) + (.002 if s in ("RSST", "RSBT") else 0) if s != "BIL" else 0.0
        self.assertIn("판단 전", overlay.judge(bars(155, good), O)["verdict"])
        self.assertEqual(overlay.judge(bars(156, good), O)["verdict"], "계속")
        later = lambda i, s: good(i, s) if i <= 156 else (-.01 if s in ("RSST", "RSBT") else good(i, s))
        self.assertEqual(overlay.judge(bars(165, later), O)["verdict"], "계속")
        same = lambda i, s: 0.0 if s == "BIL" else (.004 if i % 2 else -.001)
        self.assertEqual(overlay.judge(bars(156, same), O)["verdict"], "끝냄")

    def test_falling_eight_percent_behind_stops(self):
        bad = lambda i, s: -.05 if s in ("RSST", "RSBT") else 0.0
        self.assertIn("멈춤", overlay.judge(bars(20, bad), O)["verdict"])

    def test_start_only_before_the_market_opens(self):
        with tempfile.TemporaryDirectory() as t:
            with self.assertRaises(OrderBlocked):
                overlay.start(t, panel(), O, datetime(2027, 1, 11, 13, 30, tzinfo=timezone.utc))
            overlay.start(t, panel(), O, SAT)
            with self.assertRaises(OrderBlocked):
                overlay.start(t, panel(), O, SAT)

    def test_update_adds_weeks_once_and_halts_on_changed_or_split_prices(self):
        with tempfile.TemporaryDirectory() as t:
            overlay.start(t, panel(), O, SAT)
            nxt = panel(7, "2027-01-15")
            self.assertEqual(overlay.update(t, nxt, O), 1)
            self.assertEqual(overlay.update(t, nxt, O), 0)
            self.assertEqual(overlay.status(t, O)["weeks"], 1)
            with self.assertRaises(OrderBlocked):
                overlay.update(t, nxt, dict(O, cost_per_side=0.0))
            with self.assertRaises(ledger.Halted):
                overlay.update(t, panel(8, "2027-01-22", split=True), O)
        with tempfile.TemporaryDirectory() as t:
            overlay.start(t, panel(), O, SAT)
            p = panel(7, "2027-01-15"); p.raw_close["AGG"][5] = p.close["AGG"][5] = 99.0
            with self.assertRaises(ledger.Halted):
                overlay.update(t, p, O)
            with self.assertRaises(ledger.LedgerError):
                overlay.keep(t, "2027-01-08", " ")
            overlay.keep(t, "2027-01-08", "시험 승인")
            self.assertEqual(overlay.update(t, p, O), 1)

    def test_holiday_friday_label_moved_to_last_trading_day(self):
        with tempfile.TemporaryDirectory() as t:
            overlay.start(t, panel(), O, SAT)
            p = panel(7, "2027-01-15"); p.dates[5] = "2027-01-07"
            self.assertEqual(overlay.update(t, p, O), 1)
            self.assertEqual(overlay.update(t, p, O), 0)
        with tempfile.TemporaryDirectory() as t:   # 가격까지 다르면 그대로 멈춘다
            overlay.start(t, panel(), O, SAT)
            p = panel(7, "2027-01-15"); p.dates[5] = "2027-01-07"; p.raw_close["AGG"][5] = 99.0
            with self.assertRaises(ledger.Halted):
                overlay.update(t, p, O)

    def test_missing_dividend_halts(self):
        with tempfile.TemporaryDirectory() as t:
            overlay.start(t, panel(), O, SAT)
            p = panel(7, "2027-01-15")
            p.close["RSST"][6] = p.close["RSST"][5] * 1.003   # 조정 가격에는 있는 0.3% 분배금이 분배금 칸에 없다
            with self.assertRaises(ledger.Halted):
                overlay.update(t, p, O)

    def test_approved_split_continues_with_the_same_value(self):
        with tempfile.TemporaryDirectory() as t:
            overlay.start(t, panel(), O, SAT)
            overlay.update(t, panel(7, "2027-01-15"), O)
            with self.assertRaises(OrderBlocked):
                overlay.split(t, "SPY", "2027-01-22", 2, "멈추지 않은 장부")
            p = panel(8, "2027-01-22", split=True)
            with self.assertRaises(ledger.Halted):
                overlay.update(t, p, O)
            overlay.split(t, "SPY", "2027-01-22", 2, "시험 승인")
            self.assertEqual(overlay.update(t, p, O), 1)
            r = overlay.status(t, O)
            self.assertEqual(r["weeks"], 2)
            self.assertAlmostEqual(r["arms"]["bench"]["value"], 100 * (1 - O["cost_per_side"]))

    def test_early_saturday_download_counts_as_friday(self):
        for text, day in (("2026-12-26 06:59 KST", "2026-12-25"), ("2026-12-26 KST", "2026-12-25"),
                          ("2026-12-26 07:00 KST", "2026-12-26"), ("2026-12-28 KST", "2026-12-28")):
            self.assertEqual(data.received(text), day)


def items(n=30, day="20270104"):
    return [{"corp_code": f"{i:08d}", "corp_name": f"회사{i}", "stock_code": f"{i:06d}", "corp_cls": "Y" if i % 2 else "K",
             "report_nm": "주요사항보고서(유상증자결정)", "rcept_no": f"{day}{i:06d}", "rcept_dt": day} for i in range(n)]


NOW = datetime(2027, 1, 5, 1, tzinfo=timezone.utc)


def days(n, start="2027-01-04"):
    out, d = [], date.fromisoformat(start)
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


class TestDisclosure(unittest.TestCase):
    def fc(self, p=.7):
        return [{"rcept_no": x["rcept_no"], "p": p, "reason": "시험"} for x in disclosure.pick(items(), D)[0]]

    def test_pick_ignores_order_and_filters(self):
        a = items()
        a[0]["report_nm"] = "[기재정정]주요사항보고서(유상증자결정)"; a[1]["report_nm"] = "임원ㆍ주요주주특정증권등소유상황보고서"; a[2]["stock_code"] = ""
        x, fit = disclosure.pick(a, D)
        self.assertEqual(x, disclosure.pick(a[::-1], D)[0])
        self.assertEqual((len(x), len(fit)), (10, 27))

    def test_subsidiary_filings_are_excluded_with_or_without_spaces(self):
        a = items(2)
        a[0]["report_nm"] = "유상증자결정(자회사의 주요경영사항)"
        a[1]["report_nm"] = "유상증자결정(자회사의주요경영사항)"
        self.assertEqual(disclosure.pick(a, D)[1], [])

    def test_every_picked_item_needs_a_forecast_and_no_late_or_second_entry(self):
        with tempfile.TemporaryDirectory() as t:
            for bad in (self.fc()[:-1], self.fc(1.0), [dict(f, reason=" ") for f in self.fc()]):
                with self.assertRaises(ValueError):
                    disclosure.log(t, "2027-01-04", items(), bad, D, "m", NOW)
            with self.assertRaises(ValueError):
                disclosure.log(t, "2027-01-04", items(), self.fc(), D, "m", NOW + timedelta(days=9))
            disclosure.log(t, "2027-01-04", items(), self.fc(), D, "m", NOW)
            with self.assertRaises(ValueError):
                disclosure.log(t, "2027-01-04", items(), self.fc(.2), D, "m", NOW)

    def test_entry_is_the_next_open_and_exit_is_the_sixtieth_close(self):
        ds = days(70)
        idx = [(d, 100., 100., 1) for d in ds]
        st = [(d, 100. + i, 100.5 + i, 1) for i, d in enumerate(ds)]
        r = disclosure.outcome({}, "2027-01-05", st, idx, D, "2028-01-01")
        self.assertEqual(r["entry"], ds[2]); self.assertEqual(r["due"], ds[61])
        self.assertAlmostEqual(r["excess"], 161.5 / 102 - 1)
        self.assertIsNone(disclosure.outcome({}, "2027-01-05", st, idx, D, ds[61]))

    def test_halts_and_delistings(self):
        ds = days(200)
        idx = [(d, 100., 100., 1) for d in ds]
        def st(a, b): return [(d, 0. if a <= i < b else 100., 100., 0 if a <= i < b else 1) for i, d in enumerate(ds)]
        f = lambda s, gone=None: disclosure.outcome({}, ds[0], s, idx, D, "2029-01-01", gone)
        self.assertEqual(f(st(50, 80))["due"], ds[80])
        self.assertEqual(f(st(50, 200))["excess"], -1.0)
        self.assertEqual(f(st(50, 200)[:55], ds[90])["excess"], -1.0)
        self.assertEqual(f(st(1, 200)), {"void": True})
        self.assertIsNone(disclosure.outcome({}, ds[0], st(50, 200), idx, D, ds[70]))

    def rows(self, n, ex, p=.7):
        ds = days(n)
        return [{"p": p, "buy": p >= .6, "entry": ds[i], "due": "2027-01-01", "excess": ex(i), "outcome": int(ex(i) > 0)} for i in range(n)]

    def test_verdicts(self):
        j = lambda r: disclosure.judge(r, D, "2040-01-01")["verdict"]
        up = lambda i: .10 if i % 4 else -.10
        self.assertIn("판단 전", j(self.rows(399, lambda i: -.1)))
        self.assertIn("끝냄: 앞 400", j(self.rows(400, lambda i: .005)))
        self.assertIn("판단 전", j(self.rows(799, up)))
        self.assertIn("합격 조건", j(self.rows(800, up)))   # 모두 같은 확률이면 기준선을 넘지 못한다
        sharp = self.rows(800, up)
        low = [dict(r, p=.3, buy=False, excess=-.1, outcome=0) for r in self.rows(400, up)]
        self.assertIn("합격: 소액", j(low + sharp))
        self.assertIn("합격: 소액", j(low + sharp + self.rows(100, lambda i: -.9)))   # 정한 건수 뒤의 결과는 판단을 바꾸지 않는다

    def test_score_waits_for_price_and_uses_the_right_index(self):
        with tempfile.TemporaryDirectory() as t:
            disclosure.log(t, "2027-01-04", items(), self.fc(), D, "m", NOW)
            asked = []
            def px(s):
                asked.append(s)
                return [(d, 100., 100. if s in ("KOSPI", "KOSDAQ") else 110., 1) for d in days(90)]
            r = disclosure.score(t, D, "2027-02-01", px)
            self.assertEqual((r["pending"], asked), (10, []))
            r = disclosure.score(t, D, "2027-06-01", px)
            self.assertEqual((r["scored"], r["buys"], r["pending"]), (10, 10, 0))
            self.assertAlmostEqual(r["so_far"]["mean_net_excess"], .1 - D["round_trip_cost"])
            self.assertTrue({"KOSPI", "KOSDAQ"} <= set(asked))
            self.assertEqual(r["weight"], 0.0)
            with self.assertRaises(ValueError):
                disclosure.score(t, dict(D, buy_if_p_at_least=.5), "2027-06-01", px)
            # 한 번 적은 채점은 시세가 바뀌거나 앞이 잘려도 그대로다
            again = disclosure.score(t, D, "2029-06-01", lambda s: px(s)[70:])
            self.assertEqual((again["so_far"], again["errors"]), (r["so_far"], {}))
            self.assertEqual([x["kind"] for x in ledger.Ledger(t).replay()], ["batch", "outcomes"])

    def test_same_day_and_empty_lists_are_refused_and_gaps_are_shown(self):
        with tempfile.TemporaryDirectory() as t:
            same_day = datetime(2027, 1, 4, 12, tzinfo=timezone.utc)
            for lst, when in ((items(), same_day), ([], NOW)):
                with self.assertRaises(ValueError):
                    disclosure.log(t, "2027-01-04", lst, self.fc() if lst else [], D, "m", when)
            self.assertEqual(disclosure.log(t, "2027-01-04", items(), self.fc(), D, "m", NOW)["listed"], 30)
            nxt = items(day="20270107")
            fc = [{"rcept_no": x["rcept_no"], "p": .5, "reason": "시험"} for x in disclosure.pick(nxt, D)[0]]
            disclosure.log(t, "2027-01-07", nxt, fc, D, "m", NOW + timedelta(days=3))
            r = disclosure.score(t, D, "2027-01-10", None)
            self.assertEqual(r["missing_days"], ["2027-01-05", "2027-01-06"])

    def test_one_bad_feed_does_not_stop_scoring_and_delisting_resolves_it(self):
        with tempfile.TemporaryDirectory() as t:
            rows = disclosure.log(t, "2027-01-04", items(), self.fc(), D, "m", NOW)["forecasts"]
            code = rows[-1]["stock_code"]
            px = lambda s: [] if s == code else [(d, 100., 101., 1) for d in days(90)]
            r = disclosure.score(t, D, "2027-06-01", px)
            self.assertEqual((r["scored"], r["pending"], list(r["errors"])), (9, 1, [rows[-1]["rcept_no"]]))
            disclosure.mark_delisted(t, code, "2027-02-01", "시험")
            r = disclosure.score(t, D, "2027-06-01", px)
            self.assertEqual((r["scored"], r["void"], r["errors"]), (10, 0, {}))
            lost = ledger.Ledger(t).replay()[-1]["payload"]["rows"][0]
            self.assertEqual((lost["stock_return"], lost["outcome"]), (-1.0, 0))

    def test_prices_cut_after_the_forecast_are_refused(self):
        b = [(d, 100., 100., 1) for d in days(200)]
        with self.assertRaises(ValueError):
            disclosure.outcome({}, "2027-01-05", b[5:], b[5:], D, "2029-01-01")

    def test_overlapping_weeks_lower_the_reference_t(self):
        r = self.rows(100, lambda i: .10 if (i // 40) % 2 == 0 else -.02)
        s = disclosure._summary(r, 0.0)
        self.assertLess(s["t_overlap"], s["t"])

    def test_rewritten_ledger_is_caught_by_the_anchor(self):
        with tempfile.TemporaryDirectory() as t:
            root, anchors = os.path.join(t, "x", "disclosure"), os.path.join(t, "anchors")
            disclosure.log(root, "2027-01-04", items(), self.fc(), D, "m", NOW)
            trial._anchor(root, anchors, write=True)
            trial._anchor(root, anchors)
            fake = os.path.join(t, "y")
            disclosure.log(fake, "2027-01-04", items(), self.fc(.9), D, "m", NOW)
            for n in ("head.json", os.path.join("records", "00000000.json")):
                os.replace(os.path.join(fake, n), os.path.join(root, n))
            ledger.Ledger(root).replay()   # 사슬만 보면 멀쩡하다
            with self.assertRaises(ledger.LedgerError):
                trial._anchor(root, anchors)


class TestPrices(unittest.TestCase):
    def test_download_becomes_a_folder_that_loads_and_errors_are_not_echoed(self):
        with tempfile.TemporaryDirectory() as t:
            def put(n, body):
                with open(os.path.join(t, n), "w", encoding="utf-8") as f:
                    f.write(body)
                return os.path.join(t, n)
            rows = lambda c: ",".join(prices.HEAD) + "\r\n" + "".join(f"{d},{c},{c},{c},{c},{c},1000,0\r\n" for d in ("2027-01-08", "2027-01-01"))
            f = {"SPY": put("a", json.dumps({"result": rows(100)})), "BIL": put("b", rows(90))}
            out = os.path.join(t, "out")
            prices.make(out, "2027-01-09 10:25", f)
            self.assertEqual(data.load(out, ["SPY", "BIL"]).dates, ["2027-01-01", "2027-01-08"])
            with self.assertRaises(FileExistsError):
                prices.make(out, "2027-01-09 10:25", f)
            with self.assertRaises(ValueError) as e:
                prices.make(out + "2", "2027-01-09 10:25", {"SPY": put("c", '{"Information": "key SECRET"}')})
            self.assertNotIn("SECRET", str(e.exception))
            with self.assertRaises(ValueError):
                prices.make(out + "3", "2027-01-09 10:25", {"SPY": f["SPY"], "VTI": f["SPY"]})


if __name__ == "__main__":
    unittest.main()
