"""위험 한도 클램프 (설계안 v5 5.5.2). 롱온리 ETF MP용.

Jay 결정(2026-12-20): 정지선은 전량 현금, 낙폭선 유지, AQR식 점진 축소·체계적 재진입(governor),
코어 ETF 하나당 30%, 겹치는 종목을 합쳐 본(look-through) 종목 한도 10%.

줄이기만 한다. 줄인 비중은 다른 상품에 나누지 않고 현금성 상품(cash_id)으로 보낸다.
코어 비중이 하한보다 낮아도 채우지 않고 경보만 올린다. 걸린 한도마다 기록을 남긴다.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from math import isfinite


@dataclass(frozen=True)
class Limits:
    max_core_item: float = 0.30          # 코어 상품 하나당(Jay 2026-12-20)
    max_lookthrough_name: float | None = 0.10  # 종목 하나의 투시 노출 합계(Jay 2026-12-20)
    max_satellite_item: float = 0.10     # 위성 상품 하나당
    max_group: dict = field(default_factory=dict)   # {자산군·섹터: 상한}
    max_tracking_error: float | None = None         # 위성 추적오차 예산(연)
    max_volatility: float | None = None
    halve_drawdown: float | None = None   # 예: 0.08 (인컴)
    stop_drawdown: float | None = None    # 예: 0.12 (인컴)
    core_floor: float | None = None       # 예: 0.60
    cash_id: str = "CASH"

    def __post_init__(self):
        if self.halve_drawdown is not None and self.stop_drawdown is not None:
            if not self.halve_drawdown < self.stop_drawdown:
                raise ValueError("halve_drawdown must be below stop_drawdown")


def _check_drawdown(drawdown: float) -> float:
    """낙폭은 0~1의 양수다(12% 하락이면 0.12). 부호나 단위가 틀리면 축소선·정지선이 조용히 빠지므로 거부한다."""
    d = float(drawdown)
    if not isfinite(d) or not 0.0 <= d <= 1.0:
        raise ValueError(f"drawdown must be a positive fraction in [0, 1], got {drawdown!r}")
    return d


def _to_cash(w, cid, amt):
    w[cid] = w.get(cid, 0.0) + amt


def exposures(w: dict, lookthrough: dict, cid: str) -> dict:
    """종목별 투시 노출. lookthrough: {상품: {종목: 상품 안 비중}}. 투시표가 없는 상품은 그 자체를 종목으로 본다."""
    out = {}
    for k, v in w.items():
        if k == cid or v <= 0:
            continue
        for name, share in (lookthrough.get(k) or {k: 1.0}).items():
            out.setdefault(name, {})[k] = v * share
    return out


def _lookthrough(w, meta, limits, lookthrough, cid, ev):
    """종목 투시 노출이 한도를 넘으면 그 종목을 담은 위성부터 줄이고, 모자라면 코어를 줄인다."""
    cap = limits.max_lookthrough_name
    for _ in range(50):
        breach = [(n, c) for n, c in exposures(w, lookthrough, cid).items() if sum(c.values()) > cap + 1e-12]
        if not breach:
            return
        name, contrib = max(breach, key=lambda x: sum(x[1].values()))
        total = sum(contrib.values())
        excess = total - cap
        sats = {k: c for k, c in contrib.items() if meta.get(k, {}).get("role") != "core"}
        cores = {k: c for k, c in contrib.items() if k not in sats}
        s_sum = sum(sats.values())
        g = max(0.0, 1 - excess / s_sum) if s_sum > 0 else 1.0
        for k in sats:
            _to_cash(w, cid, w[k] * (1 - g)); w[k] *= g
        rest = excess - s_sum * (1 - g)
        c_sum = sum(cores.values())
        if rest > 1e-12 and c_sum > 0:
            h = max(0.0, 1 - rest / c_sum)
            for k in cores:
                _to_cash(w, cid, w[k] * (1 - h)); w[k] *= h
        ev("max_lookthrough_name", name, total, cap)
    raise AssertionError("look-through clamp did not converge")


def governor(prev: dict | None, limits: Limits, *, drawdown: float = 0.0, vol: float | None = None,
             halted: bool = False, step_up: float = 0.25) -> dict:
    """AQR식 위험 조절(설계안 v5 5.5.2). 결정적이다.
    - 줄일 때: 목표 노출로 바로 내린다(변동성 목표 = 한도/실현 변동성, 절반 축소선 아래면 위성 0.5).
    - 늘릴 때: 한 번에 step_up(E0, 0.25)씩만 올린다. 변동성이 한도 이하이고 낙폭이 절반 축소선 위일 때만.
    - 정지 중이면 0. Jay가 재개하면 0에서 단계적으로 다시 올라간다.
    반환: {"book": 위험 자산 전체 배율, "satellite": 위성 배율}"""
    drawdown = _check_drawdown(drawdown)
    prev = prev or {"book": 1.0, "satellite": 1.0}
    if halted:
        return {"book": 0.0, "satellite": 0.0}
    want_book = 1.0
    if limits.max_volatility is not None and vol is not None and vol > limits.max_volatility:
        want_book = limits.max_volatility / vol
    want_sat = 0.5 if (limits.halve_drawdown is not None and drawdown >= limits.halve_drawdown) else 1.0
    calm = (limits.max_volatility is None or vol is None or vol <= limits.max_volatility) and want_sat == 1.0

    def move(p, want):
        if want <= p:
            return want
        return min(want, p + step_up) if calm else p
    return {"book": round(move(prev["book"], want_book), 10), "satellite": round(move(prev["satellite"], want_sat), 10)}


def apply(weights: dict, meta: dict, limits: Limits, *, drawdown: float = 0.0,
          te: float | None = None, vol: float | None = None,
          lookthrough: dict | None = None, gov: dict | None = None,
          require_lookthrough: bool = False) -> dict:
    """weights: {id: 비중}. meta: {id: {"role": "core"|"satellite", "group": 이름}}.
    te·vol은 결정적 모형이 계산해 넘긴 위성 추적오차·포트폴리오 변동성.
    lookthrough: {상품: {종목: 비중}}. 한도가 켜져 있는데 표가 없으면 경보를 올린다.
    require_lookthrough=True면 경보 대신 거부한다(실제 돈이 걸린 경로에서 쓴다). gov: governor()의 결과. 주면 변동성·절반 축소 단계 대신 그 배율을 쓴다.
    반환: {"weights", "events", "alerts", "halted"}"""
    drawdown = _check_drawdown(drawdown)
    unchecked = limits.max_lookthrough_name is not None and not lookthrough
    if unchecked and require_lookthrough:
        raise ValueError("look-through table is required to check max_lookthrough_name")
    w = {k: float(v) for k, v in weights.items()}
    if any(v < 0 for v in w.values()):
        raise ValueError("long-only: negative weight")
    events, alerts = [], []
    cid = limits.cash_id

    def ev(limit, target, before, after):
        events.append({"limit": limit, "target": target, "before": round(before, 6), "after": round(after, 6)})

    # 정지선: 전량 현금, MP 변경 신호 중단
    if limits.stop_drawdown is not None and drawdown >= limits.stop_drawdown:
        risky = sum(v for k, v in w.items() if k != cid)
        ev("stop_drawdown", None, drawdown, limits.stop_drawdown)
        return {"weights": {cid: round(risky + w.get(cid, 0.0), 10)}, "events": events,
                "alerts": ["정지선 도달: 투자위원회 긴급 안건, 재개는 Jay"], "halted": True}
    if unchecked:
        alerts.append("투시 종목 한도 미검사: ETF 구성 종목 표가 없음")
    # 1 상품당 상한
    for k in list(w):
        if k == cid:
            continue
        cap = limits.max_core_item if meta.get(k, {}).get("role") == "core" else limits.max_satellite_item
        if w[k] > cap:
            ev("max_item", k, w[k], cap); _to_cash(w, cid, w[k] - cap); w[k] = cap
    # 1-2 종목 투시 한도
    if limits.max_lookthrough_name is not None and lookthrough:
        _lookthrough(w, meta, limits, lookthrough, cid, ev)
    # 2 자산군·섹터 상한(그 무리만 비례 축소)
    for g, cap in limits.max_group.items():
        members = [k for k in w if k != cid and meta.get(k, {}).get("group") == g]
        tot = sum(w[k] for k in members)
        if tot > cap and tot > 0:
            f = cap / tot
            for k in members:
                _to_cash(w, cid, w[k] * (1 - f)); w[k] *= f
            ev("max_group", g, tot, cap)
    sats = [k for k in w if k != cid and meta.get(k, {}).get("role") != "core"]
    # 3 위성 추적오차 예산(위성만 비례 축소, 추적오차가 위성 비중에 비례한다고 근사)
    if limits.max_tracking_error is not None and te is not None and te > limits.max_tracking_error:
        f = limits.max_tracking_error / te
        before = sum(w[k] for k in sats)
        for k in sats:
            _to_cash(w, cid, w[k] * (1 - f)); w[k] *= f
        ev("max_tracking_error", "satellite", te, limits.max_tracking_error)
    # 4~5 governor가 있으면 그 배율로(AQR식 점진 조절), 없으면 변동성 상한·절반 축소선
    if gov is not None:
        for k in sats:
            f = min(1.0, gov["satellite"])
            _to_cash(w, cid, w[k] * (1 - f)); w[k] *= f
        fb = min(1.0, gov["book"])
        if fb < 1.0:
            before = sum(v for k, v in w.items() if k != cid)
            for k in [k for k in w if k != cid]:
                _to_cash(w, cid, w[k] * (1 - fb)); w[k] *= fb
            ev("governor_book", "book", before, before * fb)
        if gov["satellite"] < 1.0:
            ev("governor_satellite", "satellite", 1.0, gov["satellite"])
    # 4 변동성 상한(위험 자산 전체 비례 축소, 변동성이 위험 비중에 비례한다고 근사)
    if gov is None and limits.max_volatility is not None and vol is not None and vol > limits.max_volatility:
        f = limits.max_volatility / vol
        for k in [k for k in w if k != cid]:
            _to_cash(w, cid, w[k] * (1 - f)); w[k] *= f
        ev("max_volatility", "book", vol, limits.max_volatility)
    # 5 절반 축소선: 위성 절반
    if gov is None and limits.halve_drawdown is not None and drawdown >= limits.halve_drawdown:
        before = sum(w[k] for k in sats)
        for k in sats:
            _to_cash(w, cid, w[k] * 0.5); w[k] *= 0.5
        ev("halve_drawdown", "satellite", before, before * 0.5)
    # 코어 하한: 경보만
    if limits.core_floor is not None:
        core = sum(v for k, v in w.items() if meta.get(k, {}).get("role") == "core")
        if core < limits.core_floor:
            alerts.append(f"코어 비중 {core:.4f} < 하한 {limits.core_floor} (자동으로 채우지 않음)")
    total = sum(w.values())
    if abs(total - sum(float(v) for v in weights.values())) > 1e-9:
        raise AssertionError("clamp changed total weight")
    return {"weights": {k: round(v, 10) for k, v in w.items()}, "events": events, "alerts": alerts, "halted": False}
