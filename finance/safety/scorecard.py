"""예측 성적표 (설계안 v4 5.5.3).

모든 예측은 낼 때 판정 기한(due)을 적는다. 기한이 안 된 예측은 pending으로 세고 채점하지 않는다.
- 확률 예측: Brier 점수, 기준선(무정보 예측 = 표본의 기본 빈도) 대비, 보정도 구간표
- 점수표: 날짜별 순위 IC(스피어만)의 평균·표준편차·t값. 종목 수가 최소 표본보다 적은 날은 제외하고 셈
- 방향 의견: 벤치마크 초과수익 기준 적중률·슬러깅
"""
from __future__ import annotations

from math import sqrt
from statistics import mean, stdev

MIN_NAMES = 10   # 날짜당 최소 종목 수(E0)


def split_due(forecasts: list[dict], today: str):
    done = [f for f in forecasts if f["due"] <= today and f.get("outcome") is not None]
    pending = [f for f in forecasts if not (f["due"] <= today and f.get("outcome") is not None)]
    return done, pending


def brier(forecasts: list[dict], today: str, bins: int = 5) -> dict:
    """forecasts: {"p": 0~1, "outcome": 0|1, "due": "YYYY-MM-DD"}"""
    done, pending = split_due(forecasts, today)
    if not done:
        return {"n": 0, "pending": len(pending), "status": "표본 없음"}
    bs = mean((f["p"] - f["outcome"]) ** 2 for f in done)
    base = mean(f["outcome"] for f in done)
    bs_ref = mean((base - f["outcome"]) ** 2 for f in done)
    table = []
    for b in range(bins):
        lo, hi = b / bins, (b + 1) / bins
        grp = [f for f in done if lo <= f["p"] < hi or (b == bins - 1 and f["p"] == 1.0)]
        if grp:
            table.append({"bin": f"{lo:.1f}-{hi:.1f}", "n": len(grp), "mean_p": round(mean(f["p"] for f in grp), 4),
                          "freq": round(mean(f["outcome"] for f in grp), 4)})
    skill = None if bs_ref == 0 else round(1 - bs / bs_ref, 4)
    return {"n": len(done), "pending": len(pending), "brier": round(bs, 4), "baseline": round(bs_ref, 4),
            "skill": skill, "beats_baseline": skill is not None and skill > 0, "calibration": table}


def _ranks(xs):
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    r = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        for k in range(i, j + 1):
            r[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return r


def spearman(a, b):
    ra, rb = _ranks(a), _ranks(b)
    ma, mb = mean(ra), mean(rb)
    num = sum((x - ma) * (y - mb) for x, y in zip(ra, rb))
    den = sqrt(sum((x - ma) ** 2 for x in ra) * sum((y - mb) ** 2 for y in rb))
    return 0.0 if den == 0 else num / den


def rank_ic(by_date: dict, min_names: int = MIN_NAMES) -> dict:
    """by_date: {날짜: [(점수, 이후 수익률), ...]}"""
    ics, skipped = [], []
    for d, rows in sorted(by_date.items()):
        if len(rows) < min_names:
            skipped.append(d); continue
        ics.append(spearman([r[0] for r in rows], [r[1] for r in rows]))
    if len(ics) < 2:
        return {"dates": len(ics), "skipped_small_sample": skipped, "status": "표본 부족"}
    m, s = mean(ics), stdev(ics)
    return {"dates": len(ics), "skipped_small_sample": skipped, "ic_mean": round(m, 4), "ic_sd": round(s, 4),
            "t": None if s == 0 else round(m / (s / sqrt(len(ics))), 3)}


def hit_slug(calls: list[dict], today: str) -> dict:
    """calls: {"direction": +1|-1, "ret": 수익률, "bench": 벤치마크 수익률, "due": ...}"""
    done, pending = split_due([dict(c, outcome=c.get("ret")) for c in calls], today)
    if not done:
        return {"n": 0, "pending": len(pending), "status": "표본 없음"}
    ex = [c["direction"] * (c["ret"] - c["bench"]) for c in done]
    wins, losses = [x for x in ex if x > 0], [x for x in ex if x < 0]
    slug = None if not wins or not losses else round(mean(wins) / abs(mean(losses)), 4)
    return {"n": len(done), "pending": len(pending), "hit_rate": round(len(wins) / len(done), 4), "slugging": slug}
