"""지어낸 시세. 코드 확인과 시간 재기에만 쓴다. 실제 값은 하나도 들어 있지 않다. 날짜와 열 이름만 규칙과 같다."""
from __future__ import annotations

import csv
import io
import random
from datetime import date, timedelta
from math import exp

from finance.engine.growth_trial.panel import SYMBOLS

# 상품: (시장에 따라가는 정도, 제 흔들림, 한 주 평균, 배당을 주는 달 간격, 한 번 배당률)
SHAPE = {"SPY": (1.0, .003, .0015, 3, .005), "VTI": (1.0, .004, .0015, 3, .005), "EFA": (1.0, .010, .0010, 6, .012),
         "EEM": (1.2, .015, .0010, 6, .010), "AGG": (.03, .005, .0006, 1, .0025), "BND": (.03, .005, .0006, 1, .0025),
         "BIL": (0.0, .0002, .0003, 1, .001)}


def _settle(d: date) -> date:
    left = 3 if d <= date(2017, 9, 1) else 2 if d < date(2024, 5, 28) else 1
    while left:
        d += timedelta(days=1)
        left -= d.weekday() < 5
    return d


def table(seed=1, n=1028, crash=(), flat=False) -> str:
    """crash: (첫 주, 끝 주, 주마다 더할 시장 로그 수익)들. flat: 흔들림 없이 모두 그대로."""
    rng, rows, still = random.Random(seed), [], 0.0 if flat else 1.0
    own_rng, ktb = random.Random(seed + 10 ** 6), 100.0   # 국채는 난수를 따로 써서 다른 열을 바꾸지 않는다
    adj, raw, fx, rate = {s: 50.0 for s in SYMBOLS}, {s: 60.0 for s in SYMBOLS}, 1000.0, 3.0
    for i in range(n):
        last = date(2007, 4, 13) + timedelta(weeks=i)
        first = last - timedelta(days=4)
        m = still * rng.gauss(0, .022) + sum(x for a, b, x in crash if a <= i <= b)
        f0, f1 = fx * exp(still * rng.gauss(0, .003)), 0.0
        f1 = f0 * exp(still * (rng.gauss(0, .011) - .15 * m))
        r = {"week_first_day": first, "week_last_day": last, "usdkrw_first_day": f0, "usdkrw_last_day": f1,
             "settle_date_first_day": _settle(first), "usdkrw_settle_first_day": f1 if not flat else f0,
             "settle_date_last_day": _settle(last), "usdkrw_settle_last_day": f1, "bok_base_rate_pct": rate}
        rate = max(.5, rate + still * rng.choice((0,) * 18 + (-.25, .25)))
        for s in SYMBOLS:
            beta, own, mean, every, div = SHAPE[s]
            g, d = exp(still * rng.gauss(0, own / 3 + abs(beta) * .004)), exp(beta * m + still * (mean + rng.gauss(0, own)))
            pay = raw[s] * div * still if last.day <= 7 and last.month % every == 0 else 0.0
            early = pay if rng.random() < .3 else 0.0
            o = raw[s] * g - early
            c = o * d - (pay - early)
            r |= {f"{s}_open": adj[s] * g, f"{s}_close": adj[s] * g * d, f"{s}_raw_close": c, f"{s}_div": pay,
                  f"{s}_div_first_day": early}
            adj[s], raw[s] = adj[s] * g * d, c
            if s == "BIL" and i < 7:
                r |= {k: "" for k in r if k.startswith("BIL_")}
        k0 = ktb * exp(still * own_rng.gauss(0, .0006))
        ktb = k0 * exp(still * (.0006 + own_rng.gauss(0, .002)))
        r |= {"KTB3Y_open": k0, "KTB3Y_close": ktb}
        fx = f1
        rows.append(r)
    out = io.StringIO()
    w = csv.DictWriter(out, fieldnames=list(rows[0]), lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    return out.getvalue()


TRIALS = [0.2 + 0.02 * i for i in range(27)]   # 지어낸 연 샤프 27개
