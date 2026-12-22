"""자산증식 과거 시험 엔진 E1~E13의 「다 됐다고 볼 조건」. 시세는 모두 지어낸 것이다(synth)."""
import copy, csv, io, json, os, random, tempfile, unittest
from contextlib import redirect_stderr, redirect_stdout
from math import exp, log, sqrt
from statistics import mean, stdev

from finance.engine import backtest
from finance.engine.growth_trial import __main__ as cli, judge, lock, panel, paths, rules, sim, stats, synth, tax, trial
from finance.engine.growth_trial.rules import SETTINGS as S

TEXT = synth.table(seed=3)
P = panel.parse(TEXT)
K = panel.weeks(P)
ME = rules.candidate()


def flat(n=80, month=()):
    """값이 하나도 움직이지 않는 자료. month: 달이 바뀐 것으로 볼 주."""
    ones = lambda: {s: [None] + [1.0] * (n - 1) for s in panel.USED}
    return {"dates": [f"w{i:03d}" for i in range(n)], "month": [i in month for i in range(n)], "gap": ones(), "day": ones(),
            "fx_gap": [None] + [1.0] * (n - 1), "fx_day": [None] + [1.0] * (n - 1), "cash": [None] + [0.0] * (n - 1)}


def set_all(k, t, v):
    for s in panel.USED:
        k["day"][s][t] = v


class E1Data(unittest.TestCase):
    def test_shape_and_warmup(self):
        self.assertEqual((len(P["week_last_day"]), len(P)), (1028, 44))
        self.assertEqual(P["week_last_day"][26], "2007-10-12")          # 준비 기간은 26개의 주간 변화
        self.assertEqual(P["week_last_day"].index("2018-01-05") - 26, 534)
        self.assertEqual(len(K["dates"]) - 27, 1001)

    def test_hash_blank_and_columns_stop(self):
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "p.csv")
            with open(f, "w", encoding="utf-8") as g:
                g.write(TEXT)
            self.assertEqual(panel.load(f, panel.sha256(f))["VTI_open"], P["VTI_open"])
            with self.assertRaises(panel.DataError):
                panel.load(f, "0" * 64)
        rows = list(csv.reader(io.StringIO(TEXT)))
        for name, i, err in (("EEM_close", 300, panel.MissingData), ("AGG_open", 1, panel.MissingData),
                             ("BIL_close", 40, panel.MissingData), ("BIL_close", 3, None)):
            r = copy.deepcopy(rows)
            r[i + 1][r[0].index(name)] = ""
            text = "\n".join(",".join(x) for x in r)
            if err:
                with self.assertRaises(err):
                    panel.parse(text)
            else:
                panel.parse(text)
        for bad in (rows[:-1], [x[:-1] for x in rows], [["X_open" if y == "VTI_open" else y for y in rows[0]]] + rows[1:]):
            with self.assertRaises(panel.DataError):
                panel.parse("\n".join(",".join(x) for x in bad))


class E2Money(unittest.TestCase):
    def test_example_1_first_buy(self):
        o = sim.plan([0.0], 1e6, 1e6, [1e6], [0.01], 0.003)
        done, cash, fee, fx = sim.trade([0.0], o, 1e6, 0.003, 0.002)
        for a, b in ((done[0], 995018.94), (fee, 2985.06), (fx, 1996.01), (cash, 0.0)):
            self.assertAlmostEqual(a, b, delta=0.006)

    def test_example_2_sell_and_buy(self):
        o = sim.plan([7e5, 3e5], 0.0, 1e6, [6e5, 4e5], [0.01, 0.01], 0.003)
        done, cash, _, fx = sim.trade([7e5, 3e5], o, 0.0, 0.003, 0.002)
        self.assertAlmostEqual(done[1] / 1e5, 0.994018, places=6)
        self.assertAlmostEqual(7e5 + done[0], 6e5)
        self.assertAlmostEqual(3e5 + done[1], 399401.79, delta=0.006)
        self.assertAlmostEqual(cash, 0.0, places=6)
        self.assertAlmostEqual(fx, 0.0, places=6)

    def test_example_6_interest(self):
        p = dict(P, bok_base_rate_pct=[3.0] * 1028)
        i = panel.weeks(p)["cash"][5] * 1e6
        self.assertAlmostEqual(i, 531.20, delta=0.006)
        self.assertAlmostEqual(i * (1 - S["data"]["tax"]["krw_interest"]), 449.40, delta=0.006)
        rate = list(range(1, 1029))   # 앞 주말의 금리를 쓴다
        self.assertAlmostEqual(panel.weeks(dict(P, bok_base_rate_pct=rate))["cash"][5], (1 + 4.8 / 100) ** (1 / 52) - 1)

    def test_fx_drop_moves_only_risky_assets(self):
        k = flat()
        k["fx_day"][40] = 0.9
        c1 = sim.run(k, rules.comparator("C1"))["navs"]
        self.assertAlmostEqual(c1[14] / c1[13], 0.9)
        half = sim.run(k, dict(rules.scaled(50), rules=False))["navs"]
        self.assertAlmostEqual(half[14], half[13] - 0.05, places=3)

    def test_never_borrows(self):
        rng = random.Random(5)
        for _ in range(2000):
            h = [rng.random() for _ in range(3)]
            o = [rng.uniform(-x, 1) for x in h]
            due = rng.choice((0, rng.random() * .9 * sum(h)))
            done, cash, *_ = sim.trade(h, o, rng.random() * .3, 0.003, 0.002, due)
            self.assertGreater(cash, -1e-9)
            self.assertTrue(all(a + b > -1e-9 for a, b in zip(h, done)))


