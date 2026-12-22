"""가상 시세(E8, 규칙 7-4절)와 회사 충격(E10). 과거를 26주 덩어리로 잘라 잇고 평균만 가정에 맞춘다."""
from __future__ import annotations

import random
from math import exp, log, sqrt

from finance.engine.growth_trial import sim
from finance.engine.growth_trial.panel import USED, month_first
from finance.engine.growth_trial.rules import BONDS, SETTINGS

PARTS = USED + ("FX", "CASH")


def sample(k: dict, first: int, last: int | None = None) -> dict:
    """k(panel.weeks)의 first주부터 끝까지를 뽑을 재료로 둔다. 두 구간의 배수는 그대로 쓰고 평균은 로그로 잰다."""
    a, b = first, last or len(k["dates"])
    s = {"n": b - a, "gap": {x: k["gap"][x][a:b] for x in USED}, "day": {x: k["day"][x][a:b] for x in USED}}
    s["gap"]["FX"], s["day"]["FX"] = k["fx_gap"][a:b], k["fx_day"][a:b]
    s["cash"] = k["cash"][a:b]
    s["log"] = {x: [log(g * d) for g, d in zip(s["gap"][x], s["day"][x])] for x in USED + ("FX",)}
    s["log"]["CASH"] = [log(1 + i) for i in s["cash"]]
    return s


def odds(n: int, block: int) -> list[float]:
    """i번째 주가 뽑힐 확률. 양 끝 25주는 덜 뽑힌다."""
    return [min(i + 1, block, n - i) / ((n - block + 1) * block) for i in range(n)]


def assumed(s=SETTINGS, **change) -> dict:
    """P2b의 가정(연). change: usdkrw, equity_all, krw_cash를 바꾼다. None이면 고른 과거 평균."""
    a = dict(s["passing"]["P2"]["P2b"], **change)
    out = {x: a["us_agg_bond"] if x in BONDS else a["equity_all"] for x in USED}
    return dict(out, KTB3Y=a["ktb3y"], FX=a["usdkrw"], CASH=a["krw_cash"])


PLAIN = dict.fromkeys(PARTS)   # P2a: 모두 고른 과거 평균


def shifts(smp: dict, want: dict, block: int) -> dict:
    """뽑힐 확률로 무게를 준 평균이 가정과 같아지게 주마다 더할 로그 값."""
    pi, n = odds(smp["n"], block), smp["n"]
    return {x: (sum(smp["log"][x]) / n if want[x] is None else log(1 + want[x]) / 52)
            - sum(p * v for p, v in zip(pi, smp["log"][x])) for x in PARTS}


def fake_dates(n):
    """달 구분용 가짜 날짜(13주 = 3개월)."""
    return [f"{2100 + (i * 12 // 52) // 12:04d}-{(i * 12 // 52) % 12 + 1:02d}-{i:05d}" for i in range(n)]


def make(smp: dict, want: dict, seeds, *, fx_alone=False, shock=None, need=USED, s=SETTINGS):
    """경로를 하나씩 낸다. shock: (폭, 한 해에 못하는 만큼). CO_SLOT에만 곱한다."""
    p, warm = s["passing"]["P2"], s["loss_rules"]["volatility"]["window_weeks"]
    block, length = p["block_weeks"], warm + p["years"] * 52
    d, n = shifts(smp, want, block), smp["n"]
    day = {x: [v * exp(d[x]) for v in smp["day"][x]] for x in (*need, "FX")}
    cash = [(1 + i) * exp(d["CASH"]) - 1 for i in smp["cash"]]
    dates = fake_dates(length + 1)
    month = month_first(dates)
    for seed in seeds:
        rng = random.Random(seed)
        pick = lambda: [i for a in [rng.randrange(0, n - block + 1) for _ in range(-(-length // block))]
                        for i in range(a, a + block)][:length]
        at = pick()
        fx = pick() if fx_alone else at
        k = {"dates": dates, "month": month,
             "gap": {x: [None] + [smp["gap"][x][i] for i in at] for x in need},
             "day": {x: [None] + [day[x][i] for i in at] for x in need},
             "fx_gap": [None] + [smp["gap"]["FX"][i] for i in fx], "fx_day": [None] + [day["FX"][i] for i in fx],
             "cash": [None] + [cash[i] for i in at]}
        if shock:
            a, b = shock[0] / sqrt(52), (log(1 + shock[1]) - shock[0] ** 2 / 2) / 52   # -폭²÷2: 폭이 평균을 올리지 않게
            k["extra"] = {"CO_SLOT": [None] + [exp(a * rng.gauss(0, 1) + b) for _ in range(length)]}
        yield k


def in_usd(navs, k, start):
    """원화 평가액을 그날 환율로 나눈 것(처음을 1로)."""
    out, fx = [navs[0]], 1.0
    for t, v in enumerate(navs[1:], start + 1):
        fx *= k["fx_gap"][t] * k["fx_day"][t]
        out.append(v / fx)
    return out


def loss_share(smp: dict, want: dict, mixes: dict, seeds, s=SETTINGS, line=None, **kw) -> dict:
    """포트폴리오마다 낙폭이 선보다 얕은 경로의 몫. 같은 경로를 함께 쓴다."""
    line, seeds = line or s["passing"]["P2"]["max_dd_below"], list(seeds)
    need = tuple(sorted({m["price"].get(a, a) for m in mixes.values() for a, r in m["roles"].items() if r != "cash"}))
    ok = {name: [0, 0] for name in mixes}
    for k in make(smp, want, seeds, need=need, s=s, **kw):
        for name, m in mixes.items():
            r = sim.run(k, m, s=s)
            ok[name][0] += sim.max_drawdown(r["navs"]) < line
            ok[name][1] += sim.max_drawdown(in_usd(r["navs"], k, r["start"])) < line
    return {name: {"paths": len(seeds), "share": a / len(seeds), "share_usd": b / len(seeds)} for name, (a, b) in ok.items()}
