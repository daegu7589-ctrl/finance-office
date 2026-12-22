"""개별 기업 인컴 구성에 원화 채권을 섞을 때의 채권 비중과 듀레이션.

기준값에서 출발해 누구나 같은 답이 나오는 지표로만 움직이고, 정해 둔 폭을 넘지 못한다.
AI 전망은 views.weight가 0인 동안 답을 바꾸지 못한다. 그 값은 채점을 통과하고 Jay가 승인한 새 판에서만 바뀐다.
"""
from __future__ import annotations

import math


def _finite(**values):
    for k, v in values.items():
        if not isinstance(v, (int, float)) or not math.isfinite(v):
            raise ValueError(f"숫자가 아닙니다: {k}")


def signals(base_rate, base_rate_before, y10, cpi, cpi_before, rules) -> dict:
    """+1은 듀레이션을 늘릴 까닭, -1은 줄일 까닭. *_before는 규칙이 정한 달 수만큼 앞선 값(모두 %)."""
    _finite(base_rate=base_rate, base_rate_before=base_rate_before, y10=y10, cpi=cpi, cpi_before=cpi_before)
    d = rules["duration"]
    move, slope, infl = (round(x, 6) for x in (base_rate - base_rate_before, y10 - base_rate, cpi - cpi_before))
    return {
        "base_rate": (move < 0) - (move > 0),
        "slope": (slope > d["slope_steep_pp"]) - (slope < d["slope_flat_pp"]),
        "inflation": (infl <= -d["cpi_change_pp"]) - (infl >= d["cpi_change_pp"]),
    }


def duration(sig: dict, rules: dict, view: float = 0.0) -> float:
    """목표 듀레이션(년). view는 -1~1의 AI 전망이고, 승인된 비중(지금 0)만큼만 들어간다."""
    if set(sig) != {"base_rate", "slope", "inflation"} or any(v not in (-1, 0, 1) for v in sig.values()):
        raise ValueError("지표는 세 가지이고 값은 -1, 0, 1이어야 합니다")
    _finite(view=view)
    if not -1 <= view <= 1:
        raise ValueError("전망은 -1과 1 사이여야 합니다")
    d, v = rules["duration"], rules["views"]
    shift = d["band"] * sum(sig.values()) / 3 + v["weight"] * v["max_shift_years"] * view
    return round(d["base"] + max(-d["band"], min(d["band"], shift)), 2)


def bond_weight(stock_yield, bond_yield, base_rate, rules) -> dict:
    """채권 비중. 주식 배당률과 채권 이자율의 차이가 크면 덜, 작으면 더 담는다.

    목표에 못 미치면 정한 폭 안에서만 채권을 줄인다. 그래도 모자라면 위험을 더 지지 않고 모자란 만큼을 알린다."""
    _finite(stock_yield=stock_yield, bond_yield=bond_yield, base_rate=base_rate)
    w, target = rules["bond_weight"], base_rate + rules["target"]["spread_pp"]
    lo, hi = w["base"] - w["band"], w["base"] + w["band"]
    gap = round(stock_yield - bond_yield, 6)
    b = lo if gap >= w["gap_wide_pp"] else hi if gap <= w["gap_narrow_pp"] else w["base"]
    y = lambda x: (1 - x) * stock_yield + x * bond_yield
    if gap > 0:
        while y(b) < target - 1e-9 and b > lo + 1e-9:
            b = max(lo, b - 0.01)
    b = round(b, 2)
    return {"bond": b, "stock": round(1 - b, 2), "yield_pct": round(y(b), 3), "target_pct": round(target, 3),
            "short_pp": round(max(0.0, target - y(b)), 3)}


def bond_split(total: float, target: float, rules: dict) -> dict:
    """채권 전체 비중(total)을 ETF별로 나눈다. 목표 듀레이션에 맞추고 전체의 1% 단위로 자른다."""
    _finite(total=total, target=target)
    e = rules["bond_etfs"]
    core, parts = e["core"], sum(x["share"] for x in e["core"])
    mid = sum(x["share"] * x["duration"] for x in core) / parts
    side = e["long"] if target > mid else e["short"]
    x = (target - mid) / (side["duration"] - mid)
    if not 0 <= x <= 1:
        raise ValueError("지금 ETF로는 맞출 수 없는 듀레이션입니다")
    n = round(100 * total)
    k = round(n * x)
    out = {side["id"]: k} if k else {}
    left = n - k
    for i, c in enumerate(core):
        m = left if i == len(core) - 1 else round((n - k) * c["share"] / parts)
        out[c["id"]] = m
        left -= m
    return {i: v / 100 for i, v in out.items() if v}


def summary(stock_weights: dict, cands: list, total_bond: float, target: float, rules: dict) -> dict:
    """합친 구성의 이자율, 현금으로 들어오는 비율, 듀레이션, 1월~12월에 들어오는 현금(원금 100에 대해)."""
    e = rules["bond_etfs"]
    by = {x["id"]: x for x in [*e["core"], e["long"], e["short"]]}
    split = bond_split(total_bond, target, rules)
    rows = [(c, (1 - total_bond) * stock_weights[c["id"]]) for c in cands if stock_weights.get(c["id"])]
    if abs(sum(w for _, w in rows) + sum(split.values()) - 1) > 1e-9:
        raise ValueError("비중 합이 100%가 아닙니다")
    month = [0.0] * 12
    for c, w in rows:
        for m, share, *_ in c["pay"]:
            month[m - 1] += w * c["yld"] * share
    stock = sum(w * c["yld"] for c, w in rows)
    for i, w in split.items():
        month[by[i]["pay_month"] - 1] += w * by[i]["cash_pct"]
    return {
        "weights": {**{c["id"]: round(w, 4) for c, w in rows}, **split},
        "yield_pct": round(stock + sum(w * by[i]["yield_pct"] for i, w in split.items()), 3),
        "cash_pct": round(sum(month), 3),
        "duration": round(sum(w * by[i]["duration"] for i, w in split.items()) / total_bond, 2),
        "cash_by_month": [round(x, 3) for x in month],
    }
