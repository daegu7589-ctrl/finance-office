"""인컴 3판에서 회사를 고르고(담기), 담은 뒤에 살피는(유지) 규칙. 본인 계좌 시험용.

입력은 회사마다 숫자 몇 개뿐이고, 답에는 늘 까닭이 붙는다. AI 의견은 들어가지 않는다.
facts 열쇠:
  yld 배당률(%), ret_1y 1년 수익률(%), dd_3y 3년 고점 대비(%), yld_rel 자기 5년 중앙 배당률의 몇 배,
  vol_3y 3년 변동성(%), years_since_cut 배당을 줄인 뒤 지난 햇수(줄인 적 없으면 None), type 유형,
  size_eok 시가총액(억원), kind finance|reit|general, cover_ni·cover_fcf·cover_ocf 배당 여력(배),
  cover_worst 최근 3개 회계연도 가운데 가장 낮은 배당 여력(배),
  short_checks 지난 점검까지 여력 부족이 이어진 횟수, new_report 지난 점검 뒤 새 실적이 나왔는지
"""
from datetime import timedelta

GOOD, WATCH, REDUCE, OUT = "정상", "주의", "추가 매수 중지", "교체"


def warnings(f, rules):
    """시장이 먼저 보이는 경고. 값이 없으면 경고로 세지 않고 빠진 값으로 따로 알린다."""
    w = rules["warnings"]
    checks = [
        ("ret_1y", lambda v: v < w["return_1y_below_pct"], "1년 수익률이 크게 나쁨"),
        ("dd_3y", lambda v: v < w["drawdown_3y_below_pct"], "3년 고점보다 크게 떨어짐"),
        ("yld_rel", lambda v: v >= w["yield_vs_own_5y_at_least"], "배당률이 자기 과거보다 크게 높음"),
        ("vol_3y", lambda v: v >= w["volatility_3y_at_least_pct"], "주가가 많이 흔들림"),
        ("yld", lambda v: v > w["yield_above_pct"], "배당률이 지나치게 높음"),
    ]
    on = [why for key, bad, why in checks if f.get(key) is not None and bad(f[key])]
    missing = [key for key, _, _ in checks if f.get(key) is None]
    return on, missing


def regular_yield(ttm, last_fiscal_year, paid_times, paid_times_before, price):
    """정기 배당률(%). 배당 횟수가 막 늘었으면 한 해분 배당만 쓴다.

    한 해분 결산배당에 다음 해 중간배당이 겹치면 최근 12개월 합계가 한 해분보다 커진다."""
    dps = min(ttm, last_fiscal_year) if paid_times > paid_times_before else ttm
    return 100 * dps / price


def cover(f, rules):
    """배당 여력 부족의 까닭. 확인할 수 없는 값도 부족으로 본다."""
    s, bad = rules["screen"], []
    need = {
        "finance": [("cover_ni", s["cover_finance_ni"], "순이익")],
        "reit": [("cover_ocf", s["cover_reit_ocf"], "영업현금흐름")],
        "general": [("cover_fcf", s["cover_general_fcf"], "잉여현금흐름"), ("cover_ni", s["cover_general_ni"], "순이익")],
    }[f["kind"]]
    need = need + [("cover_worst", s["cover_worst_year"], "최근 3년 가운데 가장 나쁜 해의 배당 여력")]
    for key, least, name in need:
        v = f.get(key)
        if v is None:
            bad.append(f"{name} 자료 없음")
        elif v < least:
            bad.append(f"{name} {v:.2f}배로 {least}배에 못 미침")
    return bad


def entry(f, rules):
    """담아도 되는지. (최대 비중, 까닭 목록). 최대 비중이 0이면 담지 않는다."""
    s, why = rules["screen"], []
    if f.get("type") in s["exclude_types"]:
        why.append(f"유형 {f['type']} 제외")
    if f["yld"] < s["min_yield_pct"]:
        why.append("배당률이 낮음")
    if f.get("size_eok") is None or f["size_eok"] < s["min_size_krw_eok"]:
        why.append("회사 크기가 작거나 확인 안 됨")
    c = f.get("years_since_cut")
    if c is not None and c < s["no_cut_years"]:
        why.append("최근 7년 안에 배당을 줄임")
    why += cover(f, rules)
    on, missing = warnings(f, rules)
    limit = rules["entry"]["max_weight_by_warnings"].get(str(len(on)), 0)
    if missing:
        why.append("경고를 잴 값이 빠짐: " + ", ".join(missing))
    if not limit:
        why.append(f"경고 {len(on)}개: " + ", ".join(on))
    return (0 if why else limit), (why or on)


