"""개별 기업으로 짜는 인컴 구성(3판). 본인 계좌 시험용.

후보마다 배당률, 담을 수 있는 최대 비중, 후보끼리 함께 흔들리는 정도(공분산)를 받아
목표 배당률과 한도를 지키면서 원화로 잰 흔들림이 가장 작은 비중을 찾는다.
비중은 1% 단위이고 같은 입력이면 늘 같은 답이 나온다.

회사를 뺄 때는 남는 회사의 비중을 건드리지 않고 빈자리만 다시 채운다(keep).
첫 12개월 배당은 모으고, 그 뒤로는 앞선 12개월에 모은 돈을 매달 나누어 꺼낸다(payouts).

쓰는 법:
  python3 -m finance.engine.income_stocks finance/ips/ips_v3_income.json 후보.json [결과.json]
"""
import json
import math
import random
import sys


def target_yield(rules):
    """목표 배당률. 기준금리 + 2%p가 더 높아지면 그 값을 쓴다."""
    t = rules["target"]
    return max(t["min_yield_pct"], t["base_rate_pct"] + t["spread_pp"])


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


def limit(c, rules):
    """담기 규칙이 정한 회사별 최대 비중. 없으면 한 회사 한도."""
    return min(c.get("limit", 1.0), rules["portfolio"]["max_name"])


def violations(weights, cands, rules):
    p, bad = rules["portfolio"], []
    if abs(sum(weights.values()) - 1) > 1e-9:
        bad.append("비중 합이 100%가 아님")
    sector, us, y = {}, 0.0, portfolio_yield(weights, cands)
    for c in cands:
        w = weights.get(c["id"], 0)
        if not w:
            continue
        if w > limit(c, rules) + 1e-9:
            bad.append(f"{c['id']} 한 회사 한도 넘음")
        if w < p["min_name"] - 1e-9:
            bad.append(f"{c['id']} 최소 비중에 못 미침")
        if w * c["yld"] > p["max_income_share"] * y + 1e-9:
            bad.append(f"{c['id']} 배당 몫 한도 넘음")
        sector[c["sector"]] = sector.get(c["sector"], 0) + w
        us += w if c["country"] == "US" else 0
    bad += [f"{s} 업종 한도 넘음" for s, w in sector.items() if w > p["max_sector"] + 1e-9]
    if us > p["max_us"] + 1e-9:
        bad.append("미국 한도 넘음")
    if sum(1 for w in weights.values() if w) < p["min_names"]:
        bad.append("회사 수 부족")
    if y < target_yield(rules) - 1e-9:
        bad.append("목표 배당률에 못 미침")
    return bad


def variance(n, cov):
    """n은 1% 단위 정수 비중, cov는 연 단위 공분산. 답은 비중이 1일 때의 값."""
    on = [i for i, k in enumerate(n) if k]
    return sum(n[i] * n[j] * cov[i][j] for i in on for j in on) / 1e4


def _score(n, cands, rules, cov):
    """작을수록 좋다. 한도를 어기면 큰 벌점, 다 지키면 흔들림(%)만 남는다."""
    p, pen = rules["portfolio"], 0.0
    y = sum(k * c["yld"] for k, c in zip(n, cands)) / 100
    pen += 1000 * max(0.0, target_yield(rules) - y)
    sector, us = {}, 0
    for c, k in zip(cands, n):
        if not k:
            continue
        sector[c["sector"]] = sector.get(c["sector"], 0) + k
        us += k if c["country"] == "US" else 0
        if k < round(100 * p["min_name"]):
            pen += 5
        pen += 100 * max(0, k - round(100 * limit(c, rules)))
        pen += 1000 * max(0.0, k * c["yld"] / 100 - p["max_income_share"] * y)
    pen += 100 * sum(max(0, s - round(100 * p["max_sector"])) for s in sector.values())
    pen += 100 * max(0, us - round(100 * p["max_us"]))
    pen += 100 * max(0, p["min_names"] - sum(1 for k in n if k))
    return pen + 100 * math.sqrt(max(0.0, variance(n, cov)))


