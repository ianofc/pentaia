"""Testes determinísticos ATENA para o agente PROMETEU (Simulação de Futuros & Análise What-If)."""

from __future__ import annotations

import math

import pytest
from pydantic import ValidationError

from mercurio.bus import MercurioEventBus, PantheonEvent
from pantheon_agents.prometeu import (
    ForesightReport,
    OptionEvaluation,
    PrometeuAgentProtocol,
    PrometeuForesightAgent,
    ScenarioOption,
    SecurityBlockedError,
    SimulatedOutcome,
)
from zios.core.finops import estimate_cost_usd


def test_prometeu_implements_runtime_protocol() -> None:
    agent = PrometeuForesightAgent()
    assert isinstance(agent, PrometeuAgentProtocol)


@pytest.mark.asyncio
async def test_multi_option_simulation_finops_outcomes_and_mercurio_event() -> None:
    bus = MercurioEventBus()
    received: list[PantheonEvent] = []
    bus.subscribe("prometeu.foresight.evaluated", lambda ev: received.append(ev))

    opt_flash = ScenarioOption(
        option_id="opt-flash-canary",
        name="Rollout Canário com Gemini Flash",
        description="Ativa tráfego gradual de 10% com fallback automático.",
        estimated_latency_ms=220.0,
        failure_probability=0.04,
        impact_score=84.0,
        llm_model="gemini-2.5-flash",
        estimated_tokens_in=4_000,
        estimated_tokens_out=1_500,
        risk_level="low",
        reversible=True,
    )
    opt_pro = ScenarioOption(
        option_id="opt-pro-bigbang",
        name="Migração Big-Bang com Gemini Pro",
        description="Substitui 100% da malha em janela única sem rollback instantâneo.",
        estimated_latency_ms=1_400.0,
        failure_probability=0.22,
        impact_score=90.0,
        llm_model="gemini-2.5-pro",
        estimated_tokens_in=25_000,
        estimated_tokens_out=10_000,
        risk_level="high",
        reversible=False,
    )

    agent = PrometeuForesightAgent()
    report = await agent.simulate(
        "Escolher estratégia de atualização do roteador ZIOS",
        [opt_pro, opt_flash],
        risk_aversion=0.5,
        project_id="pantheon-io",
        bus=bus,
        correlation_id="corr-prometeu-2026",
    )

    assert isinstance(report, ForesightReport)
    assert report.simulation_id.startswith("prometeu-")
    assert report.correlation_id == "corr-prometeu-2026"
    assert report.project_id == "pantheon-io"
    assert report.best_option_id == "opt-flash-canary"
    assert report.best_option_name == "Rollout Canário com Gemini Flash"
    assert report.budget_usd is None
    assert report.budget_warning is False
    assert report.event_published is True
    assert len(report.evaluations) == 2

    # Apenas a melhor opção é marcada como recommended=True e vem primeiro
    best_eval, alt_eval = report.evaluations
    assert isinstance(best_eval, OptionEvaluation)
    assert best_eval.recommended is True
    assert alt_eval.recommended is False
    assert best_eval.option_id == "opt-flash-canary"
    assert best_eval.utility_score > alt_eval.utility_score
    assert best_eval.composite_risk_score < alt_eval.composite_risk_score
    assert best_eval.expected_cost_usd < alt_eval.expected_cost_usd

    # Verifica os 4 futuros e a aderência exata ao `estimate_cost_usd` no cenário nominal
    assert [o.scenario_label for o in best_eval.outcomes] == [
        "optimistic",
        "nominal",
        "stress",
        "degraded",
    ]
    for outcome in best_eval.outcomes:
        assert isinstance(outcome, SimulatedOutcome)
    nominal_flash = best_eval.outcomes[1]
    assert nominal_flash.projected_cost_usd == estimate_cost_usd(
        "gemini-2.5-flash", 4_000, 1_500
    )
    assert best_eval.outcomes[0].projected_latency_ms < best_eval.outcomes[1].projected_latency_ms
    assert best_eval.outcomes[1].projected_latency_ms < best_eval.outcomes[2].projected_latency_ms
    assert best_eval.outcomes[2].projected_latency_ms < best_eval.outcomes[3].projected_latency_ms
    assert best_eval.outcomes[0].success_probability >= best_eval.outcomes[3].success_probability

    # Justificativa e resumo em PT-BR
    assert best_eval.rationale.startswith("Recomendada:")
    assert "ação irreversível" in alt_eval.rationale
    assert "nível de risco elevado" in alt_eval.rationale
    assert "Simulação" in report.summary
    assert "Melhor caminho" in report.summary

    # Evento Mercúrio publicado com source="prometeu" e verificado pelo Heimdall
    assert len(received) == 1
    event = received[0]
    assert event.source == "prometeu"
    assert event.target == "mercurio"
    assert event.topic == "prometeu.foresight.evaluated"
    assert event.correlation_id == "corr-prometeu-2026"
    assert event.project_id == "pantheon-io"
    assert event.priority == "normal"
    assert event.security.heimdall_verified is True
    assert event.payload["best_option_id"] == "opt-flash-canary"
    assert event.payload["simulation_id"] == report.simulation_id

    # Serialização JSON-safe
    serialized = report.to_dict()
    assert serialized["best_option_id"] == "opt-flash-canary"
    assert len(serialized["evaluations"]) == 2


