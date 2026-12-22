"""구성 합치기와 원화 모의 장부 시험. 기대값은 모두 손으로 계산했다."""
import copy
import json
import os
import tempfile
import unittest

from finance.engine import income_mp as mp
from finance.safety.ledger import LedgerError

CANDS = [
    {"id": "AAA", "country": "US", "yld": 6.0, "after_tax_rate": 0.15, "limit": 0.8, "opinion_limit": 0.8,
     "pay": [[1, 0.5, 1], [7, 0.5, 1]]},
    {"id": "KKK", "country": "KR", "yld": 5.0, "after_tax_rate": 0.154, "pay": [[4, 1.0, 4]]},
    {"id": "FFF", "country": "FR", "currency": "EUR", "yld": 4.0, "after_tax_rate": 0.25, "pay": [[6, 1.0, 1]]},
]
STOCKS = {"AAA": 0.8, "KKK": 0.1, "FFF": 0.1}
RULES = {
    "stock_share": 0.5, "until": "2027-05-31",
    "usd_bonds": [{"id": "UST", "weight": 0.25, "yield_pct": 4.8, "cash_pct": 4.6, "duration": 2.0,
                   "pay_months": [4, 10], "tax_pct": 15.4, "price_ccy": "USD"}],
    "krw_bonds": [{"id": "KB", "weight": 0.25, "yield_pct": 4.0, "cash_pct": 3.0, "duration": 3.0,
                   "pay_months": [12], "tax_pct": 15.4, "price_ccy": "KRW"}],
    "limits": {"us_min": 0.6, "target_pct": 4.75, "usd_bonds": [0.2, 0.3], "krw_bonds": [0.2, 0.3]},
    "opinions": [{"id": "AAA", "max_total": 0.4, "until": "2027-03-31"}],
    "stop_buy": [{"id": "MO", "until": "2026-12-24", "why": "인수 제안"}],
}
DAY = "2026-12-22"
FX = {"USD": {"rate": 1342, "date": "2026-12-22"}}
FREE = {"trade": {"KRW": 0, "USD": 0}, "fx": {"USD": 0}}
PRICES = {"AAA": {"price": 50.5, "ccy": "USD", "date": "2026-12-21"},
          "KKK": {"price": 30000, "ccy": "KRW", "date": "2026-12-22"},
          "UST": {"price": 99.5, "accrued": 0.5, "ccy": "USD", "date": "2026-12-21", "unit": "par100"}}


def moved(day, **prices):
    """day 날짜로 옮긴 가격과 환율."""
    p = {k: dict(v, date=day, price=prices.get(k, v["price"])) for k, v in PRICES.items()}
    return p, {"USD": {"rate": 1342, "date": day}}


