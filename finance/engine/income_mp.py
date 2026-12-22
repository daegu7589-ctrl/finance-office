"""인컴 구성 합치기와 원화 모의 장부.

mix는 주식 부분 비중과 통화별 채권 몫을 합쳐 이자율, 실제 현금, 나라·통화 몫을 내고 check는 한도를 본다.
Book은 가상 원금을 정수 수량으로 사서 배당, 매도, 인출을 적는 장부다. 실제 주문은 내지 않는다.
장부는 한 줄에 한 기록씩 추가만 하고, 줄마다 앞 줄의 해시를 품는다. 중간을 고치면 읽을 때 멈춘다.

단위: 비중과 세율, 비용률은 1이 100%(0.154 = 15.4%). 이름이 _pct로 끝나면 %(15.4 = 15.4%).
날짜는 모두 부르는 쪽이 준다. 그래서 같은 입력이면 늘 같은 답이 나온다.
"""
from __future__ import annotations

import json
import math
import os
from datetime import date
from fractions import Fraction

from finance.safety.ledger import GENESIS, LedgerError, _hash

EPS = 1e-9
STALE_DAYS = 5   # 가격과 환율이 이보다 오래되면 거부한다(달력 날짜)
KINDS = ("buy", "dividend", "withdraw", "sell", "note")


def _num(name, v, low=0.0, high=math.inf):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not low <= v <= high:
        raise ValueError(f"쓸 수 없는 숫자입니다: {name} = {v!r}")
    return v


def _rate(name, v):
    """세율과 비용률. 15.4처럼 %로 잘못 넣은 값을 막는다."""
    if _num(name, v) >= 1:
        raise ValueError(f"비율은 1보다 작아야 합니다: {name} = {v!r}")
    return v


def _exact(v) -> Fraction:
    """0.29 x 100이 28.999...가 되어 한 주를 덜 사는 일을 막으려고 십진수 그대로 계산한다."""
    return Fraction(str(v))


# ---- 구성 합치기 ----
def _groups(rules):
    """{"usd_bonds": [...], "krw_bonds": [...]} 꼴의 채권 몫. 앞 세 글자가 통화다."""
    return {k: v for k, v in sorted(rules.items()) if k.endswith("_bonds")}


def _currency(c, rules):
    got = c.get("currency") or {"KR": "KRW", "US": "USD", **rules.get("currency_by_country", {})}.get(c["country"])
    if not got:
        raise ValueError(f"거래 통화를 모릅니다: {c['id']} ({c['country']})")
    return got


