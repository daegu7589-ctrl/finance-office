"""과거 자료 검증. 비중은 allocate.decide, 주문은 trade.plan을 그대로 쓴다(운용과 같은 코드)."""
from __future__ import annotations

import random
from math import e, sqrt
from statistics import NormalDist, mean, stdev

from finance.engine import allocate, research, trade
from finance.engine.data import Panel

N = NormalDist()


def month_starts(dates):
    """매월 첫 주말 자료의 위치."""
    return {i for i in range(1, len(dates)) if dates[i][:7] != dates[i - 1][:7]}


def run(panel, ips: dict, mp: str, *, cost=None, resume_after=13, off=(), start=None) -> dict:
    """off: 끌 한도 이름(시험용. 무엇이 성과를 깎는지 보려고 쓴다).
    resume_after: 정지 뒤 몇 주 만에 Jay가 재개한다고 가정할지. None이면 재개하지 않는다(시험용 가정)."""
    tr, cash = ips["trading"], ips["cash_id"]
    cost = tr["cost_per_side"] if cost is None else cost
    t0 = max(research.warmup(ips["signal"]) - 1, start or 0)
    b = trade.PaperBroker(1.0, cost=cost)
    st, months = allocate.new_state(), month_starts(panel.dates)
    navs, dates, turnover, fees, halts, books = [1.0], [panel.dates[t0]], 0.0, 0.0, [], []
    since, pending = 0, None
    use = _without(ips, mp, off) if off else ips
    for t in range(t0, len(panel.dates)):
        if t > t0:
            if pending:
                px = {s: panel.open[s][t] for s in panel.open}
                nav0 = trade.value(b.positions, b.cash, px)
                fills = b.execute(pending, px)
                turnover += sum(f["qty"] * f["price"] for f in fills) / nav0 / 2
                fees += sum(f["fee"] for f in fills) / nav0
                pending = None
            navs.append(trade.value(b.positions, b.cash, {s: panel.close[s][t] for s in panel.close}))
            dates.append(panel.dates[t])
        nav = navs[-1]
        if st["halted"]:
            since += 1
            if resume_after is not None and since >= resume_after:
                st = allocate.resume(st, nav, "백테스트 가정")
        d = allocate.decide(panel, t, use, mp, st, nav, rebalance=(t in months or t == t0))
        if d["state"]["halted"] and not st["halted"]:
            halts.append(panel.dates[t])
            since = 0
        st = d["state"]
        books.append(1 - d["target"].get(cash, 0.0))
        if d["trade"]:
            px = {s: panel.close[s][t] for s in panel.close}
            pending = trade.plan(b.positions, b.cash, d["target"], px, band=tr["band"], cost=cost, whole=False,
                                 key=panel.dates[t])
    yrs = (len(navs) - 1) / 52
    return {"dates": dates, "navs": navs, "turnover": turnover / yrs, "fees": fees / yrs, "halts": halts,
            "avg_risky": mean(books)}


def _without(ips, mp, names):
    m = ips["models"][mp]
    lim = {k: (None if k in names else v) for k, v in m["limits"].items()}
    return dict(ips, models=dict(ips["models"], **{mp: dict(m, limits=lim)}))


def fixed_mix(panel, weights: dict, ips: dict, *, cost=None, start=None) -> dict:
    """비교용: 고정 비중을 매월 되맞춘다. 같은 비용·체결 규칙을 쓴다."""
    tr = ips["trading"]
    cost = tr["cost_per_side"] if cost is None else cost
    t0 = max(research.warmup(ips["signal"]) - 1, start or 0)
    b, months, pending = trade.PaperBroker(1.0, cost=cost), month_starts(panel.dates), None
    navs = [1.0]
    for t in range(t0, len(panel.dates)):
        if t > t0:
            if pending:
                b.execute(pending, {s: panel.open[s][t] for s in weights})
                pending = None
            navs.append(trade.value(b.positions, b.cash, {s: panel.close[s][t] for s in weights}))
        if t in months or t == t0:
            pending = trade.plan(b.positions, b.cash, weights, {s: panel.close[s][t] for s in weights},
                                 band=tr["band"], cost=cost, whole=False, key=panel.dates[t])
    return {"dates": panel.dates[t0:], "navs": navs}


