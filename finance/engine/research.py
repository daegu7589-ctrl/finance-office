"""조사·분석: 상품마다 정량 지표를 계산하고, 값마다 근거 번호를 붙인다.

여기서 만든 근거 번호(E-상품-지표-날짜)를 비중 산출과 설명이 그대로 인용한다.
t주까지의 자료만 읽는다.
"""
from __future__ import annotations

from math import sqrt
from statistics import stdev


def weekly_returns(series, t, n):
    return [series[i] / series[i - 1] - 1 for i in range(t - n + 1, t + 1)]


def warmup(sig: dict) -> int:
    return max(sig["momentum_weeks"], sig["trend_weeks"], sig["vol_weeks"]) + 1


def analyse(panel, t: int, symbols, cash_id: str, sig: dict) -> dict:
    """{상품: {지표: 값}}. 지표: 1년 추세(최근 4주 제외)와 현금 대비 차이, 40주 평균 대비, 변동성, 고점 대비, 1년 분배율."""
    m, skip, tr, v = sig["momentum_weeks"], sig["momentum_skip_weeks"], sig["trend_weeks"], sig["vol_weeks"]
    if t + 1 < warmup(sig):
        raise ValueError("분석에 필요한 기간이 모자란다")
    c = panel.close
    cash_mom = c[cash_id][t - skip] / c[cash_id][t - m] - 1
    out = {}
    for s in symbols:
        x = c[s]
        mom = x[t - skip] / x[t - m] - 1
        out[s] = {
            "momentum": mom,
            "momentum_excess": mom - cash_mom,
            "trend_gap": x[t] / (sum(x[t - tr + 1:t + 1]) / tr) - 1,
            "volatility": stdev(weekly_returns(x, t, v)) * sqrt(52),
            "drawdown": 1 - x[t] / max(x[t - m:t + 1]),
            "yield_1y": sum(panel.dividends[s][t - 51:t + 1]) / panel.raw_close[s][t],
        }
    return out


def evidence(panel, t: int, facts: dict) -> list[dict]:
    d = panel.dates[t]
    return [{"id": f"E-{s}-{k}-{d}", "asset": s, "metric": k, "value": round(v, 6), "as_of": d,
             "source": "주간 시세 자료(manifest.json의 해시로 고정)"}
            for s, f in facts.items() for k, v in f.items()]


def book_vol(panel, t: int, weights: dict, n: int) -> float:
    """지금 비중을 최근 n주에 그대로 들고 있었다고 볼 때의 연 변동성."""
    if not any(weights.values()):
        return 0.0
    rs = {s: weekly_returns(panel.close[s], t, n) for s, w in weights.items() if w}
    return stdev([sum(w * rs[s][i] for s, w in weights.items() if w) for i in range(n)]) * sqrt(52)