def mix(stock_weights: dict, rules: dict, cands: list) -> dict:
    """합친 구성. stock_weights는 주식 부분을 1로 본 비중이고 채권의 weight는 전체를 1로 본 비중이다.

    값은 반올림하지 않는다. 합이 100%가 아니어도 그대로 계산하고, 잘못은 check가 알린다."""
    share, by = _num("stock_share", rules["stock_share"], 0, 1), {c["id"]: c for c in cands}
    lost = sorted(set(stock_weights) - set(by))
    if lost:
        raise ValueError("후보 자료에 없는 회사입니다: " + ", ".join(lost))
    weights, country, currency, trade_ccy, bonds = {}, {}, {}, {}, {}
    month, net, yld, dur = [0.0] * 12, 0.0, 0.0, 0.0

    def add(i, w, y, cash, tax, pays, where, exposure, traded):
        nonlocal yld, net
        if i in weights:
            raise ValueError(f"두 번 나옵니다: {i}")
        if not pays or any(m not in range(1, 13) for m, _ in pays) or abs(sum(p for _, p in pays) - 1) > 0.005:
            raise ValueError(f"지급 달이 잘못됐습니다: {i}")
        weights[i], trade_ccy[i] = w, traded
        country[where] = country.get(where, 0) + w
        currency[exposure] = currency.get(exposure, 0) + w
        yld += w * y
        net += w * cash * (1 - tax)
        whole = sum(p for _, p in pays)
        for m, p in pays:
            month[m - 1] += w * cash * p / whole

    for i, part in sorted(stock_weights.items()):
        if _num(f"{i} 비중", part) == 0:
            continue
        c = by[i]
        if "after_tax_rate" not in c:
            raise ValueError(f"세율이 없습니다: {i}")
        ccy = _currency(c, rules)
        y = _num(f"{i} 배당률", c["yld"])
        add(i, share * part, y, y, _rate(f"{i} 세율", c["after_tax_rate"]), [x[:2] for x in c["pay"]],
            c["country"], ccy, ccy)
    for name, items in _groups(rules).items():
        ccy, bonds[name] = name[:3].upper(), 0.0
        for b in items:
            i, w = b["id"], _num(f"{b['id']} 비중", b["weight"], 0, 1)
            if not w:
                continue
            add(i, w, _num(f"{i} 이자율", b["yield_pct"]), _num(f"{i} 현금", b["cash_pct"]),
                _rate(f"{i} 세율", b["tax_pct"] / 100), [(m, 1 / len(b["pay_months"])) for m in b["pay_months"]],
                b.get("country", {"USD": "US", "KRW": "KR"}.get(ccy, ccy)),
                "KRW" if b.get("hedged") else ccy, b["price_ccy"])
            bonds[name] += w
            dur += w * _num(f"{i} 듀레이션", b["duration"])
    total = sum(bonds.values())
    return {"weights": weights, "total": sum(weights.values()), "yield_pct": yld, "cash_pct": sum(month),
            "after_tax_cash_pct": net, "bond_duration": dur / total if total else 0.0, "country": country,
            "currency": currency, "us_share": country.get("US", 0.0), "bonds": bonds, "cash_by_month": month,
            "trade_ccy": trade_ccy}


def _expired(item, today):
    return bool(item.get("until")) and date.fromisoformat(today) > date.fromisoformat(item["until"])


def blocked(rules: dict, today: str) -> set:
    """오늘 사면 안 되는 회사. until 날짜까지 막고, 지나면 check가 「다시 정해야 함」을 알린다."""
    return {x["id"] for x in rules.get("stop_buy", []) if not _expired(x, today)}


def target(rules: dict) -> float:
    """전체 목표 이자율. 기준금리가 오르면 따라 오르고, 적어 둔 최소값보다 내려가지는 않는다."""
    t = rules.get("target", {})
    return max(rules["limits"]["target_pct"], t.get("base_rate_pct", 0) + t.get("spread_pp", 0))


def _bond_faults(m, rules):
    """bond_rules에 적은 채권 한도와 숫자 단위 검사."""
    items, r, out = [b for v in _groups(rules).values() for b in v if b["weight"]], rules.get("bond_rules"), []
    for b in items:
        if not 0 < b["yield_pct"] <= 20 or not 0 <= b["cash_pct"] <= 20 or 0 < b["tax_pct"] < 1:
            out.append(f"{b['id']} 이자율·현금·세율의 단위를 확인")
    if not r or not items:
        return out
    total = sum(b["weight"] for b in items)
    lost = [b["id"] for b in items if "corporate" not in b or "bbb" not in b]
    if lost:
        return out + ["회사채와 BBB 몫이 적혀 있지 않음: " + ", ".join(lost)]
    corporate = sum(b["weight"] * b["corporate"] for b in items) / total
    bbb = sum(b["weight"] * b["bbb"] for b in items)
    if corporate > r["max_corporate_share_of_bonds"] + EPS:
        out.append(f"회사채 한도 넘음 (채권의 {100 * corporate:.1f}%)")
    if bbb > r["max_bbb_of_total"] + EPS:
        out.append(f"BBB 한도 넘음 (전체의 {100 * bbb:.2f}%)")
    if not r["duration"][0] - EPS <= m["bond_duration"] <= r["duration"][1] + EPS:
        out.append(f"듀레이션 폭을 벗어남 ({m['bond_duration']:.2f}년)")
    for b in items:
        if b.get("direct") and b["yield_pct"] < r["ust_min_quote_pct"] - EPS:
            out.append(f"{b['id']} 호가 이자율이 기준보다 낮음. {r['ust_else']}로 바꿈")
    return out


