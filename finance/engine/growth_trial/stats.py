"""지표, 90% 구간, 운 보정(E11). 현금 이자는 모든 안에서 세금 전 원화 현금이다."""
from __future__ import annotations

import random
from math import ceil, e, exp, log, sqrt
from statistics import NormalDist, mean, stdev

from finance.engine.growth_trial.rules import SETTINGS
from finance.engine.growth_trial.sim import max_drawdown

N = NormalDist()


def rets(navs):
    return [b / a - 1 for a, b in zip(navs, navs[1:])]


def cagr(navs):
    return (navs[-1] / navs[0]) ** (52 / (len(navs) - 1)) - 1


def sharpe(r, base, r_sd=None):
    """r_sd: 표준편차만 이 수익으로 잰다(세후 판에서 끝날 청산세를 빼기 전 수익)."""
    ex = [a - b for a, b in zip(r, base)]
    sd = stdev(ex if r_sd is None else [a - b for a, b in zip(r_sd, base)])
    return mean(ex) / sd * sqrt(52) if sd > 1e-15 else 0.0


def measure(navs, base, split: int, before=None) -> dict:
    """전체, 앞, 뒤. 앞·뒤는 한 번 돌린 것을 자른다. split: 앞 기간의 주 수."""
    r = rets(navs)
    q = rets(before or navs)
    if len(r) != len(base):
        raise ValueError("수익과 현금 이자의 길이가 다르다")
    return {"weeks": len(r), "cagr": cagr(navs), "vol": stdev(r) * sqrt(52), "sharpe": sharpe(r, base, q),
            "max_dd": max_drawdown(navs), "cagr_halves": [cagr(navs[:split + 1]), cagr(navs[split:])],
            "sharpe_halves": [sharpe(r[:split], base[:split], q[:split]), sharpe(r[split:], base[split:], q[split:])]}


def chance(navs, base, trials: list[float], count: int) -> dict:
    """여러 안을 본 만큼 기준을 올린 샤프 검정(P5). trials: 흩어진 정도를 잴 주간 샤프, count: 시험 횟수 K."""
    ex = [a - b for a, b in zip(rets(navs), base)]
    m, s, n = mean(ex), stdev(ex), len(ex)
    sr, g, bar = m / s, 0.5772156649015329, 0.0
    skew, kurt = mean([((x - m) / s) ** 3 for x in ex]), mean([((x - m) / s) ** 4 for x in ex])
    if count > 1:
        bar = stdev(trials) * ((1 - g) * N.inv_cdf(1 - 1 / count) + g * N.inv_cdf(1 - 1 / (count * e)))
    z = (sr - bar) * sqrt(n - 1) / sqrt(1 - skew * sr + (kurt - 1) / 4 * sr * sr)
    return {"trials": count, "sharpe_hurdle": bar * sqrt(52), "probability": N.cdf(z)}


def _blocks(r, base, size):
    """시작 주마다 size주 덩어리의 요약: 로그 수익, 초과수익 합·제곱합, 낙폭을 잇는 데 쓰는 세 값."""
    out, lg, ex = [], [log(1 + x) for x in r], [a - b for a, b in zip(r, base)]
    for a in range(len(r) - size + 1):
        at = hi = lo = worst = 0.0
        for x in lg[a:a + size]:
            at += x
            hi, lo, worst = max(hi, at), min(lo, at), min(worst, at - max(hi, at))
        q = ex[a:a + size]
        out.append((at, hi, lo, worst, sum(q), sum([y * y for y in q])))
    return out


def intervals(a, others: dict, base, s=SETTINGS, draws=None) -> dict:
    """a와 상대마다의 연수익·샤프·낙폭 차이의 90% 구간. 같은 주를 짝지어 26주 덩어리를 뽑는다."""
    x = s["win"]["ci"]
    size, draws, rng, n = x["block_weeks"], draws or x["draws"], random.Random(x["seed"]), len(base)
    count, tail = ceil(n / size), n - (ceil(n / size) - 1) * size
    full = {k: _blocks(rets(v), base, size) for k, v in dict(others, _=a).items()}
    last = {k: _blocks(rets(v), base, tail) for k, v in dict(others, _=a).items()}
    got = {k: ([], [], []) for k in others}
    for _ in range(draws):
        at = [rng.randrange(0, n - size + 1) for _ in range(count)]
        m = {}
        for k, table in full.items():
            now = hi = worst = one = two = 0.0
            for b in [table[i] for i in at[:-1]] + [last[k][at[-1]]]:
                worst = min(worst, b[3], now + b[2] - hi)
                hi, now, one, two = max(hi, now + b[1]), now + b[0], one + b[4], two + b[5]
            var = (two - one * one / n) / (n - 1)
            m[k] = exp(now * 52 / n) - 1, one / n / sqrt(var) * sqrt(52) if var > 1e-30 else 0.0, 1 - exp(worst)
        for k, g in got.items():
            for j in range(3):
                g[j].append(m["_"][j] - m[k][j])
    p = (1 - x["level"]) / 2
    lo, hi = max(0, ceil(draws * p - 1e-9) - 1), ceil(draws * (1 - p) - 1e-9) - 1
    return {k: {name: [sorted(g[j])[lo], sorted(g[j])[hi]] for j, name in enumerate(("cagr", "sharpe", "max_dd"))}
            for k, g in got.items()}
