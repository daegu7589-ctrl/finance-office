"""신호를 단 60·40 모의 매매. 시세는 모두 지어낸 것이다."""
import copy, io, json, os, tempfile, unittest
from contextlib import redirect_stdout
from datetime import date, datetime, time, timedelta, timezone

from finance.engine import growth_paper as gp
from finance.engine.growth_trial import panel, rules, sim, synth
from finance.safety import ledger as L

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RULES = os.path.join(HERE, "ips", "growth_paper_v1.json")
DOC = gp._json(RULES)
CRASH = [(40, 40, -.09), (41, 41, .12), (42, 42, -.08), (43, 43, .06), (250, 262, -.05)]
P = panel.parse(synth.table(seed=5, crash=CRASH))
K = panel.weeks(P)


def cut(k, n):
    """앞 n주만."""
    return {a: {s: v[:n] for s, v in b.items()} if isinstance(b, dict) else b[:n] for a, b in k.items()}


def row(i, p=P):
    r = {"first": p["week_first_day"][i], "last": p["week_last_day"][i], "rate": p["bok_base_rate_pct"][i], "open": {}, "close": {}, "prev": {}}
    r["monday"] = r["first"]
    for s in (*gp.IDS, "FX"):
        a, b = ("usdkrw_first_day", "usdkrw_last_day") if s == "FX" else (f"{s}_open", f"{s}_close")
        r["open"][s], r["close"][s], r["prev"][s] = p[a][i], p[b][i], p[b][max(0, i - 1)]
    return r


def market(n, p=P):
    """gp.read가 돌려주는 모양의 일봉과 시간봉. 배당은 없다."""
    raw = {"as_of": datetime(2099, 1, 1, tzinfo=timezone.utc), "sha256": {}, "div": {s: {} for s in gp.IDS}, "split": {s: {} for s in gp.IDS},
           "day": {s: {} for s in gp.IDS}, "fx": {}}
    r = row(0, p)                                           # 첫 주의 앞 주말
    f = date.fromisoformat(p["week_first_day"][0]) - timedelta(days=3)
    raw["fx"][datetime.combine(f, time(12), gp.NY)] = r["prev"]["FX"]
    for s in gp.IDS:
        raw["day"][s][f] = (r["prev"][s],) * 3
    for i in range(n):
        m, r = date.fromisoformat(p["week_first_day"][i]), row(i, p)
        for j in range(5):
            d = m + timedelta(days=j)
            for s in gp.IDS:
                o, c = r["open"][s], r["close"][s] if j == 4 else r["open"][s]
                raw["day"][s][d] = (o, c, c)
            raw["fx"][datetime.combine(d, time(12), gp.NY)] = r["close" if j == 4 else "open"]["FX"]
    return raw


def saturday(i, p=P):
    return datetime.combine(date.fromisoformat(p["week_last_day"][i]) + timedelta(days=1), time(1), timezone.utc)


OK = {"doc": DOC, "lock": {"approval": {"ref": "시험", "at": ""}}, "lock_sha": "x", "approved": datetime(2007, 1, 1, tzinfo=timezone.utc)}


class Same(unittest.TestCase):
    def test_every_week_equals_growth_trial(self):
        """여섯 해. 주마다 그때까지의 값만 주고 계산한 것이 한 번에 돌린 네 상품 판과 같다."""
        n = 26 + 312
        k, rows = cut(K, n), [row(i) for i in range(n)]
        big, v = sim.run(k, rules.fallback(), detail=True), sim.vols(k, rules.fallback(), 26)
        c1, made = sim.run(k, rules.comparator("C1"))["navs"], {x["decided"]: x for x in big["log"]}
        halt = k["dates"].index(big["halts"][0]["date"])
        self.assertTrue(any(big["signal"][:halt - 26]) and halt + 13 < n)       # 신호와 정지가 모두 있는 시세다
        scale, on, off = 1.0, 0, 0
        for t in range(26, n):
            x, i = gp.history(rows[:t + 1])[-1], t - 26
            self.assertAlmostEqual(x["C1"], c1[i], delta=1e-9)
            self.assertAlmostEqual(x["vol"], v[t], delta=1e-9)
            if t >= halt + 13:                                                    # 시험만 13주 뒤에 재개한다
                self.assertTrue(x["halted"] and not x["orders"] and x["scale"] == 0)
                self.assertAlmostEqual(x["cash"], x["nav"], delta=1e-12)
                continue
            was, scale = scale, 0.0 if t >= halt else made[k["dates"][t]]["whole"] if k["dates"][t] in made else scale
            on, off = on + (scale < was), off + (scale > was)
            for a, b in ((x["nav"], big["navs"][i]), (x["scale"], scale), (x["cash"], big["cash_share"][i] * big["navs"][i])):
                self.assertAlmostEqual(a, b, delta=1e-9)
            self.assertEqual(x["halted"], t == halt or t > halt)
            for s, o in made.get(k["dates"][t], {"orders": {}})["orders"].items():
                self.assertAlmostEqual(x["orders"][s], o, delta=1e-9)
            if was == scale == 1 and i:                                             # 신호가 없으면 원화 현금이 거의 없다
                self.assertLess(x["cash"] / x["nav"], .02)
        self.assertTrue(on > 1 and off > 1)

    def test_start_with_signal_on_makes_cash(self):
        """시작하는 주에 이미 켜져 있으면 처음부터 15÷변동성만큼만 산다."""
        V = sim.vols(K, gp.ME, 26)
        at = next(t for t in range(30, 900) if V[t] > .16)
        rows = [row(i) for i in range(at - 26, at + 2)]
        a, b = gp.history(rows)
        self.assertTrue(a["signal"] and a["scale"] == round(.15 / a["vol"], 10))
        self.assertAlmostEqual(b["cash"] / b["nav"], 1 - a["scale"], delta=.02)


