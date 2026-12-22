"""한 번에 돌리기: 구성안과 C1~C3, 비용·세금 판, 가상 시세, 회사 충격, 구간, 달러, 네 위기를 모아 결과표를 만든다."""
from __future__ import annotations

from math import sqrt
from statistics import stdev

from finance.engine.growth_trial import judge, panel, paths, rules, sim, stats, tax
from finance.engine.growth_trial.rules import SETTINGS


def _vol(navs):
    return stdev(stats.rets(navs)) * sqrt(52)


def find_c3(k: dict, target: float, c2_vol: float, s=SETTINGS) -> dict:
    """C3 찾기(E7). 덜 흔들리면 60:40을 줄이고, 더 흔들리면 주식을 올린다. 규칙과 비용까지 넣고 변동성만 견준다."""
    if target <= c2_vol:
        pool = [(f"60:40의 {n}%", n, rules.scaled(n)) for n in range(100, 0, -1)]
    else:
        pool = [(f"SPY {60 + j}, AGG {40 - j}", 100, rules.raised(j)) for j in range(41)]
    seen = [(m["weights"]["SPY"], _vol(sim.run(k, m, s=s)["navs"])) for _, _, m in pool]
    i, gap = judge.pick_c3(seen, target)
    lim = s["comparators"]["C3"]
    return {"name": pool[i][0], "scale": pool[i][1], "mix": pool[i][2], "gap": gap, "large": gap > lim["report_gap_above"],
            "comparable": gap <= lim["hold_if_gap_above"]}


def windows(k, runs, mixes, s=SETTINGS):
    """네 위기의 낙폭. 앞 세 위기에는 그 기간 동안 원/달러를 고르게 -15% 더 내려 처음부터 다시 돌린 값도 적는다."""
    out, start = [], s["loss_rules"]["volatility"]["window_weeks"]
    for i, (a, b) in enumerate(s["report_not_gate"]["windows"]):
        x, y = k["dates"].index(a), k["dates"].index(b)
        cut = lambda navs: sim.max_drawdown(navs[x - start:y - start + 1])
        row = {"from": a, "to": b, "krw": {n: cut(r["navs"]) for n, r in runs.items()},
               "usd": {n: cut(paths.in_usd(r["navs"], k, start)) for n, r in runs.items()}, "krw_fx_shock": None}
        if i < 3:
            f = (1 + s["report_not_gate"]["fx_shock"]) ** (1 / (y - x))
            low = dict(k, fx_day=[v * f if v and x < t <= y else v for t, v in enumerate(k["fx_day"])])
            row["krw_fx_shock"] = {n: cut(sim.run(low, m, s=s)["navs"]) for n, m in mixes.items()}
        out.append(row)
    return out


def virtual(k, mixes, s=SETTINGS, count=None) -> dict:
    """P2a·P2b와 옆에 싣는 다섯. count는 시험용으로 경로 수를 줄일 때만 쓴다."""
    p, w = s["passing"]["P2"], s["loss_rules"]["volatility"]["window_weeks"]
    a, b = s["seeds"]["P2"]
    seeds = range(a, min(b + 1, a + count) if count else b + 1)
    smp, o, base = paths.sample(k, w + 1), p["report_only"], paths.assumed(s)
    late = next(i for i, d in enumerate(k["dates"]) if d[:7] >= o["exclude"][1] and d > s["report_not_gate"]["windows"][0][1])
    go = lambda q, want, **kw: paths.loss_share(q, want, mixes, seeds, s, **kw)
    return {"P2a": go(smp, paths.PLAIN), "P2b": go(smp, base),
            "P2b 달러 연 -1.2%": go(smp, paths.assumed(s, usdkrw=o["usdkrw"])),
            "P2b 모든 주식 4.0%": go(smp, paths.assumed(s, equity_all=o["equity_all"])),
            "P2b 2008년 뺌": go(paths.sample(k, late), base), "P2b 환율 따로": go(smp, base, fx_alone=True),
            "P2b 원화 현금은 실제 금리": go(smp, dict(base, CASH=None))}


def shocks(k, m, s=SETTINGS, count=None) -> list[dict]:
    """회사 충격(E10): 두 폭 × 두 못함 × 두 평균 판."""
    c, (a, b), out = s["company"]["shock"], s["seeds"]["shock"], []
    smp = paths.sample(k, s["loss_rules"]["volatility"]["window_weeks"] + 1)
    for width in (c["tracking_error"], c["tracking_error_side"]):
        for miss in c["relative_return"]:
            for name, want in (("P2a", paths.PLAIN), ("P2b", paths.assumed(s))):
                r = paths.loss_share(smp, want, {"candidate": m}, range(a, min(b + 1, a + count) if count else b + 1), s,
                                     line=c["max_dd_below"], shock=(width, miss))["candidate"]
                out.append({"width": width, "miss": miss, "mean": name, **r})
    return out


