"""Local credential vault helpers.

The project stores credentials in SQLite, so values should never sit in the
database as plain JSON. This module provides a small authenticated sealing
format using only the Python standard library:

    vault:v1:<nonce>:<ciphertext>:<signature>

It is intentionally compact for local-first use. For multi-user production
deployments, swap this module for a managed secrets backend or a dedicated
cryptography package such as Fernet/KMS-backed encryption.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
from typing import Any

from config import get_settings

PREFIX = "vault:v1"


def _b64e(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _b64d(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


def _secret_key() -> bytes:
    secret = get_settings().credentials_secret
    return hashlib.sha256(secret.encode("utf-8")).digest()


def _keystream(key: bytes, nonce: bytes, size: int) -> bytes:
    out = bytearray()
    counter = 0
    while len(out) < size:
        counter_bytes = counter.to_bytes(4, "big")
        out.extend(hmac.new(key, nonce + counter_bytes, hashlib.sha256).digest())
        counter += 1
    return bytes(out[:size])


def seal_json(data: dict[str, Any]) -> dict[str, str]:
    """Return an authenticated encrypted wrapper for a JSON object."""
    raw = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    key = _secret_key()
    nonce = secrets.token_bytes(16)
    stream = _keystream(key, nonce, len(raw))
    cipher = bytes(a ^ b for a, b in zip(raw, stream))
    nonce_s = _b64e(nonce)
    cipher_s = _b64e(cipher)
    signed = f"{PREFIX}:{nonce_s}:{cipher_s}".encode("ascii")
    sig = hmac.new(key, signed, hashlib.sha256).digest()
    return {"sealed": f"{PREFIX}:{nonce_s}:{cipher_s}:{_b64e(sig)}"}


def open_json(stored: dict[str, Any]) -> dict[str, Any]:
    """Open a sealed JSON object, with legacy plain JSON fallback."""
    sealed = stored.get("sealed") if isinstance(stored, dict) else None
    if not isinstance(sealed, str) or not sealed.startswith(f"{PREFIX}:"):
        return stored

    try:
        _, version, nonce_s, cipher_s, sig_s = sealed.split(":", 4)
    except ValueError as exc:
        raise ValueError("Invalid credential vault payload.") from exc
    if f"vault:{version}" != PREFIX:
        raise ValueError("Unsupported credential vault version.")

    key = _secret_key()
    signed = f"{PREFIX}:{nonce_s}:{cipher_s}".encode("ascii")
    expected = hmac.new(key, signed, hashlib.sha256).digest()
    if not hmac.compare_digest(expected, _b64d(sig_s)):
        raise ValueError("Credential vault signature check failed.")

    nonce = _b64d(nonce_s)
    cipher = _b64d(cipher_s)
    stream = _keystream(key, nonce, len(cipher))
    raw = bytes(a ^ b for a, b in zip(cipher, stream))
    return json.loads(raw.decode("utf-8"))


def redact_json(data: dict[str, Any]) -> dict[str, Any]:
    """Mask sensitive-looking values before returning credentials to the UI."""
    masked: dict[str, Any] = {}
    for key, val in data.items():
        if any(term in key.lower() for term in ["token", "key", "secret", "password", "url"]):
            val_str = str(val)
            masked[key] = val_str[:3] + "********" if len(val_str) > 6 else "********"
        else:
            masked[key] = val
    return masked
