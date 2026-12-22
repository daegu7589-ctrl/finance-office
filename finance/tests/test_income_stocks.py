import copy
import json
import os
import unittest

from finance.engine import income_stocks as S

IPS = os.path.join(os.path.dirname(__file__), "..", "ips")
RULES = json.load(open(os.path.join(IPS, "ips_v3_income.json")))
CANDS = json.load(open(os.path.join(IPS, "income_candidates_20261222.json")))["candidates"]


class IncomeStocks(unittest.TestCase):
    def test_result_keeps_every_rule_and_repeats(self):
        w = S.build(CANDS, RULES)
        self.assertEqual(S.violations(w, CANDS, RULES), [])
        self.assertEqual(w, S.build(list(reversed(CANDS)), RULES))

    def test_target_follows_base_rate(self):
        r = copy.deepcopy(RULES)
        r["target"]["base_rate_pct"] = 2.5
        self.assertAlmostEqual(S.target_yield(r), 4.5)

    def test_impossible_target_stops(self):
        r = copy.deepcopy(RULES)
        r["target"]["base_rate_pct"] = 9
        with self.assertRaises(ValueError):
            S.build(CANDS, r, tries=1, steps=2000)

    def test_violations_are_named(self):
        w = {CANDS[0]["id"]: 1.0}
        self.assertIn("회사 수 부족", S.violations(w, CANDS, RULES))

    def test_monthly_cash_adds_up_to_yield(self):
        w = S.build(CANDS, RULES, tries=1)
        self.assertAlmostEqual(sum(S.monthly(w, CANDS)), S.portfolio_yield(w, CANDS), places=2)

    def test_reserve_even_and_once_a_year(self):
        # 고르게 들어와도 첫 달 배당을 못 받으면 두 달치가 필요하다.
        self.assertAlmostEqual(S.reserve_needed([1.0] * 12), 2.0)
        # 한 해 한 번이면, 받은 직후 달에 시작해 다음 해 그달까지 12달치.
        self.assertAlmostEqual(S.reserve_needed([12.0] + [0.0] * 11), 13.0)

    def test_bad_candidate_is_refused(self):
        c = copy.deepcopy(CANDS)
        c[0]["pay"] = [[1, 0.5]]
        with self.assertRaises(ValueError):
            S.build(c, RULES)


if __name__ == "__main__":
    unittest.main()