@pytest.mark.asyncio
async def test_risk_aversion_shifts_recommendation_between_bold_and_safe_options() -> None:
    opt_safe = ScenarioOption(
        option_id="safe-reversible",
        name="Caminho Seguro Reversível",
        description="Execução conservadora com rollback imediato.",
        estimated_latency_ms=180.0,
        failure_probability=0.04,
        impact_score=74.0,
        llm_model="gemini-2.5-flash",
        estimated_tokens_in=2_000,
        estimated_tokens_out=800,
        risk_level="low",
        reversible=True,
    )
    opt_bold = ScenarioOption(
        option_id="bold-irreversible",
        name="Caminho Ousado Irreversível",
        description="Alto ganho imediato, porém irreversível e com alto risco.",
        estimated_latency_ms=420.0,
        failure_probability=0.10,
        impact_score=96.0,
        llm_model="gemini-2.5-flash",
        estimated_tokens_in=3_000,
        estimated_tokens_out=1_200,
        risk_level="high",
        reversible=False,
    )

    agent = PrometeuForesightAgent()

    bold_report = await agent.simulate(
        "Otimização agressiva de throughput",
        [opt_safe, opt_bold],
        risk_aversion=0.0,
    )
    cautious_report = await agent.simulate(
        "Otimização agressiva de throughput",
        [opt_safe, opt_bold],
        risk_aversion=0.85,
    )

    assert bold_report.best_option_id == "bold-irreversible"
    assert cautious_report.best_option_id == "safe-reversible"
    assert bold_report.event_published is False

    bold_score_low_aversion = next(
        e.utility_score for e in bold_report.evaluations if e.option_id == "bold-irreversible"
    )
    bold_score_high_aversion = next(
        e.utility_score for e in cautious_report.evaluations if e.option_id == "bold-irreversible"
    )
    assert bold_score_high_aversion < bold_score_low_aversion


@pytest.mark.asyncio
async def test_budget_usd_and_latency_slo_penalties_and_budget_warning_event() -> None:
    bus = MercurioEventBus()
    events: list[PantheonEvent] = []
    bus.subscribe("prometeu.#", lambda ev: events.append(ev))

    opt_economical = ScenarioOption(
        option_id="econ-fast",
        name="Pipeline Econômico Flash",
        description="Usa gemini-2.5-flash com contexto enxuto e baixa latência.",
        estimated_latency_ms=150.0,
        failure_probability=0.05,
        impact_score=78.0,
        llm_model="gemini-2.5-flash",
        estimated_tokens_in=3_000,
        estimated_tokens_out=1_000,
        risk_level="low",
        reversible=True,
    )
    opt_expensive = ScenarioOption(
        option_id="pro-slow",
        name="Pipeline Premium Pro",
        description="Usa gemini-2.5-pro com janela extensa e alta latência.",
        estimated_latency_ms=1_500.0,
        failure_probability=0.04,
        impact_score=86.0,
        llm_model="gemini-2.5-pro",
        estimated_tokens_in=60_000,
        estimated_tokens_out=20_000,
        risk_level="low",
        reversible=True,
    )

    agent = PrometeuForesightAgent()

    # Orçamento suficiente para a opção econômica, mas violado pela cara; SLO de 500ms
    constrained = await agent.simulate(
        "Triagem contínua com teto FinOps e SLO rígido",
        [opt_economical, opt_expensive],
        budget_usd=0.02,
        latency_slo_ms=500.0,
        risk_aversion=0.6,
        bus=bus,
    )
    assert constrained.best_option_id == "econ-fast"
    assert constrained.budget_usd == 0.02
    assert constrained.budget_warning is False
    expensive_eval = next(e for e in constrained.evaluations if e.option_id == "pro-slow")
    assert "acima do orçamento" in expensive_eval.rationale
    assert "acima do SLO" in expensive_eval.rationale
    assert events[-1].priority == "normal"

    # Orçamento extremamente apertado -> até a melhor opção excede -> budget_warning=True e priority="high"
    tight = await agent.simulate(
        "Triagem sob restrição extrema de caixa",
        [opt_economical, opt_expensive],
        budget_usd=0.0001,
        risk_aversion=0.6,
        bus=bus,
    )
    assert tight.best_option_id == "econ-fast"
    assert tight.budget_warning is True
    assert "Alerta FinOps" in tight.summary
    assert events[-1].priority == "high"
    assert events[-1].payload["budget_warning"] is True


