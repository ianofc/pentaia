"""Testes determinísticos ATENA para o agente ARGOS (Pele & Sensores Táteis)."""

from __future__ import annotations

import math
import shutil
from pathlib import Path

import pytest
from pydantic import ValidationError

from mercurio.bus import MercurioEventBus, PantheonEvent
from pantheon_agents.argos import (
    ArgosAgentProtocol,
    ArgosSensorAgent,
    SensoryAssessment,
    SensoryReading,
    SensorThresholds,
)


def test_protocol_conformance_and_default_thresholds() -> None:
    agent = ArgosSensorAgent(node_name="pantheon-edge-01")
    assert isinstance(agent, ArgosAgentProtocol)

    t = agent.thresholds
    assert t.cpu_warn == 75.0
    assert t.cpu_critical == 90.0
    assert t.memory_warn == 80.0
    assert t.memory_critical == 92.0
    assert t.disk_warn == 85.0
    assert t.disk_critical == 95.0
    assert t.latency_warn_ms == 500.0
    assert t.latency_critical_ms == 1500.0
    assert t.queue_warn == 100
    assert t.queue_critical == 500

    with pytest.raises(ValidationError):
        SensorThresholds(cpu_warn=95.0, cpu_critical=80.0)

    with pytest.raises(ValidationError):
        SensorThresholds(queue_warn=600, queue_critical=200)


def test_read_local_environment_offline_and_probe_integration(tmp_path: Path) -> None:
    agent = ArgosSensorAgent(node_name="node-alpha")
    agent.attach_latency_probe("zios", 120.0)
    agent.attach_latency_probe("tas", 180.0)

    reading = agent.read_local_environment(path=tmp_path)
    assert isinstance(reading, SensoryReading)
    assert 0.0 <= reading.cpu_percent <= 100.0
    assert 0.0 <= reading.memory_percent <= 100.0
    assert 0.0 <= reading.disk_percent <= 100.0
    assert reading.avg_latency_ms == 150.0
    assert reading.queue_depth == 0
    assert reading.error_rate_percent == 0.0
    assert reading.source_node == "node-alpha"
    assert reading.recorded_at.tzinfo is not None

    # Caminho inexistente deve cair de forma segura no diretório pai existente
    missing_nested = tmp_path / "does" / "not" / "exist"
    fallback_reading = agent.read_local_environment(path=missing_nested)
    assert 0.0 <= fallback_reading.disk_percent <= 100.0


