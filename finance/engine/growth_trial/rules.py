"""규칙의 숫자. 잠글 글(md)·기계용 판(json)·이 표가 하나라도 다르면 멈춘다(E13). 역할표와 한도 검사도 여기 있다(E4, E6)."""
from __future__ import annotations

SHA = "22208e4f6c439bba22f1b7343cbdc209a55b8fa38cd5076df87436e654021a74"

# json과 같은 모양으로 적는다. 여기 적힌 값은 json의 같은 자리와 모두 같아야 한다.
SETTINGS = {
    "decided": {"verdict_currency": "KRW"},
    "subjects": {
        "candidates_allowed": 1, "net_trades": False,
        "portfolio": {"CO_SLOT": 0.05, "EFA": 0.18, "EEM": 0.05, "VTI": 0.27, "AGG": 0.225, "KRW_CASH": 0.225},
        "roles": {"CO_SLOT": "satellite", "EFA": "core", "EEM": "core", "VTI": "core", "AGG": "core", "KRW_CASH": "cash"},
        "price_source": {"CO_SLOT": "VTI"},
        "checked_before_submission": {"max_item": 0.3, "max_lookthrough": 0.1, "co_slot_exempt": True},
        "limits_off_for_comparators_too": True,
        "off_values": {"satellite_item": 0.1}},
    "company": {
        "band": {"of_book": 0.001, "of_target": 0.2, "take": "max", "on_loss_rule_cut": 0},
        "shock": {"tracking_error": 0.111, "tracking_error_side": 0.15, "relative_return": [0.0, -0.03],
                  "paths_each": 1000, "share_ok": 0.95, "max_dd_below": 0.25}},
    "comparators": {
        "C1": {"SPY": 0.6, "AGG": 0.4, "loss_rules": False},
        "C2": {"SPY": 0.6, "AGG": 0.4, "loss_rules": True},
        "C3": {"loss_rules": True, "grid": 0.01, "report_gap_above": 0.0025, "hold_if_gap_above": 0.01,
               "max_equity": 1.0, "uses_returns": False}},
    "win": {"annual_return": {"win": 0.003, "lose": -0.003, "both_halves": True},
            "sharpe": {"win": 0.05, "lose": -0.05, "both_halves": True},
            "max_drawdown": {"win": 0.02, "lose": 0.02},
            "ci": {"level": 0.9, "block_weeks": 26, "draws": 10000, "seed": 9000}},
    "loss_rules": {
        "index_band": 0.01, "volatility": {"cap": 0.15, "window_weeks": 26},
        "halve": {"drawdown": 0.16, "only": "satellite"}, "stop": {"drawdown": 0.25}, "step_up": 0.25,
        "resume": {"test_weeks": 13, "start": 0}, "verdict_peak_reset": False, "all_bands_zero_on_cut": True},
    "data": {
        "weeks": 1028, "columns": 44, "sha256": SHA, "need_values_from": "2007-04-13", "start": "2007-10-12",
        "split": "2018-01-05", "end": "2026-12-18", "krw_cash": {"minus": 0.002}, "cost_per_side": 0.003,
        "fx_cost_per_side": 0.002,
        "tax": {"dividend": 0.15, "capital_gain": 0.22, "deduction_krw": 0, "krw_interest": 0.154,
                "carry_loss": False, "pay_month": 5, "liquidate_at_end": True}},
    "passing": {
        "P1": {"max_dd_below": 0.25},
        "P2": {"paths": 2000, "years": 10, "block_weeks": 26, "share_ok": 0.95, "max_dd_below": 0.25,
               "P2b": {"equity_all": 0.05, "us_agg_bond": 0.052, "usdkrw": 0.0, "krw_cash": 0.027},
               "report_only": {"usdkrw": -0.012, "equity_all": 0.04, "exclude": ["2007-10", "2009-03"]}},
        "P3": {"margin": 0.05, "both_halves": True},
        "P4": {"margin_above": 0, "cost_per_side": 0.005, "after_tax": True},
        "P5": {"probability": 0.95, "trials_before": 65},
        "P6": {"cagr": 0.0005, "max_dd": 0.001, "sharpe": 0.01, "after_tax_cagr": 0.001}},
    "on_fail": {"vol_cap": False, "stop": -0.25, "hold_as": {"SPY": 0.3, "VTI": 0.3, "AGG": 0.2, "BND": 0.2},
                "company": False, "on_hold": {"raise_candidate": False, "days_to_fill": 60},
                "tests_max_on_this_period": 2},
    "seeds": {"P2": [1000, 2999], "shock": [7000, 7999], "ci": 9000},
    "report_not_gate": {"windows": [["2007-10-12", "2009-03-06"], ["2020-02-14", "2020-03-20"],
                                    ["2021-12-31", "2022-10-14"], ["2026-06-05", "2026-12-18"]], "fx_shock": -0.15}}

