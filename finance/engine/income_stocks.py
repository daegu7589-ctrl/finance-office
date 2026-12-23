"""개별 기업으로 짜는 인컴 구성(3판). 본인 계좌 시험용.

후보마다 배당률, 담을 수 있는 최대 비중, 후보끼리 함께 흔들리는 정도(공분산)를 받아
목표 배당률과 한도를 지키면서 원화로 잰 흔들림이 가장 작은 비중을 찾는다.
비중은 1% 단위이고 같은 입력이면 늘 같은 답이 나온다.

회사를 뺄 때는 남는 회사를 팔지 않고 빈자리만 채운다(refill).
첫 12개월 배당은 모으고, 그 뒤로는 앞선 12개월에 모은 돈을 매달 나누어 꺼낸다(payouts).

쓰는 법:
  python3 -m finance.engine.income_stocks finance/ips/ips_v3_income.json 후보.json [결과.json]
"""
import json
import math
import random
import sys


def target_yield(rules):
    """목표 배당률. 기준금리 + 2%p가 더 높아지면 그 값을 쓴다. 채권과 섞는 판은 주식 하한을 바로 적는다."""
    t = rules["target"]
    if "stock_min_yield_pct" in t:
        return t["stock_min_yield_pct"]
    return max(t["min_yield_pct"], t["base_rate_pct"] + t["spread_pp"])


def check_candidates(cands):
    seen = set()
    for c in cands:
        if c["id"] in seen:
            raise ValueError(f"후보가 두 번 나옵니다: {c['id']}")
        seen.add(c["id"])
        if abs(sum(x[1] for x in c["pay"]) - 1) > 0.005:
            raise ValueError(f"달별 몫의 합이 1이 아닙니다: {c['id']}")
        if any(not 1 <= m <= 12 for m, *_ in c["pay"]):
            raise ValueError(f"달이 1~12가 아닙니다: {c['id']}")
        if c["yld"] <= 0:
            raise ValueError(f"배당률이 0 이하입니다: {c['id']}")


def monthly(weights, cands):
    """원금 100에 대해 1월~12월에 들어오는 돈."""
    out = [0.0] * 12
    for c in cands:
        w = weights.get(c["id"], 0)
        for m, p, *_ in c["pay"]:
            out[m - 1] += w * c["yld"] * p
    return out


def portfolio_yield(weights, cands):
    return sum(weights.get(c["id"], 0) * c["yld"] for c in cands)


def after_tax(weights, cands):
    rate = {"KR": 0.154, "US": 0.15}
    return sum(weights.get(c["id"], 0) * c["yld"] * (1 - c.get("after_tax_rate", rate.get(c["country"], 1)))
               for c in cands)


def limit(c, rules):
    """담기 규칙과 사람 의견 가운데 작은 쪽. 없으면 한 회사 한도."""
    return min(c.get("limit", 1.0), c.get("opinion_limit", 1.0), rules["portfolio"]["max_name"])


def over_limits(sizes, cands, p, whole):
    """업종·묶음·나라 몫이 한도에서 벗어난 만큼. sizes는 cands 순서의 비중이고 whole이 100%다.

    답은 [(이름, 벗어난 크기)]. 나라 몫(country)과 묶음(groups), 업종별 한도(max_by_sector)는 규칙에 있을 때만 본다."""
    sector, country = {}, {}
    for c, k in zip(cands, sizes):
        if k:
            sector[c["sector"]] = sector.get(c["sector"], 0) + k
            country[c["country"]] = country.get(c["country"], 0) + k
    own = p.get("max_by_sector", {})
    out = [(f"{s} 업종 한도 넘음", k - whole * min(p["max_sector"], own.get(s, 1))) for s, k in sector.items()]
    if "country" in p:
        out += [(f"{a} 몫이 다름", abs(country.get(a, 0) - whole * p["country"].get(a, 0)))
                for a in sorted(set(country) | set(p["country"]))]
    else:
        out.append(("미국 한도 넘음", country.get("US", 0) - whole * p["max_us"]))
    for g in p.get("groups", []):
        out.append((f"{g['name']} 한도 넘음",
                    sum(k for c, k in zip(cands, sizes) if c["id"] in g["ids"]) - whole * g["max"]))
    return [(name, x) for name, x in out if x > 1e-9 * whole]