def check(m: dict, rules: dict, cands: list, today: str, asof: str | None = None) -> dict:
    """{"errors": 어긴 한도, "warnings": 다시 정해야 하는 것}. errors가 비어야 살 수 있다.

    asof는 후보 자료의 날짜다. 35일보다 오래됐으면 막는다."""
    lim, bad, warn, w = rules["limits"], [], [], m["weights"]
    if abs(m["total"] - 1) > EPS:
        bad.append(f"비중 합이 100%가 아님 ({100 * m['total']:.2f}%)")
    if m["us_share"] < lim["us_min"] - EPS:
        bad.append(f"미국 몫이 모자람 ({100 * m['us_share']:.2f}%)")
    bad += _bond_faults(m, rules)
    if asof and not 0 <= (date.fromisoformat(today) - date.fromisoformat(asof[:10])).days <= 35:
        bad.append(f"후보 자료가 오래됐거나 오늘보다 뒤임 ({asof[:10]})")
    stock = {}
    for c in cands:
        stock[c["country"]] = stock.get(c["country"], 0) + w.get(c["id"], 0)
    for a, (low, high) in sorted(lim.get("stock_country", {}).items()):
        if not low - EPS <= stock.get(a, 0) <= high + EPS:
            bad.append(f"{a} 주식 폭을 벗어남 ({100 * stock.get(a, 0):.2f}%)")
    if m["yield_pct"] < target(rules) - EPS:
        bad.append(f"목표 이자율에 못 미침 ({m['yield_pct']:.3f}%)")
    for name in sorted(set(m["bonds"]) | {k for k in lim if k.endswith("_bonds")}):
        have = m["bonds"].get(name, 0.0)
        if name not in lim:
            bad.append(f"{name} 폭을 정하지 않음")
        elif not lim[name][0] - EPS <= have <= lim[name][1] + EPS:
            bad.append(f"{name} 폭을 벗어남 ({100 * have:.2f}%)")
    for c in cands:   # 후보 자료의 한도는 주식 부분을 1로 본 값
        top = min(c.get("limit", 1.0), c.get("opinion_limit", 1.0))
        if w.get(c["id"], 0) > rules["stock_share"] * top + EPS:
            bad.append(f"{c['id']} 후보 한도 넘음")
    for x in rules.get("opinions", []):   # 규칙에 적은 한도는 전체를 1로 본 값
        if _expired(x, today):
            warn.append(f"{x['id']} 의견 한도: 다시 정해야 함 ({x['until']}까지였음)")
        elif w.get(x["id"], 0) > x["max_total"] + EPS:
            bad.append(f"{x['id']} 사람 의견 한도 넘음")
    stop = blocked(rules, today)
    for x in rules.get("stop_buy", []):
        if _expired(x, today):
            warn.append(f"{x['id']} 매수 금지: 다시 정해야 함 ({x['until']}까지였음)")
        elif x["id"] in stop and w.get(x["id"], 0) > 0:
            bad.append(f"{x['id']} 매수 금지 ({x.get('why', '까닭 없음')})")
    if _expired(rules, today):
        warn.append(f"규칙 전체: 다시 정해야 함 ({rules['until']}까지였음)")
    return {"errors": bad, "warnings": warn}


# ---- 수량 계산 ----
def _fresh(name, item, key, today):
    """(값, 날짜). 없거나 오래됐거나 앞선 날짜면 거부한다."""
    if not item or item.get(key) is None or not item.get("date"):
        raise ValueError(f"값이나 날짜가 없습니다: {name}")
    if _num(name, item[key]) <= 0:
        raise ValueError(f"0 이하입니다: {name}")
    d = date.fromisoformat(item["date"])
    if not 0 <= (date.fromisoformat(today) - d).days <= STALE_DAYS:
        raise ValueError(f"날짜가 오래됐거나 오늘보다 뒤입니다: {name} {d}, 오늘 {today}")
    return item[key], d.isoformat()


def _fx(ccy, fx, today):
    """외화 1단위의 원화 값. 엔처럼 100단위로 알리는 환율은 나누어 넣는다."""
    return (1, None) if ccy == "KRW" else _fresh(f"환율 {ccy}", fx.get(ccy), "rate", today)


