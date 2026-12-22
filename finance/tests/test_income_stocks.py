"""인컴 3판: 고르기·살피기·팔기 규칙과 구성, 꺼내 쓰기 시험."""
import datetime as dt
import json
import os
import unittest

from finance.engine import income_rules as ir
from finance.engine import income_stocks as inc

ROOT = os.path.join(os.path.dirname(__file__), "..", "..")


def load(path):
    with open(os.path.join(ROOT, path), encoding="utf-8") as f:
        return json.load(f)


RULES = load("finance/ips/ips_v3_income.json")
DATA = load("finance/ips/income_candidates_20261222.json")
CANDS = DATA["candidates"]
COV = {tuple(k.split("|")): v for k, v in DATA["cov"].items()}
RESULT = load("docs/results/20261222_income_stocks.json")


def good(**change):
    f = dict(yld=5.0, ret_1y=3.0, dd_3y=-10.0, yld_rel=1.0, vol_3y=20.0, years_since_cut=None, type=None,
             size_eok=50000, kind="general", cover_ni=1.5, cover_fcf=1.5, cover_ocf=None, cover_worst=1.2)
    f.update(change)
    return f


class EntryTest(unittest.TestCase):
    def test_healthy_company_gets_full_limit(self):
        self.assertEqual(ir.entry(good(), RULES), (0.08, []))

    def test_one_warning_halves_limit_and_two_block(self):
        self.assertEqual(ir.entry(good(vol_3y=30.0), RULES)[0], 0.04)
        self.assertEqual(ir.entry(good(vol_3y=30.0, dd_3y=-36.0), RULES)[0], 0)

    def test_each_failure_blocks_with_a_reason(self):
        for change in (dict(yld=3.4), dict(size_eok=9999), dict(size_eok=None), dict(years_since_cut=6.9),
                       dict(cover_fcf=1.19), dict(cover_ni=0.99), dict(cover_worst=0.99), dict(cover_worst=None),
                       dict(type="MLP"), dict(type="PREFERRED"), dict(ret_1y=None)):
            limit, why = ir.entry(good(**change), RULES)
            self.assertEqual(limit, 0, change)
            self.assertTrue(why, change)

    def test_kind_decides_which_cover_is_used(self):
        self.assertEqual(ir.entry(good(kind="finance", cover_fcf=-9), RULES)[0], 0.08)
        self.assertEqual(ir.entry(good(kind="reit", cover_ni=0.4, cover_ocf=1.3), RULES)[0], 0.08)
        self.assertEqual(ir.entry(good(kind="reit", cover_ocf=1.1), RULES)[0], 0)


class HoldTest(unittest.TestCase):
    def test_price_fall_alone_never_sells(self):
        state, urgent, _ = ir.hold(good(ret_1y=-40, dd_3y=-50, yld_rel=2, vol_3y=45, yld=9), RULES)
        self.assertEqual((state, urgent), (ir.REDUCE, False))

    def test_short_cover_sells_only_when_repeated_on_new_reports(self):
        self.assertEqual(ir.hold(good(cover_fcf=0.8), RULES)[0], ir.REDUCE)
        self.assertEqual(ir.hold(good(cover_fcf=0.8, short_checks=1), RULES)[0], ir.OUT)
        self.assertEqual(ir.hold(good(cover_fcf=0.8, short_checks=1, new_report=False), RULES)[0], ir.REDUCE)

    def test_selling_bar_is_lower_than_buying_bar(self):
        f = good(cover_fcf=1.1, cover_ni=0.5, cover_worst=0.9, short_checks=5)
        self.assertEqual(ir.entry(f, RULES)[0], 0)
        self.assertEqual(ir.hold(f, RULES)[0], ir.GOOD)

    def test_missing_cover_is_watched_not_sold(self):
        self.assertEqual(ir.hold(good(cover_fcf=None, short_checks=5), RULES)[0], ir.WATCH)

    def test_delisting_is_urgent_and_merger_is_not(self):
        self.assertEqual(ir.hold(good(), RULES, ["상장폐지 결정"])[:2], (ir.OUT, True))
        self.assertEqual(ir.hold(good(), RULES, ["합병으로 사라짐"])[:2], (ir.OUT, False))

    def test_news_sells_and_urgency_follows_rules(self):
        m = RULES["monitor"]
        calm = [n for n in m["out_news"] if n not in m["urgent_news"]][0]
        self.assertEqual(ir.hold(good(), RULES, [calm])[:2], (ir.OUT, False))
        self.assertEqual(ir.hold(good(), RULES, [m["urgent_news"][0]])[:2], (ir.OUT, True))
        self.assertEqual(ir.hold(good(ret_1y=-40, dd_3y=-50, vol_3y=45), RULES, [calm])[:2], (ir.OUT, True))

    def test_unknown_news_is_refused(self):
        with self.assertRaises(ValueError):
            ir.hold(good(), RULES, ["소문"])

    def test_states_in_between(self):
        self.assertEqual(ir.hold(good(), RULES)[0], ir.GOOD)
        self.assertEqual(ir.hold(good(vol_3y=31), RULES)[0], ir.WATCH)
        self.assertEqual(ir.hold(good(vol_3y=None), RULES)[0], ir.WATCH)


