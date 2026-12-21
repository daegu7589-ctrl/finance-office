import json, os, tempfile, unittest
from finance.safety import sanity, risk_clamp, ledger, scorecard, budget


class TestSanity(unittest.TestCase):
    def base(self):
        return [
            {"id": "A", "quantity": 10, "market_value": 600.0, "cost_basis": 500, "asset_class": "etf", "as_of": "2026-12-18"},
            {"id": "B", "quantity": 5, "market_value": 400.0, "cost_basis": 380, "asset_class": "bond", "as_of": "2026-12-18"},
        ]

    def test_clean_reports_all_passed(self):
        r = sanity.check(self.base(), 1000.0)
        self.assertEqual(r["verdict"], "CLEAN")
        self.assertEqual(len(r["passed"]), 7)
        self.assertEqual(r["reconciliation"]["difference"], 0)

    def test_recon_blocking_and_contaminates(self):
        r = sanity.check(self.base(), 900.0)
        self.assertEqual(r["verdict"], "BLOCKING")
        self.assertTrue(all(f["contaminates"] for f in r["flags"]))

    def test_missing_cost_is_flag_not_block(self):
        h = self.base(); h[0]["cost_basis"] = None
        self.assertEqual(sanity.check(h, 1000.0)["verdict"], "FLAGS")

    def test_temporal_stale_dup_magnitude(self):
        h = self.base()
        h[0]["first_funded"] = "2026-12-19"
        h[1]["as_of"] = "2026-12-01"
        h[0]["return_pct"] = 500
        h.append({"id": "C", "quantity": 1, "market_value": 0.0, "cost_basis": 0, "asset_class": "equity",
                  "as_of": "2026-12-18", "parent_id": "A"})
        checks = {f["check"] for f in sanity.check(h, 1000.0)["flags"]}
        self.assertTrue({"temporal", "staleness", "duplication", "magnitude"} <= checks)

    def test_does_not_modify_input(self):
        h = self.base(); before = json.dumps(h)
        sanity.check(h, 900.0)
        self.assertEqual(before, json.dumps(h))


class TestClamp(unittest.TestCase):
    meta = {"CORE": {"role": "core", "group": "equity"}, "S1": {"role": "satellite", "group": "equity"},
            "S2": {"role": "satellite", "group": "bond"}}

    def test_item_cap_to_cash_and_total_kept(self):
        L = risk_clamp.Limits(max_core_item=0.5, max_satellite_item=0.1)
        r = risk_clamp.apply({"CORE": 0.7, "S1": 0.2, "S2": 0.1}, self.meta, L)
        self.assertAlmostEqual(r["weights"]["CORE"], 0.5)
        self.assertAlmostEqual(r["weights"]["S1"], 0.1)
        self.assertAlmostEqual(r["weights"]["CASH"], 0.3)
        self.assertAlmostEqual(sum(r["weights"].values()), 1.0)
        self.assertEqual(len(r["events"]), 2)

    def test_never_increases(self):
        L = risk_clamp.Limits(max_group={"equity": 0.5}, max_volatility=0.08, halve_drawdown=0.08, stop_drawdown=0.12)
        w0 = {"CORE": 0.4, "S1": 0.1, "S2": 0.1}
        r = risk_clamp.apply(w0, self.meta, L, drawdown=0.09, vol=0.1)
        for k, v in w0.items():
            self.assertLessEqual(r["weights"][k], v + 1e-12)

    def test_halve_then_stop(self):
        L = risk_clamp.Limits(halve_drawdown=0.08, stop_drawdown=0.12)
        r = risk_clamp.apply({"CORE": 0.6, "S1": 0.1}, self.meta, L, drawdown=0.09)
        self.assertAlmostEqual(r["weights"]["S1"], 0.05)
        r2 = risk_clamp.apply({"CORE": 0.6, "S1": 0.1}, self.meta, L, drawdown=0.13)
        self.assertTrue(r2["halted"]); self.assertEqual(list(r2["weights"]), ["CASH"])

    def test_bad_order_and_negative(self):
        with self.assertRaises(ValueError):
            risk_clamp.Limits(halve_drawdown=0.12, stop_drawdown=0.08)
        with self.assertRaises(ValueError):
            risk_clamp.apply({"S1": -0.1}, self.meta, risk_clamp.Limits())

    def test_core_floor_alert_only(self):
        L = risk_clamp.Limits(max_core_item=0.3, core_floor=0.6)
        r = risk_clamp.apply({"CORE": 0.7, "S1": 0.1}, self.meta, L)
        self.assertAlmostEqual(r["weights"]["CORE"], 0.3)
        self.assertTrue(r["alerts"])


