"""Heimdall Sanitizer: blindagem de PII/LGPD, redação de segredos e guarda CRUD.

Complementa `heimdall.sanitization.redact` oferecendo sanitização profunda de
payloads e texto livre (CPF, CNPJ, e-mail, telefone BR, cartão de crédito,
tokens/JWT/API keys) e validação Zero-Trust de operações CRUD contra SQLi,
NoSQLi, path traversal e exclusões destrutivas sem filtro.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, runtime_checkable

from .sanitization import MASK, redact

CrudOperation = Literal["CREATE", "READ", "UPDATE", "DELETE"]

DEFAULT_SENSITIVE_FIELDS: frozenset[str] = frozenset(
    {
        "password",
        "passwd",
        "pwd",
        "secret",
        "token",
        "access_token",
        "refresh_token",
        "api_key",
        "apikey",
        "authorization",
        "cookie",
        "private_key",
        "client_secret",
        "cpf",
        "cnpj",
        "credit_card",
        "card_number",
        "cvv",
        "ssn",
    }
)

DEFAULT_ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    "viewer": frozenset({"READ"}),
    "analyst": frozenset({"READ"}),
    "editor": frozenset({"CREATE", "READ", "UPDATE"}),
    "service": frozenset({"CREATE", "READ", "UPDATE"}),
    "admin": frozenset({"CREATE", "READ", "UPDATE", "DELETE"}),
}

_CPF_RE = re.compile(r"\b\d{3}\.\d{3}\.\d{3}-\d{2}\b")
_CNPJ_RE = re.compile(r"\b\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}\b")
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_BR_RE = re.compile(r"(?<!\w)(?:\+55\s?)?(?:\(?\d{2}\)?\s?)(?:9\d{4}|\d{4})-?\d{4}\b")
_CREDIT_CARD_RE = re.compile(r"\b(?:\d[ -]?){13,19}\b")
_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b")
_BEARER_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{12,}\b")
_API_KEY_RE = re.compile(
    r"\b(?:AIza[0-9A-Za-z_-]{35}|ghp_[A-Za-z0-9]{36}|AKIA[0-9A-Z]{16}|sk-[A-Za-z0-9]{20,})\b"
)
_IPV4_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")

_SQLI_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("sql_injection_drop_or_truncate", re.compile(r"(?i)\b(?:drop|truncate)\s+table\b")),
    ("sql_injection_union_select", re.compile(r"(?i)\bunion\s+(?:all\s+)?select\b")),
    ("sql_injection_tautology", re.compile(r"(?i)(?:'|\")\s*or\s+['\"]?1['\"]?\s*=\s*['\"]?1")),
    ("sql_injection_comment_termination", re.compile(r"(?i)(?:'|\")\s*;\s*--")),
)

_NOSQL_DANGEROUS_KEYS: frozenset[str] = frozenset(
    {"$where", "$ne", "$gt", "$gte", "$lt", "$lte", "$regex", "$expr", "$function"}
)

_PATH_TRAVERSAL_RE = re.compile(r"(?:\.\./|\.\.\\)")


def _passes_luhn(raw_digits: str) -> bool:
    digits = [int(ch) for ch in raw_digits if ch.isdigit()]
    if not (13 <= len(digits) <= 19):
        return False
    checksum = 0
    parity = len(digits) % 2
    for idx, digit in enumerate(digits):
        val = digit * 2 if idx % 2 == parity else digit
        if val > 9:
            val -= 9
        checksum += val
    return checksum % 10 == 0


@dataclass(slots=True)
class SanitizationReport:
    """Resultado estruturado da sanitização Heimdall sobre um payload ou texto."""

    sanitized_data: Any
    redacted_fields: list[str] = field(default_factory=list)
    pii_findings: list[str] = field(default_factory=list)
    secrets_redacted: int = 0
    blocked: bool = False
    block_reasons: list[str] = field(default_factory=list)


@dataclass(slots=True)
class CrudValidationResult:
    """Veredicto do guarda CRUD Heimdall para operações de leitura/escrita."""

    allowed: bool
    operation: str
    resource: str
    reasons: list[str] = field(default_factory=list)


@runtime_checkable
class HeimdallSanitizerProtocol(Protocol):
    """Interface formal do Pilar Heimdall (sanitização PII/LGPD e guarda CRUD)."""

    def sanitize_text(self, text: str) -> tuple[str, list[str]]: ...

    def sanitize_payload(
        self,
        payload: dict[str, Any],
        *,
        extra_sensitive_fields: set[str] | None = None,
    ) -> SanitizationReport: ...

    def validate_crud_operation(
        self,
        operation: CrudOperation,
        resource: str,
        payload: dict[str, Any] | None = None,
        *,
        actor_role: str = "service",
        allow_destructive: bool = False,
    ) -> CrudValidationResult: ...


class HeimdallSanitizer:
    """Sanitizador LGPD/PII, redator de segredos e validador de integridade CRUD."""

    def __init__(
        self,
        *,
        sensitive_fields: set[str] | frozenset[str] | None = None,
        role_permissions: dict[str, frozenset[str]] | None = None,
        redact_ipv4: bool = False,
        block_on_injection: bool = True,
    ) -> None:
        base_fields = set(DEFAULT_SENSITIVE_FIELDS)
        if sensitive_fields:
            base_fields.update(field_name.lower() for field_name in sensitive_fields)
        self.sensitive_fields = frozenset(base_fields)
        self.role_permissions = role_permissions or DEFAULT_ROLE_PERMISSIONS
        self.redact_ipv4 = redact_ipv4
        self.block_on_injection = block_on_injection

    def sanitize_text(self, text: str) -> tuple[str, list[str]]:
        """Mascara PII (CPF, CNPJ, e-mail, telefone BR, cartão) e segredos em texto livre."""
        if not text:
            return text, []

        findings: list[str] = []
        sanitized = text

        def _replace(pattern: re.Pattern[str], label: str, mask_token: str) -> None:
            nonlocal sanitized
            updated, count = pattern.subn(mask_token, sanitized)
            if count > 0:
                sanitized = updated
                if label not in findings:
                    findings.append(label)

        _replace(_JWT_RE, "jwt", "[REDACTED_JWT]")
        _replace(_BEARER_RE, "bearer_token", "Bearer [REDACTED_TOKEN]")
        _replace(_API_KEY_RE, "api_key", "[REDACTED_API_KEY]")
        _replace(_CNPJ_RE, "cnpj", "[REDACTED_CNPJ]")
        _replace(_CPF_RE, "cpf", "[REDACTED_CPF]")
        _replace(_EMAIL_RE, "email", "[REDACTED_EMAIL]")
        _replace(_PHONE_BR_RE, "phone_br", "[REDACTED_PHONE]")

        def _mask_card(match: re.Match[str]) -> str:
            raw = match.group(0)
            if _passes_luhn(raw):
                if "credit_card" not in findings:
                    findings.append("credit_card")
                return "[REDACTED_CARD]"
            return raw

        sanitized = _CREDIT_CARD_RE.sub(_mask_card, sanitized)

        if self.redact_ipv4:
            _replace(_IPV4_RE, "ipv4", "[REDACTED_IP]")

        return sanitized, findings

    def detect_threats(self, data: Any, *, path: str = "") -> list[str]:
        """Inspeciona estruturas aninhadas em busca de SQLi, NoSQLi e path traversal."""
        reasons: list[str] = []
        if isinstance(data, Mapping):
            for key, value in data.items():
                key_str = str(key)
                child_path = f"{path}.{key_str}" if path else key_str
                if key_str in _NOSQL_DANGEROUS_KEYS:
                    reasons.append(f"nosql_injection_operator:{child_path}")
                reasons.extend(self.detect_threats(value, path=child_path))
        elif isinstance(data, Sequence) and not isinstance(data, (str, bytes, bytearray)):
            for idx, item in enumerate(data):
                child_path = f"{path}[{idx}]" if path else f"[{idx}]"
                reasons.extend(self.detect_threats(item, path=child_path))
        elif isinstance(data, str):
            for label, pattern in _SQLI_PATTERNS:
                if pattern.search(data):
                    reasons.append(f"{label}:{path or 'text'}")
            if _PATH_TRAVERSAL_RE.search(data):
                reasons.append(f"path_traversal:{path or 'text'}")
        return reasons

    def sanitize_payload(
        self,
        payload: dict[str, Any],
        *,
        extra_sensitive_fields: set[str] | None = None,
    ) -> SanitizationReport:
        """Sanitiza recursivamente campos sensíveis, PII e segredos em um dicionário."""
        effective_fields = set(self.sensitive_fields)
        if extra_sensitive_fields:
            effective_fields.update(field_name.lower() for field_name in extra_sensitive_fields)

        threats = self.detect_threats(payload) if self.block_on_injection else []
        redacted_fields: list[str] = []
        pii_findings: list[str] = []
        secrets_count = 0

        def _walk(node: Any, path: str) -> Any:
            nonlocal secrets_count
            if isinstance(node, Mapping):
                result: dict[str, Any] = {}
                for raw_key, raw_value in node.items():
                    key_str = str(raw_key)
                    child_path = f"{path}.{key_str}" if path else key_str
                    if key_str.lower() in effective_fields:
                        result[key_str] = MASK
                        redacted_fields.append(child_path)
                        secrets_count += 1
                    else:
                        result[key_str] = _walk(raw_value, child_path)
                return result

            if isinstance(node, Sequence) and not isinstance(node, (str, bytes, bytearray)):
                return [_walk(item, f"{path}[{idx}]") for idx, item in enumerate(node)]

            if isinstance(node, str):
                cleaned, findings = self.sanitize_text(node)
                if findings:
                    if path:
                        redacted_fields.append(path)
                    for item in findings:
                        if item not in pii_findings:
                            pii_findings.append(item)
                        if item in {"jwt", "bearer_token", "api_key"}:
                            secrets_count += 1
                return cleaned

            return node

        # Garante compatibilidade com `heimdall.sanitization.redact` como primeira linha
        pre_redacted = redact(payload, effective_fields)
        # Re-percorre a estrutura original para registrar os caminhos exatos e redigir PII textual
        sanitized = _walk(payload, "")
        if isinstance(pre_redacted, Mapping) and not isinstance(sanitized, Mapping):
            sanitized = dict(pre_redacted)

        return SanitizationReport(
            sanitized_data=sanitized,
            redacted_fields=sorted(set(redacted_fields)),
            pii_findings=pii_findings,
            secrets_redacted=secrets_count,
            blocked=bool(threats),
            block_reasons=threats,
        )

    def validate_crud_operation(
        self,
        operation: CrudOperation,
        resource: str,
        payload: dict[str, Any] | None = None,
        *,
        actor_role: str = "service",
        allow_destructive: bool = False,
    ) -> CrudValidationResult:
        """Valida permissões RBAC, integridade de filtros e bloqueia injeções em CRUD."""
        normalized_op = operation.upper()
        reasons: list[str] = []

        if not resource or not resource.strip():
            reasons.append("invalid_resource:empty")
        elif _PATH_TRAVERSAL_RE.search(resource):
            reasons.append("invalid_resource:path_traversal")

        allowed_ops = self.role_permissions.get(actor_role.lower(), frozenset())
        if normalized_op not in allowed_ops:
            reasons.append(f"rbac_denied:role={actor_role}:op={normalized_op}")

        if payload is not None:
            reasons.extend(self.detect_threats(payload))

        if normalized_op == "DELETE":
            if not allow_destructive:
                reasons.append("destructive_operation_requires_explicit_opt_in")
            has_target_filter = bool(
                payload
                and (
                    payload.get("id")
                    or payload.get("target_id")
                    or (isinstance(payload.get("filters"), Mapping) and len(payload["filters"]) > 0)
                )
            )
            if not has_target_filter:
                reasons.append("unsafe_delete_without_explicit_filter")

        return CrudValidationResult(
            allowed=len(reasons) == 0,
            operation=normalized_op,
            resource=resource,
            reasons=reasons,
        )


_DEFAULT_SANITIZER = HeimdallSanitizer()


def sanitize_text(text: str) -> tuple[str, list[str]]:
    """Atalho funcional usando o `HeimdallSanitizer` padrão."""
    return _DEFAULT_SANITIZER.sanitize_text(text)


def sanitize_payload(
    payload: dict[str, Any],
    *,
    extra_sensitive_fields: set[str] | None = None,
) -> SanitizationReport:
    """Atalho funcional usando o `HeimdallSanitizer` padrão."""
    return _DEFAULT_SANITIZER.sanitize_payload(
        payload,
        extra_sensitive_fields=extra_sensitive_fields,
    )


def validate_crud_operation(
    operation: CrudOperation,
    resource: str,
    payload: dict[str, Any] | None = None,
    *,
    actor_role: str = "service",
    allow_destructive: bool = False,
) -> CrudValidationResult:
    """Atalho funcional usando o `HeimdallSanitizer` padrão."""
    return _DEFAULT_SANITIZER.validate_crud_operation(
        operation,
        resource,
        payload,
        actor_role=actor_role,
        allow_destructive=allow_destructive,
    )
