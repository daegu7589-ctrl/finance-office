"""추세추종 얹기 시험. 60대 40과 나란히 기록한다. 규칙은 ips/test_rules_v1.json의 overlay.

장부에는 시작 기록과 주마다의 가격만 남긴다. 평가액은 그 기록과 규칙으로 매번 처음부터 다시 계산한다.
사람이 고를 것이 없으므로 주문을 따로 남기지 않는다. 주수 반올림은 하지 않는다.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from math import sqrt
from statistics import mean, stdev

from finance.engine.paper import _usable, fingerprint
from finance.engine.trade import OrderBlocked
from finance.safety import ledger as L

START = 100.0
GAP, GAP_PER_YIELD = 0.0005, 0.15   # 조정 가격과 어긋나도 되는 폭. 2015~2026년 ETF 10개의 실제 최댓값보다 조금 넓다(E0)
MARKET_OPEN_UTC = (13, 30)   # 미국 장이 가장 일찍 열리는 시각(서머타임)


def _quarter(d: str) -> tuple:
    return d[:4], (int(d[5:7]) - 1) // 3


def _week(d: str) -> tuple:
    return tuple(date.fromisoformat(d).isocalendar())[:2]


def _bar(panel, i):
    return {"date": panel.dates[i], **{k: {s: m[s][i] for s in m} for k, m in
            (("open", panel.raw_open), ("close", panel.raw_close), ("dividend", panel.dividends))}}


def start(root: str, panel, rules: dict, now: datetime | None = None) -> dict:
    """다음 주 장이 열리기 전에만 시작할 수 있다. 지난 가격으로 시작하면 결과를 알고 고르는 셈이 된다."""
    now = now or datetime.now(timezone.utc)
    if panel.dates:
        _usable(panel, now)
    if panel.checks["verdict"] == "BLOCKING":
        raise OrderBlocked("자료 점검이 BLOCKING이다")
    base = date.fromisoformat(panel.dates[-1])
    monday = base + timedelta(days=7 - base.weekday())
    opens = datetime(monday.year, monday.month, monday.day, *MARKET_OPEN_UTC, tzinfo=timezone.utc)
    if now >= opens or panel.pending:
        raise OrderBlocked(f"이미 {monday} 장이 열렸다. 다음 완료 주의 자료로 시작해야 한다")
    led = L.Ledger(root)
    if led.replay():
        raise OrderBlocked("이미 시작한 장부다")
    return led.append("start", {"rules": fingerprint(rules), "base": _bar(panel, len(panel.dates) - 1),
                                "registered_at": now.isoformat()})["payload"]


def update(root: str, panel, rules: dict) -> int:
    """아직 적지 않은 완료 주의 가격을 장부에 더한다. 빠진 주나 분할이 의심되면 멈춘다."""
    led = L.Ledger(root)
    if led.is_halted():
        raise L.Halted("정지 상태다")
    recs = led.replay()
    if not recs:
        raise OrderBlocked("시작 기록이 없다")
    if recs[0]["payload"]["rules"] != fingerprint(rules):
        raise OrderBlocked("규칙이 시작할 때와 다르다. 새 시험으로 처음부터 기록해야 한다")
    if panel.checks["verdict"] == "BLOCKING" or panel.checks.get("proxies"):
        raise OrderBlocked("자료 점검을 통과하지 못했거나 다른 상품의 시세로 대신했다")
    last = _raw(recs)[-1]
    kept = {r["payload"]["date"] for r in recs if r["kind"] == "keep"}
    splits = {(r["payload"]["symbol"], r["payload"]["date"]): r["payload"]["ratio"] for r in recs if r["kind"] == "split"}
    # 시세 제공자는 금요일이 휴장인 주의 날짜를 나중에 마지막 거래일로 바꾼다(2026-12-25가 2026-12-24로). 같은 주로 찾고 가격은 아래에서 대조한다
    same = [i for i, d in enumerate(panel.dates) if _week(d) == _week(last["date"])]
    if len(same) != 1:
        raise OrderBlocked(f"{last['date']} 자료가 없어 앞 기록과 이을 수 없다")
    n = same[0]
    if last["date"] not in kept and any(abs(panel.raw_close[s][n] / last["close"][s] - 1) > 1e-6 for s in last["close"]):
        led.halt(f"{last['date']} 가격이 장부와 다르다")
        raise L.Halted("이미 적은 가격이 바뀌었다. 사람이 확인해야 한다")
    for i in range(n + 1, len(panel.dates)):
        for s in panel.close:
            adj = panel.close[s][i] / panel.close[s][i - 1]
            before, k = panel.raw_close[s][i - 1], splits.get((s, panel.dates[i]), 1.0)
            raw = (panel.raw_close[s][i] + panel.dividends[s][i]) * k / before
            if abs(adj / raw - 1) > GAP + GAP_PER_YIELD * panel.dividends[s][i] / before:
                led.halt(f"{s} {panel.dates[i]} 분할이나 빠진 분배금 의심")
                raise L.Halted(f"{s} {panel.dates[i]}: 주식 분할이나 빠진 분배금이 의심된다. 사람이 확인해야 한다")
        led.append("week", _bar(panel, i))
    return len(panel.dates) - 1 - n


def split(root: str, symbol: str, day: str, ratio: float, approval: str, *, open_is_old: bool = False):
    """분할로 멈춘 장부를 Jay 승인으로 잇는다. ratio: 한 주가 몇 주로 되었나. day: 분할이 든 주의 날짜.
    open_is_old: 주 중간에 분할되어 그 주 시가가 옛 단위면 참. 적은 가격은 고치지 않고 셈할 때만 단위를 맞춘다."""
    if ratio <= 0 or not any(symbol in b["close"] for b in _raw(L.Ledger(root).replay())):
        raise ValueError("상품이나 분할 비율이 맞지 않는다")
    _correct(root, "split", {"symbol": symbol, "date": day, "ratio": float(ratio), "open_is_old": open_is_old}, approval)


def keep(root: str, day: str, approval: str):
    """시세 제공자가 이미 적은 가격을 고쳐 멈췄을 때, 먼저 적은 가격을 그대로 두고 잇는다."""
    if day != _raw(L.Ledger(root).replay())[-1]["date"]:
        raise ValueError("마지막으로 적은 주에만 쓸 수 있다")
    _correct(root, "keep", {"date": day}, approval)


def _correct(root, kind, payload, approval):
    led = L.Ledger(root)
    if not led.is_halted():
        raise OrderBlocked("멈춘 장부에만 바로잡는 기록을 넣는다")
    led.resume(approval)
    led.append(kind, dict(payload, approval_ref=approval))


def _raw(recs):
    return [recs[0]["payload"]["base"]] + [r["payload"] for r in recs if r["kind"] == "week"]


def _bars(recs):
    """적은 가격을 지금의 주식 단위로 맞춘 목록."""
    bars = [{**b, **{k: dict(b[k]) for k in ("open", "close", "dividend")}} for b in _raw(recs)]
    for r in recs:
        if r["kind"] == "split":
            x = r["payload"]
            for b in bars:
                for k in ("open", "close", "dividend"):
                    if b["date"] < x["date"] or (k == "open" and x["open_is_old"] and b["date"] == x["date"]):
                        b[k][x["symbol"]] /= x["ratio"]
    return bars


def simulate(bars: list[dict], rules: dict, arm: str, stops: bool = False) -> list[float]:
    """bars[0]은 시작 전 주. 다음 주 첫 시가에 산다. 분배금은 그 주 종가에 다시 산다. 주말 평가액 목록을 돌려준다."""
    want, cash, cost, twin = rules["arms"][arm], rules["cash_id"], rules["cost_per_side"], rules["stop_twin"]
    units, navs, peak, cut, stopped = {}, [START], START, False, False
    for prev, b in zip(bars, bars[1:]):
        regular = not units or _quarter(prev["date"]) != _quarter(b["date"])
        dd = 1 - navs[-1] / peak
        trade = regular and not stopped
        if stops and not stopped:
            if dd >= twin["stop"]:
                stopped = trade = True
            elif dd >= twin["halve"] and not cut:
                cut = trade = True
            elif cut and regular and dd < twin["halve"]:
                cut = False
        if trade:
            w = {cash: 1.0} if stopped else dict(want)
            if cut and not stopped:
                for s in twin["halve_applies_to"]:
                    if s in w:
                        w[cash] = w.get(cash, 0.0) + w[s] / 2
                        w[s] /= 2
            v = sum(q * b["open"][s] for s, q in units.items()) if units else navs[-1]
            moved = sum(abs(w.get(s, 0.0) * v - units.get(s, 0.0) * b["open"][s]) for s in set(w) | set(units))
            v -= moved * cost
            units = {s: x * v / b["open"][s] for s, x in w.items()}
        units = {s: q * (1 + b["dividend"][s] / b["close"][s]) for s, q in units.items()}
        navs.append(sum(q * b["close"][s] for s, q in units.items()))
        peak = max(peak, navs[-1])
    return navs


def _stats(navs, cash):
    r = [b / a - 1 for a, b in zip(navs, navs[1:])]
    ex = [x - y for x, y in zip(r, cash)]
    peak, dd = navs[0], 0.0
    for v in navs:
        peak = max(peak, v)
        dd = max(dd, 1 - v / peak)
    sd = stdev(ex) if len(ex) > 1 else 0.0
    return {"value": navs[-1], "return": navs[-1] / navs[0] - 1, "max_dd": dd, "sharpe": mean(ex) / sd * sqrt(52) if sd else None}


def status(root: str, rules: dict) -> dict:
    recs = L.Ledger(root).replay()
    if not recs:
        return {"weeks": 0, "verdict": "시작 전"}
    if recs[0]["payload"]["rules"] != fingerprint(rules):
        raise OrderBlocked("규칙이 시작할 때와 다르다")
    return judge(_bars(recs), rules)


def judge(bars: list[dict], rules: dict) -> dict:
    n, c = len(bars) - 1, rules["cash_id"]
    if n == 0:
        return {"weeks": 0, "verdict": "첫 체결 전"}
    # 첫 주는 시가에 사므로 현금 수익도 시가부터 잰다
    cash = [(b["close"][c] + b["dividend"][c]) / (b["open"][c] if i == 0 else a["close"][c]) - 1
            for i, (a, b) in enumerate(zip(bars, bars[1:]))]
    path = {k: simulate(bars, rules, k) for k in ("overlay", "bench")}
    s = {k: _stats(v, cash) for k, v in path.items()}
    ps, o, b = rules["pass"], s["overlay"], s["bench"]
    rel = [x / y - 1 for x, y in zip(path["overlay"], path["bench"])]
    tests = {"수익": o["value"] > b["value"],
             "흔들림 대비 수익": o["sharpe"] is not None and b["sharpe"] is not None and o["sharpe"] > b["sharpe"],
             "가장 큰 하락": o["max_dd"] <= b["max_dd"] + ps["max_dd_extra"]}
    hit = next((bars[i]["date"] for i, x in enumerate(rel) if x <= rules["fail_stop"]["relative_value"]), None)
    if hit:
        verdict = f"멈춤: {hit}에 60대 40보다 8% 넘게 뒤졌다"
    elif n < ps["after_weeks"]:
        verdict = f"판단 전: {ps['after_weeks']}주 가운데 {n}주"
    elif n == ps["after_weeks"]:
        verdict = "계속" if all(tests.values()) else "끝냄"
    else:   # 판단은 정한 주에 한 번만 한다
        verdict = judge(bars[:ps["after_weeks"] + 1], rules)["verdict"]
    return {"weeks": n, "date": bars[-1]["date"], "arms": s, "relative": rel[-1], "tests": tests, "verdict": verdict,
            "with_stops": {k: _stats(simulate(bars, rules, k, True), cash) for k in path}}
