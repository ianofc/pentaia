"""PERSEU — Os Pés / Sandálias Aladas do Pantheon IO.

Agente de locomoção externa, execução de workflows e disparo de ações em
sistemas terceiros sob arquitetura Zero-Trust:
- Allowlist estrita de hosts para ações `http_request` com proteção anti-SSRF
  (bloqueio de esquemas não HTTP/HTTPS, credenciais embutidas na URL, IPs de
  metadata de nuvem como `169.254.169.254`, faixas link-local/privadas e
  redirecionamentos automáticos).
- Sanitização e inspeção de ameaças via `HeimdallSanitizer` (bloqueio de SQLi,
  NoSQLi e path traversal, além de redação LGPD/PII e segredos antes de agir).
- Idempotência real por `idempotency_key` (reexecuções devolvem resultado
  cacheado com `deduplicated=True` sem repetir efeitos colaterais).
- Modo `dry_run=True` que executa todas as validações Zero-Trust e simula a
  operação sem disparar rede ou handlers locais.
- Telemetria de eventos no `MercurioEventBus` via `PantheonEvent` nos tópicos
  `perseu.action.completed`, `perseu.action.blocked` e `perseu.action.failed`.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import inspect
import ipaddress
import json
import math
import re
import time
from collections import OrderedDict, deque
from collections.abc import Awaitable, Callable, Iterable
from datetime import datetime, timezone
from typing import Any, Literal, Protocol, runtime_checkable
from urllib.parse import unquote, urlparse
from uuid import uuid4

import httpx
from pydantic import BaseModel, ConfigDict, Field, field_validator

from heimdall.sanitizer import HeimdallSanitizer
from mercurio.bus import MercurioEventBus, PantheonEvent

ActionType = Literal["http_request", "local_handler"]
HttpMethod = Literal["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"]
StepStatus = Literal["completed", "blocked", "failed", "dry_run"]

ActionHandler = Callable[..., Any | Awaitable[Any]]

_ALLOWED_HTTP_METHODS: frozenset[str] = frozenset(
    {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}
)
_METADATA_IPS: frozenset[str] = frozenset(
    {
        "169.254.169.254",
        "169.254.170.2",
        "100.100.100.200",
        "fd00:ec2::254",
    }
)
_METADATA_HOSTNAMES: frozenset[str] = frozenset(
    {
        "metadata.google.internal",
        "metadata.goog",
        "metadata",
        "instance-data",
    }
)
_RESERVED_HEADERS: frozenset[str] = frozenset(
    {
        "host",
        "content-length",
        "transfer-encoding",
        "connection",
        "idempotency-key",
        "x-correlation-id",
    }
)
_HANDLER_NAME_RE = re.compile(r"^[A-Za-z0-9_.:-]+$")
_HEADER_NAME_RE = re.compile(r"^[A-Za-z0-9!#$%&'*+.^_`|~-]+$")
_PATH_TRAVERSAL_RE = re.compile(r"(?:\.\./|\.\.\\)")
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")
_MAX_RESPONSE_BYTES = 2 * 1024 * 1024  # 2 MiB


def _neutralize_audit_text(text: str, sanitizer: HeimdallSanitizer | None = None) -> str:
    """Sanitiza texto livre (erros, targets, motivos) para registro seguro no Mercúrio."""
    cleaned = _CONTROL_CHAR_RE.sub("", str(text or ""))
    if sanitizer is not None:
        cleaned, _ = sanitizer.sanitize_text(cleaned)
        if sanitizer.detect_threats(cleaned, path="audit"):
            # Neutraliza tokens de injeção/traversal sem expor payload cru ao barramento
            cleaned = re.sub(r"(?i)(drop|truncate|delete|union|select|script|\.\.|;|\$where|\$ne)", "[redacted]", cleaned)
    cleaned = _PATH_TRAVERSAL_RE.sub("[blocked_traversal]", cleaned)
    cleaned = cleaned.replace("..", "[redacted]")
    return cleaned[:256]


def _safe_audit_target(target: str, sanitizer: HeimdallSanitizer | None = None) -> str:
    """Normaliza o identificador de destino removendo credenciais, query sensível e traversal."""
    raw = _CONTROL_CHAR_RE.sub("", str(target or "")).strip()
    if "://" in raw:
        try:
            parsed = urlparse(raw)
            host = (parsed.hostname or "").strip().lower()
            try:
                port = parsed.port
            except ValueError:
                port = None
            host_part = f"{host}:{port}" if host and port is not None else host
            safe_path = _PATH_TRAVERSAL_RE.sub("[blocked_traversal]", parsed.path or "")
            raw = f"{parsed.scheme.lower()}://{host_part}{safe_path}"
        except ValueError:
            raw = "[invalid_url]"
    return _neutralize_audit_text(raw, sanitizer)


def _has_encoded_traversal(segment: str) -> bool:
    """Detecta path traversal mesmo com múltiplos níveis de percent-encoding ou `/..` final."""
    current = segment or ""
    for _ in range(4):
        if _PATH_TRAVERSAL_RE.search(current):
            return True
        parts = re.split(r"[/\\]", current)
        if any(part == ".." for part in parts):
            return True
        decoded = unquote(current)
        if decoded == current:
            break
        current = decoded
    return False


def _unwrap_ip_candidates(
    ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address,
) -> list[ipaddress.IPv4Address | ipaddress.IPv6Address]:
    """Extrai o próprio IP e quaisquer representações IPv4 encapsuladas (mapped/6to4/teredo)."""
    candidates: list[ipaddress.IPv4Address | ipaddress.IPv6Address] = [ip_obj]
    if isinstance(ip_obj, ipaddress.IPv6Address):
        if ip_obj.ipv4_mapped is not None:
            candidates.append(ip_obj.ipv4_mapped)
        if ip_obj.sixtofour is not None:
            candidates.append(ip_obj.sixtofour)
        if ip_obj.teredo is not None:
            candidates.extend(ip_obj.teredo)
    return candidates


class ActionStep(BaseModel):
    """Definição declarativa de um passo de ação executável pelo agente PERSEU."""

    model_config = ConfigDict(extra="forbid")

    step_id: str = Field(..., min_length=1, description="Identificador único do passo no workflow.")
    name: str = Field(..., min_length=1, description="Nome legível da ação.")
    action_type: ActionType = Field(
        ...,
        description="Tipo da ação: chamada HTTP externa ou handler local registrado.",
    )
    target_url_or_handler: str = Field(
        ...,
        min_length=1,
        description="URL de destino (http_request) ou nome do handler registrado (local_handler).",
    )
    method: HttpMethod = Field(
        default="POST",
        description="Método HTTP utilizado em ações `http_request`.",
    )
    payload: dict[str, Any] = Field(
        default_factory=dict,
        description="Dados de entrada da ação (sanitizados pelo Heimdall antes da execução).",
    )
    idempotency_key: str = Field(
        ...,
        min_length=1,
        description="Chave de idempotência para evitar duplicação de efeitos colaterais.",
    )
    headers: dict[str, str] = Field(
        default_factory=dict,
        description="Cabeçalhos adicionais opcionais para `http_request`.",
    )
    timeout_s: float | None = Field(
        default=None,
        gt=0.0,
        le=120.0,
        description="Timeout específico do passo em segundos (usa o padrão do agente se omitido).",
    )

    @field_validator("method", mode="before")
    @classmethod
    def _normalize_method(cls, value: Any) -> str:
        if not isinstance(value, str):
            raise ValueError("Método HTTP deve ser uma string.")
        normalized = value.strip().upper()
        if normalized not in _ALLOWED_HTTP_METHODS:
            raise ValueError(
                f"Método HTTP inválido '{value}'. Permitidos: {sorted(_ALLOWED_HTTP_METHODS)}."
            )
        return normalized

    @field_validator("step_id", "name", "target_url_or_handler", "idempotency_key")
    @classmethod
    def _strip_required_strings(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Campo obrigatório não pode ser vazio.")
        return stripped


class StepExecutionResult(BaseModel):
    """Resultado estruturado da execução de um único `ActionStep`."""

    model_config = ConfigDict(extra="forbid")

    step_id: str
    name: str
    action_type: ActionType
    idempotency_key: str
    status: StepStatus
    succeeded: bool
    blocked: bool = False
    dry_run: bool = False
    deduplicated: bool = False
    status_code: int | None = None
    response_data: Any = None
    sanitized_payload: dict[str, Any] = Field(default_factory=dict)
    block_reasons: list[str] = Field(default_factory=list)
    error: str | None = None
    duration_ms: float = 0.0
    event_published: bool = False
    executed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class WorkflowExecutionReport(BaseModel):
    """Relatório consolidado da execução sequencial de um workflow pelo PERSEU."""

    model_config = ConfigDict(extra="forbid")

    workflow_id: str = Field(default_factory=lambda: f"wf-{uuid4().hex[:12]}")
    project_id: str = "pantheon-io"
    correlation_id: str = Field(default_factory=lambda: str(uuid4()))
    dry_run: bool = False
    stop_on_error: bool = True
    total_steps: int = 0
    executed_steps: int = 0
    completed_steps: int = 0
    blocked_steps: int = 0
    failed_steps: int = 0
    deduplicated_steps: int = 0
    halted_early: bool = False
    succeeded: bool = True
    results: list[StepExecutionResult] = Field(default_factory=list)
    started_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    finished_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    duration_ms: float = 0.0


@runtime_checkable
class PerseuAgentProtocol(Protocol):
    """Contrato formal do agente PERSEU para execução de ações e workflows."""

    def register_handler(self, name: str, fn: ActionHandler) -> None: ...

    async def execute_step(
        self,
        step: ActionStep,
        *,
        dry_run: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
        bus: MercurioEventBus | None = None,
        project_id: str = "pantheon-io",
    ) -> StepExecutionResult: ...

    async def execute_workflow(
        self,
        steps: list[ActionStep],
        *,
        dry_run: bool = False,
        stop_on_error: bool = True,
        transport: httpx.AsyncBaseTransport | None = None,
        bus: MercurioEventBus | None = None,
        project_id: str = "pantheon-io",
    ) -> WorkflowExecutionReport: ...


class PerseuActionAgent:
    """Agente PERSEU: executor Zero-Trust de ações externas e workflows idempotentes."""

    def __init__(
        self,
        *,
        allowed_hosts: Iterable[str] | None = None,
        sanitizer: HeimdallSanitizer | None = None,
        bus: MercurioEventBus | None = None,
        timeout_s: float = 5.0,
        block_private_ips: bool = True,
        max_history: int = 200,
        max_idempotency_entries: int = 1000,
    ) -> None:
        if isinstance(timeout_s, bool) or not isinstance(timeout_s, (int, float)) or not math.isfinite(float(timeout_s)):
            raise ValueError("timeout_s deve ser um número finito.")
        self.allowed_hosts: set[str] = {
            host.strip().lower().rstrip(".")
            for host in (allowed_hosts or ())
            if isinstance(host, str) and host.strip().rstrip(".")
        }
        self.sanitizer: HeimdallSanitizer = sanitizer or HeimdallSanitizer()
        self.bus: MercurioEventBus | None = bus
        self.timeout_s: float = max(0.5, float(timeout_s))
        self.block_private_ips: bool = block_private_ips
        self._max_idempotency_entries: int = max(1, int(max_idempotency_entries))
        self._handlers: dict[str, ActionHandler] = {}
        self._idempotency_cache: OrderedDict[str, tuple[str, StepExecutionResult]] = OrderedDict()
        self._idempotency_locks: dict[str, asyncio.Lock] = {}
        self._history: deque[StepExecutionResult] = deque(maxlen=max(1, int(max_history)))

    def register_handler(self, name: str, fn: ActionHandler) -> None:
        """Registra um handler local (síncrono ou assíncrono) para ações `local_handler`."""
        if not isinstance(name, str):
            raise ValueError("Nome de handler deve ser uma string.")
        clean_name = name.strip()
        if not clean_name or ".." in clean_name or not _HANDLER_NAME_RE.match(clean_name):
            raise ValueError(
                f"Nome de handler inválido '{name}'. Use apenas letras, números, '_', '.', ':' ou '-'."
            )
        if not callable(fn):
            raise TypeError(f"Handler '{clean_name}' precisa ser callable.")
        self._handlers[clean_name] = fn

    def registered_handlers(self) -> list[str]:
        """Retorna os nomes ordenados dos handlers locais registrados."""
        return sorted(self._handlers.keys())

    def get_cached_result(self, idempotency_key: str) -> StepExecutionResult | None:
        """Consulta o resultado cacheado para uma chave de idempotência, se existir."""
        entry = self._idempotency_cache.get(idempotency_key)
        return entry[1].model_copy(deep=True) if entry is not None else None

    def clear_idempotency_cache(self) -> None:
        """Limpa o cache em memória de execuções idempotentes."""
        self._idempotency_cache.clear()
        self._idempotency_locks.clear()

    def recent_executions(self, limit: int = 50) -> list[StepExecutionResult]:
        """Retorna o histórico recente de execuções realizadas pelo agente."""
        if limit <= 0:
            return []
        return list(self._history)[-int(limit) :]

    @staticmethod
    def _compute_step_fingerprint(
        step: ActionStep,
        sanitized_payload: dict[str, Any],
    ) -> str:
        """Gera impressão digital determinística para detectar conflito de chave idempotente."""
        canonical = json.dumps(
            {
                "action_type": step.action_type,
                "target": step.target_url_or_handler,
                "method": step.method if step.action_type == "http_request" else "LOCAL",
                "payload": sanitized_payload,
            },
            sort_keys=True,
            ensure_ascii=False,
            default=str,
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def _store_idempotency_result(
        self,
        key: str,
        fingerprint: str,
        result: StepExecutionResult,
    ) -> None:
        if key in self._idempotency_cache:
            self._idempotency_cache.move_to_end(key)
        self._idempotency_cache[key] = (fingerprint, result.model_copy(deep=True))
        while len(self._idempotency_cache) > self._max_idempotency_entries:
            evicted_key, _ = self._idempotency_cache.popitem(last=False)
            lock = self._idempotency_locks.get(evicted_key)
            if lock is not None and not lock.locked():
                self._idempotency_locks.pop(evicted_key, None)

    def _validate_http_headers(
        self,
        raw_headers: dict[str, str],
    ) -> tuple[dict[str, str], list[str]]:
        """Valida cabeçalhos contra CRLF/control chars, cabeçalhos reservados e ameaças Heimdall."""
        wire_headers: dict[str, str] = {}
        reasons: list[str] = []

        for raw_key, raw_val in raw_headers.items():
            if not isinstance(raw_key, str) or not isinstance(raw_val, str):
                reasons.append("header_injection:non_string_header")
                continue
            key = raw_key.strip()
            if (
                not key
                or not key.isascii()
                or _CONTROL_CHAR_RE.search(key)
                or not _HEADER_NAME_RE.match(key)
            ):
                reasons.append("header_injection:invalid_header_name")
                continue
            if key.lower() in _RESERVED_HEADERS:
                reasons.append(f"header_injection:reserved_header:{key.lower()}")
                continue
            if not raw_val.isascii() or _CONTROL_CHAR_RE.search(raw_val):
                reasons.append(f"header_injection:invalid_header_value:{key.lower()}")
                continue
            threats = self.sanitizer.detect_threats(raw_val, path=f"header.{key.lower()}")
            if threats:
                reasons.extend(f"header:{t}" for t in threats)
                continue
            wire_headers[key] = raw_val

        return wire_headers, reasons

    def validate_url(self, url: str) -> tuple[bool, list[str]]:
        """Valida URL de saída contra SSRF, metadata de nuvem e allowlist estrita de hosts."""
        reasons: list[str] = []
        raw = (url or "").strip()
        if not raw:
            return False, ["ssrf_blocked:empty_url"]
        if any(ch in raw for ch in ("\r", "\n", "\x00")) or _CONTROL_CHAR_RE.search(raw):
            return False, ["ssrf_blocked:control_characters_in_url"]

        try:
            parsed = urlparse(raw)
        except ValueError:
            return False, ["ssrf_blocked:malformed_url"]

        scheme = (parsed.scheme or "").lower()
        if scheme not in {"http", "https"}:
            reasons.append(f"ssrf_blocked:invalid_scheme:{scheme or 'none'}")

        if parsed.username is not None or parsed.password is not None:
            reasons.append("ssrf_blocked:embedded_credentials_forbidden")

        try:
            port = parsed.port
        except ValueError:
            reasons.append("ssrf_blocked:invalid_port")
            port = None
        if port is not None and not (1 <= port <= 65535):
            reasons.append("ssrf_blocked:invalid_port")

        host = (parsed.hostname or "").strip().lower().rstrip(".")
        if not host:
            reasons.append("ssrf_blocked:missing_host")
            return False, reasons

        if host in _METADATA_HOSTNAMES:
            reasons.append(f"ssrf_blocked:metadata_host:{host}")

        if self.block_private_ips and (
            host == "localhost"
            or host.endswith(".localhost")
            or host == "localhost.localdomain"
        ):
            reasons.append(f"ssrf_blocked:localhost_forbidden:{host}")

        if _has_encoded_traversal(parsed.path or "") or _has_encoded_traversal(
            parsed.query or ""
        ):
            reasons.append("ssrf_blocked:path_traversal_in_url")

        ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address | None = None
        try:
            ip_obj = ipaddress.ip_address(host)
        except ValueError:
            ip_obj = None

        if ip_obj is not None:
            for candidate_ip in _unwrap_ip_candidates(ip_obj):
                ip_str = str(candidate_ip)
                if ip_str in _METADATA_IPS or candidate_ip.is_link_local:
                    reasons.append(f"ssrf_blocked:metadata_or_link_local_ip:{ip_str}")
                    break
                if (
                    candidate_ip.is_unspecified
                    or candidate_ip.is_multicast
                    or candidate_ip.is_reserved
                ):
                    reasons.append(f"ssrf_blocked:disallowed_ip_range:{ip_str}")
                    break
                if self.block_private_ips and (
                    candidate_ip.is_private
                    or candidate_ip.is_loopback
                    or not candidate_ip.is_global
                ):
                    reasons.append(f"ssrf_blocked:private_or_loopback_ip:{ip_str}")
                    break

        if host not in self.allowed_hosts:
            reasons.append(f"host_not_in_allowlist:{host}")

        return len(reasons) == 0, reasons

    async def _emit_event(
        self,
        *,
        bus: MercurioEventBus | None,
        topic: str,
        project_id: str,
        correlation_id: str,
        step: ActionStep,
        result: StepExecutionResult,
    ) -> bool:
        """Publica evento padronizado `PantheonEvent` no `MercurioEventBus` quando configurado."""
        if bus is None:
            return False

        priority: Literal["low", "normal", "high", "critical"] = (
            "high" if result.blocked or result.status == "failed" else "normal"
        )
        safe_reasons = [_neutralize_audit_text(r, self.sanitizer) for r in result.block_reasons]
        safe_error = (
            _neutralize_audit_text(result.error, self.sanitizer)
            if result.error is not None
            else None
        )
        event_payload: dict[str, Any] = {
            "step_id": _neutralize_audit_text(step.step_id, self.sanitizer),
            "name": _neutralize_audit_text(step.name, self.sanitizer),
            "action_type": step.action_type,
            "target": _safe_audit_target(step.target_url_or_handler, self.sanitizer),
            "method": step.method if step.action_type == "http_request" else "LOCAL",
            "idempotency_key": _neutralize_audit_text(step.idempotency_key, self.sanitizer),
            "status": result.status,
            "succeeded": result.succeeded,
            "blocked": result.blocked,
            "dry_run": result.dry_run,
            "deduplicated": result.deduplicated,
            "status_code": result.status_code,
            "block_reasons": safe_reasons,
            "error": safe_error,
            "duration_ms": result.duration_ms,
        }
        event = PantheonEvent(
            correlation_id=correlation_id,
            source="perseu",
            topic=topic,
            priority=priority,
            project_id=project_id,
            payload=event_payload,
        )
        publish_result = await bus.publish(event)
        published = bool(publish_result.accepted and not publish_result.blocked)
        result.event_published = published
        return published

    async def _invoke_local_handler(
        self,
        handler: ActionHandler,
        sanitized_payload: dict[str, Any],
        step: ActionStep,
    ) -> Any:
        """Invoca handler local síncrono ou assíncrono respeitando a assinatura declarada."""
        sig = inspect.signature(handler)
        positional_params = [
            param
            for param in sig.parameters.values()
            if param.kind
            in (
                inspect.Parameter.POSITIONAL_ONLY,
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
            )
        ]
        has_varargs = any(
            param.kind == inspect.Parameter.VAR_POSITIONAL
            for param in sig.parameters.values()
        )

        if has_varargs or len(positional_params) == 1:
            outcome = handler(sanitized_payload)
        elif len(positional_params) == 0:
            outcome = handler()
        else:
            outcome = handler(sanitized_payload, step)

        if inspect.isawaitable(outcome):
            return await outcome
        return outcome

    async def execute_step(
        self,
        step: ActionStep,
        *,
        dry_run: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
        bus: MercurioEventBus | None = None,
        project_id: str = "pantheon-io",
        correlation_id: str | None = None,
    ) -> StepExecutionResult:
        """Executa um único passo com validações Zero-Trust, Heimdall, dry-run e idempotência."""
        started = time.perf_counter()
        effective_bus = bus if bus is not None else self.bus

        clean_project = (project_id or "").strip() if isinstance(project_id, str) else ""
        if not clean_project:
            raise ValueError("project_id não pode ser vazio.")
        if self.sanitizer.detect_threats(clean_project, path="project_id"):
            raise ValueError("project_id contém padrão bloqueado pelo Heimdall.")
        clean_project, _ = self.sanitizer.sanitize_text(clean_project)

        if correlation_id is not None:
            if not isinstance(correlation_id, str) or len(correlation_id.strip()) < 8:
                raise ValueError("correlation_id deve ser uma string com pelo menos 8 caracteres.")
            effective_correlation_id = correlation_id.strip()
        else:
            effective_correlation_id = str(uuid4())

        block_reasons: list[str] = []

        # 0. Validação de integridade da chave de idempotência (anti header-injection)
        if not step.idempotency_key.isascii() or _CONTROL_CHAR_RE.search(step.idempotency_key):
            block_reasons.append("header_injection:invalid_idempotency_key")

        # 1. Validação de destino conforme o tipo da ação
        if step.action_type == "http_request":
            url_ok, url_reasons = self.validate_url(step.target_url_or_handler)
            if not url_ok:
                block_reasons.extend(url_reasons)
        else:
            target_threats = self.sanitizer.detect_threats(
                step.target_url_or_handler,
                path="target_handler",
            )
            if target_threats:
                block_reasons.extend(target_threats)
            if step.target_url_or_handler not in self._handlers:
                safe_handler_label = _neutralize_audit_text(
                    step.target_url_or_handler, self.sanitizer
                )
                block_reasons.append(f"unregistered_handler:{safe_handler_label}")

        # 2. Sanitização e inspeção Zero-Trust via HeimdallSanitizer (payload + headers)
        payload_report = self.sanitizer.sanitize_payload(step.payload)
        if payload_report.blocked:
            block_reasons.extend(payload_report.block_reasons)

        wire_headers: dict[str, str] = {}
        if step.headers:
            wire_headers, header_reasons = self._validate_http_headers(dict(step.headers))
            if header_reasons:
                block_reasons.extend(header_reasons)

        sanitized_payload: dict[str, Any] = (
            dict(payload_report.sanitized_data)
            if isinstance(payload_report.sanitized_data, dict)
            else {}
        )

        # 3. Bloqueio imediato antes de qualquer efeito colateral (inclusive em dry_run)
        if block_reasons:
            elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)
            blocked_result = StepExecutionResult(
                step_id=step.step_id,
                name=step.name,
                action_type=step.action_type,
                idempotency_key=step.idempotency_key,
                status="blocked",
                succeeded=False,
                blocked=True,
                dry_run=dry_run,
                deduplicated=False,
                sanitized_payload={},
                block_reasons=block_reasons,
                duration_ms=elapsed_ms,
            )
            self._history.append(blocked_result)
            await self._emit_event(
                bus=effective_bus,
                topic="perseu.action.blocked",
                project_id=clean_project,
                correlation_id=effective_correlation_id,
                step=step,
                result=blocked_result,
            )
            return blocked_result

        # 4. Modo dry_run: validações aprovadas, simula sem disparar rede ou handler
        if dry_run:
            elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)
            simulated_result = StepExecutionResult(
                step_id=step.step_id,
                name=step.name,
                action_type=step.action_type,
                idempotency_key=step.idempotency_key,
                status="dry_run",
                succeeded=True,
                blocked=False,
                dry_run=True,
                deduplicated=False,
                status_code=200 if step.action_type == "http_request" else None,
                response_data={
                    "simulated": True,
                    "action_type": step.action_type,
                    "target": _safe_audit_target(step.target_url_or_handler, self.sanitizer),
                    "method": step.method if step.action_type == "http_request" else "LOCAL",
                },
                sanitized_payload=sanitized_payload,
                duration_ms=elapsed_ms,
            )
            self._history.append(simulated_result)
            await self._emit_event(
                bus=effective_bus,
                topic="perseu.action.completed",
                project_id=clean_project,
                correlation_id=effective_correlation_id,
                step=step,
                result=simulated_result,
            )
            return simulated_result

        # 5. Idempotência real com trava concorrente e validação de conflito por fingerprint
        fingerprint = self._compute_step_fingerprint(step, sanitized_payload)
        key_lock = self._idempotency_locks.setdefault(step.idempotency_key, asyncio.Lock())

        async with key_lock:
            cached_entry = self._idempotency_cache.get(step.idempotency_key)
            if cached_entry is not None:
                cached_fp, cached_result = cached_entry
                elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)
                if cached_fp != fingerprint:
                    conflict_result = StepExecutionResult(
                        step_id=step.step_id,
                        name=step.name,
                        action_type=step.action_type,
                        idempotency_key=step.idempotency_key,
                        status="blocked",
                        succeeded=False,
                        blocked=True,
                        dry_run=False,
                        deduplicated=False,
                        sanitized_payload={},
                        block_reasons=["idempotency_key_conflict"],
                        duration_ms=elapsed_ms,
                    )
                    self._history.append(conflict_result)
                    await self._emit_event(
                        bus=effective_bus,
                        topic="perseu.action.blocked",
                        project_id=clean_project,
                        correlation_id=effective_correlation_id,
                        step=step,
                        result=conflict_result,
                    )
                    return conflict_result

                self._idempotency_cache.move_to_end(step.idempotency_key)
                replayed = cached_result.model_copy(
                    deep=True,
                    update={
                        "step_id": step.step_id,
                        "name": step.name,
                        "deduplicated": True,
                        "dry_run": False,
                        "duration_ms": elapsed_ms,
                    },
                )
                self._history.append(replayed)
                await self._emit_event(
                    bus=effective_bus,
                    topic="perseu.action.completed",
                    project_id=clean_project,
                    correlation_id=effective_correlation_id,
                    step=step,
                    result=replayed,
                )
                return replayed

            # 6. Execução real (HTTP assíncrono via httpx.AsyncClient ou handler local)
            if step.action_type == "http_request":
                # Cabeçalhos do PERSEU aplicados por último para evitar sobrescrita
                request_headers = {
                    "Content-Type": "application/json",
                    **wire_headers,
                    "Idempotency-Key": step.idempotency_key,
                    "X-Correlation-ID": effective_correlation_id,
                }
                effective_timeout = step.timeout_s if step.timeout_s is not None else self.timeout_s
                try:
                    async with httpx.AsyncClient(
                        timeout=effective_timeout,
                        transport=transport,
                        follow_redirects=False,
                    ) as client:
                        if step.method in {"GET", "HEAD", "OPTIONS"}:
                            response = await client.request(
                                step.method,
                                step.target_url_or_handler,
                                params=sanitized_payload or None,
                                headers=request_headers,
                            )
                        else:
                            response = await client.request(
                                step.method,
                                step.target_url_or_handler,
                                json=sanitized_payload,
                                headers=request_headers,
                            )

                    raw_content = response.content
                    if len(raw_content) > _MAX_RESPONSE_BYTES:
                        parsed_body: Any = {
                            "truncated": True,
                            "size_bytes": len(raw_content),
                            "preview": raw_content[:2048].decode("utf-8", errors="replace"),
                        }
                    else:
                        try:
                            parsed_body = response.json()
                        except ValueError:
                            parsed_body = response.text

                    elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)
                    is_success = 200 <= response.status_code < 300
                    result = StepExecutionResult(
                        step_id=step.step_id,
                        name=step.name,
                        action_type=step.action_type,
                        idempotency_key=step.idempotency_key,
                        status="completed" if is_success else "failed",
                        succeeded=is_success,
                        blocked=False,
                        dry_run=False,
                        deduplicated=False,
                        status_code=response.status_code,
                        response_data=parsed_body,
                        sanitized_payload=sanitized_payload,
                        error=None if is_success else f"http_status_{response.status_code}",
                        duration_ms=elapsed_ms,
                    )
                except (httpx.HTTPError, httpx.InvalidURL, ValueError, UnicodeEncodeError) as exc:
                    elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)
                    safe_err = _neutralize_audit_text(
                        f"http_error:{type(exc).__name__}:{exc}",
                        self.sanitizer,
                    )
                    result = StepExecutionResult(
                        step_id=step.step_id,
                        name=step.name,
                        action_type=step.action_type,
                        idempotency_key=step.idempotency_key,
                        status="failed",
                        succeeded=False,
                        blocked=False,
                        dry_run=False,
                        deduplicated=False,
                        sanitized_payload=sanitized_payload,
                        error=safe_err,
                        duration_ms=elapsed_ms,
                    )
            else:
                handler = self._handlers[step.target_url_or_handler]
                sanitized_step = step.model_copy(
                    update={
                        "payload": copy.deepcopy(sanitized_payload),
                        "headers": {},
                    }
                )
                try:
                    handler_output = await self._invoke_local_handler(
                        handler,
                        copy.deepcopy(sanitized_payload),
                        sanitized_step,
                    )
                    elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)
                    result = StepExecutionResult(
                        step_id=step.step_id,
                        name=step.name,
                        action_type=step.action_type,
                        idempotency_key=step.idempotency_key,
                        status="completed",
                        succeeded=True,
                        blocked=False,
                        dry_run=False,
                        deduplicated=False,
                        response_data=handler_output,
                        sanitized_payload=sanitized_payload,
                        duration_ms=elapsed_ms,
                    )
                except Exception as exc:
                    elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)
                    safe_err = _neutralize_audit_text(
                        f"handler_error:{type(exc).__name__}:{exc}",
                        self.sanitizer,
                    )
                    result = StepExecutionResult(
                        step_id=step.step_id,
                        name=step.name,
                        action_type=step.action_type,
                        idempotency_key=step.idempotency_key,
                        status="failed",
                        succeeded=False,
                        blocked=False,
                        dry_run=False,
                        deduplicated=False,
                        sanitized_payload=sanitized_payload,
                        error=safe_err,
                        duration_ms=elapsed_ms,
                    )

            if result.succeeded and result.status == "completed":
                self._store_idempotency_result(step.idempotency_key, fingerprint, result)

        self._history.append(result)
        event_topic = (
            "perseu.action.completed" if result.succeeded else "perseu.action.failed"
        )
        await self._emit_event(
            bus=effective_bus,
            topic=event_topic,
            project_id=clean_project,
            correlation_id=effective_correlation_id,
            step=step,
            result=result,
        )
        return result

    async def execute_workflow(
        self,
        steps: list[ActionStep],
        *,
        dry_run: bool = False,
        stop_on_error: bool = True,
        transport: httpx.AsyncBaseTransport | None = None,
        bus: MercurioEventBus | None = None,
        project_id: str = "pantheon-io",
        correlation_id: str | None = None,
    ) -> WorkflowExecutionReport:
        """Executa uma sequência de `ActionStep`s preservando correlação e políticas de parada."""
        started_at = datetime.now(timezone.utc)
        started_clock = time.perf_counter()
        effective_correlation_id = correlation_id or str(uuid4())

        results: list[StepExecutionResult] = []
        completed_steps = 0
        blocked_steps = 0
        failed_steps = 0
        deduplicated_steps = 0
        halted_early = False

        for index, step in enumerate(steps):
            step_result = await self.execute_step(
                step,
                dry_run=dry_run,
                transport=transport,
                bus=bus,
                project_id=project_id,
                correlation_id=effective_correlation_id,
            )
            results.append(step_result)

            if step_result.deduplicated:
                deduplicated_steps += 1
            if step_result.status in {"completed", "dry_run"}:
                completed_steps += 1
            elif step_result.blocked or step_result.status == "blocked":
                blocked_steps += 1
            else:
                failed_steps += 1

            if not step_result.succeeded and stop_on_error:
                if index < len(steps) - 1:
                    halted_early = True
                break

        finished_at = datetime.now(timezone.utc)
        duration_ms = round((time.perf_counter() - started_clock) * 1000.0, 3)

        return WorkflowExecutionReport(
            project_id=project_id,
            correlation_id=effective_correlation_id,
            dry_run=dry_run,
            stop_on_error=stop_on_error,
            total_steps=len(steps),
            executed_steps=len(results),
            completed_steps=completed_steps,
            blocked_steps=blocked_steps,
            failed_steps=failed_steps,
            deduplicated_steps=deduplicated_steps,
            halted_early=halted_early,
            succeeded=(blocked_steps == 0 and failed_steps == 0 and not halted_early),
            results=results,
            started_at=started_at,
            finished_at=finished_at,
            duration_ms=duration_ms,
        )


__all__ = [
    "ActionHandler",
    "ActionStep",
    "ActionType",
    "HttpMethod",
    "PerseuActionAgent",
    "PerseuAgentProtocol",
    "StepExecutionResult",
    "StepStatus",
    "WorkflowExecutionReport",
]
