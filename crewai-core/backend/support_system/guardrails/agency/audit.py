"""Tamper-evident audit log of agency decisions (grants issued, tool calls allowed/denied,
human decisions).

Each line of data/guardrails/audit.jsonl is

    {"ts":..., "event":..., "run_id":..., ..., "prev": "<hash of the previous line>",
     "hash": "<sha256 of this entry without hash/sig>", "sig": "<kid>.<RSA-PSS signature of hash>"}

The hash chain makes deleting or reordering lines detectable; the signature
makes editing a line (and recomputing the chain) impossible without the
private key. `verify_audit_log()` (and scripts/guardrails_keys.py verify-audit)
checks the whole file.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from pathlib import Path
from typing import Any

from support_system.guardrails.agency.grants import canonical_json, sign_record, verify_record
from support_system.guardrails.agency.keys import get_keys, trusted_public_keys
from support_system.guardrails.config import get_settings

_lock = threading.Lock()
_last_hash: dict[str, str] = {}
GENESIS = "0" * 64


def _tail_hash(path: Path) -> str:
    if str(path) in _last_hash:
        return _last_hash[str(path)]
    last = GENESIS
    if path.exists():
        with path.open("rb") as f:
            try:
                f.seek(-8192, 2)
            except OSError:
                f.seek(0)
            lines = [ln for ln in f.read().splitlines() if ln.strip()]
        if lines:
            try:
                last = json.loads(lines[-1]).get("hash", GENESIS)
            except json.JSONDecodeError:
                last = GENESIS
    _last_hash[str(path)] = last
    return last


def audit(event: str, **fields: Any) -> dict[str, Any] | None:
    """Append one signed entry; never raises (auditing must not break the chat)."""
    try:
        path = get_settings().audit_file
        keys = get_keys()
        with _lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            entry: dict[str, Any] = {"ts": round(time.time(), 3), "event": event, **fields, "prev": _tail_hash(path)}
            digest = hashlib.sha256(canonical_json(entry)).hexdigest()
            entry["hash"] = digest
            entry["sig"] = sign_record(keys, {"hash": digest})
            with path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")
            _last_hash[str(path)] = digest
            return entry
    except Exception as e:  # noqa: BLE001
        print(f"[guardrails] audit write failed: {e}")
        return None


def verify_audit_log(path: Path | None = None) -> dict[str, Any]:
    s = get_settings()
    path = path or s.audit_file
    keys = get_keys()
    public = trusted_public_keys(s.keys_dir, keys)
    report: dict[str, Any] = {"file": str(path), "entries": 0, "ok": True, "errors": []}
    if not path.exists():
        return report
    prev = GENESIS
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        report["entries"] += 1
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            report["errors"].append(f"line {n}: not JSON")
            continue
        digest, sig = entry.pop("hash", None), entry.pop("sig", None)
        if entry.get("prev") != prev:
            report["errors"].append(f"line {n}: chain broken (a line before it was removed, added or reordered)")
        if hashlib.sha256(canonical_json(entry)).hexdigest() != digest:
            report["errors"].append(f"line {n}: content changed")
        elif not verify_record(public, {"hash": digest}, sig or ""):
            report["errors"].append(f"line {n}: invalid signature")
        prev = digest or prev
    report["ok"] = not report["errors"]
    return report