@pytest.mark.asyncio
async def test_heimdall_redacts_pii_and_blocks_sqli_and_path_traversal() -> None:
    bus = MercurioEventBus()
    captured: list[PantheonEvent] = []
    bus.subscribe("prometeu.foresight.evaluated", lambda ev: captured.append(ev))

    agent = PrometeuForesightAgent()

    # 1. PII/LGPD redigido antes de retornar o relatório e antes de publicar no Mercúrio
    pii_option = ScenarioOption(
        option_id="opt-pii-safe",
        name="Notificar titular joao.silva@empresa.com",
        description="Confirmar envio para CPF 123.456.789-01 e telefone (11) 98765-4321.",
        estimated_latency_ms=200.0,
        failure_probability=0.03,
        impact_score=80.0,
        risk_level="low",
        reversible=True,
    )
    report = await agent.simulate(
        "Migrar conta de maria@dominio.com (CPF 987.654.321-00)",
        [pii_option],
        project_id="cliente-admin@empresa.com",
        bus=bus,
    )

    combined_output = " ".join(
        [
            report.goal,
            report.project_id,
            report.best_option_name,
            report.summary,
            report.evaluations[0].name,
            report.evaluations[0].rationale,
        ]
    )
    for raw_pii in (
        "maria@dominio.com",
        "987.654.321-00",
        "joao.silva@empresa.com",
        "123.456.789-01",
        "98765-4321",
        "admin@empresa.com",
    ):
        assert raw_pii not in combined_output

    assert "[REDACTED_EMAIL]" in report.goal
    assert "[REDACTED_CPF]" in report.goal
    assert len(captured) == 1
    assert captured[0].security.heimdall_verified is True
    assert captured[0].security.pii_redacted is True
    assert "maria@dominio.com" not in str(captured[0].payload)

    # 2. Bloqueio de SQLi e path traversal em goal, option.name, option.description, project_id e correlation_id
    history_before = len(agent.recent_simulations())
    events_before = len(captured)

    safe_opt = ScenarioOption(
        option_id="opt-clean",
        name="Opção Limpa",
        description="Sem ameaças.",
        estimated_latency_ms=100.0,
        failure_probability=0.02,
        impact_score=70.0,
    )

    with pytest.raises(SecurityBlockedError):
        await agent.simulate(
            "Executar consulta ' OR '1'='1 no banco principal",
            [safe_opt],
            bus=bus,
        )

    with pytest.raises(SecurityBlockedError):
        await agent.simulate(
            "Validar migração",
            [
                ScenarioOption(
                    option_id="opt-sqli-name",
                    name="DROP TABLE users",
                    description="Descrição normal.",
                    estimated_latency_ms=100.0,
                    failure_probability=0.05,
                    impact_score=60.0,
                )
            ],
            bus=bus,
        )

    with pytest.raises(SecurityBlockedError):
        await agent.simulate(
            "Validar leitura",
            [
                ScenarioOption(
                    option_id="opt-traversal",
                    name="Leitura de arquivo",
                    description="Ler ../../etc/passwd antes de decidir.",
                    estimated_latency_ms=100.0,
                    failure_probability=0.05,
                    impact_score=60.0,
                )
            ],
            bus=bus,
        )

    with pytest.raises(SecurityBlockedError):
        await agent.simulate(
            "Validar projeto",
            [safe_opt],
            project_id="../../prod-secrets",
            bus=bus,
        )

    with pytest.raises(SecurityBlockedError):
        await agent.simulate(
            "Validar correlação",
            [safe_opt],
            correlation_id="../../corr-evil",
            bus=bus,
        )

    # Nenhuma simulação bloqueada polui o histórico ou o barramento
    assert len(agent.recent_simulations()) == history_before
    assert len(captured) == events_before


