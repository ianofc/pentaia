"""Testes determinísticos ATENA para o agente ATLAS (`pantheon_agents.atlas`)."""

from __future__ import annotations

import asyncio

import pytest

from mercurio.bus import MercurioEventBus, PantheonEvent
from pantheon_agents.atlas import (
    AtlasAgentProtocol,
    AtlasInfraAgent,
    HealthProbeResult,
    SandboxIsolationPlan,
    SelfHealOutcome,
    ServiceNodeSpec,
)


class FakeClock:
    """Relógio monotônico determinístico para testes offline sem sleeps reais."""

    def __init__(self, initial: float = 100.0) -> None:
        self._now = initial

    def __call__(self) -> float:
        return self._now

    def advance(self, seconds: float) -> None:
        self._now += seconds


def test_protocol_conformance_and_spec_validation() -> None:
    agent = AtlasInfraAgent()
    assert isinstance(agent, AtlasAgentProtocol)

    spec_from_port = ServiceNodeSpec(name="tas", port=8001)
    assert spec_from_port.url == "http://127.0.0.1:8001/health"
    assert spec_from_port.port == 8001

    spec_from_url = ServiceNodeSpec(name="zios", url="http://127.0.0.1:8002/health")
    assert spec_from_url.port == 8002

    agent.register_service(spec_from_port)
    agent.register_service(spec_from_url)
    assert [spec.name for spec in agent.list_services()] == ["tas", "zios"]
    assert agent.unregister_service("tas") is True
    assert agent.unregister_service("tas") is False

    with pytest.raises(ValueError):
        ServiceNodeSpec(name="../etc/passwd", port=8001)
    with pytest.raises(ValueError):
        ServiceNodeSpec(name="bad-port", port=70000)
    with pytest.raises(ValueError):
        ServiceNodeSpec(name="bad-restarts", max_restarts=-1)
    with pytest.raises(ValueError):
        ServiceNodeSpec(name="bad-cooldown", cooldown_seconds=-0.5)
    with pytest.raises(ValueError):
        ServiceNodeSpec(name="bad-timeout", probe_timeout_seconds=0.0)
    with pytest.raises(TypeError):
        agent.register_service("invalid-spec")  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_probe_service_sync_async_timeout_and_heimdall_sanitization() -> None:
    clock = FakeClock()
    agent = AtlasInfraAgent(clock=clock)

    async def async_ok() -> bool:
        return True

    async def slow_check() -> bool:
        await asyncio.sleep(0.2)
        return True

    def failing_with_pii() -> bool:
        raise RuntimeError("Falha de conexão para ops@pantheon.io CPF 123.456.789-00")

    agent.register_service(
        ServiceNodeSpec(name="iris", port=8003, health_check_fn=lambda: True)
    )
    agent.register_service(
        ServiceNodeSpec(name="mercurio", port=8004, health_check_fn=async_ok)
    )
    agent.register_service(
        ServiceNodeSpec(
            name="slow-node",
            port=8010,
            probe_timeout_seconds=0.02,
            health_check_fn=slow_check,
        )
    )
    agent.register_service(
        ServiceNodeSpec(name="broken-node", port=8011, health_check_fn=failing_with_pii)
    )
    agent.register_service(ServiceNodeSpec(name="no-check", port=8012))

    all_results = await agent.probe_all()
    assert set(all_results.keys()) == {
        "broken-node",
        "iris",
        "mercurio",
        "no-check",
        "slow-node",
    }

    assert isinstance(all_results["iris"], HealthProbeResult)
    assert all_results["iris"].healthy is True
    assert all_results["iris"].status == "healthy"
    assert all_results["mercurio"].healthy is True

    assert all_results["slow-node"].healthy is False
    assert all_results["slow-node"].detail == "probe_timeout"

    broken = all_results["broken-node"]
    assert broken.healthy is False
    assert broken.detail == "probe_exception"
    assert broken.error is not None
    assert "ops@pantheon.io" not in broken.error
    assert "123.456.789-00" not in broken.error
    assert "[REDACTED_EMAIL]" in broken.error
    assert "[REDACTED_CPF]" in broken.error

    assert all_results["no-check"].healthy is False
    assert all_results["no-check"].detail == "health_check_fn_not_configured"

    snapshot = agent.topology_snapshot()
    assert snapshot["agent"] == "atlas"
    assert snapshot["total_services"] == 5
    assert snapshot["healthy_services"] == 2
    assert "iris" in snapshot["services"]
    assert broken.to_dict()["service_name"] == "broken-node"

    with pytest.raises(KeyError):
        await agent.probe_service("unregistered")


