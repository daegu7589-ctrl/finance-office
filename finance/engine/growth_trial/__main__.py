"""자산증식 과거 시험의 명령.

check: 글·json·코드·구성안 대조, 내기 전 검사, 시세의 해시와 열 이름(값은 읽지 않는다)
hashes: 잠금 파일에 들어갈 sha256을 찍는다(파일은 만들지 않는다)
run: 실제 시세로 한 번 돌린다. 잠금 파일이 맞을 때만 열린다. 결과 파일이 이미 있으면 돌리지 않는다
demo: 지어낸 시세로 끝까지 돌려 보고 걸린 시간을 적는다
예: python3 -m finance.engine.growth_trial check --rules-md 글.md --rules-json 규칙.json --selected 구성안.json --trials 횟수.json --data 시세.csv
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time

from finance.engine.growth_trial import judge, lock, panel, rules, synth, trial


def main(argv=None) -> int:
    a = argparse.ArgumentParser(prog="finance.engine.growth_trial", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("cmd", choices=["check", "hashes", "run", "demo"])
    for k in lock.KEYS:
        a.add_argument(f"--{k.replace('_', '-')}", help=f"{k} 파일")
    a.add_argument("--lock", help="잠금 파일")
    a.add_argument("--checker", help="독립 검증자의 값 json(P6). run에 꼭 필요하다")
    a.add_argument("--out", help="결과를 둘 새 파일 이름(.json과 .md)")
    a.add_argument("--paths", type=int, help="demo에서만: 가상 시세 수를 줄인다")
    x = a.parse_args(argv)
    files = {k: getattr(x, k) for k in lock.KEYS}
    if x.cmd != "demo" and not all(files.values()):
        a.error("다섯 파일이 모두 필요하다: " + ", ".join(f"--{k.replace('_', '-')}" for k in lock.KEYS))
    try:
        if x.cmd == "check":
            print(json.dumps(lock.agree(files), ensure_ascii=False, indent=1))
        elif x.cmd == "hashes":
            print(json.dumps(lock.hashes(files), indent=1))
        elif x.cmd == "demo":
            t = time.time()
            r = trial.run_all(panel.parse(synth.table(seed=3)), synth.TRIALS, count=x.paths)
            print("지어낸 시세로 만든 숫자다. 아무 뜻이 없다.\n" + judge.report(r) + f"걸린 시간 {time.time() - t:.0f}초")
        else:
            return _run(x, files, a)
    except (lock.Locked, rules.RuleError, panel.DataError, panel.NeedLock) as e:
        print(f"멈춤: {e}", file=sys.stderr)
        return 2
    return 0


def check_checker(v, side, lock_sha):
    """검증자의 값이 넷×네 숫자와 P1~P5를 다 갖췄고 이 잠금으로 만든 것인지 본다. 아니면 시세를 열기 전에 멈춘다."""
    bad = []
    for k in ("candidate", *judge.RIVALS):
        for m in ("cagr", "max_dd", "sharpe", "after_tax_cagr"):
            n = (v.get(k) or {}).get(m)
            if type(n) not in (int, float) or not math.isfinite(n):
                bad.append(f"{k}.{m}")
    g = v.get("gates") or {}
    for n in ("P1", "P2", "P3", "P4", "P5"):   # P3과 P4의 None은 C3를 못 견준 「못 잼」이다
        if n not in g or not (type(g[n]) is bool or (g[n] is None and n in ("P3", "P4"))):
            bad.append(f"gates.{n}")
    if bad:
        raise lock.Locked(f"검증자의 값이 모자라다: {', '.join(bad)}")
    if side.get("lock_sha256") != lock_sha:
        raise lock.Locked("검증자의 값이 이 잠금으로 만든 것이 아니다")


def _run(x, files, a) -> int:
    lock.check(files, x.lock)   # 다른 것보다 잠금을 먼저 본다
    if not x.out:
        a.error("--out이 필요하다")
    if not os.path.isdir(os.path.dirname(os.path.abspath(x.out))):
        raise lock.Locked("결과를 둘 폴더가 없다")
    if any(os.path.exists(x.out + e) for e in (".json", ".md")):
        raise lock.Locked("결과 파일이 이미 있다. 한 번만 돌린다")
    if not x.checker:   # 한 번만 돌리므로 검증자의 값이 먼저 있어야 한다
        raise lock.Locked("독립 검증자의 값(--checker)이 없다")
    with open(x.checker, encoding="utf-8") as f:
        checker = json.load(f)
    if not os.path.isfile(x.checker + ".side.json"):
        raise lock.Locked("검증자의 곁 파일(.side.json)이 없다")
    with open(x.checker + ".side.json", encoding="utf-8") as f:
        check_checker(checker, json.load(f), panel.sha256(x.lock))   # 꼴이 틀린 값으로 한 번뿐인 실행을 쓰지 않는다
    with open(files["trials"], encoding="utf-8") as f:
        trials = json.load(f)["sharpes"]
    try:   # 결과나 잠금 파일의 이름이 아니라 잠금 내용에 묶는다. 이름을 바꾸거나 복사해도 다시 돌지 않는다
        mark = os.path.join(os.path.dirname(os.path.realpath(files["rules_md"])), f"used_{panel.sha256(x.lock)}")
        with open(mark, "x", encoding="utf-8") as f:
            f.write(panel.sha256(x.checker) + "\n")
    except FileExistsError as e:
        raise lock.Locked("이 잠금으로 이미 돌렸다. 한 번만 돌린다") from e
    try:
        held, p = lock.open_locked(files, x.lock)
        r = trial.run_all(p, trials, new_trials=held["new_trials"], checker=checker)
    except panel.MissingData as e:
        r = trial.missing(str(e))
    r["lock_sha256"], r["checker_sha256"] = panel.sha256(x.lock), panel.sha256(x.checker)
    with open(x.out + ".json", "x", encoding="utf-8") as f:
        json.dump(r, f, ensure_ascii=False, indent=1)
    with open(x.out + ".md", "x", encoding="utf-8") as f:
        f.write(judge.report(r))
    print(judge.report(r))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
