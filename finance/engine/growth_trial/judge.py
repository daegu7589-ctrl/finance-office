"""이김의 뜻, 합격선 P1~P6, 떨어졌을 때 올릴 안, 결과표 글(E12). 숫자를 받아 가르기만 하므로 지어낸 값으로 시험할 수 있다."""
from __future__ import annotations

from finance.engine.growth_trial.rules import SETTINGS

RIVALS = ("C1", "C2", "C3")
PASS, FAIL, HOLD = "합격", "불합격", "보류"


def pick_c3(vols: list[tuple[float, float]], target: float) -> tuple[int, float]:
    """(주식 몫, 변동성) 목록에서 구성안 변동성과 가장 가까운 것의 위치와 차이. 똑같으면 주식이 적은 쪽.
    수익은 받지 않는다."""
    gap = [round(abs(v - target), 12) for _, v in vols]
    i = min(range(len(vols)), key=lambda j: (gap[j], vols[j][0]))
    return i, abs(vols[i][1] - target)


def cells(me: dict, rivals: dict, ci: dict | None = None, s=SETTINGS) -> dict:
    """9칸. 값은 「구성안 - 상대」이고 낙폭은 얕은 만큼을 +로 적는다."""
    w, out = s["win"], {}
    for k, r in rivals.items():
        row = {}
        for name, key, line in (("수익", "cagr", w["annual_return"]), ("샤프", "sharpe", w["sharpe"])):
            d = me[key] - r[key]
            both = all(a > b for a, b in zip(me[f"{key}_halves"], r[f"{key}_halves"]))
            row[name] = {"diff": d, "word": "이김" if d >= line["win"] and both else "짐" if d <= line["lose"] else "비슷함"}
        d = r["max_dd"] - me["max_dd"]
        line = w["max_drawdown"]
        row["낙폭"] = {"diff": d, "word": "이김" if d >= line["win"] else "짐" if d <= -line["lose"] else "비슷함"}
        for name, key in (("수익", "cagr"), ("샤프", "sharpe"), ("낙폭", "max_dd")):
            if ci:
                a, b = ci[k][key]
                a, b = (-b, -a) if key == "max_dd" else (a, b)
                row[name]["ci"] = [a, b]
                if a <= 0 <= b:
                    row[name]["note"] = f"점수로만 {'앞섬' if row[name]['diff'] > 0 else '뒤짐'}, 우연과 구분 안 됨"
        out[k] = row
    return out


def _all(xs):
    """하나라도 거짓이면 거짓, 거짓 없이 못 잰 것이 있으면 None."""
    xs = list(xs)
    return False if any(x is False for x in xs) else None if any(x is None for x in xs) else True


def gates(x: dict, s=SETTINGS) -> dict:
    """x: main·cost·tax(포트폴리오마다의 지표), p2(판마다의 몫), chance, c3_gap, checker(독립 검증자의 값).
    없는 것은 None으로 두면 「못 잼」이 된다."""
    p, me = s["passing"], (x.get("main") or {}).get("candidate")
    same = x.get("c3_gap") is not None and x["c3_gap"] <= s["comparators"]["C3"]["hold_if_gap_above"]

    def beats(run, margin, halves=False, strict=False):
        r = x.get(run)
        out = []
        for c in RIVALS:
            if not r or c not in r or (c == "C3" and not same):
                out.append(None)
                continue
            d = r["candidate"]["sharpe"] - r[c]["sharpe"]
            ok = d > margin if strict else d >= margin
            out.append(ok and (not halves or all(a > b for a, b in zip(r["candidate"]["sharpe_halves"], r[c]["sharpe_halves"]))))
        return _all(out)

    p2 = x.get("p2") or {}
    share = [p2[v]["candidate"]["share"] >= p["P2"]["share_ok"] if v in p2 else None for v in ("P2a", "P2b")]
    ch = x.get("chance")
    return {"P1": me["max_dd"] < p["P1"]["max_dd_below"] if me else None, "P2": _all(share),
            "P3": beats("main", p["P3"]["margin"], halves=p["P3"]["both_halves"]),
            "P4": _all([beats("cost", p["P4"]["margin_above"], strict=True), beats("tax", p["P4"]["margin_above"], strict=True)]),
            "P5": ch["probability"] >= p["P5"]["probability"] if ch else None, "P6": _checked(x, s)}


def _checked(x, s):
    """독립 검증자의 값과 견준다. 구성안과 상대 셋 모두 네 숫자가 맞아야 한다."""
    v, lim = x.get("checker"), s["passing"]["P6"]
    if not v or not x.get("main") or not x.get("tax"):
        return None
    out = []
    for k in ("candidate", *RIVALS):
        a = v.get(k) or {}
        mine = dict(x["main"][k], after_tax_cagr=x["tax"][k]["cagr"])
        out += [abs(a[m] - mine[m]) <= lim[m] if a.get(m) is not None else None for m in lim]
    return _all(out)


def verdict(g: dict) -> str:
    r = _all(g.values())
    return PASS if r else FAIL if r is False else HOLD


def raise_what(word: str, scale: bool, k: int, shock_ok, s=SETTINGS) -> dict:
    """무엇을 올리나. scale: 떨어졌을 때 60:40을 C3의 k%로 줄이고 원화 현금을 넣을지(잠글 json의 on_fail.scaled_down)."""
    if word == HOLD:
        return {"what": "올리지 않음", "days_to_fill": s["on_fail"]["on_hold"]["days_to_fill"]}
    if word == PASS:
        return {"what": "구성안", "weights": s["subjects"]["portfolio"],
                "real_money": "낼 수 있음" if shock_ok else "내지 않음(충격 시험 불합격이거나 못 잼)"}
    f = min(k, 100) / 100 if scale else 1.0   # C3가 주식을 올린 쪽이면 줄일 것이 없다
    w = {a: v * f for a, v in s["on_fail"]["hold_as"].items()}
    return {"what": "줄인 60·40(원화 현금 넣음)" if f < 1 else "단순한 60·40", "scale": f, "stop": s["on_fail"]["stop"],
            "weights": dict(w, KRW_CASH=1 - f) if f < 1 else w}


