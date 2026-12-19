"""자료 점검 7항목 (설계안 v4 5.5.1).

입력 자료를 고치거나, 빼거나, 빈칸을 추정하지 않는다. 경고마다 오염 대상(틀려지는 하위 수치)을 적는다.
판정: CLEAN(경고 없음) / FLAGS(경고 있음, 계산 계속) / BLOCKING(계산 결과 자체가 틀어짐).

holdings 항목(dict): id, quantity, market_value, cost_basis(없어도 됨), asset_class, as_of(YYYY-MM-DD),
  first_funded(선택), return_pct(선택, 보유 기간 수익률 %), held_days(선택), parent_id(선택: 상위 펀드·ETF id)
"""
from __future__ import annotations

from datetime import date

CHECKS = ("temporal", "magnitude", "aggregation", "reconciliation", "completeness", "staleness", "duplication")
# 자산군별 「말이 안 되는」 기간 수익률 상한(%, 연 환산 아님). 설계값(E0).
MAGNITUDE_LIMIT = {"equity": 300.0, "etf": 150.0, "bond": 40.0, "cash": 10.0}
RECON_BLOCK_PCT = 1.0      # 대사 차이가 평가액의 1% 넘으면 BLOCKING (E0)
STALE_DAYS = 5             # 가장 최근 평가일보다 5일 넘게 오래되면 지연 (E0)
BLOCK_WEIGHT = 0.05        # 태그 누락 항목이 5% 넘으면 BLOCKING (E0)


def _d(s):
    return date.fromisoformat(s) if s else None


def check(holdings: list[dict], reported_total: float, sleeves: dict | None = None) -> dict:
    """sleeves: {자산군: 보고된 수익률 %} (합계 검사용, 선택)."""
    flags, blocking = [], False
    total = sum(float(h.get("market_value") or 0) for h in holdings)

    def flag(check_name, scope, found, contaminates, block=False):
        nonlocal blocking
        flags.append({"check": check_name, "scope": scope, "found": found, "contaminates": contaminates,
                      "blocking": block})
        blocking = blocking or block

    # 1 시점
    for h in holdings:
        a, f = _d(h.get("as_of")), _d(h.get("first_funded"))
        if a and f and a < f:
            flag("temporal", h["id"], f"평가일 {a} < 첫 입금 {f}", f"{h['id']}의 수익률과 그 자산군 비중")
    # 2 크기
    for h in holdings:
        r, cls = h.get("return_pct"), (h.get("asset_class") or "").lower()
        if r is not None and cls in MAGNITUDE_LIMIT and abs(float(r)) > MAGNITUDE_LIMIT[cls]:
            flag("magnitude", h["id"], f"수익률 {r}%가 {cls} 상한 {MAGNITUDE_LIMIT[cls]}% 초과(평가 확인 필요)",
                 f"{cls} 자산군 수익률")
    # 3 합계
    if sleeves:
        for cls, reported in sleeves.items():
            items = [h for h in holdings if (h.get("asset_class") or "").lower() == cls and h.get("return_pct") is not None]
            mv = sum(float(h["market_value"]) for h in items)
            if mv > 0:
                calc = sum(float(h["market_value"]) * float(h["return_pct"]) for h in items) / mv
                if abs(calc - float(reported)) > 1.0:
                    flag("aggregation", cls, f"보고 {reported}% vs 구성 가중합 {calc:.2f}%", f"{cls} 자산군 수익률과 MP 성과 보고")
    # 4 대사 (맞아도 차이를 적는다)
    diff = total - float(reported_total)
    diff_pct = (diff / float(reported_total) * 100) if reported_total else float("inf")
    recon = {"holdings_total": round(total, 2), "reported_total": float(reported_total),
             "difference": round(diff, 2), "difference_pct": round(diff_pct, 4)}
    if abs(diff_pct) > 0.01:
        flag("reconciliation", "전체", f"차이 {diff:,.0f}원({diff_pct:.2f}%)", "이탈표 전체 비중",
             block=abs(diff_pct) > RECON_BLOCK_PCT)
    # 5 누락
    for h in holdings:
        missing = [k for k in ("quantity", "market_value", "asset_class") if h.get(k) in (None, "")]
        if missing:
            w = float(h.get("market_value") or 0) / total if total else 0
            flag("completeness", h["id"], f"빈 칸 {missing}", "자산군 비중(이 항목이 빠진 채 계산됨)",
                 block=("asset_class" in missing and w > BLOCK_WEIGHT))
        if h.get("cost_basis") in (None, ""):
            flag("completeness", h["id"], "원가 없음", "세후 계산만(비중 계산은 영향 없음)")
    # 6 지연
    dates = [_d(h.get("as_of")) for h in holdings if h.get("as_of")]
    if dates:
        latest = max(dates)
        for h in holdings:
            a = _d(h.get("as_of"))
            if a and (latest - a).days > STALE_DAYS:
                flag("staleness", h["id"], f"평가일 {a}, 최신 {latest}보다 {(latest - a).days}일 오래됨",
                     f"{h['id']}의 현재 비중")
    # 7 중복
    ids = {h["id"] for h in holdings}
    seen = set()
    for h in holdings:
        if h["id"] in seen:
            flag("duplication", h["id"], "같은 id가 두 번", "그 자산군 비중(두 번 계산)", block=True)
        seen.add(h["id"])
        p = h.get("parent_id")
        if p and p in ids:
            flag("duplication", h["id"], f"상위 {p}와 구성 종목이 함께 있음", "노출 두 번 계산")

    fired = {f["check"] for f in flags}
    verdict = "BLOCKING" if blocking else ("FLAGS" if flags else "CLEAN")
    return {"verdict": verdict, "reconciliation": recon, "flags": flags,
            "passed": [c for c in CHECKS if c not in fired]}
