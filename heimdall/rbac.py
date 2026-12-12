"""Heimdall JWT & RBAC: emissão e verificação HS256 multi-tenant sem dependências externas.

Implementa validação estrita de assinatura HMAC-SHA256 em tempo constante, expiração (`exp`),
not-before (`nbf`), emissor (`iss`), isolamento por `tenant_id` e autorização por escopo RBAC.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from dataclasses import dataclass, field
from typing import Any

ROLE_SCOPES: dict[str, frozenset[str]] = {
    "viewer": frozenset({"events:read", "trends:read", "health:read"}),
    "analyst": frozenset({"events:read", "trends:read", "health:read", "memory:read"}),
    "editor": frozenset({"events:read", "events:write", "trends:read", "memory:read", "memory:write"}),
    "service": frozenset(
        {
            "events:read",
            "events:write",
            "trends:read",
            "memory:read",
            "memory:write",
            "evolution:propose",
        }
    ),
    "admin": frozenset({"*"}),
}


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(segment: str) -> bytes:
    padding = "=" * ((4 - len(segment) % 4) % 4)
    return base64.urlsafe_b64decode(segment + padding)


@dataclass(frozen=True, slots=True)
class TokenClaims:
    subject: str
    role: str
    tenant_id: str
    scopes: frozenset[str]
    issuer: str
    issued_at: int
    expires_at: int
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class RbacVerdict:
    allowed: bool
    reason: str
    claims: TokenClaims | None = None


def issue_signed_token(
    subject: str,
    role: str,
    *,
    secret: str | None = None,
    tenant_id: str = "default",
    scopes: list[str] | set[str] | None = None,
    ttl_seconds: int = 3600,
    issuer: str = "heimdall",
    extra_claims: dict[str, Any] | None = None,
) -> str:
    """Emite um JWT HS256 assinado com claims de papel, tenant e escopos RBAC."""
    signing_secret = secret or os.getenv("HEIMDALL_JWT_SECRET", "")
    if not signing_secret or len(signing_secret) < 16:
        raise ValueError("Defina um segredo JWT com pelo menos 16 caracteres (secret ou HEIMDALL_JWT_SECRET).")

    now = int(time.time())
    normalized_role = role.strip().lower()
    effective_scopes = sorted(
        set(scopes) if scopes is not None else set(ROLE_SCOPES.get(normalized_role, frozenset()))
    )

    header = {"alg": "HS256", "typ": "JWT"}
    payload: dict[str, Any] = {
        "sub": subject,
        "role": normalized_role,
        "tenant_id": tenant_id,
        "scopes": effective_scopes,
        "iss": issuer,
        "iat": now,
        "nbf": now,
        "exp": now + max(1, int(ttl_seconds)),
    }
    if extra_claims:
        for k, v in extra_claims.items():
            if k not in payload:
                payload[k] = v

    header_b64 = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    payload_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    sig = hmac.new(signing_secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{header_b64}.{payload_b64}.{_b64url_encode(sig)}"


def verify_jwt_rbac(
    token: str,
    required_scope: str,
    *,
    secret: str | None = None,
    expected_tenant_id: str | None = None,
    expected_issuer: str = "heimdall",
    now_ts: int | None = None,
) -> RbacVerdict:
    """Valida assinatura HS256, janela temporal, tenant e escopo RBAC de um JWT."""
    signing_secret = secret or os.getenv("HEIMDALL_JWT_SECRET", "")
    if not signing_secret:
        return RbacVerdict(allowed=False, reason="missing_jwt_secret")

    raw_token = (token or "").strip()
    if raw_token.lower().startswith("bearer "):
        raw_token = raw_token[7:].strip()

    parts = raw_token.split(".")
    if len(parts) != 3:
        return RbacVerdict(allowed=False, reason="malformed_token")

    header_b64, payload_b64, sig_b64 = parts
    try:
        header = json.loads(_b64url_decode(header_b64).decode("utf-8"))
        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
        provided_sig = _b64url_decode(sig_b64)
    except Exception:
        return RbacVerdict(allowed=False, reason="invalid_token_encoding")

    if header.get("alg") != "HS256":
        return RbacVerdict(allowed=False, reason="unsupported_algorithm")

    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    expected_sig = hmac.new(signing_secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    if not hmac.compare_digest(expected_sig, provided_sig):
        return RbacVerdict(allowed=False, reason="invalid_signature")

    current_ts = int(now_ts if now_ts is not None else time.time())
    exp = int(payload.get("exp", 0))
    nbf = int(payload.get("nbf", 0))
    if exp <= current_ts:
        return RbacVerdict(allowed=False, reason="token_expired")
    if nbf > current_ts + 5:
        return RbacVerdict(allowed=False, reason="token_not_yet_valid")

    issuer = str(payload.get("iss", ""))
    if expected_issuer and issuer != expected_issuer:
        return RbacVerdict(allowed=False, reason="invalid_issuer")

    tenant_id = str(payload.get("tenant_id", ""))
    if expected_tenant_id and tenant_id != expected_tenant_id:
        return RbacVerdict(allowed=False, reason="tenant_mismatch")

    role = str(payload.get("role", "")).lower()
    raw_scopes = payload.get("scopes", [])
    scopes = frozenset(str(s) for s in raw_scopes) if isinstance(raw_scopes, list) else frozenset()
    claims = TokenClaims(
        subject=str(payload.get("sub", "")),
        role=role,
        tenant_id=tenant_id,
        scopes=scopes,
        issuer=issuer,
        issued_at=int(payload.get("iat", 0)),
        expires_at=exp,
        extra={
            k: v
            for k, v in payload.items()
            if k not in {"sub", "role", "tenant_id", "scopes", "iss", "iat", "nbf", "exp"}
        },
    )

    if "*" in scopes or required_scope in scopes:
        return RbacVerdict(allowed=True, reason="authorized", claims=claims)

    return RbacVerdict(
        allowed=False,
        reason=f"missing_scope:{required_scope}",
        claims=claims,
    )
