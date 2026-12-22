import copy
import json
import os
import tempfile
import unittest
from datetime import datetime

from finance.engine import income_mp as mp, income_trial as tr

RULES = "finance/ips/income_trial_v1.json"
AT = datetime(2026, 12, 23, 10, 0, tzinfo=tr.KST)


def read(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


class TrialTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules = read(RULES)
        cls.cands = read(cls.rules["candidates"])["candidates"]
        won = {c["id"] for c in cls.cands if c["country"] == "KR"} | {b["id"] for b in cls.rules["krw_bonds"]}
        ids = list(cls.rules["stock_weights"]) + [b["id"] for k in ("usd_bonds", "krw_bonds") for b in cls.rules[k]]
        # 가격은 시험용으로 지은 값
        cls.before = {i: {"price": 20000 if i in won else 50.0, "ccy": "KRW" if i in won else "USD",
                          "date": "2026-12-21"} for i in ids}
        cls.before["USDKRW"] = {"rate": 1342, "date": "2026-12-21"}

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir, self.book = d.name, os.path.join(d.name, "income-2026-001.jsonl")
        self.paths = {"rules": RULES, "candidates": self.rules["candidates"], "before": self.put("before", self.before)}
        self.lock = {"sha256": {**{k: tr.digest(p) for k, p in self.paths.items()}, "code": tr.code_digest()}}
        self.events = {"checked": "2026-12-23 09:30", "dividends": {i: {"ok": True, "source": "시험"}
                                                              for i in self.rules["stock_weights"]}}

    def put(self, name, value):
        path = os.path.join(self.dir, name + ".json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(value, f, ensure_ascii=False)
        return path

    def quotes(self, ratio=1.0, rate=1342, day="2026-12-22"):
        p = {i: dict(q, price=q["price"] * ratio, date=day, source="시험")
             for i, q in self.before.items() if i != "USDKRW"}
        return {"prices": p, "fx": {"USD": {"rate": rate, "date": day, "source": "시험"}}}

    def go(self, quotes=None, events=None, at=AT):
        return tr.start(self.lock, self.paths, quotes or self.quotes(), events or self.events, self.book, at)

    def stops(self, word, **k):
        with self.assertRaisesRegex(ValueError, word):
            self.go(**k)
        self.assertFalse(os.path.exists(self.book))
        with open(self.book + ".attempts", encoding="utf-8") as f:
            self.assertFalse(json.loads(f.readlines()[-1])["bought"])

    def test_buys_on_the_price_date(self):
        done = self.go()
        self.assertGreaterEqual(done["cash"], 0)
        self.assertLess(done["cash_weight"], 0.01)
        recs = mp.Book(self.book).read()
        self.assertEqual([(r["kind"], r["date"]) for r in recs],
                         [("note", "2026-12-22"), ("note", "2026-12-22"), ("buy", "2026-12-22")])
        self.assertEqual(recs[1]["payload"]["locked"], self.lock["sha256"])
        with self.assertRaisesRegex(ValueError, "이미 있는"):
            self.go()

    def test_changed_lock_stops(self):
        for name in ("rules", "candidates", "before"):
            with self.subTest(name):
                keep = self.paths[name]
                value = read(keep)
                value["손댐"] = 1
                self.paths[name] = self.put("changed_" + name, value)
                self.stops("잠근 파일이 바뀜: " + name)
                self.paths[name] = keep

    def test_market_conditions_stop(self):
        self.stops("목표 이자율", quotes=self.quotes(ratio=1.04))
        self.stops("원/달러가 기준보다", quotes=self.quotes(rate=1140))
        self.stops("가격 날짜", quotes=self.quotes(day="2026-12-21"))
        self.stops("아직 장이", at=datetime(2026, 12, 22, 15, 20, tzinfo=tr.KST))
        self.stops("적는 마감", at=datetime(2026, 12, 25, tzinfo=tr.KST))
        for change, word in (({"price": 5.0}, "크게 벗어나"), ({"price": 0}, "사지 않음"), ({"accrued": 50}, "경과이자"), ({"source": ""}, "출처가 없는")):
            q = self.quotes()
            q["prices"]["IBTJ"].update(change)
            self.stops(word, quotes=q)
        q = self.quotes()
        del q["prices"]["VZ"]
        self.stops("가격이 없음: VZ", quotes=q)

    def test_dividend_check_is_required(self):
        e = copy.deepcopy(self.events)
        e["dividends"]["VZ"]["ok"] = False
        del e["dividends"]["PAYX"]
        self.stops("PAYX, VZ", events=e)
        self.stops("배당 확인 시각", events=dict(self.events, checked="2026-12-22 20:00"))
        self.stops("사지 않음", events=dict(self.events, checked="zz"))

    def test_code_name_and_limits_are_checked(self):
        self.lock["sha256"]["code"] = "0"
        self.stops("잠근 파일이 바뀜: code")
        self.lock["sha256"]["code"] = tr.code_digest()
        self.book = os.path.join(self.dir, "other.jsonl")
        self.stops("장부 이름")
        r, q = copy.deepcopy(self.rules), self.quotes()
        r["portfolio"]["max_income_share"] = 0.09
        self.assertIn("배당", " ".join(tr.ready(r, self.cands, self.before, q, self.events, AT)[1]))
        m, why = tr.ready(self.rules, self.cands, self.before, q, self.events, AT)
        self.assertEqual(why, [])
        order = mp.plan(m["weights"], q["prices"], q["fx"], self.rules["costs"], "2026-12-22", fill=True)
        self.assertEqual(tr.bought_limits(order, self.rules, self.cands), [])
        r["limits"]["us_min"] = 0.7
        self.assertIn("미국 몫", tr.bought_limits(order, r, self.cands)[0])


if __name__ == "__main__":
    unittest.main()