class TradeTest(unittest.TestCase):
    today = dt.date(2026, 12, 22)

    def test_normal_sale_waits_for_the_ex_date(self):
        ex = dt.date(2027, 2, 9)
        self.assertEqual(ir.sell_day(self.today, ex, False, RULES)[0], ex)

    def test_urgent_or_too_far_sells_now(self):
        self.assertEqual(ir.sell_day(self.today, dt.date(2027, 2, 9), True, RULES)[0], self.today)
        self.assertEqual(ir.sell_day(self.today, dt.date(2027, 12, 29), False, RULES)[0], self.today)

    def test_unknown_or_past_ex_date(self):
        self.assertEqual(ir.sell_day(self.today, None, False, RULES)[0], dt.date(2027, 1, 21))
        with self.assertRaises(ValueError):
            ir.sell_day(self.today, dt.date(2026, 12, 1), False, RULES)

    def test_merger_sells_before_the_last_trading_day(self):
        ex, last = dt.date(2027, 2, 9), dt.date(2027, 1, 29)
        self.assertEqual(ir.sell_day(self.today, ex, False, RULES, last)[0], dt.date(2027, 1, 19))
        self.assertEqual(ir.sell_day(self.today, ex, False, RULES, dt.date(2026, 12, 24))[0], self.today)
        self.assertEqual(ir.sell_day(self.today, ex, False, RULES, dt.date(2027, 6, 1))[0], ex)

    def test_first_interim_dividend_does_not_inflate_yield(self):
        self.assertAlmostEqual(ir.regular_yield(5250, 3500, 2, 1, 100000), 3.5)
        self.assertAlmostEqual(ir.regular_yield(2400, 2300, 4, 4, 100000), 2.4)

    def test_no_gap(self):
        self.assertTrue(ir.no_gap(1000, 10, 500, 20))
        self.assertFalse(ir.no_gap(1000, 10, 500, 19))

    def test_trims_only_what_is_over(self):
        w = {c["id"]: 0 for c in CANDS}
        a, b = [c["id"] for c in CANDS if c["country"] == "KR"][:2]
        w[a], w[b] = 0.11, 0.10
        self.assertEqual([x for x in ir.trims(w, CANDS, RULES) if x[0] in (a, b)], [(a, "한 회사 비중이 넘침")])


class BuildTest(unittest.TestCase):
    def test_saved_result_is_reproduced_and_keeps_every_limit(self):
        got = inc.report(CANDS, RULES, COV)
        self.assertEqual(json.loads(json.dumps(got)), RESULT)
        self.assertEqual(inc.violations(got["weights"], CANDS, RULES), [])
        self.assertGreaterEqual(got["yield_pct"], 5.5)

    def test_target_follows_base_rate_upward_only(self):
        r = json.loads(json.dumps(RULES))
        r["target"]["base_rate_pct"] = 4.0
        self.assertEqual(inc.target_yield(r), 6.0)
        r["target"]["base_rate_pct"] = 2.0
        self.assertEqual(inc.target_yield(r), 5.5)

    def test_impossible_target_is_an_error(self):
        r = json.loads(json.dumps(RULES))
        r["target"]["min_yield_pct"] = 12
        with self.assertRaises(ValueError):
            inc.build(CANDS, r, COV, tries=1, steps=300)

    def test_bad_candidates_are_refused(self):
        with self.assertRaises(ValueError):
            inc.check_candidates([CANDS[0], CANDS[0]])
        with self.assertRaises(ValueError):
            inc.check_candidates([dict(CANDS[0], pay=[[4, 0.5]])])


