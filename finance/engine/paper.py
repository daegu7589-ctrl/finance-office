"""모의 매매 회차: 자료 점검 → 지난 주문 체결 → 장부 대조 → 조사·분석 → 비중 → 주문 전 검사 → 주문 등록.

장부(해시 사슬)와 모의 증권사 파일(broker.json)을 따로 두고 매번 맞춰 본다. 다르면 정지한다.
주문은 등록한 뒤 처음 열리는 시가에 체결한다. 등록 시각보다 앞선 시가로 채우면 `backdated`로 표시하고,
그 기간은 실적으로 내세우지 않는다. 주문 등록과 체결은 달러 기준이며 원화 환전 비용은 넣지 않았다.
"""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone

from finance.engine import allocate, research, trade, views
from finance.safety import ledger as L

STALE_DAYS = 10  # 판단에 쓸 자료가 오늘보다 이만큼 넘게 오래되면 거부한다
OPEN_GAP = 0.20   # 판단한 종가와 체결 시가가 이만큼 다르면 분할로 의심해 체결하지 않고 멈춘다
SPLIT = 0.10  # 조정 가격과 실제 가격의 움직임이 이만큼 어긋나면 분할로 의심해 멈춘다


def _save(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def fingerprint(obj) -> str:
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


class Account:
    """장부를 처음부터 다시 읽어 만든 현재 상태."""

    def __init__(self, records):
        self.cash, self.positions, self.state = 0.0, {}, allocate.new_state()
        self.pending, self.last_date, self.order_ids, self.marked, self.navs, self.first_live, self.ips = None, None, set(), None, [], None, None
        for r in records:
            k, p = r["kind"], r["payload"]
            if k == "open":
                self.cash = p["cash"]
            elif k == "fills":
                self.cash, self.positions, self.pending, self.marked = p["cash"], p["positions"], None, p["date"]
                if not p["backdated"] and self.first_live is None:
                    self.first_live = p["date"]
            elif k == "income":
                self.cash += p["amount"]
                self.marked = p["date"]
            elif k == "decision":
                self.state, self.last_date = p["state"], p["date"]
                self.navs.append((p["date"], p["nav"]))
                self.ips = p["ips"]
                self.pending = p if p["orders"] else None
                self.order_ids |= {o["id"] for o in p["orders"]}
            elif k == "ips_change":
                self.ips = p["ips"]
            elif k == "resume":
                self.state = p["state"]


def bars_after(panel, d):
    """d 다음의 (날짜, 실제 시가, 실제 종가) 목록. 끝나지 않은 주도 포함한다."""
    out = [(x, {s: panel.raw_open[s][i] for s in panel.raw_open}, {s: panel.raw_close[s][i] for s in panel.raw_close})
           for i, x in enumerate(panel.dates) if x > d]
    if panel.pending and panel.pending["date"] > d:
        out.append((panel.pending["date"], panel.pending["open"], panel.pending["close"]))
    return out


def fill_day(bar_date: str, after: str) -> str:
    """주간 자료의 시가는 그 주 첫 거래일 시가다. 휴장일을 모르므로 그 주 월요일로 적는다(실제로는 더 늦을 수 있다)."""
    b = date.fromisoformat(bar_date)
    return max(b - timedelta(days=b.weekday()), date.fromisoformat(after) + timedelta(days=1)).isoformat()


def open_account(root: str, cash: float) -> L.Ledger:
    led = L.Ledger(root)
    if not led.replay():
        _save(os.path.join(root, "broker.json"), {"cash": cash, "positions": {}})
        led.append("open", {"mode": "paper", "currency": "USD", "cash": cash})
    return led


def _load(root):
    with open(os.path.join(root, "broker.json"), encoding="utf-8") as f:
        return json.load(f)


def _broker(root, cost):
    b = _load(root)
    return trade.PaperBroker(b["cash"], b["positions"], cost)


def _reconcile(led, acc, broker):
    diffs = L.reconcile(dict(acc.positions, CASH=round(acc.cash, 6)), dict(broker.positions, CASH=round(broker.cash, 6)), led, 1e-4)
    if diffs:
        raise L.Halted(f"장부와 모의 증권사가 다르다: {diffs}")


def _income(led, root, panel, acc, broker):
    """보유 중 나온 분배금을 현금에 더한다. 분할이 의심되면 멈춘다. 체결한 주의 분배금은 매수 뒤에 나온 것으로 본다."""
    if not acc.marked:
        return
    for i, d in enumerate(panel.dates):
        if d < acc.marked or i == 0 or not acc.positions:
            continue
        done = {r["payload"]["date"] for r in led.replay() if r["kind"] == "income"}
        if d in done:
            continue
        amount = 0.0
        for s, q in acc.positions.items():
            adj = panel.close[s][i] / panel.close[s][i - 1]
            raw = (panel.raw_close[s][i] + panel.dividends[s][i]) / panel.raw_close[s][i - 1]
            if abs(adj / raw - 1) > SPLIT:
                raise ValueError(f"{s} {d}: 주식 분할 의심. 보유 수량을 사람이 확인해야 한다")
            amount += q * panel.dividends[s][i]
        broker.cash += amount
        _save(os.path.join(root, "broker.json"), {"cash": broker.cash, "positions": broker.positions})
        led.append("income", {"date": d, "amount": amount})
        acc.cash += amount


def settle(led, root, panel, cost) -> dict | None:
    acc = Account(led.replay())
    broker = _broker(root, cost)
    _reconcile(led, acc, broker)
    fills = None
    if acc.pending:
        nxt = bars_after(panel, acc.pending["date"])
        if nxt:
            # 앞 주까지의 분배금은 옛 보유분에 먼저 준다
            _income(led, root, panel_until(panel, acc.pending["date"]), acc, broker)
            d, opens, _ = nxt[0]
            day = fill_day(d, acc.pending["date"])
            i = panel.index(acc.pending["date"])
            odd = [s for s in set(acc.positions) | {o["symbol"] for o in acc.pending["orders"]}
                   if abs(opens[s] / panel.raw_close[s][i] - 1) > OPEN_GAP]
            if odd:
                raise ValueError(f"{odd} {d}: 시가가 크게 다르다. 분할인지 사람이 확인해야 한다")
            got = broker.execute(acc.pending["orders"], opens, whole=True)
            back = acc.pending["registered_at"][:10] >= day
            _save(os.path.join(root, "broker.json"), {"cash": broker.cash, "positions": broker.positions})
            fills = led.append("fills", {"date": d, "fill_day": day, "decision_date": acc.pending["date"], "fills": got,
                                         "cash": broker.cash, "positions": dict(broker.positions),
                                         "backdated": back})["payload"]
            if acc.state["halted"]:
                led.halt("정지선 도달로 전량 현금화 완료. 재개는 Jay 승인이 필요")
                return fills
            acc = Account(led.replay())
    _income(led, root, panel, acc, broker)
    _reconcile(led, Account(led.replay()), _broker(root, cost))
    return fills


def panel_until(panel, d):
    """d까지만 보이는 자료."""
    n = sum(1 for x in panel.dates if x <= d)
    cut = lambda m: {s: v[:n] for s, v in m.items()}
    return replace(panel, dates=panel.dates[:n], close=cut(panel.close), open=cut(panel.open), raw_close=cut(panel.raw_close),
                   raw_open=cut(panel.raw_open), adv=cut(panel.adv), dividends=cut(panel.dividends), pending=None)


def _usable(panel, now):
    if panel.checks["verdict"] == "BLOCKING":
        raise trade.OrderBlocked("자료 점검이 BLOCKING이다")
    age = (now.date() - date.fromisoformat(panel.dates[-1])).days
    if not 0 <= age <= STALE_DAYS:
        raise trade.OrderBlocked(f"자료가 오래됐거나 앞선 날짜다: 기준일 {panel.dates[-1]}, 오늘 {now.date()}")
    if panel.checks.get("proxies"):
        raise trade.OrderBlocked(f"시세를 다른 상품으로 대신했다: {panel.checks['proxies']}")


def cycle(root: str, panel, ips: dict, mp: str, *, cash: float, data_ref: str, lookthrough=None, mode="paper",
          now: datetime | None = None, ips_approval: str = "") -> dict:
    """한 회차. 같은 주를 두 번 판단하지 않는다. 오류가 나면 스스로 정지한다.
    ips_approval: 운용 중 투자정책서를 바꿀 때 필요한 Jay 승인 기록 위치."""
    now = now or datetime.now(timezone.utc)
    if mode != "paper":
        raise trade.OrderBlocked("실제 주문은 이 판에서 막혀 있다(D-042)")
    led = open_account(root, cash)
    if led.is_halted():
        raise L.Halted("정지 상태다. 재개는 Jay 승인이 필요하다")
    if panel.dates:
        _usable(panel, now)
    mark, known = fingerprint(ips), Account(led.replay()).ips
    if known and known != mark:
        if not ips_approval.strip():
            raise trade.OrderBlocked("투자정책서가 지난 회차와 다르다. Jay 승인 기록이 필요하다")
        led.append("ips_change", {"before": known, "ips": mark, "approval_ref": ips_approval})
    tr = ips["trading"]
    try:
        if panel.checks["verdict"] == "BLOCKING":
            raise trade.OrderBlocked("자료 점검이 BLOCKING이다")
        settle(led, root, panel, tr["cost_per_side"])
        if led.is_halted():
            return {"status": "halted"}
        acc = Account(led.replay())
        t = len(panel.dates) - 1
        day = panel.dates[t]
        if acc.last_date and day <= acc.last_date:
            return {"status": "already_decided", "date": day}
        if acc.pending:
            return {"status": "waiting_fill", "date": day}
        px = {s: panel.raw_close[s][t] for s in panel.raw_close}
        nav = trade.value(acc.positions, acc.cash, px)
        led.append("data_check", {"date": day, "data_ref": data_ref, "verdict": panel.checks["verdict"],
                                  "flags": [f for f in panel.checks["flags"] if panel.dates[max(0, t - 52)] <= f["found"][:10]]})
        facts = research.analyse(panel, t, ips["universe"], ips["cash_id"], ips["signal"])
        led.append("research", {"date": day, "evidence": research.evidence(panel, t, facts)})
        d = allocate.decide(panel, t, ips, mp, acc.state, nav, lookthrough=lookthrough,
                            rebalance=acc.last_date is None or acc.last_date[:7] != day[:7])
        for w in d["why"]:
            w["evidence"] = [f"E-{w['asset']}-{k}-{day}" for k in w["evidence"]]
        d.pop("facts")
        unsold = acc.state["halted"] and set(acc.positions) - {ips["cash_id"]}  # 정지했는데 아직 못 판 것이 있다
        orders = trade.plan(acc.positions, acc.cash, d["target"], px, band=tr["band"], cost=tr["cost_per_side"],
                            whole=True, key=f"{mp}|{day}") if d["trade"] or unsold else []
        passed = trade.pre_trade(orders, acc.positions, acc.cash, adv={s: panel.adv[s][t] for s in panel.adv},
                                 max_adv_share=tr["max_adv_share"], allowed=ips["universe"], cost=tr["cost_per_side"],
                                 seen_ids=acc.order_ids, halted=led.is_halted(), mode=mode,
                                 checks_verdict=panel.checks["verdict"], stop_sale=d["state"]["halted"])
        # 판단과 주문을 한 기록으로 남긴다. 나눠 쓰면 그 사이에 멈췄을 때 팔아야 할 주문이 사라진다
        led.append("decision", dict(d, ips=mark, lookthrough=fingerprint(lookthrough), orders=orders, passed=passed, registered_at=now.isoformat()))
        settle(led, root, panel, tr["cost_per_side"])
        return {"status": "done", "date": day, "decision": d, "orders": orders}
    except L.Halted:
        raise
    except Exception as e:
        led.halt(f"{type(e).__name__}: {e}")
        raise


def resume(root: str, approval_ref: str, panel, now: datetime | None = None):
    """Jay의 승인 기록 위치를 적어야만 다시 켠다. 위험 자산은 0에서 단계적으로 늘린다.
    모의 증권사 파일은 장부에 맞춘다. 체결 도중 멈췄으면 그 체결은 장부에 없으므로 다음 회차에 다시 한다."""
    if not panel.dates:
        raise trade.OrderBlocked("자료 점검이 BLOCKING이다")
    _usable(panel, now or datetime.now(timezone.utc))
    led = L.Ledger(root)
    acc = Account(led.replay())
    led.resume(approval_ref)
    _save(os.path.join(root, "broker.json"), {"cash": acc.cash, "positions": acc.positions})
    if acc.state["halted"]:
        nav = trade.value(acc.positions, acc.cash, {s: v[-1] for s, v in panel.raw_close.items()})
        led.append("resume", {"approval_ref": approval_ref, "state": allocate.resume(acc.state, nav, approval_ref)})


def status(root: str, panel) -> dict:
    led = L.Ledger(root)
    recs = led.replay()
    acc = Account(recs)
    last = bars_after(panel, "")[-1]
    val = {s: q * last[2][s] for s, q in acc.positions.items()}
    nav = acc.cash + sum(val.values())
    start = next(r["payload"]["cash"] for r in recs if r["kind"] == "open")
    return {"records": len(recs), "halted": led.is_halted(), "date": last[0], "nav": nav, "start": start,
            "cash": acc.cash, "weights": {s: v / nav for s, v in val.items()}, "positions": acc.positions,
            "live_record_since": acc.first_live, "pending_orders": len(acc.pending["orders"]) if acc.pending else 0}


def log_views(root: str, items: list[dict], panel, symbols, now: datetime | None = None) -> int:
    """의견을 장부에 올린다. 올리는 날 쓴 의견만 받고, 올린 뒤에는 고칠 수 없다(지난 일을 맞힌 척하지 못하게)."""
    now = now or datetime.now(timezone.utc)
    led = L.Ledger(root)
    have = {r["payload"]["id"]: r["payload"] for r in led.replay() if r["kind"] == "view"}
    new = 0
    for v in items:
        if v["id"] in have:
            if have[v["id"]] != v:
                raise ValueError(f"의견 {v['id']}: 올린 뒤에는 고칠 수 없다. 새 번호로 올려야 한다")
            continue
        views.validate(v, symbols, panel.dates[-1])
        if abs((date.fromisoformat(v["made"]) - now.date()).days) > 1:
            raise ValueError(f"의견 {v['id']}: 쓴 날({v['made']})이 올리는 날과 다르다")
        led.append("view", v)
        new += 1
    return new


def score_views(root: str, panel) -> dict:
    vs = [views.resolve(r["payload"], panel) for r in L.Ledger(root).replay() if r["kind"] == "view"]
    return dict(views.gate(vs, panel.dates[-1]), total=len(vs), views=vs)