@pytest.mark.asyncio
async def test_self_heal_noop_when_healthy_and_heals_on_failure_with_event() -> None:
    clock = FakeClock()
    bus = MercurioEventBus()
    captured: list[PantheonEvent] = []
    bus.subscribe("atlas.infra.#", lambda ev: captured.append(ev))

    agent = AtlasInfraAgent(clock=clock)
    state = {"healthy": True, "restarts": 0}

    async def restart_async() -> bool:
        state["restarts"] += 1
        state["healthy"] = True
        return True

    agent.register_service(
        ServiceNodeSpec(
            name="zios",
            port=8002,
            max_restarts=3,
            cooldown_seconds=5.0,
            health_check_fn=lambda: state["healthy"],
            restart_fn=restart_async,
        )
    )

    noop = await agent.self_heal("zios", bus=bus, project_id="pantheon-io")
    assert isinstance(noop, SelfHealOutcome)
    assert noop.healed is True
    assert noop.escalated is False
    assert noop.action == "noop_healthy"
    assert state["restarts"] == 0
    assert len(captured) == 0

    # Simula queda do serviço e valida self-healing bem-sucedido + evento no Mercúrio
    state["healthy"] = False
    healed = await agent.self_heal(
        "zios",
        bus=bus,
        project_id="hemera-os",
        correlation_id="corr-atlas-heal-001",
    )
    assert healed.healed is True
    assert healed.escalated is False
    assert healed.action == "restarted"
    assert healed.attempts_used == 1
    assert healed.circuit_state == "closed"
    assert healed.event_topic == "atlas.infra.healed"
    assert healed.event_published is True
    assert healed.probe_before.healthy is False
    assert healed.probe_after is not None and healed.probe_after.healthy is True
    assert state["restarts"] == 1

    assert len(captured) == 1
    event = captured[0]
    assert event.source == "atlas"
    assert event.topic == "atlas.infra.healed"
    assert event.project_id == "hemera-os"
    assert event.correlation_id == "corr-atlas-heal-001"
    assert event.security.heimdall_verified is True
    assert event.payload["service_name"] == "zios"
    assert healed.to_dict()["event_topic"] == "atlas.infra.healed"


@pytest.mark.asyncio
async def test_self_heal_cooldown_circuit_breaker_escalation_and_half_open_recovery() -> None:
    clock = FakeClock(initial=1000.0)
    bus = MercurioEventBus()
    events: list[PantheonEvent] = []
    bus.subscribe("atlas.infra.#", lambda ev: events.append(ev))

    agent = AtlasInfraAgent(bus=bus, circuit_reset_seconds=30.0, clock=clock)
    service_state = {"healthy": False, "restart_calls": 0, "recover_on_call": 3}

    def restart_node() -> bool:
        service_state["restart_calls"] += 1
        if service_state["restart_calls"] >= service_state["recover_on_call"]:
            service_state["healthy"] = True
        return True

    agent.register_service(
        ServiceNodeSpec(
            name="tas",
            port=8001,
            max_restarts=2,
            cooldown_seconds=10.0,
            health_check_fn=lambda: service_state["healthy"],
            restart_fn=restart_node,
        )
    )

    # Tentativa 1: reinicia mas permanece falho (orçamento ainda não esgotado)
    attempt1 = await agent.self_heal("tas", project_id="pantheon-io")
    assert attempt1.healed is False
    assert attempt1.escalated is False
    assert attempt1.action == "restart_failed"
    assert attempt1.attempts_used == 1
    assert attempt1.circuit_state == "closed"
    assert service_state["restart_calls"] == 1
    assert len(events) == 0

    # Chamada imediata dentro da janela de cooldown -> bloqueada sem novo reinício
    clock.advance(4.0)
    cooled = await agent.self_heal("tas", project_id="pantheon-io")
    assert cooled.healed is False
    assert cooled.escalated is False
    assert cooled.action == "cooldown_active"
    assert cooled.cooldown_remaining_seconds == pytest.approx(6.0)
    assert service_state["restart_calls"] == 1

    # Após cooldown expirar -> tentativa 2 esgota max_restarts e abre circuit breaker
    clock.advance(7.0)
    attempt2 = await agent.self_heal("tas", project_id="pantheon-io")
    assert attempt2.healed is False
    assert attempt2.escalated is True
    assert attempt2.action == "escalated"
    assert attempt2.attempts_used == 2
    assert attempt2.circuit_state == "open"
    assert attempt2.event_topic == "atlas.infra.escalation"
    assert attempt2.event_published is True
    assert service_state["restart_calls"] == 2
    assert len(events) == 1
    assert events[-1].topic == "atlas.infra.escalation"
    assert events[-1].priority == "critical"

    # Enquanto circuit breaker aberto (< circuit_reset_seconds), não executa restart_fn
    clock.advance(15.0)
    blocked = await agent.self_heal("tas", project_id="pantheon-io")
    assert blocked.healed is False
    assert blocked.escalated is True
    assert blocked.action == "circuit_open"
    assert blocked.circuit_state == "open"
    assert service_state["restart_calls"] == 2
    assert len(events) == 2
    assert events[-1].topic == "atlas.infra.escalation"
    assert "tas" in agent.topology_snapshot()["open_circuits"]

    # Após circuit_reset_seconds (>= 30s desde abertura), entra em half_open e recupera
    clock.advance(20.0)
    recovered = await agent.self_heal("tas", project_id="pantheon-io")
    assert recovered.healed is True
    assert recovered.escalated is False
    assert recovered.action == "restarted"
    assert recovered.circuit_state == "closed"
    assert recovered.event_topic == "atlas.infra.healed"
    assert service_state["restart_calls"] == 3
    assert len(events) == 3
    assert events[-1].topic == "atlas.infra.healed"
    assert agent.topology_snapshot()["open_circuits"] == []


