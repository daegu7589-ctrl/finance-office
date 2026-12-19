"""위험 한도 클램프 (설계안 v4 5.5.2). 롱온리 ETF MP용.

줄이기만 한다. 줄인 비중은 다른 상품에 나누지 않고 현금성 상품(cash_id)으로 보낸다.
코어 비중이 하한보다 낮아도 채우지 않고 경보만 올린다. 걸린 한도마다 기록을 남긴다.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Limits:
    max_core_item: float = 0.40          # 코어 상품 하나당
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


def _to_cash(w, cid, amt):
    w[cid] = w.get(cid, 0.0) + amt


def apply(weights: dict, meta: dict, limits: Limits, *, drawdown: float = 0.0,
          te: float | None = None, vol: float | None = None) -> dict:
    """weights: {id: 비중}. meta: {id: {"role": "core"|"satellite", "group": 이름}}.
    te·vol은 결정적 모형이 계산해 넘긴 위성 추적오차·포트폴리오 변동성.
    반환: {"weights", "events", "alerts", "halted"}"""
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
    # 1 상품당 상한
    for k in list(w):
        if k == cid:
            continue
        cap = limits.max_core_item if meta.get(k, {}).get("role") == "core" else limits.max_satellite_item
        if w[k] > cap:
            ev("max_item", k, w[k], cap); _to_cash(w, cid, w[k] - cap); w[k] = cap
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
    # 4 변동성 상한(위험 자산 전체 비례 축소, 변동성이 위험 비중에 비례한다고 근사)
    if limits.max_volatility is not None and vol is not None and vol > limits.max_volatility:
        f = limits.max_volatility / vol
        for k in [k for k in w if k != cid]:
            _to_cash(w, cid, w[k] * (1 - f)); w[k] *= f
        ev("max_volatility", "book", vol, limits.max_volatility)
    # 5 절반 축소선: 위성 절반
    if limits.halve_drawdown is not None and drawdown >= limits.halve_drawdown:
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