def build(cands, rules, cov, keep=None, tries=6, steps=12000):
    """흔들림이 가장 작은 비중. cov는 {(id, id): 값} 꼴의 공분산.

    keep을 주면 그 회사들의 비중은 그대로 두거나 늘리기만 하고, 빈자리만 채운다.
    두 회사 사이로 비중을 옮겨 보며 찾는다. 나빠지는 이동도 처음에는 조금 받아들여 한곳에 갇히는 것을
    막고, 마지막에는 나아지는 이동만 받는다. 난수 씨앗이 고정이라 답은 늘 같다."""
    check_candidates(cands)
    cands = sorted(cands, key=lambda c: c["id"])
    ids = [c["id"] for c in cands]
    m = [[cov[a, b] for b in ids] for a in ids]
    keep = keep or {}
    unknown = set(keep) - set(ids)
    if unknown:
        raise ValueError("남길 회사가 후보에 없습니다: " + ", ".join(sorted(unknown)))
    base = [round(100 * keep.get(i, 0)) for i in ids]
    if sum(base) > 100:
        raise ValueError("남길 비중의 합이 100%를 넘습니다")
    top, top_n = None, None
    for t in range(tries):
        rnd = random.Random(7000 + t)
        n = base[:]
        for _ in range(100 - sum(base)):
            n[rnd.randrange(len(n))] += 1
        now = _score(n, cands, rules, m)
        for s in range(steps):
            i, j, k = rnd.randrange(len(n)), rnd.randrange(len(n)), rnd.choice((1, 1, 2, 3, 8))
            k = min(k, n[i] - base[i])
            if i == j or k <= 0:
                continue
            n[i] -= k
            n[j] += k
            new = _score(n, cands, rules, m)
            heat = 0.5 * (1 - s / steps) ** 2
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


def payouts(received):
    """달마다 들어온 배당 목록을 받아 달마다 꺼내 쓸 돈 목록을 돌려준다.

    첫 12개월은 0이고, 그 뒤 한 해 동안은 앞선 12개월에 들어온 돈의 12분의 1씩 꺼낸다.
    이미 들어온 돈만 나누므로 통장이 모자랄 수 없다. 배당이 줄면 한 해 늦게 꺼내는 돈이 준다."""
    out = []
    for i in range(len(received)):
        y = i // 12
        out.append(sum(received[12 * (y - 1):12 * y]) / 12 if y else 0.0)
    return out


def first_year(cash, start):
    """start달(1~12)에 샀을 때 첫 12개월에 들어오는 돈. cash는 1월~12월 배당.

    산 달과 그다음 달에 들어오는 돈은 받을 사람이 이미 정해졌다고 보고 뺀다."""
    return sum(cash[(start - 1 + i) % 12] for i in range(2, 12))


def report(cands, rules, cov):
    w = build(cands, rules, cov)
    ids = sorted(w)
    cash = monthly(w, cands)
    var = sum(w[a] * w[b] * cov[a, b] for a in ids for b in ids)
    first = [first_year(cash, m) for m in range(1, 13)]
    return {
        "rules": rules["version"],
        "target_pct": target_yield(rules),
        "yield_pct": round(portfolio_yield(w, cands), 3),
        "yield_after_tax_pct": round(after_tax(w, cands), 3),
        "volatility_pct": round(100 * math.sqrt(var), 2),
        "weights": dict(sorted(w.items(), key=lambda x: (-x[1], x[0]))),
        "received_by_month_per_100": [round(x, 3) for x in cash],
        "first_12_months_per_100": {"worst": round(min(first), 3), "best": round(max(first), 3)},
        "monthly_payout_from_year_2_per_100": round(sum(cash) / 12, 3),
    }


if __name__ == "__main__":
    data = json.load(open(sys.argv[2]))
    cov_ = {tuple(k.split("|")): v for k, v in data["cov"].items()}
    res = report(data["candidates"], json.load(open(sys.argv[1])), cov_)
    text = json.dumps(res, ensure_ascii=False, indent=1)
    print(text)
    if len(sys.argv) > 3:
        open(sys.argv[3], "w").write(text + "\n")