BONDS = ("AGG", "BND")
EQUITIES = ("SPY", "VTI", "EFA", "EEM")
# 규칙 1절에 적힌 1위 종목 몫(2차 자료). 표에 없는 상품(EEM)은 전체를 이름 모를 한 회사로 본다. 채권은 회사 투시에서 뺀다.
TOP_NAMES = {"VTI": {"Apple": 0.0691}, "SPY": {}, "EFA": {"EFA 1위": 0.0273}, "AGG": {}, "BND": {}}


class RuleError(Exception):
    """글·json·코드가 다르거나 받을 수 없는 구성안이다."""


def mix(weights: dict, roles: dict | None = None, price: dict | None = None, rules: bool = True) -> dict:
    """한 포트폴리오. 역할은 이름으로 짐작하지 않는다. 역할표에 없으면 받지 않는다."""
    roles = roles or {s: "cash" if s == "KRW_CASH" else "core" for s in weights}
    if set(weights) - set(roles) or not set(roles.values()) <= {"core", "satellite", "cash"}:
        raise RuleError("역할표에 없는 상품이거나 모르는 역할이다")
    if abs(sum(weights.values()) - 1) > 1e-9 or min(weights.values()) < 0:
        raise RuleError("비중의 합이 100%가 아니거나 음수가 있다")
    return {"weights": dict(weights), "roles": {s: roles[s] for s in weights}, "price": dict(price or {}), "rules": rules}


def candidate(s=SETTINGS) -> dict:
    x = s["subjects"]
    return mix(x["portfolio"], x["roles"], x["price_source"])


def comparator(name: str, s=SETTINGS) -> dict:
    c = s["comparators"][name]
    return mix({k: v for k, v in c.items() if k != "loss_rules"}, rules=c["loss_rules"])


def scaled(k: int, rules: bool = True) -> dict:
    """60:40을 k%로 줄이고 나머지를 원화 현금으로 채운 것."""
    w = {"SPY": 0.6 * k / 100, "AGG": 0.4 * k / 100}
    w["KRW_CASH"] = 1 - w["SPY"] - w["AGG"]
    return mix({a: max(0.0, b) for a, b in w.items()}, rules=rules)


def raised(j: int) -> dict:
    """주식을 j%p 올린 것. 빚은 없다."""
    return mix({"SPY": (60 + j) / 100, "AGG": (40 - j) / 100})


def limit(weights: dict, roles: dict, on: bool, s=SETTINGS) -> dict:
    """상품당·위성 하나 한도. 시험에서는 모두 끈다(on=False). 켜면 넘는 몫을 원화 현금으로 옮긴다."""
    if not on:
        return dict(weights)
    x = s["subjects"]
    cap = {"core": x["checked_before_submission"]["max_item"], "satellite": x["off_values"]["satellite_item"], "cash": 1.0}
    out = {k: min(v, cap[roles[k]]) for k, v in weights.items()}
    out["KRW_CASH"] = out.get("KRW_CASH", 0.0) + sum(weights.values()) - sum(out.values())
    return out


def check_submission(m: dict, top=None, s=SETTINGS) -> dict:
    """내기 전 검사: 상품당 30%, 한 회사 10%. 회사 자리는 모두 한 회사로 채운다고 본다(가장 나쁜 경우)."""
    lim, top = s["subjects"]["checked_before_submission"], TOP_NAMES if top is None else top
    core = {k: w for k, w in m["weights"].items() if m["roles"][k] == "core"}
    over = {k: w for k, w in core.items() if w > lim["max_item"] + 1e-12}
    if over:
        raise RuleError(f"상품당 {lim['max_item']:.0%}를 넘는다: {over}")
    slot, names, unknown = sum(w for k, w in m["weights"].items() if m["roles"][k] == "satellite"), {}, []
    for k, w in core.items():
        if k not in top:
            unknown.append(k)
        for n, share in top.get(k, {f"{k}의 모르는 회사": 1.0}).items():
            names[n] = names.get(n, 0.0) + w * share
    worst = max(names.items(), key=lambda x: x[1], default=("없음", 0.0))
    if worst[1] + slot > lim["max_lookthrough"] + 1e-12:
        raise RuleError(f"한 회사가 {lim['max_lookthrough']:.0%}를 넘을 수 있다: {worst[0]} {worst[1] + slot:.4f}")
    return {"max_item": max(core.values(), default=0.0), "worst_company": worst[0], "worst_share": worst[1] + slot,
            "unknown": unknown}


