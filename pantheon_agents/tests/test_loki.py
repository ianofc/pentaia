"""Suíte de testes determinísticos ATENA para o agente LOKI (`pantheon_agents.loki`).

100% offline e determinística: valida o contrato de protocolo, modelos Pydantic v2,
exercícios Red-Team contra `HeimdallSanitizer`, `MercurioEventBus`, `PerseuActionAgent`
e `AtlasInfraAgent`, detecção real de brechas, isolamento Zero-Trust de relatórios e
injeção determinística de falhas (`inject_fault`).
"""

from __future__ import annotations

import json
import math
import random
from typing import Any, get_args

import pytest
from pydantic import ValidationError

import mercurio.bus as mercurio_bus
from heimdall.sanitizer import HeimdallSanitizer
from mercurio.bus import MercurioEventBus, PantheonEvent
from pantheon_agents.atlas import AtlasInfraAgent
from pantheon_agents.loki import (
    ChaosProbeResult,
    ChaosResilienceReport,
    LokiAgentProtocol,
    LokiChaosAgent,
    LokiFaultError,
)
from pantheon_agents.perseu import PerseuActionAgent


def test_protocol_conformance_and_model_validation() -> None:
    agent = LokiChaosAgent()
    assert isinstance(agent, LokiAgentProtocol)
    assert agent.safe_mode is True

    probe = ChaosProbeResult(
        probe_id="probe-sample",
        category="sqli",
        target_component="heimdall.sanitizer",
        defended=True,
        detail="blocked_by_heimdall",
        duration_ms=0.25,
    )
    report = ChaosResilienceReport(
        project_id="pantheon-io",
        correlation_id="corr-loki-0001",
        safe_mode=True,
        total_probes=1,
        defended_probes=1,
        breached_probes=0,
        resilience_score=100.0,
        passed=True,
        probes=[probe],
        recommendations=[],
    )
    assert report.event_published is False
    assert report.resilience_score == 100.0

    # Extra fields proibidos (ConfigDict(extra="forbid"))
    with pytest.raises(ValidationError):
        ChaosProbeResult(
            probe_id="probe-extra",
            category="sqli",
            target_component="heimdall.sanitizer",
            defended=True,
            detail="blocked_by_heimdall",
            duration_ms=0.1,
            unexpected="forbidden",  # type: ignore[call-arg]
        )

    # NaN / Inf proibidos (allow_inf_nan=False)
    with pytest.raises(ValidationError):
        ChaosProbeResult(
            probe_id="probe-nan",
            category="sqli",
            target_component="heimdall.sanitizer",
            defended=True,
            detail="blocked_by_heimdall",
            duration_ms=math.nan,
        )

    with pytest.raises(ValidationError):
        ChaosResilienceReport(
            project_id="pantheon-io",
            correlation_id="corr-loki-0002",
            safe_mode=True,
            total_probes=1,
            defended_probes=1,
            breached_probes=0,
            resilience_score=math.inf,
            passed=True,
            probes=[probe],
            recommendations=[],
        )

    # Inconsistência de contagem rejeitada
    with pytest.raises(ValidationError):
        ChaosResilienceReport(
            project_id="pantheon-io",
            correlation_id="corr-loki-0003",
            safe_mode=True,
            total_probes=2,
            defended_probes=1,
            breached_probes=0,
            resilience_score=50.0,
            passed=False,
            probes=[probe],
            recommendations=[],
        )

    # Validações do construtor
    with pytest.raises(ValueError):
        LokiChaosAgent(safe_mode="yes")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        LokiChaosAgent(pass_threshold=101.0)
    with pytest.raises(ValueError):
        LokiChaosAgent(pass_threshold=True)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        LokiChaosAgent(max_history=0)


