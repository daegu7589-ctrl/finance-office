"""매달 정한 돈을 내줄 때 원금이 남는지 계산한다. 비중을 정하지도 주문을 내지도 않는다.

- 받는 돈은 처음 넣은 원금에 대한 연 비율이고, 매월 첫 주말 평가액에서 12분의 1씩 뺀다.
- 손실 한도(정지선)는 내준 돈을 빼기 전의 투자 성과로 잰다. 내준 돈까지 손실로 세면 돈을 주기만 해도 정지한다.
- 두 경우로 본다. 과거 금리: 과거 시세를 그대로 섞는다. 지금 금리: 채권과 현금의 평균 수익률만 최근 1년 분배율에 맞춘다.
  지금 금리가 10년 이어진다는 가정이므로 예측이 아니다.

예: python3 -m finance.engine.income --data <시세 폴더> --ips finance/ips/ips_v2a.json --out result.json
"""
from __future__ import annotations

import argparse
import json
import os
import random
from concurrent.futures import ProcessPoolExecutor

from finance.engine import backtest as B
from finance.engine import data
from finance.engine.study import BLOCK, PATHS, YEARS, krw_view

SEED = 9000
RATES = ("AGG", "BIL")      # 지금 금리에 맞출 상품
MIXES = {"현금만": {"BIL": 1.0},
         "주식 12·채권 28·현금 60": {"SPY": .12, "AGG": .28, "BIL": .60},
         "주식 15·채권 35·현금 50": {"SPY": .15, "AGG": .35, "BIL": .50},
         "주식 30·채권 70": {"SPY": .30, "AGG": .70}}
PLANS = {"연 2%": (.02, .02), "연 3%": (.03, .03), "연 3%, 원금 밑이면 2%": (.03, .02), "연 4%": (.04, .04)}


def payout(navs, months, full: float, low: float) -> dict:
    """navs: 돈을 내주지 않을 때의 평가액(처음 = 아무 값). months: 돈을 내주는 위치.
    평가액이 원금 이상이면 연 full, 밑이면 연 low를 12로 나눠 내준다. 남은 돈이 모자라면 있는 만큼만 준다."""
    if not 0 <= low <= full:
        raise ValueError("0 <= low <= full 이어야 한다")
    v, paid, cut, n = 1.0, 0.0, 0, 0
    for i in range(1, len(navs)):
        v *= navs[i] / navs[i - 1]
        if i in months:
            below = v < 1.0
            x = min(v, (low if below else full) / 12)
            v, paid, cut, n = v - x, paid + x, cut + below, n + 1
    return {"left": v, "paid_per_year": 12 * paid / n if n else 0.0, "below_share": cut / n if n else 0.0}


def yield_now(panel, s: str) -> float:
    """최근 52주 분배금 / 마지막 종가."""
    return sum(panel.dividends[s][-52:]) / panel.raw_close[s][-1]


def drift_to_now(panel) -> dict:
    """과거 평균 수익률을 지금 분배율로 옮기는 데 필요한 연 차이."""
    out = {}
    for s in RATES:
        c = panel.close[s]
        out[s] = yield_now(panel, s) - ((c[-1] / c[0]) ** (52 / (len(c) - 1)) - 1)
    return out


def shift(panel, annual: dict):
    """상품별로 연 수익률을 annual만큼 더한 새 시세. 흔들림은 그대로다."""
    close, open_ = dict(panel.close), dict(panel.open)
    for s, a in annual.items():
        g = (1 + a) ** (1 / 52)
        close[s] = [x * g ** i for i, x in enumerate(panel.close[s])]
        open_[s] = [x * g ** i for i, x in enumerate(panel.open[s])]
    return data.Panel(panel.dates, close, open_, panel.raw_close, panel.raw_open, panel.adv, panel.dividends)


def _path(args):
    panel, ips, mixes, annual, seed = args
    fake = shift(B.bootstrap_panel(panel, YEARS * 52 + 53, BLOCK, random.Random(seed)), annual)
    out = {}
    for k, w in mixes.items():
        r = B.fixed_mix(fake, w, ips)
        months = B.month_starts(r["dates"])
        out[k] = (B.max_drawdown(r["navs"]), {p: payout(r["navs"], months, *y) for p, y in PLANS.items()})
    return out


def compare(panel, ips, *, stop: float, mixes=None, fx_path=None, paths=PATHS) -> dict:
    mixes = mixes or MIXES
    now = drift_to_now(panel)
    out = {"end": panel.dates[-1], "years": YEARS, "paths": paths, "stop": stop, "yield_now": {s: yield_now(panel, s) for s in RATES},
           "drift_to_now": now, "history": {}, "paths_by_rate": {}}
    for k, w in mixes.items():
        r = B.fixed_mix(panel, w, ips)
        months, y = B.month_starts(r["dates"]), (len(r["navs"]) - 1) / 52
        out["history"][k] = {"start": r["dates"][0], "cagr": r["navs"][-1] ** (1 / y) - 1, "max_dd": B.max_drawdown(r["navs"]),
                             "plans": {p: payout(r["navs"], months, *q) for p, q in PLANS.items()}}
        if fx_path:
            out["history"][k]["krw"] = krw_view(r, fx_path)
    for name, annual in (("과거 금리", {}), ("지금 금리", now)):
        with ProcessPoolExecutor() as ex:
            rows = list(ex.map(_path, [(panel, ips, mixes, annual, SEED + i) for i in range(paths)], chunksize=10))
        res = {}
        for k in mixes:
            plans = {}
            for p in PLANS:
                left = sorted(r[k][1][p]["left"] for r in rows)
                plans[p] = {"kept": sum(x >= 1 for x in left) / paths, "left_5": left[int(.05 * paths)],
                            "left_median": left[paths // 2],
                            "paid_per_year": sum(r[k][1][p]["paid_per_year"] for r in rows) / paths,
                            "below_share": sum(r[k][1][p]["below_share"] for r in rows) / paths}
            res[k] = {"within_stop": sum(r[k][0] <= stop for r in rows) / paths, "plans": plans}
        out["paths_by_rate"][name] = res
    return out


def main(argv=None):
    a = argparse.ArgumentParser(prog="finance.engine.income", description=__doc__)
    a.add_argument("--data", required=True)
    a.add_argument("--ips", required=True)
    a.add_argument("--out")
    x = a.parse_args(argv)
    with open(x.ips, encoding="utf-8") as f:
        ips = json.load(f)
    panel, fx = data.load(x.data, ips["universe"]), os.path.join(x.data, "USDKRW.csv")
    res = compare(panel, ips, stop=ips["models"]["income"]["limits"]["stop_drawdown"], fx_path=fx if os.path.exists(fx) else None)
    text = json.dumps(res, ensure_ascii=False, indent=1)
    if x.out:
        with open(x.out, "w", encoding="utf-8") as f:
            f.write(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
