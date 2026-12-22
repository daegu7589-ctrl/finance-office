"""한 포트폴리오를 원화로 굴린다(E2~E5, 규칙 7-2절). 실제 과거와 가상 시세가 같은 함수를 쓴다.

한 주의 순서: 시가 → 체결 → 종가 → 재기 → 재개 → 배율 → 정지 → 주문. 판단은 주말 종가, 체결은 다음 주 첫 시가다.
"""
from __future__ import annotations

from math import sqrt

from finance.engine.growth_trial.rules import SETTINGS


def trade(hold, orders, cash, c, x, due=0.0, krw=None, withheld=None):
    """시가 체결. hold와 orders는 시가의 원화 금액(살 것은 +, 팔 것은 -). due는 먼저 낼 세금.
    krw: 원화 상품인지(환전하지 않음). withheld: 판 금액에서 바로 떼는 세금의 몫.
    돌려주는 것: 실제로 사고판 금액, 남은 현금, 매매 비용, 환전 비용."""
    krw, cut, done = krw or [False] * len(hold), withheld or [0.0] * len(hold), list(orders)
    get = [1 - c - w for w in cut]
    su, sk = (sum(-o * g for o, g, k in zip(orders, get, krw) if o < 0 and k == z) for z in (False, True))
    bu, bk = ((1 + c) * sum(o for o, k in zip(orders, krw) if o > 0 and k == z) for z in (False, True))
    free, f = cash - due, 1.0
    if bu + bk > 0:   # 달러로 바꾸는 돈 f×bu-su에만 환전 비용이 붙는다. 사는 쪽이 크면 (1+x), 파는 쪽이 크면 (1-x)
        f = (free + (1 + x) * su + sk) / ((1 + x) * bu + bk)
        if f * bu < su:
            f = (free + (1 - x) * su + sk) / ((1 - x) * bu + bk)
        f = max(0.0, min(1.0, f))
    if f < 1:
        done = [o * f if o > 0 else o for o in orders]
    room = free + (1 - x) * su + sk
    if room < -1e-12 * (abs(due) + 1):   # 판 돈과 현금으로도 세금이 모자라면 투자자산을 비중대로 더 판다
        left = [h + o for h, o in zip(hold, done)]
        worth = sum(v * g * (1 if k else 1 - x) for v, g, k in zip(left, get, krw))
        extra = min(1.0, -room / worth) if worth > 0 else 0.0
        done = [o - v * extra for o, v in zip(done, left)]
    paid = lambda o, g: (1 + c) * o if o > 0 else g * o
    e = sum(paid(o, g) for o, g, k in zip(done, get, krw) if not k)
    home = sum(paid(o, g) for o, g, k in zip(done, get, krw) if k)
    return done, free - e - home - x * abs(e), c * sum(abs(o) for o in done), x * abs(e)


def plan(hold, cash, nav, goal, bands, c, due=0.0, sweep=True):
    """주말 종가로 주문 금액을 정한다. 금액을 그날 종가로 나눈 것이 수량이므로 시가까지의 변화만 곱하면 체결 금액이 된다."""
    out = []
    for h, g, b in zip(hold, goal, bands):
        d = g - h
        out.append(d if abs(d) > b * nav or (g == 0 and h > 0) else 0.0)
    pb = (1 + c) * sum(o for o in out if o > 0)
    room = cash - due - (1 - c) * sum(o for o in out if o < 0)
    if pb > room:
        f = max(0.0, room / pb) if pb > 0 else 1.0
        return [o * f if o > 0 else o for o in out]
    # 띠 때문에 목표보다 많이 남은 원화 현금은 모자란 상품에 나눠 산다. 신호가 없으면 목표 현금은 0이다
    idle, short = room - pb - (nav - sum(goal)), [max(0.0, g - h - o) for h, g, o in zip(hold, goal, out)]
    if sweep and idle > 1e-12 * nav and sum(short) > 0:
        f = min(1.0, idle / (1 + c) / sum(short))
        out = [o + q * f for o, q in zip(out, short)]
    return out


