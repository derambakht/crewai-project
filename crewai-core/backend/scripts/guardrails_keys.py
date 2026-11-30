"""RSA-2048 keys of the guardrails (excessive agency: signed tool grants, decisions, audit log).

    python scripts/guardrails_keys.py generate          # new key pair (refuses to overwrite)
    python scripts/guardrails_keys.py show              # key id, size, public key PEM
    python scripts/guardrails_keys.py rotate            # new pair; old public key kept in trusted/
    python scripts/guardrails_keys.py sign-test         # issue and verify a sample grant
    python scripts/guardrails_keys.py verify-audit      # check the signed, hash-chained audit log

The private key is encrypted with GUARDRAILS_KEY_PASSPHRASE when it is set
(backend/.env). Keys live in GUARDRAILS_KEYS_DIR (default backend/.guardrails/keys).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))
sys.stdout.reconfigure(encoding="utf-8")

from dotenv import load_dotenv  # noqa: E402

load_dotenv(BACKEND_DIR / ".env")
os.chdir(BACKEND_DIR)

from support_system.guardrails.agency import keys  # noqa: E402
from support_system.guardrails.agency.audit import verify_audit_log  # noqa: E402
from support_system.guardrails.agency.grants import sign_grant, verify_grant  # noqa: E402
from support_system.guardrails.config import get_settings  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["generate", "show", "rotate", "sign-test", "verify-audit"])
    args = parser.parse_args()
    s = get_settings()

    if args.command == "generate":
        pair = keys.generate_keys(s.keys_dir, s.key_passphrase)
        print(f"generated RSA-{pair.private_key.key_size} key {pair.kid} in {s.keys_dir}")
        print("encrypted with GUARDRAILS_KEY_PASSPHRASE" if s.key_passphrase else "WARNING: private key is not encrypted (set GUARDRAILS_KEY_PASSPHRASE)")
    elif args.command == "show":
        pair = keys.get_keys()
        print(f"key id      : {pair.kid}")
        print(f"algorithm   : RSA-{pair.public_key.key_size}, PS256 (RSASSA-PSS + SHA-256)")
        print(f"private key : {'present' if pair.private_key else 'absent (verify-only host)'}")
        print(f"trusted     : {', '.join(keys.trusted_public_keys(s.keys_dir, pair))}")
        print(pair.public_pem())
    elif args.command == "rotate":
        old = keys.get_keys()
        new = keys.rotate_keys(s.keys_dir, s.key_passphrase)
        keys.reset_key_cache()
        print(f"rotated {old.kid} -> {new.kid}; {old.kid} stays trusted for verifying old signatures")
    elif args.command == "sign-test":
        pair = keys.get_keys()
        grant = sign_grant(pair, {"run_id": "test", "crew": "FinanceCrew", "tools": ["get_student_payments"],
                                  "constraints": {"*": {"studentId": {"equals": 1}}}, "max_calls": 3, "risk": "read"}, 60)
        print(grant.token)
        print(json.dumps(verify_grant(grant.token, keys.trusted_public_keys(s.keys_dir, pair), run_id="test"), indent=1))
    elif args.command == "verify-audit":
        report = verify_audit_log()
        print(json.dumps(report, ensure_ascii=False, indent=1))
        return 0 if report["ok"] else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
