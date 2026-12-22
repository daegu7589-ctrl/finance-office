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
    g = {"P1": me["max_dd"] < p["P1"]["max_dd_below"] if me else None, "P2": _all(share),
            "P3": beats("main", p["P3"]["margin"], halves=p["P3"]["both_halves"]),
            "P4": _all([beats(v, p["P4"]["margin_above"], strict=True) for v in p["P4"]["runs"]]),
            "P5": ch["probability"] >= p["P5"]["probability"] if ch else None}
    return dict(g, P6=_checked(x, g, s))


def _checked(x, g, s):
    """독립 검증자의 값과 견준다. 구성안과 상대 셋 모두 네 숫자가 맞고, 검증자의 P1~P5 합격 여부가 우리와 같아야 한다.
    어느 한쪽이라도 불합격이면 전체가 불합격이다."""
    v, lim = x.get("checker"), s["passing"]["P6"]
    if not v or not x.get("main") or not x.get("tax"):
        return None
    out = []
    for k in ("candidate", *RIVALS):
        a = v.get(k) or {}
        mine = dict(x["main"][k], after_tax_cagr=x["tax"][k]["cagr"])
        out += [abs(a[m] - mine[m]) <= lim[m] if a.get(m) is not None else None
                for m in ("cagr", "max_dd", "sharpe", "after_tax_cagr")]
    theirs = v.get("gates") or {}
    out += [False if theirs.get(n) is False else None if None in (theirs.get(n), mine) else theirs[n] == mine for n, mine in g.items()]
    return _all(out)


def verdict(g: dict) -> str:
    r = _all(g.values())
    return PASS if r else FAIL if r is False else HOLD


def raise_what(word: str, shock_ok, s=SETTINGS) -> dict:
    """무엇을 올리나. 떨어지면 C2와 같은 신호·정지선을 단 60·40을 네 상품으로 나눠, 원화 현금 0%로 시작한다. 줄이지 않는다."""
    if word == HOLD:
        return {"what": "올리지 않음", "days_to_fill": s["on_fail"]["on_hold"]["days_to_fill"]}
    if word == PASS:
        return {"what": "구성안", "weights": s["subjects"]["portfolio"],
                "real_money": "낼 수 있음" if shock_ok else "내지 않음(충격 시험 불합격이거나 못 잼)"}
    o = s["on_fail"]
    return {"what": "60·40에 같은 신호와 정지선(C2)", "weights": dict(o["hold_as"]), "start_krw_cash": o["start_krw_cash"],
            "vol_cap": s["loss_rules"]["volatility"]["cap"], "stop": o["stop"]}


def shock_ok(rows: list[dict], s=SETTINGS):
    """정한 폭(11.1%)에서 두 평균 판, 두 못함이 모두 95% 이상이어야 한다. 폭 15%는 옆에 적기만 한다."""
    c = s["company"]["shock"]
    got = [r["share"] >= c["share_ok"] for r in rows if r["width"] == c["tracking_error"]]
    return all(got) if len(got) == 2 * len(c["relative_return"]) else None


def headline(x: dict, word: str, s=SETTINGS) -> list[str]:
    """첫 네 줄. 첫 줄에 떨어지면 올릴 60·40이 한도를 넘는지와 원화 수익 차이, 넷째 줄에 만든 국채 값을 쓴다."""
    p, main, p2, k = s["passing"], x.get("main") or {}, x.get("p2") or {}, s["data"]["ktb3y"]
    q = k["vs_114260"]
    made = f"한국 국채 3년은 금리로 만든 값이다. 3판보다 느슨하게 한 예외다. 114260과 {q['weeks']}주를 견주면 주간 상관 {q['corr']}, " \
           f"기울기 {q['slope']}, 차이의 표준편차 {q['diff_sd_weekly'] * 100:.3f}%p다. 보수 연 {k['fee'] * 100:g}%를 뺐다."
    if not main:
        return [f"{word}: {x.get('why', '잴 수 없었다')}", "", "", made]
    bad = [f"P1 최대 낙폭 {main['C2']['max_dd']:.1%}"] if main["C2"]["max_dd"] >= p["P1"]["max_dd_below"] else []
    for n, tag in (("C2", ""), ("네 상품", "네 상품으로 나누면 ")):
        bad += [f"{tag}{v} {1 - p2[v][n]['share']:.1%}(한도 {1 - p['P2']['share_ok']:.0%})" for v in ("P2a", "P2b")
                if n in p2.get(v, {}) and p2[v][n]["share"] < p["P2"]["share_ok"]]
    diff = []
    for c in ("C1", "C2"):
        d = main["candidate"]["cagr"] - main[c]["cagr"]
        diff.append(f"{c}보다 해마다 {abs(d) * 100:.2f}%p {'더' if d >= 0 else '덜'}")
    one = (f"떨어지면 올릴 60·40이 손실 한도를 넘는다: {', '.join(bad)}. " if bad else "") + f"구성안은 원화로 {', '.join(diff)} 벌었다."
    line, over = p["P1"]["max_dd_below"], []
    for r in x.get("windows") or []:
        for tag, key in (("원화", "krw"), ("달러", "usd"), ("원/달러 -15% 겹침", "krw_fx_shock")):
            if (r.get(key) or {}).get("candidate", 0) >= line:
                over.append(f"{r['from']}~{r['to']} {tag} {r[key]['candidate']:.1%}")
    usd = (x.get("usd") or {}).get("candidate")
    if usd and usd["max_dd"] >= line:
        over.append(f"전체 달러 {usd['max_dd']:.1%}")
    return [one, f"판정: {word}. P1과 P2는 돌리기 전에 답을 알던 선이다. 진짜로 갈리는 것은 P3·P4다",
            f"구성안 낙폭이 {line:.0%}를 넘은 곳: {', '.join(over) or '없음'}", made]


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
    if x.get("signals"):
        out += ["", "## 신호와 원화 현금", "| | 신호가 켜진 주 | 그때 원화 현금 평균 | 신호가 없을 때 가장 많았던 원화 현금 |", "|---|---|---|---|"]
        out += [f"| {n} | {v['weeks']} | {v['cash_on']:.1%} | {v['idle_max']:.2%} |" for n, v in x["signals"].items()]
    if x.get("sensitivity"):
        out += ["", "## 민감도(합격과 채택에 쓰지 않는다)", "| 바꾼 것 | 구성안 원화 낙폭 | " + " | ".join(
            f"{c}와의 연수익 / 샤프 차이" for c in RIVALS) + " |", "|---|---|---|---|---|"]
        for n, v in x["sensitivity"].items():
            me = v["candidate"]
            out.append(f"| {n} | {me['max_dd']:.1%} | " + " | ".join(
                f"{(me['cagr'] - v[c]['cagr']) * 100:+.2f}%p / {me['sharpe'] - v[c]['sharpe']:+.3f}" for c in RIVALS) + " |")
    out += ["", "날마다 잰 원화 낙폭은 싣지 않는다(잠근 자료가 주간이라 못 잰다).", f"올릴 안: {x['raise']}"]
    return "\n".join(out) + "\n"