class MixTest(unittest.TestCase):
    def test_hand_made_mix(self):
        m = mp.mix(STOCKS, RULES, CANDS)
        self.assertAlmostEqual(m["total"], 1)
        # 0.4x6 + 0.05x5 + 0.05x4 + 0.25x4.8 + 0.25x4 = 5.05, 현금은 채권만 4.6과 3.0
        self.assertAlmostEqual(m["yield_pct"], 5.05)
        self.assertAlmostEqual(m["cash_pct"], 4.75)
        # 2.4x0.85 + 0.25x0.846 + 0.2x0.75 + 1.9x0.846
        self.assertAlmostEqual(m["after_tax_cash_pct"], 4.0089)
        self.assertAlmostEqual(m["us_share"], 0.65)
        self.assertAlmostEqual(m["country"]["FR"], 0.05)
        self.assertAlmostEqual(m["currency"]["EUR"], 0.05)
        self.assertAlmostEqual(m["bond_duration"], 2.5)
        for month, cash in {1: 1.2, 4: 0.25 + 0.575, 6: 0.2, 7: 1.2, 10: 0.575, 12: 0.75, 2: 0}.items():
            self.assertAlmostEqual(m["cash_by_month"][month - 1], cash)
        self.assertEqual(mp.check(m, RULES, CANDS, DAY), {"errors": [], "warnings": []})

    def test_hedged_dollar_bond_counts_as_us_but_not_dollar(self):
        r = copy.deepcopy(RULES)
        r["usd_bonds"][0]["hedged"] = True
        m = mp.mix(STOCKS, r, CANDS)
        self.assertAlmostEqual(m["us_share"], 0.65)
        self.assertAlmostEqual(m["currency"]["USD"], 0.4)

    def test_missing_tax_or_currency_is_refused(self):
        for key in ("after_tax_rate", "currency"):
            c = copy.deepcopy(CANDS)
            del c[2][key]
            with self.assertRaises(ValueError):
                mp.mix(STOCKS, RULES, c)

    def test_each_limit_is_reported(self):
        r = copy.deepcopy(RULES)
        r["usd_bonds"][0]["weight"], r["krw_bonds"][0]["weight"] = 0.15, 0.34
        r["opinions"][0]["max_total"], r["limits"]["target_pct"] = 0.39, 5.5
        r["stop_buy"].append({"id": "KKK", "until": None, "why": "시험"})
        c = copy.deepcopy(CANDS)
        c[0]["opinion_limit"] = 0.7
        text = " / ".join(mp.check(mp.mix(STOCKS, r, c), r, c, DAY)["errors"])
        for word in ("100%가 아님", "미국 몫", "목표", "usd_bonds", "krw_bonds", "AAA 후보 한도", "AAA 사람 의견", "KKK 매수 금지"):
            self.assertIn(word, text)

    def test_expired_opinion_warns_instead_of_failing(self):
        r = copy.deepcopy(RULES)
        r["opinions"][0]["max_total"] = 0.1
        m = mp.mix(STOCKS, r, CANDS)
        self.assertEqual(len(mp.check(m, r, CANDS, "2027-03-31")["errors"]), 1)   # 마지막 날까지는 지킨다
        after = mp.check(m, r, CANDS, "2027-06-01")
        self.assertEqual(after["errors"], [])
        self.assertEqual(len([x for x in after["warnings"] if "다시 정해야 함" in x]), 3)
        self.assertEqual(mp.blocked(r, "2026-12-24"), {"MO"})
        self.assertEqual(mp.blocked(r, "2026-12-25"), set())

    def test_float_edges_do_not_break_limits(self):
        r = copy.deepcopy(RULES)
        r["usd_bonds"] = [dict(r["usd_bonds"][0], id=i, weight=w) for i, w in (("U1", 0.1), ("U2", 0.2))]
        r["krw_bonds"][0]["weight"] = 0.2
        r["limits"]["us_min"] = 0.7
        self.assertGreater(0.1 + 0.2, 0.3)
        self.assertEqual(mp.check(mp.mix(STOCKS, r, CANDS), r, CANDS, DAY)["errors"], [])