def vols(k, m, start, s=SETTINGS):
    """배율 전 목표 비중을 최근 26주에 넣은 원화 변동성. 원화 현금의 이자도 제 비중으로 넣는다."""
    n, width = len(k["dates"]), s["loss_rules"]["volatility"]["window_weeks"]
    one = [1.0] * n
    parts = [(w, k["gap"][m["price"].get(a, a)], k["day"][m["price"].get(a, a)], (k.get("extra") or {}).get(a),
              *((one, one) if a in m["krw"] else (k["fx_gap"], k["fx_day"])))
             for a, w in m["weights"].items() if m["roles"][a] != "cash" and w]
    safe, cash = 1 - sum(p[0] for p in parts), k["cash"]
    r = [safe * i if i else 0.0 for i in cash]
    for w, g, d, x, fg, fd in parts:
        if x:
            r = [0.0] + [b + w * (g[t] * d[t] * fg[t] * fd[t] * x[t] - 1) for t, b in enumerate(r) if t]
        else:
            r = [0.0] + [b + w * (g[t] * d[t] * fg[t] * fd[t] - 1) for t, b in enumerate(r) if t]
    out, root = [None] * n, sqrt(52 / (width - 1))
    for t in range(start, n):
        q = r[t - width + 1:t + 1]
        a = sum(q) / width
        out[t] = sqrt(sum([(y - a) ** 2 for y in q])) * root
    return out


