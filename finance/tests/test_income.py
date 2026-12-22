import unittest

from finance.engine import backtest as B
from finance.engine import data, income
from finance.tests.test_engine import IPS, raw


class Payout(unittest.TestCase):
    def test_flat_market_loses_exactly_what_is_paid(self):
        r = income.payout([5.0] * 13, set(range(1, 13)), .12, .12)
        self.assertAlmostEqual(r["left"], 0.88)
        self.assertAlmostEqual(r["paid_per_year"], 0.12)

    def test_first_payment_is_full_then_low_below_principal(self):
        r = income.payout([1.0] * 4, {1, 2, 3}, .12, .06)
        self.assertAlmostEqual(r["left"], 1 - .01 - .005 - .005)
        self.assertAlmostEqual(r["below_share"], 2 / 3)

    def test_growth_before_payment_counts(self):
        self.assertAlmostEqual(income.payout([1, 1.1], {1}, .12, 0)["left"], 1.09)

    def test_never_pays_more_than_is_left(self):
        r = income.payout([1.0, 0.001, 0.001], {1, 2}, .12, .12)
        self.assertEqual(r["left"], 0.0)

    def test_bad_rates_rejected(self):
        with self.assertRaises(ValueError):
            income.payout([1, 1], {1}, .02, .03)


class Shift(unittest.TestCase):
    def setUp(self):
        self.p = data.build(raw())

    def test_mean_return_moves_to_current_yield_and_source_is_untouched(self):
        before = list(self.p.close["AGG"])
        q = income.shift(self.p, income.drift_to_now(self.p))
        c = q.close["AGG"]
        old = (before[-1] / before[0]) ** (52 / (len(c) - 1))
        want = old * (1 + income.drift_to_now(self.p)["AGG"])
        self.assertAlmostEqual((c[-1] / c[0]) ** (52 / (len(c) - 1)), want)
        self.assertEqual(before, self.p.close["AGG"])
        self.assertEqual(q.close["SPY"], self.p.close["SPY"])

    def test_compare_runs_and_shares_are_ordered(self):
        r = income.compare(self.p, IPS, stop=.12, paths=4)
        for rate in r["paths_by_rate"].values():
            for m in rate.values():
                self.assertGreaterEqual(m["plans"]["연 2%"]["kept"], m["plans"]["연 3%"]["kept"])
                self.assertGreaterEqual(m["plans"]["연 3%, 원금 밑이면 2%"]["left_median"], m["plans"]["연 3%"]["left_median"])


if __name__ == "__main__":
    unittest.main()