def _cost(costs, kind, ccy):
    if kind == "fx" and ccy == "KRW":
        return Fraction(0)
    return _exact(_rate(f"비용 {kind} {ccy}", costs[kind][ccy]))


def _quote(i, prices, fx, today):
    """한 단위(한 주, 또는 액면 100)의 통화 가격과 환율. 액면 단위는 경과이자(accrued)를 더해 낸다."""
    p = prices.get(i)
    value, d = _fresh(f"가격 {i}", p, "price", today)
    if p.get("unit", "share") not in ("share", "par100"):
        raise ValueError(f"모르는 단위입니다: {i} {p['unit']}")
    accrued = _num(f"{i} 경과이자", p.get("accrued", 0))
    rate, fd = _fx(p["ccy"], fx, today)
    return {"id": i, "unit": p.get("unit", "share"), "ccy": p["ccy"], "price": value, "accrued": accrued,
            "price_date": d, "fx": rate, "fx_date": fd}


def plan(weights: dict, prices: dict, fx: dict, costs: dict, today: str, amount: int = 100_000_000,
         stop=(), trade_ccy: dict | None = None, fill: bool = False) -> dict:
    """amount원을 비중대로 나누어 살 정수 수량. 비용까지 넣어 자기 몫을 넘지 않게 자르고 남는 돈은 현금이다.
    fill이면 남는 현금으로 모자란 금액이 가장 큰 것부터 한 단위씩 더 산다(자기 몫을 한 단위 안에서 넘을 수 있다).

    prices: {id: {"price", "ccy", "date", "unit": "share" 또는 "par100", "accrued"}}, fx: {"USD": {"rate", "date"}}
    costs: {"trade": {"KRW": 0.00015, "USD": 0.0025}, "fx": {"USD": 0.002}}"""
    if isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0:
        raise ValueError("금액은 0보다 큰 정수(원)여야 합니다")
    if sum(_num(f"{i} 비중", w) for i, w in weights.items()) > 1 + EPS:
        raise ValueError("비중 합이 100%를 넘습니다")
    lines, cash, unit = [], amount, {}
    for i, w in sorted(weights.items()):
        if not w:
            continue
        if i in stop:
            raise ValueError(f"매수 금지입니다: {i}")
        q = _quote(i, prices, fx, today)
        if trade_ccy and trade_ccy.get(i) != q["ccy"]:
            raise ValueError(f"거래 통화가 구성과 다릅니다: {i} {q['ccy']}")
        one = (_exact(q["price"]) + _exact(q["accrued"])) * _exact(q["fx"])
        paid = one * (1 + _cost(costs, "trade", q["ccy"])) * (1 + _cost(costs, "fx", q["ccy"]))
        # 비중은 계산을 거친 값이라 끝자리 오차(0.07500000000000001)를 털어 낸다
        qty = math.floor(math.floor(amount * _exact(round(w, 12))) / paid)
        value, krw = math.floor(qty * one), math.ceil(qty * paid)
        cash -= krw
        lines.append(dict(q, qty=qty, value_krw=value, krw=krw, cost_krw=krw - value, target=w))
        unit[i] = one, paid
    if cash < 0:   # 비중 합이 1을 아주 조금 넘을 때
        raise ValueError("돈이 모자랍니다")
    while fill:
        fit = [x for x in lines if math.ceil(unit[x["id"]][1]) + 1 <= cash
               and x["krw"] + unit[x["id"]][1] / 2 <= amount * x["target"] + 1]
        if not fit:
            break
        x = max(fit, key=lambda x: (amount * x["target"] - x["krw"], x["id"]))
        one, paid = unit[x["id"]]
        cash += x["krw"]
        x["qty"] += 1
        x["value_krw"], x["krw"] = math.floor(x["qty"] * one), math.ceil(x["qty"] * paid)
        x["cost_krw"] = x["krw"] - x["value_krw"]
        cash -= x["krw"]
    nav = cash + sum(x["value_krw"] for x in lines)
    for x in lines:
        x["weight"] = x["value_krw"] / nav
    return {"date": today, "amount": amount, "lines": lines, "cash": cash, "cash_weight": cash / nav,
            "cost_krw": sum(x["cost_krw"] for x in lines)}