def shock_ok(rows: list[dict], s=SETTINGS):
    """정한 폭(11.1%)에서 두 평균 판, 두 못함이 모두 95% 이상이어야 한다. 폭 15%는 옆에 적기만 한다."""
    c = s["company"]["shock"]
    got = [r["share"] >= c["share_ok"] for r in rows if r["width"] == c["tracking_error"]]
    return all(got) if len(got) == 2 * len(c["relative_return"]) else None


def headline(x: dict, word: str, s=SETTINGS) -> list[str]:
    """첫 세 줄. 첫 줄에 60·40이 한도를 넘었는지와 C1과의 원화 수익 차이를 쓴다."""
    p, main, p2 = s["passing"], x.get("main") or {}, x.get("p2") or {}
    if not main:
        return [f"{word}: {x.get('why', '잴 수 없었다')}", "", ""]
    bad = [f"P1 최대 낙폭 {main['C1']['max_dd']:.1%}"] if main["C1"]["max_dd"] >= p["P1"]["max_dd_below"] else []
    bad += [f"{v} {1 - p2[v]['C1']['share']:.1%}(한도 {1 - p['P2']['share_ok']:.0%})" for v in ("P2a", "P2b")
            if v in p2 and p2[v]["C1"]["share"] < p["P2"]["share_ok"]]
    d = main["candidate"]["cagr"] - main["C1"]["cagr"]
    one = (f"60·40이 손실 한도를 넘는다: {', '.join(bad)}. " if bad else "") + \
        f"구성안은 C1보다 원화로 해마다 {abs(d) * 100:.2f}%p {'더' if d >= 0 else '덜'} 벌었다."
    line, over = p["P1"]["max_dd_below"], []
    for r in x.get("windows") or []:
        for tag, key in (("원화", "krw"), ("달러", "usd"), ("원/달러 -15% 겹침", "krw_fx_shock")):
            if (r.get(key) or {}).get("candidate", 0) >= line:
                over.append(f"{r['from']}~{r['to']} {tag} {r[key]['candidate']:.1%}")
    usd = (x.get("usd") or {}).get("candidate")
    if usd and usd["max_dd"] >= line:
        over.append(f"전체 달러 {usd['max_dd']:.1%}")
    return [one, f"판정: {word}", f"구성안 낙폭이 {line:.0%}를 넘은 곳: {', '.join(over) or '없음'}"]


def report(x: dict) -> str:
    """결과표 글. 반올림은 여기서만 한다."""
    say = {True: "넘음", False: "못 넘음", None: "못 잼"}
    out = [*x["headline"], "", "합격선: " + ", ".join(f"{k} {say[v]}" for k, v in x["gates"].items())]
    for title, key in (("원화", "cells"), ("달러(합격선 아님)", "cells_usd")):
        if x.get(key):
            out += ["", f"## {title}", "| 상대 | 잣대 | 차이 | 판정 | 90% 구간 | |", "|---|---|---|---|---|---|"]
            for c, row in x[key].items():
                for n, v in row.items():
                    f = (lambda z: f"{z:+.3f}") if n == "샤프" else (lambda z: f"{z * 100:+.2f}%p")
                    ci = " ~ ".join(f(z) for z in v["ci"]) if "ci" in v else ""
                    out.append(f"| {c} | {n} | {f(v['diff'])} | {v['word']} | {ci} | {v.get('note', '')} |")
    if x.get("windows"):
        out += ["", "## 네 위기의 구성안 낙폭", "| 기간 | 원화 | 달러 | 원/달러 -15%를 겹침 |", "|---|---|---|---|"]
        for r in x["windows"]:
            f = r.get("krw_fx_shock")
            out.append(f"| {r['from']}~{r['to']} | {r['krw']['candidate']:.1%} | {r['usd']['candidate']:.1%} | "
                       f"{f'{f['candidate']:.1%}' if f else '해당 없음'} |")
    if x.get("p2"):
        out += ["", "## 10년 안에 -25%에 닿지 않은 경로의 몫(원화 / 달러)"]
        out += [f"- {v} {n}: {r['share']:.1%} / {r['share_usd']:.1%}" for v, row in x["p2"].items() for n, r in row.items()]
    if x.get("shock"):
        out += ["", f"회사 충격 시험: {({True: '합격', False: '충격 시험 불합격', None: '못 잼'})[x['shock_ok']]}"]
        out += [f"- 폭 {r['width']:.1%}, 해마다 {r['miss']:+.0%}, {r['mean']}: {r['share']:.1%}" for r in x["shock"]]
    if x.get("runs"):
        out += ["", "묶인 주 수: " + ", ".join(f"{k} {v['stuck_weeks']}" for k, v in x["runs"].items()),
                "정지선에 닿은 횟수: " + ", ".join(f"{k} {len(v['halts'])}" for k, v in x["runs"].items())]
    if x.get("c3"):
        c = x["c3"]
        out.append(f"C3: {c['name']}, 변동성 차이 {c['gap'] * 100:.3f}%p" + (" (0.25%p를 넘음)" if c["large"] else ""))
    out += ["날마다 잰 원화 낙폭: 못 잼(잠글 자료에 일별 값이 없다)", f"올릴 안: {x['raise']}"]
    return "\n".join(out) + "\n"
