"""ATLAS — Esqueleto & Coluna Vertebral do Pantheon IO.

Responsabilidades centrais:
- Registro tipado de nós de infraestrutura (`ServiceNodeSpec`).
- Health-probes assíncronos concorrentes com suporte a funções síncronas ou
  assíncronas, timeout controlado e sanitização Heimdall de diagnósticos.
- Self-healing determinístico com orçamento de reinícios (`max_restarts`),
  janela de cooldown, circuit breaker (`closed` -> `open` -> `half_open`) e
  emissão de eventos canônicos `PantheonEvent` no `MercurioEventBus`
  (`atlas.infra.healed` / `atlas.infra.escalation`).
- Geração de planos endurecidos de isolamento de sandbox (`SandboxIsolationPlan`)
  para execução segura do `EvolutionMesh` sem acionar Docker real em testes.
"""

from __future__ import annotations

import asyncio
import inspect
import math
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal, Protocol, runtime_checkable
from urllib.parse import urlparse

from heimdall.sanitizer import HeimdallSanitizer
from mercurio.bus import MercurioEventBus, PantheonEvent

HealthCheckFn = Callable[[], Awaitable[bool] | bool]
RestartFn = Callable[[], Awaitable[bool | None] | bool | None]
ClockFn = Callable[[], float]

HealthStatus = Literal["healthy", "unhealthy"]
CircuitState = Literal["closed", "half_open", "open"]
SelfHealAction = Literal[
    "noop_healthy",
    "restarted",
    "cooldown_active",
    "circuit_open",
    "restart_failed",
    "escalated",
]

_SERVICE_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,62}$")
_IMAGE_REF_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_./:@-]{1,127}$")
_SECCOMP_PROFILE_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}$")
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")
_VALID_RUNTIMES: frozenset[str] = frozenset({"docker", "podman"})

DEFAULT_SANDBOX_IMAGE = "python:3.11-slim"
DEFAULT_SANDBOX_USER = "65532:65532"


def _is_strict_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_finite_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _validate_service_name(name: Any) -> str:
    if not isinstance(name, str):
        raise ValueError(f"Nome de serviço deve ser uma string válida; recebido {type(name).__name__}.")
    clean = name.strip()
    if not clean or ".." in clean or not _SERVICE_NAME_RE.match(clean):
        raise ValueError(
            f"Nome de serviço inválido '{name}': use 1-63 caracteres [a-zA-Z0-9_.-] sem path traversal."
        )
    return clean


def _sanitize_url_for_audit(url: str) -> str:
    """Remove credenciais embutidas (`userinfo`) da URL antes de expor em snapshots ou eventos."""
    clean = _CONTROL_CHAR_RE.sub("", (url or "").strip())
    if not clean:
        return ""
    try:
        parsed = urlparse(clean)
        host = (parsed.hostname or "").strip().lower()
        try:
            port = parsed.port
        except ValueError:
            port = None
        host_part = f"{host}:{port}" if host and port is not None else host
        path = parsed.path or ""
        return f"{parsed.scheme.lower()}://{host_part}{path}" if parsed.scheme else clean
    except ValueError:
        return ""


@dataclass(slots=True)
class ServiceNodeSpec:
    """Especificação de um nó de infraestrutura monitorado pelo agente ATLAS."""

    name: str
    url: str = ""
    port: int | None = None
    max_restarts: int = 3
    cooldown_seconds: float = 5.0
    probe_timeout_seconds: float = 3.0
    health_check_fn: HealthCheckFn | None = None
    restart_fn: RestartFn | None = None
    critical: bool = True
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.name = _validate_service_name(self.name)
        if not isinstance(self.url, str):
            raise ValueError(f"URL inválida para '{self.name}': deve ser string.")
        self.url = self.url.strip()

        if self.port is not None:
            if not _is_strict_int(self.port) or not (1 <= self.port <= 65535):
                raise ValueError(
                    f"Porta inválida para '{self.name}': {self.port}. Deve estar entre 1 e 65535."
                )

        if self.url:
            if _CONTROL_CHAR_RE.search(self.url):
                raise ValueError(f"URL inválida para '{self.name}': caracteres de controle proibidos.")
            parsed = urlparse(self.url)
            if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
                raise ValueError(
                    f"URL inválida para '{self.name}': use esquema http/https com host válido."
                )
            try:
                parsed_port = parsed.port
            except ValueError as exc:
                raise ValueError(f"Porta inválida na URL de '{self.name}'.") from exc
            if parsed_port is not None and not (1 <= parsed_port <= 65535):
                raise ValueError(
                    f"Porta inválida na URL de '{self.name}': {parsed_port}. Deve estar entre 1 e 65535."
                )
            if self.port is None and parsed_port is not None:
                self.port = parsed_port
            self.url = _sanitize_url_for_audit(self.url)
        elif self.port is not None:
            self.url = f"http://127.0.0.1:{self.port}/health"

        if not _is_strict_int(self.max_restarts) or self.max_restarts < 0:
            raise ValueError(f"max_restarts deve ser um inteiro >= 0 para '{self.name}'.")
        if not _is_finite_number(self.cooldown_seconds) or self.cooldown_seconds < 0:
            raise ValueError(f"cooldown_seconds deve ser um número finito >= 0 para '{self.name}'.")
        if not _is_finite_number(self.probe_timeout_seconds) or self.probe_timeout_seconds <= 0:
            raise ValueError(f"probe_timeout_seconds deve ser um número finito > 0 para '{self.name}'.")


