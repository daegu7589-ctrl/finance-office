"""비용 상한 (설계안 v4 5.5.4).

비용 기록(jsonl, 한 줄 = {"at": ISO 시각, "session": id, "krw": 금액})을 읽어
세션 상한과 월 누적 상한(D-024 월 100만원, 마케팅 제외)을 판정한다.
월 누적이 경보 비율(80%)에 닿으면 WARN, 100%면 STOP(오피스 중단 조건 S5로 Jay에게).
요금은 바뀌는 사실이라 금액 환산은 이 모듈이 하지 않는다(기록하는 쪽이 공식 요금표로 환산).
"""
from __future__ import annotations

import json

MONTHLY_CAP_KRW = 1_000_000   # D-024
WARN_RATIO = 0.8              # E0
SESSION_CAP_KRW = 20_000      # E0, 세션 하나의 상한


def load(path: str) -> list[dict]:
    out = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


def status(entries: list[dict], month: str, *, monthly_cap=MONTHLY_CAP_KRW, warn_ratio=WARN_RATIO,
           session_cap=SESSION_CAP_KRW) -> dict:
    """month: 'YYYY-MM'"""
    m = [e for e in entries if str(e["at"]).startswith(month)]
    total = sum(float(e["krw"]) for e in m)
    per_session = {}
    for e in m:
        per_session[e["session"]] = per_session.get(e["session"], 0.0) + float(e["krw"])
    over_sessions = sorted(s for s, v in per_session.items() if v > session_cap)
    level = "STOP" if total >= monthly_cap else ("WARN" if total >= monthly_cap * warn_ratio else "OK")
    return {"month": month, "total_krw": round(total), "cap_krw": monthly_cap,
            "ratio": round(total / monthly_cap, 4), "level": level, "sessions_over_cap": over_sessions}


def allow_session(entries: list[dict], month: str, session: str, estimate_krw: float, **kw) -> tuple[bool, str]:
    """새 호출 전에 묻는다. 월 상한이나 세션 상한을 넘길 것으로 보이면 거부."""
    st = status(entries, month, **kw)
    cap = kw.get("monthly_cap", MONTHLY_CAP_KRW)
    scap = kw.get("session_cap", SESSION_CAP_KRW)
    used = sum(float(e["krw"]) for e in entries if e["session"] == session and str(e["at"]).startswith(month))
    if st["total_krw"] + estimate_krw > cap:
        return False, "월 상한 초과 예상: 중단 조건 S5로 Jay에게 보고"
    if used + estimate_krw > scap:
        return False, "세션 상한 초과 예상: 세션 종료"
    return True, st["level"]
