"""공시 읽기 시험. AI가 적은 확률을 장부에 남기고 60거래일 뒤 채점한다. 돈은 배정하지 않는다.

- 읽을 공시는 접수번호의 해시로 고른다. 자신 있는 것만 골라 적을 수 없고, 고른 것은 모두 적어야 한다.
- 진입가는 예측을 올린 날보다 뒤에 처음 열린 거래일의 시가다. 이미 움직인 값으로 맞힌 척하지 못한다.
- 채점은 앞에서부터 정해진 건수로만 한다. 중간 결과를 보고 유리한 때에 멈추지 못한다.
"""
from __future__ import annotations

import hashlib
import json
import re
import urllib.request
from datetime import date, datetime, timedelta, timezone
from math import sqrt
from statistics import mean

from finance.engine.paper import fingerprint
from finance.safety import ledger as L, scorecard

KST = timezone(timedelta(hours=9))
OVERLAP = 12   # 60거래일 = 12주
NAVER = "https://fchart.stock.naver.com/sise.nhn?symbol={}&timeframe=day&count={}&requestType=0"


def pick(items: list[dict], rules: dict) -> tuple[list[dict], list[str]]:
    """items: 전자공시 목록(하루치). (고른 공시, 조건에 맞는 전체 접수번호)."""
    def name(x):   # 전자공시는 같은 말도 띄어쓰기를 섞어 쓴다: "자회사의 주요경영사항", "자회사의주요경영사항"
        return re.sub(r"\s+", "", x["report_nm"])
    fit = {x["rcept_no"]: x for x in items if x.get("corp_cls") in rules["markets"] and x.get("stock_code")
           and any(t in name(x) for t in rules["report_types"])
           and not any(t in name(x) for t in rules["exclude"])}
    order = sorted(fit, key=lambda n: hashlib.sha256(n.encode()).hexdigest())
    out, corps = [], set()
    for n in order:
        if fit[n]["corp_code"] not in corps:
            corps.add(fit[n]["corp_code"])
            out.append(fit[n])
    return out[:rules["sample_per_day"]], sorted(fit)


def log(root: str, day: str, items: list[dict], forecasts: list[dict], rules: dict, model: str,
        now: datetime | None = None) -> dict:
    """하루치를 한 기록으로 올린다. forecasts: {"rcept_no", "p", "reason"}. 올린 뒤에는 고칠 수 없다."""
    now = (now or datetime.now(timezone.utc)).astimezone(KST)
    chosen, fit = pick(items, rules)
    if {x["rcept_dt"] for x in items} != {day.replace("-", "")}:
        raise ValueError("목록이 비었거나 다른 날의 공시가 섞였다")
    if not 1 <= (now.date() - date.fromisoformat(day)).days <= rules["max_age_days"]:
        raise ValueError(f"{day} 공시는 너무 오래됐거나 하루가 아직 끝나지 않았다")
    by = {f["rcept_no"]: f for f in forecasts}
    if len(by) != len(forecasts) or set(by) != {x["rcept_no"] for x in chosen}:
        raise ValueError("고른 공시와 예측이 하나씩 맞지 않는다")
    for f in forecasts:
        if not 0.0 < float(f["p"]) < 1.0 or not str(f.get("reason", "")).strip():
            raise ValueError(f"{f['rcept_no']}: 확률이나 이유가 없다")
    led = L.Ledger(root)
    mark = fingerprint(rules)
    old = [r["payload"] for r in led.replay() if r["kind"] == "batch"]
    if any(b["rules"] != mark for b in old):
        raise ValueError("규칙이 시작할 때와 다르다. 새 시험으로 처음부터 기록해야 한다")
    if any(b["day"] == day for b in old):
        raise ValueError(f"{day}은 이미 올렸다")
    rows = [{**{k: x[k] for k in ("rcept_no", "corp_name", "stock_code", "corp_cls", "report_nm")},
             "p": float(by[x["rcept_no"]]["p"]), "reason": by[x["rcept_no"]]["reason"],
             "buy": float(by[x["rcept_no"]]["p"]) >= rules["buy_if_p_at_least"]} for x in chosen]
    return led.append("batch", {"day": day, "rules": mark, "model": model, "made_at": now.isoformat(),
                                "listed": len(items), "list_sha256": hashlib.sha256(json.dumps(
                                    sorted(items, key=lambda x: x["rcept_no"]), ensure_ascii=False, sort_keys=True).encode()).hexdigest(),
                                "eligible": fit, "forecasts": rows})["payload"]


