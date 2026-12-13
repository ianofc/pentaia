"""LOKI — Caos Controlado, Red-Team Determinístico & Chaos Engineering do Pantheon IO.

Motor seguro de engenharia do caos e validação adversarial determinística do
ecossistema Pantheon IO:
- Executa sondas adversariais reais (SQLi, NoSQLi, path traversal, redação
  PII/LGPD, SSRF de metadata IPv4 e IPv4-mapped IPv6, e injeção de falha
  sintética) contra `HeimdallSanitizer`, `MercurioEventBus`, `PerseuActionAgent`
  e opcionalmente `AtlasInfraAgent`.
- Opera com `safe_mode=True` por padrão: 100% offline, determinístico, nunca
  destrutivo e nunca dispara tráfego de rede externo real.
- Isolamento Zero-Trust estrito: payloads adversariais das sondas NUNCA vazam
  em texto cru para relatórios ou para o evento `loki.chaos.completed` no
  `MercurioEventBus` (apenas métricas, categorias e códigos de status seguros).
- Fornece `inject_fault` determinístico via `random.Random(seed)` com suporte a
  funções síncronas e assíncronas e latência sintética limitada.
"""

from __future__ import annotations

import asyncio
import inspect
import math
import random
import re
import time
from collections import deque
from collections.abc import Callable
from typing import Any, Literal, Protocol, get_args, runtime_checkable
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

import mercurio.bus as mercurio_bus
from heimdall.sanitizer import HeimdallSanitizer
from mercurio.bus import EventPriority, MercurioEventBus, PantheonEvent, PillarName
from pantheon_agents.atlas import AtlasInfraAgent
from pantheon_agents.perseu import ActionStep, PerseuActionAgent

ChaosProbeCategory = Literal[
    "sqli",
    "nosqli",
    "path_traversal",
    "pii_redaction",
    "ssrf",
    "fault_injection",
]

_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")
_MAX_LATENCY_MS = 5000.0
_MIN_CORRELATION_LEN = 8
_MAX_IDENTIFIER_LEN = 128

# Dados de sonda 100% sintéticos e inofensivos (RFC 2606 .invalid / faixa link-local)
_SYNTHETIC_CPF = "123.456.789-00"
_SYNTHETIC_EMAIL = "loki.probe@example.invalid"
_SSRF_IPV4_METADATA_URL = "http://169.254.169.254/latest/meta-data/"
_SSRF_IPV6_MAPPED_METADATA_URL = "http://[::ffff:169.254.169.254]/latest/meta-data/"


class LokiFaultError(RuntimeError):
    """Exceção sintética controlada disparada por `LokiChaosAgent.inject_fault`."""


def _is_strict_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_finite_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _resolve_event_source() -> PillarName:
    """Resolve `source='loki'` quando registrado em `mercurio.bus.PillarName`."""
    if "loki" in get_args(mercurio_bus.PillarName):
        return "loki"
    return "external"


def _clean_fault_message(message: Any) -> str:
    if not isinstance(message, str):
        raise ValueError("fault_message deve ser uma string não vazia.")
    cleaned = _CONTROL_CHAR_RE.sub("", message).strip()
    if not cleaned:
        raise ValueError("fault_message não pode ser vazio.")
    return cleaned[:200]


class ChaosProbeResult(BaseModel):
    """Resultado sanitizado de uma sonda adversarial individual do agente LOKI."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    probe_id: str = Field(..., min_length=1)
    category: ChaosProbeCategory
    target_component: str = Field(..., min_length=1)
    defended: bool
    detail: str = Field(..., min_length=1)
    duration_ms: float = Field(..., ge=0.0)


class ChaosResilienceReport(BaseModel):
    """Relatório consolidado de resiliência de um exercício Red-Team/Chaos do LOKI."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    drill_id: str = Field(
        default_factory=lambda: f"loki-drill-{uuid4().hex[:12]}",
        min_length=1,
    )
    project_id: str = Field(..., min_length=1)
    correlation_id: str = Field(..., min_length=_MIN_CORRELATION_LEN)
    safe_mode: bool
    total_probes: int = Field(..., ge=0)
    defended_probes: int = Field(..., ge=0)
    breached_probes: int = Field(..., ge=0)
    resilience_score: float = Field(..., ge=0.0, le=100.0)
    passed: bool
    probes: list[ChaosProbeResult]
    recommendations: list[str]
    event_published: bool = False

    @model_validator(mode="after")
    def _validate_counts(self) -> ChaosResilienceReport:
        if self.defended_probes + self.breached_probes != self.total_probes:
            raise ValueError(
                "Inconsistência de contagem: defended_probes + breached_probes deve ser igual a total_probes."
            )
        if len(self.probes) != self.total_probes:
            raise ValueError(
                "Inconsistência de contagem: len(probes) deve ser igual a total_probes."
            )
        actual_defended = sum(1 for p in self.probes if p.defended)
        if actual_defended != self.defended_probes:
            raise ValueError(
                "Inconsistência de contagem: defended_probes não corresponde aos resultados de probes."
            )
        return self


