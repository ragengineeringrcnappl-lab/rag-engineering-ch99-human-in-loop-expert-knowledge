"""Identity agent. Verifies the bearer token issued by the control plane and checks roles.

The token is HMAC-signed with IDENTITY_SECRET, which both services share. Production replaces the
issuer with an OIDC provider and keeps the `sub` and `roles` claim names.
"""

from __future__ import annotations

from fastapi import HTTPException

from app.security.tokens import TokenError, verify_token


def bearer_token(authorization: str | None) -> str:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="missing bearer token")
    return authorization[len("Bearer "):]


def verify_claims(authorization: str | None, secret: str) -> dict:
    token = bearer_token(authorization)
    try:
        claims = verify_token(token, secret)
    except TokenError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    if not claims.get("sub"):
        raise HTTPException(status_code=401, detail="token has no subject")
    return claims


def has_any_role(claims: dict, *roles: str) -> bool:
    return any(role in claims.get("roles", []) for role in roles)


def require_roles(claims: dict, *roles: str) -> dict:
    if not has_any_role(claims, *roles):
        raise HTTPException(status_code=403, detail=f"one of roles {list(roles)} is required")
    return claims
