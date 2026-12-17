"""Append-only, hash-chained audit log (JSON Lines).

Each record carries the SHA-256 of the previous record, so editing or
deleting any line breaks the chain from that point on. `verify` reports
the first broken record.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

GENESIS = "0" * 64


def _digest(rec: dict) -> str:
    body = {k: rec[k] for k in ("seq", "ts", "type", "payload", "prev")}
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def sha256_json(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


class AuditLog:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.seq, self.prev = 0, GENESIS
        if self.path.exists():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    rec = json.loads(line)
                    self.seq, self.prev = rec["seq"], rec["hash"]

    def append(self, type_: str, payload: dict) -> dict:
        rec = {"seq": self.seq + 1, "ts": datetime.now(UTC).isoformat(timespec="milliseconds"),
               "type": type_, "payload": payload, "prev": self.prev}
        rec["hash"] = _digest(rec)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
        self.seq, self.prev = rec["seq"], rec["hash"]
        return rec


def read(path: str | Path) -> list[dict]:
    return [json.loads(x) for x in Path(path).read_text(encoding="utf-8").splitlines() if x.strip()]


def verify(path: str | Path) -> tuple[bool, int | None, str]:
    """Return (ok, first_bad_seq, message)."""
    prev, expected_seq = GENESIS, 1
    for rec in read(path):
        if rec.get("seq") != expected_seq:
            return False, rec.get("seq"), f"sıra numarası bekleneni tutmuyor (beklenen {expected_seq})"
        if rec.get("prev") != prev:
            return False, rec["seq"], "önceki kaydın özeti tutmuyor (kayıt silinmiş veya araya eklenmiş)"
        if _digest(rec) != rec.get("hash"):
            return False, rec["seq"], "kaydın içeriği değiştirilmiş"
        prev, expected_seq = rec["hash"], expected_seq + 1
    return True, None, f"{expected_seq - 1} kayıt, zincir sağlam"
