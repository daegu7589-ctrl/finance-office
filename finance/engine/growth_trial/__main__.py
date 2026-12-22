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
    a.add_argument("--checker", help="독립 검증자의 값 json(P6). 없으면 P6은 못 잼")
    a.add_argument("--out", help="결과를 둘 새 파일 이름(.json과 .md)")
    a.add_argument("--paths", type=int, help="demo에서만: 가상 시세 수를 줄인다")
    a.add_argument("--scaled-down", action="store_true", help="demo에서만: 떨어지면 줄인 60·40")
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
            r = trial.run_all(panel.parse(synth.table(seed=3)), synth.TRIALS, scale=x.scaled_down, count=x.paths)
            print("지어낸 시세로 만든 숫자다. 아무 뜻이 없다.\n" + judge.report(r) + f"걸린 시간 {time.time() - t:.0f}초")
        else:
            return _run(x, files, a)
    except (lock.Locked, rules.RuleError, panel.DataError, panel.NeedLock) as e:
        print(f"멈춤: {e}", file=sys.stderr)
        return 2
    return 0


def _run(x, files, a) -> int:
    lock.check(files, x.lock)   # 다른 것보다 잠금을 먼저 본다
    if not x.out:
        a.error("--out이 필요하다")
    if any(os.path.exists(x.out + e) for e in (".json", ".md")):
        raise lock.Locked("결과 파일이 이미 있다. 한 번만 돌린다")
    checker = None
    if x.checker:
        with open(x.checker, encoding="utf-8") as f:
            checker = json.load(f)
    with open(files["trials"], encoding="utf-8") as f:
        trials = json.load(f)["sharpes"]
    try:
        held, p = lock.open_locked(files, x.lock)
        r = trial.run_all(p, trials, scale=held["scaled_down"], new_trials=held["new_trials"], checker=checker)
    except panel.MissingData as e:
        r = trial.missing(str(e), lock.check(files, x.lock)["scaled_down"])
    r["lock_sha256"] = panel.sha256(x.lock)
    with open(x.out + ".json", "x", encoding="utf-8") as f:
        json.dump(r, f, ensure_ascii=False, indent=1)
    with open(x.out + ".md", "x", encoding="utf-8") as f:
        f.write(judge.report(r))
    print(judge.report(r))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
