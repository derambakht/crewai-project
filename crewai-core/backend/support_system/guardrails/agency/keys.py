"""RSA-2048 key pair of the guardrail policy engine.

Why asymmetric keys (and not a shared HMAC secret)?
    The component that *grants* authority (the Flow's policy code) holds the
    private key; everything that only has to *check* authority - the tool
    hook, an auditor, the MCP hub or another service - gets the public key.
    A verifier can therefore never mint a grant, and a leaked public key is
    harmless. The same key signs human review decisions and audit entries
    (non-repudiation: who approved what, and the log cannot be edited
    silently).

Files (GUARDRAILS_KEYS_DIR, default backend/.guardrails/keys - git-ignored):
    private_key.pem   PKCS#8, encrypted with GUARDRAILS_KEY_PASSPHRASE when set
    public_key.pem    SubjectPublicKeyInfo
    trusted/*.pem     older public keys still accepted for verification (rotation)

Generated automatically on first use; `python scripts/guardrails_keys.py`
generates / shows / rotates them explicitly.
"""

from __future__ import annotations

import hashlib
import os
import threading
from dataclasses import dataclass
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

KEY_SIZE = 2048
PUBLIC_EXPONENT = 65537
PRIVATE_FILE = "private_key.pem"
PUBLIC_FILE = "public_key.pem"


class KeyError_(RuntimeError):
    pass


@dataclass(frozen=True)
class KeyPair:
    private_key: rsa.RSAPrivateKey | None
    public_key: rsa.RSAPublicKey
    kid: str

    def public_pem(self) -> str:
        return public_pem(self.public_key)


def public_pem(key: rsa.RSAPublicKey) -> str:
    return key.public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    ).decode("ascii")


def key_id(public_key: rsa.RSAPublicKey) -> str:
    """SHA-256 fingerprint of the DER public key (first 16 hex chars)."""
    der = public_key.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    return hashlib.sha256(der).hexdigest()[:16]


def _check_size(key: rsa.RSAPublicKey | rsa.RSAPrivateKey, path: Path) -> None:
    if key.key_size < KEY_SIZE:
        raise KeyError_(f"{path} is a {key.key_size}-bit key; at least {KEY_SIZE} bits are required")


def generate_keys(keys_dir: Path, passphrase: str = "", overwrite: bool = False) -> KeyPair:
    keys_dir.mkdir(parents=True, exist_ok=True)
    priv_path, pub_path = keys_dir / PRIVATE_FILE, keys_dir / PUBLIC_FILE
    if priv_path.exists() and not overwrite:
        raise KeyError_(f"{priv_path} already exists (use rotate)")
    private = rsa.generate_private_key(public_exponent=PUBLIC_EXPONENT, key_size=KEY_SIZE)
    encryption = (
        serialization.BestAvailableEncryption(passphrase.encode("utf-8"))
        if passphrase
        else serialization.NoEncryption()
    )
    pem = private.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, encryption)
    tmp = priv_path.with_suffix(".tmp")
    tmp.write_bytes(pem)
    try:
        os.chmod(tmp, 0o600)  # owner only (best effort on Windows)
    except OSError:
        pass
    tmp.replace(priv_path)
    pub_path.write_text(public_pem(private.public_key()), encoding="ascii")
    return KeyPair(private, private.public_key(), key_id(private.public_key()))


def load_keys(keys_dir: Path, passphrase: str = "") -> KeyPair:
    priv_path, pub_path = keys_dir / PRIVATE_FILE, keys_dir / PUBLIC_FILE
    private = None
    if priv_path.exists():
        try:
            private = serialization.load_pem_private_key(
                priv_path.read_bytes(), password=passphrase.encode("utf-8") if passphrase else None
            )
        except (TypeError, ValueError) as e:
            raise KeyError_(f"cannot load {priv_path}: wrong or missing GUARDRAILS_KEY_PASSPHRASE ({e})") from e
        if not isinstance(private, rsa.RSAPrivateKey):
            raise KeyError_(f"{priv_path} is not an RSA key")
        _check_size(private, priv_path)
        public = private.public_key()
    elif pub_path.exists():  # verify-only deployment (no private key on this host)
        public = serialization.load_pem_public_key(pub_path.read_bytes())
        if not isinstance(public, rsa.RSAPublicKey):
            raise KeyError_(f"{pub_path} is not an RSA key")
        _check_size(public, pub_path)
    else:
        raise FileNotFoundError(priv_path)
    return KeyPair(private, public, key_id(public))


def rotate_keys(keys_dir: Path, passphrase: str = "") -> KeyPair:
    """New key pair; the old public key moves to trusted/ so old signatures still verify."""
    current = load_keys(keys_dir, passphrase)
    trusted = keys_dir / "trusted"
    trusted.mkdir(exist_ok=True)
    (trusted / f"{current.kid}.pem").write_text(current.public_pem(), encoding="ascii")
    return generate_keys(keys_dir, passphrase, overwrite=True)


def trusted_public_keys(keys_dir: Path, current: KeyPair) -> dict[str, rsa.RSAPublicKey]:
    keys = {current.kid: current.public_key}
    for path in sorted((keys_dir / "trusted").glob("*.pem")) if (keys_dir / "trusted").exists() else []:
        try:
            pub = serialization.load_pem_public_key(path.read_bytes())
        except ValueError:
            continue
        if isinstance(pub, rsa.RSAPublicKey) and pub.key_size >= KEY_SIZE:
            keys[key_id(pub)] = pub
    return keys


_cache: dict[str, KeyPair] = {}
_lock = threading.Lock()


def get_keys() -> KeyPair:
    """Process-wide key pair (created on first use)."""
    from support_system.guardrails.config import get_settings

    s = get_settings()
    cache_key = str(s.keys_dir.resolve())
    with _lock:
        if cache_key not in _cache:
            try:
                pair = load_keys(s.keys_dir, s.key_passphrase)
            except FileNotFoundError:
                pair = generate_keys(s.keys_dir, s.key_passphrase)
            _cache[cache_key] = pair
        return _cache[cache_key]


def reset_key_cache() -> None:
    with _lock:
        _cache.clear()