def short_cover(f, rules):
    """담은 회사의 배당 여력이 모자란 까닭과, 확인하지 못한 값. 기준은 담을 때보다 낮다."""
    m = rules["monitor"]["cover_below"]
    key, least, name = {
        "finance": ("cover_ni", m["finance_ni"], "순이익"),
        "reit": ("cover_ocf", m["reit_ocf"], "영업현금흐름"),
        "general": ("cover_fcf", m["general_fcf"], "잉여현금흐름"),
    }[f["kind"]]
    v = f.get(key)
    if v is None:
        return [], [key]
    return ([f"{name} {v:.2f}배로 {least}배에 못 미침"] if v < least else []), []


def hold(f, rules, news=()):
    """담은 회사의 상태, 급한지, 까닭. news는 공시에서 확인한 일(monitor.out_news의 말)만 받는다.

    여력 부족은 새 실적이 나온 점검에서만 센다. 자료가 없는 것은 부족으로 세지 않고 「주의」로 둔다."""
    m = rules["monitor"]
    unknown = [n for n in news if n not in m["out_news"]]
    if unknown:
        raise ValueError("정해 두지 않은 소식입니다: " + ", ".join(unknown))
    on, missing = warnings(f, rules)
    short, no_data = short_cover(f, rules)
    count = f.get("short_checks", 0) + (1 if f.get("new_report", True) else 0)
    repeated = bool(short) and count >= m["out_at_short_checks"]
    if news or repeated:
        urgent = any(n in m["urgent_news"] for n in news) or len(on) >= m["urgent_warnings_with_out"]
        why = list(news) + (["배당 여력 부족이 이어짐"] + short if repeated else []) + on
        return OUT, urgent, why
    if short or len(on) >= m["stop_buy_at_warnings"]:
        return REDUCE, False, short + on
    if on or missing or no_data:
        return WATCH, False, on + [f"값이 빠짐: {k}" for k in missing + no_data]
    return GOOD, False, []


def sell_day(today, next_ex, urgent, rules, last_trade=None):
    """언제부터 팔지 (날짜, 까닭). 날짜는 datetime.date, 휴장일은 사람이 다음 거래일로 미룬다.

    next_ex는 다음 배당락일, 모르면 None. last_trade는 합병으로 사라지는 회사의 마지막 거래일."""
    t = rules["trade"]
    if urgent:
        return today, "위험 신호가 뚜렷해 배당락일을 기다리지 않음"
    if next_ex is None:
        day = today + timedelta(days=t["unknown_ex_max_days"])
        why = "배당락일이 정해지면 그날, 정해지지 않으면 늦어도 이날 팖"
    else:
        wait = (next_ex - today).days
        if wait < 0:
            raise ValueError("다음 배당락일이 이미 지났습니다")
        if wait <= t["wait_max_days"]:
            day, why = next_ex, "배당락일부터 팖. 그날 팔아도 배당을 받음"
        else:
            day, why = today, "다음 배당락일이 멀어 기다리지 않음"
    if last_trade is not None:
        end = max(today, last_trade - timedelta(days=t["before_last_trade_days"]))
        if end < day:
            return end, "마지막 거래일이 가까워 배당락일을 기다리지 않음"
    return day, why


def no_gap(old_dps_12m, old_shares, new_dps_12m, new_shares):
    """바꾼 뒤 12개월에 받을 배당이 줄지 않는지. 배당은 모두 같은 통화로 준다."""
    return new_dps_12m * new_shares >= old_dps_12m * old_shares - 1e-9


def trims(weights, cands, rules):
    """1년에 한 번 보는 비중 넘침. 넘친 것만 알린다."""
    r, out = rules["rebalance"], []
    sector, us = {}, 0.0
    for c in cands:
        w = weights.get(c["id"], 0)
        sector[c["sector"]] = sector.get(c["sector"], 0) + w
        us += w if c["country"] == "US" else 0
        if w > r["trim_name_above"]:
            out.append((c["id"], "한 회사 비중이 넘침"))
    out += [(k, "업종 비중이 넘침") for k, w in sorted(sector.items()) if w > r["trim_sector_above"]]
    if us > r["trim_us_above"]:
        out.append(("US", "미국 비중이 넘침"))
    return out