def policy_mix(ips: dict, mp: str) -> dict:
    """신호를 끈 같은 정책: 위성 몫을 후보 전부에 똑같이 나눈다."""
    m = ips["models"][mp]
    w = dict(m["core"])
    if ips["signal"].get("satellite_funding") == "core":   # 2판의 신호 없는 정책은 뼈대 그대로다
        return dict(w, **{ips["cash_id"]: 1.0 - sum(w.values())})
    each = m["satellite_slots"] * m["satellite_weight"] / len(m["satellite_candidates"])
    for s in m["satellite_candidates"]:
        w[s] = w.get(s, 0.0) + each
    return w


def rets(navs):
    return [b / a - 1 for a, b in zip(navs, navs[1:])]


def max_drawdown(navs):
    peak, dd = navs[0], 0.0
    for x in navs:
        peak = max(peak, x)
        dd = max(dd, 1 - x / peak)
    return dd


def metrics(navs, cash_rets) -> dict:
    r = rets(navs)
    ex = [a - c for a, c in zip(r, cash_rets)]
    tail = sorted(r)[:max(1, len(r) // 20)]
    return {"weeks": len(r), "cagr": (navs[-1] / navs[0]) ** (52 / len(r)) - 1, "vol": stdev(r) * sqrt(52),
            "sharpe": mean(ex) / stdev(ex) * sqrt(52), "max_dd": max_drawdown(navs), "cvar95_week": -mean(tail)}


def diff_test(a, b) -> dict:
    """두 전략의 주간 수익률 차이. |t|가 2보다 작으면 차이가 우연일 수 있다."""
    d = [x - y for x, y in zip(rets(a), rets(b))]
    return {"annual": mean(d) * 52, "t": mean(d) / (stdev(d) / sqrt(len(d)))}


def deflated_sharpe(navs, cash_rets, trial_sharpes_weekly: list[float]) -> dict:
    """여러 규칙을 시험해 본 만큼 기준을 올려 잡은 샤프 검정(Bailey·López de Prado 2014)."""
    ex = [a - c for a, c in zip(rets(navs), cash_rets)]
    m, s, n = mean(ex), stdev(ex), len(ex)
    sr = m / s
    skew = mean([((x - m) / s) ** 3 for x in ex])
    kurt = mean([((x - m) / s) ** 4 for x in ex])
    k = len(trial_sharpes_weekly)
    sr0 = 0.0
    if k > 1:
        g = 0.5772156649015329
        sr0 = stdev(trial_sharpes_weekly) * ((1 - g) * N.inv_cdf(1 - 1 / k) + g * N.inv_cdf(1 - 1 / (k * e)))
    z = (sr - sr0) * sqrt(n - 1) / sqrt(1 - skew * sr + (kurt - 1) / 4 * sr * sr)
    return {"trials": k, "sharpe_hurdle": sr0 * sqrt(52), "probability": N.cdf(z)}


def bootstrap_panel(panel, weeks: int, block: int, rng: random.Random):
    """과거를 block주 덩어리로 잘라 섞은 가상 시세. 상품 사이의 같은 주 움직임은 그대로 둔다."""
    n = len(panel.dates)
    idx = []
    while len(idx) < weeks:
        a = rng.randrange(1, n - block + 1)
        idx += range(a, a + block)
    idx = idx[:weeks]
    close, open_ = {}, {}
    for s in panel.close:
        c, o = [1.0], [1.0]
        for i in idx:
            o.append(c[-1] * panel.open[s][i] / panel.close[s][i - 1])
            c.append(c[-1] * panel.close[s][i] / panel.close[s][i - 1])
        close[s], open_[s] = c, o
    zeros = {s: [0.0] * (weeks + 1) for s in close}
    # 날짜는 달 구분용 가짜 값이다(13주 = 3개월).
    dates = [f"{2100 + (i * 12 // 52) // 12:04d}-{(i * 12 // 52) % 12 + 1:02d}-{i:05d}" for i in range(weeks + 1)]
    return Panel(dates, close, open_, close, open_, zeros, zeros)
