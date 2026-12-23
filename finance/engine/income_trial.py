"""인컴 모의 매매(INCOME-2026-001)를 시작한다. 실제 주문은 내지 않는다.

잠근 규칙의 비중대로 가상 원금을 사서 장부에 적는다. 사기 전에 산 가격으로 이자율을 다시 재고,
잠금이 풀렸거나 한도, 멈추는 조건에 걸리면 사지 않는다. 멈춘 시도도 장부 옆의 .attempts 파일에 남는다.

  python3 -m finance.engine.income_trial 잠금.json 기준가.json 가격.json 확인.json 장부.jsonl

잠금.json   {"rules": 경로, "sha256": {"rules", "candidates", "before", "code"}}. 매수 전에 커밋해 둔다.
기준가.json {id: {price, ccy, date}} 후보 자료의 배당률을 잰 날의 가격과 "USDKRW": {rate, date}
가격.json   {"prices": {id: {price, ccy, date, source}}, "fx": {"USD": {rate, date, source}}}
확인.json   {"checked": "2026-12-23 09:10"처럼 KST 시각, "dividends": {회사 id: {"ok": true, "source": 주소}}} 담는 회사 전부의 배당 확인
"""
import copy
import hashlib
import json
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone

from finance.engine import income_mp as mp, income_stocks as st

KST = timezone(timedelta(hours=9))


