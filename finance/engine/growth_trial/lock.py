"""잠금 확인(E13). 잠근 글·json·구성안·시험 횟수 자료·시세·코드의 sha256이 모두 맞아야 실제 시세를 연다.

이 코드는 잠금 파일을 만들지 않는다. `hashes`가 찍는 값을 사람이 보고 검증자가 확인한 뒤 따로 만든다.
잠금 파일 모양: {"files": {"rules_md","rules_json","selected","trials","data": sha256}, "code": sha256, "new_trials": 정수}
"""
from __future__ import annotations

import hashlib
import json
import os

from finance.engine.growth_trial import panel, rules
from finance.engine.growth_trial.rules import SETTINGS

KEYS = ("rules_md", "rules_json", "selected", "trials", "data")


class Locked(Exception):
    """잠금이 없거나 맞지 않는다."""


def _read(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def code_hash(folder=None) -> str:
    """이 폴더의 모든 .py를 이름 순서로 이어 센 해시."""
    folder, h = folder or os.path.dirname(os.path.abspath(__file__)), hashlib.sha256()
    for name in sorted(x for x in os.listdir(folder) if x.endswith(".py")):
        h.update(f"{name}\n{panel.sha256(os.path.join(folder, name))}\n".encode())
    return h.hexdigest()


def hashes(files: dict) -> dict:
    return {"files": {k: panel.sha256(files[k]) for k in KEYS}, "code": code_hash()}


def agree(files: dict, s=SETTINGS) -> dict:
    """글·json·코드·구성안 대조와 내기 전 검사. 시세는 해시와 열 이름만 본다."""
    with open(files["rules_md"], encoding="utf-8") as f:
        text = f.read()
    out = rules.compare(text, _read(files["rules_json"]), _read(files["selected"]), s)
    if panel.sha256(files["data"]) != s["data"]["sha256"]:
        raise panel.DataError("자료 해시가 규칙과 다르다")
    panel.check_header(panel.header(files["data"]), s)
    return dict(out, submission=rules.check_submission(rules.candidate(s), s=s), trials=len(_read(files["trials"])["sharpes"]))


def check(files: dict, lock_path, s=SETTINGS) -> dict:
    """하나라도 다르면 Locked. 맞으면 잠금 내용과 떨어졌을 때 줄일지를 돌려준다."""
    if not lock_path or not os.path.isfile(lock_path):
        raise Locked("잠금 파일이 없다. 실제 시세로는 돌리지 않는다")
    lock = _read(lock_path)
    now, want = hashes(files), lock.get("files") or {}
    bad = [k for k in KEYS if want.get(k) != now["files"][k]] + (["code"] if lock.get("code") != now["code"] else [])
    if bad:
        raise Locked(f"잠근 것과 다르다: {', '.join(bad)}")
    if type(lock.get("new_trials")) is not int or lock["new_trials"] < 0:
        raise Locked("잠금 파일에 새로 본 횟수(new_trials)가 없다")
    if _read(files["rules_json"]).get("locked") is not True:
        raise Locked("규칙 json이 아직 초안이다(locked가 참이 아니다)")
    try:
        found = agree(files, s)
    except rules.RuleError as e:
        raise Locked(str(e)) from e
    return dict(lock, scaled_down=found["scaled_down"])


def open_locked(files: dict, lock_path, s=SETTINGS):
    """잠금이 맞을 때만 시세를 읽는다. (잠금, 자료)"""
    lock = check(files, lock_path, s)
    return lock, panel.load(files["data"], lock["files"]["data"], unlocked=True, s=s)
