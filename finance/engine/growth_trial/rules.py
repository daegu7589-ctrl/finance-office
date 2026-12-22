"""규칙의 숫자. 잠글 글(md)·기계용 판(json)·이 표가 하나라도 다르면 멈춘다(E13). 역할표와 한도 검사도 여기 있다(E4, E6)."""
from __future__ import annotations

SHA = "9b4acdeeb41a7627dcd7d5c365dc0d374dfa0f5b7ee28b3b5ab06a4b0c498273"

# json과 같은 모양으로 적는다. 머리글(META) 말고는 json의 모든 칸이 여기와 같아야 한다. 더 있어도, 빠져도 멈춘다.
META = {"id", "version", "date", "status", "locked", "info"}
SETTINGS = {
    "decided": {"verdict_currency": "KRW", "text_over_json": "다르면 돌리지 않음"},
    "subjects": {
        "candidates_allowed": 1, "net_trades": False, "start_krw_cash": 0,
        "portfolio": {"CO_SLOT": 0.05, "EFA": 0.18, "EEM": 0.05, "VTI": 0.27, "AGG": 0.225, "KTB3Y": 0.225},
        "roles": {"CO_SLOT": "satellite", "EFA": "core", "EEM": "core", "VTI": "core", "AGG": "core", "KTB3Y": "core"},
        "price_source": {"CO_SLOT": "VTI"},
        "krw_assets": ["KTB3Y"],
        "checked_before_submission": {"max_item": 0.3, "max_lookthrough": 0.1, "co_slot_exempt": True},
        "limits_off_for_comparators_too": True,
        "off_values": {"satellite_item": 0.1}},
    "company": {
        "band": {"of_book": 0.001, "of_target": 0.2, "take": "max", "on_loss_rule_cut": 0},
        "shock": {"tracking_error": 0.111, "tracking_error_side": 0.15, "relative_return": [0.0, -0.03],
                  "variance_correction": True, "paths_each": 1000, "share_ok": 0.95, "max_dd_below": 0.25}},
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
        "index_band": 0.01, "sweep_idle_cash": True, "volatility": {"cap": 0.15, "window_weeks": 26},
        "halve": {"drawdown": 0.16, "only": "satellite"}, "stop": {"drawdown": 0.25}, "step_up": 0.25,
        "resume": {"test_weeks": 13, "start": 0}, "verdict_peak_reset": False, "all_bands_zero_on_cut": True},
    "data": {
        "weeks": 1028, "columns": 46, "sha256": SHA, "need_values_from": "2007-04-13", "start": "2007-10-12",
        "split": "2018-01-05", "end": "2026-12-18", "krw_cash": {"minus": 0.002}, "cost_per_side": 0.003,
        "fx_cost_per_side": 0.002,
        "ktb3y": {"made_from_yields": True, "loosens_v3": True, "fee": 0.00175,
                  "vs_114260": {"weeks": 907, "corr": 0.926, "slope": 0.985, "diff_sd_weekly": 0.00096}},
        "tax": {"dividend": 0.15, "capital_gain": 0.22, "deduction_krw": 0, "krw_interest": 0.154,
                "carry_loss": False, "pay_month": 5, "liquidate_at_end": True,
                "krw_bond": {"rate": 0.154, "offset_losses": False, "every_year_end": True}}},
    "passing": {
        "P1": {"max_dd_below": 0.25},
        "P2": {"paths": 2000, "years": 10, "block_weeks": 26, "share_ok": 0.95, "max_dd_below": 0.25,
               "P2b": {"equity_all": 0.05, "us_agg_bond": 0.052, "ktb3y": 0.032, "usdkrw": 0.0, "krw_cash": 0.027},
               "report_only": {"usdkrw": -0.012, "equity_all": 0.04, "exclude": ["2007-10", "2009-03"]}},
        "P3": {"margin": 0.05, "both_halves": True},
        "P4": {"margin_above": 0, "cost_per_side": 0.005, "runs": ["cost", "tax", "cost_tax"],
               "c3_weight_from_main": True, "sd_before_exit_tax": True},
        "P5": {"probability": 0.95, "trials_before": 86, "parts": [83, 3]},
        "P6": {"cagr": 0.0005, "max_dd": 0.001, "sharpe": 0.01, "after_tax_cagr": 0.001, "all_portfolios": True,
               "verdicts_must_agree": True},
        "fail_beats_unmeasured": True},
    "on_fail": {"raise": "C2", "start_krw_cash": 0, "scaled_down": False, "vol_cap": True, "stop": -0.25,
                "hold_as": {"SPY": 0.3, "VTI": 0.3, "AGG": 0.2, "BND": 0.2},
                "company": False, "on_hold": {"raise_candidate": False, "days_to_fill": 60},
                "tests_max_on_this_period": 2},
    "seeds": {"P2": [1000, 2999], "shock": [7000, 7999], "ci": 9000},
    "sensitivity": {"rules_off": True, "vol_cap": 0.12, "cost_per_side": 0.001, "c1_as": {"VTI": 0.6, "BND": 0.4},
                    "ktb3y_as": "BND", "non_us_as": "VTI"},
    "report_not_gate": {"windows": [["2007-10-12", "2009-03-06"], ["2020-02-14", "2020-03-20"],
                                    ["2021-12-31", "2022-10-14"], ["2026-06-05", "2026-12-18"]], "fx_shock": -0.15,
                        "daily_krw_dd": False}}

