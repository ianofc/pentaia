"""Heimdall: camada central de segurança para Lyv e projetos relacionados."""

from .audit import AuditLogger, SecurityEvent
from .auth import PasswordGuard, hash_token, verify_token
from .config import HeimdallSettings
from .distributed import DistributedLimitResult, DistributedRateLimiter, RedisAuditSink
from .health import ServiceStatus, build_security_health
from .integration import attach_heimdall, heimdall_enabled, settings_from_env
from .integrity import EndpointGuard, EndpointPolicy
from .middleware import HeimdallMiddleware
from .rate_limit import SlidingWindowRateLimiter
from .rbac import RbacVerdict, TokenClaims, issue_signed_token, verify_jwt_rbac
from .sanitizer import (
    CrudValidationResult,
    HeimdallSanitizer,
    HeimdallSanitizerProtocol,
    SanitizationReport,
    sanitize_payload,
    sanitize_text,
    validate_crud_operation,
)
from .threats import ThreatDetector, ThreatVerdict

__all__ = [
    "AuditLogger",
    "SecurityEvent",
    "PasswordGuard",
    "hash_token",
    "verify_token",
    "HeimdallSettings",
    "ServiceStatus",
    "build_security_health",
    "attach_heimdall",
    "heimdall_enabled",
    "settings_from_env",
    "EndpointGuard",
    "EndpointPolicy",
    "HeimdallMiddleware",
    "SlidingWindowRateLimiter",
    "DistributedLimitResult",
    "DistributedRateLimiter",
    "RedisAuditSink",
    "RbacVerdict",
    "TokenClaims",
    "issue_signed_token",
    "verify_jwt_rbac",
    "CrudValidationResult",
    "HeimdallSanitizer",
    "HeimdallSanitizerProtocol",
    "SanitizationReport",
    "sanitize_payload",
    "sanitize_text",
    "validate_crud_operation",
    "ThreatDetector",
    "ThreatVerdict",
]