def slow(p, m, cost=0.003, rules_on=True):
    """견줄 계산. 주수와 달러 시세, 통계 함수로 글을 다시 옮긴 것이라 sim.run과 식을 나누지 않는다."""
    d, fx0, fx1 = p["week_last_day"], p["usdkrw_first_day"], p["usdkrw_last_day"]
    src = {a: m["price"].get(a, a) for a in m["weights"] if m["roles"][a] != "cash"}
    close, open_ = (lambda a, t: p[f"{src[a]}_close"][t]), (lambda a, t: p[f"{src[a]}_open"][t])
    i_ = lambda t: (1 + max(0, p["bok_base_rate_pct"][t - 1] - 0.2) / 100) ** (1 / 52) - 1
    w, r = m["weights"], [None]
    for t in range(1, len(d)):
        r.append(sum(w[a] * (close(a, t) * fx1[t] / close(a, t - 1) / fx1[t - 1] - 1) for a in src)
                 + w.get("KRW_CASH", 0) * i_(t))
    q, cash, navs, peak, A, B, stop_at, todo = dict.fromkeys(src, 0.0), 1.0, [1.0], 1.0, 1.0, 1.0, None, {}
    for t in range(26, len(d)):
        if t > 26:
            ps = (1 - cost) * sum(-n * open_(a, t) * fx0[t] for a, n in todo.items() if n < 0)
            pb = (1 + cost) * sum(n * open_(a, t) * fx0[t] for a, n in todo.items() if n > 0)
            f = min(1, (cash / 1.002 + ps) / pb) if pb else 1
            for a, n in todo.items():
                q[a] += n * f if n > 0 else n
            cash -= f * pb - ps + 0.002 * abs(f * pb - ps)
            cash *= 1 + i_(t)
            navs.append(sum(n * close(a, t) * fx1[t] for a, n in q.items()) + cash)
            todo = {}
        nav, peak = navs[-1], max(peak, navs[-1])
        dd, first, down = 1 - nav / peak, t > 0 and d[t][:7] != d[t - 1][:7], False
        if rules_on:
            if stop_at is not None:
                if t < stop_at + 13:
                    continue
                stop_at, peak, dd, A, B = None, nav, 0, 0, 0
            v = stdev(r[t - 25:t + 1]) * sqrt(52)
            old, ok = (A, B), first and v <= 0.15 and dd < 0.16
            ga, gb = min(1, 0.15 / v), 0.5 if dd >= 0.16 else 1
            A = round(ga if ga < A else min(ga, A + 0.25) if ok else A, 10)
            B = round(gb if gb < B else min(gb, B + 0.25) if ok else B, 10)
            down = A < old[0] or B < old[1]
            if dd >= 0.25:
                stop_at = t
        if t == 26 or first or down or stop_at == t:
            for a in src:
                x = 0 if stop_at == t else w[a] * A * (B if m["roles"][a] == "satellite" else 1)
                band = 0 if down or stop_at == t else max(0.001, 0.2 * x) if m["roles"][a] == "satellite" else 0.01
                n = x * nav / close(a, t) / fx1[t] - q[a]
                if abs(n) * close(a, t) * fx1[t] > band * nav or (x == 0 and q[a] > 0):
                    todo[a] = n
            need = (1 + cost) * sum(n * close(a, t) * fx1[t] for a, n in todo.items() if n > 0)
            have = cash + (1 - cost) * sum(-n * close(a, t) * fx1[t] for a, n in todo.items() if n < 0)
            todo = {a: n * min(1, have / need) if n > 0 else n for a, n in todo.items()}
    return navs


class E3Engine(unittest.TestCase):
    def test_first_order_and_fill(self):
        a = sim.run(K, ME, detail=True)["log"][0]
        self.assertEqual((a["decided"], a["filled"]), ("2007-10-12", "2007-10-15"))
        self.assertEqual(len(a["orders"]), 5)

    def test_matches_second_calculation(self):
        seen = 0
        for seed, crash in ((3, ()), (4, ((50, 70, -.03),)), (5, ((100, 130, -.015), (700, 712, -.05)))):
            p = panel.parse(synth.table(seed=seed, crash=crash))
            for m, cost in ((ME, .003), (rules.comparator("C1"), .003), (rules.comparator("C2"), .005)):
                r = sim.run(panel.weeks(p), m, cost=cost)
                seen += len(r["halts"])
                for x, y in zip(r["navs"], slow(p, m, cost, m["rules"]), strict=True):
                    self.assertAlmostEqual(x, y, delta=1e-9)
        self.assertGreater(seen, 2)   # 정지와 재개도 견줬다