BONDS = ("AGG", "BND")
EQUITIES = ("SPY", "VTI", "EFA", "EEM")
# 규칙 1절에 적힌 1위 종목 몫(2차 자료). 표에 없는 상품은 전체를 이름 모를 한 회사로 본다. 채권은 회사 투시에서 뺀다.
TOP_NAMES = {"VTI": {"Apple": 0.0691}, "SPY": {}, "EFA": {"EFA 1위": 0.0273}, "EEM": {"TSMC": 0.1581}, "AGG": {}, "BND": {},
             "KTB3Y": {}}


class RuleError(Exception):
    """글·json·코드가 다르거나 받을 수 없는 구성안이다."""


def mix(weights: dict, roles: dict | None = None, price: dict | None = None, rules: bool = True) -> dict:
    """한 포트폴리오. 역할은 이름으로 짐작하지 않는다. 역할표에 없으면 받지 않는다."""
    roles = roles or {s: "cash" if s == "KRW_CASH" else "core" for s in weights}
    if set(weights) - set(roles) or not set(roles.values()) <= {"core", "satellite", "cash"}:
        raise RuleError("역할표에 없는 상품이거나 모르는 역할이다")
    if abs(sum(weights.values()) - 1) > 1e-9 or min(weights.values()) < 0:
        raise RuleError("비중의 합이 100%가 아니거나 음수가 있다")
    return {"weights": dict(weights), "roles": {s: roles[s] for s in weights}, "price": dict(price or {}), "rules": rules,
            "krw": set(SETTINGS["subjects"]["krw_assets"]) & set(weights)}


def candidate(s=SETTINGS) -> dict:
    x = s["subjects"]
    if any(r == "cash" for r in x["roles"].values()) or x["start_krw_cash"]:
        raise RuleError("처음 구성에 원화 현금을 넣지 않는다")
    return mix(x["portfolio"], x["roles"], x["price_source"])