def test_read_local_environment_graceful_os_fallbacks(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    agent = ArgosSensorAgent(node_name="fallback-node")

    def _boom_disk(_path: Path) -> tuple[int, int, int]:
        raise OSError("disk unavailable")

    monkeypatch.setattr(shutil, "disk_usage", _boom_disk)
    monkeypatch.setattr(agent, "_sample_cpu_percent", lambda: 0.0)
    monkeypatch.setattr(agent, "_sample_memory_percent", lambda: 0.0)

    reading = agent.read_local_environment(path=tmp_path)
    assert reading.disk_percent == 0.0
    assert reading.cpu_percent == 0.0
    assert reading.memory_percent == 0.0


def test_latency_probe_validation_window_and_summary() -> None:
    agent = ArgosSensorAgent(max_probe_samples=3)

    for value in (100.0, 200.0, 300.0, 400.0):
        agent.attach_latency_probe("iris", value)

    # Buffer circular de tamanho 3 retém [200.0, 300.0, 400.0]
    assert agent.average_probe_latency_ms("iris") == 300.0

    agent.attach_latency_probe("mercurio", 60.0)
    summary = agent.latency_probe_summary()
    assert summary["iris"] == {
        "count": 3,
        "avg_ms": 300.0,
        "max_ms": 400.0,
        "last_ms": 400.0,
    }
    assert summary["mercurio"]["avg_ms"] == 60.0
    assert agent.average_probe_latency_ms() == 240.0

    with pytest.raises(ValueError):
        agent.attach_latency_probe("   ", 50.0)
    with pytest.raises(ValueError):
        agent.attach_latency_probe("zios", -1.0)
    with pytest.raises(ValueError):
        agent.attach_latency_probe("zios", math.nan)
    with pytest.raises(ValueError):
        agent.attach_latency_probe("zios", math.inf)

    agent.clear_latency_probes("mercurio")
    assert "mercurio" not in agent.latency_probe_summary()
    agent.clear_latency_probes()
    assert agent.average_probe_latency_ms() == 0.0


@pytest.mark.asyncio
async def test_sense_calm_warm_pain_critical_and_recovery_events() -> None:
    bus = MercurioEventBus()
    received: list[PantheonEvent] = []
    bus.subscribe("argos.sensor.*", lambda ev: received.append(ev))

    agent = ArgosSensorAgent(node_name="core-01")

    # 1. Estado calmo inicial: sem anomalias, sem spam no barramento
    calm_reading = SensoryReading(
        cpu_percent=22.0,
        memory_percent=38.0,
        disk_percent=41.0,
        avg_latency_ms=45.0,
        queue_depth=8,
        error_rate_percent=0.0,
        source_node="core-01",
    )
    calm_assessment = await agent.sense(calm_reading, project_id="hemera-os", bus=bus)
    assert isinstance(calm_assessment, SensoryAssessment)
    assert calm_assessment.status == "calm"
    assert calm_assessment.triggered_reflexes == []
    assert calm_assessment.anomalies == []
    assert calm_assessment.published_event_id is None
    assert len(received) == 0

    # 2. Estado warm: único alerta (temperatura de CPU)
    warm_reading = SensoryReading(
        cpu_percent=80.0,
        memory_percent=50.0,
        disk_percent=40.0,
        avg_latency_ms=120.0,
        queue_depth=20,
        error_rate_percent=0.2,
        source_node="core-01",
    )
    warm_assessment = await agent.sense(warm_reading, project_id="hemera-os", bus=bus)
    assert warm_assessment.status == "warm"
    assert warm_assessment.triggered_reflexes == ["throttle_non_critical"]
    assert len(warm_assessment.anomalies) == 1
    assert warm_assessment.anomalies[0]["metric"] == "cpu_percent"
    assert warm_assessment.published_event_id is not None
    assert len(received) == 1
    assert received[-1].source == "argos"
    assert received[-1].topic == "argos.sensor.reflex"
    assert received[-1].priority == "normal"
    assert received[-1].security.heimdall_verified is True

    # 3. Estado pain: pressão combinada (memória + disco) ou dor por taxa de erro
    pain_reading = SensoryReading(
        cpu_percent=55.0,
        memory_percent=84.0,
        disk_percent=88.0,
        avg_latency_ms=200.0,
        queue_depth=40,
        error_rate_percent=6.5,
        source_node="core-01",
    )
    pain_assessment = await agent.sense(pain_reading, project_id="hemera-os", bus=bus)
    assert pain_assessment.status == "pain"
    assert "trigger_hipnos_cleanup" in pain_assessment.triggered_reflexes
    assert "throttle_non_critical" in pain_assessment.triggered_reflexes
    assert "alert_atlas_self_heal" in pain_assessment.triggered_reflexes
    assert len(pain_assessment.anomalies) == 3
    assert received[-1].topic == "argos.sensor.reflex"
    assert received[-1].priority == "high"
    assert received[-1].target == "atlas"

    # 4. Estado critical_reflex: sobrecarga crítica dispara reflexo imediato de proteção
    critical_reading = SensoryReading(
        cpu_percent=96.5,
        memory_percent=94.0,
        disk_percent=96.0,
        avg_latency_ms=1850.0,
        queue_depth=620,
        error_rate_percent=18.0,
        source_node="core-01",
    )
    critical_assessment = await agent.sense(critical_reading, project_id="hemera-os", bus=bus)
    assert critical_assessment.status == "critical_reflex"
    assert set(critical_assessment.triggered_reflexes) == {
        "throttle_non_critical",
        "shed_load",
        "alert_atlas_self_heal",
        "trigger_hipnos_cleanup",
    }
    assert len(critical_assessment.anomalies) == 6
    assert critical_assessment.severity_score == 100.0
    assert received[-1].topic == "argos.sensor.reflex"
    assert received[-1].priority == "critical"
    assert received[-1].target == "atlas"
    assert received[-1].project_id == "hemera-os"

    # 5. Recuperação para calm após anomalia publica `argos.sensor.calm`
    recovered_assessment = await agent.sense(calm_reading, project_id="hemera-os", bus=bus)
    assert recovered_assessment.status == "calm"
    assert recovered_assessment.triggered_reflexes == []
    assert recovered_assessment.published_event_id is not None
    assert received[-1].source == "argos"
    assert received[-1].topic == "argos.sensor.calm"
    assert received[-1].priority == "low"
    assert received[-1].metadata["recovered"] is True
    assert received[-1].payload["previous_status"] == "critical_reflex"


@pytest.mark.asyncio
async def test_emit_calm_events_flag_and_hipnos_target_routing() -> None:
    bus = MercurioEventBus()
    events: list[PantheonEvent] = []
    bus.subscribe("argos.#", lambda ev: events.append(ev))

    agent = ArgosSensorAgent(bus=bus, emit_calm_events=True)

    calm = SensoryReading(cpu_percent=10.0, memory_percent=20.0, disk_percent=30.0)
    assessment = await agent.sense(calm)
    assert assessment.status == "calm"
    assert len(events) == 1
    assert events[0].topic == "argos.sensor.calm"
    assert events[0].priority == "low"

    # Apenas alerta de disco roteia alvo para HIPNOS
    disk_warn = SensoryReading(cpu_percent=15.0, memory_percent=25.0, disk_percent=89.0)
    disk_assessment = await agent.sense(disk_warn)
    assert disk_assessment.status == "warm"
    assert disk_assessment.triggered_reflexes == ["trigger_hipnos_cleanup"]
    assert events[-1].topic == "argos.sensor.reflex"
    assert events[-1].target == "hipnos"


@pytest.mark.asyncio
async def test_circular_history_heimdall_sanitization_and_sense_local(
    tmp_path: Path,
) -> None:
    bus = MercurioEventBus()
    captured: list[PantheonEvent] = []
    bus.subscribe("argos.sensor.*", lambda ev: captured.append(ev))

    agent = ArgosSensorAgent(max_history=3, bus=bus)

    for idx in range(5):
        await agent.sense(
            SensoryReading(
                cpu_percent=10.0 + idx,
                memory_percent=20.0,
                disk_percent=30.0,
                source_node=f"edge-{idx} ops@pantheon.io",
            )
        )

    history = agent.recent_readings()
    assert len(history) == 3
    assert [r.cpu_percent for r in history] == [12.0, 13.0, 14.0]
    assert agent.recent_readings(limit=2)[0].cpu_percent == 13.0
    assert agent.recent_readings(limit=0) == []
    assert len(agent.recent_assessments(limit=2)) == 2
    assert agent.recent_assessments(limit=0) == []

    # PII no source_node foi redigida pelo HeimdallSanitizer
    assert all("ops@pantheon.io" not in r.source_node for r in history)

    # Sonda crítica + sense_local dispara reflexo no barramento automaticamente
    agent.attach_latency_probe("tas", 1750.0)
    local_assessment = await agent.sense_local(path=tmp_path, project_id="pantheon-io")
    assert local_assessment.status == "critical_reflex"
    assert "shed_load" in local_assessment.triggered_reflexes
    assert captured[-1].topic == "argos.sensor.reflex"
    assert captured[-1].priority == "critical"

    snapshot = agent.health_snapshot()
    assert snapshot["agent"] == "argos"
    assert snapshot["last_status"] == "critical_reflex"
    assert snapshot["readings_stored"] == 3
    assert "tas" in snapshot["latency_probes"]
    assert snapshot["latest_reading"] is not None