def violations(weights, cands, rules):
    p, bad = rules["portfolio"], []
    if abs(sum(weights.values()) - 1) > 1e-9:
        bad.append("비중 합이 100%가 아님")
    y = portfolio_yield(weights, cands)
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
    bad += [name for name, _ in over_limits([weights.get(c["id"], 0) for c in cands], cands, p, 1)]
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
    for c, k in zip(cands, n):
        if not k:
            continue
        if k < round(100 * p["min_name"]):
            pen += 5
        pen += 100 * max(0, k - round(100 * limit(c, rules)))
        pen += 1000 * max(0.0, k * c["yld"] / 100 - p["max_income_share"] * y)
    pen += 100 * sum(x for _, x in over_limits(n, cands, p, 100))
    pen += 100 * max(0, p["min_names"] - sum(1 for k in n if k))
    return pen + 100 * math.sqrt(max(0.0, variance(n, cov)))


def build(cands, rules, cov, tries=6, steps=12000):
    """흔들림이 가장 작은 비중. cov는 {(id, id): 값} 꼴의 공분산.

    두 회사 사이로 비중을 옮겨 보며 찾는다. 나빠지는 이동도 처음에는 조금 받아들여 한곳에 갇히는 것을
    막고, 마지막에는 나아지는 이동만 받는다. 난수 씨앗이 고정이라 답은 늘 같다."""
    check_candidates(cands)
    cands = sorted((c for c in cands if limit(c, rules) > 0), key=lambda c: c["id"])
    ids = [c["id"] for c in cands]
    m = [[cov[a, b] for b in ids] for a in ids]
    top, top_n = None, None
    for t in range(tries):
        rnd = random.Random(7000 + t)
        n = [0] * len(ids)
        for _ in range(100):
            n[rnd.randrange(len(n))] += 1
        now = _score(n, cands, rules, m)
        for s in range(steps):
            i, j, k = rnd.randrange(len(n)), rnd.randrange(len(n)), rnd.choice((1, 1, 2, 3, 8))
            k = min(k, n[i])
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


def refill(held, gone, cands, rules, cov, stop_buy=(), tries=8, steps=4000):
    """gone을 판 돈으로 빈자리를 채운다. 답은 {weights, cash, bought, income_change_pp, notes}.

    held는 지금 비중(가격이 움직인 뒤 값, 합은 1 이하). 남는 회사는 팔지 않는다.
    cands에는 담기 규칙을 통과한 회사와 지금 담은 회사가 모두 있어야 하고, 통과하지 못한 회사의 limit은 0이다.
    받을 배당이 줄지 않는 것을 먼저 맞추고, 그다음 흔들림을 줄인다. 배당을 맞출 수 없으면 가장 많이 받는
    쪽으로 채우고 모자란 만큼을 알린다. 담을 곳이 없으면 현금으로 남긴다. 1% 단위로만 산다."""
    if gone not in held:
        raise ValueError(f"담고 있지 않은 회사입니다: {gone}")
    by = {c["id"]: c for c in cands}
    lost = [k for k in held if k not in by]
    if lost:
        raise ValueError("담은 회사가 후보 자료에 없습니다: " + ", ".join(sorted(lost)))
    p, r = rules["portfolio"], rules["rebalance"]
    rest = {k: w for k, w in held.items() if k != gone and w > 0}
    units = int(100 * held[gone] + 1e-9)
    ids = sorted(k for k in by if k != gone and k not in stop_buy and by[k].get("limit", 0) > 0)
    least = round(100 * p["min_name"])
    need = held[gone] * by[gone]["yld"]
    everyone = sorted(set(rest) | set(ids))
    pull = {i: sum(w * cov[i, k] for k, w in rest.items()) for i in ids}
    sector0, us0 = {}, 0.0
    for k, w in rest.items():
        sector0[by[k]["sector"]] = sector0.get(by[k]["sector"], 0) + w
        us0 += w if by[k]["country"] == "US" else 0

    def score(n):
        pen, sector, us = 0.0, dict(sector0), us0
        for i, k in n.items():
            c = by[i]
            have = rest.get(i, 0) + k / 100
            pen += 1e4 * max(0.0, have - limit(c, rules) - 1e-9) * 100
            if i not in rest and k < least:
                pen += 1e4 * (least - k)
            sector[c["sector"]] = sector.get(c["sector"], 0) + k / 100
            us += k / 100 if c["country"] == "US" else 0
        for q in {by[i]["sector"] for i in n}:
            pen += 1e6 * max(0.0, sector[q] - max(r["refill_sector_max"], sector0.get(q, 0)) - 1e-9)
        pen += 1e6 * max(0.0, us - max(r["refill_us_max"], us0) - 1e-9)
        pen += 1000 * (units - sum(n.values()))
        pen += 500 * max(0.0, need - sum(k * by[i]["yld"] for i, k in n.items()) / 100 - 1e-9)
        var = sum(2 * k / 100 * pull[i] for i, k in n.items())
        var += sum(a * b * cov[i, j] for i, a in n.items() for j, b in n.items()) / 1e4
        return pen + 100 * var

    best, best_n = score({}), {}
    for t in range(tries if ids and units else 0):
        rnd = random.Random(9000 + t)
        n, now = {}, score({})
        for s in range(steps):
            m = dict(n)
            free = units - sum(m.values())
            if m and (free == 0 or rnd.random() < 0.3):
                i = rnd.choice(sorted(m))
                k = rnd.randint(1, m[i])
                m[i] -= k
                free += k
                if not m[i]:
                    del m[i]
            if free and rnd.random() < 0.9:
                j = rnd.choice(ids)
                m[j] = m.get(j, 0) + rnd.randint(1, free)
            new = score(m)
            heat = 20 * (1 - s / steps) ** 2
            if new <= now or (heat > 1e-6 and rnd.random() < math.exp(max(-50, (now - new) / heat))):
                n, now = m, new
                if now < best - 1e-12:
                    best, best_n = now, dict(n)
    weights = {k: round(rest.get(k, 0) + best_n.get(k, 0) / 100, 6) for k in everyone if k in rest or k in best_n}
    got = sum(k * by[i]["yld"] for i, k in best_n.items()) / 100
    cash = held[gone] - sum(best_n.values()) / 100
    notes = []
    if got < need - 1e-9:
        notes.append(f"한 해 배당이 전체 돈의 {need - got:.2f}%p만큼 줄어듦")
    if cash > 1e-6:
        notes.append(f"담을 곳이 없어 {100 * cash:.1f}%를 현금으로 둠")
    if len(weights) < p["min_names"]:
        notes.append("회사 수가 최소보다 적음. 처음부터 다시 구성")
    return {"weights": weights, "cash": round(cash, 6), "bought": {k: v / 100 for k, v in sorted(best_n.items())},
            "income_change_pp": round(got - need, 4), "notes": notes}


