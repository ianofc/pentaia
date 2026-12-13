"""Testes determinísticos ATENA para o agente ARIADNE (Linhagem Causal, Causa-Raiz & Grafos)."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from mercurio.bus import MercurioEventBus, PantheonEvent
from pantheon_agents.ariadne import (
    ARIADNE_LINEAGE_TOPIC,
    ARIADNE_SOURCE,
    AriadneAgentProtocol,
    AriadneLineageAgent,
    DeadLetterFinding,
    DependencyGraphAnalysis,
    LineageHop,
    LineageTraceReport,
)

_HTML_TAG_RE = re.compile(r"<[a-zA-Z/][^>]*>")
_QUOTED_NODE_RE = re.compile(r'^\s*[A-Za-z0-9_]+\["[^"]+"\]\s*$')


def _assert_clean_mermaid(diagram: str) -> None:
    lines = [line for line in diagram.splitlines() if line.strip()]
    assert lines, "Diagrama Mermaid não pode ser vazio."
    assert lines[0].strip() == "flowchart LR"
    assert _HTML_TAG_RE.search(diagram) is None, f"Tag HTML proibida no Mermaid:\n{diagram}"
    assert "<" not in diagram, f"Caractere '<' proibido no Mermaid:\n{diagram}"

    node_lines = [
        line
        for line in lines[1:]
        if "-->" not in line and ".->" not in line
    ]
    assert node_lines, "Diagrama Mermaid deve declarar ao menos um nó."
    for node_line in node_lines:
        assert _QUOTED_NODE_RE.match(node_line), (
            f"Declaração de nó fora do formato id[\"label\"]: {node_line}"
        )


def test_protocol_conformance_and_strict_pydantic_models() -> None:
    agent = AriadneLineageAgent()
    assert isinstance(agent, AriadneAgentProtocol)

    with pytest.raises(ValidationError):
        LineageHop(
            step_index=0,
            event_id="ev-1",
            timestamp="2026-01-01T00:00:00+00:00",
            source="iris",
            topic="iris.trends.detected",
            priority="normal",
            unexpected_field="boom",  # type: ignore[call-arg]
        )

    with pytest.raises(ValidationError):
        DeadLetterFinding(
            event_id="ev-2",
            topic="iris.trends.detected",
            reason="handler_error:RuntimeError:fail",
            recorded_at="2026-01-01T00:00:00+00:00",
            extra_key=123,  # type: ignore[call-arg]
        )

    with pytest.raises(ValidationError):
        DependencyGraphAnalysis(
            nodes=["iris"],
            edge_count=0,
            mermaid_diagram='flowchart LR\n    n0["iris"]',
            unknown=True,  # type: ignore[call-arg]
        )

    with pytest.raises(ValueError):
        AriadneLineageAgent(max_scan=0)
    with pytest.raises(ValueError):
        AriadneLineageAgent(max_scan=True)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        AriadneLineageAgent(max_cycles=0)


@pytest.mark.asyncio
async def test_trace_correlation_reconstructs_iris_tas_zios_pipeline() -> None:
    bus = MercurioEventBus()
    agent = AriadneLineageAgent()
    correlation_id = "corr-iris-tas-zios-001"
    base_time = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)

    # Evento de outro correlation_id para provar isolamento estrito
    await bus.publish(
        PantheonEvent(
            correlation_id="corr-unrelated-999999",
            timestamp=base_time,
            source="argos",
            target="atlas",
            topic="argos.sensor.reflex",
            project_id="pantheon-io",
            payload={"metric": "cpu_percent"},
        )
    )

    # Publica fora de ordem cronológica propositalmente para testar ordenação temporal
    ev_zios = PantheonEvent(
        correlation_id=correlation_id,
        timestamp=base_time + timedelta(seconds=10),
        source="zios",
        target="mercurio",
        topic="zios.insight.generated",
        priority="high",
        project_id="pantheon-io",
        payload={"summary": "Plano sintetizado para contato@pantheon.io"},
    )
    ev_iris = PantheonEvent(
        correlation_id=correlation_id,
        timestamp=base_time,
        source="iris",
        target="tas",
        topic="iris.trends.detected",
        priority="normal",
        project_id="pantheon-io",
        payload={"trend": "ia-autonoma"},
    )
    ev_tas = PantheonEvent(
        correlation_id=correlation_id,
        timestamp=base_time + timedelta(seconds=5),
        source="tas",
        target="zios",
        topic="tas.triage.ranked",
        priority="normal",
        project_id="pantheon-io",
        payload={"score": 0.96},
    )

    await bus.publish(ev_zios)
    await bus.publish(ev_iris)
    await bus.publish(ev_tas)

    report = await agent.trace_correlation(
        correlation_id,
        bus=bus,
        project_id="pantheon-io",
        publish_report=False,
    )

    assert isinstance(report, LineageTraceReport)
    assert report.found is True
    assert report.correlation_id == correlation_id
    assert report.project_id == "pantheon-io"
    assert report.total_hops == 3
    assert report.dead_letters == []
    assert report.event_published is False

    # Ordem cronológica exata: IRIS -> TAS -> ZIOS -> MERCURIO
    assert [hop.step_index for hop in report.hops] == [0, 1, 2]
    assert [hop.source for hop in report.hops] == ["iris", "tas", "zios"]
    assert [hop.target for hop in report.hops] == ["tas", "zios", "mercurio"]
    assert [hop.topic for hop in report.hops] == [
        "iris.trends.detected",
        "tas.triage.ranked",
        "zios.insight.generated",
    ]
    assert all(hop.heimdall_verified is True for hop in report.hops)
    assert report.hops[2].pii_redacted is True
    assert report.agents_involved == ["iris", "tas", "zios", "mercurio"]

    assert "limpo" in report.root_cause_summary.lower()
    assert "3 salto(s)" in report.root_cause_summary
    assert "PII/segredos" in report.root_cause_summary

    _assert_clean_mermaid(report.mermaid_diagram)
    assert "h0 --> h1" in report.mermaid_diagram
    assert "h1 --> h2" in report.mermaid_diagram
    assert "iris.trends.detected" in report.mermaid_diagram
    assert "tas.triage.ranked" in report.mermaid_diagram
    assert "zios.insight.generated" in report.mermaid_diagram


@pytest.mark.asyncio
async def test_trace_correlation_not_found_returns_clean_report() -> None:
    bus = MercurioEventBus()
    agent = AriadneLineageAgent()

    report = await agent.trace_correlation(
        "corr-inexistente-0001",
        bus=bus,
        project_id="pantheon-io",
    )

    assert report.found is False
    assert report.total_hops == 0
    assert report.agents_involved == []
    assert report.hops == []
    assert report.dead_letters == []
    assert "Nenhum evento" in report.root_cause_summary
    _assert_clean_mermaid(report.mermaid_diagram)


@pytest.mark.asyncio
async def test_trace_correlation_detects_heimdall_block_root_cause() -> None:
    bus = MercurioEventBus()
    agent = AriadneLineageAgent()
    correlation_id = "corr-heimdall-block-01"

    # Primeiro salto válido (IRIS -> TAS)
    ok_event = PantheonEvent(
        correlation_id=correlation_id,
        source="iris",
        target="tas",
        topic="iris.trends.detected",
        project_id="pantheon-io",
        payload={"signal": "ok"},
    )
    ok_res = await bus.publish(ok_event)
    assert ok_res.accepted is True

    # Segundo salto com SQLi bloqueado pelo Heimdall -> vai direto para dead_letters
    blocked_event = ok_event.child_event(
        source="tas",
        target="zios",
        topic="tas.triage.ranked",
        payload={"query": "'; DROP TABLE users; --"},
    )
    blocked_res = await bus.publish(blocked_event)
    assert blocked_res.blocked is True

    report = await agent.trace_correlation(
        correlation_id,
        bus=bus,
        project_id="pantheon-io",
        publish_report=True,
    )

    assert report.found is True
    assert report.total_hops == 1
    assert len(report.dead_letters) == 1
    assert report.dead_letters[0].topic == "tas.triage.ranked"
    assert report.dead_letters[0].reason.startswith("heimdall_blocked:")
    assert "heimdall" in report.agents_involved
    assert "Heimdall" in report.root_cause_summary
    assert "bloqueio" in report.root_cause_summary.lower()
    assert report.event_published is True
    _assert_clean_mermaid(report.mermaid_diagram)
    assert "bloqueio Heimdall" in report.mermaid_diagram


@pytest.mark.asyncio
async def test_trace_correlation_detects_subscriber_failure_and_redacts_pii() -> None:
    bus = MercurioEventBus()
    agent = AriadneLineageAgent()
    correlation_id = "corr-subscriber-fail-01"

    def broken_subscriber(_event: PantheonEvent) -> None:
        raise RuntimeError(
            "Falha ao processar cliente 123.456.789-00 com ../etc/passwd e <b>html</b>"
        )

    sub_id = bus.subscribe("tas.triage.*", broken_subscriber)

    ev = PantheonEvent(
        correlation_id=correlation_id,
        source="tas",
        target="zios",
        topic="tas.triage.ranked",
        project_id="pantheon-io",
        payload={"score": 0.91},
    )
    pub_res = await bus.publish(ev)
    assert pub_res.accepted is True
    assert pub_res.failed_count == 1

    report = await agent.trace_correlation(
        correlation_id,
        bus=bus,
        project_id="pantheon-io",
        publish_report=True,
    )

    assert report.found is True
    assert report.total_hops == 1
    assert len(report.dead_letters) == 1
    finding = report.dead_letters[0]
    assert finding.subscriber_id == sub_id
    assert finding.reason.startswith("handler_error:RuntimeError:")
    # PII, path traversal e tags HTML na exceção foram neutralizados
    assert "123.456.789-00" not in finding.reason
    assert "../" not in finding.reason
    assert "<b>" not in finding.reason

    assert sub_id in report.root_cause_summary
    assert "subscriber" in report.root_cause_summary.lower()
    # Mesmo com ameaça neutralizada na exceção original, o relatório é publicado com sucesso
    assert report.event_published is True
    _assert_clean_mermaid(report.mermaid_diagram)
    assert "erro subscriber" in report.mermaid_diagram


@pytest.mark.asyncio
async def test_trace_correlation_publish_report_no_self_reference_or_loop() -> None:
    bus = MercurioEventBus()
    agent = AriadneLineageAgent()
    correlation_id = "corr-no-loop-99999"

    traced_events: list[PantheonEvent] = []
    bus.subscribe(ARIADNE_LINEAGE_TOPIC, lambda ev: traced_events.append(ev))

    await bus.publish(
        PantheonEvent(
            correlation_id=correlation_id,
            source="iris",
            target="tas",
            topic="iris.trends.detected",
            project_id="hemera-os",
            payload={"signal": "quantum"},
        )
    )

    first = await agent.trace_correlation(
        correlation_id,
        bus=bus,
        project_id="hemera-os",
        publish_report=True,
    )
    second = await agent.trace_correlation(
        correlation_id,
        bus=bus,
        project_id="hemera-os",
        publish_report=True,
    )

    assert first.event_published is True
    assert second.event_published is True
    assert len(traced_events) == 2
    assert all(ev.source == ARIADNE_SOURCE for ev in traced_events)
    assert all(ev.topic == ARIADNE_LINEAGE_TOPIC for ev in traced_events)
    assert all(ev.correlation_id == correlation_id for ev in traced_events)
    assert all(ev.security.heimdall_verified is True for ev in traced_events)

    # A segunda execução ignora completamente o evento `ariadne.lineage.traced` da primeira!
    assert first.total_hops == 1
    assert second.total_hops == 1
    assert second.hops == first.hops
    assert ARIADNE_SOURCE not in second.agents_involved

    # Histórico operacional do agente
    assert len(agent.recent_traces(limit=5)) == 2
    assert agent.recent_traces(limit=0) == []
    snapshot = agent.health_snapshot()
    assert snapshot["agent"] == ARIADNE_SOURCE
    assert snapshot["traces_recorded"] == 2
    assert snapshot["last_correlation_id"] == correlation_id


def test_analyze_dependency_graph_acyclic_and_bottleneck() -> None:
    agent = AriadneLineageAgent()
    edges = {
        "iris": ["mercurio", "tas"],
        "mercurio": ["tas", "zios"],
        "tas": ["zios"],
        "zios": ["atena"],
        "atena": [],
    }

    analysis = agent.analyze_dependency_graph(edges)
    assert isinstance(analysis, DependencyGraphAnalysis)
    assert analysis.nodes == ["atena", "iris", "mercurio", "tas", "zios"]
    assert analysis.edge_count == 6
    assert analysis.has_cycles is False
    assert analysis.cycles == []
    assert analysis.root_nodes == ["iris"]
    assert analysis.leaf_nodes == ["atena"]
    # tas (in=2, out=1 -> total=3), mercurio (in=1, out=2 -> total=3), zios (in=2, out=1 -> total=3)
    # Desempate determinístico: maior in_degree (2 -> tas vs zios) e ordem alfabética -> "tas"
    assert analysis.most_connected_node == "tas"

    _assert_clean_mermaid(analysis.mermaid_diagram)
    assert "ciclo" not in analysis.mermaid_diagram
    assert "-->" in analysis.mermaid_diagram


def test_analyze_dependency_graph_with_cycles_self_loop_and_empty_edge_cases() -> None:
    agent = AriadneLineageAgent()
    cyclic_edges = {
        "iris": ["tas"],
        "tas": ["zios"],
        "zios": ["tas", "atena"],
        "atena": ["chronos"],
        "chronos": ["atena"],
        "self_node": ["self_node"],
    }

    analysis = agent.analyze_dependency_graph(cyclic_edges)
    assert analysis.has_cycles is True
    assert ["atena", "chronos", "atena"] in analysis.cycles
    assert ["self_node", "self_node"] in analysis.cycles
    assert ["tas", "zios", "tas"] in analysis.cycles
    assert len(analysis.cycles) == 3
    assert analysis.root_nodes == ["iris"]
    assert analysis.leaf_nodes == []
    # atena (in=2, out=1, total=3) empata em grau com tas (in=2, out=1, total=3) -> desempate alfabético "atena"
    assert analysis.most_connected_node == "atena"
    _assert_clean_mermaid(analysis.mermaid_diagram)
    assert '-. "ciclo" .->' in analysis.mermaid_diagram

    # Gargalo único inequívoco (hub central)
    hub_analysis = agent.analyze_dependency_graph(
        {
            "iris": ["mercurio"],
            "argos": ["mercurio"],
            "mercurio": ["tas", "zios", "atena"],
        }
    )
    assert hub_analysis.most_connected_node == "mercurio"
    assert hub_analysis.root_nodes == ["argos", "iris"]
    assert hub_analysis.leaf_nodes == ["atena", "tas", "zios"]
    assert hub_analysis.has_cycles is False
    _assert_clean_mermaid(hub_analysis.mermaid_diagram)

    # Grafo vazio
    empty = agent.analyze_dependency_graph({})
    assert empty.nodes == []
    assert empty.edge_count == 0
    assert empty.has_cycles is False
    assert empty.cycles == []
    assert empty.root_nodes == []
    assert empty.leaf_nodes == []
    assert empty.most_connected_node is None
    _assert_clean_mermaid(empty.mermaid_diagram)

    # Nós isolados sem arestas
    isolated = agent.analyze_dependency_graph({"alpha": [], "beta": []})
    assert isolated.nodes == ["alpha", "beta"]
    assert isolated.edge_count == 0
    assert isolated.most_connected_node is None
    assert isolated.root_nodes == ["alpha", "beta"]
    assert isolated.leaf_nodes == ["alpha", "beta"]
    _assert_clean_mermaid(isolated.mermaid_diagram)


@pytest.mark.asyncio
async def test_heimdall_input_validation_blocks_threats_and_redacts_pii() -> None:
    bus = MercurioEventBus()
    agent = AriadneLineageAgent()

    # Ameaças em correlation_id e project_id devem ser bloqueadas
    for bad_id in (
        "'; DROP TABLE events; --",
        "../etc/passwd",
        "$where",
        "   ",
        "corr\r\ninjected",
    ):
        with pytest.raises(ValueError):
            await agent.trace_correlation(bad_id, bus=bus)

    with pytest.raises(ValueError):
        await agent.trace_correlation("corr-valid-1234", bus=bus, project_id="../secret")

    # PII em correlation_id é sanitizada pelo HeimdallSanitizer antes de entrar no relatório/Mermaid
    pii_report = await agent.trace_correlation(
        "corr-admin@pantheon.io",
        bus=bus,
        project_id="proj-123.456.789-00",
    )
    assert "admin@pantheon.io" not in pii_report.correlation_id
    assert "123.456.789-00" not in pii_report.project_id
    assert "admin@pantheon.io" not in pii_report.mermaid_diagram
    _assert_clean_mermaid(pii_report.mermaid_diagram)

    # Ameaças em nomes de nós do grafo (SQLi, NoSQLi, path traversal, string em vez de lista)
    for bad_edges in (
        {"'; DROP TABLE nodes; --": ["tas"]},
        {"iris": ["../etc/shadow"]},
        {"$where": ["tas"]},
        {"iris": "tas"},  # type: ignore[dict-item]
    ):
        with pytest.raises(ValueError):
            agent.analyze_dependency_graph(bad_edges)  # type: ignore[arg-type]

    # PII e tentativa de HTML em nomes de nós são sanitizados com segurança
    sanitized_graph = agent.analyze_dependency_graph(
        {"svc_ops@pantheon.io": ["<b>tas</b>"]}
    )
    assert all("ops@pantheon.io" not in node for node in sanitized_graph.nodes)
    _assert_clean_mermaid(sanitized_graph.mermaid_diagram)