def run(k: dict, m: dict, *, s=SETTINGS, cost=None, tax=None, detail=False) -> dict:
    """k: panel.weeks나 paths의 가상 시세. m: rules.mix. tax: tax.Book(없으면 세금 전)."""
    lr, d, band = s["loss_rules"], s["data"], s["company"]["band"]
    c, x = d["cost_per_side"] if cost is None else cost, d["fx_cost_per_side"]
    cap, half, stop, step = lr["volatility"]["cap"], lr["halve"]["drawdown"], lr["stop"]["drawdown"], lr["step_up"]
    wait, start = lr["resume"]["test_weeks"], lr["volatility"]["window_weeks"]
    ids = [a for a, w in m["weights"].items() if m["roles"][a] != "cash" and w]
    w, sat = [m["weights"][a] for a in ids], [m["roles"][a] == "satellite" for a in ids]
    src = [m["price"].get(a, a) for a in ids]
    gap, day = [k["gap"][a] for a in src], [k["day"][a] for a in src]
    more = [(k.get("extra") or {}).get(a) for a in ids]
    rate, month, v, krw = k["cash"], k["month"], vols(k, m, start, s) if m["rules"] else None, [a in m["krw"] for a in ids]
    # 원화 상품에는 환율을 곱하지 않는다
    move = lambda q, table, fx, t: [h * g[t] * (1.0 if y else fx[t]) for h, g, y in zip(q, table, krw)]
    keep = 1 - d["tax"]["krw_interest"] if tax else 1.0
    n, zero = len(k["dates"]), [0.0] * len(ids)
    hold, cash, orders, due = list(zero), 1.0, None, 0.0
    navs, peak, whole, part, halted = [1.0], 1.0, 1.0, 1.0, None
    fees = fxfees = 0.0
    log, halts, stuck, idle, on = [], [], 0, [1.0], [False]
    if tax:
        tax.begin(src, start, krw)
    for t in range(start, n):
        if t > start:
            hold = move(hold, gap, k["fx_gap"], t)                                              # 1 시가
            if orders or due:                                                                     # 2 체결
                planned, orders = bool(orders), move(orders or zero, gap, k["fx_gap"], t)
                done, cash, a, b = trade(hold, orders, cash, c, x, due, krw, tax.withheld(hold) if tax else None)
                fees, fxfees = fees + a, fxfees + b
                if tax:
                    tax.trades(t, hold, done, c)
                hold = [0.0 if o < 0 and h + o <= 1e-12 * h else h + o for h, o in zip(hold, done)]
                if halted == t - 1 and halts:
                    halts[-1]["sold_dd"] = 1 - (sum(hold) + cash) / peak
                if detail and planned:
                    log[-1].update(filled=k["first_days"][t] if "first_days" in k else t, done=dict(zip(ids, done)))
                orders, due = None, 0.0
            hold = move(hold, day, k["fx_day"], t)                                              # 3 종가
            for i, e in enumerate(more):
                if e:
                    hold[i] *= e[t]
            cash *= 1 + rate[t] * keep
            if tax:
                hold, cash = tax.dividends(t, hold, cash)
                if month[t]:
                    due = tax.bill(t)                                                             # 5월 첫 주말
            navs.append(sum(hold) + cash - due)
            idle.append((cash - due) / navs[-1])
            on.append(m["rules"] and (whole < 1 or halted is not None or (part < 1 and any(sat))))
        nav = navs[-1]
        peak = max(peak, nav)                                                                     # 4 재기
        dd, cut = 1 - nav / peak, False
        if m["rules"]:
            if halted is not None:                                                                # 5 재개
                if t - halted < wait:
                    continue
                halted, peak, dd, whole, part = None, nav, 0.0, float(lr["resume"]["start"]), float(lr["resume"]["start"])
            a, b = min(1.0, cap / v[t]) if v[t] > 0 else 1.0, 0.5 if dd >= half else 1.0          # 6 배율
            up = month[t] and v[t] <= cap and dd < half
            stuck += whole < a and v[t] <= cap and dd >= half
            old = whole, part
            whole = round(a if a < whole else min(a, whole + step) if up else whole, 10)
            part = round(b if b < part else min(b, part + step) if up else part, 10)
            cut = whole < old[0] or part < old[1]
            if dd >= stop:                                                                        # 7 정지
                halted = t
                halts.append({"date": k["dates"][t], "t": t, "dd": dd, "hold": list(hold)})
        if t == start or month[t] or cut or halted == t:                                          # 8 주문
            size = [0.0 if halted == t else wi * whole * (part if y else 1.0) for wi, y in zip(w, sat)]
            if cut or halted == t:
                bands = zero
            else:
                bands = [max(band["of_book"], band["of_target"] * z) if y else lr["index_band"] for z, y in zip(size, sat)]
            orders = plan(hold, cash, nav, [z * nav for z in size], bands, c, due, lr["sweep_idle_cash"])
            if not any(orders):
                orders = None
            elif detail:
                log.append({"decided": k["dates"][t], "orders": dict(zip(ids, orders)), "whole": whole, "part": part})
    before = list(navs)
    if tax:
        navs[-1] -= tax.finish(hold, d["tax"]["liquidate_at_end"])
    for h in halts:
        _missed(h, gap, day, more, rate, wait, stop, n, k, move)
    return {"navs": navs, "navs_before_exit": before, "cash_share": idle, "signal": on, "dates": k["dates"][start:], "start": start, "halts": halts, "stuck_weeks": stuck,
            "fees": fees, "fx_fees": fxfees, "log": log, "end": {"hold": dict(zip(ids, hold)), "cash": cash}}


def _missed(h, gap, day, more, rate, wait, stop, n, k, move):
    """정지 때마다: 지나친 폭과, 판 시가부터 재개하는 주말까지 그냥 들고 있었다면 현금보다 더 벌었을 수익."""
    t, hold = h.pop("t"), h.pop("hold")
    if t + 1 >= n:
        return
    kept, base, safe = list(hold), 0.0, 1.0
    for u in range(t + 1, min(n, t + wait + 1)):
        kept = move(kept, gap, k["fx_gap"], u)
        base = base or sum(kept)
        kept = [q * (e[u] if e else 1.0) for q, e in zip(move(kept, day, k["fx_day"], u), more)]
        safe *= 1 + rate[u]
    h.update(overshoot=h.get("sold_dd", h["dd"]) - stop, missed=(sum(kept) / base if base else 1.0) - safe)


def max_drawdown(navs) -> float:
    """판정용. 고점을 처음부터 끝까지 다시 잡지 않는다."""
    peak, dd = navs[0], 0.0
    for v in navs:
        if v > peak:
            peak = v
        elif 1 - v / peak > dd:
            dd = 1 - v / peak
    return dd