class E4Roles(unittest.TestCase):
    def test_halve_only_satellite(self):
        k = flat()
        set_all(k, 40, 0.76)            # 위험 자산 77.5% → 낙폭 약 18.6%
        r = sim.run(k, ME, detail=True)
        # 한 번에 크게 떨어져 변동성 상한도 함께 걸리므로 상한을 끄고 절반선만 본다
        s = copy.deepcopy(S)
        s["loss_rules"]["volatility"]["cap"] = 9.0
        r = sim.run(k, ME, s=s, detail=True)
        x = [a for a in r["log"] if a["decided"] == "w040"][0]
        self.assertEqual((x["whole"], x["part"]), (1.0, 0.5))
        h, nav = r["end"]["hold"], r["navs"][-1]
        self.assertAlmostEqual(h["CO_SLOT"] / nav, 0.025, delta=2e-4)
        self.assertAlmostEqual(h["VTI"] / nav, 0.27, delta=1e-3)

    def test_role_not_name(self):
        m = rules.mix({"VTI": .5, "CO_SLOT": .5}, {"VTI": "satellite", "CO_SLOT": "core"}, {"CO_SLOT": "VTI"})
        s = copy.deepcopy(S)
        s["loss_rules"]["volatility"]["cap"] = 9.0
        k = flat()
        set_all(k, 40, 0.8)
        h = sim.run(k, m, s=s)["end"]["hold"]
        self.assertAlmostEqual(h["VTI"] / h["CO_SLOT"], 0.5, delta=0.01)
        with self.assertRaises(rules.RuleError):
            rules.mix({"NEW": 1.0}, {"VTI": "core"})


class E5Bands(unittest.TestCase):
    def test_twenty_companies(self):
        names = [f"CO{i}" for i in range(20)]
        m = rules.mix({**{a: .005 for a in names}, "SPY": .6, "KRW_CASH": .3},
                      {**{a: "satellite" for a in names}, "SPY": "core", "KRW_CASH": "cash"}, {a: "VTI" for a in names})
        s = copy.deepcopy(S)
        s["loss_rules"]["volatility"]["cap"] = 9.0
        k = flat()
        set_all(k, 40, 0.75)
        r = sim.run(k, m, s=s, detail=True)["log"]
        count = lambda x: sum(1 for a in names if x["orders"][a])
        self.assertEqual([count(x) for x in r], [20, 20])
        self.assertEqual((r[1]["decided"], r[1]["part"]), ("w040", 0.5))

    def test_small_item_is_sold_when_scale_drops(self):
        goal, hold = [.05 * .9], [.05]
        self.assertEqual(sim.plan(hold, .95, 1.0, goal, [.01], .003), [0.0])
        self.assertAlmostEqual(sim.plan(hold, .95, 1.0, goal, [0.0], .003)[0], -.005)
        k = flat()
        for t in range(15, 41):   # 흔들림을 서서히 키워 배율이 0.9쯤으로 내려가게 한다
            set_all(k, t, exp(.0235 * (-1) ** t))
        m = rules.mix({"EEM": .05, "SPY": .9, "KRW_CASH": .05})
        log_ = sim.run(k, m, detail=True)["log"]
        cut = [x for x in log_ if x["whole"] < 1][0]
        self.assertTrue(0.8 < cut["whole"] < 1 and cut["orders"]["EEM"] < 0)

    def test_locked_weeks_and_resume(self):
        k = flat(200, month=range(28, 200, 4))
        set_all(k, 40, 0.6)
        r = sim.run(k, rules.comparator("C2"), detail=True)
        self.assertEqual([h["date"] for h in r["halts"]], ["w040"])
        self.assertAlmostEqual(r["halts"][0]["dd"], 1 - .6 * r["navs"][13], places=6)
        self.assertAlmostEqual(r["halts"][0]["overshoot"], r["halts"][0]["sold_dd"] - .25)
        back = [(x["decided"], x["whole"]) for x in r["log"] if x["decided"] > "w040"]
        self.assertEqual(back[0][0], "w068")   # 13주 뒤인 w053이 아니라 변동성이 26주 창에서 빠진 뒤 첫 달
        self.assertEqual([x for _, x in back[:4]], [.25, .5, .75, 1.0])
        k = flat(200, month=range(28, 200, 4))
        set_all(k, 40, 0.8)                    # 낙폭 20%에 머문다: 변동성이 가라앉아도 배율이 안 오른다
        r = sim.run(k, rules.comparator("C2"))
        self.assertEqual(r["stuck_weeks"], 200 - 66)


