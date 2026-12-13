"""Testes determinísticos ATENA para o agente DELFOS (Oráculo Federado de Conhecimento)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from mercurio.bus import MercurioEventBus, PantheonEvent
from pantheon_agents.delfos import (
    DELFOS_ANSWERED_TOPIC,
    DELFOS_SOURCE,
    DelfosAgentProtocol,
    DelfosOracleAgent,
    DelfosSecurityError,
    KnowledgeCitation,
    OracleQueryReport,
)
from zios.db.vectors.store import SemanticMemoryStore


def test_protocol_conformance_and_strict_pydantic_models() -> None:
    agent = DelfosOracleAgent()
    assert isinstance(agent, DelfosAgentProtocol)

    with pytest.raises(ValidationError):
        KnowledgeCitation(
            source_type="markdown",
            source_ref="docs/arch.md",
            project_id="pantheon-io",
            snippet="Arquitetura modular",
            score=0.9,
            extra_field="forbidden",  # type: ignore[call-arg]
        )

    with pytest.raises(ValidationError):
        OracleQueryReport(
            query="arquitetura",
            project_id="pantheon-io",
            correlation_id="corr-12345678",
            synthesized_answer="ok",
            unexpected=True,  # type: ignore[call-arg]
        )

    with pytest.raises(ValidationError):
        KnowledgeCitation(
            source_type="invalid_source",  # type: ignore[arg-type]
            source_ref="x",
            project_id="pantheon-io",
            snippet="texto",
            score=0.5,
        )


@pytest.mark.asyncio
async def test_markdown_and_adr_discovery_ptbr_accents_and_path_traversal_guard(tmp_path: Path) -> None:
    docs_root = tmp_path / "docs_alpha"
    adr_dir = docs_root / "adr"
    adr_dir.mkdir(parents=True)

    (docs_root / "guia.md").write_text(
        "# Guia Operacional\n\nPadrao de observabilidade e telemetria do barramento Mercurio.\n",
        encoding="utf-8",
    )
    (adr_dir / "001-seguranca.md").write_text(
        "# Decisao de Seguranca Zero-Trust\n\n"
        "A arquitetura adota validacao rigorosa e sanitizacao Heimdall no barramento.\n",
        encoding="utf-8",
    )
    (docs_root / "ADR-002-barramento.md").write_text(
        "# ADR-002 Barramento Assincrono\n\n"
        "Eventos do barramento devem preservar correlation_id e isolamento por projeto.\n",
        encoding="utf-8",
    )
    # Arquivo acima do limite max_file_bytes deve ser ignorado
    (docs_root / "gigante.md").write_text("seguranca barramento " * 100, encoding="utf-8")

    # Arquivo fora da raiz + symlink tentando escapar da raiz (path traversal)
    outside_secret = tmp_path / "outside_secret.md"
    outside_secret.write_text("seguranca barramento SEGREDO_FORA_DA_RAIZ", encoding="utf-8")
    escape_link = docs_root / "escape.md"
    try:
        os.symlink(outside_secret, escape_link)
    except OSError:
        pass  # Ambientes Windows sem privilégio de symlink seguem com demais validações

    agent = DelfosOracleAgent(max_file_bytes=512, max_markdown_files=10)
    agent.register_markdown_root(docs_root, project_id="proj-alpha")

    report = await agent.ask(
        "Qual a decisão de segurança no barramento?",
        project_id="proj-alpha",
        top_k=5,
    )

    assert "markdown" in report.sources_consulted
    assert "adr" in report.sources_consulted
    assert len(report.citations) >= 2
    source_types = {c.source_type for c in report.citations}
    assert "adr" in source_types
    assert "markdown" in source_types
    assert all("gigante.md" not in c.source_ref for c in report.citations)
    assert all("SEGREDO_FORA_DA_RAIZ" not in c.snippet for c in report.citations)
    assert "[1]" in report.synthesized_answer
    assert "[2]" in report.synthesized_answer


@pytest.mark.asyncio
async def test_strict_tenant_isolation_across_all_federated_sources(tmp_path: Path) -> None:
    alpha_docs = tmp_path / "alpha"
    beta_docs = tmp_path / "beta"
    alpha_docs.mkdir()
    beta_docs.mkdir()
    (alpha_docs / "estrategia.md").write_text("Estrategia exclusiva do tenant ALPHA sobre cache.", encoding="utf-8")
    (beta_docs / "estrategia.md").write_text("Segredo CONFIDENCIAL_BETA sobre cache.", encoding="utf-8")

    store = SemanticMemoryStore(":memory:")
    store.upsert(user_id="proj-alpha", source_memory_id=1, content="Memoria MNEMOS ALPHA sobre cache distribuido.")
    store.upsert(user_id="proj-beta", source_memory_id=2, content="Memoria CONFIDENCIAL_BETA sobre cache distribuido.")

    # Fonte customizada deliberadamente "vazadora" retornando itens de ambos tenants
    def leaky_custom_source(query: str, project_id: str) -> list[dict[str, Any]]:
        return [
            {
                "source_ref": "kb:alpha-1",
                "project_id": "proj-alpha",
                "snippet": "Politica de cache ALPHA aprovada.",
                "score": 0.85,
            },
            {
                "source_ref": "kb:beta-99",
                "project_id": "proj-beta",
                "snippet": "Politica CONFIDENCIAL_BETA de cache.",
                "score": 0.99,
            },
        ]

    agent = DelfosOracleAgent(vector_store=store)
    agent.register_markdown_root(alpha_docs, project_id="proj-alpha")
    agent.register_markdown_root(beta_docs, project_id="proj-beta")
    agent.register_knowledge_source("leaky_kb", leaky_custom_source)

    report = await agent.ask("politica de cache distribuido", project_id="proj-alpha", top_k=10)

    assert len(report.citations) == 3
    assert all(c.project_id == "proj-alpha" for c in report.citations)
    assert "CONFIDENCIAL_BETA" not in report.synthesized_answer
    assert all("CONFIDENCIAL_BETA" not in c.snippet for c in report.citations)
    store.close()


@pytest.mark.asyncio
async def test_mnemos_fusion_deduplication_and_topk_ranking(tmp_path: Path) -> None:
    docs = tmp_path / "docs"
    docs.mkdir()
    shared_text = "Protocolo de failover automatico do cluster Redis no Pantheon IO."
    (docs / "failover.md").write_text(shared_text, encoding="utf-8")

    store = SemanticMemoryStore(":memory:")
    store.upsert(user_id="pantheon-io", source_memory_id=10, content="Failover automatico reduz indisponibilidade do cluster Redis.")
    store.upsert(user_id="pantheon-io", source_memory_id=11, content="Receita de bolo de cenoura com cobertura de chocolate.")

    # Fonte customizada devolve o mesmo texto do markdown com score mais alto para testar deduplicação
    def dup_source(query: str, project_id: str) -> list[dict[str, Any]]:
        return [
            {"source_ref": "wiki:failover", "project_id": project_id, "snippet": shared_text, "score": 0.98},
            {"source_ref": "wiki:extra", "project_id": project_id, "snippet": "Runbook de failover do Redis passo a passo.", "score": 0.72},
        ]

    agent = DelfosOracleAgent(vector_store=store)
    agent.register_markdown_root(docs, project_id="pantheon-io")
    agent.register_knowledge_source("wiki", dup_source)

    report = await agent.ask("failover automatico cluster Redis", project_id="pantheon-io", top_k=2)

    assert len(report.citations) == 2
    assert report.citations[0].score >= report.citations[1].score
    assert report.citations[0].source_ref == "wiki:failover"
    # Conteúdo duplicado do markdown deve ter sido removido na fusão
    assert sum(1 for c in report.citations if "Protocolo de failover automatico" in c.snippet) == 1
    assert {"markdown", "mnemos", "custom:wiki"}.issubset(set(report.sources_consulted))
    store.close()


@pytest.mark.asyncio
async def test_custom_sync_and_async_knowledge_sources() -> None:
    agent = DelfosOracleAgent()

    def sync_source(query: str, project_id: str) -> list[dict[str, Any]]:
        return [
            {
                "source_ref": "glossary:mercurio",
                "project_id": project_id,
                "content": "Mercurio e o barramento Pub/Sub de eventos assincronos.",
            }
        ]

    async def async_source(query: str, *, project_id: str, top_k: int) -> list[KnowledgeCitation]:
        return [
            KnowledgeCitation(
                source_type="custom",
                source_ref="runbook:mercurio",
                project_id=project_id,
                snippet="Monitoramento de dead letters no barramento Mercurio.",
                score=0.91,
                metadata={"top_k_seen": top_k},
            )
        ]

    agent.register_knowledge_source("glossary", sync_source)
    agent.register_knowledge_source("runbook", async_source)

    report = await agent.ask("barramento Mercurio eventos", project_id="pantheon-io", top_k=5)

    assert len(report.citations) == 2
    assert {c.source_ref for c in report.citations} == {"glossary:mercurio", "runbook:mercurio"}
    assert all(c.source_type == "custom" for c in report.citations)
    assert "custom:glossary" in report.sources_consulted
    assert "custom:runbook" in report.sources_consulted


@pytest.mark.asyncio
async def test_heimdall_blocks_injections_and_redacts_pii_in_query_and_snippets(tmp_path: Path) -> None:
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "contato.md").write_text(
        "Responsavel pela auditoria: Maria Silva, CPF 123.456.789-00, email maria@empresa.com.br, tel +55 11 98765-4321.",
        encoding="utf-8",
    )

    bus = MercurioEventBus()
    received: list[PantheonEvent] = []
    bus.subscribe(DELFOS_ANSWERED_TOPIC, lambda ev: received.append(ev))

    agent = DelfosOracleAgent()
    agent.register_markdown_root(docs, project_id="sec-proj")

    # Bloqueios Zero-Trust: SQLi, NoSQLi e Path Traversal
    for malicious in (
        "auditoria'; DROP TABLE users; --",
        '{"$where": "this.password.length > 0"}',
        "buscar $ne segredos",
        "ler arquivo ../../etc/passwd",
    ):
        with pytest.raises(DelfosSecurityError):
            await agent.ask(malicious, project_id="sec-proj", bus=bus)

    assert len(received) == 0

    # Redação de PII na query e nos snippets/resposta antes de devolver/publicar
    report = await agent.ask(
        "Quem e o responsavel pela auditoria do cliente joao@cliente.com.br?",
        project_id="sec-proj",
        bus=bus,
    )

    assert report.pii_redacted is True
    assert report.event_published is True
    assert "joao@cliente.com.br" not in report.query
    assert "[REDACTED_EMAIL]" in report.query
    assert len(report.citations) == 1
    assert "123.456.789-00" not in report.citations[0].snippet
    assert "maria@empresa.com.br" not in report.citations[0].snippet
    assert "98765-4321" not in report.citations[0].snippet
    assert "123.456.789-00" not in report.synthesized_answer
    assert len(received) == 1
    assert "123.456.789-00" not in str(received[0].payload)
    assert "joao@cliente.com.br" not in str(received[0].payload)


@pytest.mark.asyncio
async def test_mercurio_event_publication_and_recent_queries_defensive_copies() -> None:
    bus = MercurioEventBus()
    received: list[PantheonEvent] = []
    bus.subscribe("delfos.#", lambda ev: received.append(ev))

    agent = DelfosOracleAgent(max_history=2)
    agent.register_knowledge_source(
        "notes",
        lambda q, p: [{"source_ref": "note:1", "project_id": p, "snippet": "Guia de deploy seguro Pantheon IO.", "score": 0.9}],
    )

    r1 = await agent.ask(
        "deploy seguro",
        project_id="ops-tenant",
        correlation_id="corr-delfos-0001",
        bus=bus,
    )
    assert r1.event_published is True
    assert r1.correlation_id == "corr-delfos-0001"
    assert len(received) == 1
    assert received[0].source == DELFOS_SOURCE
    assert received[0].topic == DELFOS_ANSWERED_TOPIC
    assert received[0].project_id == "ops-tenant"
    assert received[0].correlation_id == "corr-delfos-0001"
    assert received[0].security.heimdall_verified is True

    # Mutação externa não pode corromper histórico interno
    r1.citations[0].snippet = "TAMPERED"
    snap = agent.recent_queries(limit=5)
    assert len(snap) == 1
    assert snap[0].citations[0].snippet == "Guia de deploy seguro Pantheon IO."
    snap[0].citations[0].snippet = "TAMPERED_2"
    assert agent.recent_queries(limit=1)[0].citations[0].snippet == "Guia de deploy seguro Pantheon IO."

    # Respeita limite circular max_history=2
    await agent.ask("deploy seguro dois", project_id="ops-tenant", correlation_id="corr-delfos-0002")
    await agent.ask("deploy seguro tres", project_id="ops-tenant", correlation_id="corr-delfos-0003")
    recent = agent.recent_queries(limit=10)
    assert len(recent) == 2
    assert [r.correlation_id for r in recent] == ["corr-delfos-0002", "corr-delfos-0003"]
