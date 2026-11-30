"""RSA-signed tool grants (capability tokens) and detached record signatures.

A grant is a compact JWS (RFC 7515) signed with PS256 = RSASSA-PSS + SHA-256
(MGF1-SHA-256, 32-byte salt) - readable by any JWT library with the public key:

    header  {"alg": "PS256", "typ": "JWT", "kid": "<key fingerprint>"}
    claims  {
      "iss": "crewai-support/policy",   who granted it (the Flow, never an LLM)
      "aud": "tool-executor",           who may accept it (the tool hook)
      "jti": "<unique id>",  "iat", "nbf", "exp"  (short-lived: GUARDRAILS_GRANT_TTL)
      "run_id": "<chat run>",           bound to one request: cannot be replayed in another
      "crew": "FinanceCrew", "agent": "finance_analyst",
      "tools": ["local-mcp-5200__get_student_payments", ...],
      "constraints": {"*": {"studentId": {"equals": 3}}},
      "max_calls": 6,                   call budget of this grant
      "risk": "read"                    highest tool risk allowed (read < write < destructive)
    }

Detached signatures (`sign_record` / `verify_record`) protect other records the
same way: human review decisions and audit log entries.
"""

from __future__ import annotations

import base64
import json
import secrets
import time
from dataclasses import dataclass
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from support_system.guardrails.agency.keys import KeyPair

ISSUER = "crewai-support/policy"
AUDIENCE = "tool-executor"
ALG = "PS256"
_PSS = padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=32)
CLOCK_SKEW = 30


class GrantError(ValueError):
    pass


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64url_decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def canonical_json(data: Any) -> bytes:
    """Deterministic serialization: the same record always gives the same bytes."""
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str).encode("utf-8")


def _sign(private_key: rsa.RSAPrivateKey, data: bytes) -> bytes:
    return private_key.sign(data, _PSS, hashes.SHA256())


def _verify(public_key: rsa.RSAPublicKey, signature: bytes, data: bytes) -> bool:
    try:
        public_key.verify(signature, data, _PSS, hashes.SHA256())
        return True
    except InvalidSignature:
        return False


# ---------------------------------------------------------------------------
# grants (compact JWS)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class SignedGrant:
    token: str
    claims: dict[str, Any]

    @property
    def id(self) -> str:
        return self.claims["jti"]

    @property
    def tools(self) -> list[str]:
        return list(self.claims.get("tools") or [])

    def summary(self) -> dict[str, Any]:
        c = self.claims
        return {
            "jti": c["jti"], "crew": c.get("crew"), "agent": c.get("agent"), "tools": c.get("tools"),
            "constraints": c.get("constraints"), "max_calls": c.get("max_calls"), "risk": c.get("risk"),
            "exp": c.get("exp"), "kid": json.loads(b64url_decode(self.token.split(".")[0])).get("kid"),
        }


def sign_grant(keys: KeyPair, claims: dict[str, Any], ttl: int) -> SignedGrant:
    if keys.private_key is None:
        raise GrantError("this host has no private key: it can verify grants but not issue them")
    now = int(time.time())
    full = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "jti": secrets.token_hex(8),
        "iat": now,
        "nbf": now,
        "exp": now + int(ttl),
        **claims,
    }
    header = {"alg": ALG, "typ": "JWT", "kid": keys.kid}
    signing_input = f"{b64url(canonical_json(header))}.{b64url(canonical_json(full))}"
    signature = _sign(keys.private_key, signing_input.encode("ascii"))
    return SignedGrant(f"{signing_input}.{b64url(signature)}", full)


def verify_grant(
    token: str,
    public_keys: dict[str, rsa.RSAPublicKey],
    run_id: str | None = None,
    now: float | None = None,
) -> dict[str, Any]:
    """Return the claims of a valid grant, or raise GrantError (never trust an unverified token)."""
    try:
        h64, c64, s64 = token.split(".")
        header = json.loads(b64url_decode(h64))
        claims = json.loads(b64url_decode(c64))
        signature = b64url_decode(s64)
    except (ValueError, json.JSONDecodeError) as e:
        raise GrantError("malformed grant") from e
    if header.get("alg") != ALG:  # no "none", no algorithm confusion
        raise GrantError(f"unexpected algorithm {header.get('alg')!r}")
    key = public_keys.get(header.get("kid", ""))
    if key is None:
        raise GrantError("unknown signing key")
    if not _verify(key, signature, f"{h64}.{c64}".encode("ascii")):
        raise GrantError("invalid signature")
    now = time.time() if now is None else now
    if claims.get("iss") != ISSUER or claims.get("aud") != AUDIENCE:
        raise GrantError("wrong issuer or audience")
    if now + CLOCK_SKEW < claims.get("nbf", 0):
        raise GrantError("grant not valid yet")
    if now - CLOCK_SKEW > claims.get("exp", 0):
        raise GrantError("grant expired")
    if run_id is not None and claims.get("run_id") != run_id:
        raise GrantError("grant belongs to another request")
    return claims


# ---------------------------------------------------------------------------
# detached signatures (human decisions, audit entries)
# ---------------------------------------------------------------------------
def sign_record(keys: KeyPair, record: dict[str, Any]) -> str:
    if keys.private_key is None:
        raise GrantError("no private key")
    return f"{keys.kid}.{b64url(_sign(keys.private_key, canonical_json(record)))}"


def verify_record(public_keys: dict[str, rsa.RSAPublicKey], record: dict[str, Any], signature: str) -> bool:
    try:
        kid, sig = signature.split(".", 1)
    except (AttributeError, ValueError):
        return False
    key = public_keys.get(kid)
    return bool(key) and _verify(key, b64url_decode(sig), canonical_json(record))
