"""명령: check(자료 점검), backtest(과거 검증), paper(모의 매매 1회차), status(현황), resume(Jay 승인 뒤 재개).

예: python3 -m finance.engine paper --data <시세 폴더> --root <장부 폴더>
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os

from finance.engine import data, paper, study

HERE = os.path.dirname(os.path.dirname(__file__))


def _json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def main(argv=None):
    a = argparse.ArgumentParser(prog="finance.engine", description=__doc__)
    a.add_argument("cmd", choices=["check", "backtest", "paper", "status", "resume"])
    a.add_argument("--data", required=True)
    a.add_argument("--root", help="모의 매매 장부 폴더")
    a.add_argument("--ips", default=os.path.join(HERE, "ips", "ips_v1.json"), help="투자정책서. 2판은 ips_v2a.json, ips_v2b.json")
    a.add_argument("--lookthrough", default=os.path.join(HERE, "ips", "lookthrough_20261218.json"))
    a.add_argument("--views", help="의견 파일")
    a.add_argument("--cash", type=float, default=100000.0, help="MP마다 넣는 모의 자금(달러)")
    a.add_argument("--out", help="백테스트 결과 json")
    a.add_argument("--mp", help="resume할 MP")
    a.add_argument("--approval", default="", help="Jay 승인 기록 위치(재개 또는 투자정책서 변경)")
    x = a.parse_args(argv)
    failed = False
    if x.cmd in ("paper", "status", "resume") and not x.root:
        a.error("--root가 필요하다")
    ips = _json(x.ips)
    panel = data.load(x.data, ips["universe"])
    if x.cmd == "check":
        res = panel.checks
    elif x.cmd == "backtest":
        fx = os.path.join(x.data, "USDKRW.csv")
        res = {mp: study.study(panel, ips, mp, fx if os.path.exists(fx) else None) for mp in ips["models"]}
    elif x.cmd == "paper":
        with open(os.path.join(x.data, "manifest.json"), "rb") as f:
            ref = "manifest sha256 " + hashlib.sha256(f.read()).hexdigest()
        res = {}
        if x.views and panel.dates:
            res["views_added"] = paper.log_views(os.path.join(x.root, "views"), _json(x.views), panel, ips["universe"])
        for mp in ips["models"]:
            try:  # 한 MP가 멈춰도 다른 MP의 위험 확인은 계속한다
                res[mp] = paper.cycle(os.path.join(x.root, mp), panel, ips, mp, cash=x.cash, data_ref=ref,
                                      lookthrough=_json(x.lookthrough)["table"], ips_approval=x.approval)
            except Exception as e:
                res[mp], failed = {"status": "error", "error": f"{type(e).__name__}: {e}"}, True
    elif x.cmd == "status":
        res = {mp: paper.status(os.path.join(x.root, mp), panel) for mp in ips["models"]}
        res["views"] = paper.score_views(os.path.join(x.root, "views"), panel)
    else:
        if x.mp not in ips["models"]:
            a.error("--mp가 필요하다")
        paper.resume(os.path.join(x.root, x.mp), x.approval, panel)
        res = {"resumed": x.mp}
    text = json.dumps(res, ensure_ascii=False, indent=1)
    if x.out:
        with open(x.out, "w", encoding="utf-8") as f:
            f.write(text)
    print(text)
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