class Book(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.book, self.raw = os.path.join(self.tmp.name, "book"), market(80)

    def go(self, i, **kw):
        f = gp.start if i == 26 else gp.step
        a = dict(rate=P["bok_base_rate_pct"][i], source="시험", now=saturday(i), raw=self.raw, c=OK) | kw
        return f(a["c"], self.book, a["raw"], a["rate"], a["source"], a.get("accept", ""), a["now"])

    def stops(self, word, i, **kw):
        with self.assertRaisesRegex(gp.Stop, word):
            self.go(i, **kw)

    def test_book_equals_growth_trial_for_a_year(self):
        # 시작 때 앞 26주의 금리는 모르므로 이번 금리로 채운다. 첫 이자는 27번째 주부터라 결과가 같다
        got = [self.go(i)["state"] for i in range(26, 78)]
        big = sim.run(cut(K, 78), rules.fallback(), detail=True)
        for x, nav, cash in zip(got, big["navs"], big["cash_share"]):
            self.assertAlmostEqual(x["nav"], nav, delta=1e-9)
            self.assertAlmostEqual(x["cash"], cash * nav, delta=1e-9)
        for s, v in big["end"]["hold"].items():
            self.assertAlmostEqual(got[-1]["hold"][s], v, delta=1e-9)
        r = gp.report(OK, self.book)
        self.assertEqual((r["weeks"], r["backdated_weeks"], r["minus_C1_krw"]), (52, [], round(1e8 * (got[-1]["nav"] - got[-1]["C1"]))))
        self.assertTrue(r["signals"] and r["cost_krw"] > 0)

    def test_same_week_and_order(self):
        self.go(26)
        self.stops("이미 있는 장부", 26)
        self.stops("까지 적었다", 27, now=saturday(26) + timedelta(days=1))
        self.assertEqual(self.go(27)["date"], P["week_last_day"][27])
        self.stops("까지 적었다", 27)

    def test_late_is_marked_and_catches_up_one_week_at_a_time(self):
        monday = date.fromisoformat(P["week_first_day"][27])
        self.stops("시가가 이미 지났다", 26, now=datetime.combine(monday, time(9, 30), gp.NY))
        self.go(26, now=datetime.combine(monday, time(9, 29), gp.NY))
        self.assertTrue(self.go(27, now=saturday(28))["backdated"])
        self.assertFalse(self.go(28, now=saturday(28))["backdated"])
        self.assertEqual(gp.report(OK, self.book)["backdated_weeks"], [P["week_last_day"][27]])

    def test_approval_before_the_week_ends(self):
        self.stops("승인보다", 26, c=dict(OK, approved=saturday(26)))
        self.assertFalse(os.path.exists(self.book))

    def test_dividend_late_dividend_and_split(self):
        self.go(26)
        d, s = date.fromisoformat(P["week_first_day"][28]) + timedelta(days=2), "SPY"
        t = self.raw["day"][s]
        true = copy.deepcopy(self.raw)                      # 0.6% 배당락: 날 가격은 내리고, 앞날의 조정 가격도 내린다
        t2, b = true["day"][s], max(x for x in t if x < d)
        pay = t[b][1] * .006
        for x in t:
            o, c, a = t[x]
            t2[x] = (o * .994, c * .994, a * .994) if x >= d else (o, c, a * .994)
        true["div"][s][d] = {"amount": pay}
        late = copy.deepcopy(true)                          # 같은 배당이 아직 자료에 없을 때
        late["day"][s] = {x: (o, c, c) for x, (o, c, a) in t2.items()}
        late["div"][s] = {}
        self.go(27)
        self.assertLess(self.go(28, raw=late)["state"]["nav"], gp.history([row(i) for i in range(29)])[-1]["nav"] - .0005)
        w = self.go(29, raw=true)                           # 다음 주에 따라잡는다. 앞 줄은 그대로다
        self.assertAlmostEqual(w["row"]["fix"]["SPY"], 1 / .994, places=9)
        self.assertAlmostEqual(w["state"]["nav"], gp.history([row(i) for i in range(30)])[-1]["nav"], delta=2e-4)
        gp.report(OK, self.book)
        half = copy.deepcopy(true)                          # 조정되지 않은 2대1 분할
        x = date.fromisoformat(P["week_first_day"][30]) + timedelta(days=1)
        half["day"]["VTI"] = {k: tuple(v / 2 for v in z) if k >= x else z for k, z in half["day"]["VTI"].items()}
        self.stops("분할 의심", 30, raw=half)
        true["split"]["VTI"][x] = {}
        self.stops("분할 기록", 30, raw=true)
        self.assertEqual(self.go(30, raw=true, accept="운용사 공지로 확인")["accept"], "운용사 공지로 확인")

    def test_bad_data_stops_and_leaves_no_trace(self):
        self.go(26)
        fri, mon = (date.fromisoformat(P[f"week_{x}_day"][27]) for x in ("last", "first"))
        def bad(f):
            r = copy.deepcopy(self.raw)
            f(r)
            return r
        noon = lambda d: datetime.combine(d, time(12), gp.NY)
        self.stops("있는 날이 다르거나", 27, raw=bad(lambda r: r["day"]["BND"].pop(fri)))
        self.stops("빈 값", 27, raw=bad(lambda r: r["day"]["BND"].update({fri: (1.0, None, 1.0)})))
        self.stops("모두 없는 날", 27, raw=bad(lambda r: [r["day"][s].pop(mon + timedelta(days=2)) for s in gp.IDS]))
        self.stops("그날 것이 아니다", 27, raw=bad(lambda r: r["fx"].pop(noon(fri))))
        self.stops("원/달러가 없다", 27, raw=bad(lambda r: [r["fx"].pop(k) for k in list(r["fx"]) if k > noon(mon - timedelta(days=7))]))
        self.stops("한 주에 크게", 27, raw=bad(lambda r: r["fx"].update({noon(fri): r["fx"][noon(fri)] * 1.2})))
        self.stops("끝나기 전", 27, raw=bad(lambda r: r.update(as_of=noon(fri))))
        self.stops("기준금리", 27, rate=9.0)
        r = bad(lambda r: r["fx"].update({noon(fri).replace(hour=10): r["fx"].pop(noon(fri))}))
        self.assertEqual(len(L.Ledger(self.book).replay()), 2)
        self.assertIn("T10:00", self.go(27, raw=r)["row"]["fx_bar"]["close"])      # 가까운 봉은 받아들이고 적어 둔다

    def test_tampering(self):
        for i in range(26, 30):
            self.go(i)
        path = os.path.join(self.book, "records", "00000002.json")
        with open(path, encoding="utf-8") as f:
            keep = f.read()
        rec = json.loads(keep)
        rec["payload"]["state"]["nav"] += .01
        with open(path, "w", encoding="utf-8") as f:
            json.dump(rec, f)
        with self.assertRaises(L.LedgerError):
            self.go(30)
        recs, prev = [], L.GENESIS                          # 해시까지 모두 다시 만든 장부도 계산이 다르면 잡는다
        for i in range(5):
            with open(os.path.join(self.book, "records", f"{i:08d}.json"), encoding="utf-8") as f:
                body = dict(json.load(f), prev=prev)
            body.pop("hash")
            recs.append(dict(body, hash=L._hash(body)))
            prev = recs[-1]["hash"]
            with open(os.path.join(self.book, "records", f"{i:08d}.json"), "w", encoding="utf-8") as f:
                json.dump(recs[-1], f)
        with open(os.path.join(self.book, "head.json"), "w", encoding="utf-8") as f:
            json.dump({"seq": 4, "hash": prev}, f)
        self.stops("다시 계산한 것과 다르다", 30)
        os.remove(os.path.join(self.book, "records", "00000004.json"))
        with self.assertRaises(L.LedgerError):
            self.go(30)


class Lock(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.f = {k: os.path.join(t.name, k) for k in ("md", "js", "lock", "book")}
        self.text = " / ".join([DOC["id"], "1억원", "SPY 30%, VTI 30%, AGG 20%, BND 20%", "변동성 상한 15%", "최근 26주", "정지선 -25%", "띠 1%p",
                                "매매 비용 한쪽 0.3%", "환전 비용 한쪽 0.2%", "하루에 20%", "1%를 넘으면", "원/달러가 한 주에 10%", "휴장일 표는 2028-12-31까지"])
        self.put("md", self.text)
        self.put("js", json.dumps(dict(DOC, locked=True)))

    def put(self, k, text):
        with open(self.f[k], "w", encoding="utf-8") as f:
            f.write(text)

    def lock(self, **change):
        h = gp.check(self.f["md"], self.f["js"])
        self.put("lock", json.dumps({"approval": {"ref": "승인 글", "at": "2026-01-01T00:00:00+09:00"}, "files": h["files"], "code": h["code"]} | change))

    def fails(self, word, path=True):
        with self.assertRaisesRegex(gp.Stop, word):
            gp.check(self.f["md"], self.f["js"], self.f["lock"] if path else None)

    def test_lock(self):
        self.fails("잠금 파일이 없다")
        self.lock()
        self.assertEqual(gp.check(self.f["md"], self.f["js"], self.f["lock"])["lock"]["approval"]["ref"], "승인 글")
        for bad in ({"code": "0"}, {"files": {}}, {"approval": {}}, {"approval": {"ref": " ", "at": "2026-01-01T00:00:00+09:00"}}, {"approval": {"ref": "x", "at": "2999-01-01T00:00:00+09:00"}}):
            self.lock(**bad)
            self.fails("승인")
        self.lock()
        self.put("md", self.text + " ")
        self.fails("rules_md|files")
        self.put("js", json.dumps(DOC))
        self.lock()
        self.fails("locked")

    def test_rules_must_agree(self):
        self.put("md", self.text.replace("변동성 상한 15%", "변동성 상한 14%"))
        self.fails("글에 없음", False)
        self.put("md", self.text)
        self.put("js", json.dumps(dict(DOC, portfolio={"SPY": .4, "VTI": .2, "AGG": .2, "BND": .2})))
        self.fails("표 portfolio", False)

    def test_cli_does_not_start_without_lock(self):
        out = io.StringIO()
        with redirect_stdout(out):
            code = gp.main(["start", "--rules-md", self.f["md"], "--rules-json", self.f["js"], "--lock", self.f["lock"], "--book", self.f["book"],
                            "--raw", "x", "--rate", "3", "--rate-source", "x"])
        self.assertEqual((code, os.path.exists(self.f["book"])), (1, False))
        self.assertIn("잠금 파일이 없다", out.getvalue())

    def test_raw_is_not_kept_in_repo(self):
        with self.assertRaisesRegex(gp.Stop, "저장소 안"):
            gp.fetch(HERE, datetime.now(timezone.utc))


class Read(unittest.TestCase):
    def test_yahoo_shape(self):
        with tempfile.TemporaryDirectory() as d:
            t = int(datetime(2026, 12, 24, 9, 30, tzinfo=gp.NY).timestamp())
            for s in (*gp.IDS, "FX"):
                fx = s == "FX"
                r = {"meta": {"symbol": "KRW=X" if fx else s, "currency": "KRW" if fx else "USD", "regularMarketTime": t + 12600}, "timestamp": [t],
                     "events": {"dividends": {str(t): {"amount": .5, "date": t}}},
                     "indicators": {"quote": [{"open": [10.0], "close": [11.0]}], "adjclose": [{"adjclose": [11.0]}]}}
                with open(os.path.join(d, s + ".json"), "w") as f:
                    json.dump({"chart": {"result": [r]}}, f)
            raw = gp.read(d)
            self.assertEqual(raw["day"]["SPY"], {date(2026, 12, 24): (10.0, 11.0, 11.0)})
            self.assertEqual((raw["div"]["BND"][date(2026, 12, 24)]["amount"], raw["as_of"].hour, list(raw["fx"].values())), (.5, 13, [10.0]))

    def test_deadline_is_new_york_open(self):
        kst = timezone(timedelta(hours=9))
        self.assertEqual(gp.deadline(date(2026, 12, 21)).astimezone(kst), datetime(2026, 12, 28, 23, 30, tzinfo=kst))
        self.assertEqual(gp.deadline(date(2027, 6, 7)).astimezone(kst), datetime(2027, 6, 14, 22, 30, tzinfo=kst))


if __name__ == "__main__":
    unittest.main()
