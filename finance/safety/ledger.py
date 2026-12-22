"""해시 사슬 장부와 정지 스위치 (설계안 v4 5.5.2).

기록은 추가만 한다. 각 기록은 앞 기록의 해시를 품는다. 현재 상태는 따로 저장하지 않고
기록을 처음부터 다시 읽어 만든다. 기록이 빠지거나 바뀌면 replay가 거부한다.
정지 스위치(control.json)는 실행 코드가 매번 먼저 읽는다. 재개는 Jay만 한다(resume에 승인 근거를 남김).
"""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone

GENESIS = "0" * 64


class LedgerError(Exception):
    pass


class Halted(Exception):
    pass


def _canon(obj) -> bytes:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _hash(body: dict) -> str:
    return hashlib.sha256(_canon(body)).hexdigest()


class Ledger:
    def __init__(self, root: str):
        self.root = root
        self.dir = os.path.join(root, "records")
        os.makedirs(self.dir, exist_ok=True)
        self.control = os.path.join(root, "control.json")
        self.head = os.path.join(root, "head.json")   # 마지막 기록의 번호와 해시. 끝 기록이 지워진 것을 잡는다
        if not self._files() and not os.path.exists(self.control):
            with open(self.control, "w", encoding="utf-8") as f:
                json.dump({"halted": False}, f)

    # ---- 정지 스위치 ----
    def is_halted(self) -> bool:
        if not os.path.exists(self.control):
            return True   # 기록은 있는데 스위치 파일이 사라졌으면 정지로 본다
        with open(self.control, encoding="utf-8") as f:
            return bool(json.load(f).get("halted"))

    def halt(self, reason: str):
        with open(self.control, "w", encoding="utf-8") as f:
            json.dump({"halted": True, "reason": reason,
                       "at": datetime.now(timezone.utc).isoformat()}, f, ensure_ascii=False)

    def resume(self, approval_ref: str):
        """approval_ref: Jay의 재개 승인 기록 위치(예: 승인 기록 파일 id). 비어 있으면 거부."""
        if not approval_ref or not approval_ref.strip():
            raise LedgerError("resume needs Jay's approval reference")
        with open(self.control, "w", encoding="utf-8") as f:
            json.dump({"halted": False, "resumed_by": approval_ref,
                       "at": datetime.now(timezone.utc).isoformat()}, f, ensure_ascii=False)

    # ---- 기록 ----
    @staticmethod
    def _write(path, obj):
        """다 쓴 뒤 이름을 바꾼다. 쓰다가 멈춰도 반쪽 파일이 남지 않는다."""
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, sort_keys=True)
        os.replace(path + ".tmp", path)

    def _files(self):
        return sorted(n for n in os.listdir(self.dir) if n.endswith(".json"))

    def replay(self) -> list[dict]:
        prev, out = GENESIS, []
        for i, name in enumerate(self._files()):
            if name != f"{i:08d}.json":
                raise LedgerError(f"gap or reorder at {name}")
            with open(os.path.join(self.dir, name), encoding="utf-8") as f:
                rec = json.load(f)
            body = {k: v for k, v in rec.items() if k != "hash"}
            if rec.get("prev") != prev or _hash(body) != rec.get("hash"):
                raise LedgerError(f"chain broken at {name}")
            prev = rec["hash"]
            out.append(rec)
        if os.path.exists(self.head):
            with open(self.head, encoding="utf-8") as f:
                h = json.load(f)
            if len(out) <= h["seq"] or out[h["seq"]]["hash"] != h["hash"]:
                raise LedgerError("records missing at the end")
        return out

    def append(self, kind: str, payload: dict) -> dict:
        """정지 상태면 기록 대신 Halted. 기록 전 사슬 전체를 검증한다."""
        if self.is_halted():
            raise Halted("ledger halted")
        chain = self.replay()
        prev = chain[-1]["hash"] if chain else GENESIS
        body = {"seq": len(chain), "kind": kind, "payload": payload, "prev": prev,
                "at": datetime.now(timezone.utc).isoformat()}
        rec = dict(body, hash=_hash(body))
        path = os.path.join(self.dir, f"{len(chain):08d}.json")
        if os.path.exists(path):   # 덮어쓰기 금지
            raise LedgerError(f"record exists: {path}")
        self._write(path, rec)
        self._write(self.head, {"seq": rec["seq"], "hash": rec["hash"]})
        return rec


def run_step(ledger: Ledger, kind: str, fn, *args, **kw):
    """실행 단위: 정지 확인 → 실행 → 기록. 실행 중 오류가 나면 스스로 정지한다."""
    if ledger.is_halted():
        raise Halted("ledger halted")
    try:
        result = fn(*args, **kw)
    except Exception as e:
        ledger.halt(f"error in {kind}: {type(e).__name__}: {e}")
        raise
    ledger.append(kind, {"result": result})
    return result


def reconcile(ledger_positions: dict, broker_positions: dict, ledger: Ledger, tol: float = 1e-9):
    """증권사 장부와 기록이 다르면 고치지 않고 정지한다."""
    keys = set(ledger_positions) | set(broker_positions)
    diffs = {k: (ledger_positions.get(k, 0), broker_positions.get(k, 0)) for k in keys
             if abs(float(ledger_positions.get(k, 0)) - float(broker_positions.get(k, 0))) > tol}
    if diffs:
        ledger.halt(f"reconciliation mismatch: {sorted(diffs)}")
    return diffs