class E6Limits(unittest.TestCase):
    def test_off_keeps_mix_on_changes_it(self):
        c2 = rules.comparator("C2")
        self.assertEqual(rules.limit(c2["weights"], c2["roles"], False), {"SPY": .6, "AGG": .4})
        on = rules.limit(c2["weights"], c2["roles"], True)
        self.assertAlmostEqual(on["KRW_CASH"], .4)
        self.assertEqual((on["SPY"], on["AGG"]), (.3, .3))
        o = sim.run(flat(), c2, detail=True)["end"]["hold"]
        self.assertAlmostEqual(o["SPY"] / o["AGG"], 1.5)

    def test_submission(self):
        r = rules.check_submission(ME)
        self.assertEqual((r["max_item"], r["unknown"]), (.27, ["EEM"]))
        self.assertLessEqual(r["worst_share"], .1 + 1e-12)
        bad = dict(ME, weights=dict(ME["weights"], VTI=.31, EFA=.14))
        with self.assertRaises(rules.RuleError):
            rules.check_submission(bad)
        with self.assertRaises(rules.RuleError):
            rules.check_submission(ME, top=dict(rules.TOP_NAMES, VTI={"Apple": .2}))


class E7Match(unittest.TestCase):
    def test_pick(self):
        self.assertEqual(judge.pick_c3([(.6, .10), (.5, .08), (.4, .06)], .08)[0], 1)
        i, gap = judge.pick_c3([(.6, .10), (.5, .08)], .09)     # 똑같이 가까우면 주식이 적은 쪽
        self.assertEqual(i, 1)
        self.assertAlmostEqual(gap, .01)

    def test_both_directions(self):
        low = trial.find_c3(K, .08, .11)
        self.assertLess(low["scale"], 100)
        self.assertIn("KRW_CASH", low["mix"]["weights"])
        high = trial.find_c3(K, .13, .11)
        self.assertGreater(high["mix"]["weights"]["SPY"], .6)
        self.assertNotIn("KRW_CASH", high["mix"]["weights"])
        self.assertFalse(trial.find_c3(K, .5, .11)["comparable"])


class E8Paths(unittest.TestCase):
    def test_odds_and_means(self):
        smp = paths.sample(K, 27)
        self.assertEqual(smp["n"], 1001)
        pi = paths.odds(1001, 26)
        self.assertAlmostEqual(sum(pi), 1, places=12)
        self.assertAlmostEqual(pi[0] * 26, pi[500])
        for want in (paths.assumed(), paths.PLAIN):
            d = paths.shifts(smp, want, 26)
            for x in paths.PARTS:
                got = sum(p * (v + d[x]) for p, v in zip(pi, smp["log"][x]))
                goal = mean(smp["log"][x]) if want[x] is None else log(1 + want[x]) / 52
                self.assertAlmostEqual(got, goal, delta=1e-9)
        late = next(i for i, x in enumerate(K["dates"]) if x == "2009-03-13")
        self.assertEqual(paths.sample(K, late)["n"], 928)

    def test_drawn_mean(self):
        want, total, n = paths.assumed(), dict.fromkeys(paths.PARTS, 0.0), 0
        for k in paths.make(paths.sample(K, 27), want, range(1000, 3000)):
            for x in panel.USED:
                total[x] += sum(map(log, k["gap"][x][1:])) + sum(map(log, k["day"][x][1:]))
            total["FX"] += sum(map(log, k["fx_gap"][1:])) + sum(map(log, k["fx_day"][1:]))
            total["CASH"] += sum(log(1 + i) for i in k["cash"][1:])
            n += 546
        for x, v in total.items():
            self.assertAlmostEqual(exp(v / n * 52) - 1, want[x], delta=.005, msg=x)

    def test_same_weeks_unless_fx_alone(self):
        smp = paths.sample(K, 27)
        k = next(paths.make(smp, paths.PLAIN, [1000]))
        self.assertEqual((len(k["dates"]), k["month"][26]), (547, True))
        at = random.Random(1000).randrange(0, 976)
        self.assertEqual((k["gap"]["SPY"][1], k["fx_gap"][1]), (smp["gap"]["SPY"][at], smp["gap"]["FX"][at]))
        z = next(paths.make(smp, paths.PLAIN, [1000], fx_alone=True))
        self.assertEqual(z["gap"]["SPY"], k["gap"]["SPY"])
        self.assertNotEqual(z["fx_gap"], k["fx_gap"])

    def test_share_is_repeatable(self):
        smp = paths.sample(K, 27)
        a = paths.loss_share(smp, paths.assumed(), {"candidate": ME}, range(1000, 1020))
        self.assertEqual(a, paths.loss_share(smp, paths.assumed(), {"candidate": ME}, range(1000, 1020)))