def mark_delisted(root: str, stock_code: str, on: str, source: str):
    if not source.strip():
        raise ValueError("상장폐지 근거가 필요하다")
    L.Ledger(root).append("delisted", {"stock_code": stock_code, "date": on, "source": source})


def fetch(symbol: str, count: int = 3000) -> list[tuple]:
    """네이버 일봉 [(날짜, 시가, 종가, 거래량)]. 분할은 반영되고 배당은 빠진 값이다. 내부 채점에만 쓴다."""
    with urllib.request.urlopen(NAVER.format(symbol, count), timeout=30) as r:
        text = r.read().decode("euc-kr", "replace")
    out = []
    for d, o, _, _, c, v in re.findall(r'data="(\d{8})\|([\d.]+)\|([\d.]+)\|([\d.]+)\|([\d.]+)\|(\d+)"', text):
        out.append((f"{d[:4]}-{d[4:6]}-{d[6:]}", float(o), float(c), int(v)))
    return out


def outcome(row: dict, made_on: str, stock: list, index: list, rules: dict, today: str, delisted: str | None = None):
    """기한 전이면 None, 살 수 없었으면 {"void": True}. 오늘 줄은 장이 끝나지 않았을 수 있어 쓰지 않는다."""
    wait = rules["halt_wait_days"]
    for name, b in (("지수", index), ("종목", stock)):   # 앞이 잘린 시세를 쓰면 진입일이 뒤로 밀려 다른 답이 나온다
        if (not b and not (name == "종목" and delisted)) or (b and b[0][0] > made_on):
            raise ValueError(f"{name} 시세가 비었거나 {made_on} 앞부터 있지 않다")
    ix = {b[0]: b for b in index if b[0] < today}
    live = [b for b in stock if b[0] in ix and b[1] > 0 and b[3] > 0]   # 거래정지일은 시가와 거래량이 0이다
    later = [d for d in sorted(ix) if d > made_on]
    if delisted and not stock:   # 상장폐지 뒤 시세가 통째로 사라졌다. 살 수 있었는지 모르므로 산 것으로 보고 전부 잃은 것으로 센다
        if len(later) < rules["hold_days"]:
            return None
        stock = [(later[0], 1.0, 1.0, 1)]
        live = stock
    enter = next((b for b in live if b[0] > made_on), None)
    if enter is None or later.index(enter[0]) >= wait:
        return {"void": True} if len(later) >= wait or delisted else None
    days = [d for d in later if d >= enter[0]]
    if len(days) < rules["hold_days"]:
        return None
    due = days[rules["hold_days"] - 1]
    end = next((b for b in live if b[0] >= due), None)
    tail = [d for d in days if d >= due]
    if end and tail.index(end[0]) <= wait:
        last, r = end[0], end[2] / enter[1] - 1
    elif delisted or len(tail) > wait:
        last, r = due, -1.0
    else:
        return None
    m = ix[last][2] / ix[enter[0]][1] - 1
    return {**row, "entry": enter[0], "due": last, "excess": r - m, "outcome": int(r > m),
            "stock_return": r, "index_return": m}


def _summary(rows: list[dict], cost: float) -> dict:
    """t는 규칙에 적은 값(진입한 주로 묶음)이다. 보유 기간이 겹치는 주끼리 함께 움직이면 이 값은 크게 후하다.
    t_overlap은 60거래일(12주) 안에 겹치는 주의 상관까지 넣은 참고값이고 합격 판정에는 쓰지 않는다."""
    x = [r["excess"] - cost for r in rows]
    m, sums = mean(x), {}
    for r, v in zip(rows, x):
        d = date.fromisoformat(r["entry"])
        k = (d.toordinal() - d.weekday()) // 7
        sums[k] = sums.get(k, 0.0) + v - m
    g = len(sums)
    se = sqrt(g / (g - 1) * sum(s * s for s in sums.values())) / len(x) if g > 1 else 0.0
    var = sum(s * s for s in sums.values()) + 2 * sum(
        (1 - lag / (OVERLAP + 1)) * s * sums.get(k + lag, 0.0) for lag in range(1, OVERLAP + 1) for k, s in sums.items())
    return {"n": len(x), "mean_net_excess": m, "clusters": g, "t": m / se if se else None,
            "t_overlap": m * len(x) / sqrt(var) if g > 1 and var > 1e-18 else None}


