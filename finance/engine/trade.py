"""주문 만들기, 주문 전 검사, 모의 체결. 실제 증권사에 주문을 보내는 코드는 없다(D-042).

모드는 "paper"만 허용한다. 실제 계좌는 증권사 연결과 Jay의 승인 뒤 별도 판에서 연다.
"""
from __future__ import annotations

import hashlib
from math import floor


class OrderBlocked(Exception):
    pass


def value(positions: dict, cash: float, prices: dict) -> float:
    return cash + sum(q * prices[s] for s, q in positions.items())


def plan(positions: dict, cash: float, target: dict, prices: dict, *, band: float, cost: float,
         whole: bool, key: str) -> list[dict]:
    """목표와의 차이가 band(평가액 대비)를 넘는 상품만 주문한다. 목표가 0이면 전부 판다. 파는 주문이 먼저다."""
    nav = value(positions, cash, prices)
    sells, buys = [], []
    for s in sorted(set(positions) | set(target)):
        have, want = positions.get(s, 0.0) * prices[s], target.get(s, 0.0) * nav
        gap = want - have
        if abs(gap) <= band * nav and not (want == 0 and have > 0):
            continue
        if gap < 0:
            q = positions[s] if want == 0 else -gap / prices[s]
            q = min(positions[s], floor(q + 1e-9) if whole and want else q)
            if q > 0:
                sells.append({"symbol": s, "side": "sell", "qty": q, "ref_price": prices[s]})
        else:
            buys.append({"symbol": s, "side": "buy", "want": gap, "ref_price": prices[s]})
    room = cash + sum(o["qty"] * o["ref_price"] for o in sells) * (1 - cost)
    need = sum(o["want"] for o in buys) * (1 + cost)
    scale = min(1.0, room / need) if need > 0 else 1.0
    orders = list(sells)
    for o in buys:
        q = o.pop("want") * scale / o["ref_price"]
        q = floor(q + 1e-9) if whole else q
        if q > 0:
            orders.append(dict(o, qty=q))
    for o in orders:
        o["id"] = hashlib.sha256(f"{key}|{o['symbol']}|{o['side']}".encode()).hexdigest()[:16]
    return orders


def pre_trade(orders: list[dict], positions: dict, cash: float, *, adv: dict, max_adv_share: float, allowed,
              cost: float, seen_ids=(), halted: bool = False, mode: str = "paper", checks_verdict: str = "CLEAN",
              stop_sale: bool = False):
    """stop_sale: 정지선에 닿아 파는 중이면 파는 주문에는 거래대금 비율을 묻지 않는다(못 팔고 멈추는 것이 더 위험하다).
    하나라도 걸리면 주문 전체를 막는다. 통과한 검사 이름을 돌려준다."""
    if mode != "paper":
        raise OrderBlocked("실제 주문은 이 판에서 막혀 있다(D-042: 규제 문 R1·R3, 증권사 연결 전)")
    if halted:
        raise OrderBlocked("정지 스위치가 켜져 있다")
    if checks_verdict == "BLOCKING":
        raise OrderBlocked("자료 점검이 BLOCKING이다")
    ids = [o["id"] for o in orders]
    if len(ids) != len(set(ids)) or set(ids) & set(seen_ids):
        raise OrderBlocked("이미 낸 주문과 같은 주문이다")
    room = cash
    for o in orders:
        s, amount = o["symbol"], o["qty"] * o["ref_price"]
        if s not in allowed:
            raise OrderBlocked(f"{s}: 투자 대상 목록에 없다")
        if o["side"] not in ("buy", "sell") or not o["qty"] > 0 or not o["ref_price"] > 0:
            raise OrderBlocked(f"{s}: 주문 형식이 틀렸다")
        if o["side"] == "sell" and o["qty"] > positions.get(s, 0.0) + 1e-9:
            raise OrderBlocked(f"{s}: 가진 것보다 많이 판다(공매도 금지)")
        if amount > max_adv_share * adv[s] and not (stop_sale and o["side"] == "sell"):
            raise OrderBlocked(f"{s}: 하루 평균 거래대금의 {max_adv_share:.0%}를 넘는다")
        room += amount * (1 - cost) if o["side"] == "sell" else -amount * (1 + cost)
    if room < -1e-6 * max(1.0, cash):
        raise OrderBlocked("현금보다 많이 산다")
    return ["모드", "정지 스위치", "자료 점검", "중복 주문", "투자 대상", "공매도", "거래대금 비율", "현금 한도"]


class PaperBroker:
    """시가에 전량 체결된다고 가정하고 한쪽 비용 cost를 뗀다."""

    def __init__(self, cash: float, positions: dict | None = None, cost: float = 0.003):
        self.cash, self.positions, self.cost = float(cash), dict(positions or {}), cost

    def execute(self, orders: list[dict], prices: dict, whole: bool = False) -> list[dict]:
        """파는 주문을 먼저 체결한다. 시가가 올라 현금이 모자라면 사는 양을 줄인다(빚을 지지 않는다)."""
        fills = []
        for o in [x for x in orders if x["side"] == "sell"]:
            fills.append(self._fill(o, o["qty"], prices[o["symbol"]]))
        buys = [x for x in orders if x["side"] == "buy"]
        need = sum(o["qty"] * prices[o["symbol"]] for o in buys) * (1 + self.cost)
        f = min(1.0, self.cash / need) if need > 0 else 1.0
        for o in buys:
            q = o["qty"] * f
            q = floor(q + 1e-9) if whole else q
            if q > 0:
                fills.append(self._fill(o, q, prices[o["symbol"]]))
        return fills

    def _fill(self, o, q, px):
        s, amount = o["symbol"], q * px
        fee = amount * self.cost
        sign = 1 if o["side"] == "buy" else -1
        self.cash -= sign * amount + fee
        self.positions[s] = self.positions.get(s, 0.0) + sign * q
        if self.positions[s] <= 1e-9:
            del self.positions[s]
        return {"order_id": o["id"], "symbol": s, "side": o["side"], "qty": q, "price": px, "fee": fee,
                "slippage": sign * (px / o["ref_price"] - 1)}