class E9Tax(unittest.TestCase):
    def test_examples_3_4_5(self):
        c = .003
        b = tax.Basis()
        b.buy(1000, c, 1000)
        self.assertAlmostEqual(b.won, 1003000)
        self.assertAlmostEqual(b.sell(1200, 1200, c, 1100), 313040)
        self.assertAlmostEqual(.22 * 313040, 68868.8)
        b = tax.Basis()
        b.buy(1000, c, 1000), b.buy(500, c, 1200)
        self.assertAlmostEqual(b.won, 1604800)
        g = b.sell(600, 1500, c, 1300)
        self.assertAlmostEqual(g, 135740)
        self.assertAlmostEqual(b.won, 962880)
        self.assertAlmostEqual(.22 * g, 29862.8)
        b, o = tax.Basis(), tax.Basis()
        b.buy(1000, c, 1000), o.buy(1000, c, 1000)
        self.assertAlmostEqual(b.dividend(20, 1050), 3)
        self.assertAlmostEqual(b.won, 1020850)
        loss, gain = b.sell(1017, 1017, c, 900), o.sell(1500, 1500, c, 1000)
        self.assertAlmostEqual(loss, -108295.9, delta=1e-6 * 1e5)
        self.assertAlmostEqual(gain, 492500)
        k = tax.Book(P)
        k.begin(["SPY"], 26)
        k.gains["2010"] = loss + gain
        self.assertAlmostEqual(k._owe(lambda y: y == "2010"), 84524.9, delta=.05)
        self.assertEqual(k._owe(lambda y: True), 0.0)     # 같은 세금을 두 번 내지 않는다

    def test_book_adds_up(self):
        """주식 100%를 사서 끝까지 든다. 매주 셈을 따로 해서 견준다."""
        m = rules.mix({"SPY": 1.0}, rules=False)
        book = tax.Book(P)
        r = sim.run(K, m, tax=book)
        usd = 1 / 1.002 / 1.003 / P["usdkrw_first_day"][27]
        # 주문은 주말에 1.003으로 한 번 줄고 시가가 올랐을 때만 다시 준다
        order = 1 / 1.003 * K["gap"]["SPY"][27] * K["fx_gap"][27] / P["usdkrw_first_day"][27]
        usd = min(usd, order)
        won, prev = usd * 1.003 * P["usdkrw_settle_first_day"][27], 0.0
        for t in range(27, 1028):
            usd *= (K["gap"]["SPY"][t] if t > 27 else 1) * K["day"]["SPY"][t]
            d = prev / P["SPY_raw_close"][t - 1] * P["SPY_div_first_day"][t]
            d += usd / P["SPY_raw_close"][t] * (P["SPY_div"][t] - P["SPY_div_first_day"][t])
            usd -= .15 * d
            won += .85 * d * P["usdkrw_last_day"][t]
            prev = usd
        self.assertAlmostEqual(r["end"]["hold"]["SPY"], usd * P["usdkrw_last_day"][-1], places=9)
        gain = usd * P["usdkrw_settle_last_day"][-1] - won
        self.assertAlmostEqual(book.gains["2026"], gain, places=9)
        self.assertAlmostEqual(r["navs"][-1], r["end"]["hold"]["SPY"] + r["end"]["cash"] - .22 * max(0, gain), places=9)

    def test_paid_in_may_from_next_open(self):
        p = copy.deepcopy(P)
        book = tax.Book(p)
        r = sim.run(K, rules.comparator("C1"), tax=book)
        before = sim.run(K, rules.comparator("C1"))
        self.assertLess(r["navs"][-1], before["navs"][-1])
        self.assertGreater(len([y for y, v in book.bills.items() if v > 0]), 5)
        self.assertGreater(book.dividend_tax, 0)
        self.assertEqual(book.paid, set(book.gains))
        t = next(i for i, d in enumerate(p["week_last_day"]) if d[:7] == "2012-05")
        book = tax.Book(p)
        book.begin(["SPY"], 26)
        book.gains = {"2010": 1.0, "2011": 2.0, "2012": 4.0}
        self.assertEqual((book.bill(t - 1), book.bill(t), book.bill(t)), (0.0, .22 * 3, 0.0))

    def test_tax_bigger_than_cash_sells_risky(self):
        done, cash, *_ = sim.trade([.6, .4], [0.0, .05], .01, .003, .002, due=.11)
        self.assertAlmostEqual(cash, 0, places=12)
        self.assertAlmostEqual(done[0] / .6, done[1] / .4)        # 비중대로, 사는 것은 없다
        self.assertAlmostEqual(-sum(done) * .997 * .998, .10)