def fallback(s=SETTINGS) -> dict:
    """떨어졌을 때 실제로 드는 네 상품 60·40. C2와 같은 신호와 정지선을 단다."""
    return mix(s["on_fail"]["hold_as"])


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
    a, t, sh, w, o = p["P2"]["P2b"], d["tax"], s["company"]["shock"], s["win"], s["on_fail"]
    port, src, k, z = s["subjects"]["portfolio"], s["subjects"]["price_source"], d["ktb3y"], s["sensitivity"]
    vol, halve, stop, lim = lr["volatility"], lr["halve"]["drawdown"], lr["stop"]["drawdown"], s["subjects"]["checked_before_submission"]
    row = lambda x, name, role, price, mean: f"| {name} | {_pct(port[x])}% | {role} | {price} | {mean:.1%} |"
    out = [row("VTI", "VTI", "core", "VTI", a["equity_all"]),
           row("CO_SLOT", "CO_SLOT(회사 20곳)", "satellite", f"{src['CO_SLOT']}에서 빌림", a["equity_all"]),
           row("EFA", "EFA", "core", "EFA", a["equity_all"]), row("EEM", "EEM", "core", "EEM", a["equity_all"]),
           row("AGG", "AGG", "core", "AGG", a["us_agg_bond"]),
           row("KTB3Y", "KTB3Y", "core", "금리로 만든 값, 원화", a["ktb3y"]),
           f"처음 원화 현금 {s['subjects']['start_krw_cash']}%", f"상품당 {_pct(lim['max_item'])}%, 한 회사 {_pct(lim['max_lookthrough'])}%",
           f"위성 하나 {_pct(s['subjects']['off_values']['satellite_item'])}%", f"구성안은 {s['subjects']['candidates_allowed']}개",
           f"| C1 | SPY {c['C1']['SPY']:.0%}, AGG {c['C1']['AGG']:.0%} | 없음",
           f"| C2 | SPY {c['C2']['SPY']:.0%}, AGG {c['C2']['AGG']:.0%} | 구성안과 같음",
           f"{_pct(c['C3']['grid'])}%p 간격", f"주식 {_pct(c['C3']['max_equity'])}%까지",
           f"| 수익(비용 뒤 연수익) | 전체 +{_pct(w['annual_return']['win'])}%p 이상이고 앞·뒤 모두 높음 | 전체 {_pct(w['annual_return']['lose'])}%p 이하 |",
           f"| 샤프 | 전체 +{w['sharpe']['win']} 이상이고 앞·뒤 모두 높음 | 전체 {w['sharpe']['lose']} 이하 |",
           f"| 낙폭 | {_pct(w['max_drawdown']['win'])}%p 이상 얕음 | {_pct(w['max_drawdown']['lose'])}%p 이상 깊음 |",
           f"{_pct(w['ci']['level'])}% 구간({w['ci']['block_weeks']}주 덩어리, {w['ci']['draws']:,}번, 난수 {w['ci']['seed']})",
           f"차이가 {_pct(c['C3']['report_gap_above'])}%p를 넘으면", f"{_pct(c['C3']['hold_if_gap_above'])}%p를 넘으면 견줄 수 없으므로",
           f"| 변동성 상한 {vol['cap']:.0%} |", f"최근 {vol['window_weeks']}주에 넣어 원화로 잼",
           f"낙폭 {halve:.0%} 미만일 때, 매월 첫 주말에 배율 {lr['step_up']}씩", f"| 절반선 -{halve:.0%} |", f"| 정지선 -{stop:.0%} |",
           f"시험에서는 {lr['resume']['test_weeks']}주 뒤로 가정하고 배율 {lr['resume']['start']}에서 매월 {lr['step_up']}씩",
           f"| 기간 | {d['start']}~{d['end']}. 앞 기간은 {d['split']}까지", f"모든 상품에 {d['need_values_from']}부터의 값",
           f"sha256 `{d['sha256']}`", f"{d['weeks']:,}줄, {d['columns']}열", f"기준금리에서 연 {_pct(d['krw_cash']['minus'])}%p를 뺀",
           f"한쪽 {_pct(d['cost_per_side'])}%. 원화와 달러를 바꾼 금액에 한쪽 {_pct(d['fx_cost_per_side'])}%를 더한다",
           f"보수는 연 {_pct(k['fee'])}%", f"{k['vs_114260']['weeks']}주, 주간 상관 {k['vs_114260']['corr']}, 기울기 {k['vs_114260']['slope']}, "
           f"차이의 표준편차 {_pct(k['vs_114260']['diff_sd_weekly'])}%p",
           f"배당 {_pct(t['dividend'])}%, 양도차익 {_pct(t['capital_gain'])}%, 공제 {t['deduction_krw']}원, 원화 이자 {_pct(t['krw_interest'])}%",
           f"다음 해 {t['pay_month']}월 첫 주말", f"KTB3Y는 이득의 {_pct(t['krw_bond']['rate'])}%",
           f"| P1 | 실제 과거의 최대 낙폭이 {_pct(p['P1']['max_dd_below'])}% 미만 |",
           f"| P2 | 가상 시세 {p['P2']['paths']:,}개({p['P2']['years']}년, {p['P2']['block_weeks']}주 덩어리)의 {p['P2']['share_ok']:.0%} 이상이 {_pct(p['P2']['max_dd_below'])}% 미만.",
           f"| P3 | 샤프가 C1·C2·C3 **모두**보다 전체 +{p['P3']['margin']} 이상, 앞·뒤 기간 모두 높음 |",
           f"| P4 | 비용 한쪽 {_pct(p['P4']['cost_per_side'])}%, 세금 뺌, **둘을 겹친 판** 셋 모두에서",
           f"확률 {p['P5']['probability']:.0%} 이상. 시험 횟수는 **{p['P5']['trials_before']}**({p['P5']['parts'][0]}+{p['P5']['parts'][1]})에 새로 본 것을 더함",
           f"연수익 {_pct(p['P6']['cagr'])}%p, 낙폭 {_pct(p['P6']['max_dd'])}%p, 샤프 {p['P6']['sharpe']} 안에서 맞음(세금 전). 세후 연수익은 {_pct(p['P6']['after_tax_cagr'])}%p 안",
           f"연 {a['equity_all']:.1%}, 달러 종합채권 {a['us_agg_bond']:.1%}, 한국 국채 3년 {a['ktb3y']:.1%}, 원/달러 {_pct(a['usdkrw'])}%, 원화 현금 {a['krw_cash']:.1%}",
           f"달러 연 {_pct(p['P2']['report_only']['usdkrw'])}%, 모든 주식 {p['P2']['report_only']['equity_all']:.1%}, {'~'.join(p['P2']['report_only']['exclude'])}을 뺀 표본",
           f"난수({s['seeds']['P2'][0]}~{s['seeds']['P2'][1]}, 충격 {s['seeds']['shock'][0]}~{s['seeds']['shock'][1]}, 구간 {s['seeds']['ci']})",
           f"c={d['cost_per_side']}(P4는 {p['P4']['cost_per_side']}), x={d['fx_cost_per_side']}",
           f"띠: 지수 {lr['index_band']}. `CO_SLOT`은 max({s['company']['band']['of_book']}, {s['company']['band']['of_target']}×배율을 곱한 목표 비중)",
           f"배율이 내려간 날과 정지한 날은 모두 {s['company']['band']['on_loss_rule_cut']}",
           f"폭 {sh['tracking_error']}, 못함 {sh['relative_return'][0]:.0f}과 {sh['relative_return'][1]}, {sh['paths_each']:,}개씩",
           f"경로의 {_pct(sh['share_ok'])}% 이상이 -{_pct(sh['max_dd_below'])}% 안", f"폭 {sh['tracking_error_side']:.0%}도 함께 싣는다",
           "SPY {SPY}·VTI {VTI}·AGG {AGG}·BND {BND}으로 나눈다".format(**{k: _pct(v) for k, v in o["hold_as"].items()}),
           f"원화 현금 {o['start_krw_cash']}%로 시작한다", f"정지선 {_pct(o['stop'])}%", "줄인 60·40은 쓰지 않는다",
           f"원/달러 {_pct(s['report_not_gate']['fx_shock'])}%를 고르게 겹친 낙폭",
           f"잠근 날부터 {o['on_hold']['days_to_fill']}일 안에", f"이번을 포함해 모두 {o['tests_max_on_this_period']}번",
           f"변동성 상한 {_pct(z['vol_cap'])}%", f"비용 한쪽 {_pct(z['cost_per_side'])}%",
           f"C1을 VTI {_pct(z['c1_as']['VTI'])}·BND {_pct(z['c1_as']['BND'])}으로"]
    out += [f"{a}~{b}" for a, b in s["report_not_gate"]["windows"]]
    return out + PHRASES


