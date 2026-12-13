"""Testes determinísticos do TraceBudget e HybridIntentRouter (Mercúrio + TAS)."""

from __future__ import annotations

import pytest

from mercurio.bus import MercurioEventBus, PantheonEvent
from mercurio.trace_budget import (
    TRACE_BUDGET_META_KEY,
    HybridIntentRouter,
    TraceBudget,
)
from tas.app.services.event_triage import TasEventTriageService


def test_deterministic_gate_resolves_routine_intents_without_llm() -> None:
    router = HybridIntentRouter()

    for text in (
        "Oi, como usar o painel?",
        "Consultar historico de notas da turma",
        "Alerta critico de latencia CPU em producao",
        "Formatar json da resposta do webhook",
    ):
        decision = router.route(text)
        assert decision.selected_tier == "deterministic"
        assert decision.deterministic_hit is True
        assert decision.degraded is False
        assert decision.estimated_saved_usd > 0.0

    # Similaridade de cosseno local >= 0.82 também evita chamada LLM
    cos_decision = router.route(
        "Qual a politica interna de reembolso escolar?",
        local_cosine_similarity=0.89,
    )
    assert cos_decision.selected_tier == "deterministic"
    assert cos_decision.rule_matched == "local_pgvector_cosine_hit"


def test_trace_budget_degrades_pro_to_flash_at_70pct_and_forces_deterministic_at_100pct() -> None:
    router = HybridIntentRouter(default_max_tokens=10_000, default_deadline_ms=3_000.0)

    # 1) Orçamento folgado + raciocínio profundo -> gemini-2.5-pro
    fresh = router.new_budget("trace-deep-01")
    d_pro = router.route("Diagnosticar causa raiz e propor arquitetura distribuida", budget=fresh)
    assert d_pro.requested_tier == "gemini-2.5-pro"
    assert d_pro.selected_tier == "gemini-2.5-pro"
    assert d_pro.degraded is False

    # 2) Pressão >= 70% de tokens (7200/10000) -> downgrade pro -> flash
    pressured_tokens = fresh.consume(tokens=7_200, cost_usd=0.01, latency_ms=400.0)
    d_flash = router.route("Diagnosticar causa raiz e propor arquitetura distribuida", budget=pressured_tokens)
    assert d_flash.requested_tier == "gemini-2.5-pro"
    assert d_flash.selected_tier == "gemini-2.5-flash"
    assert d_flash.degraded is True
    assert d_flash.degrade_reason == "budget_pressure_70pct_downgrade_pro_to_flash"

    # 3) Pressão >= 70% de latência (2200/3000ms) -> downgrade pro -> flash
    pressured_latency = fresh.consume(tokens=500, cost_usd=0.001, latency_ms=2_200.0)
    d_lat = router.route("Diagnosticar causa raiz e propor arquitetura distribuida", budget=pressured_latency)
    assert d_lat.selected_tier == "gemini-2.5-flash"
    assert d_lat.degraded is True
    assert d_lat.degrade_reason == "latency_pressure_70pct_downgrade_pro_to_flash"

    # 4) Deadline estourado (3100ms >= 3000ms) -> força deterministic
    exhausted = fresh.consume(tokens=1_000, cost_usd=0.002, latency_ms=3_100.0)
    d_det = router.route("Diagnosticar causa raiz e propor arquitetura distribuida", budget=exhausted)
    assert d_det.selected_tier == "deterministic"
    assert d_det.degraded is True
    assert d_det.degrade_reason == "deadline_exceeded_forced_deterministic"


@pytest.mark.asyncio
async def test_mercurio_child_event_and_tas_triage_propagate_trace_budget() -> None:
    bus = MercurioEventBus(enforce_heimdall=True)
    triage = TasEventTriageService()

    budget = TraceBudget(trace_id="corr-budget-99", max_tokens=5000, used_tokens=3600, deadline_ms=3000.0)
    origin = PantheonEvent(
        correlation_id="corr-budget-99",
        source="iris",
        topic="iris.signal.received",
        project_id="hemera-os",
        payload={
            "summary": "Elaborar plano estrategico de migracao multi-regiao",
            "requires_deep_reasoning": True,
        },
        metadata={TRACE_BUDGET_META_KEY: budget.to_metadata()},
    )

    decision = await triage.triage(origin, bus=bus)
    assert decision.accepted is True
    assert decision.routing is not None
    # Como o trace já estava em 72% de tokens, TAS degrada pro -> flash automaticamente
    assert decision.routing.selected_tier == "gemini-2.5-flash"
    assert decision.routing.degraded is True
    assert decision.prioritized_event is not None

    propagated = TraceBudget.from_metadata(decision.prioritized_event.metadata)
    assert propagated is not None
    assert propagated.trace_id == "corr-budget-99"
    assert propagated.downgraded is True

    # child_event derivado do evento do TAS continua preservando trace_budget automaticamente
    grandchild = decision.prioritized_event.child_event(
        source="zios",
        topic="zios.decision.created",
        payload={"ok": True},
    )
    assert TraceBudget.from_metadata(grandchild.metadata) is not None
    assert len(bus.dead_letters()) == 0
