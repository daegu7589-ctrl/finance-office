"""두 시험의 명령. 규칙은 finance/ips/test_rules_v1.json.

추세추종 얹기: overlay-start, overlay-update, overlay-status
공시 읽기: pick(읽을 공시 고르기), log(예측 올리기), score(채점)
예: python3 -m finance.engine.trial overlay-start --data <시세 폴더> --root <장부 폴더>
"""
from __future__ import annotations

import argparse
import json
import os
from datetime import datetime

from finance.engine import data, disclosure, overlay

RULES = os.path.join(os.path.dirname(os.path.dirname(__file__)), "ips", "test_rules_v1.json")


def _json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def main(argv=None):
    a = argparse.ArgumentParser(prog="finance.engine.trial", description=__doc__)
    a.add_argument("cmd", choices=["overlay-start", "overlay-update", "overlay-status", "pick", "log", "score"])
    a.add_argument("--root", help="장부 폴더")
    a.add_argument("--data", help="시세 폴더")
    a.add_argument("--day", help="공시 날짜 YYYY-MM-DD")
    a.add_argument("--items", help="그날 전자공시 목록 json")
    a.add_argument("--forecasts", help="예측 json")
    a.add_argument("--model", help="예측한 AI 모델 이름")
    x = a.parse_args(argv)
    need = {"overlay-start": ("root", "data"), "overlay-update": ("root", "data"), "overlay-status": ("root",),
            "pick": ("items",), "log": ("root", "day", "items", "forecasts", "model"), "score": ("root",)}[x.cmd]
    for k in need:
        if not getattr(x, k):
            a.error(f"--{k}가 필요하다")
    rules = _json(RULES)
    o, d = rules["overlay"], rules["disclosure"]
    if x.cmd == "overlay-start":
        res = overlay.start(x.root, data.load(x.data, o["symbols"]), o)
    elif x.cmd == "overlay-update":
        res = {"added": overlay.update(x.root, data.load(x.data, o["symbols"]), o), "status": overlay.status(x.root, o)}
    elif x.cmd == "overlay-status":
        res = overlay.status(x.root, o)
    elif x.cmd == "pick":
        chosen, fit = disclosure.pick(_json(x.items), d)
        res = {"eligible": len(fit), "picked": chosen}
    elif x.cmd == "log":
        res = disclosure.log(x.root, x.day, _json(x.items), _json(x.forecasts), d, x.model)
    else:
        res = disclosure.score(x.root, d, datetime.now(disclosure.KST).date().isoformat())
    print(json.dumps(res, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