def payouts(received):
    """달마다 들어온 배당 목록을 받아 달마다 꺼내 쓸 돈 목록을 돌려준다.

    첫 12개월은 0이고, 그 뒤 한 해 동안은 앞선 12개월에 들어온 돈의 12분의 1씩 꺼낸다.
    이미 들어온 돈만 나누므로 통장이 모자랄 수 없다. 배당이 줄면 한 해 늦게 꺼내는 돈이 준다."""
    out = []
    for i in range(len(received)):
        y = i // 12
        out.append(sum(received[12 * (y - 1):12 * y]) / 12 if y else 0.0)
    return out


def first_year(weights, cands, start):
    """start달(1~12) 중순에 샀을 때 그달부터 12개월 동안 들어오는 배당(원금 100에 대해).

    pay의 셋째 값은 배당락에서 지급까지 걸리는 달 수다. 산 달과 그 전에 배당락이 지난 배당은 받지 못한다."""
    got = 0.0
    for c in cands:
        w = weights.get(c["id"], 0)
        for m, p, *lag in c["pay"]:
            wait = (m - start) % 12
            if wait - (lag[0] if lag else 1) >= 1:
                got += w * c["yld"] * p
    return got


def report(cands, rules, cov):
    w = build(cands, rules, cov)
    ids = sorted(w)
    cash = monthly(w, cands)
    var = sum(w[a] * w[b] * cov[a, b] for a in ids for b in ids)
    first = [first_year(w, cands, m) for m in range(1, 13)]
    return {
        "rules": rules["version"],
        "target_pct": target_yield(rules),
        "yield_pct": round(portfolio_yield(w, cands), 3),
        "yield_after_tax_pct": round(after_tax(w, cands), 3),
        "volatility_pct": round(100 * math.sqrt(var), 2),
        "weights": dict(sorted(w.items(), key=lambda x: (-x[1], x[0]))),
        "received_by_month_per_100": [round(x, 3) for x in cash],
        "first_12_months_per_100": {"worst": round(min(first), 3), "best": round(max(first), 3)},
        "first_12_months_by_start_month": [round(x, 3) for x in first],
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
