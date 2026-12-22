"""자료 읽기(E1). 한 줄이 한 주다. 열은 규칙 7-1절. 해시, 줄 수, 열, 날짜, 빈칸을 보고 하나라도 틀리면 멈춘다."""
from __future__ import annotations

import csv
import hashlib
import io
from datetime import date

from finance.engine.growth_trial.rules import SETTINGS

SYMBOLS = ("VTI", "BND", "SPY", "AGG", "BIL", "EFA", "EEM")
COLUMNS = {"week_first_day", "week_last_day", "usdkrw_first_day", "usdkrw_last_day", "bok_base_rate_pct",
           "settle_date_first_day", "usdkrw_settle_first_day", "settle_date_last_day", "usdkrw_settle_last_day"} | {
    f"{s}_{k}" for s in SYMBOLS for k in ("open", "close", "raw_close", "div", "div_first_day")} | {"KTB3Y_open", "KTB3Y_close"}
USED = ("SPY", "VTI", "AGG", "BND", "EFA", "EEM", "KTB3Y")   # KTB3Y만 원화 값이다. BIL은 달러 샤프의 기준으로만 읽는다


class DataError(Exception):
    pass


class MissingData(DataError):
    """쓰는 값이 비어 있다. 판정은 「보류」다."""


class NeedLock(Exception):
    """잠금 파일 없이 실제 시세를 열려고 했다."""


def sha256(path) -> str:
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def header(path) -> list[str]:
    """첫 줄만 읽는다. 잠그기 전에 실제 자료에서 볼 수 있는 것은 이것과 해시뿐이다."""
    with open(path, encoding="utf-8", newline="") as f:
        return next(csv.reader([f.readline()]))


def check_header(names, s=SETTINGS):
    if len(names) != s["data"]["columns"] or set(names) != COLUMNS:
        raise DataError(f"열이 다르다: {sorted(set(names) ^ COLUMNS)} ({len(names)}열)")


def load(path, expect: str, *, unlocked: bool = False, s=SETTINGS) -> dict:
    """열 이름 → 값 목록. 규칙에 적힌 실제 자료는 lock.open_locked만 unlocked=True로 부른다."""
    with open(path, "rb") as f:
        raw = f.read()
    if hashlib.sha256(raw).hexdigest() != expect:
        raise DataError("자료 해시가 다르다")
    return parse(raw.decode("utf-8"), s, unlocked=unlocked)


def _variants(text: str) -> set:
    """줄 끝이나 빈 줄만 바꾼 같은 자료도 알아보게 여러 꼴의 해시를 낸다."""
    lines = [x for x in text.lstrip("\ufeff").splitlines() if x.strip()]
    forms = [text] + [e.join(lines) + tail for e in ("\n", "\r\n") for tail in ("", e)]
    return {hashlib.sha256(x.encode("utf-8")).hexdigest() for x in forms}


def parse(text: str, s=SETTINGS, *, unlocked: bool = False) -> dict:
    d = s["data"]
    if not unlocked and SETTINGS["data"]["sha256"] in _variants(text):
        raise NeedLock("실제 시세는 잠금 파일이 맞을 때만 연다")
    rows = list(csv.reader(io.StringIO(text)))
    names, rows = rows[0], rows[1:]
    check_header(names, s)
    if len(rows) != d["weeks"] or any(len(r) != len(names) for r in rows):
        raise DataError(f"줄 수가 다르다: {len(rows)}")
    p, soft = {}, {f"BIL_{k}" for k in ("open", "close", "raw_close", "div", "div_first_day")}
    for name, col in zip(names, zip(*rows)):
        if name.startswith("week_") or name.startswith("settle_"):
            p[name] = [x and date.fromisoformat(x).isoformat() for x in col]
        else:
            p[name] = [float(x) if x.strip() else None for x in col]
        gap = [i for i, x in enumerate(p[name]) if x in (None, "")]
        if gap and name not in soft:
            raise MissingData(f"{name} {p['week_last_day'][gap[0]]}: 쓰는 칸이 비었다")
        if name.endswith(("open", "close")) or "usdkrw" in name:
            if any(x is not None and not 0 < x < float("inf") for x in p[name]):
                raise DataError(f"{name}: 0 이하이거나 숫자가 아니다")
    last = p["week_last_day"]
    if any(a >= b for a, b in zip(last, last[1:])) or any(a > b for a, b in zip(p["week_first_day"], last)):
        raise DataError("날짜 순서가 틀렸다")
    w = s["loss_rules"]["volatility"]["window_weeks"]
    if (last[0], last[w], last[-1]) != (d["need_values_from"], d["start"], d["end"]) or d["split"] not in last:
        raise DataError("기간이 규칙과 다르다")
    if None in p["BIL_close"][w:]:
        raise MissingData("BIL_close: 시험 기간에 빈칸이 있다")
    return p


def month_first(dates) -> list[bool]:
    """매월 첫 주말: 달이 앞 주와 다른 주."""
    return [i > 0 and dates[i][:7] != dates[i - 1][:7] for i in range(len(dates))]


def weeks(p: dict, s=SETTINGS) -> dict:
    """엔진 자료 틀. 상품마다 두 배수를 둔다: 앞 종가→시가, 시가→종가. 0번 주는 앞 종가가 없어 비운다."""
    n, cut = len(p["week_last_day"]), s["data"]["krw_cash"]["minus"] * 100
    a, b = p["usdkrw_first_day"], p["usdkrw_last_day"]
    k = {"dates": p["week_last_day"], "first_days": p["week_first_day"], "month": month_first(p["week_last_day"]),
         "gap": {}, "day": {},
         "fx_gap": [None] + [a[t] / b[t - 1] for t in range(1, n)], "fx_day": [None] + [b[t] / a[t] for t in range(1, n)],
         # 앞 주말의 금리로 이번 주 이자를 준다
         "cash": [None] + [(1 + max(0.0, p["bok_base_rate_pct"][t - 1] - cut) / 100) ** (1 / 52) - 1 for t in range(1, n)]}
    for x in USED:
        o, c = p[f"{x}_open"], p[f"{x}_close"]
        k["gap"][x] = [None] + [o[t] / c[t - 1] for t in range(1, n)]
        k["day"][x] = [None] + [c[t] / o[t] for t in range(1, n)]
    return k