@dataclass(slots=True)
class HealthProbeResult:
    """Resultado estruturado de um health-probe executado pelo ATLAS."""

    service_name: str
    healthy: bool
    status: HealthStatus
    latency_ms: float
    checked_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    url: str = ""
    port: int | None = None
    detail: str = ""
    error: str | None = None
    circuit_state: CircuitState = "closed"
    consecutive_failures: int = 0

    def to_dict(self) -> dict[str, Any]:
        """Serializa o resultado do probe para dicionário compatível com JSON."""
        return {
            "service_name": self.service_name,
            "healthy": self.healthy,
            "status": self.status,
            "latency_ms": self.latency_ms,
            "checked_at": self.checked_at.isoformat(),
            "url": self.url,
            "port": self.port,
            "detail": self.detail,
            "error": self.error,
            "circuit_state": self.circuit_state,
            "consecutive_failures": self.consecutive_failures,
        }


@dataclass(slots=True)
class SelfHealOutcome:
    """Veredicto estruturado de uma tentativa de self-healing executada pelo ATLAS."""

    service_name: str
    healed: bool
    escalated: bool
    action: SelfHealAction
    attempts_used: int
    max_restarts: int
    circuit_state: CircuitState
    probe_before: HealthProbeResult
    probe_after: HealthProbeResult | None = None
    cooldown_remaining_seconds: float = 0.0
    event_topic: str | None = None
    event_published: bool = False
    detail: str = ""
    recorded_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def to_dict(self) -> dict[str, Any]:
        """Serializa o resultado de self-healing para dicionário compatível com JSON."""
        return {
            "service_name": self.service_name,
            "healed": self.healed,
            "escalated": self.escalated,
            "action": self.action,
            "attempts_used": self.attempts_used,
            "max_restarts": self.max_restarts,
            "circuit_state": self.circuit_state,
            "probe_before": self.probe_before.to_dict(),
            "probe_after": self.probe_after.to_dict() if self.probe_after else None,
            "cooldown_remaining_seconds": self.cooldown_remaining_seconds,
            "event_topic": self.event_topic,
            "event_published": self.event_published,
            "detail": self.detail,
            "recorded_at": self.recorded_at.isoformat(),
        }


