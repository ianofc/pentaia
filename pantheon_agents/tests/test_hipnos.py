"""Testes determinísticos ATENA para o agente HIPNOS (Sono, Memória, Autonomia e FinOps)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from mercurio.bus import MercurioEventBus, PantheonEvent
from pantheon_agents.hipnos import (
    HipnosAgentProtocol,
    HipnosSleepAgent,
    SleepCycleReport,
)
from zios.core.finops import ChronosFinOpsTracker
from zios.core.memory import ZiosMemory
from zios.db.vectors import SemanticMemoryStore


def test_hipnos_implements_runtime_protocol() -> None:
    agent = HipnosSleepAgent()
    assert isinstance(agent, HipnosAgentProtocol)


@pytest.mark.asyncio
async def test_sleep_cycle_consolidates_memories_detects_duplicates_and_emits_event(
    tmp_path: Path,
) -> None:
    bus = MercurioEventBus()
    received: list[PantheonEvent] = []
    bus.subscribe("hipnos.sleep.completed", lambda ev: received.append(ev))

    memory = ZiosMemory(user_id="ian", db_path=tmp_path / "mnemos.db")
    memory.persist("Configurar CORS seguro no FastAPI", "Usar allow_origins via env")
    memory.persist("  configurar   cors seguro no fastapi ", "usar allow_origins via env")
    memory.persist("otimizar pipeline de recomendacao TAS", "Ativar cache local no SARA")
    memory.persist("ping", "pong")
    memory.persist("   ", "")

    vector_store = SemanticMemoryStore(db_path=tmp_path / "vectors.db")
    finops = ChronosFinOpsTracker(db_path=tmp_path / "finops.db")
    await finops.record(
        model="gemini-2.5-flash",
        tokens_in=800,
        tokens_out=400,
        project_id="pantheon-io",
        service_name="zios",
    )

    agent = HipnosSleepAgent()
    report = await agent.run_sleep_cycle(
        user_id="ian",
        memory=memory,
        vector_store=vector_store,
        finops=finops,
        approval_stats={"approved": 9, "rejected": 1},
        project_id="pantheon-io",
        bus=bus,
    )

    assert isinstance(report, SleepCycleReport)
    assert report.cycle_id.startswith("hipnos-")
    assert datetime.fromisoformat(report.started_at) <= datetime.fromisoformat(report.completed_at)
    assert report.memories_consolidated >= 2
    # 1 duplicata normalizada + 2 registros de ruído ("ping"/"pong" e vazio)
    assert report.duplicates_pruned == 3
    assert report.autonomy_adjustments["action"] == "increase_autonomy"
    assert report.autonomy_adjustments["approval_rate"] == 0.9
    assert report.autonomy_adjustments["autonomy_delta"] > 0
    assert len(report.finops_recommendations) >= 1
    assert "gemini-2.5-flash" in " ".join(report.finops_recommendations)

    # Busca semântica confirma vetores consolidados no SemanticMemoryStore
    hits = vector_store.semantic_search("ian", "FastAPI CORS seguro", top_k=2)
    assert len(hits) >= 1
    assert "CORS" in hits[0].content or "cors" in hits[0].content.lower()

    # Evento publicado no Mercúrio e verificado pelo Heimdall
    assert len(received) == 1
    event = received[0]
    assert event.source == "hipnos"
    assert event.topic == "hipnos.sleep.completed"
    assert event.project_id == "pantheon-io"
    assert event.security.heimdall_verified is True
    assert event.payload["cycle_id"] == report.cycle_id
    assert event.payload["memories_consolidated"] == report.memories_consolidated
    assert event.payload["duplicates_pruned"] == 3

    # Segunda execução sem novas memórias é idempotente na consolidação vetorial
    report_second = await agent.run_sleep_cycle(
        user_id="ian",
        memory=memory,
        vector_store=vector_store,
        finops=finops,
        approval_stats={"approved": 9, "rejected": 1},
        project_id="pantheon-io",
        bus=bus,
    )
    assert report_second.memories_consolidated == 0
    assert len(agent.recent_cycles()) == 2
    assert agent.recent_cycles(limit=1)[0].cycle_id == report_second.cycle_id


@pytest.mark.asyncio
async def test_autonomy_recalibration_branches_and_high_priority_event() -> None:
    bus = MercurioEventBus()
    events: list[PantheonEvent] = []
    bus.subscribe("hipnos.#", lambda ev: events.append(ev))

    agent = HipnosSleepAgent()

    # 1. Alta rejeição -> reduce_autonomy_to_confirmation + prioridade high
    low_trust = await agent.run_sleep_cycle(
        approval_stats={"approved": 2, "rejected": 5},
        project_id="hemera-os",
        bus=bus,
    )
    assert low_trust.autonomy_adjustments["action"] == "reduce_autonomy_to_confirmation"
    assert low_trust.autonomy_adjustments["target_mode"] == "explicit_confirmation"
    assert low_trust.autonomy_adjustments["autonomy_delta"] < 0
    assert events[-1].priority == "high"

    # 2. Sinais equilibrados -> maintain_autonomy
    balanced = await agent.run_sleep_cycle(
        approval_stats={"approved": 7, "rejected": 2},
        project_id="hemera-os",
        bus=bus,
    )
    assert balanced.autonomy_adjustments["action"] == "maintain_autonomy"
    assert balanced.autonomy_adjustments["autonomy_delta"] == 0.0
    assert events[-1].priority == "normal"

    # 3. Sem dados -> maintain_autonomy seguro
    empty = await agent.run_sleep_cycle(
        approval_stats=None,
        project_id="hemera-os",
        bus=bus,
    )
    assert empty.autonomy_adjustments["action"] == "maintain_autonomy"
    assert empty.autonomy_adjustments["total_decisions"] == 0


@pytest.mark.asyncio
async def test_finops_analysis_recommends_flash_routing_local_cache_and_budget_guard(
    tmp_path: Path,
) -> None:
    tracker = ChronosFinOpsTracker(
        db_path=tmp_path / "finops_heavy.db",
        project_budgets_usd={"lyv": 0.02},
        warning_ratio=0.75,
    )

    for idx in range(12):
        await tracker.record(
            model="gemini-2.5-pro",
            tokens_in=1_500,
            tokens_out=1_000,
            project_id="lyv",
            service_name="zios",
            correlation_id=f"corr-hipnos-{idx:02d}",
        )

    agent = HipnosSleepAgent(
        finops_cost_threshold_usd=0.01,
        finops_calls_threshold=10,
        finops_tokens_threshold=10_000,
    )
    report = await agent.run_sleep_cycle(
        finops=tracker,
        project_id="lyv",
    )

    joined = " ".join(report.finops_recommendations).lower()
    assert "gemini-2.5-flash" in joined
    assert "cache local" in joined
    assert "tokens" in joined
    assert "orçamento" in joined


@pytest.mark.asyncio
async def test_sleep_cycle_defaults_offline_pii_sanitization_and_circular_history() -> None:
    bus = MercurioEventBus()
    captured: list[PantheonEvent] = []
    bus.subscribe("hipnos.sleep.completed", lambda ev: captured.append(ev))

    agent = HipnosSleepAgent(max_cycle_history=2)

    r1 = await agent.run_sleep_cycle(user_id="contato@empresa.com", bus=bus)
    r2 = await agent.run_sleep_cycle(user_id="pantheon-mesh", bus=bus)
    r3 = await agent.run_sleep_cycle(user_id="pantheon-mesh", bus=bus)

    # PII (e-mail) redigido no resumo pelo HeimdallSanitizer e no evento Mercúrio
    assert "contato@empresa.com" not in r1.summary
    assert captured[0].security.heimdall_verified is True
    assert captured[0].security.pii_redacted is True

    # Histórico circular respeita max_cycle_history=2
    history = agent.recent_cycles()
    assert len(history) == 2
    assert [item.cycle_id for item in history] == [r2.cycle_id, r3.cycle_id]

    # Serialização JSON-safe contém todos os campos obrigatórios do contrato
    serialized = r3.to_dict()
    expected_keys = {
        "cycle_id",
        "started_at",
        "completed_at",
        "memories_consolidated",
        "duplicates_pruned",
        "autonomy_adjustments",
        "finops_recommendations",
        "summary",
        "event_published",
    }
    assert set(serialized.keys()) == expected_keys


def test_detect_memory_redundancy_identifies_exact_duplicates_and_noise() -> None:
    agent = HipnosSleepAgent()
    result = agent.detect_memory_redundancy(
        [
            {"id": 1, "input_data": "Analisar logs do IRIS", "output_data": "Sem anomalias"},
            {"id": 2, "input_data": "analisar   logs do iris", "output_data": "sem anomalias"},
            {"id": 3, "input_data": "ok", "output_data": "ack"},
            {"id": 4, "input_data": "a", "output_data": "b"},
            {"id": 5, "input_data": "Revisar orçamento FinOps", "output_data": "Usar flash"},
        ]
    )

    assert result["total_scanned"] == 5
    assert result["unique_retained"] == 2
    assert result["duplicate_ids"] == [2]
    assert result["noise_ids"] == [3, 4]
    assert result["duplicates_pruned"] == 3