def run_all(p: dict, trials: list[float], *, scale: bool, new_trials: int = 0, checker=None, s=SETTINGS, count=None,
            draws=None) -> dict:
    """p: panel.load. trials: 앞서 시험한 안들의 연 샤프. scale: 떨어졌을 때 60·40을 줄일지."""
    d, start, k = s["data"], s["loss_rules"]["volatility"]["window_weeks"], panel.weeks(p, s)
    me = rules.candidate(s)
    rules.check_submission(me, s=s)
    split = p["week_last_day"].index(d["split"]) - start
    base = k["cash"][start + 1:]
    bil = [b / a - 1 for a, b in zip(p["BIL_close"][start:], p["BIL_close"][start + 1:])]
    mixes = {"candidate": me, "C1": rules.comparator("C1", s), "C2": rules.comparator("C2", s)}
    runs = {n: sim.run(k, m, s=s, detail=True) for n, m in mixes.items()}
    c3 = find_c3(k, _vol(runs["candidate"]["navs"]), _vol(runs["C2"]["navs"]), s)
    mixes["C3"] = c3.pop("mix")
    runs["C3"] = sim.run(k, mixes["C3"], s=s, detail=True)
    look = lambda rr: {n: stats.measure(r["navs"], base, split) for n, r in rr.items()}
    main = look(runs)
    cost = look({n: sim.run(k, m, s=s, cost=s["passing"]["P4"]["cost_per_side"]) for n, m in mixes.items()})
    taxed = look({n: sim.run(k, m, s=s, tax=tax.Book(p, s)) for n, m in mixes.items()})
    won = {n: r["navs"] for n, r in runs.items()}
    usd = {n: paths.in_usd(v, k, start) for n, v in won.items()}
    dollar = {n: stats.measure(v, bil, split) for n, v in usd.items()}
    rest = lambda v: {n: v[n] for n in judge.RIVALS}
    # 가. 지수 몫: 회사 자리를 빼고 나머지를 100%로 키운 것. 떼어 보기만 한다
    core = {a: w for a, w in me["weights"].items() if me["roles"][a] != "satellite"}
    alone = rules.mix({a: w / sum(core.values()) for a, w in core.items()}, me["roles"])
    test = {"candidate": me, "C1": mixes["C1"]}
    if scale and c3["scale"] < 100:
        test["줄인 60·40"] = rules.scaled(c3["scale"], rules=False)
    rows = shocks(k, me, s, count)
    x = {"main": main, "cost": cost, "tax": taxed, "usd": dollar, "c3": c3, "c3_gap": c3["gap"], "checker": checker,
         "p2": virtual(k, test, s, count), "shock": rows, "shock_ok": judge.shock_ok(rows, s),
         "chance": stats.chance(won["candidate"], base, [v / sqrt(52) for v in trials],
                                s["passing"]["P5"]["trials_before"] + new_trials),
         "index_only": stats.measure(sim.run(k, alone, s=s)["navs"], base, split),
         "windows": windows(k, runs, mixes, s),
         "cells": judge.cells(main["candidate"], rest(main), stats.intervals(won["candidate"], rest(won), base, s, draws), s),
         "cells_usd": judge.cells(dollar["candidate"], rest(dollar),
                                  stats.intervals(usd["candidate"], rest(usd), bil, s, draws), s),
         "runs": {n: {a: r[a] for a in ("halts", "stuck_weeks", "fees", "fx_fees")} for n, r in runs.items()},
         "daily_krw_dd": None}
    x["gates"] = judge.gates(x, s)
    return finish(x, scale, s)


def finish(x: dict, scale: bool, s=SETTINGS) -> dict:
    word = judge.verdict(x["gates"])
    x.update(verdict=word, headline=judge.headline(x, word, s),
             **{"raise": judge.raise_what(word, scale, (x.get("c3") or {}).get("scale", 100), x.get("shock_ok"), s)})
    return x


def missing(why: str, scale: bool, s=SETTINGS) -> dict:
    """자료가 비면 기간을 줄이지 않고 「보류」로 끝낸다."""
    return finish({"why": why, "gates": judge.gates({}, s)}, scale, s)
