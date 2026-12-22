"""받은 주봉을 시세 폴더로 만든다. 예: python3 -m finance.engine.prices --out <새 폴더> --at "2026-12-26 10:25" SPY=<받은 파일> VTI=<받은 파일>

받은 파일은 Alpha Vantage 결과 그대로이거나 그것을 감싼 json이다. 가격은 고치지 않고 날짜순으로만 늘어놓는다.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
from datetime import datetime

HEAD = ["timestamp", "open", "high", "low", "close", "adjusted close", "volume", "dividend amount"]


def text_of(raw: str) -> str:
    try:
        x = json.loads(raw)
    except ValueError:
        return raw
    while isinstance(x, dict) and "result" in x:
        x = x["result"]
    return x if isinstance(x, str) else ""


def make(out: str, at: str, files: dict) -> dict:
    datetime.strptime(at, "%Y-%m-%d %H:%M")
    done = {}
    for s, path in files.items():
        with open(path, encoding="utf-8") as f:
            rows = list(csv.reader(io.StringIO(text_of(f.read()).replace("\r", "").strip())))
        # 받은 글을 그대로 보이지 않는다. 한도 오류 글에는 인증키가 들어 있을 수 있다
        if len(rows) < 2 or rows[0] != HEAD or any(len(r) != len(HEAD) for r in rows):
            raise ValueError(f"{s}: 주봉 자료가 아니다")
        body = [rows[0]] + sorted(rows[1:])
        done[s] = ("\n".join(",".join(r) for r in body) + "\n").encode(), len(rows) - 1, body[1][0], body[-1][0]
    if len({v[0] for v in done.values()}) != len(done):
        raise ValueError("두 상품의 자료가 똑같다. 파일을 잘못 짝지었다")
    os.makedirs(out)   # 이미 있는 폴더는 덮어쓰지 않는다
    for s, v in done.items():
        with open(os.path.join(out, s + ".csv"), "wb") as f:
            f.write(v[0])
    man = {"source": "Alpha Vantage API (TIME_SERIES_WEEKLY_ADJUSTED), 무료 키", "retrieved": at + " KST",
           "license": "상업 이용 조건 미확인. 내부 연구용으로만 쓴다",
           "files": {s: {"rows": n, "first": a, "last": z, "sha256": hashlib.sha256(b).hexdigest()}
                     for s, (b, n, a, z) in done.items()}}
    with open(os.path.join(out, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(man, f, ensure_ascii=False, indent=1)
    return {s: v["last"] for s, v in man["files"].items()}


if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("--out", required=True)
    a.add_argument("--at", required=True, help="받은 시각(한국 시간) YYYY-MM-DD HH:MM")
    a.add_argument("files", nargs="+", metavar="상품=파일")
    x = a.parse_args()
    print(json.dumps(make(x.out, x.at, dict(f.split("=", 1) for f in x.files)), indent=1))