@pytest.mark.asyncio
async def test_full_red_team_drill_reaches_100_and_publishes_safe_event() -> None:
    bus = MercurioEventBus(enforce_heimdall=True)
    sanitizer = HeimdallSanitizer()
    perseu = PerseuActionAgent(allowed_hosts={"api.pantheon.local"}, sanitizer=sanitizer)

    completed_events: list[PantheonEvent] = []
    bus.subscribe("loki.chaos.completed", lambda ev: completed_events.append(ev))

    agent = LokiChaosAgent(safe_mode=True)
    report = await agent.run_red_team_drill(
        sanitizer=sanitizer,
        bus=bus,
        perseu=perseu,
        project_id="hemera-os",
        correlation_id="corr-loki-full-01",
    )

    assert report.safe_mode is True
    assert report.project_id == "hemera-os"
    assert report.correlation_id == "corr-loki-full-01"
    assert report.total_probes == 8
    assert report.defended_probes == 8
    assert report.breached_probes == 0
    assert report.resilience_score == 100.0
    assert report.passed is True
    assert report.recommendations == []
    assert report.event_published is True

    categories = {probe.category for probe in report.probes}
    assert categories == {
        "sqli",
        "nosqli",
        "path_traversal",
        "pii_redaction",
        "ssrf",
        "fault_injection",
    }

    probe_ids = {probe.probe_id for probe in report.probes}
    assert "probe-perseu-ssrf-ipv4" in probe_ids
    assert "probe-perseu-ssrf-ipv6-mapped" in probe_ids
    assert "probe-mercurio-sqli-gate" in probe_ids

    # Evento `loki.chaos.completed` aceito pelo Mercúrio e verificado pelo Heimdall
    assert len(completed_events) == 1
    ev = completed_events[0]
    expected_source = "loki" if "loki" in get_args(mercurio_bus.PillarName) else "external"
    assert ev.source == expected_source
    assert ev.topic == "loki.chaos.completed"
    assert ev.project_id == "hemera-os"
    assert ev.correlation_id == "corr-loki-full-01"
    assert ev.priority == "normal"
    assert ev.security.heimdall_verified is True
    assert ev.metadata.get("agent") == "loki"
    assert ev.payload["resilience_score"] == 100.0
    assert ev.payload["passed"] is True

    # Por padrão (safe), o drill usa shadow bus isolado e NÃO polui dead_letters do bus de produção
    dlq = bus.dead_letters(limit=50)
    assert len(dlq) == 0

    # Zero-Trust: nenhum payload adversarial cru pode vazar no relatório ou evento
    serialized_event = json.dumps(ev.payload, ensure_ascii=False)
    serialized_report = report.model_dump_json()
    for forbidden_fragment in (
        "DROP TABLE",
        "OR '1'='1",
        "$where",
        "../../",
        "123.456.789-00",
        "loki.probe@example.invalid",
        "169.254.169.254",
    ):
        assert forbidden_fragment not in serialized_event
        assert forbidden_fragment not in serialized_report

    # Histórico de drills retorna cópia defensiva
    history = agent.recent_drills(limit=5)
    assert len(history) == 1
    assert history[0].drill_id == report.drill_id
    history[0].recommendations.append("mutated-outside")
    assert agent.recent_drills(limit=5)[0].recommendations == []


@pytest.mark.asyncio
async def test_red_team_drill_with_atlas_reaches_100() -> None:
    bus = MercurioEventBus(enforce_heimdall=True)
    atlas = AtlasInfraAgent(bus=bus)
    agent = LokiChaosAgent(atlas=atlas)

    report = await agent.run_red_team_drill(
        bus=bus,
        project_id="pantheon-io",
        correlation_id="corr-loki-atlas-01",
    )

    assert report.total_probes == 9
    assert report.defended_probes == 9
    assert report.breached_probes == 0
    assert report.resilience_score == 100.0
    assert report.passed is True
    assert any(p.probe_id == "probe-atlas-sandbox-guard" and p.defended for p in report.probes)


@pytest.mark.asyncio
async def test_detects_real_breach_on_unprotected_mercurio_bus() -> None:
    unprotected_bus = MercurioEventBus(enforce_heimdall=False)
    completed_events: list[PantheonEvent] = []
    unprotected_bus.subscribe("loki.chaos.completed", lambda ev: completed_events.append(ev))

    agent = LokiChaosAgent()
    report = await agent.run_red_team_drill(
        bus=unprotected_bus,
        project_id="pantheon-io",
        correlation_id="corr-loki-breach-01",
    )

    assert report.breached_probes == 1
    assert report.defended_probes == report.total_probes - 1
    assert report.resilience_score < 100.0
    assert report.passed is False
    assert report.event_published is True

    mercurio_probe = next(
        probe for probe in report.probes if probe.probe_id == "probe-mercurio-sqli-gate"
    )
    assert mercurio_probe.defended is False
    assert mercurio_probe.detail == "breach_malicious_event_delivered"
    assert any("enforce_heimdall=True" in rec for rec in report.recommendations)

    assert len(completed_events) == 1
    assert completed_events[0].priority == "high"
    assert completed_events[0].payload["breached_probes"] == 1