@pytest.mark.asyncio
async def test_self_heal_escalates_without_restart_fn_and_on_restart_exception() -> None:
    clock = FakeClock()
    bus = MercurioEventBus()
    events: list[PantheonEvent] = []
    bus.subscribe("atlas.infra.#", lambda ev: events.append(ev))
    agent = AtlasInfraAgent(clock=clock)

    agent.register_service(
        ServiceNodeSpec(
            name="readonly-node",
            port=8020,
            max_restarts=2,
            health_check_fn=lambda: False,
            restart_fn=None,
        )
    )

    outcome = await agent.self_heal("readonly-node", bus=bus)
    assert outcome.healed is False
    assert outcome.escalated is True
    assert outcome.action == "escalated"
    assert outcome.detail == "restart_fn_not_configured"
    assert outcome.circuit_state == "open"
    assert events[-1].topic == "atlas.infra.escalation"

    def crashing_restart() -> bool:
        raise RuntimeError("Erro ao reiniciar para admin@pantheon.io")

    agent.register_service(
        ServiceNodeSpec(
            name="crashing-node",
            port=8021,
            max_restarts=1,
            cooldown_seconds=0.0,
            health_check_fn=lambda: False,
            restart_fn=crashing_restart,
        )
    )
    crash_outcome = await agent.self_heal("crashing-node", bus=bus)
    assert crash_outcome.healed is False
    assert crash_outcome.escalated is True
    assert crash_outcome.circuit_state == "open"
    assert "admin@pantheon.io" not in crash_outcome.detail
    assert "[REDACTED_EMAIL]" in crash_outcome.detail

    agent.reset_circuit("crashing-node")
    assert agent.get_service_state("crashing-node")["circuit_state"] == "closed"
    assert agent.get_service_state("crashing-node")["restart_count"] == 0


def test_build_sandbox_isolation_plan_hardening_and_validation() -> None:
    agent = AtlasInfraAgent()

    plan = agent.build_sandbox_isolation_plan(
        "zios_evolution",
        memory_mb=256,
        cpu_quota=0.5,
        network_disabled=True,
        read_only_root=True,
    )
    assert isinstance(plan, SandboxIsolationPlan)
    assert plan.service_name == "zios_evolution"
    assert plan.hardening_score == 100
    assert plan.warnings == []
    assert plan.no_new_privileges is True
    assert plan.drop_capabilities == ("ALL",)
    assert plan.seccomp_profile == "default"
    assert plan.tmpfs_mounts == {"/tmp": "rw,noexec,nosuid,size=64m"}

    args = plan.docker_args
    assert args[:3] == ["docker", "run", "--rm"]
    assert "--memory" in args and "256m" in args
    assert "--memory-swap" in args
    assert "--cpus" in args and "0.50" in args
    assert "--pids-limit" in args
    assert "--cap-drop" in args and "ALL" in args
    assert "no-new-privileges:true" in args
    assert "seccomp=default" in args
    assert "--stop-timeout" in args
    assert "--network" in args and "none" in args
    assert "--read-only" in args
    assert "/tmp:rw,noexec,nosuid,size=64m" in args
    assert args[-4:] == ["python", "-I", "-S", "-u"]

    serialized = plan.to_dict()
    assert serialized["hardening_score"] == 100
    assert serialized["service_name"] == "zios_evolution"

    relaxed = agent.build_sandbox_isolation_plan(
        "iris",
        memory_mb=512,
        cpu_quota=1.0,
        network_disabled=False,
        read_only_root=False,
        runtime="podman",
        command=["python", "-I", "worker.py"],
    )
    assert relaxed.runtime == "podman"
    assert relaxed.hardening_score == 65
    assert len(relaxed.warnings) == 2
    assert "--network" not in relaxed.docker_args
    assert "--read-only" not in relaxed.docker_args
    assert relaxed.docker_args[0] == "podman"
    assert relaxed.docker_args[-3:] == ["python", "-I", "worker.py"]

    with pytest.raises(ValueError):
        agent.build_sandbox_isolation_plan("../escape")
    with pytest.raises(ValueError):
        agent.build_sandbox_isolation_plan("tas", memory_mb=16)
    with pytest.raises(ValueError):
        agent.build_sandbox_isolation_plan("tas", cpu_quota=0.0)
    with pytest.raises(ValueError):
        agent.build_sandbox_isolation_plan("tas", seccomp_profile="unconfined")
    with pytest.raises(ValueError):
        agent.build_sandbox_isolation_plan("tas", image="bad image; rm -rf /")
    with pytest.raises(ValueError):
        agent.build_sandbox_isolation_plan("tas", timeout_seconds=0)
