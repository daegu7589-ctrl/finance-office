import json
import os

import unittest

from finance.engine import bond_mix as B

with open(os.path.join(os.path.dirname(__file__), "..", "ips", "ips_v4_income_mix.json"), encoding="utf-8") as f:
    R = json.load(f)


class BondMix(unittest.TestCase):
    def test_today_stays_at_base(self):
        s = B.signals(3.25, 2.50, 3.671, 2.7, 3.1, R)
        self.assertEqual(s, {"base_rate": -1, "slope": 0, "inflation": 1})
        self.assertEqual(B.duration(s, R), 3.0)
        self.assertEqual(B.bond_weight(5.502, 4.09, 3.25, R),
                         {"bond": 0.5, "stock": 0.5, "yield_pct": 4.796, "target_pct": 4.75, "short_pp": 0.0})

    def test_duration_never_leaves_band(self):
        for v in (-1, 1):
            s = dict.fromkeys(("base_rate", "slope", "inflation"), v)
            loud = dict(R, views=dict(R["views"], weight=9.0))
            self.assertEqual(B.duration(s, loud, v), 3.0 + v)

    def test_view_cannot_move_anything_now(self):
        s = {"base_rate": 0, "slope": 0, "inflation": 0}
        self.assertEqual({B.duration(s, R, v) for v in (-1, 0, 1)}, {3.0})

    def test_threshold_edges(self):
        self.assertEqual(B.signals(2.0, 2.0, 3.0, 2.0, 2.3, R), {"base_rate": 0, "slope": 0, "inflation": 1})
        self.assertEqual(B.signals(2.0, 2.25, 3.01, 2.3, 2.0, R), {"base_rate": 1, "slope": 1, "inflation": -1})

    def test_weight_moves_inside_band(self):
        self.assertEqual(B.bond_weight(6.5, 4.0, 3.0, R)["bond"], 0.45)
        self.assertEqual(B.bond_weight(5.0, 4.5, 3.0, R)["bond"], 0.55)

    def test_shortfall_is_reported_not_chased(self):
        r = B.bond_weight(5.502, 4.09, 3.50, R)
        self.assertEqual(r["bond"], 0.45)
        self.assertGreater(r["short_pp"], 0)

    def test_bad_input_stops(self):
        with self.assertRaises(ValueError):
            B.signals(3.25, 2.5, float("nan"), 2.7, 3.1, R)
        with self.assertRaises(ValueError):
            B.duration({"base_rate": 1}, R)
        with self.assertRaises(ValueError):
            B.duration({"base_rate": 0, "slope": 0, "inflation": 0}, R, 2)


if __name__ == "__main__":
    unittest.main()