class PlanTest(unittest.TestCase):
    def test_hand_made_quantities(self):
        p = mp.plan({"AAA": 0.5, "KKK": 0.3, "UST": 0.2}, PRICES, FX, FREE, DAY, 10_000_000)
        got = {x["id"]: (x["qty"], x["krw"]) for x in p["lines"]}
        # 50.5x1342=67,771원, 30,000원, (99.5+0.5)x1342=134,200원
        self.assertEqual(got, {"AAA": (73, 4947283), "KKK": (100, 3000000), "UST": (14, 1878800)})
        self.assertEqual(p["cash"], 173917)
        self.assertAlmostEqual(sum(x["weight"] for x in p["lines"]) + p["cash_weight"], 1)

    def test_costs_are_taken_from_the_same_money(self):
        px = {"AAA": {"price": 100, "ccy": "USD", "date": DAY}}
        fx = {"USD": {"rate": 1000, "date": DAY}}
        p = mp.plan({"AAA": 1.0}, px, fx, {"trade": {"USD": 0.01}, "fx": {"USD": 0.01}}, DAY, 1_020_100)
        # 한 주 100,000 x 1.01 x 1.01 = 102,010원. 딱 10주
        self.assertEqual((p["lines"][0]["qty"], p["cost_krw"], p["cash"]), (10, 20100, 0))

    def test_float_edge_does_not_lose_a_share(self):
        px = {"K": {"price": 1000, "ccy": "KRW", "date": DAY}}
        self.assertLess(0.29 * 100, 29)
        self.assertEqual(mp.plan({"K": 0.29}, px, {}, FREE, DAY, 100_000)["lines"][0]["qty"], 29)
        self.assertEqual(mp.plan({"K": 0.1 + 0.2}, px, {}, FREE, DAY, 100_000)["lines"][0]["qty"], 30)

    def test_missing_or_old_quotes_are_refused(self):
        for px, fx in [({}, FX), (PRICES, {}),
                       ({"AAA": dict(PRICES["AAA"], date="2026-12-16")}, FX),
                       ({"AAA": dict(PRICES["AAA"], date="2026-12-23")}, FX),
                       ({"AAA": dict(PRICES["AAA"], price=float("nan"))}, FX),
                       (PRICES, {"USD": {"rate": 1342, "date": "2026-12-16"}})]:
            with self.assertRaises(ValueError):
                mp.plan({"AAA": 0.5}, px, fx, FREE, DAY)
        five = {"AAA": dict(PRICES["AAA"], date="2026-12-17")}   # 닷새는 된다
        self.assertTrue(mp.plan({"AAA": 0.5}, five, FX, FREE, DAY)["lines"])

    def test_blocked_name_and_wrong_currency_are_refused(self):
        with self.assertRaises(ValueError):
            mp.plan({"AAA": 0.5}, PRICES, FX, FREE, DAY, stop={"AAA"})
        with self.assertRaises(ValueError):
            mp.plan({"AAA": 0.5}, PRICES, FX, FREE, DAY, trade_ccy={"AAA": "KRW"})


class BookTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, "book.jsonl")
        self.book = mp.Book.open(self.path, DAY, 10_000_000)
        self.book.buy(DAY, {"AAA": 0.5, "KKK": 0.3, "UST": 0.2}, PRICES, FX, FREE)

    def usd(self, day, rate=1342):
        return {"USD": {"rate": rate, "date": day}}

    def test_dividend_tax_fx_and_unpaid(self):
        p = self.book.dividend("2027-01-05", "AAA", "2027-01-05", "2027-01-20", 0.5, "USD", 0.15, self.usd("2027-01-05"))
        # 73주 x 0.5달러 x 1342 = 48,983원, 세금 15%를 떼면 41,635.55원
        self.assertEqual((p["gross_krw"], p["net_krw"], p["estimate"]), (48983, 41635, True))
        before, after = self.book.status("2027-01-19"), self.book.status("2027-01-20")
        self.assertEqual((before["cash"], before["unpaid"]), (173917, 41635))
        self.assertEqual((after["cash"], after["unpaid"], after["saved"]), (173917 + 41635, 0, 41635))

    def test_actual_rate_replaces_estimate(self):
        a = ("AAA", "2027-01-05", "2027-01-20", 0.5, "USD", 0.15)
        self.book.dividend("2027-01-05", *a, self.usd("2027-01-05"))
        with self.assertRaises(ValueError):   # 두 번 적기
            self.book.dividend("2027-01-20", *a, self.usd("2027-01-20", 1400))
        self.book.dividend("2027-01-20", *a, self.usd("2027-01-20", 1400), fix=True)
        self.assertEqual(self.book.status("2027-01-20")["saved"], 43435)   # 73x0.5x1400x0.85
        self.assertEqual(len(self.book.read()), 4)

    def test_only_shares_held_before_ex_date_are_paid(self):
        px, fx = moved("2027-01-05")
        self.book.sell("2027-01-05", "AAA", 73, px, fx, FREE)   # 배당락일에 팔아도 받는다
        p = self.book.dividend("2027-01-05", "AAA", "2027-01-05", "2027-01-20", 0.5, "USD", 0.15, fx)
        self.assertEqual(p["qty"], 73)
        with self.assertRaises(ValueError):
            self.book.dividend("2027-04-05", "AAA", "2027-04-05", "2027-04-20", 0.5, "USD", 0.15, self.usd("2027-04-05"))
        with self.assertRaises(ValueError):   # 산 날이 배당락일이면 못 받는다
            self.book.dividend("2027-04-05", "KKK", DAY, "2027-04-20", 100, "KRW", 0.154)
        with self.assertRaises(ValueError):
            self.book.dividend("2027-04-05", "KKK", "2027-04-05", "2027-04-20", 100, "KRW", 15.4)

    def test_first_and_second_year_withdrawal(self):
        b = self.book
        b.dividend("2027-04-20", "KKK", "2027-04-01", "2027-04-20", 1000, "KRW", 0.154)      # 세후 84,600원
        b.dividend("2027-10-15", "UST", "2027-10-15", "2027-10-15", 2.5, "USD", 0.154, self.usd("2027-10-15"))
        # 14 x 2.5 x 1342 x 0.846 = 39,736.62원
        b.dividend("2027-12-29", "AAA", "2027-12-29", "2028-01-15", 0.5, "USD", 0.15, self.usd("2027-12-29"))
        self.assertEqual((b.withdrawal(2027), b.withdrawal(2028)), (0, (84600 + 39736) // 12))
        with self.assertRaises(ValueError):
            b.withdraw("2027-12-30")
        self.assertEqual(b.withdraw("2028-01-03")["krw"], 10361)
        with self.assertRaises(ValueError):   # 같은 달에 두 번
            b.withdraw("2028-01-31")
        with self.assertRaises(ValueError):   # 이미 꺼내기 시작한 해의 배당은 바꾸지 못한다
            b.dividend("2028-01-04", "KKK", "2027-04-01", "2027-04-20", 1, "KRW", 0.154, fix=True)
        for m in range(2, 13):
            b.withdraw(f"2028-{m:02d}-03")
        s = b.status("2028-12-31")
        self.assertEqual(s["withdrawn"], 12 * 10361)
        self.assertEqual(s["cash"], 173917 + 84600 + 39736 + 41635 - 12 * 10361)
        self.assertEqual(b.withdrawal(2029), 41635 // 12)   # 2028년 1월에 받은 것은 이듬해 몫

    def test_sell_and_buy_do_not_touch_saved_dividends(self):
        self.book.dividend("2027-04-20", "KKK", "2027-04-01", "2027-04-20", 1000, "KRW", 0.154)
        px, fx = moved("2027-05-03", AAA=60)
        cost = {"trade": {"USD": 0.01, "KRW": 0}, "fx": {"USD": 0.01}}
        s = self.book.sell("2027-05-03", "AAA", 3, px, fx, cost)
        self.assertEqual(s["krw"], 236752)   # 3x60x1342=241,560 x 0.99 x 0.99 = 236,752.956
        free = 173917 + 236752
        self.assertEqual(self.book.status("2027-05-03")["free"], free)
        with self.assertRaises(ValueError):
            self.book.buy("2027-05-03", {"KKK": 1.0}, px, fx, cost, amount=free + 1)
        self.assertEqual(self.book.buy("2027-05-03", {"KKK": 1.0}, px, fx, cost)["lines"][0]["qty"], 13)
        for bad in (71, 0, 1.5):
            with self.assertRaises(ValueError):
                self.book.sell("2027-05-03", "AAA", bad, px, fx, cost)

    def test_tampering_is_caught(self):
        self.book.note("2026-12-23", "점검")
        with open(self.path, encoding="utf-8") as f:
            good = f.read()
        lines = good.splitlines(keepends=True)
        self.assertEqual(json.loads(lines[1])["kind"], "buy")
        for bad in (good.replace('"qty": 73', '"qty": 74'), lines[0] + lines[2], lines[0] + lines[1],
                    lines[1] + lines[0] + lines[2], good[:-1], good + "\n", ""):
            self.assertNotEqual(bad, good)
            with open(self.path, "w", encoding="utf-8") as f:
                f.write(bad)
            with self.assertRaises(LedgerError):
                self.book.read()
            with self.assertRaises(LedgerError):   # 깨진 장부에는 덧붙이지도 않는다
                self.book.note("2026-12-24", "x")
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(good)
        self.assertEqual(len(self.book.read()), 3)
        with self.assertRaises(ValueError):   # 지난 날짜로 끼워 넣기
            self.book.note("2026-12-22", "x")
        with self.assertRaises(LedgerError):
            mp.Book.open(self.path, "2026-12-24")



class RuleFileTest(unittest.TestCase):
    """저장된 규칙 파일(ips_v5)로 하는 시험. 한도를 하나씩 어겨 모두 잡히는지 본다."""

    @classmethod
    def setUpClass(cls):
        def read(path):
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        cls.rules = read("finance/ips/ips_v5_income_mix.json")
        cls.data = read(cls.rules["candidates"])
        cls.saved = read("docs/results/20261222_income_portfolio_v5.json")

    def faults(self, change=lambda r: None, stock=None, asof=None):
        r = copy.deepcopy(self.rules)
        change(r)
        cands = self.data["candidates"]
        m = mp.mix(stock or self.saved["stock_weights"], r, cands)
        return " / ".join(mp.check(m, r, cands, DAY, asof)["errors"])

    def test_saved_result_is_reproduced(self):
        self.assertEqual(mp.propose(self.rules, self.data, DAY), self.saved)

    def test_saved_result_has_no_fault(self):
        self.assertEqual(self.faults(asof="2026-12-21"), "")

    def test_bond_limits(self):
        def shares(r, a, b):
            r["usd_bonds"][0]["weight"], r["usd_bonds"][1]["weight"] = a, b
        got = self.faults(lambda r: shares(r, 0.25, 0.0))
        self.assertIn("회사채 한도 넘음 (채권의 100.0%)", got)
        self.assertIn("BBB 한도 넘음 (전체의 13.50%)", got)
        self.assertIn("듀레이션", self.faults(lambda r: r["usd_bonds"][0].update(duration=15)))
        self.assertIn("IBTJ", self.faults(lambda r: r["usd_bonds"][1].update(yield_pct=4.7)))
        self.assertIn("단위", self.faults(lambda r: r["usd_bonds"][0].update(cash_pct=47)))
        self.assertIn("단위", self.faults(lambda r: r["usd_bonds"][0].update(tax_pct=0.15)))
        self.assertIn("적혀 있지 않음", self.faults(lambda r: r["usd_bonds"][0].pop("bbb")))

    def test_target_follows_base_rate(self):
        self.assertEqual(mp.target(self.rules), 4.75)
        self.assertIn("목표 이자율", self.faults(lambda r: r["target"].update(base_rate_pct=3.5)))

    def test_country_band_and_old_data(self):
        s = dict(self.saved["stock_weights"], SNY=0.0)
        s["BMY"] += 0.06
        self.assertIn("FR 주식 폭", self.faults(stock=s))
        self.assertIn("오래됐거나", self.faults(asof="2026-11-16"))
        self.assertIn("뒤임", self.faults(asof="2026-12-23"))

    def test_misspelled_name_is_refused(self):
        r = copy.deepcopy(self.rules)
        r["stop_buy"][0]["id"] = "M0"
        with self.assertRaisesRegex(ValueError, "M0"):
            mp.propose(r, self.data, DAY)

    def test_blocked_name_is_left_out(self):
        self.assertIn("MO", mp.blocked(self.rules, "2030-01-01"))   # 날짜가 없으면 사람이 풀 때까지


class FillTest(unittest.TestCase):
    def test_leftover_buys_the_shortest_line(self):
        px = {i: {"price": p, "ccy": "KRW", "date": DAY} for i, p in (("A", 300), ("B", 190))}
        # 몫은 500씩. 버림으로 A 1주, B 2주를 사고 320이 남는다. A는 반 주를 넘게 모자라 한 주 더 산다.
        plain = mp.plan({"A": 0.5, "B": 0.5}, px, {}, FREE, DAY, 1000)
        full = mp.plan({"A": 0.5, "B": 0.5}, px, {}, FREE, DAY, 1000, fill=True)
        self.assertEqual([x["qty"] for x in plain["lines"]] + [plain["cash"]], [1, 2, 320])
        self.assertEqual([x["qty"] for x in full["lines"]] + [full["cash"]], [2, 2, 20])


if __name__ == "__main__":
    unittest.main()