# ---- 장부 ----
class Book:
    """추가만 하는 원화 모의 장부. 상태는 저장하지 않고 늘 기록을 처음부터 읽어 만든다."""

    def __init__(self, path: str):
        self.path, self.head = path, path + ".head"   # head: 끝 줄이 지워진 것을 잡는다

    @classmethod
    def open(cls, path: str, today: str, principal: int = 100_000_000, first_withdraw_year: int = 2028) -> "Book":
        b = cls(path)
        if b.read():
            raise LedgerError("이미 있는 장부입니다")
        if isinstance(principal, bool) or not isinstance(principal, int) or principal <= 0:
            raise ValueError("원금은 0보다 큰 정수(원)여야 합니다")
        b._append("note", today, {"text": "모의 장부 시작. 실제 돈이 아님", "principal": principal,
                                  "first_withdraw_year": first_withdraw_year})
        return b

    def read(self) -> list[dict]:
        text, prev, out = "", GENESIS, []
        if os.path.exists(self.path):
            with open(self.path, encoding="utf-8") as f:
                text = f.read()
        if text and not text.endswith("\n"):
            raise LedgerError("끝 줄이 쓰다 만 상태입니다")
        for n, line in enumerate(text.split("\n")[:-1]):
            try:
                rec = json.loads(line)
                body = {k: v for k, v in rec.items() if k != "hash"}
                ok = (rec["seq"], rec["prev"], rec["hash"]) == (n, prev, _hash(body)) and rec["kind"] in KINDS
            except (ValueError, KeyError, AttributeError, TypeError):
                ok = False
            if not ok:
                raise LedgerError(f"{n + 1}번째 줄이 바뀌었거나 빠졌습니다")
            prev = rec["hash"]
            out.append(rec)
        if os.path.exists(self.head):
            with open(self.head, encoding="utf-8") as f:
                h = json.load(f)
            if len(out) <= h["seq"] or out[h["seq"]]["hash"] != h["hash"]:
                raise LedgerError("끝 기록이 빠졌습니다")
        elif len(out) > 1:
            raise LedgerError("head 파일이 없습니다")
        return out

    def _append(self, kind: str, today: str, payload: dict) -> dict:
        today, chain = date.fromisoformat(today).isoformat(), self.read()
        if chain and today < chain[-1]["date"]:
            raise ValueError(f"앞 기록({chain[-1]['date']})보다 이른 날짜입니다: {today}")
        body = {"seq": len(chain), "kind": kind, "date": today, "payload": payload,
                "prev": chain[-1]["hash"] if chain else GENESIS}
        rec = dict(body, hash=_hash(body))
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False, sort_keys=True) + "\n")
            f.flush()
            os.fsync(f.fileno())
        with open(self.head + ".tmp", "w", encoding="utf-8") as f:
            json.dump({"seq": rec["seq"], "hash": rec["hash"]}, f)
        os.replace(self.head + ".tmp", self.head)
        return rec

    def _of(self, kind):
        return [r for r in self.read() if r["kind"] == kind]

    # ---- 상태 ----
    def held(self, i: str, before: str | None = None) -> int:
        """지금 수량. before를 주면 그 날짜 전날까지 산 수량(배당락일 전에 가진 것)."""
        n = 0
        for r in self.read():
            if before and r["date"] >= before:
                break
            if r["kind"] == "buy":
                n += sum(x["qty"] for x in r["payload"]["lines"] if x["id"] == i)
            elif r["kind"] == "sell" and r["payload"]["id"] == i:
                n -= r["payload"]["qty"]
        return n

    def dividends(self) -> dict:
        """(id, 배당락일)마다 마지막에 적은 배당. 바로잡은 기록이 앞의 것을 대신한다."""
        return {(r["payload"]["id"], r["payload"]["ex_date"]): r["payload"] for r in self._of("dividend")}

    def status(self, today: str) -> dict:
        """today까지의 현금. 지급일이 오지 않은 배당은 unpaid에만 넣는다. saved는 받아서 아직 꺼내지 않은 배당."""
        today, recs = date.fromisoformat(today).isoformat(), self.read()
        if not recs:
            raise LedgerError("빈 장부입니다")
        free, out = recs[0]["payload"]["principal"], 0
        for r in recs:
            if r["date"] > today:
                break
            p = r["payload"]
            if r["kind"] == "buy":
                free -= sum(x["krw"] for x in p["lines"])
            elif r["kind"] == "sell":
                free += p["krw"]
            elif r["kind"] == "withdraw":
                out += p["krw"]
        divs = [p for p in self.dividends().values() if p["ex_date"] <= today]
        got = sum(p["net_krw"] for p in divs if p["pay_date"] <= today)
        return {"cash": free + got - out, "free": free, "saved": got - out, "withdrawn": out,
                "unpaid": sum(p["net_krw"] for p in divs) - got}

    # ---- 기록 ----
    def note(self, today: str, text: str) -> dict:
        return self._append("note", today, {"text": text})

    def buy(self, today, weights, prices, fx, costs, amount=None, stop=(), trade_ccy=None,
            fill=False) -> dict:
        """plan대로 산 것으로 적는다. 모아 둔 배당은 쓰지 않고 원금과 판 돈 안에서만 산다."""
        free = self.status(today)["free"]
        amount = free if amount is None else amount
        if amount > free:
            raise ValueError(f"살 돈이 모자랍니다: {free}원")
        p = plan(weights, prices, fx, costs, today, amount, stop, trade_ccy, fill)
        p["lines"] = [x for x in p["lines"] if x["qty"]]
        if not p["lines"]:
            raise ValueError("한 단위도 살 수 없습니다")
        self._append("buy", today, p)
        return p

    def sell(self, today, i, qty, prices, fx, costs) -> dict:
        """판 돈은 원 아래를 버린다. 양도세는 넣지 않는다. 채권 만기 상환은 가격 100, 비용 0으로 적는다."""
        if isinstance(qty, bool) or not isinstance(qty, int) or not 0 < qty <= self.held(i):
            raise ValueError(f"팔 수 없는 수량입니다: {i} {qty!r}")
        q = _quote(i, prices, fx, today)
        value = qty * (_exact(q["price"]) + _exact(q["accrued"])) * _exact(q["fx"])
        got = value * (1 - _cost(costs, "trade", q["ccy"])) * (1 - _cost(costs, "fx", q["ccy"]))
        p = dict(q, qty=qty, krw=math.floor(got), cost_krw=math.floor(value) - math.floor(got))
        self._append("sell", today, p)
        return p

    def dividend(self, today, i, ex_date, pay_date, per_unit, ccy, tax_rate, fx=None, fx_cost=0.0, fix=False) -> dict:
        """배당이나 이자. per_unit은 세전 한 주(액면 단위는 액면 100)당 금액. 배당락일 전날까지 가진 수량에 준다.

        지급일 전에 적으면 그때 환율로 어림한 값이다. 지급된 뒤 실제 환율로 fix=True를 넣어 다시 적는다."""
        today, ex, pay = (date.fromisoformat(x).isoformat() for x in (today, ex_date, pay_date))
        if today < ex:
            raise ValueError("배당락일이 되기 전에는 적지 않습니다")
        if pay < ex:
            raise ValueError("지급일이 배당락일보다 이릅니다")
        old = self.dividends().get((i, ex))
        if bool(old) != fix:
            raise ValueError(f"이미 적은 배당입니다: {i} {ex}" if old else f"바로잡을 배당이 없습니다: {i} {ex}")
        if old and any(r["date"][:4] > min(pay, old["pay_date"])[:4] for r in self._of("withdraw")):
            raise ValueError("이 배당으로 이미 꺼낸 돈이 있어 바로잡을 수 없습니다")
        qty = self.held(i, before=ex)
        if qty <= 0:
            raise ValueError(f"배당락일 전에 가진 것이 없습니다: {i}")
        rate, fd = _fx(ccy, fx or {}, today)
        gross = qty * _exact(_num("배당", per_unit)) * _exact(rate) * (1 - _exact(_rate("환전 비용", fx_cost)))
        g, n = math.floor(gross), math.floor(gross * (1 - _exact(_rate("세율", tax_rate))))
        p = {"id": i, "ex_date": ex, "pay_date": pay, "qty": qty, "per_unit": per_unit, "ccy": ccy, "fx": rate,
             "fx_date": fd, "fx_cost": fx_cost, "tax_rate": tax_rate, "gross_krw": g, "tax_krw": g - n, "net_krw": n,
             "estimate": today < pay}
        self._append("dividend", today, p)
        return p

    def withdrawal(self, year: int) -> int:
        """year년에 달마다 꺼낼 돈: 앞선 달력 해에 받은 세후 돈의 1/12(원 아래 버림). 첫 인출 해 전에는 0."""
        first = self.read()
        if not first:
            raise LedgerError("빈 장부입니다")
        if year < first[0]["payload"]["first_withdraw_year"]:
            return 0
        return sum(p["net_krw"] for p in self.dividends().values() if p["pay_date"][:4] == f"{year - 1:04d}") // 12

    def withdraw(self, today: str) -> dict:
        """이번 달 몫을 꺼낸다. 한 달에 한 번, 모아 둔 배당 안에서만."""
        today = date.fromisoformat(today).isoformat()
        krw = self.withdrawal(int(today[:4]))
        if krw <= 0:
            raise ValueError("올해는 꺼낼 돈이 없습니다")
        if any(r["date"][:7] == today[:7] for r in self._of("withdraw")):
            raise ValueError("이번 달에는 이미 꺼냈습니다")
        if krw > self.status(today)["saved"]:
            raise ValueError("모아 둔 배당이 모자랍니다")
        self._append("withdraw", today, {"krw": krw, "from_year": int(today[:4]) - 1})
        return {"krw": krw}