# 숫자가 없는 결정. 코드가 그렇게 움직이므로 글에도 그대로 있어야 한다.
PHRASES = ["글과 json이 다르면 돌리지 않는다", "떨어진 선과 못 잰 선이 함께 있으면 불합격", "C3의 비중은 본 판에서 찾은 것을 그대로 쓴다",
           "끝날 청산세를 빼기 전 수익으로 잰다", "한쪽이라도 불합격이면 불합격", "이 예외는 규칙을 느슨하게 하는 것이다",
           "날마다 잰 원화 낙폭은 싣지 않는다", "남은 현금을 모자란 상품에 나눠 산다", "그 주말 평가액에서 바로 뺀다",
           "같은 신호와 정지선을 단 60·40(C2)", "신호·정지선을 모두 끔", "KTB3Y를 BND로", "미국 밖 주식을 VTI로",
           "환전 비용도 환율 영향도 없다", "손실은 다른 이득과 합치지 않는다", "-폭²÷2"]


def _differ(want, got, at=""):
    if isinstance(want, dict):
        if not isinstance(got, dict):
            return [at]
        extra = [f"{at}.{k}".strip(".") for k in got if k not in want]
        return extra + [x for k in want for x in _differ(want[k], got.get(k), f"{at}.{k}".strip("."))]
    same = type(want) is type(got) or {type(want), type(got)} == {int, float}
    return [] if same and want == got else [at]


def compare(text: str, doc: dict, selected: dict | None = None, s=SETTINGS) -> dict:
    """글·json·코드·구성안을 견준다. 다르면 멈춘다."""
    body = {k: v for k, v in doc.items() if k not in META}
    bad = [f"json {x}" for x in _differ(s, body)] + [f"글에 없음: {x}" for x in snippets(s) if x not in text]
    if selected is not None:
        w = {k: round(v / 100, 12) for k, v in selected["weights"].items()}
        x = s["subjects"]
        if (w, selected["role"], selected["price_source"], selected["start_krw_cash"]) != (
                x["portfolio"], x["roles"], x["price_source"], x["start_krw_cash"]):
            bad.append("구성안이 규칙과 다르다")
    if bad:
        raise RuleError("; ".join(bad))
    return {"checked_text": len(snippets(s))}
