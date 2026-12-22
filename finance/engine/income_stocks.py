"""개별 기업으로 짜는 인컴 구성(3판). 본인 계좌 시험용.

후보마다 배당률과 돈이 들어오는 달을 받아, 목표 배당률(기준금리 + 2%p)을 채우면서
달마다 들어오는 돈이 가장 고른 비중을 찾는다. 비중은 1% 단위이고 같은 입력이면 늘 같은 답이 나온다.

쓰는 법:
  python3 -m finance.engine.income_stocks finance/ips/ips_v3_income.json 후보.json [결과.json]
"""
import json
import math
import random
import sys


def target_yield(rules):
    t = rules["target"]
    return t["base_rate_pct"] + t["spread_pp"]


def check_candidates(cands):
    seen = set()
    for c in cands:
        if c["id"] in seen:
            raise ValueError(f"후보가 두 번 나옵니다: {c['id']}")
        seen.add(c["id"])
        if abs(sum(p for _, p in c["pay"]) - 1) > 0.005:
            raise ValueError(f"달별 몫의 합이 1이 아닙니다: {c['id']}")
        if any(not 1 <= m <= 12 for m, _ in c["pay"]):
            raise ValueError(f"달이 1~12가 아닙니다: {c['id']}")
        if c["yld"] <= 0:
            raise ValueError(f"배당률이 0 이하입니다: {c['id']}")


def monthly(weights, cands):
    """원금 100에 대해 1월~12월에 들어오는 돈."""
    out = [0.0] * 12
    for c in cands:
        w = weights.get(c["id"], 0)
        for m, p in c["pay"]:
            out[m - 1] += w * c["yld"] * p
    return out


def portfolio_yield(weights, cands):
    return sum(weights.get(c["id"], 0) * c["yld"] for c in cands)


def after_tax(weights, cands):
    rate = {"KR": 0.154, "US": 0.15}
    return sum(weights.get(c["id"], 0) * c["yld"] * (1 - rate[c["country"]]) for c in cands)


def violations(weights, cands, rules):
    p, bad = rules["portfolio"], []
    if abs(sum(weights.values()) - 1) > 1e-9:
        bad.append("비중 합이 100%가 아님")
    sector, us = {}, 0.0
    for c in cands:
        w = weights.get(c["id"], 0)
        if not w:
            continue
        if w > p["max_name"] + 1e-9:
            bad.append(f"{c['id']} 한 회사 한도 넘음")
        if w < p["min_name"] - 1e-9:
            bad.append(f"{c['id']} 최소 비중에 못 미침")
        sector[c["sector"]] = sector.get(c["sector"], 0) + w
        us += w if c["country"] == "US" else 0
    bad += [f"{s} 업종 한도 넘음" for s, w in sector.items() if w > p["max_sector"] + 1e-9]
    if us > p["max_us"] + 1e-9:
        bad.append("미국 한도 넘음")
    if sum(1 for w in weights.values() if w) < p["min_names"]:
        bad.append("회사 수 부족")
    if portfolio_yield(weights, cands) < target_yield(rules) - 1e-9:
        bad.append("목표 배당률에 못 미침")
    return bad


def _score(n, cands, rules):
    """작을수록 좋다. n은 1% 단위의 정수 비중."""
    p, pen = rules["portfolio"], 0.0
    w = {c["id"]: k / 100 for c, k in zip(cands, n)}
    y = portfolio_yield(w, cands)
    pen += 1000 * max(0.0, target_yield(rules) - y)
    sector, us = {}, 0
    for c, k in zip(cands, n):
        sector[c["sector"]] = sector.get(c["sector"], 0) + k
        us += k if c["country"] == "US" else 0
        if 0 < k < round(100 * p["min_name"]):
            pen += 5
        pen += 100 * max(0, k - round(100 * p["max_name"]))
    pen += 100 * sum(max(0, s - round(100 * p["max_sector"])) for s in sector.values())
    pen += 100 * max(0, us - round(100 * p["max_us"]))
    pen += 100 * max(0, p["min_names"] - sum(1 for k in n if k))
    cash = monthly(w, cands)
    avg = sum(cash) / 12
    uneven = sum((x / avg - 1) ** 2 for x in cash) / 12
    return pen + uneven + 0.5 * sum((k / 100) ** 2 for k in n)


def build(cands, rules, tries=8, steps=40000):
    """여러 출발점에서 두 회사 사이로 비중을 옮겨 보며 찾는다. 나빠지는 이동도 처음에는 조금 받아들여
    한곳에 갇히는 것을 막고, 마지막에는 나아지는 이동만 받는다. 난수 씨앗이 고정이라 답은 늘 같다."""
    check_candidates(cands)
    cands = sorted(cands, key=lambda c: c["id"])
    top, top_n = None, None
    for t in range(tries):
        rnd = random.Random(7000 + t)
        n = [0] * len(cands)
        for _ in range(100):
            n[rnd.randrange(len(n))] += 1
        now = _score(n, cands, rules)
        for s in range(steps):
            i, j, k = rnd.randrange(len(n)), rnd.randrange(len(n)), rnd.choice((1, 1, 2, 3, 8))
            k = min(k, n[i])
            if i == j or not k:
                continue
            n[i] -= k
            n[j] += k
            new = _score(n, cands, rules)
            heat = 0.02 * (1 - s / steps) ** 2
            if new <= now or (heat > 1e-6 and rnd.random() < math.exp((now - new) / heat)):
                now = new
            else:
                n[i] += k
                n[j] -= k
        if top is None or now < top - 1e-12:
            top, top_n = now, n[:]
    w = {c["id"]: k / 100 for c, k in zip(cands, top_n) if k}
    bad = violations(w, cands, rules)
    if bad:
        raise ValueError("조건을 모두 채우는 구성을 찾지 못했습니다: " + ", ".join(bad))
    return w


def reserve_needed(cash):
    """매달 같은 금액을 꺼낼 때 처음에 따로 두어야 할 돈. 어느 달에 시작해도 모자라지 않을 크기다.

    첫 달 배당은 사기 전에 받을 사람이 정해져 못 받는다고 보고, 그달 배당이 들어오기 전에 꺼낸다고 본다."""
    avg, need = sum(cash) / 12, 0.0
    for start in range(12):
        pot = 0.0
        for i in range(24):
            pot -= avg
            need = max(need, -pot)
            pot += 0.0 if i == 0 else cash[(start + i) % 12]
    return need


def report(cands, rules):
    w = build(cands, rules)
    cash = monthly(w, cands)
    avg = sum(cash) / 12
    return {
        "rules": rules["version"],
        "target_pct": target_yield(rules),
        "yield_pct": round(portfolio_yield(w, cands), 3),
        "yield_after_tax_pct": round(after_tax(w, cands), 3),
        "weights": dict(sorted(w.items(), key=lambda x: (-x[1], x[0]))),
        "monthly_per_100": [round(x, 3) for x in cash],
        "lowest_month_vs_avg": round(min(cash) / avg, 3),
        "highest_month_vs_avg": round(max(cash) / avg, 3),
        "reserve_per_100": round(reserve_needed(cash), 3),
    }


if __name__ == "__main__":
    rules_, cands_ = json.load(open(sys.argv[1])), json.load(open(sys.argv[2]))["candidates"]
    res = report(cands_, rules_)
    text = json.dumps(res, ensure_ascii=False, indent=1)
    print(text)
    if len(sys.argv) > 3:
        open(sys.argv[3], "w").write(text + "\n")
