"""Signed identity tokens (HMAC-SHA256, compact JWS-like format: payload.signature).

The demo identity provider issues these tokens. In production, replace the issuer with an OIDC
provider (for example Microsoft Entra ID) and keep the claim names (sub, roles).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
import uuid


class TokenError(Exception):
    """Raised for any token that is malformed, tampered with, or expired."""


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64d(text: str) -> bytes:
    padding = "=" * (-len(text) % 4)
    try:
        return base64.urlsafe_b64decode(text + padding)
    except ValueError as exc:
        raise TokenError("malformed token") from exc


def issue_token(claims: dict, secret: str, ttl_seconds: int, now: float | None = None) -> str:
    issued = time.time() if now is None else now
    body = {**claims, "iat": int(issued), "exp": int(issued + ttl_seconds), "jti": uuid.uuid4().hex}
    payload = _b64e(json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8"))
    signature = hmac.new(secret.encode("utf-8"), payload.encode("ascii"), hashlib.sha256).digest()
    return f"{payload}.{_b64e(signature)}"


def verify_token(token: str, secret: str, now: float | None = None) -> dict:
    try:
        payload_b64, signature_b64 = token.split(".")
    except ValueError as exc:
        raise TokenError("malformed token") from exc

    expected = hmac.new(secret.encode("utf-8"), payload_b64.encode("ascii"), hashlib.sha256).digest()
    if not hmac.compare_digest(expected, _b64d(signature_b64)):
        raise TokenError("bad signature")

    try:
        claims = json.loads(_b64d(payload_b64))
    except (ValueError, TypeError) as exc:
        raise TokenError("malformed claims") from exc
    if not isinstance(claims, dict):
        raise TokenError("malformed claims")

    current = time.time() if now is None else now
    if current >= claims.get("exp", 0):
        raise TokenError("token expired")
    return claims