def _pct(x):
    return f"{x * 100:.10g}"


def snippets(s=SETTINGS) -> list[str]:
    """잠글 글에 그대로 있어야 하는 문장. 숫자는 표에서 만든다."""
    p, d, lr, c = s["passing"], s["data"], s["loss_rules"], s["comparators"]
    a, t, sh, w = p["P2"]["P2b"], d["tax"], s["company"]["shock"], s["win"]
    port, src = s["subjects"]["portfolio"], s["subjects"]["price_source"]
    vol, halve, stop = lr["volatility"], lr["halve"]["drawdown"], lr["stop"]["drawdown"]
    out = [f"| VTI | {_pct(port['VTI'])}% | core | VTI | {a['equity_all']:.1%} |",
           f"| CO_SLOT(회사 20곳) | {_pct(port['CO_SLOT'])}% | satellite | {src['CO_SLOT']}에서 빌림 | {a['equity_all']:.1%} |",
           f"| EFA | {_pct(port['EFA'])}% | core | EFA | {a['equity_all']:.1%} |",
           f"| EEM | {_pct(port['EEM'])}% | core | EEM | {a['equity_all']:.1%} |",
           f"| AGG | {_pct(port['AGG'])}% | core | AGG | {a['us_agg_bond']:.1%} |",
           f"| KRW_CASH | {_pct(port['KRW_CASH'])}% | cash | 기준금리-{_pct(d['krw_cash']['minus'])}%p | {a['krw_cash']:.1%} |",
           f"| C1 | SPY {c['C1']['SPY']:.0%}, AGG {c['C1']['AGG']:.0%}를 달마다 되맞춤 |",
           f"| 수익(비용 뒤 연수익) | 전체 +{_pct(w['annual_return']['win'])}%p 이상이고 앞·뒤 모두 높음 | 이김도 짐도 아님 | 전체 {_pct(w['annual_return']['lose'])}%p 이하 |",
           f"| 흔들림 대비 수익(샤프) | 전체 +{w['sharpe']['win']} 이상이고 앞·뒤 모두 높음 | 이김도 짐도 아님 | 전체 {w['sharpe']['lose']} 이하 |",
           f"| 낙폭 | {_pct(w['max_drawdown']['win'])}%p 이상 얕음 | 이김도 짐도 아님 | {_pct(w['max_drawdown']['lose'])}%p 이상 깊음 |",
           f"90% 구간({w['ci']['block_weeks']}주 덩어리, {w['ci']['draws']:,}번, 난수 {w['ci']['seed']})",
           f"차이가 {_pct(c['C3']['report_gap_above'])}%p를 넘으면", f"{_pct(c['C3']['hold_if_gap_above'])}%p를 넘으면 견줄 수 없으므로",
           f"| 변동성 상한 {vol['cap']:.0%} |", f"최근 {vol['window_weeks']}주에 넣어 원화로 잼",
           f"낙폭 {halve:.0%} 미만일 때, 매월 첫 주말에 배율 {lr['step_up']}씩", f"| 절반선 -{halve:.0%} |", f"| 정지선 -{stop:.0%} |",
           f"시험에서는 {lr['resume']['test_weeks']}주 뒤로 가정하고 배율 {lr['resume']['start']}에서 매월 {lr['step_up']}씩",
           f"| 기간 | {d['start']}~{d['end']}. 앞 기간은 {d['split']}까지", f"모든 상품에 {d['need_values_from']}부터의 값",
           f"sha256 `{d['sha256']}`", f"{d['weeks']:,}줄, {d['columns']}열",
           f"한쪽 {_pct(d['cost_per_side'])}%. 원화와 달러를 바꾼 금액에 한쪽 {_pct(d['fx_cost_per_side'])}%를 더한다",
           f"배당 {_pct(t['dividend'])}%, 양도차익 {_pct(t['capital_gain'])}%, 공제 {t['deduction_krw']}원, 원화 이자 {_pct(t['krw_interest'])}%",
           f"다음 해 {t['pay_month']}월 첫 주말에 현금에서 내고",
           f"| P1 | 실제 과거의 최대 낙폭이 {_pct(p['P1']['max_dd_below'])}% 미만 |",
           f"| P2 | 가상 시세 {p['P2']['paths']:,}개({p['P2']['years']}년, {p['P2']['block_weeks']}주 덩어리, 환율과 금리도 같은 주로 묶음)의 {p['P2']['share_ok']:.0%} 이상이 {_pct(p['P2']['max_dd_below'])}% 미만.",
           f"| P3 | 샤프가 C1·C2·C3 **모두**보다 전체 +{p['P3']['margin']} 이상, 앞·뒤 기간 모두 높음 |",
           f"| P4 | 거래 비용을 한쪽 {_pct(p['P4']['cost_per_side'])}%로 올려도, 세금을 빼도",
           f"확률 {p['P5']['probability']:.0%} 이상. 시험 횟수는 **{p['P5']['trials_before']}**에 새로 본 것을 더함",
           f"연수익 {_pct(p['P6']['cagr'])}%p, 낙폭 {_pct(p['P6']['max_dd'])}%p, 샤프 {p['P6']['sharpe']} 안에서 맞음(세금 전). 세후 연수익은 {_pct(p['P6']['after_tax_cagr'])}%p 안",
           f"연 {a['equity_all']:.1%}, 종합채권 {a['us_agg_bond']:.1%}, 원/달러 {_pct(a['usdkrw'])}%, 원화 현금 {a['krw_cash']:.1%}",
           f"달러 연 {_pct(p['P2']['report_only']['usdkrw'])}%, 모든 주식 {p['P2']['report_only']['equity_all']:.1%}, {'~'.join(p['P2']['report_only']['exclude'])}을 뺀 표본",
           f"난수({s['seeds']['P2'][0]}~{s['seeds']['P2'][1]}, 충격 {s['seeds']['shock'][0]}~{s['seeds']['shock'][1]}, 구간 {s['seeds']['ci']})",
           f"c={d['cost_per_side']}(P4는 {p['P4']['cost_per_side']}), x={d['fx_cost_per_side']}",
           f"띠: 지수 {lr['index_band']}. `CO_SLOT`은 하나의 보유로 보고 max({s['company']['band']['of_book']}, {s['company']['band']['of_target']}×배율을 곱한 목표 비중)",
           f"폭 {sh['tracking_error']}, 못함 {sh['relative_return'][0]:.0f}과 {sh['relative_return'][1]}", f"폭 {sh['tracking_error_side']:.0%}도 함께 본다",
           f"횟수 K를 따로 받게** 바꾸고 K={p['P5']['trials_before']}",
           "SPY {SPY}·VTI {VTI}·AGG {AGG}·BND {BND}으로 나눈다".format(**{k: _pct(v) for k, v in s["on_fail"]["hold_as"].items()}),
           f"원/달러 {_pct(s['report_not_gate']['fx_shock'])}%를 고르게 겹친 낙폭",
           f"잠근 날부터 {s['on_fail']['on_hold']['days_to_fill']}일 안에", f"이번을 포함해 모두 {s['on_fail']['tests_max_on_this_period']}번"]
    out += [f"| {a}~{b} | " for a, b in s["report_not_gate"]["windows"]]
    return out


