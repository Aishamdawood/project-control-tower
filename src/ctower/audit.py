"""A tamper-evident audit log: each entry's hash covers its content and the previous entry's hash.

Entries hold only strings, integers, booleans, lists and dicts (no floats), so the canonical JSON is
identical in every language and the chain can be verified in a browser as well as in Python.
"""

from __future__ import annotations

import hashlib
import json

GENESIS = "0" * 64


def canon(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _check(obj) -> None:
    if isinstance(obj, float):
        raise TypeError("audit data must not contain floats; format them as strings")
    if isinstance(obj, dict):
        for v in obj.values():
            _check(v)
    elif isinstance(obj, list):
        for v in obj:
            _check(v)


def entry_hash(entry: dict) -> str:
    body = {k: v for k, v in entry.items() if k != "hash"}
    return hashlib.sha256(canon(body).encode("utf-8")).hexdigest()


class AuditLog:
    def __init__(self) -> None:
        self.entries: list[dict] = []

    def append(self, actor: str, event: str, data: dict | None = None) -> dict:
        data = data or {}
        _check(data)
        entry = {"seq": len(self.entries), "actor": actor, "event": event, "data": data,
                 "prev": self.entries[-1]["hash"] if self.entries else GENESIS}  # fmt: skip
        entry["hash"] = entry_hash(entry)
        self.entries.append(entry)
        return entry

    @staticmethod
    def verify(entries: list[dict]) -> tuple[bool, int | None]:
        """Return ``(True, None)`` if intact, else ``(False, index_of_first_bad_entry)``."""
        prev = GENESIS
        for i, e in enumerate(entries):
            if e.get("prev") != prev or e.get("hash") != entry_hash(e):
                return False, i
            prev = e["hash"]
        return True, None