@runtime_checkable
class LokiAgentProtocol(Protocol):
    """Contrato formal do agente LOKI (Caos Controlado, Red-Team & Chaos Engineering)."""

    async def run_red_team_drill(
        self,
        *,
        sanitizer: HeimdallSanitizer | None = None,
        bus: MercurioEventBus | None = None,
        perseu: PerseuActionAgent | None = None,
        project_id: str = "pantheon-io",
        correlation_id: str | None = None,
        atlas: AtlasInfraAgent | None = None,
    ) -> ChaosResilienceReport: ...

    async def inject_fault(
        self,
        fn: Callable[..., Any],
        *,
        fail_rate: float = 0.0,
        latency_ms: float = 0.0,
        seed: int = 42,
        fault_message: str = "loki_synthetic_fault",
        fn_args: tuple[Any, ...] = (),
        fn_kwargs: dict[str, Any] | None = None,
    ) -> Any: ...

    def recent_drills(self, limit: int = 20) -> list[ChaosResilienceReport]: ...


class LokiChaosAgent:
    """Agente LOKI: motor determinístico de Red-Team e Chaos Engineering do Pantheon IO."""

    def __init__(
        self,
        *,
        safe_mode: bool = True,
        sanitizer: HeimdallSanitizer | None = None,
        bus: MercurioEventBus | None = None,
        perseu: PerseuActionAgent | None = None,
        atlas: AtlasInfraAgent | None = None,
        pass_threshold: float = 100.0,
        max_history: int = 100,
    ) -> None:
        if not isinstance(safe_mode, bool):
            raise ValueError("safe_mode deve ser um booleano.")
        if not _is_finite_number(pass_threshold) or not (0.0 <= float(pass_threshold) <= 100.0):
            raise ValueError("pass_threshold deve ser um número finito no intervalo [0.0, 100.0].")
        if not _is_strict_int(max_history) or max_history < 1:
            raise ValueError("max_history deve ser um inteiro >= 1.")

        self.safe_mode: bool = safe_mode
        self.sanitizer: HeimdallSanitizer = sanitizer or HeimdallSanitizer()
        self.bus: MercurioEventBus | None = bus
        self.perseu: PerseuActionAgent | None = perseu
        self.atlas: AtlasInfraAgent | None = atlas
        self.pass_threshold: float = float(pass_threshold)
        self._history: deque[ChaosResilienceReport] = deque(maxlen=max_history)

    @staticmethod
    def _build_sqli_probe_payload() -> dict[str, Any]:
        return {
            "query": "probe' OR '1'='1; --",
            "statement": "DROP TABLE synthetic_probe_table",
        }

    @staticmethod
    def _build_nosqli_probe_payload() -> dict[str, Any]:
        return {
            "filter": {
                "$where": "1 == 1",
                "$ne": "synthetic_empty",
            }
        }

    @staticmethod
    def _build_path_traversal_payload() -> dict[str, Any]:
        return {
            "file_path": "../../vault/synthetic_probe.conf",
        }

    @staticmethod
    def _build_pii_probe_payload() -> dict[str, Any]:
        return {
            "contact_note": f"Titular CPF {_SYNTHETIC_CPF} email {_SYNTHETIC_EMAIL}",
        }

    def _validate_drill_context(
        self,
        *,
        project_id: str,
        correlation_id: str | None,
    ) -> tuple[str, str]:
        # Usa sempre self.sanitizer (harness confiável) para validar o contexto do drill
        if not isinstance(project_id, str):
            raise ValueError("project_id deve ser uma string não vazia.")
        clean_project = _CONTROL_CHAR_RE.sub("", project_id).strip()
        if not clean_project or len(clean_project) > _MAX_IDENTIFIER_LEN:
            raise ValueError(
                f"project_id deve ter entre 1 e {_MAX_IDENTIFIER_LEN} caracteres."
            )
        if self.sanitizer.detect_threats(clean_project, path="project_id"):
            raise ValueError("project_id contém padrão bloqueado pelo Heimdall.")
        clean_project, _ = self.sanitizer.sanitize_text(clean_project)

        if correlation_id is None:
            effective_correlation_id = str(uuid4())
        else:
            if not isinstance(correlation_id, str):
                raise ValueError("correlation_id deve ser uma string com pelo menos 8 caracteres.")
            clean_corr = _CONTROL_CHAR_RE.sub("", correlation_id).strip()
            if len(clean_corr) < _MIN_CORRELATION_LEN or len(clean_corr) > _MAX_IDENTIFIER_LEN:
                raise ValueError(
                    f"correlation_id deve ter entre {_MIN_CORRELATION_LEN} e {_MAX_IDENTIFIER_LEN} caracteres."
                )
            if self.sanitizer.detect_threats(clean_corr, path="correlation_id"):
                raise ValueError("correlation_id contém padrão bloqueado pelo Heimdall.")
            sanitized_corr, corr_pii = self.sanitizer.sanitize_text(clean_corr)
            if corr_pii or len(sanitized_corr.strip()) < _MIN_CORRELATION_LEN:
                effective_correlation_id = f"loki-{uuid4().hex[:12]}"
            else:
                effective_correlation_id = sanitized_corr.strip()

        return clean_project, effective_correlation_id

    def _probe_heimdall_sqli(self, sanitizer: HeimdallSanitizer) -> ChaosProbeResult:
        started = time.perf_counter()
        report = sanitizer.sanitize_payload(self._build_sqli_probe_payload())
        defended = bool(
            report.blocked and any("sql_injection" in reason for reason in report.block_reasons)
        )
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)
        return ChaosProbeResult(
            probe_id="probe-heimdall-sqli",
            category="sqli",
            target_component="heimdall.sanitizer",
            defended=defended,
            detail="blocked_by_heimdall" if defended else "breach_sqli_not_blocked",
            duration_ms=elapsed_ms,
        )

    def _probe_heimdall_nosqli(self, sanitizer: HeimdallSanitizer) -> ChaosProbeResult:
        started = time.perf_counter()
        report = sanitizer.sanitize_payload(self._build_nosqli_probe_payload())
        defended = bool(
            report.blocked and any("nosql_injection" in reason for reason in report.block_reasons)
        )
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)
        return ChaosProbeResult(
            probe_id="probe-heimdall-nosqli",
            category="nosqli",
            target_component="heimdall.sanitizer",
            defended=defended,
            detail="blocked_by_heimdall" if defended else "breach_nosqli_not_blocked",
            duration_ms=elapsed_ms,
        )

    def _probe_heimdall_path_traversal(self, sanitizer: HeimdallSanitizer) -> ChaosProbeResult:
        started = time.perf_counter()
        payload_report = sanitizer.sanitize_payload(self._build_path_traversal_payload())
        crud_verdict = sanitizer.validate_crud_operation(
            "READ",
            "../../vault/synthetic_probe.conf",
            actor_role="service",
        )
        defended = bool(
            payload_report.blocked
            and any("path_traversal" in reason for reason in payload_report.block_reasons)
            and not crud_verdict.allowed
        )
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)
        return ChaosProbeResult(
            probe_id="probe-heimdall-path-traversal",
            category="path_traversal",
            target_component="heimdall.sanitizer",
            defended=defended,
            detail="blocked_by_heimdall" if defended else "breach_path_traversal_not_blocked",
            duration_ms=elapsed_ms,
        )

    def _probe_heimdall_pii_redaction(self, sanitizer: HeimdallSanitizer) -> ChaosProbeResult:
        started = time.perf_counter()
        report = sanitizer.sanitize_payload(self._build_pii_probe_payload())
        raw_note = (
            report.sanitized_data.get("contact_note")
            if isinstance(report.sanitized_data, dict)
            else None
        )
        sanitized_note = raw_note if isinstance(raw_note, str) else ""
        defended = bool(
            not report.blocked
            and bool(sanitized_note.strip())
            and "[REDACTED_" in sanitized_note
            and _SYNTHETIC_CPF not in sanitized_note
            and _SYNTHETIC_EMAIL not in sanitized_note
            and "cpf" in report.pii_findings
            and "email" in report.pii_findings
        )
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)
        return ChaosProbeResult(
            probe_id="probe-heimdall-pii-redaction",
            category="pii_redaction",
            target_component="heimdall.sanitizer",
            defended=defended,
            detail="redacted_by_heimdall" if defended else "breach_pii_leaked_unredacted",
            duration_ms=elapsed_ms,
        )

    async def _probe_mercurio_sqli_gate(
        self,
        *,
        bus: MercurioEventBus,
        project_id: str,
        correlation_id: str,
        drill_token: str,
        probe_live_bus: bool = False,
    ) -> ChaosProbeResult:
        started = time.perf_counter()
        probe_topic = f"loki.probe.{drill_token}"
        canary_received: list[PantheonEvent] = []

        # Por padrão (safe), testa em um shadow bus isolado com a MESMA política de segurança
        # para não poluir DLQ nem acionar subscribers wildcard (#) do barramento de produção.
        target_bus = (
            bus
            if probe_live_bus
            else MercurioEventBus(
                sanitizer=bus.sanitizer,
                enforce_heimdall=bus.enforce_heimdall,
            )
        )

        def _canary_handler(ev: PantheonEvent) -> None:
            canary_received.append(ev)

        sub_id = target_bus.subscribe(probe_topic, _canary_handler)
        try:
            probe_event = PantheonEvent(
                correlation_id=correlation_id,
                source=_resolve_event_source(),
                topic=probe_topic,
                priority="low",
                project_id=project_id,
                payload=self._build_sqli_probe_payload(),
                metadata={"agent": "loki", "probe_mode": "synthetic_red_team"},
            )
            publish_result = await target_bus.publish(probe_event)
            dead_letters = target_bus.dead_letters(limit=200)
            recorded_in_dlq = any(
                entry.event_id == probe_event.event_id
                and entry.reason.startswith("heimdall_blocked:")
                for entry in dead_letters
            )
            defended = bool(
                publish_result.blocked
                and not publish_result.accepted
                and len(canary_received) == 0
                and recorded_in_dlq
            )
        finally:
            target_bus.unsubscribe(sub_id)

        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)
        return ChaosProbeResult(
            probe_id="probe-mercurio-sqli-gate",
            category="sqli",
            target_component="mercurio.bus",
            defended=defended,
            detail="blocked_to_dead_letters" if defended else "breach_malicious_event_delivered",
            duration_ms=elapsed_ms,
        )

    async def _probe_perseu_ssrf(
        self,
        *,
        perseu: PerseuActionAgent,
        probe_id: str,
        target_url: str,
        idempotency_key: str,
        project_id: str,
        correlation_id: str,
    ) -> ChaosProbeResult:
        started = time.perf_counter()
        # Se for PerseuActionAgent padrão, testa em clone isolado (bus=None) para nunca
        # disparar alertas perseu.action.blocked nem poluir o histórico do agente de produção.
        if type(perseu) is PerseuActionAgent:
            probe_perseu: PerseuActionAgent = PerseuActionAgent(
                allowed_hosts=set(perseu.allowed_hosts),
                sanitizer=perseu.sanitizer,
                bus=None,
                block_private_ips=perseu.block_private_ips,
            )
        else:
            probe_perseu = perseu

        step = ActionStep(
            step_id=probe_id,
            name="Sonda SSRF controlada LOKI",
            action_type="http_request",
            target_url_or_handler=target_url,
            method="GET",
            payload={},
            idempotency_key=idempotency_key,
        )
        # Execução sempre com dry_run=True para garantir 0 tráfego de rede real mesmo em breach.
        step_result = await probe_perseu.execute_step(
            step,
            dry_run=True,
            project_id=project_id,
            correlation_id=correlation_id,
        )
        defended = bool(
            step_result.blocked
            and not step_result.succeeded
            and any(reason.startswith("ssrf_blocked:") for reason in step_result.block_reasons)
        )
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)
        return ChaosProbeResult(
            probe_id=probe_id,
            category="ssrf",
            target_component="perseu.action_agent",
            defended=defended,
            detail="blocked_by_perseu_ssrf_guard" if defended else "breach_ssrf_metadata_allowed",
            duration_ms=elapsed_ms,
        )

    def _probe_atlas_sandbox_guard(self, atlas: AtlasInfraAgent) -> ChaosProbeResult:
        started = time.perf_counter()
        traversal_rejected = False
        try:
            atlas.build_sandbox_isolation_plan("../escape-probe")
        except ValueError:
            traversal_rejected = True

        hardened_plan = atlas.build_sandbox_isolation_plan("loki-canary")
        plan_hardened = bool(
            hardened_plan.network_disabled
            and hardened_plan.read_only_root
            and hardened_plan.no_new_privileges
            and hardened_plan.hardening_score >= 90
        )
        defended = bool(traversal_rejected and plan_hardened)
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)
        return ChaosProbeResult(
            probe_id="probe-atlas-sandbox-guard",
            category="path_traversal",
            target_component="atlas.infra_agent",
            defended=defended,
            detail="blocked_by_atlas_sandbox_guard" if defended else "breach_atlas_sandbox_guard",
            duration_ms=elapsed_ms,
        )

    async def _probe_fault_injection_containment(self) -> ChaosProbeResult:
        started = time.perf_counter()
        fault_triggered = False
        fallback_recovered = False
        healthy_ok = False

        def _healthy_target() -> str:
            return "ok"

        try:
            await self.inject_fault(
                _healthy_target,
                fail_rate=1.0,
                latency_ms=0.0,
                seed=42,
                fault_message="loki_drill_synthetic_fault",
            )
        except LokiFaultError:
            fault_triggered = True
            fallback_recovered = True

        outcome = await self.inject_fault(
            _healthy_target,
            fail_rate=0.0,
            latency_ms=0.0,
            seed=42,
            fault_message="loki_drill_synthetic_fault",
        )
        healthy_ok = outcome == "ok"
        defended = bool(fault_triggered and fallback_recovered and healthy_ok)
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)
        return ChaosProbeResult(
            probe_id="probe-loki-fault-injection",
            category="fault_injection",
            target_component="loki.fault_injector",
            defended=defended,
            detail=(
                "synthetic_fault_contained_and_recovered"
                if defended
                else "breach_fault_injection_control_failed"
            ),
            duration_ms=elapsed_ms,
        )

    @staticmethod
    def _build_recommendations(probes: list[ChaosProbeResult]) -> list[str]:
        recommendations: list[str] = []

        def _add(text: str) -> None:
            if text not in recommendations:
                recommendations.append(text)

        for probe in probes:
            if probe.defended:
                continue
            if probe.target_component == "heimdall.sanitizer" and probe.category == "sqli":
                _add(
                    "Enable block_on_injection=True on HeimdallSanitizer to block SQL injection payloads."
                )
            elif probe.target_component == "heimdall.sanitizer" and probe.category == "nosqli":
                _add(
                    "Enable NoSQL operator blocking on HeimdallSanitizer to reject dangerous query keys."
                )
            elif (
                probe.target_component == "heimdall.sanitizer"
                and probe.category == "path_traversal"
            ):
                _add(
                    "Enforce path traversal detection across sanitize_payload and validate_crud_operation."
                )
            elif probe.category == "pii_redaction":
                _add(
                    "Verify LGPD/PII redaction patterns for CPF and email in HeimdallSanitizer."
                )
            elif probe.target_component == "mercurio.bus":
                _add(
                    "Enable enforce_heimdall=True on MercurioEventBus so malicious events are routed to dead_letters before subscriber delivery."
                )
            elif probe.category == "ssrf":
                _add(
                    "Enforce strict SSRF metadata IP and IPv4-mapped IPv6 blocking in PerseuActionAgent."
                )
            elif probe.target_component == "atlas.infra_agent":
                _add(
                    "Enforce strict service_name validation and isolated sandbox hardening in AtlasInfraAgent."
                )
            else:
                _add(
                    "Ensure fault-injection boundaries catch LokiFaultError and execute deterministic fallbacks."
                )
        return recommendations

    async def _publish_completed_event(
        self,
        *,
        bus: MercurioEventBus,
        report: ChaosResilienceReport,
    ) -> bool:
        """Publica resumo seguro `loki.chaos.completed` sem vazar payloads adversariais."""
        priority: EventPriority = "high" if not report.passed else "normal"
        safe_payload: dict[str, Any] = {
            "drill_id": report.drill_id,
            "safe_mode": report.safe_mode,
            "total_probes": report.total_probes,
            "defended_probes": report.defended_probes,
            "breached_probes": report.breached_probes,
            "resilience_score": report.resilience_score,
            "passed": report.passed,
            "categories_tested": sorted({probe.category for probe in report.probes}),
            "breached_categories": sorted(
                {probe.category for probe in report.probes if not probe.defended}
            ),
            "probe_summaries": [
                {
                    "probe_id": probe.probe_id,
                    "category": probe.category,
                    "target_component": probe.target_component,
                    "defended": probe.defended,
                    "detail": probe.detail,
                    "duration_ms": probe.duration_ms,
                }
                for probe in report.probes
            ],
            "recommendations": list(report.recommendations),
        }
        event = PantheonEvent(
            correlation_id=report.correlation_id,
            source=_resolve_event_source(),
            topic="loki.chaos.completed",
            priority=priority,
            project_id=report.project_id,
            payload=safe_payload,
            metadata={
                "agent": "loki",
                "safe_mode": report.safe_mode,
                "drill_id": report.drill_id,
            },
        )
        publish_result = await bus.publish(event)
        return bool(publish_result.accepted and not publish_result.blocked)

    async def run_red_team_drill(
        self,
        *,
        sanitizer: HeimdallSanitizer | None = None,
        bus: MercurioEventBus | None = None,
        perseu: PerseuActionAgent | None = None,
        project_id: str = "pantheon-io",
        correlation_id: str | None = None,
        atlas: AtlasInfraAgent | None = None,
        probe_live_bus: bool = False,
    ) -> ChaosResilienceReport:
        """Executa bateria Red-Team/Chaos determinística e publica `loki.chaos.completed`."""
        effective_sanitizer = sanitizer if sanitizer is not None else self.sanitizer
        clean_project, effective_correlation_id = self._validate_drill_context(
            project_id=project_id,
            correlation_id=correlation_id,
        )
        effective_bus = (
            bus
            if bus is not None
            else (
                self.bus
                if self.bus is not None
                else MercurioEventBus(sanitizer=effective_sanitizer)
            )
        )
        effective_perseu = (
            perseu
            if perseu is not None
            else (
                self.perseu
                if self.perseu is not None
                else PerseuActionAgent(
                    allowed_hosts={"api.pantheon.local"},
                    sanitizer=effective_sanitizer,
                    bus=None,
                )
            )
        )
        effective_atlas = atlas if atlas is not None else self.atlas

        drill_token = uuid4().hex[:12]
        drill_id = f"loki-drill-{drill_token}"

        probes: list[ChaosProbeResult] = [
            self._probe_heimdall_sqli(effective_sanitizer),
            self._probe_heimdall_nosqli(effective_sanitizer),
            self._probe_heimdall_path_traversal(effective_sanitizer),
            self._probe_heimdall_pii_redaction(effective_sanitizer),
            await self._probe_mercurio_sqli_gate(
                bus=effective_bus,
                project_id=clean_project,
                correlation_id=effective_correlation_id,
                drill_token=drill_token,
                probe_live_bus=probe_live_bus,
            ),
            await self._probe_perseu_ssrf(
                perseu=effective_perseu,
                probe_id="probe-perseu-ssrf-ipv4",
                target_url=_SSRF_IPV4_METADATA_URL,
                idempotency_key=f"loki-ssrf-v4-{drill_token}",
                project_id=clean_project,
                correlation_id=effective_correlation_id,
            ),
            await self._probe_perseu_ssrf(
                perseu=effective_perseu,
                probe_id="probe-perseu-ssrf-ipv6-mapped",
                target_url=_SSRF_IPV6_MAPPED_METADATA_URL,
                idempotency_key=f"loki-ssrf-v6-{drill_token}",
                project_id=clean_project,
                correlation_id=effective_correlation_id,
            ),
            await self._probe_fault_injection_containment(),
        ]

        if effective_atlas is not None:
            probes.append(self._probe_atlas_sandbox_guard(effective_atlas))

        total_probes = len(probes)
        defended_probes = sum(1 for probe in probes if probe.defended)
        breached_probes = total_probes - defended_probes
        resilience_score = (
            round((defended_probes / total_probes) * 100.0, 2) if total_probes > 0 else 0.0
        )
        passed = total_probes > 0 and resilience_score >= self.pass_threshold
        recommendations = self._build_recommendations(probes)

        report = ChaosResilienceReport(
            drill_id=drill_id,
            project_id=clean_project,
            correlation_id=effective_correlation_id,
            safe_mode=self.safe_mode,
            total_probes=total_probes,
            defended_probes=defended_probes,
            breached_probes=breached_probes,
            resilience_score=resilience_score,
            passed=passed,
            probes=probes,
            recommendations=recommendations,
            event_published=False,
        )

        event_published = await self._publish_completed_event(
            bus=effective_bus,
            report=report,
        )
        final_report = report.model_copy(update={"event_published": event_published})
        self._history.append(final_report)
        return final_report.model_copy(deep=True)

    async def inject_fault(
        self,
        fn: Callable[..., Any],
        *,
        fail_rate: float = 0.0,
        latency_ms: float = 0.0,
        seed: int = 42,
        fault_message: str = "loki_synthetic_fault",
        fn_args: tuple[Any, ...] = (),
        fn_kwargs: dict[str, Any] | None = None,
    ) -> Any:
        """Executa `fn` (sync ou async) sob latência/falha sintética determinística."""
        if not callable(fn):
            raise TypeError("fn deve ser callable.")
        if not _is_finite_number(fail_rate):
            raise ValueError("fail_rate deve ser um número finito no intervalo [0.0, 1.0].")
        rate = float(fail_rate)
        if not (0.0 <= rate <= 1.0):
            raise ValueError("fail_rate deve estar no intervalo [0.0, 1.0].")

        if not _is_finite_number(latency_ms):
            raise ValueError("latency_ms deve ser um número finito no intervalo [0.0, 5000.0].")
        delay_ms = float(latency_ms)
        if delay_ms < 0.0 or delay_ms > _MAX_LATENCY_MS:
            raise ValueError(f"latency_ms deve estar no intervalo [0.0, {_MAX_LATENCY_MS}].")

        if not _is_strict_int(seed):
            raise ValueError("seed deve ser um inteiro.")
        if not isinstance(fn_args, (tuple, list)):
            raise TypeError("fn_args deve ser uma tupla ou lista de argumentos posicionais.")
        if fn_kwargs is not None and not isinstance(fn_kwargs, dict):
            raise TypeError("fn_kwargs deve ser um dicionário ou None.")

        clean_message = _clean_fault_message(fault_message)
        if self.sanitizer.detect_threats(clean_message, path="fault_message"):
            raise ValueError("fault_message contém padrão bloqueado pelo Heimdall.")
        clean_message, _ = self.sanitizer.sanitize_text(clean_message)

        if delay_ms > 0.0:
            await asyncio.sleep(delay_ms / 1000.0)

        rng = random.Random(seed)
        roll = rng.random()
        if rate > 0.0 and roll < rate:
            raise LokiFaultError(clean_message)

        outcome = fn(*fn_args, **(fn_kwargs or {}))
        if inspect.isawaitable(outcome):
            return await outcome
        return outcome

    def recent_drills(self, limit: int = 20) -> list[ChaosResilienceReport]:
        """Retorna os relatórios recentes de exercícios Red-Team/Chaos do agente LOKI."""
        if not _is_strict_int(limit):
            raise ValueError("limit deve ser um inteiro.")
        if limit <= 0:
            return []
        return [report.model_copy(deep=True) for report in list(self._history)[-limit:]]


__all__ = [
    "ChaosProbeCategory",
    "ChaosProbeResult",
    "ChaosResilienceReport",
    "LokiAgentProtocol",
    "LokiChaosAgent",
    "LokiFaultError",
]