@dataclass(slots=True)
class SandboxIsolationPlan:
    """Plano declarativo de isolamento forte para execução do EvolutionMesh."""

    service_name: str
    runtime: Literal["docker", "podman"] = "docker"
    image: str = DEFAULT_SANDBOX_IMAGE
    memory_mb: int = 256
    cpu_quota: float = 0.5
    pids_limit: int = 64
    timeout_seconds: int = 15
    network_disabled: bool = True
    read_only_root: bool = True
    no_new_privileges: bool = True
    drop_capabilities: tuple[str, ...] = ("ALL",)
    seccomp_profile: str = "default"
    user: str = DEFAULT_SANDBOX_USER
    tmpfs_mounts: dict[str, str] = field(default_factory=dict)
    docker_args: list[str] = field(default_factory=list)
    security_controls: list[str] = field(default_factory=list)
    hardening_score: int = 100
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serializa o plano de isolamento para dicionário compatível com JSON."""
        return {
            "service_name": self.service_name,
            "runtime": self.runtime,
            "image": self.image,
            "memory_mb": self.memory_mb,
            "cpu_quota": self.cpu_quota,
            "pids_limit": self.pids_limit,
            "timeout_seconds": self.timeout_seconds,
            "network_disabled": self.network_disabled,
            "read_only_root": self.read_only_root,
            "no_new_privileges": self.no_new_privileges,
            "drop_capabilities": list(self.drop_capabilities),
            "seccomp_profile": self.seccomp_profile,
            "user": self.user,
            "tmpfs_mounts": dict(self.tmpfs_mounts),
            "docker_args": list(self.docker_args),
            "security_controls": list(self.security_controls),
            "hardening_score": self.hardening_score,
            "warnings": list(self.warnings),
        }


@dataclass(slots=True)
class _ServiceRuntimeState:
    """Estado interno de saúde, reinícios e circuit breaker por serviço."""

    spec: ServiceNodeSpec
    restart_count: int = 0
    consecutive_failures: int = 0
    last_restart_monotonic: float | None = None
    circuit_state: CircuitState = "closed"
    circuit_opened_at: float | None = None
    last_probe: HealthProbeResult | None = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


@runtime_checkable
class AtlasAgentProtocol(Protocol):
    """Contrato formal do agente ATLAS (Infraestrutura, Probes, Sandbox e Self-Healing)."""

    def register_service(self, spec: ServiceNodeSpec) -> None: ...

    async def probe_service(self, name: str) -> HealthProbeResult: ...

    async def probe_all(self) -> dict[str, HealthProbeResult]: ...

    async def self_heal(
        self,
        name: str,
        *,
        bus: MercurioEventBus | None = None,
        project_id: str = "pantheon-io",
    ) -> SelfHealOutcome: ...

    def build_sandbox_isolation_plan(
        self,
        service_name: str,
        *,
        memory_mb: int = 256,
        cpu_quota: float = 0.5,
        network_disabled: bool = True,
        read_only_root: bool = True,
    ) -> SandboxIsolationPlan: ...


class AtlasInfraAgent:
    """Implementação concreta do agente ATLAS para o ecossistema Pantheon IO."""

    def __init__(
        self,
        *,
        bus: MercurioEventBus | None = None,
        sanitizer: HeimdallSanitizer | None = None,
        circuit_reset_seconds: float = 30.0,
        clock: ClockFn | None = None,
    ) -> None:
        if not _is_finite_number(circuit_reset_seconds) or circuit_reset_seconds < 0:
            raise ValueError("circuit_reset_seconds deve ser um número finito >= 0.")
        self.bus = bus
        self.sanitizer = sanitizer or HeimdallSanitizer()
        self.circuit_reset_seconds = float(circuit_reset_seconds)
        self._clock: ClockFn = clock or time.monotonic
        self._nodes: dict[str, _ServiceRuntimeState] = {}

    def _sanitize_diagnostic(self, text: str) -> str:
        """Sanitiza mensagens de diagnóstico/erro via Heimdall (PII + ameaças) antes de publicar."""
        cleaned = _CONTROL_CHAR_RE.sub("", str(text or ""))
        cleaned, _ = self.sanitizer.sanitize_text(cleaned)
        if self.sanitizer.detect_threats(cleaned, path="diagnostic"):
            cleaned = re.sub(
                r"(?i)(drop|truncate|delete|union|select|script|\.\./|\.\.\\|\.\.|;|\$where|\$ne)",
                "[redacted]",
                cleaned,
            )
        return cleaned[:512]

    def _require_state(self, name: str) -> _ServiceRuntimeState:
        if not isinstance(name, str):
            raise KeyError(f"Serviço inválido '{name}' não registrado no agente ATLAS.")
        clean_name = name.strip()
        if clean_name not in self._nodes:
            raise KeyError(f"Serviço '{name}' não registrado no agente ATLAS.")
        return self._nodes[clean_name]

    def register_service(self, spec: ServiceNodeSpec, *, reset_state: bool = False) -> None:
        """Registra ou atualiza a especificação de um serviço preservando o estado salvo reset_state=True."""
        if not isinstance(spec, ServiceNodeSpec):
            raise TypeError("spec deve ser uma instância de ServiceNodeSpec.")
        existing = self._nodes.get(spec.name)
        if existing is not None and not reset_state:
            existing.spec = spec
        else:
            self._nodes[spec.name] = _ServiceRuntimeState(spec=spec)

    def unregister_service(self, name: str) -> bool:
        """Remove um serviço do registro do ATLAS."""
        if not isinstance(name, str):
            return False
        return self._nodes.pop(name.strip(), None) is not None

    def list_services(self) -> list[ServiceNodeSpec]:
        """Retorna a lista de especificações registradas em ordem determinística."""
        return [self._nodes[key].spec for key in sorted(self._nodes)]

    def reset_circuit(self, name: str) -> None:
        """Reinicializa manualmente o circuit breaker e os contadores de falha de um serviço."""
        state = self._require_state(name)
        state.circuit_state = "closed"
        state.circuit_opened_at = None
        state.restart_count = 0
        state.consecutive_failures = 0
        state.last_restart_monotonic = None

    def get_service_state(self, name: str) -> dict[str, Any]:
        """Retorna um snapshot seguro do estado operacional de um serviço."""
        state = self._require_state(name)
        return {
            "service_name": state.spec.name,
            "url": state.spec.url,
            "port": state.spec.port,
            "critical": state.spec.critical,
            "circuit_state": state.circuit_state,
            "restart_count": state.restart_count,
            "max_restarts": state.spec.max_restarts,
            "consecutive_failures": state.consecutive_failures,
            "last_probe": state.last_probe.to_dict() if state.last_probe else None,
        }

    def topology_snapshot(self) -> dict[str, Any]:
        """Retorna telemetria consolidada de todos os nós supervisionados pelo ATLAS."""
        services = {name: self.get_service_state(name) for name in sorted(self._nodes)}
        healthy_count = sum(
            1
            for state in self._nodes.values()
            if state.last_probe is not None and state.last_probe.healthy
        )
        open_circuits = [
            name for name, state in sorted(self._nodes.items()) if state.circuit_state == "open"
        ]
        return {
            "agent": "atlas",
            "total_services": len(self._nodes),
            "healthy_services": healthy_count,
            "open_circuits": open_circuits,
            "services": services,
        }

    async def _invoke_health_check(self, spec: ServiceNodeSpec) -> tuple[bool, str, str | None]:
        """Executa o `health_check_fn` síncrono ou assíncrono com isolamento de timeout e erros."""
        if spec.health_check_fn is None:
            return False, "health_check_fn_not_configured", "missing_health_check_fn"

        try:
            if inspect.iscoroutinefunction(spec.health_check_fn):
                outcome = await asyncio.wait_for(
                    spec.health_check_fn(),
                    timeout=spec.probe_timeout_seconds,
                )
            else:
                raw_result = await asyncio.wait_for(
                    asyncio.to_thread(spec.health_check_fn),
                    timeout=spec.probe_timeout_seconds,
                )
                if inspect.isawaitable(raw_result):
                    outcome = await asyncio.wait_for(
                        raw_result,
                        timeout=spec.probe_timeout_seconds,
                    )
                else:
                    outcome = raw_result
            healthy = bool(outcome)
            return healthy, ("ok" if healthy else "health_check_returned_false"), None
        except TimeoutError:
            return (
                False,
                "probe_timeout",
                f"health check exceeded {spec.probe_timeout_seconds:.2f}s",
            )
        except Exception as exc:
            sanitized_err = self._sanitize_diagnostic(f"{type(exc).__name__}: {exc}")
            return False, "probe_exception", sanitized_err

    async def probe_service(self, name: str) -> HealthProbeResult:
        """Executa o health-probe de um serviço registrado e atualiza seu estado."""
        state = self._require_state(name)
        spec = state.spec
        started = self._clock()
        healthy, detail, error = await self._invoke_health_check(spec)
        latency_ms = round(max(0.0, (self._clock() - started) * 1000.0), 3)

        if healthy:
            state.consecutive_failures = 0
            if state.circuit_state != "closed" or state.restart_count > 0:
                state.circuit_state = "closed"
                state.circuit_opened_at = None
                state.restart_count = 0
        else:
            state.consecutive_failures += 1

        result = HealthProbeResult(
            service_name=spec.name,
            healthy=healthy,
            status="healthy" if healthy else "unhealthy",
            latency_ms=latency_ms,
            url=spec.url,
            port=spec.port,
            detail=detail,
            error=error,
            circuit_state=state.circuit_state,
            consecutive_failures=state.consecutive_failures,
        )
        state.last_probe = result
        return result

    async def probe_all(self) -> dict[str, HealthProbeResult]:
        """Executa health-probes concorrentemente em todos os nós registrados."""
        names = sorted(self._nodes)
        if not names:
            return {}
        results = await asyncio.gather(*(self.probe_service(name) for name in names))
        return dict(zip(names, results, strict=True))

    async def _emit_infra_event(
        self,
        *,
        bus: MercurioEventBus | None,
        topic: Literal["atlas.infra.healed", "atlas.infra.escalation"],
        project_id: str,
        priority: Literal["normal", "high", "critical"],
        payload: dict[str, Any],
        correlation_id: str | None = None,
    ) -> bool:
        if bus is None:
            return False
        event_kwargs: dict[str, Any] = {
            "source": "atlas",
            "topic": topic,
            "priority": priority,
            "project_id": project_id,
            "payload": payload,
        }
        if correlation_id:
            event_kwargs["correlation_id"] = correlation_id
        event = PantheonEvent(**event_kwargs)
        publish_result = await bus.publish(event)
        return publish_result.accepted and not publish_result.blocked

    async def _invoke_restart(self, spec: ServiceNodeSpec) -> tuple[bool, str]:
        """Executa `restart_fn` síncrono ou assíncrono com tratamento seguro de exceções."""
        assert spec.restart_fn is not None
        try:
            if inspect.iscoroutinefunction(spec.restart_fn):
                outcome = await asyncio.wait_for(
                    spec.restart_fn(),
                    timeout=spec.probe_timeout_seconds,
                )
            else:
                raw_result = await asyncio.wait_for(
                    asyncio.to_thread(spec.restart_fn),
                    timeout=spec.probe_timeout_seconds,
                )
                if inspect.isawaitable(raw_result):
                    outcome = await asyncio.wait_for(
                        raw_result,
                        timeout=spec.probe_timeout_seconds,
                    )
                else:
                    outcome = raw_result
            if outcome is False:
                return False, "restart_fn_returned_false"
            return True, "restart_invoked"
        except TimeoutError:
            return False, f"restart_timeout_after_{spec.probe_timeout_seconds:.2f}s"
        except Exception as exc:
            sanitized_err = self._sanitize_diagnostic(f"{type(exc).__name__}: {exc}")
            return False, f"restart_exception:{sanitized_err}"

    async def self_heal(
        self,
        name: str,
        *,
        bus: MercurioEventBus | None = None,
        project_id: str = "pantheon-io",
        correlation_id: str | None = None,
    ) -> SelfHealOutcome:
        """Verifica saúde do nó e aplica self-healing com lock por serviço, cooldown e circuit breaker."""
        state = self._require_state(name)
        clean_project = (project_id or "").strip() if isinstance(project_id, str) else ""
        if not clean_project:
            raise ValueError("project_id não pode ser vazio.")
        if self.sanitizer.detect_threats(clean_project, path="project_id"):
            raise ValueError("project_id contém padrão bloqueado pelo Heimdall.")
        clean_project, _ = self.sanitizer.sanitize_text(clean_project)

        clean_corr: str | None = None
        if correlation_id is not None:
            if not isinstance(correlation_id, str) or len(correlation_id.strip()) < 8:
                raise ValueError("correlation_id deve ser uma string com pelo menos 8 caracteres.")
            clean_corr = correlation_id.strip()

        effective_bus = bus if bus is not None else self.bus

        async with state.lock:
            spec = state.spec
            probe_before = await self.probe_service(spec.name)
            now = self._clock()
            if probe_before.healthy:
                return SelfHealOutcome(
                    service_name=spec.name,
                    healed=True,
                    escalated=False,
                    action="noop_healthy",
                    attempts_used=state.restart_count,
                    max_restarts=spec.max_restarts,
                    circuit_state=state.circuit_state,
                    probe_before=probe_before,
                    probe_after=probe_before,
                    detail="service_already_healthy",
                )

            # Avaliação de circuit breaker aberto e janela de recuperação (half_open)
            if state.circuit_state == "open":
                elapsed_since_open = (
                    now - state.circuit_opened_at if state.circuit_opened_at is not None else 0.0
                )
                if spec.max_restarts > 0 and elapsed_since_open >= self.circuit_reset_seconds:
                    state.circuit_state = "half_open"
                else:
                    event_published = await self._emit_infra_event(
                        bus=effective_bus,
                        topic="atlas.infra.escalation",
                        project_id=clean_project,
                        priority="critical",
                        correlation_id=clean_corr,
                        payload={
                            "service_name": spec.name,
                            "url": spec.url,
                            "port": spec.port,
                            "action": "circuit_open",
                            "circuit_state": state.circuit_state,
                            "attempts_used": state.restart_count,
                            "max_restarts": spec.max_restarts,
                            "reason": "circuit_breaker_open",
                        },
                    )
                    return SelfHealOutcome(
                        service_name=spec.name,
                        healed=False,
                        escalated=True,
                        action="circuit_open",
                        attempts_used=state.restart_count,
                        max_restarts=spec.max_restarts,
                        circuit_state=state.circuit_state,
                        probe_before=probe_before,
                        event_topic="atlas.infra.escalation",
                        event_published=event_published,
                        detail="circuit_breaker_open_escalation",
                    )

            # Se orçamento de reinícios já foi esgotado (inclui max_restarts == 0)
            if state.circuit_state != "half_open" and state.restart_count >= spec.max_restarts:
                state.circuit_state = "open"
                state.circuit_opened_at = now
                event_published = await self._emit_infra_event(
                    bus=effective_bus,
                    topic="atlas.infra.escalation",
                    project_id=clean_project,
                    priority="critical",
                    correlation_id=clean_corr,
                    payload={
                        "service_name": spec.name,
                        "url": spec.url,
                        "port": spec.port,
                        "action": "circuit_open",
                        "circuit_state": state.circuit_state,
                        "attempts_used": state.restart_count,
                        "max_restarts": spec.max_restarts,
                        "reason": "max_restarts_exhausted",
                    },
                )
                return SelfHealOutcome(
                    service_name=spec.name,
                    healed=False,
                    escalated=True,
                    action="circuit_open",
                    attempts_used=state.restart_count,
                    max_restarts=spec.max_restarts,
                    circuit_state=state.circuit_state,
                    probe_before=probe_before,
                    event_topic="atlas.infra.escalation",
                    event_published=event_published,
                    detail="max_restarts_exhausted",
                )

            # Verificação de janela de cooldown entre reinícios consecutivos
            if state.last_restart_monotonic is not None and spec.cooldown_seconds > 0:
                elapsed = now - state.last_restart_monotonic
                if elapsed < spec.cooldown_seconds:
                    remaining = round(spec.cooldown_seconds - elapsed, 3)
                    return SelfHealOutcome(
                        service_name=spec.name,
                        healed=False,
                        escalated=False,
                        action="cooldown_active",
                        attempts_used=state.restart_count,
                        max_restarts=spec.max_restarts,
                        circuit_state=state.circuit_state,
                        probe_before=probe_before,
                        cooldown_remaining_seconds=remaining,
                        detail=f"cooldown_active:{remaining:.3f}s",
                    )

            # Sem hook de reinício configurado -> escalação imediata
            if spec.restart_fn is None:
                state.circuit_state = "open"
                state.circuit_opened_at = now
                event_published = await self._emit_infra_event(
                    bus=effective_bus,
                    topic="atlas.infra.escalation",
                    project_id=clean_project,
                    priority="critical",
                    correlation_id=clean_corr,
                    payload={
                        "service_name": spec.name,
                        "url": spec.url,
                        "port": spec.port,
                        "action": "escalated",
                        "circuit_state": state.circuit_state,
                        "attempts_used": state.restart_count,
                        "max_restarts": spec.max_restarts,
                        "reason": "restart_fn_not_configured",
                    },
                )
                return SelfHealOutcome(
                    service_name=spec.name,
                    healed=False,
                    escalated=True,
                    action="escalated",
                    attempts_used=state.restart_count,
                    max_restarts=spec.max_restarts,
                    circuit_state=state.circuit_state,
                    probe_before=probe_before,
                    event_topic="atlas.infra.escalation",
                    event_published=event_published,
                    detail="restart_fn_not_configured",
                )

            # Executa tentativa controlada de reinício
            was_half_open = state.circuit_state == "half_open"
            state.restart_count = 1 if was_half_open else state.restart_count + 1
            attempts_snapshot = state.restart_count

            restart_ok, restart_detail = await self._invoke_restart(spec)
            after_restart_now = self._clock()
            state.last_restart_monotonic = after_restart_now

            probe_after: HealthProbeResult | None = None
            if restart_ok:
                probe_after = await self.probe_service(spec.name)

            if restart_ok and probe_after is not None and probe_after.healthy:
                state.circuit_state = "closed"
                state.circuit_opened_at = None
                state.consecutive_failures = 0
                state.restart_count = 0
                event_published = await self._emit_infra_event(
                    bus=effective_bus,
                    topic="atlas.infra.healed",
                    project_id=clean_project,
                    priority="normal",
                    correlation_id=clean_corr,
                    payload={
                        "service_name": spec.name,
                        "url": spec.url,
                        "port": spec.port,
                        "action": "restarted",
                        "circuit_state": state.circuit_state,
                        "attempts_used": attempts_snapshot,
                        "max_restarts": spec.max_restarts,
                        "latency_ms": probe_after.latency_ms,
                    },
                )
                return SelfHealOutcome(
                    service_name=spec.name,
                    healed=True,
                    escalated=False,
                    action="restarted",
                    attempts_used=attempts_snapshot,
                    max_restarts=spec.max_restarts,
                    circuit_state=state.circuit_state,
                    probe_before=probe_before,
                    probe_after=probe_after,
                    event_topic="atlas.infra.healed",
                    event_published=event_published,
                    detail="service_healed_after_restart",
                )

            # Reinício falhou ou nó permaneceu insalubre
            budget_exhausted = was_half_open or state.restart_count >= spec.max_restarts
            if budget_exhausted:
                state.circuit_state = "open"
                state.circuit_opened_at = self._clock()
                safe_reason = self._sanitize_diagnostic(
                    restart_detail if not restart_ok else "unhealthy_after_restart"
                )
                event_published = await self._emit_infra_event(
                    bus=effective_bus,
                    topic="atlas.infra.escalation",
                    project_id=clean_project,
                    priority="critical",
                    correlation_id=clean_corr,
                    payload={
                        "service_name": spec.name,
                        "url": spec.url,
                        "port": spec.port,
                        "action": "escalated",
                        "circuit_state": state.circuit_state,
                        "attempts_used": attempts_snapshot,
                        "max_restarts": spec.max_restarts,
                        "reason": safe_reason,
                    },
                )
                return SelfHealOutcome(
                    service_name=spec.name,
                    healed=False,
                    escalated=True,
                    action="escalated",
                    attempts_used=attempts_snapshot,
                    max_restarts=spec.max_restarts,
                    circuit_state=state.circuit_state,
                    probe_before=probe_before,
                    probe_after=probe_after,
                    event_topic="atlas.infra.escalation",
                    event_published=event_published,
                    detail=safe_reason,
                )

            return SelfHealOutcome(
                service_name=spec.name,
                healed=False,
                escalated=False,
                action="restart_failed",
                attempts_used=attempts_snapshot,
                max_restarts=spec.max_restarts,
                circuit_state=state.circuit_state,
                probe_before=probe_before,
                probe_after=probe_after,
                detail=restart_detail if not restart_ok else "unhealthy_after_restart",
            )

    def build_sandbox_isolation_plan(
        self,
        service_name: str,
        *,
        memory_mb: int = 256,
        cpu_quota: float = 0.5,
        network_disabled: bool = True,
        read_only_root: bool = True,
        pids_limit: int = 64,
        timeout_seconds: int = 15,
        image: str = DEFAULT_SANDBOX_IMAGE,
        seccomp_profile: str = "default",
        runtime: Literal["docker", "podman"] = "docker",
        command: list[str] | None = None,
    ) -> SandboxIsolationPlan:
        """Gera plano de isolamento endurecido (Docker/seccomp/no-new-privileges) para o EvolutionMesh."""
        clean_service = _validate_service_name(service_name)

        if not isinstance(runtime, str) or runtime not in _VALID_RUNTIMES:
            raise ValueError("runtime inválido: utilize estritamente 'docker' ou 'podman'.")
        if not _is_strict_int(memory_mb) or not (32 <= memory_mb <= 8192):
            raise ValueError("memory_mb deve ser um inteiro entre 32 e 8192 MB.")
        if not _is_finite_number(cpu_quota) or not (0.05 <= float(cpu_quota) <= 8.0):
            raise ValueError("cpu_quota deve ser um número finito entre 0.05 e 8.0 CPUs.")
        if not _is_strict_int(pids_limit) or not (8 <= pids_limit <= 1024):
            raise ValueError("pids_limit deve ser um inteiro entre 8 e 1024.")
        if not _is_strict_int(timeout_seconds) or not (1 <= timeout_seconds <= 300):
            raise ValueError("timeout_seconds deve ser um inteiro entre 1 e 300 segundos.")

        if not isinstance(image, str):
            raise ValueError("image deve ser uma string OCI válida.")
        clean_image = image.strip()
        if not clean_image or ".." in clean_image or not _IMAGE_REF_RE.match(clean_image):
            raise ValueError(f"Referência de imagem OCI inválida: '{image}'.")

        if not isinstance(seccomp_profile, str):
            raise ValueError("seccomp_profile deve ser uma string.")
        clean_seccomp = seccomp_profile.strip()
        if (
            not clean_seccomp
            or clean_seccomp.lower() == "unconfined"
            or ".." in clean_seccomp
            or "/" in clean_seccomp
            or "\\" in clean_seccomp
            or not _SECCOMP_PROFILE_RE.match(clean_seccomp)
        ):
            raise ValueError(
                "seccomp_profile inválido ou inseguro: 'unconfined', caminhos de host e path traversal são proibidos."
            )

        validated_command: list[str] | None = None
        if command is not None:
            if not isinstance(command, list) or not command:
                raise ValueError("command deve ser uma lista não-vazia de strings.")
            validated_command = []
            for arg in command:
                if not isinstance(arg, str) or not arg or _CONTROL_CHAR_RE.search(arg):
                    raise ValueError(
                        "Cada argumento de command deve ser uma string não-vazia sem caracteres de controle."
                    )
                validated_command.append(arg)

        container_name = f"pantheon-sandbox-{clean_service.lower().replace('_', '-')}"
        security_controls: list[str] = [
            "drop_all_capabilities",
            "no_new_privileges",
            "non_root_user",
            "seccomp_enforced",
            "memory_swap_disabled",
            "pids_limit_enforced",
            "stop_timeout_enforced",
        ]
        warnings: list[str] = []
        hardening_score = 100
        tmpfs_mounts: dict[str, str] = {}

        docker_args: list[str] = [
            runtime,
            "run",
            "--rm",
            "--name",
            container_name,
            "--memory",
            f"{memory_mb}m",
            "--memory-swap",
            f"{memory_mb}m",
            "--cpus",
            f"{float(cpu_quota):.2f}",
            "--pids-limit",
            str(pids_limit),
            "--user",
            DEFAULT_SANDBOX_USER,
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges:true",
            "--security-opt",
            f"seccomp={clean_seccomp}",
            "--stop-timeout",
            str(timeout_seconds),
            "--label",
            "pantheon.managed=true",
            "--label",
            f"pantheon.service={clean_service}",
        ]

        if network_disabled:
            docker_args.extend(["--network", "none"])
            security_controls.append("network_disabled")
        else:
            warnings.append("network_access_enabled_reduces_sandbox_isolation")
            hardening_score -= 20

        if read_only_root:
            tmpfs_spec = "rw,noexec,nosuid,size=64m"
            tmpfs_mounts["/tmp"] = tmpfs_spec
            docker_args.extend(["--read-only", "--tmpfs", f"/tmp:{tmpfs_spec}"])
            security_controls.extend(["read_only_rootfs", "tmpfs_noexec_nosuid"])
        else:
            warnings.append("writable_rootfs_enabled_reduces_sandbox_isolation")
            hardening_score -= 15

        docker_args.append(clean_image)
        if validated_command is not None:
            docker_args.extend(validated_command)
        else:
            docker_args.extend(["python", "-I", "-S", "-u"])

        return SandboxIsolationPlan(
            service_name=clean_service,
            runtime=runtime,
            image=clean_image,
            memory_mb=memory_mb,
            cpu_quota=float(cpu_quota),
            pids_limit=pids_limit,
            timeout_seconds=timeout_seconds,
            network_disabled=network_disabled,
            read_only_root=read_only_root,
            no_new_privileges=True,
            drop_capabilities=("ALL",),
            seccomp_profile=clean_seccomp,
            user=DEFAULT_SANDBOX_USER,
            tmpfs_mounts=tmpfs_mounts,
            docker_args=docker_args,
            security_controls=security_controls,
            hardening_score=max(0, hardening_score),
            warnings=warnings,
        )


__all__ = [
    "AtlasAgentProtocol",
    "AtlasInfraAgent",
    "CircuitState",
    "ClockFn",
    "HealthCheckFn",
    "HealthProbeResult",
    "HealthStatus",
    "RestartFn",
    "SandboxIsolationPlan",
    "SelfHealAction",
    "SelfHealOutcome",
    "ServiceNodeSpec",
]