def judge(done: list[dict], rules: dict, today: str) -> dict:
    """done: 예측한 순서대로, 채점이 끝난 예측. 앞이 비면 그 앞까지만 센다."""
    buys = [r for r in done if r["buy"]]
    f, n, ps, cost = rules["futility"], rules["decide_at_buys"], rules["pass"], rules["round_trip_cost"]
    out = {"scored": len(done), "buys": len(buys), "needed": n, "weight": rules["weight"]}
    if buys:
        out["so_far"] = _summary(buys, cost)
    if len(buys) >= f["buys"] and mean(r["excess"] - cost for r in buys[:f["buys"]]) <= f["mean_net_excess_at_most"]:
        return dict(out, verdict=f"끝냄: 앞 {f['buys']}건에서 비용을 빼면 남는 것이 없었다")
    if len(buys) < n:
        return dict(out, verdict=f"판단 전: 가상 매수 {n}건 가운데 {len(buys)}건")
    cut = done[:done.index(buys[n - 1]) + 1]
    s, b = _summary(buys[:n], cost), scorecard.brier(cut, today)
    ok = s["mean_net_excess"] > ps["mean_net_excess_above"] and (s["t"] or 0) >= ps["clustered_t_at_least"] and bool(b.get("beats_baseline"))
    return dict(out, decided=s, brier=b, verdict="합격: 소액 시험안을 Jay에게 올린다" if ok else "끝냄: 합격 조건을 채우지 못했다")


def score(root: str, rules: dict, today: str, prices=fetch) -> dict:
    """기한이 된 예측을 채점해 장부에 한 번만 적는다. 한 번 적은 채점과 판정은 나중에 시세가 바뀌어도 바뀌지 않는다."""
    led = L.Ledger(root)
    recs = led.replay()
    gone = {r["payload"]["stock_code"]: r["payload"]["date"] for r in recs if r["kind"] == "delisted"}
    batches = [r["payload"] for r in recs if r["kind"] == "batch"]
    known = {x["rcept_no"]: x for r in recs if r["kind"] == "outcomes" for x in r["payload"]["rows"]}
    if any(b["rules"] != fingerprint(rules) for b in batches):
        raise ValueError("규칙이 시작할 때와 다르다")
    cache, new, errors = {}, [], {}

    def get(s):
        if s not in cache:
            cache[s] = prices(s)
        return cache[s]
    for b in batches:
        made = b["made_at"][:10]
        # 60거래일은 달력으로 80일이 넘는다. 그 전에는 시세를 받을 필요가 없다
        if (date.fromisoformat(today) - date.fromisoformat(made)).days <= 80:
            continue
        for row in b["forecasts"]:
            if row["rcept_no"] in known:
                continue
            try:
                res = outcome(row, made, get(row["stock_code"]), get(rules["markets"][row["corp_cls"]]),
                              rules, today, gone.get(row["stock_code"]))
            except (ValueError, OSError) as e:   # 한 종목의 시세 문제로 나머지 채점을 멈추지 않는다
                errors[row["rcept_no"]] = f"{row['corp_name']}: {e}"
                continue
            if res is not None:
                known[row["rcept_no"]] = {k: v for k, v in res.items() if k not in row} | {"rcept_no": row["rcept_no"]}
                new.append(known[row["rcept_no"]])
    if new:
        led.append("outcomes", {"scored_on": today, "rows": new})
    done, pending, void, blocked = [], 0, 0, False
    for row in (r for b in batches for r in b["forecasts"]):
        res = known.get(row["rcept_no"])
        if res is None:
            pending, blocked = pending + 1, True
        elif "void" in res:
            void += 1
        elif not blocked:
            done.append({**row, **res})
    out = judge(done, rules, today)
    final = next((r["payload"] for r in recs if r["kind"] == "verdict"), None)
    if final is None and not out["verdict"].startswith("판단 전"):
        final = led.append("verdict", {"on": today, **out})["payload"]
    if final:
        out["verdict"] = final["verdict"]
    return dict(out, pending=pending, void=void, errors=errors, missing_days=missing(batches))


def missing(batches: list[dict]) -> list[str]:
    """처음과 마지막 기록 사이에 올리지 않은 평일. 공휴일도 들어간다. 불리한 날을 건너뛴 흔적을 남긴다."""
    have = {b["day"] for b in batches}
    if not have:
        return []
    a, z = (date.fromisoformat(f(have)) for f in (min, max))
    span = [a + timedelta(days=i) for i in range((z - a).days)]
    return [d.isoformat() for d in span if d.weekday() < 5 and d.isoformat() not in have]