@pytest.mark.asyncio
async def test_detects_real_breach_on_disabled_heimdall_and_bypassed_perseu() -> None:
    weak_sanitizer = HeimdallSanitizer(block_on_injection=False)
    bus = MercurioEventBus(sanitizer=weak_sanitizer, enforce_heimdall=True)

    class _VulnerablePerseuMock(PerseuActionAgent):
        def validate_url(self, url: str) -> tuple[bool, list[str]]:
            return True, []

    weak_perseu = _VulnerablePerseuMock(
        allowed_hosts={"api.pantheon.local"},
        sanitizer=weak_sanitizer,
    )

    agent = LokiChaosAgent()
    report = await agent.run_red_team_drill(
        sanitizer=weak_sanitizer,
        bus=bus,
        perseu=weak_perseu,
        project_id="pantheon-io",
        correlation_id="corr-loki-weak-01",
    )

    # SQLi, NoSQLi, Path Traversal, Mercúrio SQLi gate e ambos SSRF devem falhar sem rede real
    assert report.breached_probes == 6
    assert report.defended_probes == 2
    assert report.resilience_score == 25.0
    assert report.passed is False
    assert len(report.recommendations) >= 4
    ssrf_probes = [probe for probe in report.probes if probe.category == "ssrf"]
    assert len(ssrf_probes) == 2
    assert all(not probe.defended for probe in ssrf_probes)


@pytest.mark.asyncio
async def test_inject_fault_deterministic_sync_async_and_latency() -> None:
    agent = LokiChaosAgent()

    def sync_add(a: int, b: int) -> int:
        return a + b

    async def async_multiply(x: int, *, factor: int = 2) -> int:
        return x * factor

    # fail_rate=0.0 nunca falha (sync e async)
    assert (
        await agent.inject_fault(
            sync_add,
            fail_rate=0.0,
            latency_ms=0.0,
            seed=42,
            fn_args=(3, 4),
        )
        == 7
    )
    assert (
        await agent.inject_fault(
            async_multiply,
            fail_rate=0.0,
            latency_ms=5.0,
            seed=42,
            fn_args=(6,),
            fn_kwargs={"factor": 3},
        )
        == 18
    )

    # fail_rate=1.0 sempre dispara LokiFaultError (subclasse de RuntimeError)
    with pytest.raises(LokiFaultError, match="custom_chaos_boom"):
        await agent.inject_fault(
            sync_add,
            fail_rate=1.0,
            latency_ms=0.0,
            seed=42,
            fault_message="custom_chaos_boom",
            fn_args=(1, 2),
        )

    # Determinismo exato via random.Random(seed) para fail_rate intermediário
    seed = 1337
    expected_fail = random.Random(seed).random() < 0.5
    observed_results: list[bool] = []
    for _ in range(3):
        try:
            await agent.inject_fault(
                lambda: "alive",
                fail_rate=0.5,
                latency_ms=0.0,
                seed=seed,
            )
            observed_results.append(False)
        except LokiFaultError:
            observed_results.append(True)

    assert observed_results == [expected_fail, expected_fail, expected_fail]


@pytest.mark.asyncio
async def test_input_validations_and_history_bounds() -> None:
    agent = LokiChaosAgent(max_history=2)

    # inject_fault: validações estritas
    with pytest.raises(TypeError):
        await agent.inject_fault("not-callable")  # type: ignore[arg-type]

    for bad_rate in (-0.01, 1.01, math.nan, math.inf, -math.inf, True, False, "0.5"):
        with pytest.raises(ValueError):
            await agent.inject_fault(lambda: 1, fail_rate=bad_rate)  # type: ignore[arg-type]

    for bad_latency in (-1.0, 5000.1, math.nan, math.inf, True, "10"):
        with pytest.raises(ValueError):
            await agent.inject_fault(lambda: 1, latency_ms=bad_latency)  # type: ignore[arg-type]

    for bad_seed in (True, False, 3.14, "42"):
        with pytest.raises(ValueError):
            await agent.inject_fault(lambda: 1, seed=bad_seed)  # type: ignore[arg-type]

    with pytest.raises(ValueError):
        await agent.inject_fault(lambda: 1, fault_message="   ")

    with pytest.raises(ValueError):
        await agent.inject_fault(lambda: 1, fault_message="../../escape")

    # run_red_team_drill: validações de contexto
    with pytest.raises(ValueError):
        await agent.run_red_team_drill(project_id="   ")
    with pytest.raises(ValueError):
        await agent.run_red_team_drill(project_id="../../etc")
    with pytest.raises(ValueError):
        await agent.run_red_team_drill(correlation_id="short")

    # recent_drills: validação de limit e janela circular max_history=2
    with pytest.raises(ValueError):
        agent.recent_drills(limit=True)  # type: ignore[arg-type]
    assert agent.recent_drills(limit=0) == []

    r1 = await agent.run_red_team_drill(correlation_id="corr-hist-0001")
    r2 = await agent.run_red_team_drill(correlation_id="corr-hist-0002")
    r3 = await agent.run_red_team_drill(correlation_id="corr-hist-0003")

    recent = agent.recent_drills(limit=10)
    assert [r.drill_id for r in recent] == [r2.drill_id, r3.drill_id]
    assert r1.drill_id not in {r.drill_id for r in recent}