class E10Shock(unittest.TestCase):
    def test_width_and_reach(self):
        smp, got, a = paths.sample(K, 27), [], None
        for miss in (0.0, -.03):
            got = []
            for k in paths.make(smp, paths.PLAIN, range(7000, 7200), shock=(.111, miss)):
                got += [log(x) for x in k["extra"]["CO_SLOT"][1:]]
            self.assertAlmostEqual(stdev(got) * sqrt(52), .111, delta=.005)
            self.assertAlmostEqual(mean(got) * 52, log(1 + miss), delta=.006)
        k = next(paths.make(smp, paths.PLAIN, [7000], shock=(.111, 0)))
        plain = {x: v for x, v in k.items() if x != "extra"}
        self.assertEqual(k["gap"], next(paths.make(smp, paths.PLAIN, [7000]))["gap"])
        self.assertNotEqual(sim.vols(k, ME, 26)[26], sim.vols(plain, ME, 26)[26])      # 준비 기간에도 넣는다
        only_vti = rules.mix({"VTI": 1.0})
        self.assertEqual(sim.run(k, only_vti)["navs"], sim.run(plain, only_vti)["navs"])  # VTI에는 닿지 않는다

    def test_rows(self):
        r = trial.shocks(K, ME, count=2)
        self.assertEqual(len(r), 8)
        row = lambda w, share: {"width": w, "share": share}
        self.assertTrue(judge.shock_ok([row(.111, .95)] * 4 + [row(.15, .1)] * 4))
        self.assertFalse(judge.shock_ok([row(.111, .95)] * 3 + [row(.111, .949)]))
        self.assertIsNone(judge.shock_ok([]))


class E11Stats(unittest.TestCase):
    NAVS = sim.run(K, ME)["navs"]
    BASE = K["cash"][27:]

    def test_count_is_separate(self):
        t = [x / sqrt(52) for x in synth.TRIALS]
        a, b = backtest.deflated_sharpe(self.NAVS, self.BASE, t), stats.chance(self.NAVS, self.BASE, t, 27)
        for k in ("sharpe_hurdle", "probability"):
            self.assertAlmostEqual(a[k], b[k], places=12)
        self.assertGreater(stats.chance(self.NAVS, self.BASE, t, 65)["sharpe_hurdle"], b["sharpe_hurdle"])

    def test_same_series_gives_zero(self):
        r = stats.intervals(self.NAVS, {"x": self.NAVS}, self.BASE, draws=300)["x"]
        self.assertEqual(list(r.values()), [[0, 0]] * 3)

    def test_block_sums_match_direct(self):
        other = sim.run(K, rules.comparator("C1"))["navs"]
        got = stats.intervals(self.NAVS, {"x": other}, self.BASE, draws=1)["x"]
        rng, at = random.Random(9000), []
        for _ in range(39):
            a = rng.randrange(0, 976)
            at += range(a, a + 26)
        at = at[:1001]
        m = []
        for v in (self.NAVS, other):
            r, nav = stats.rets(v), [1.0]
            for i in at:
                nav.append(nav[-1] * (1 + r[i]))
            m.append((stats.cagr(nav), stats.sharpe([r[i] for i in at], [self.BASE[i] for i in at]), sim.max_drawdown(nav)))
        for j, k in enumerate(("cagr", "sharpe", "max_dd")):
            self.assertAlmostEqual(got[k][0], m[0][j] - m[1][j], places=9)

    def test_halves_are_cuts(self):
        m = stats.measure(self.NAVS, self.BASE, 534)
        self.assertEqual(m["weeks"], 1001)
        a, b = m["cagr_halves"]
        self.assertAlmostEqual((1 + a) ** (534 / 52) * (1 + b) ** (467 / 52), self.NAVS[-1])


def look(cagr, sharpe, dd, up=0.0):
    return {"cagr": cagr, "sharpe": sharpe, "max_dd": dd, "cagr_halves": [cagr + up] * 2, "sharpe_halves": [sharpe + up] * 2}


def sheet(**change):
    """모두 넘는 지어낸 결과."""
    table = lambda: {"candidate": look(.08, .60, .18), **{c: look(.07, .50, .20) for c in judge.RIVALS}}
    x = {"main": table(), "cost": table(), "tax": table(), "c3_gap": .001, "c3": {"scale": 81}, "chance": {"probability": .97},
         "p2": {v: {"candidate": {"share": .96}, "C1": {"share": .97}} for v in ("P2a", "P2b")}, "shock_ok": True}
    x["checker"] = {k: {"cagr": v["cagr"], "max_dd": v["max_dd"], "sharpe": v["sharpe"], "after_tax_cagr": v["cagr"]}
                    for k, v in x["main"].items()}
    x.update(change)
    x["gates"] = judge.gates(x)
    return x