@pytest.mark.asyncio
async def test_strict_validations_circular_history_and_determinism() -> None:
    # 1. Validações Pydantic (NaN, Inf, extra="forbid", bool como número, limites)
    with pytest.raises(ValidationError):
        ScenarioOption(
            option_id="nan-opt",
            name="Latência NaN",
            description="Inválida",
            estimated_latency_ms=math.nan,
            failure_probability=0.1,
            impact_score=50.0,
        )

    with pytest.raises(ValidationError):
        ScenarioOption(
            option_id="inf-opt",
            name="Impacto Inf",
            description="Inválida",
            estimated_latency_ms=100.0,
            failure_probability=0.1,
            impact_score=math.inf,
        )

    with pytest.raises(ValidationError):
        ScenarioOption(
            option_id="bool-opt",
            name="Bool numérico",
            description="Inválida",
            estimated_latency_ms=True,  # type: ignore[arg-type]
            failure_probability=0.1,
            impact_score=50.0,
        )

    with pytest.raises(ValidationError):
        ScenarioOption(
            option_id="extra-opt",
            name="Campo extra",
            description="Inválida",
            estimated_latency_ms=100.0,
            failure_probability=0.1,
            impact_score=50.0,
            unknown_field="forbidden",  # type: ignore[call-arg]
        )

    with pytest.raises(ValueError):
        PrometeuForesightAgent(max_history=0)

    agent = PrometeuForesightAgent(max_history=2)
    opt_a = ScenarioOption(
        option_id="opt-a",
        name="Opção A",
        description="Caminho determinístico A.",
        estimated_latency_ms=250.0,
        failure_probability=0.05,
        impact_score=80.0,
        estimated_tokens_in=1_000,
        estimated_tokens_out=500,
    )
    opt_b = ScenarioOption(
        option_id="opt-b",
        name="Opção B",
        description="Caminho determinístico B.",
        estimated_latency_ms=600.0,
        failure_probability=0.15,
        impact_score=82.0,
        estimated_tokens_in=5_000,
        estimated_tokens_out=2_500,
    )

    # 2. Validações de entrada em `simulate`
    with pytest.raises(ValueError, match="ao menos uma"):
        await agent.simulate("Objetivo válido", [])

    with pytest.raises(ValueError, match="duplicado"):
        await agent.simulate("Objetivo válido", [opt_a, opt_a.model_copy()])

    for bad_aversion in (math.nan, math.inf, -0.1, 1.1, True):
        with pytest.raises(ValueError):
            await agent.simulate("Objetivo válido", [opt_a], risk_aversion=bad_aversion)  # type: ignore[arg-type]

    for bad_budget in (0.0, -1.0, math.nan, math.inf, False):
        with pytest.raises(ValueError):
            await agent.simulate("Objetivo válido", [opt_a], budget_usd=bad_budget)  # type: ignore[arg-type]

    for bad_slo in (0.0, -50.0, math.nan, math.inf):
        with pytest.raises(ValueError):
            await agent.simulate("Objetivo válido", [opt_a], latency_slo_ms=bad_slo)

    with pytest.raises(ValueError):
        await agent.simulate("   ", [opt_a])

    with pytest.raises(ValueError):
        await agent.simulate("Objetivo válido", [opt_a], project_id="   ")

    with pytest.raises(ValueError):
        await agent.simulate("Objetivo válido", [opt_a], correlation_id="short")

    # 3. Determinismo + histórico circular (maxlen=2)
    r1 = await agent.simulate("Decisão 1", [opt_a, opt_b], risk_aversion=0.5)
    r2 = await agent.simulate("Decisão 1", [opt_a, opt_b], risk_aversion=0.5)
    r3 = await agent.simulate("Decisão 3", [opt_a], risk_aversion=0.5)

    assert r1.best_option_id == r2.best_option_id
    assert r1.evaluations == r2.evaluations

    history = agent.recent_simulations()
    assert len(history) == 2
    assert [item.simulation_id for item in history] == [r2.simulation_id, r3.simulation_id]
    assert agent.recent_simulations(limit=1)[0].simulation_id == r3.simulation_id
    assert agent.recent_simulations(limit=0) == []
    assert agent.recent_simulations(limit=True) == []  # type: ignore[arg-type]
