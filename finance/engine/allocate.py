"""비중 산출. 백테스트와 모의 매매가 똑같이 이 함수를 쓴다.

순서: 코어 고정 비중 + 위성 선정 → 위험 한도 클램프(finance.safety.risk_clamp) → 목표 비중과 이유.
난수도 AI 호출도 없다. 같은 자료를 넣으면 같은 비중이 나온다.
"""
from __future__ import annotations

from finance.engine import research
from finance.safety import risk_clamp


def new_state() -> dict:
    return {"gov": {"book": 1.0, "satellite": 1.0}, "peak": None, "halted": False, "halted_on": None, "model": None}


def limits_of(ips: dict, mp: str) -> risk_clamp.Limits:
    return risk_clamp.Limits(cash_id=ips["cash_id"], **ips["models"][mp]["limits"])


def select(ips: dict, mp: str, facts: dict) -> tuple[dict, list]:
    """한도 적용 전 모델 비중과 상품별 이유."""
    m, cash = ips["models"][mp], ips["cash_id"]
    from_core = ips["signal"].get("satellite_funding", "cash") == "core"
    w, whole = dict(m["core"]), sum(m["core"].values())
    # 2판: 위성은 뼈대를 밀어내고 들어오므로, 뼈대보다 추세가 좋아야 한다
    bar = max(0.0, sum(x * facts[s]["momentum_excess"] for s, x in m["core"].items()) / whole) if from_core else 0.0
    why = [{"asset": s, "role": "core", "weight": x, "reason": "투자정책서의 고정 코어 비중", "evidence": []}
           for s, x in m["core"].items()]
    ranked = sorted(m["satellite_candidates"], key=lambda s: (-facts[s]["momentum_excess"], s))
    taken = 0
    for rank, s in enumerate(ranked, 1):
        f = facts[s]
        fail = []
        if f["momentum_excess"] <= bar:
            fail.append("1년 추세가 뼈대나 현금보다 낮음" if from_core else "1년 추세가 현금보다 낮음")
        if f["trend_gap"] <= 0:
            fail.append("가격이 40주 평균 아래")
        if not fail and taken >= m["satellite_slots"]:
            fail.append("자리가 다 참")
        x = 0.0
        if not fail:
            x, taken = m["satellite_weight"], taken + 1
            w[s] = w.get(s, 0.0) + x
        why.append({"asset": s, "role": "satellite", "weight": x, "rank": rank,
                    "reason": ("편입: 1년 추세가 뼈대와 현금보다 높고 가격이 40주 평균 위" if from_core else
                               "편입: 1년 추세가 현금보다 높고 가격이 40주 평균 위") if not fail else "제외: " + ", ".join(fail),
                    "evidence": ["momentum_excess", "trend_gap"]})
    if from_core:   # 위성 자리가 비면 현금이 아니라 뼈대로 채운다
        room = 1.0 - taken * m["satellite_weight"] / whole
        for s, x in m["core"].items():
            w[s] = x * room
        for y in why:
            if y["role"] == "core":
                y.update(weight=w[y["asset"]], reason="뼈대 비중에서 위성 몫을 고르게 뺀 값")
    w[cash] = 1.0 - sum(w.values())
    if w[cash] < -1e-9:
        raise ValueError("비중 합이 100%를 넘는다")
    w[cash] = max(0.0, w[cash])
    return w, why


def tracking_error(panel, t, weights, core, cash, n) -> float:
    """위성이 코어(100%로 환산)와 다르게 움직이는 정도의 연 환산값."""
    sat = {s: x for s, x in weights.items() if s not in core and s != cash and x > 0}
    total, core_sum = sum(sat.values()), sum(core.values())
    if not total:
        return 0.0
    active = dict(sat)
    for s, x in core.items():
        active[s] = active.get(s, 0.0) - total * x / core_sum
    return research.book_vol(panel, t, active, n)


def resume(state: dict, nav: float, approval_ref: str) -> dict:
    """정지 해제. 실제 운용에서는 Jay의 승인 기록이 있어야 한다. 배율 0에서 시작하고 고점을 지금 평가액으로 다시 잡는다
    (다시 잡지 않으면 낙폭이 그대로 남아 곧바로 다시 정지한다)."""
    if not approval_ref or not approval_ref.strip():
        raise ValueError("재개에는 Jay의 승인 기록이 필요하다")
    return dict(state, halted=False, halted_on=None, peak=nav, gov={"book": 0.0, "satellite": 0.0})


def decide(panel, t: int, ips: dict, mp: str, state: dict, nav: float, *, rebalance: bool,
           lookthrough: dict | None = None, require_lookthrough: bool = False) -> dict:
    """t주 종가까지의 자료로 목표 비중을 정한다. 반환값의 state를 다음 회차에 넣는다."""
    m, cash, sig = ips["models"][mp], ips["cash_id"], ips["signal"]
    lim = limits_of(ips, mp)
    peak = max(state["peak"] or nav, nav)
    dd = min(1.0, max(0.0, 1 - nav / peak))
    base = {"date": panel.dates[t], "mp": mp, "nav": nav, "drawdown": dd, "rebalance": rebalance}
    if state["halted"]:
        return dict(base, target={cash: 1.0}, trade=False, why=[], facts={}, events=[], vol=None, te=None,
                    alerts=["정지 중: 재개는 Jay 승인이 필요"], state=dict(state, peak=peak))
    facts, why, model = {}, [], state["model"]
    if rebalance or model is None:
        facts = research.analyse(panel, t, ips["universe"], cash, sig)
        model, why = select(ips, mp, facts)
    risky = {s: x for s, x in model.items() if s != cash}
    vol = research.book_vol(panel, t, risky, sig["vol_weeks"])
    te = tracking_error(panel, t, model, m["core"], cash, sig["vol_weeks"])
    before = state["gov"]
    gov = risk_clamp.governor(before, lim, drawdown=dd, vol=vol,
                              step_up=ips["trading"]["governor_step_up"] if rebalance else 0.0)
    meta = {s: {"role": "core" if s in m["core"] else "satellite", "group": ips["universe"][s]["group"]} for s in model}
    res = risk_clamp.apply(model, meta, lim, drawdown=dd, te=te, vol=vol, gov=gov,
                           lookthrough=lookthrough, require_lookthrough=require_lookthrough)
    cut = gov["book"] < before["book"] or gov["satellite"] < before["satellite"]
    st = {"gov": gov, "peak": peak, "halted": res["halted"], "model": model,
          "halted_on": panel.dates[t] if res["halted"] else None}
    return dict(base, target={k: v for k, v in res["weights"].items() if v > 0}, model=model, why=why, facts=facts,
                events=res["events"], alerts=res["alerts"], vol=vol, te=te, gov=gov,
                trade=rebalance or cut or res["halted"], state=st)
