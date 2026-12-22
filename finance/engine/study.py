"""백테스트 묶음: 비교 기준, 구간별 성과, 민감도, 운(여러 번 시험한 효과) 보정, 가상 시세 시험, 합격 판정.

규칙과 합격선은 결과를 보기 전에 정했다(IPS v1, 설계안 v5 S4). 민감도 표에서 좋은 값을 골라 쓰지 않는다.
"""
from __future__ import annotations

import csv
import random
from bisect import bisect_right
from concurrent.futures import ProcessPoolExecutor
from copy import deepcopy
from math import sqrt
from statistics import mean, stdev

from finance.engine import backtest as B

STRESS = {"2008 금융위기": ("2008-08-29", "2009-03-06"), "2020 코로나": ("2020-02-14", "2020-03-20"),
          "2022 금리 인상": ("2021-12-31", "2022-10-14")}
SPLIT = "2018-01-05"     # 앞뒤 구간을 나누는 날(E0)
RISK = ("stop_drawdown", "halve_drawdown", "max_volatility")
PATHS, YEARS, BLOCK = 300, 10, 26
PASS_DSR, PASS_PATHS = 0.95, 0.95


def cash_returns(panel, dates):
    return B.rets([panel.close["BIL"][panel.index(d)] for d in dates])


def window(run, a, b):
    """a 이전 마지막 주말부터 b까지 잘라낸다."""
    i, j = max(0, bisect_right(run["dates"], a) - 1), bisect_right(run["dates"], b)
    return {"dates": run["dates"][i:j], "navs": run["navs"][i:j]}


def variants(ips, mp):
    """민감도용 변형. 채택 후보가 아니다."""
    out = {}
    for m in (26, 39, 52):
        for tr in (30, 40, 50):
            x = deepcopy(ips)
            x["signal"].update(momentum_weeks=m, trend_weeks=tr)
            out[f"추세 {m}주·평균 {tr}주"] = x
    return out


def _path(args):
    panel, ips, mp, seed = args
    fake = B.bootstrap_panel(panel, YEARS * 52 + 53, BLOCK, random.Random(seed))
    r = B.run(fake, ips, mp)
    f = B.fixed_mix(fake, B.policy_mix(ips, mp), ips)
    y = (len(r["navs"]) - 1) / 52
    return B.max_drawdown(r["navs"]), r["navs"][-1] ** (1 / y) - 1, B.max_drawdown(f["navs"]), len(r["halts"])


def monte_carlo(panel, ips, mp, paths=PATHS):
    limit = ips["models"][mp]["limits"]["stop_drawdown"]
    with ProcessPoolExecutor() as ex:
        rows = list(ex.map(_path, [(panel, ips, mp, 1000 + i) for i in range(paths)], chunksize=10))
    dd, cg = sorted(r[0] for r in rows), sorted(r[1] for r in rows)
    q = lambda xs, p: xs[min(len(xs) - 1, int(p * len(xs)))]
    return {"paths": paths, "years": YEARS, "block_weeks": BLOCK, "limit": limit,
            "within_limit": sum(d <= limit for d in dd) / paths, "dd_median": q(dd, .5), "dd_95": q(dd, .95),
            "cagr_5": q(cg, .05), "cagr_median": q(cg, .5), "loss_after_period": sum(c < 0 for c in cg) / paths,
            "fixed_mix_within_limit": sum(r[2] <= limit for r in rows) / paths, "halts_mean": mean(r[3] for r in rows)}


def krw_view(run, fx_path):
    """원화로 본 성과. 환율 자료가 있는 구간만."""
    with open(fx_path, newline="", encoding="utf-8") as f:
        fx = sorted((r["timestamp"], float(r["close"])) for r in csv.DictReader(f))
    days = [d for d, _ in fx]
    pts = [(d, n * fx[bisect_right(days, d) - 1][1]) for d, n in zip(run["dates"], run["navs"]) if d >= days[0]]
    navs = [n for _, n in pts]
    r = B.rets(navs)
    return {"start": pts[0][0], "cagr": (navs[-1] / navs[0]) ** (52 / len(r)) - 1, "vol": stdev(r) * sqrt(52),
            "max_dd": B.max_drawdown(navs)}


def study(panel, ips, mp, fx_path=None, paths=PATHS) -> dict:
    m = ips["models"][mp]
    base = B.run(panel, ips, mp)
    cr = cash_returns(panel, base["dates"])
    peers = {"신호 없는 같은 정책": B.fixed_mix(panel, B.policy_mix(ips, mp), ips),
             "주식·채권 단순 혼합": B.fixed_mix(panel, m["benchmark"], ips)}
    runs = {"알고리즘": base, **peers}
    out = {"mp": mp, "name": m["name"], "start": base["dates"][0], "end": base["dates"][-1],
           "metrics": {k: B.metrics(r["navs"], cr) for k, r in runs.items()},
           "turnover": base["turnover"], "fees": base["fees"], "halts": base["halts"], "avg_risky": base["avg_risky"],
           "vs": {k: B.diff_test(base["navs"], r["navs"]) for k, r in peers.items()}}
    parts = {"앞 구간": (base["dates"][0], SPLIT), "뒤 구간": (SPLIT, base["dates"][-1])}
    out["periods"] = {n: {k: B.metrics(window(r, a, b)["navs"], cash_returns(panel, window(r, a, b)["dates"]))
                          for k, r in runs.items()} for n, (a, b) in parts.items()}
    out["stress"] = {n: {k: (lambda w: w["navs"][-1] / w["navs"][0] - 1)(window(r, a, b)) for k, r in runs.items()}
                     for n, (a, b) in STRESS.items()}

    def short(r):
        x = B.metrics(r["navs"], cr)
        return {"cagr": x["cagr"], "sharpe": x["sharpe"], "max_dd": x["max_dd"], "halts": len(r["halts"])}
    grid = {k: B.run(panel, x, mp) for k, x in variants(ips, mp).items()}
    out["signal_grid"] = {k: short(r) for k, r in grid.items()}
    out["sensitivity"] = {
        "거래 비용 한쪽 0.1%": short(B.run(panel, ips, mp, cost=.001)),
        "거래 비용 한쪽 0.5%": short(B.run(panel, ips, mp, cost=.005)),
        "정지 뒤 재개 안 함": short(B.run(panel, ips, mp, resume_after=None)),
        "정지 뒤 26주에 재개": short(B.run(panel, ips, mp, resume_after=26)),
        "정지선만 끔": short(B.run(panel, ips, mp, off=("stop_drawdown",))),
        "변동성 상한만 끔": short(B.run(panel, ips, mp, off=("max_volatility",))),
        "정지선·절반선·변동성 상한 모두 끔": short(B.run(panel, ips, mp, off=RISK))}
    out["dsr"] = B.deflated_sharpe(base["navs"], cr, [x["sharpe"] / sqrt(52) for x in out["signal_grid"].values()])
    out["monte_carlo"] = monte_carlo(panel, ips, mp, paths)
    if fx_path:
        out["krw"] = krw_view(base, fx_path)
    out["verdict"] = {"운 보정 샤프 확률 95% 이상": out["dsr"]["probability"] >= PASS_DSR,
                      "가상 시세의 95% 이상이 낙폭 한도 안": out["monte_carlo"]["within_limit"] >= PASS_PATHS,
                      "단순 혼합보다 샤프가 높음": out["metrics"]["알고리즘"]["sharpe"] > out["metrics"]["주식·채권 단순 혼합"]["sharpe"]}
    out["passed"] = all(out["verdict"].values())
    return out