# ---- 규칙 파일 하나로 구성 내기 ----
def propose(rules: dict, data: dict, today: str) -> dict:
    """규칙과 후보 자료로 주식 비중을 찾고 채권과 합친다. 한도를 어기면 멈춘다."""
    from finance.engine import income_stocks as st
    known = {c["id"] for c in data["candidates"]}
    listed = [i for g in rules["portfolio"].get("groups", []) for i in g["ids"]]
    listed += [x["id"] for k in ("opinions", "stop_buy") for x in rules.get(k, [])]
    lost = sorted(set(listed) - known)
    if lost:   # 이름을 잘못 적으면 한도가 조용히 사라진다
        raise ValueError("규칙에 적힌 회사가 후보 자료에 없습니다: " + ", ".join(lost))
    cov = {tuple(k.split("|")): v for k, v in data["cov"].items()}
    how = rules.get("search", {})
    stop = blocked(rules, today)
    stock = st.build([c for c in data["candidates"] if c["id"] not in stop], rules, cov, how.get("tries", 6), how.get("steps", 12000))
    m = mix(stock, rules, data["candidates"])
    found = check(m, rules, data["candidates"], today, data.get("asof"))
    if found["errors"]:
        raise ValueError("한도를 어긴 구성입니다: " + ", ".join(found["errors"]))
    var = sum(stock[a] * stock[b] * cov[a, b] for a in stock for b in stock)

    def tidy(v):
        return {k: tidy(x) for k, x in v.items()} if isinstance(v, dict) else (
            [tidy(x) for x in v] if isinstance(v, list) else round(v, 4) if isinstance(v, float) else v)
    return tidy({"rules": rules["version"], "date": today, **m, "stock_weights": stock,
                 "stock_volatility_pct": 100 * math.sqrt(var), "warnings": found["warnings"]})


if __name__ == "__main__":
    import sys
    _rules = json.load(open(sys.argv[1]))
    _text = json.dumps(propose(_rules, json.load(open(_rules["candidates"])), _rules["date"]), ensure_ascii=False, indent=1)
    print(_text)
    if len(sys.argv) > 2:
        with open(sys.argv[2], "w") as _f:
            _f.write(_text + "\n")