def digest(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def _read(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def code_digest():
    """사는 데 쓰는 코드 전부의 지문."""
    return hashlib.sha256("".join(digest(m.__file__) for m in (sys.modules[__name__], mp, st)).encode()).hexdigest()


def unlocked(lock, paths):
    """잠근 뒤 내용이 바뀐 파일."""
    now = {**{k: digest(paths[k]) for k in ("rules", "candidates", "before")}, "code": code_digest()}
    return [k for k, v in now.items() if lock["sha256"].get(k) != v]


def _pair(i, before, now):
    a, b = before[i], now[i]
    if a["ccy"] != b["ccy"]:
        raise ValueError(f"통화가 다릅니다: {i}")
    return a["price"] / b["price"]


def reprice(rules, cands, before, now):
    """(규칙, 후보). 주식은 배당금이 그대로라고 보고, 채권은 듀레이션으로 이자율을 다시 잰다."""
    rules = copy.deepcopy(rules)
    for items in (v for k, v in rules.items() if k.endswith("_bonds")):
        for b in items:
            if b["weight"]:
                b["yield_pct"] += 100 * (_pair(b["id"], before, now) - 1) / b["duration"]
    return rules, [dict(c, yld=c["yld"] * _pair(c["id"], before, now)) if c["id"] in rules["stock_weights"] else c
                   for c in cands]


def ready(rules, cands, before, quotes, events, at):
    """(합친 구성, 멈출 까닭들). 까닭이 비어야 산다. at은 적는 시각(KST)."""
    s, now, usd = rules["start"], quotes["prices"], quotes["fx"]["USD"]
    ids = set(rules["stock_weights"]) | {b["id"] for k, v in rules.items() if k.endswith("_bonds")
                                         for b in v if b["weight"]}
    lost = sorted(i for i in ids if i not in now or i not in before)
    if lost:
        return None, ["가격이 없음: " + ", ".join(lost)]
    why = []
    when = at.astimezone(KST).strftime("%Y-%m-%d %H:%M")
    if when < s["record_from"]:
        why.append(f"아직 장이 끝나지 않음({s['record_from']}부터)")
    if when > s["record_by"]:
        why.append(f"적는 마감({s['record_by']})이 지남")
    used = [now[i] for i in sorted(ids)] + [usd]
    dates = sorted({q["date"] for q in used})
    if dates != [s["price_date"]]:
        why.append(f"가격 날짜가 정한 날({s['price_date']})과 다름: {dates}")
    if any(not q.get("source") for q in used):
        why.append("출처가 없는 가격이 있음")
    far = [i for i in sorted(ids) if abs(_pair(i, before, now) - 1) > s["max_move"]]
    if abs(usd["rate"] / before["USDKRW"]["rate"] - 1) > s["max_fx_move"]:
        far.append("USDKRW")
    if far:
        why.append("기준가에서 크게 벗어나 사람이 확인해야 함: " + ", ".join(far))
    if usd["rate"] < s["min_usdkrw"]:
        why.append("원/달러가 기준보다 낮음")
    seen = datetime.strptime(events.get("checked") or "2000-01-01 00:00", "%Y-%m-%d %H:%M").strftime("%Y-%m-%d %H:%M")
    if not s["record_from"] <= seen <= when:
        why.append("배당 확인 시각이 장이 끝난 뒤가 아님")
    if any(q.get("accrued") or q.get("unit", "share") != "share" for q in used[:-1]):
        why.append("경과이자나 액면 단위는 이 시험에서 쓰지 않음")
    d = events.get("dividends", {})
    unsure = [i for i in sorted(rules["stock_weights"]) if d.get(i, {}).get("ok") is not True or not d[i].get("source")]
    if unsure:
        why.append("배당이 깎였거나 확인하지 않음: " + ", ".join(unsure))
    fresh, stocks = reprice(rules, cands, before, now)
    fresh["limits"]["target_pct"] = s["min_yield_pct"]   # 잠글 때는 목표를 지켰고, 산 날의 값 변화만 이만큼 받아들인다
    fresh["target"] = {"stock_min_yield_pct": 0}   # 주식만의 하한은 두지 않고 전체 이자율로 본다
    m = mp.mix(fresh["stock_weights"], fresh, stocks)
    part = st.violations(fresh["stock_weights"], stocks, fresh)   # 업종, 묶음, 한 회사 배당 몫
    return m, why + part + mp.check(m, fresh, stocks, s["price_date"])["errors"]


def bought_limits(order, rules, cands):
    """정수로 산 뒤의 몫. 한 주 단위 오차만큼(rounding)은 받아들인다."""
    w, slack = {x["id"]: x["weight"] for x in order["lines"]}, rules["start"]["rounding"]
    bonds = [b for k, v in rules.items() if k.endswith("_bonds") for b in v if b["weight"]]
    us = sum(w[c["id"]] for c in cands if c["id"] in w and c["country"] == "US") + sum(
        w[b["id"]] for b in rules["usd_bonds"] if b["weight"])
    corporate = sum(w[b["id"]] * b["corporate"] for b in bonds) / sum(w[b["id"]] for b in bonds)
    why = []
    if us < rules["limits"]["us_min"] - slack:
        why.append(f"산 뒤 미국 몫이 {100 * us:.2f}%")
    if corporate > rules["bond_rules"]["max_corporate_share_of_bonds"] + slack:
        why.append(f"산 뒤 회사채가 채권의 {100 * corporate:.2f}%")
    return why


def start(lock, paths, quotes, events, book_path, at=None):
    at = at or datetime.now(KST)
    used = {k: mp._hash(v) for k, v in (("quotes", quotes), ("events", events))}

    def log(**result):
        with open(book_path + ".attempts", "a", encoding="utf-8") as f:
            f.write(json.dumps({"at": at.isoformat(timespec="seconds"), **used, **result}, ensure_ascii=False) + "\n")

    if os.path.exists(book_path):
        raise ValueError("이미 있는 장부입니다")
    try:
        changed = unlocked(lock, paths)
        if changed:
            raise ValueError("잠근 파일이 바뀜: " + ", ".join(changed))
        rules, data, before = (_read(paths[k]) for k in ("rules", "candidates", "before"))
        s = rules["start"]
        if os.path.basename(book_path) != s["book"]:
            raise ValueError(f"장부 이름은 {s['book']}이어야 함")
        m, why = ready(rules, data["candidates"], before, quotes, events, at)
        if why:
            raise ValueError(" / ".join(why))
        day, stop, costs = s["price_date"], mp.blocked(rules, s["price_date"]), {k: rules["costs"][k] for k in ("trade", "fx")}
        # 장부를 열기 전에 수량부터 계산해 본다
        order = mp.plan(m["weights"], quotes["prices"], quotes["fx"], costs, day, s["amount_krw"], stop, m["trade_ccy"], True)
        why = bought_limits(order, rules, data["candidates"])
        if why:
            raise ValueError(" / ".join(why))
    except (ValueError, KeyError, TypeError, ZeroDivisionError) as e:
        log(bought=False, why=str(e) or repr(e))
        raise ValueError(f"사지 않음: {e}") from e
    # 임시 장부에 다 적은 뒤 옮긴다. 중간에 멈추면 진짜 장부는 생기지 않는다
    with tempfile.TemporaryDirectory(dir=os.path.dirname(os.path.abspath(book_path))) as d:
        book = mp.Book.open(os.path.join(d, "b"), day, s["amount_krw"])
        book._append("note", day, {"text": "규칙", "trial": rules["trial"], "rules": rules["version"],
                                   "recorded_at": at.isoformat(timespec="seconds"), "locked": lock["sha256"], **used,
                                   "yield_pct": round(m["yield_pct"], 4), "cash_pct": round(m["cash_pct"], 4)})
        done = book.buy(day, m["weights"], quotes["prices"], quotes["fx"], costs, stop=stop,
                        trade_ccy=m["trade_ccy"], fill=True)
        os.replace(book.head, book_path + ".head")
        os.replace(book.path, book_path)
    log(bought=True, why="")
    return done


if __name__ == "__main__":
    _lock, _before, _quotes, _events, _book = sys.argv[1:6]
    _lock = _read(_lock)
    _paths = {"rules": _lock["rules"], "candidates": _read(_lock["rules"])["candidates"], "before": _before}
    _done = start(_lock, _paths, _read(_quotes), _read(_events), _book)
    print(json.dumps({k: v for k, v in _done.items() if k != "lines"}, ensure_ascii=False))