class RefillTest(unittest.TestCase):
    def check(self, held, gone, got, cands):
        by = {c["id"]: c for c in cands}
        self.assertAlmostEqual(sum(got["weights"].values()) + got["cash"], sum(held.values()), 6)
        self.assertNotIn(gone, got["weights"])
        for k, v in held.items():
            if k != gone:
                self.assertGreaterEqual(got["weights"][k], v - 1e-6)
        sector, us = {}, 0
        for k, v in got["weights"].items():
            sector[by[k]["sector"]] = sector.get(by[k]["sector"], 0) + v
            us += v if by[k]["country"] == "US" else 0
        self.assertLessEqual(max(sector.values()), 0.30 + 1e-6)
        self.assertLessEqual(us, 0.85 + 1e-6)
        for k in got["bought"]:
            self.assertLessEqual(got["weights"][k], inc.limit(by[k], RULES) + 1e-6)
        if got["income_change_pp"] < 0:
            self.assertTrue(any("줄어듦" in n for n in got["notes"]))

    def test_every_company_can_be_replaced(self):
        w = RESULT["weights"]
        for gone in w:
            got = inc.refill(w, gone, CANDS, RULES, COV)
            self.check(w, gone, got, CANDS)
            self.assertAlmostEqual(got["cash"], 0, 6, gone)
            self.assertGreater(got["income_change_pp"], -0.25, gone)

    def test_drifted_prices_and_new_warnings_do_not_stop_it(self):
        w = dict(RESULT["weights"])
        w["MO"] += 0.015
        w["VZ"] -= 0.015
        cands = [dict(c, yld=c["yld"] / 1.05, limit=0.04 if c["id"] == "FIBK" else c["limit"]) for c in CANDS]
        got = inc.refill(w, "HPQ", cands, RULES, COV)
        self.check(w, "HPQ", got, cands)
        self.assertNotIn("MO", got["bought"])
        self.assertNotIn("FIBK", got["bought"])

    def test_stop_buy_is_respected_and_cash_is_the_last_resort(self):
        w = RESULT["weights"]
        everyone = [c["id"] for c in CANDS]
        got = inc.refill(w, "030200", CANDS, RULES, COV, stop_buy=everyone)
        self.assertEqual(got["bought"], {})
        self.assertAlmostEqual(got["cash"], w["030200"])
        self.assertTrue(any("현금" in n for n in got["notes"]))

    def test_unknown_company_is_an_error(self):
        with self.assertRaises(ValueError):
            inc.refill(RESULT["weights"], "없음", CANDS, RULES, COV)


class PayoutTest(unittest.TestCase):
    def test_first_year_pays_nothing_then_last_years_income(self):
        got = inc.payouts([1.0] * 12 + [2.0] * 12 + [0.0] * 12)
        self.assertEqual(got[:12], [0.0] * 12)
        self.assertEqual(got[12:24], [1.0] * 12)
        self.assertEqual(got[24:], [2.0] * 12)

    def test_account_never_goes_negative(self):
        cash = RESULT["received_by_month_per_100"] * 5
        balance = 0
        for a, b in zip(cash, inc.payouts(cash)):
            balance += a - b
            self.assertGreaterEqual(balance, -1e-9)

    def test_first_year_needs_purchase_before_the_ex_month(self):
        c = [dict(id="A", yld=6.0, pay=[[4, 1.0, 4]])]
        self.assertEqual(inc.first_year({"A": 1.0}, c, 11), 6.0)
        self.assertEqual(inc.first_year({"A": 1.0}, c, 12), 0)
        self.assertEqual(inc.first_year({"A": 1.0}, c, 2), 0)
        self.assertEqual(inc.first_year({"A": 1.0}, c, 5), 6.0)


if __name__ == "__main__":
    unittest.main()