class E12Verdict(unittest.TestCase):
    def word(self, x):
        return judge.verdict(judge.gates(x))

    def test_pass(self):
        x = trial.finish(sheet(), False)
        self.assertEqual((x["verdict"], x["raise"]["what"], x["raise"]["real_money"]), ("합격", "구성안", "낼 수 있음"))
        self.assertIn("1.00%p 더 벌었다", x["headline"][0])
        self.assertNotIn("60·40", x["headline"][0])
        self.assertIn("내지 않음", trial.finish(sheet(shock_ok=False), False)["raise"]["real_money"])

    def test_each_gate_can_fail(self):
        def broken(run, who, **kw):
            t = copy.deepcopy(sheet()[run])
            t[who].update(kw)
            return {run: t}
        bad = {"P1": broken("main", "candidate", max_dd=.25),
               "P2": {"p2": {"P2a": {"candidate": {"share": .96}}, "P2b": {"candidate": {"share": .9495}}}},
               "P3": broken("main", "C2", sharpe=.551), "P4": broken("cost", "C3", sharpe=.60),
               "P5": {"chance": {"probability": .9499}}}
        for k, v in bad.items():
            g = judge.gates(sheet(**v))
            self.assertIs(g[k], False, k)
            self.assertEqual(judge.verdict(g), "불합격")
        self.assertIs(judge.gates(sheet(**broken("tax", "C1", sharpe=.7)))["P4"], False)
        self.assertIs(judge.gates(sheet(**broken("main", "C1", sharpe_halves=[.6, .1])))["P3"], False)   # 앞이 같으면 못 넘음
        v = copy.deepcopy(sheet()["checker"])
        v["candidate"]["cagr"] += .0006
        self.assertIs(judge.gates(sheet(checker=v))["P6"], False)

    def test_hold(self):
        for x in (sheet(checker=None), sheet(c3_gap=.011), sheet(p2={}), sheet(tax=None)):
            self.assertEqual(self.word(x), "보류")
        self.assertEqual(self.word(sheet(c3_gap=.009)), "합격")
        x = trial.missing("2008년 값이 없다", False)
        self.assertEqual((x["verdict"], x["raise"]["what"], x["raise"]["days_to_fill"]), ("보류", "올리지 않음", 60))
        self.assertIn("2008년", judge.report(x))

    def test_sixty_forty_breach_is_first(self):
        p2 = {v: {"candidate": {"share": .97}, "C1": {"share": s}} for v, s in (("P2a", .967), ("P2b", .868))}
        x = trial.finish(sheet(p2=p2), False)
        self.assertIn("60·40이 손실 한도를 넘는다: P2b 13.2%(한도 5%)", x["headline"][0])
        self.assertNotIn("P2a", x["headline"][0])

    def test_on_fail_choice(self):
        x = sheet(chance={"probability": .1})
        plain, less = trial.finish(dict(x), False)["raise"], trial.finish(dict(x), True)["raise"]
        self.assertEqual(plain["weights"], {"SPY": .3, "VTI": .3, "AGG": .2, "BND": .2})
        self.assertAlmostEqual(less["weights"]["SPY"], .243)
        self.assertAlmostEqual(less["weights"]["KRW_CASH"], .19)
        self.assertAlmostEqual(sum(less["weights"].values()), 1)
        self.assertEqual(judge.raise_what("불합격", True, 100, None)["what"], "단순한 60·40")

    def test_cells(self):
        me, r = look(.08, .6, .18), {"C1": look(.0769, .56, .2001), "C2": look(.0831, .66, .159), "C3": look(.07, .5, .19, up=.2)}
        ci = {c: {"cagr": [-.01, .02], "sharpe": [.01, .02], "max_dd": [-.05, -.01]} for c in r}
        c = judge.cells(me, r, ci)
        self.assertEqual([v["word"] for v in c["C1"].values()], ["이김", "비슷함", "이김"])
        self.assertEqual([v["word"] for v in c["C2"].values()], ["짐", "짐", "짐"])
        self.assertEqual([v["word"] for v in c["C3"].values()], ["비슷함"] * 3)   # 앞·뒤가 높지 않으면 이김이 아니다
        self.assertIn("우연과 구분 안 됨", c["C1"]["수익"]["note"])
        self.assertEqual(c["C1"]["낙폭"]["ci"], [.01, .05])

    def test_whole_run_on_made_up_prices(self):
        x = trial.run_all(P, synth.TRIALS, scale=True, count=2, draws=50)
        self.assertEqual((len(x["cells"]), len(x["cells_usd"]), len(x["windows"]), len(x["p2"])), (3, 3, 4, 7))
        self.assertIs(x["gates"]["P6"], None)
        self.assertEqual(x["chance"]["trials"], 65)
        self.assertIsNone(x["windows"][3]["krw_fx_shock"])
        text = judge.report(x)
        self.assertTrue(text.startswith(x["headline"][0]) and "C1보다 원화로" in x["headline"][0] and "묶인 주 수" in text)
        json.dumps(x, ensure_ascii=False)


def leaves(x, at=()):
    for k, v in x.items():
        yield from leaves(v, at + (k,)) if isinstance(v, dict) else [(at + (k,), v)]