class TestLedger(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(); self.L = ledger.Ledger(self.d)

    def test_chain_and_tamper(self):
        self.L.append("decision", {"mp": "income", "v": 1})
        self.L.append("decision", {"mp": "income", "v": 2})
        self.assertEqual(len(self.L.replay()), 2)
        p = os.path.join(self.d, "records", "00000000.json")
        with open(p, encoding="utf-8") as f:
            rec = json.load(f)
        rec["payload"]["v"] = 9
        with open(p, "w", encoding="utf-8") as f:
            json.dump(rec, f)
        with self.assertRaises(ledger.LedgerError):
            self.L.replay()

    def test_gap_refused(self):
        self.L.append("a", {}); self.L.append("b", {})
        os.remove(os.path.join(self.d, "records", "00000000.json"))
        with self.assertRaises(ledger.LedgerError):
            self.L.replay()

    def test_halt_on_error_and_resume_needs_ref(self):
        def boom():
            raise RuntimeError("x")
        with self.assertRaises(RuntimeError):
            ledger.run_step(self.L, "exec", boom)
        self.assertTrue(self.L.is_halted())
        with self.assertRaises(ledger.Halted):
            self.L.append("decision", {})
        with self.assertRaises(ledger.LedgerError):
            self.L.resume("")
        self.L.resume("approvals/2026-12-20-resume.json")
        self.L.append("decision", {})

    def test_reconcile_mismatch_halts(self):
        d = ledger.reconcile({"A": 10}, {"A": 9}, self.L)
        self.assertIn("A", d); self.assertTrue(self.L.is_halted())


class TestScorecard(unittest.TestCase):
    def test_brier_pending_and_skill(self):
        f = [{"p": 0.9, "outcome": 1, "due": "2026-12-01"}, {"p": 0.1, "outcome": 0, "due": "2026-12-01"},
             {"p": 0.8, "outcome": 1, "due": "2026-12-01"}, {"p": 0.5, "outcome": None, "due": "2027-06-01"}]
        r = scorecard.brier(f, "2026-12-20")
        self.assertEqual(r["n"], 3); self.assertEqual(r["pending"], 1); self.assertTrue(r["beats_baseline"])

    def test_spearman_and_min_sample(self):
        self.assertAlmostEqual(scorecard.spearman([1, 2, 3], [10, 20, 30]), 1.0)
        self.assertAlmostEqual(scorecard.spearman([1, 2, 3], [30, 20, 10]), -1.0)
        big = [(i, i * 0.01) for i in range(12)]
        r = scorecard.rank_ic({"d1": big, "d2": big, "d3": big[:5]})
        self.assertEqual(r["dates"], 2); self.assertEqual(r["skipped_small_sample"], ["d3"])

    def test_hit_slug_vs_bench(self):
        c = [{"direction": 1, "ret": 0.10, "bench": 0.12, "due": "2026-12-01"},
             {"direction": 1, "ret": 0.20, "bench": 0.12, "due": "2026-12-01"}]
        r = scorecard.hit_slug(c, "2026-12-20")
        self.assertEqual(r["hit_rate"], 0.5); self.assertAlmostEqual(r["slugging"], 4.0)


class TestBudget(unittest.TestCase):
    def test_levels_and_allow(self):
        e = [{"at": "2026-12-01T00:00:00Z", "session": "s1", "krw": 500000},
             {"at": "2026-12-02T00:00:00Z", "session": "s2", "krw": 350000},
             {"at": "2026-11-30T00:00:00Z", "session": "s0", "krw": 999999}]
        st = budget.status(e, "2026-12")
        self.assertEqual(st["level"], "WARN"); self.assertEqual(st["total_krw"], 850000)
        self.assertIn("s1", st["sessions_over_cap"])
        ok, why = budget.allow_session(e, "2026-12", "s3", 200000, session_cap=500000)
        self.assertFalse(ok); self.assertIn("S5", why)
        ok, _ = budget.allow_session(e, "2026-12", "s3", 10000)
        self.assertTrue(ok)


class TestClampV5(unittest.TestCase):
    meta = {"SPY": {"role": "core"}, "QQQ": {"role": "core"}, "AAPL": {"role": "satellite"}, "S2": {"role": "satellite"}}
    lt = {"SPY": {"AAPL": 0.07, "MSFT": 0.06}, "QQQ": {"AAPL": 0.09, "MSFT": 0.08}}

    def test_core_item_default_30(self):
        r = risk_clamp.apply({"SPY": 0.5, "QQQ": 0.1}, self.meta, risk_clamp.Limits())
        self.assertAlmostEqual(r["weights"]["SPY"], 0.30)
        self.assertAlmostEqual(r["weights"]["CASH"], 0.20)

    def test_lookthrough_cuts_satellite_first(self):
        w = {"SPY": 0.3, "QQQ": 0.3, "AAPL": 0.1}
        r = risk_clamp.apply(w, self.meta, risk_clamp.Limits(), lookthrough=self.lt)
        ex = risk_clamp.exposures(r["weights"], self.lt, "CASH")
        self.assertLessEqual(sum(ex["AAPL"].values()), 0.10 + 1e-9)
        self.assertAlmostEqual(r["weights"]["SPY"], 0.3)   # 코어는 그대로
        self.assertAlmostEqual(r["weights"]["AAPL"], 0.052)  # 0.1 - (0.148-0.10)
        self.assertAlmostEqual(sum(r["weights"].values()), 0.7)

    def test_lookthrough_cuts_core_when_no_satellite(self):
        lt = {"SPY": {"AAPL": 0.25}, "QQQ": {"AAPL": 0.25}}
        r = risk_clamp.apply({"SPY": 0.3, "QQQ": 0.3}, self.meta, risk_clamp.Limits(), lookthrough=lt)
        ex = risk_clamp.exposures(r["weights"], lt, "CASH")
        self.assertAlmostEqual(sum(ex["AAPL"].values()), 0.10)
        self.assertTrue(all(e["limit"] != "stop_drawdown" for e in r["events"]))

    def test_governor_down_fast_up_slow(self):
        L = risk_clamp.Limits(max_volatility=0.15, halve_drawdown=0.16, stop_drawdown=0.25)
        g = risk_clamp.governor(None, L, vol=0.30)
        self.assertAlmostEqual(g["book"], 0.5)                    # 바로 내림
        g = risk_clamp.governor(g, L, vol=0.12)
        self.assertAlmostEqual(g["book"], 0.75)                   # 한 단계만 올림
        g = risk_clamp.governor(g, L, vol=0.12, drawdown=0.17)
        self.assertEqual((g["book"], g["satellite"]), (0.75, 0.5))  # 절반 축소선 아래에선 안 올림
        g = risk_clamp.governor(g, L, vol=0.12, drawdown=0.10)
        self.assertEqual((g["book"], g["satellite"]), (1.0, 0.75))

    def test_governor_after_stop_restarts_from_zero(self):
        L = risk_clamp.Limits(max_volatility=0.08, halve_drawdown=0.08, stop_drawdown=0.12)
        g = risk_clamp.governor(None, L, halted=True)
        self.assertEqual(g, {"book": 0.0, "satellite": 0.0})
        g = risk_clamp.governor(g, L, vol=0.05)
        self.assertEqual(g, {"book": 0.25, "satellite": 0.25})

    def test_apply_with_governor_shrinks_only(self):
        w0 = {"SPY": 0.3, "QQQ": 0.3, "S2": 0.1}
        r = risk_clamp.apply(w0, self.meta, risk_clamp.Limits(), gov={"book": 0.5, "satellite": 0.5})
        for k, v in w0.items():
            self.assertLessEqual(r["weights"][k], v)
        self.assertAlmostEqual(r["weights"]["S2"], 0.025)
        self.assertAlmostEqual(sum(r["weights"].values()), 0.7)

    def test_stop_still_all_cash(self):
        L = risk_clamp.Limits(halve_drawdown=0.08, stop_drawdown=0.12)
        r = risk_clamp.apply({"SPY": 0.3, "S2": 0.1}, self.meta, L, drawdown=0.13)
        self.assertTrue(r["halted"]); self.assertEqual(list(r["weights"]), ["CASH"])


if __name__ == "__main__":
    unittest.main()