def _differ(want, got, at=""):
    if isinstance(want, dict):
        if not isinstance(got, dict):
            return [at]
        out = [] if at not in _CLOSED or set(want) == set(got) else [at]
        return out + [x for k in want for x in _differ(want[k], got.get(k), f"{at}.{k}".strip("."))]
    same = type(want) is type(got) or {type(want), type(got)} == {int, float}
    return [] if same and want == got else [at]


_CLOSED = ("subjects.portfolio", "subjects.roles", "subjects.price_source", "on_fail.hold_as")   # 더 든 것도 없어야 하는 표


def compare(text: str, doc: dict, selected: dict | None = None, s=SETTINGS) -> dict:
    """글·json·코드·구성안을 견준다. 다르면 멈춘다."""
    bad = [f"json {x}" for x in _differ(s, doc)] + [f"글에 없음: {x}" for x in snippets(s) if x not in text]
    scale = doc.get("on_fail", {}).get("scaled_down")
    if not isinstance(scale, bool):
        bad.append("json on_fail.scaled_down은 참이나 거짓이어야 한다")
    elif scale == ("줄인 안은 쓰지 않는다" in text):
        bad.append("떨어졌을 때 줄일지가 글과 json에서 다르다")
    if selected is not None:
        w = {k: round(v / 100, 12) for k, v in selected["weights"].items()}
        x = s["subjects"]
        if (w, selected["role"], selected["price_source"]) != (x["portfolio"], x["roles"], x["price_source"]):
            bad.append("구성안이 규칙과 다르다")
    if bad:
        raise RuleError("; ".join(bad))
    return {"scaled_down": scale, "checked_text": len(snippets(s))}