class E13Lock(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.s = copy.deepcopy(S)
        x = self.s["subjects"]
        self.files = {k: os.path.join(d.name, k) for k in lock.KEYS}
        self.lock, self.out = os.path.join(d.name, "lock.json"), os.path.join(d.name, "result")
        self.put("data", TEXT)
        self.s["data"]["sha256"] = panel.sha256(self.files["data"])
        self.doc = dict(copy.deepcopy(self.s), locked=True)
        self.doc["on_fail"]["scaled_down"] = False
        self.text = "\n".join(rules.snippets(self.s)) + "\n줄인 안은 쓰지 않는다"
        self.put("rules_md", self.text)
        self.put("rules_json", self.doc)
        self.put("selected", {"weights": {k: v * 100 for k, v in x["portfolio"].items()}, "role": x["roles"],
                              "price_source": x["price_source"]})
        self.put("trials", {"sharpes": synth.TRIALS})

    def put(self, name, x):
        with open(self.files.get(name, name), "w", encoding="utf-8") as f:
            f.write(x if isinstance(x, str) else json.dumps(x, ensure_ascii=False))

    def get(self, path):
        with open(path, encoding="utf-8") as f:
            return f.read()

    def seal(self):
        self.put(self.lock, dict(lock.hashes(self.files), new_trials=0))

    def test_opens_only_with_matching_lock(self):
        with self.assertRaisesRegex(lock.Locked, "잠금 파일이 없다"):
            lock.open_locked(self.files, self.lock, self.s)
        self.seal()
        held, p = lock.open_locked(self.files, self.lock, self.s)
        self.assertEqual((held["scaled_down"], len(p["week_last_day"])), (False, 1028))
        for k in lock.KEYS:
            old = self.get(self.files[k])
            self.put(k, old + "\n")
            with self.assertRaisesRegex(lock.Locked, k):
                lock.check(self.files, self.lock, self.s)
            self.put(k, old)
        x = json.loads(self.get(self.lock))
        for bad in (dict(x, code="0"), {k: v for k, v in x.items() if k != "new_trials"}):
            self.put(self.lock, bad)
            with self.assertRaises(lock.Locked):
                lock.check(self.files, self.lock, self.s)
        self.put("rules_json", dict(self.doc, locked=False))
        self.seal()
        with self.assertRaisesRegex(lock.Locked, "초안"):
            lock.check(self.files, self.lock, self.s)

    def test_any_changed_number_stops(self):
        rules.compare(self.text, self.doc, s=self.s)
        n = 0
        for at, v in leaves(self.s):
            if isinstance(v, (bool, str)):
                continue
            doc = copy.deepcopy(self.doc)
            x = doc
            for k in at[:-1]:
                x = x[k]
            x[at[-1]] = [v[0], v[0], v[0]] if isinstance(v, list) else v + 1
            with self.assertRaises(rules.RuleError, msg=at):
                rules.compare(self.text, doc, s=self.s)
            n += 1
        self.assertGreater(n, 60)
        for x in rules.snippets(self.s):         # 글의 숫자
            i = next((j for j, ch in enumerate(x) if ch.isdigit()), None)
            if i is not None:
                bad = x[:i] + str((int(x[i]) + 1) % 10) + x[i + 1:]
                with self.assertRaises(rules.RuleError, msg=x):
                    rules.compare(self.text.replace(x, bad), self.doc, s=self.s)
        s = copy.deepcopy(self.s)                # 코드의 숫자
        s["loss_rules"]["step_up"] = .5
        with self.assertRaises(rules.RuleError):
            rules.compare(self.text, self.doc, s=s)

    def test_scaled_down_must_match_text(self):
        doc = copy.deepcopy(self.doc)
        doc["on_fail"]["scaled_down"] = True
        with self.assertRaises(rules.RuleError):
            rules.compare(self.text, doc, s=self.s)
        self.assertTrue(rules.compare(self.text.replace("쓰지 않는다", "쓴다"), doc, s=self.s)["scaled_down"])
        doc["on_fail"]["scaled_down"] = "yes"
        with self.assertRaises(rules.RuleError):
            rules.compare(self.text, doc, s=self.s)

    def test_command_stops_without_lock(self):
        args = [y for k in lock.KEYS for y in (f"--{k.replace('_', '-')}", self.files[k])]
        err = io.StringIO()
        with redirect_stderr(err), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(["run", *args, "--out", self.out]), 2)
        self.assertIn("잠금 파일이 없다", err.getvalue())
        self.assertEqual((out.getvalue(), os.path.exists(self.out + ".json")), ("", False))

    def test_real_data_hash_needs_lock(self):
        from unittest import mock
        with mock.patch.dict(S["data"], sha256=panel.sha256(self.files["data"])):
            with self.assertRaises(panel.NeedLock):
                panel.load(self.files["data"], S["data"]["sha256"])
            with self.assertRaises(panel.NeedLock):
                panel.parse(TEXT)


if __name__ == "__main__":
    unittest.main()
