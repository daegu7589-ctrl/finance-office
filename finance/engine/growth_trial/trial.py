"""한 번에 돌리기: 구성안과 C1~C3, 비용·세금 판, 가상 시세, 회사 충격, 구간, 달러, 네 위기를 모아 결과표를 만든다."""
from __future__ import annotations

import copy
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


def signals(runs: dict) -> dict:
    """신호가 켜진 주 수와 원화 현금의 몫. 신호가 없을 때의 현금은 시가 체결에서 남은 우수리뿐이어야 한다."""
    out = {}
    for n, r in runs.items():
        on = [c for c, y in zip(r["cash_share"][1:], r["signal"][1:]) if y]
        off = [c for c, y in zip(r["cash_share"][1:], r["signal"][1:]) if not y]
        out[n] = {"weeks": len(on), "cash_on": sum(on) / len(on) if on else 0.0, "idle_max": max(off, default=0.0)}
    return out


def _moved(m: dict, change: dict) -> dict:
    """비중을 다른 상품으로 옮긴 구성. change: 옮길 상품 → 받을 상품."""
    w = {}
    for a, v in m["weights"].items():
        w[change.get(a, a)] = w.get(change.get(a, a), 0.0) + v
    roles = {a: m["roles"].get(a, "core") for a in w}
    return rules.mix(w, roles, m["price"], m["rules"])


def sensitivity(k: dict, mixes: dict, look, s=SETTINGS) -> dict:
    """여섯 가지만 본다. 본 판에서 찾은 C3 비중을 그대로 쓴다. 합격과 채택에 쓰지 않는다."""
    z, me = s["sensitivity"], mixes["candidate"]
    low = copy.deepcopy(s)
    low["loss_rules"]["volatility"]["cap"] = z["vol_cap"]
    go = lambda mm, conf=s, **kw: look({n: sim.run(k, m, s=conf, **kw) for n, m in mm.items()})
    return {"신호·정지선을 모두 끔": go({n: dict(m, rules=False) for n, m in mixes.items()}),
            f"변동성 상한 {z['vol_cap']:.0%}": go(mixes, low),
            f"비용 한쪽 {z['cost_per_side']:.1%}": go(mixes, cost=z["cost_per_side"]),
            "C1을 VTI·BND로": go(dict(mixes, C1=rules.mix(z["c1_as"], rules=False))),
            "KTB3Y를 BND로": go(dict(mixes, candidate=_moved(me, {"KTB3Y": z["ktb3y_as"]}))),
            "미국 밖 주식을 VTI로": go(dict(mixes, candidate=_moved(me, {"EFA": z["non_us_as"], "EEM": z["non_us_as"]})))}


def run_all(p: dict, trials: list[float], *, new_trials: int = 0, checker=None, s=SETTINGS, count=None, draws=None) -> dict:
    """p: panel.load. trials: 앞서 시험한 안들의 연 샤프. checker: 독립 검증자의 값."""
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
    look = lambda rr: {n: stats.measure(r["navs"], base, split, r["navs_before_exit"]) for n, r in rr.items()}
    main = look(runs)
    high = s["passing"]["P4"]["cost_per_side"]   # P4의 세 판. C3는 본 판에서 찾은 비중 그대로다
    cost = look({n: sim.run(k, m, s=s, cost=high) for n, m in mixes.items()})
    taxed = look({n: sim.run(k, m, s=s, tax=tax.Book(p, s)) for n, m in mixes.items()})
    both = look({n: sim.run(k, m, s=s, cost=high, tax=tax.Book(p, s)) for n, m in mixes.items()})
    won = {n: r["navs"] for n, r in runs.items()}
    usd = {n: paths.in_usd(v, k, start) for n, v in won.items()}
    dollar = {n: stats.measure(v, bil, split) for n, v in usd.items()}
    rest = lambda v: {n: v[n] for n in judge.RIVALS}
    # 가. 지수 몫: 회사 자리를 빼고 나머지를 100%로 키운 것. 떼어 보기만 한다
    core = {a: w for a, w in me["weights"].items() if me["roles"][a] != "satellite"}
    alone = rules.mix({a: w / sum(core.values()) for a, w in core.items()}, me["roles"])
    test = {"candidate": me, "C2": mixes["C2"], "네 상품": rules.fallback(s)}
    rows = shocks(k, me, s, count)
    x = {"main": main, "cost": cost, "tax": taxed, "cost_tax": both, "usd": dollar, "c3": c3, "c3_gap": c3["gap"], "checker": checker,
         "p2": virtual(k, test, s, count), "shock": rows, "shock_ok": judge.shock_ok(rows, s),
         "chance": stats.chance(won["candidate"], base, [v / sqrt(52) for v in trials],
                                s["passing"]["P5"]["trials_before"] + new_trials),
         "index_only": stats.measure(sim.run(k, alone, s=s)["navs"], base, split),
         "windows": windows(k, runs, mixes, s),
         "cells": judge.cells(main["candidate"], rest(main), stats.intervals(won["candidate"], rest(won), base, s, draws), s),
         "cells_usd": judge.cells(dollar["candidate"], rest(dollar),
                                  stats.intervals(usd["candidate"], rest(usd), bil, s, draws), s),
         "runs": {n: {a: r[a] for a in ("halts", "stuck_weeks", "fees", "fx_fees")} for n, r in runs.items()},
         "signals": signals(runs), "sensitivity": sensitivity(k, mixes, look, s)}
    x["gates"] = judge.gates(x, s)
    return finish(x, s)


def finish(x: dict, s=SETTINGS) -> dict:
    word = judge.verdict(x["gates"])
    x.update(verdict=word, headline=judge.headline(x, word, s), **{"raise": judge.raise_what(word, x.get("shock_ok"), s)})
    return x


def missing(why: str, s=SETTINGS) -> dict:
    """자료가 비면 기간을 줄이지 않고 「보류」로 끝낸다."""
    return finish({"why": why, "gates": judge.gates({}, s)}, s)
