"""시세 읽기와 자료 점검. 표준 라이브러리만 쓴다.

주간 자료(Alpha Vantage TIME_SERIES_WEEKLY_ADJUSTED 형식의 CSV)를 읽는다.
- close_adj: 배당·분할을 반영한 종가. 신호와 성과 계산에 쓴다.
- open_adj: 같은 기준으로 맞춘 그 주 첫 거래일 시가. 앞 주 판단의 체결가다(판단 T일 종가, 체결 T+1일 시가).
- open_raw·close_raw: 실제 호가. 모의 주문의 주수 계산에 쓴다.
한 주가 끝나지 않은 마지막 줄은 판단에 쓰지 않고 체결·평가용 `pending`으로만 둔다.
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
from dataclasses import dataclass, field
from datetime import date, timedelta

FIELDS = ("open", "close", "adjusted close", "volume", "dividend amount")
JUMP = 0.25          # 한 주 조정수익률이 이보다 크면 경고(E0)
SPLIT_GAP = 0.25     # 시가 환산이 앞 종가와 이만큼 어긋나면 그 주 첫날 분할로 본다
BIG_DIVIDEND = 0.05  # 한 번의 분배금이 종가의 5%를 넘으면 경고(E0)
CHECKS = ("중복", "누락", "지연", "크기")
MAX_GAP_DAYS = 10    # 주간 자료의 날짜 간격 상한


@dataclass
class Panel:
    dates: list
    close: dict                 # {상품: [조정 종가]}
    open: dict                  # {상품: [조정 시가]}
    raw_close: dict
    raw_open: dict
    adv: dict                   # {상품: [하루 평균 거래대금, 최근 4주]}
    dividends: dict
    pending: dict | None = None  # {"date", "open", "close"} (실제 호가)
    checks: dict = field(default_factory=dict)

    def index(self, d: str) -> int:
        return self.dates.index(d)


def _read(path):
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    rows.sort(key=lambda r: r["timestamp"])
    return rows


def received(text: str) -> str:
    """자료를 받은 날. 미국 금요일 장은 한국 시간 토요일 아침에 끝난다. 토요일 7시 전에 받았거나 시각이 없으면
    금요일에 받은 것으로 보아, 덜 끝난 주를 완료 주로 적지 않게 한다. 적는 꼴: 2026-12-26 07:30 KST"""
    day = date.fromisoformat(text[:10])
    if day.weekday() == 5 and (text[13:14] != ":" or text[11:16] < "07:00"):
        day -= timedelta(days=1)
    return day.isoformat()


def verify_manifest(folder: str, symbols) -> tuple[list[str], str]:
    """(목록에 없거나 sha256이 다른 파일, 자료를 받은 날). 목록과 파일을 함께 고친 것은 잡지 못한다."""
    with open(os.path.join(folder, "manifest.json"), encoding="utf-8") as f:
        m = json.load(f)
    files = m["files"]
    bad = [s for s in symbols if s not in files]
    for name, meta in files.items():
        with open(os.path.join(folder, name + ".csv"), "rb") as f:
            if hashlib.sha256(f.read()).hexdigest() != meta["sha256"]:
                bad.append(name)
    return bad, received(m["retrieved"])


def _verdict(flags) -> dict:
    hit = {f["check"] for f in flags}
    verdict = "BLOCKING" if any(f["blocking"] for f in flags) else "FLAGS" if flags else "CLEAN"
    return {"verdict": verdict, "flags": flags, "passed": [k for k in CHECKS if k not in hit]}


def _checks(raw: dict, common: list) -> dict:
    """자료를 고치지 않는다. 문제와 그 문제가 틀리게 만드는 수치를 적는다."""
    flags = []

    def flag(kind, sym, found, hits, block=False):
        flags.append({"check": kind, "scope": sym, "found": found, "contaminates": hits, "blocking": block})

    for sym, rows in raw.items():
        seen = [r["timestamp"] for r in rows]
        if len(seen) != len(set(seen)):
            flag("중복", sym, "같은 날짜가 두 번", f"{sym}의 모든 지표", True)
        for r in rows:
            try:
                bad = any(not float(r[k]) > 0 for k in ("open", "close", "adjusted close"))
            except (KeyError, TypeError, ValueError):
                bad = True
            if bad:
                flag("누락", sym, f"{r['timestamp']} 가격이 비었거나 0 이하", f"{sym}의 모든 지표", True)
        have = set(seen)
        missing = [d for d in common if d not in have]
        if missing:
            flag("누락", sym, f"공통 날짜 {len(missing)}개 없음(예: {missing[0]})", f"{sym}의 지표", True)
    if any(f["blocking"] for f in flags):
        return _verdict(flags)
    start = common[0]
    for sym, rows in raw.items():
        rows = [r for r in rows if r["timestamp"] >= start]
        for a, b in zip(rows, rows[1:]):
            gap = (date.fromisoformat(b["timestamp"]) - date.fromisoformat(a["timestamp"])).days
            if gap > MAX_GAP_DAYS:
                flag("지연", sym, f"{a['timestamp']}~{b['timestamp']} 자료 {gap}일 공백", f"{sym}의 변동성", True)
            ret = float(b["adjusted close"]) / float(a["adjusted close"]) - 1
            if abs(ret) > JUMP:
                flag("크기", sym, f"{b['timestamp']} 한 주 수익률 {ret:.1%}", f"{sym}의 추세·변동성")
            if float(b["dividend amount"]) > BIG_DIVIDEND * float(b["close"]):
                flag("크기", sym, f"{b['timestamp']} 분배금 {float(b['dividend amount']):.2f}이 종가의 "
                     f"{float(b['dividend amount']) / float(b['close']):.1%}", f"{sym}의 조정 가격과 추세")
    return _verdict(flags)


def week_done(bar: str, retrieved: str | None) -> bool:
    """그 주 거래가 끝난 자료인가. 금요일이 휴장이면 목요일 줄이 마지막이므로 요일이 아니라 받은 날로 가린다.
    토요일(한국 시간) 이후에 받았으면 끝난 주다. 미국 금요일 장이 끝나는 토요일 아침 7시 뒤에 받아야 한다."""
    b = date.fromisoformat(bar)
    if retrieved is None:
        return b.weekday() >= 4
    return date.fromisoformat(retrieved) >= b + timedelta(days=5 - b.weekday())


def build(raw: dict, retrieved: str | None = None) -> Panel:
    """raw: {상품: [csv 줄(dict)]}. 모든 상품에 자료가 있는 구간만 남긴다. retrieved: 자료를 받은 날(한국 시간)."""
    last = max(r["timestamp"] for rows in raw.values() for r in rows)
    pending_date = None if week_done(last, retrieved) else last
    start = max(min(r["timestamp"] for r in rows) for rows in raw.values())
    common = sorted({r["timestamp"] for rows in raw.values() for r in rows if r["timestamp"] >= start})
    checks = _checks(raw, common)
    if checks["verdict"] == "BLOCKING":
        return Panel([], {}, {}, {}, {}, {}, {}, None, checks)
    dates = [d for d in common if d != pending_date]
    p = Panel(dates, {}, {}, {}, {}, {}, {}, None, checks)
    pend = {"date": pending_date, "open": {}, "close": {}} if pending_date else None
    for sym, rows in raw.items():
        by = {r["timestamp"]: r for r in rows}
        rc = [float(by[d]["close"]) for d in dates]
        ro = [float(by[d]["open"]) for d in dates]
        ca = [float(by[d]["adjusted close"]) for d in dates]
        oa = []
        for i in range(len(dates)):
            f_now = ca[i] / rc[i]
            f_prev = ca[i - 1] / rc[i - 1] if i else f_now
            # 분배락은 보통 주 중간이라 앞 주의 조정계수로 시가를 환산한다. 주 첫날 분할이면 그 주의 계수를 쓴다.
            o = ro[i] * f_prev
            if i and abs(o / ca[i - 1] - 1) > SPLIT_GAP:
                o = ro[i] * f_now
            oa.append(o)
        vol = [float(by[d]["volume"]) * float(by[d]["close"]) / 5 for d in dates]
        p.raw_close[sym], p.raw_open[sym], p.close[sym], p.open[sym] = rc, ro, ca, oa
        p.adv[sym] = [sum(vol[max(0, i - 3):i + 1]) / len(vol[max(0, i - 3):i + 1]) for i in range(len(dates))]
        p.dividends[sym] = [float(by[d]["dividend amount"]) for d in dates]
        if pend:
            pend["open"][sym] = float(by[pending_date]["open"])
            pend["close"][sym] = float(by[pending_date]["close"])
    p.pending = pend
    return p


def load(folder: str, universe) -> Panel:
    """universe: 투자정책서의 상품 목록. 시세 파일이 없고 `proxy`가 적힌 상품은 그 상품의 시세로 대신하고 표시한다.
    대신 쓴 상품이 있으면 백테스트만 할 수 있고 모의 매매는 거부된다(paper.cycle)."""
    swap = {s: universe[s]["proxy"] for s in universe if isinstance(universe, dict) and "proxy" in universe[s]
            and not os.path.exists(os.path.join(folder, s + ".csv"))}
    symbols = [s for s in universe if s not in swap]
    bad, retrieved = verify_manifest(folder, symbols)
    if bad:
        raise ValueError(f"자료가 목록에 없거나 해시가 다르다: {bad}")
    raw = {s: _read(os.path.join(folder, s + ".csv")) for s in symbols}
    raw.update({s: raw[p] for s, p in swap.items()})
    panel = build(raw, retrieved)
    panel.checks["proxies"] = swap
    return panel
