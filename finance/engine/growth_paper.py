"""신호를 단 60·40의 모의 매매(GROWTH-2026-001). 가상 돈이며 실제 주문은 내지 않는다.

  python3 -m finance.engine.growth_paper check  --rules-md 글 --rules-json 표 [--lock 잠금]
  python3 -m finance.engine.growth_paper start  --rules-md … --rules-json … --lock 잠금 --book 장부폴더 --raw 원본폴더 --fetch --rate 3.25 --rate-source 주소
  python3 -m finance.engine.growth_paper step   (start와 같음. 아직 적지 않은 주 가운데 가장 이른 한 주)
  python3 -m finance.engine.growth_paper report (raw와 rate는 필요 없음)

계산은 모두 growth_trial(잠근 4판)의 것을 부른다. 장부에는 주마다 받은 값을 적고, 평가액은 늘 처음부터 다시 계산해
적힌 것과 견준다. 하나라도 다르면 멈춘다. --fetch는 원본을 원본폴더 아래 새 폴더에 받는다. 없으면 그 폴더의 파일을 읽는다.
잠금 파일: {"approval": {"ref", "at"}, "files": {"rules_md", "rules_json"}, "code"}. 이 코드는 잠금 파일을 만들지 않는다.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import urllib.request
from datetime import date, datetime, timedelta, timezone
from statistics import stdev
from zoneinfo import ZoneInfo

from finance.engine.growth_trial import lock as trial_lock, panel, rules, sim
from finance.safety import ledger as L

NY, WARM, TOL = ZoneInfo("America/New_York"), 26, 1e-9
SET = copy.deepcopy(rules.SETTINGS)
SET["loss_rules"]["resume"]["test_weeks"] = 10 ** 9   # 정지 뒤 저절로 재개하지 않는다
ME, C1, CASH = rules.fallback(SET), rules.comparator("C1", SET), rules.mix({"KRW_CASH": 1.0}, rules=False)
IDS = tuple(ME["weights"])
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class Stop(Exception):
    """적지 않고 멈춘다. 장부는 바뀌지 않는다."""


def _json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


# ---- 규칙과 잠금 ----
def code_hash() -> str:
    return hashlib.sha256("".join([panel.sha256(__file__), panel.sha256(L.__file__), trial_lock.code_hash()]).encode()).hexdigest()


def _same(doc: dict, text: str):
    """글과 표가 계산 코드와 같은지 본다."""
    lr, d, on = SET["loss_rules"], SET["data"], SET["on_fail"]
    want = {"portfolio": on["hold_as"], "start_krw_cash": on["start_krw_cash"],
            "comparators": {"C1": SET["comparators"]["C1"], "KRW_CASH": 1.0},
            "calc": {"vol_cap": lr["volatility"]["cap"], "vol_weeks": lr["volatility"]["window_weeks"], "step_up": lr["step_up"],
                     "step_up_only_below_drawdown": lr["halve"]["drawdown"], "stop_drawdown": lr["stop"]["drawdown"],
                     "band": lr["index_band"], "sweep_idle_cash": lr["sweep_idle_cash"], "cost_per_side": d["cost_per_side"],
                     "fx_cost_per_side": d["fx_cost_per_side"], "krw_cash_minus": d["krw_cash"]["minus"]}}
    bad = [f"표 {k}" for k, v in want.items() if doc.get(k) != v]
    p = lambda x: f"{x * 100:.10g}%"
    c, m = doc["calc"], doc["limits"]
    says = [doc["id"], f"{doc['capital_krw'] // 10 ** 8}억원", ", ".join(f"{k} {p(v)}" for k, v in doc["portfolio"].items()),
            f"변동성 상한 {p(c['vol_cap'])}", f"최근 {c['vol_weeks']}주", f"정지선 -{p(c['stop_drawdown'])}", f"띠 {p(c['band'])}p",
            f"매매 비용 한쪽 {p(c['cost_per_side'])}", f"환전 비용 한쪽 {p(c['fx_cost_per_side'])}", f"하루에 {p(m['day_move'])}",
            f"{p(m['revision_stop'])}를 넘으면", f"원/달러가 한 주에 {p(m['fx_week'])}", f"휴장일 표는 {doc['holidays_until']}까지"]
    bad += [f"글에 없음: {x}" for x in says if x not in text]
    if bad:
        raise Stop("규칙이 서로 다르다: " + "; ".join(bad))


def check(md: str, js: str, lock_path=None, now=None) -> dict:
    """글, 표, 코드가 같은지 본다. 잠금 경로를 주면 잠금까지 확인하고 (표, 잠금)을 함께 돌려준다."""
    with open(md, encoding="utf-8") as f:
        text = f.read()
    doc, have = _json(js), {"files": {"rules_md": panel.sha256(md), "rules_json": panel.sha256(js)}, "code": code_hash()}
    _same(doc, text)
    if lock_path is None:
        return dict(have, doc=doc)
    if not os.path.isfile(lock_path):
        raise Stop("잠금 파일이 없다. 승인 전에는 시작하지 않는다")
    lock = _json(lock_path)
    bad = [k for k in have if lock.get(k) != have[k]] + ([] if doc["locked"] is True else ["표의 locked"])
    at = datetime.fromisoformat(lock.get("approval", {}).get("at") or "9999-01-01T00:00:00+09:00")
    if bad or not str(lock.get("approval", {}).get("ref") or "").strip():
        raise Stop(f"잠근 것과 다르거나 승인 기록이 없다: {', '.join(bad)}")
    if at.tzinfo is None or at > (now or datetime.now(timezone.utc)):
        raise Stop("승인 시각이 지금보다 뒤이거나 시간대가 없다")
    return dict(have, doc=doc, lock=lock, lock_sha=panel.sha256(lock_path), approved=at)


# ---- 시세 ----
def fetch(folder: str, now: datetime) -> str:
    """네 상품 일봉과 원/달러 시간봉을 새 폴더에 받는다. 원본은 저장소에 두지 않는다(야후는 재배포 금지)."""
    out = os.path.join(os.path.realpath(folder), now.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
    if os.path.commonpath([out, os.path.realpath(REPO)]) == os.path.realpath(REPO):
        raise Stop("시세 원본을 저장소 안에 두지 않는다")
    os.makedirs(out)
    b = int(now.timestamp())
    for s in (*IDS, "FX"):
        q = f"{'KRW%3DX' if s == 'FX' else s}?period1={b - 400 * 86400}&period2={b}&interval={'1h' if s == 'FX' else '1d'}&events=div%2Csplits"
        req = urllib.request.Request("https://query1.finance.yahoo.com/v8/finance/chart/" + q, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=60) as r, open(os.path.join(out, s + ".json"), "wb") as f:
            f.write(r.read())
    return out


def read(folder: str) -> dict:
    """받은 파일을 날짜별 값으로 바꾼다. 날짜와 시각은 뉴욕 기준이다."""
    raw = {"as_of": datetime.max.replace(tzinfo=timezone.utc), "sha256": {}, "day": {}, "div": {}, "split": {}}
    for s in (*IDS, "FX"):
        path = os.path.join(folder, s + ".json")
        r = _json(path)["chart"]["result"][0]
        if r["meta"]["symbol"] != ("KRW=X" if s == "FX" else s) or r["meta"]["currency"] != ("KRW" if s == "FX" else "USD"):
            raise Stop(f"{s}: 다른 상품의 파일이다")
        raw["sha256"][s] = panel.sha256(path)
        at = [datetime.fromtimestamp(t, NY) for t in r["timestamp"]]
        q = r["indicators"]["quote"][0]
        if s == "FX":
            raw["fx"] = {t: v for t, v in zip(at, q["open"]) if v}
        else:
            raw["as_of"] = min(raw["as_of"], datetime.fromtimestamp(r["meta"]["regularMarketTime"], NY))
            adj = r["indicators"]["adjclose"][0]["adjclose"]
            raw["day"][s] = {t.date(): (o, c, a) for t, o, c, a in zip(at, q["open"], q["close"], adj)}
            ev = r.get("events", {})
            raw["div"][s], raw["split"][s] = ({datetime.fromtimestamp(x["date"], NY).date(): x for x in ev.get(k, {}).values()}
                                              for k in ("dividends", "splits"))
    return raw


def rate_at(fx: dict, d: date, r: dict):
    """그날 뉴욕 정오에 시작하는 봉의 시가. 없으면 가까운 봉, 그것도 없으면 앞선 날의 값. (값, 쓴 봉, 정상인가)"""
    noon = datetime(d.year, d.month, d.day, r["hour_new_york"], tzinfo=NY)
    near = min(fx, key=lambda t: (abs(t - noon), t), default=None)
    if near and near.date() == d and abs(near - noon) <= timedelta(hours=r["near_hours"]):
        return fx[near], near.isoformat(), True
    old = max((t for t in fx if noon - timedelta(days=r["back_days"]) <= t < noon), default=None)
    if old is None:
        raise Stop(f"{d}: 원/달러가 없다")
    return fx[old], old.isoformat(), False


def week(raw: dict, monday: date, doc: dict):
    """한 주의 줄과, 사람이 확인해야 할 것들. 꼭 필요한 값이 비면 바로 멈춘다. 값은 받은 그대로이고 비율로만 쓴다."""
    lim, ask, off = doc["limits"], [], set(doc["holidays"])
    if (monday + timedelta(days=4)).isoformat() > doc["holidays_until"]:
        raise Stop("휴장일 표가 끝났다. 새 번호로 이어야 한다")
    due = [d for d in (monday + timedelta(days=i) for i in range(5)) if d.isoformat() not in off]
    seen = {s: [d for d in due if d in raw["day"][s]] for s in IDS}
    if len({tuple(v) for v in seen.values()}) > 1 or not seen[IDS[0]]:
        raise Stop(f"{monday} 주: 상품마다 있는 날이 다르거나 비었다")
    days = seen[IDS[0]]
    if days != due:
        ask.append(f"휴장일이 아닌데 네 상품 모두 없는 날: {[str(d) for d in due if d not in days]}")
    if raw["as_of"] < datetime(days[-1].year, days[-1].month, days[-1].day, 13 if str(days[-1]) in doc["early_closes"] else 16, tzinfo=NY):
        raise Stop(f"{days[-1]}: 장이 끝나기 전에 받은 자료다")
    row = {"monday": str(monday), "first": str(days[0]), "last": str(days[-1]), "open": {}, "close": {}, "prev": {}, "raw_close": {}, "div": {}}
    for s in IDS:
        t = raw["day"][s]
        before = max((d for d in t if d < monday), default=None)
        if before is None or (monday - before).days > 7 or any(v is None or not 0 < v < float("inf") for d in [before, *days] for v in t[d]):
            raise Stop(f"{s} {monday} 주: 빈 값이나 앞 주가 없다")
        o, c, a = t[days[0]]
        row["open"][s], row["close"][s], row["prev"][s] = o * a / c, t[days[-1]][2], t[before][2]
        row["raw_close"][s], row["div"][s] = t[days[-1]][1], sum(x["amount"] for d, x in raw["div"][s].items() if d in days)
        if any(d in days for d in raw["split"][s]):
            ask.append(f"{s}: 분할 기록이 있다")
        for x, y in zip([before, *days], days):
            pay = raw["div"][s].get(y, {}).get("amount", 0.0)
            if max(abs(t[y][1] / t[x][1] - 1), abs(t[y][0] / t[x][1] - 1)) > lim["day_move"]:
                ask.append(f"{s} {y}: 하루에 크게 움직였다. 분할 의심")
            if abs(t[y][2] / t[x][2] / (t[y][1] / (t[x][1] - pay)) - 1) > lim["adjust_gap"]:
                ask.append(f"{s} {y}: 조정 가격이 배당과 맞지 않는다")
    fx = {k: rate_at(raw["fx"], d, doc["data"]["fx"]) for k, d in (("open", days[0]), ("close", days[-1]))}
    last = max(d for d in raw["day"][IDS[0]] if d < monday)
    fx["prev"] = rate_at(raw["fx"], last, doc["data"]["fx"])
    row["fx_bar"] = {k: v[1] for k, v in fx.items()}
    for k, v in fx.items():
        row[k]["FX"] = v[0]
        if not v[2]:
            ask.append(f"원/달러({k})가 그날 것이 아니다: {v[1]}")
    if abs(fx["close"][0] / fx["prev"][0] - 1) > lim["fx_week"]:
        ask.append("원/달러가 한 주에 크게 움직였다")
    return row, ask


def ready_at(monday: date) -> datetime:
    return datetime.combine(monday + timedelta(days=4), datetime.min.time(), NY).replace(hour=18)


def deadline(monday: date) -> datetime:
    return datetime.combine(monday + timedelta(days=7), datetime.min.time(), NY).replace(hour=9, minute=30)


# ---- 계산 ----
def table(rows: list) -> dict:
    """장부의 줄을 growth_trial의 자료 틀로 바꾼다. 수준은 비율을 이어 만든다. 쓰지 않는 상품은 1로 채운다."""
    n = len(rows)
    p = {f"{s}_{k}": [1.0] * n for s in panel.USED for k in ("open", "close")}
    p |= {"week_first_day": [r["first"] for r in rows], "week_last_day": [r["last"] for r in rows], "bok_base_rate_pct": [r["rate"] for r in rows]}
    for s in (*IDS, "FX"):
        o, c = [], []
        for r in rows:
            base = c[-1] * r.get("fix", {}).get(s, 1.0) / r["prev"][s] if c else 1 / r["close"][s]
            o.append(base * r["open"][s])
            c.append(base * r["close"][s])
        a, b = ("usdkrw_first_day", "usdkrw_last_day") if s == "FX" else (f"{s}_open", f"{s}_close")
        p[a], p[b] = o, c
    return panel.weeks(p, SET)


def history(rows: list) -> list[dict]:
    """첫 판단 주부터 주마다의 상태. 마지막 줄에만 보유 금액과 쌓인 비용이 있다. 금액은 처음 원금을 1로 본 원화다."""
    k = table(rows)
    r, v = sim.run(k, ME, s=SET, detail=True), sim.vols(k, ME, WARM, SET)
    base = [sim.run(k, m, s=SET)["navs"] for m in (C1, CASH)]
    made, filled = {x["decided"]: x for x in r["log"]}, {x["filled"]: x["done"] for x in r["log"] if "done" in x}
    halted, scale, top, out = k["dates"].index(r["halts"][0]["date"]) if r["halts"] else len(rows), 1.0, 0.0, []
    for i, nav in enumerate(r["navs"]):
        t = i + WARM
        x, top = made.get(k["dates"][t]), max(top, nav)
        scale = 0.0 if t >= halted else x["whole"] if x else scale
        out.append({"date": k["dates"][t], "nav": nav, "cash": r["cash_share"][i] * nav, "vol": v[t], "scale": scale, "signal": scale < 1,
                    "halted": t >= halted, "drawdown": 1 - nav / top, "orders": x["orders"] if x else {},
                    "fills": filled.get(k["first_days"][t], {}) if i else {}, "C1": base[0][i], "KRW_CASH": base[1][i]})
    out[-1] |= {"hold": r["end"]["hold"], "cost": r["fees"], "fx_cost": r["fx_fees"]}
    return out


def _off(a, b) -> bool:
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() != b.keys() or any(_off(a[k], b[k]) for k in a)
    if isinstance(a, float) or isinstance(b, float):
        return not abs(a - b) <= TOL
    return a != b


def audit(records: list, rows: list | None = None) -> list[dict]:
    """적힌 평가액, 배율, 현금, 주문, 체결을 받은 값에서 다시 계산해 견준다. rows에는 새 줄이 더 있어도 된다."""
    weeks = [x["payload"] for x in records if x["kind"] == "week"]
    h = history(rows or rows_of(records))
    for w, x in zip(weeks, h):
        keys = x.keys() - {"hold", "cost", "fx_cost"}
        bad = [k for k in keys if k not in w["state"] or _off(w["state"][k], x[k])]
        if bad or w["date"] != x["date"]:
            raise Stop(f"{w['date']}: 장부의 값이 다시 계산한 것과 다르다: {sorted(bad)}")
    return h


def rows_of(records: list) -> list:
    return records[0]["payload"]["warm"] + [x["payload"]["row"] for x in records if x["kind"] == "week"]


def _records(book: str, c: dict) -> list:
    if not os.path.isdir(os.path.join(book, "records")):
        raise Stop("장부가 없다")
    recs = L.Ledger(book).replay()
    if not recs or recs[0]["kind"] != "open":
        raise Stop("시작한 장부가 아니다")
    if recs[0]["payload"]["lock"] != c["lock_sha"]:
        raise Stop("시작할 때의 잠금 파일이 아니다. 규칙을 바꾸면 새 번호로 시작한다")
    return recs


# ---- 명령 ----
def _plan(recs: list, rows: list, row: dict, raw: dict, asked: list, accept: str, now: datetime):
    monday = date.fromisoformat(row["monday"])
    h = audit(recs, rows + [row])[-1] if recs else history(rows + [row])[-1]
    return {
        "date": row["last"], "row": row, "state": h, "raw_sha256": raw["sha256"], "asked": asked, "accept": accept,
        "registered_at": now.isoformat(), "backdated": now >= deadline(monday)}


def _asked(ask: list, accept: str):
    if ask and not accept.strip():
        raise Stop("사람이 확인해야 한다(확인한 뒤 --accept에 까닭을 적는다): " + " / ".join(ask))


def start(c: dict, book: str, raw: dict, rate: float, source: str, accept="", now=None) -> dict:
    now = now or datetime.now(timezone.utc)
    if os.path.exists(book) and os.listdir(book):
        raise Stop("이미 있는 장부다")
    d = now.astimezone(NY).date()
    monday = d - timedelta(days=d.weekday())
    if now < ready_at(monday):
        monday -= timedelta(days=7)
    if now >= deadline(monday):
        raise Stop("다음 시가가 이미 지났다. 이번 주말 종가를 기다린다")
    if c["approved"] >= ready_at(monday):
        raise Stop("승인보다 먼저 끝난 주다. 승인 뒤 처음 끝나는 주부터 시작한다")
    rows, ask = [], []
    for i in range(WARM, -1, -1):
        row, a = week(raw, monday - timedelta(weeks=i), c["doc"])
        rows.append(dict(row, rate=rate, rate_source=source))
        ask += [f"{row['last']} {x}" for x in a]
    _asked(ask, accept)
    first, led = _plan([], rows[:-1], rows[-1], raw, ask, accept, now), L.Ledger(book)
    led.append("open", {"id": c["doc"]["id"], "mode": "paper", "currency": "KRW", "capital": c["doc"]["capital_krw"], "lock": c["lock_sha"],
                        "approval": c["lock"]["approval"], "warm": rows[:-1]})
    return led.append("week", first)["payload"]


def step(c: dict, book: str, raw: dict, rate: float, source: str, accept="", now=None) -> dict:
    now = now or datetime.now(timezone.utc)
    recs = _records(book, c)
    rows, lim = rows_of(recs), c["doc"]["limits"]
    old = rows[-1]
    monday = date.fromisoformat(old["monday"]) + timedelta(days=7)
    if now < ready_at(monday):
        raise Stop(f"{old['last']}까지 적었다. 다음 주는 {ready_at(monday).astimezone(timezone(timedelta(hours=9))):%Y-%m-%d %H:%M} KST부터 적는다")
    row, ask = week(raw, monday, c["doc"])
    again, _ = week(raw, date.fromisoformat(old["monday"]), c["doc"])
    row |= {"rate": rate, "rate_source": source, "fix": {}}
    for s in (*IDS, "FX"):   # 앞 주 값이 나중에 고쳐졌으면(늦게 들어온 배당 등) 앞 줄은 두고 이번 줄에서 따라잡는다
        r = again["close"][s] / again["prev"][s] / (old["close"][s] / old["prev"][s])
        if abs(r - 1) > lim["revision_fix"]:
            row["fix"][s] = r
        if abs(r - 1) > lim["revision_stop"]:
            ask.append(f"{s}: 앞 주 값이 크게 고쳐졌다({r - 1:+.2%})")
    if abs(rate - old["rate"]) > lim["rate_step"]:
        ask.append(f"기준금리가 {old['rate']}에서 {rate}로 크게 다르다")
    _asked(ask, accept)
    return L.Ledger(book).append("week", _plan(recs, rows, row, raw, ask, accept, now))["payload"]


def report(c: dict, book: str) -> dict:
    """규칙대로 돌아갔는지 보는 값. 이겼다, 졌다를 정하지 않는다."""
    recs = _records(book, c)
    if len(recs) < 2:
        raise Stop("아직 적은 주가 없다")
    h, cap = audit(recs), recs[0]["payload"]["capital"]
    weeks, x = [r["payload"] for r in recs if r["kind"] == "week"], h[-1]
    won = lambda v: round(v * cap)
    gain, spells = [None] + [b["nav"] / a["nav"] - 1 for a, b in zip(h, h[1:])], []
    for i, s in enumerate(h):
        if s["signal"] and (i == 0 or not h[i - 1]["signal"]):
            end = next((j for j in range(i + 1, len(h)) if not h[j]["signal"]), len(h) - 1)
            g = gain[i + 1:end + 1]
            spells.append({"on": s["date"], "weeks": len(g), "vol_when_on": s["vol"], "vol_after": stdev(g) * 52 ** .5 if len(g) > 7 else None})
    row = rows_of(recs)[-1]
    return {"id": recs[0]["payload"]["id"], "date": x["date"], "weeks": len(h), "backdated_weeks": [w["date"] for w in weeks if w["backdated"]],
            "accepted": {w["date"]: [w["asked"], w["accept"]] for w in weeks if w["asked"]},
            "revised": {w["date"]: w["row"]["fix"] for w in weeks if w["row"].get("fix")},
            "nav_krw": won(x["nav"]), "C1_krw": won(x["C1"]), "krw_cash_krw": won(x["KRW_CASH"]), "minus_C1_krw": won(x["nav"] - x["C1"]),
            "hold_krw": {k: won(v) for k, v in x["hold"].items()}, "cash_krw": won(x["cash"]), "drawdown": x["drawdown"],
            "vol_26w": x["vol"], "scale": x["scale"], "signal": x["signal"], "halted": x["halted"], "signal_weeks": sum(s["signal"] for s in h),
            "signals": spells, "cost_krw": won(x["cost"]), "fx_cost_krw": won(x["fx_cost"]),
            "next_orders": {k: {"krw": won(v), "shares": round(v * cap / row["raw_close"][k] / row["close"]["FX"], 4)} for k, v in x["orders"].items() if v},
            "last_fills_krw": {k: won(v) for k, v in x["fills"].items() if v}, "head": recs[-1]["hash"]}


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("command", choices=("check", "start", "step", "report"))
    for k in ("rules-md", "rules-json"):
        a.add_argument("--" + k, required=True)
    for k in ("lock", "book", "raw", "rate-source"):
        a.add_argument("--" + k)
    a.add_argument("--rate", type=float, help="한국은행 기준금리(%%)")
    a.add_argument("--accept", default="", help="걸린 것을 사람이 확인한 까닭")
    a.add_argument("--fetch", action="store_true")
    x = a.parse_args(argv)
    try:
        need = {"check": (), "report": ("lock", "book")}.get(x.command, ("lock", "book", "raw", "rate", "rate_source"))
        lack = [k for k in need if getattr(x, k) in (None, "")]
        if lack:
            raise Stop(f"빠진 인자: {lack}")
        c = check(x.rules_md, x.rules_json, x.lock)
        if x.command == "check":
            out = {k: v for k, v in c.items() if k in ("files", "code", "lock_sha")}
        elif x.command == "report":
            out = report(c, x.book)
        else:
            raw = read(fetch(x.raw, datetime.now(timezone.utc)) if x.fetch else x.raw)
            w = (start if x.command == "start" else step)(c, x.book, raw, x.rate, x.rate_source, x.accept)
            out = {"recorded": w["date"], "backdated": w["backdated"], "asked": w["asked"], **report(c, x.book)}
    except (Stop, L.LedgerError, L.Halted, OSError, KeyError, ValueError) as e:
        print(f"멈춤: {e if isinstance(e, Stop) else repr(e)}")
        return 1
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
