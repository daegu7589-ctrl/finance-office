"""AI·분석가 의견 장부. 의견은 기록하고 채점하지만 비중을 바꾸지 못한다.

의견마다 확률, 기한, 채점 규칙, 근거 출처, 철회 조건을 적는다. 채점은 시세 자료로 자동 계산한다.
비중에 쓰려면 최소 30건이 채점되고 기준선보다 나아야 하며, 그 뒤에도 Jay의 승인과 IPS 새 판이 필요하다.
v1에는 의견이 비중으로 들어가는 코드 경로가 없다.
"""
from __future__ import annotations

from datetime import date

from finance.safety import scorecard

MIN_SCORED = 30
REQUIRED = ("id", "statement", "p", "made", "start", "due", "rule", "sources", "reason", "withdraw_if")


def validate(view: dict, symbols, as_of: str) -> dict:
    miss = [k for k in REQUIRED if view.get(k) in (None, "", [])]
    if miss:
        raise ValueError(f"의견 {view.get('id')}: 빈 칸 {miss}")
    if not 0.0 < float(view["p"]) < 1.0:
        raise ValueError(f"의견 {view['id']}: 확률은 0과 1 사이여야 한다")
    if not (view["start"] <= view["made"] < view["due"]):
        raise ValueError(f"의견 {view['id']}: 날짜 순서가 틀렸다")
    if view["start"] != as_of:
        raise ValueError(f"의견 {view['id']}: 시작일이 자료 기준일과 다르다")
    r = view["rule"]
    if r.get("type") != "excess" or r.get("long") not in symbols or r.get("short") not in symbols:
        raise ValueError(f"의견 {view['id']}: 자동 채점할 수 없는 규칙")
    for s in view["sources"]:
        if not str(s.get("url", "")).startswith("https://") or not s.get("published") or not s.get("fact"):
            raise ValueError(f"의견 {view['id']}: 출처에는 주소, 발표일, 옮긴 사실이 있어야 한다")
        if date.fromisoformat(s["published"]) > date.fromisoformat(view["made"]):
            raise ValueError(f"의견 {view['id']}: 의견보다 늦게 나온 출처")
    return view


def resolve(view: dict, panel) -> dict:
    """기한 이후 첫 주말 종가로 채점한다. 자료가 아직 없으면 outcome은 None."""
    out = dict(view, outcome=None)
    due = next((i for i, d in enumerate(panel.dates) if d >= view["due"]), None)
    if due is None:
        return out
    a = panel.index(view["start"])
    r = {k: panel.close[view["rule"][k]][due] / panel.close[view["rule"][k]][a] - 1 for k in ("long", "short")}
    out.update(outcome=int(r["long"] > r["short"]), realised=round(r["long"] - r["short"], 6))
    return out


def base_rate(panel, long: str, short: str, weeks: int, until: int) -> tuple[float, int]:
    """과거에 같은 일이 일어난 비율(겹치는 구간 포함)."""
    a, b = panel.close[long], panel.close[short]
    hits = [a[i + weeks] / a[i] > b[i + weeks] / b[i] for i in range(0, until - weeks + 1)]
    return sum(hits) / len(hits), len(hits)


def gate(resolved: list[dict], today: str) -> dict:
    score = scorecard.brier(resolved, today)
    ok = score["n"] >= MIN_SCORED and bool(score.get("beats_baseline"))
    return {"score": score, "eligible": ok, "weight": 0.0,
            "note": "자격을 얻어도 Jay 승인과 IPS 새 판 전에는 비중 0"}
