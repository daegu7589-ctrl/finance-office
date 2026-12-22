"""두 시험의 명령. 규칙은 finance/ips/test_rules_v1.json.

추세추종 얹기: overlay-start, overlay-update, overlay-status
추세추종 장부가 멈췄을 때(Jay 승인 필요): overlay-split, overlay-keep
공시 읽기: pick(읽을 공시 고르기), log(예측 올리기), delist(상장폐지 적기), score(채점)
기록이 늘 때마다 마지막 해시를 저장소의 닻 파일에 적는다. 그 파일을 커밋해 올려야 나중에 장부를 통째로
다시 쓴 것을 잡을 수 있다. 모든 명령은 먼저 장부를 닻과 견준다.
예: python3 -m finance.engine.trial overlay-start --data <시세 폴더> --root <장부 폴더>
"""
from __future__ import annotations

import argparse
import json
import os
from datetime import datetime

from finance.engine import data, disclosure, overlay
from finance.safety import ledger as L

RULES = os.path.join(os.path.dirname(os.path.dirname(__file__)), "ips", "test_rules_v1.json")
ANCHORS = os.path.join(os.path.dirname(os.path.dirname(__file__)), "anchors")


def _json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _anchor(root: str, folder: str, write: bool = False):
    """닻과 장부를 견준다. 닻 파일 이름은 장부 폴더의 마지막 두 이름이다(시험 번호_장부)."""
    parts = os.path.abspath(root).split(os.sep)[-2:]
    path = os.path.join(folder, "_".join(parts) + ".jsonl")
    old = []
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            old = [json.loads(x) for x in f if x.strip()]
    if not old and not os.path.isdir(root):
        return
    recs = L.Ledger(root).replay()
    for a in old:
        if a["seq"] >= len(recs) or recs[a["seq"]]["hash"] != a["hash"]:
            raise L.LedgerError(f"장부가 닻과 다르다: {a['seq']}번 기록")
    if write and recs and (not old or old[-1]["seq"] < recs[-1]["seq"]):
        os.makedirs(folder, exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps({"seq": recs[-1]["seq"], "hash": recs[-1]["hash"], "at": recs[-1]["at"]}) + "\n")


def main(argv=None):
    a = argparse.ArgumentParser(prog="finance.engine.trial", description=__doc__)
    a.add_argument("cmd", choices=["overlay-start", "overlay-update", "overlay-status", "overlay-split", "overlay-keep",
                                    "pick", "log", "delist", "score"])
    a.add_argument("--root", help="장부 폴더")
    a.add_argument("--data", help="시세 폴더")
    a.add_argument("--day", help="공시 날짜나 바로잡을 날짜 YYYY-MM-DD")
    a.add_argument("--anchors", default=ANCHORS, help="닻 파일 폴더")
    a.add_argument("--code", help="종목 코드나 상품")
    a.add_argument("--ratio", type=float, help="분할 뒤 한 주가 몇 주가 되었나")
    a.add_argument("--open-is-old", action="store_true", help="주 중간에 분할되어 그 주 시가가 옛 단위다")
    a.add_argument("--source", help="상장폐지 근거나 Jay 승인 기록 위치")
    a.add_argument("--items", help="그날 전자공시 목록 json")
    a.add_argument("--forecasts", help="예측 json")
    a.add_argument("--model", help="예측한 AI 모델 이름")
    x = a.parse_args(argv)
    need = {"overlay-start": ("root", "data"), "overlay-update": ("root", "data"), "overlay-status": ("root",),
            "overlay-split": ("root", "code", "day", "ratio", "source"), "overlay-keep": ("root", "day", "source"),
            "delist": ("root", "code", "day", "source"),
            "pick": ("items",), "log": ("root", "day", "items", "forecasts", "model"), "score": ("root",)}[x.cmd]
    for k in need:
        if not getattr(x, k):
            a.error(f"--{k}가 필요하다")
    rules = _json(RULES)
    o, d = rules["overlay"], rules["disclosure"]
    if x.root:
        _anchor(x.root, x.anchors)
    try:
        res = _run(x, o, d)
    finally:   # 도중에 멈춰도 그때까지 적은 기록은 닻에 남긴다
        if x.root:
            _anchor(x.root, x.anchors, write=True)
    print(json.dumps(res, ensure_ascii=False, indent=1))


def _run(x, o, d):
    if x.cmd == "overlay-start":
        res = overlay.start(x.root, data.load(x.data, o["symbols"]), o)
    elif x.cmd == "overlay-update":
        res = {"added": overlay.update(x.root, data.load(x.data, o["symbols"]), o), "status": overlay.status(x.root, o)}
    elif x.cmd == "overlay-split":
        overlay.split(x.root, x.code, x.day, x.ratio, x.source, open_is_old=x.open_is_old)
        res = overlay.status(x.root, o)
    elif x.cmd == "overlay-keep":
        overlay.keep(x.root, x.day, x.source)
        res = overlay.status(x.root, o)
    elif x.cmd == "delist":
        disclosure.mark_delisted(x.root, x.code, x.day, x.source)
        res = {"delisted": x.code}
    elif x.cmd == "overlay-status":
        res = overlay.status(x.root, o)
    elif x.cmd == "pick":
        chosen, fit = disclosure.pick(_json(x.items), d)
        res = {"eligible": len(fit), "picked": chosen}
    elif x.cmd == "log":
        res = disclosure.log(x.root, x.day, _json(x.items), _json(x.forecasts), d, x.model)
    else:
        res = disclosure.score(x.root, d, datetime.now(disclosure.KST).date().isoformat())
    return res


if __name__ == "__main__":
    main()
