"""Testes determinísticos ATENA para o agente DEMÉTER (`pantheon_agents.demeter`)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from mercurio.bus import MercurioEventBus, PantheonEvent
from pantheon_agents.demeter import (
    DemeterAgentProtocol,
    DemeterDigestAgent,
    DigestionReport,
    DocumentChunk,
    FileSizeLimitError,
    PathTraversalError,
    UnsupportedFormatError,
)
from zios.core.memory import ZiosMemory
from zios.db.vectors.store import SemanticMemoryStore


def test_demeter_conforms_to_protocol_and_validates_init() -> None:
    agent = DemeterDigestAgent()
    assert isinstance(agent, DemeterAgentProtocol)

    with pytest.raises(ValueError):
        DemeterDigestAgent(default_chunk_size=0, default_overlap=0)
    with pytest.raises(ValueError):
        DemeterDigestAgent(default_chunk_size=100, default_overlap=100)
    with pytest.raises(ValueError):
        DemeterDigestAgent(default_chunk_size=100, default_overlap=-1)
    with pytest.raises(ValueError):
        DemeterDigestAgent(max_file_bytes=0)


def test_chunk_text_validation_and_overlap_behavior() -> None:
    agent = DemeterDigestAgent()

    with pytest.raises(ValueError):
        agent.chunk_text("texto", chunk_size=0, overlap=0)
    with pytest.raises(ValueError):
        agent.chunk_text("texto", chunk_size=-10, overlap=0)
    with pytest.raises(ValueError):
        agent.chunk_text("texto", chunk_size=50, overlap=50)
    with pytest.raises(ValueError):
        agent.chunk_text("texto", chunk_size=50, overlap=60)
    with pytest.raises(ValueError):
        agent.chunk_text("texto", chunk_size=50, overlap=-5)
    with pytest.raises(ValueError):
        agent.chunk_text("texto", chunk_size=True, overlap=0)  # type: ignore[arg-type]

    assert agent.chunk_text("   \n\t  ") == []
    assert agent.chunk_text("Curto demais para dividir.", chunk_size=100, overlap=10) == [
        "Curto demais para dividir."
    ]

    sentences = [
        f"Sentenca numero {idx} sobre arquitetura distribuida do Pantheon IO."
        for idx in range(1, 14)
    ]
    long_text = " ".join(sentences)
    chunks = agent.chunk_text(long_text, chunk_size=160, overlap=40)

    assert len(chunks) >= 3
    assert all(len(chunk) <= 160 for chunk in chunks)
    # Verifica sobreposição real entre chunks consecutivos
    for prev_chunk, next_chunk in zip(chunks, chunks[1:]):
        tail_words = set(prev_chunk.split()[-6:])
        head_words = set(next_chunk.split()[:8])
        assert tail_words & head_words

    # Texto contínuo sem espaços não entra em loop infinito
    solid = "A" * 250
    solid_chunks = agent.chunk_text(solid, chunk_size=100, overlap=20)
    assert len(solid_chunks) >= 3
    assert all(len(chunk) <= 100 for chunk in solid_chunks)


@pytest.mark.asyncio
async def test_digest_text_cleans_noise_redacts_pii_and_deduplicates() -> None:
    agent = DemeterDigestAgent()
    raw = (
        "\ufeff  Relatorio   inicial\u200b de atendimento.\x07\r\n\r\n\r\n"
        "Contato: Maria Silva, CPF 123.456.789-01, CNPJ 12.345.678/0001-99, "
        "email maria.silva@pantheon.test e tel (11) 98765-4321.\r\n\r\n"
        "Relatorio inicial de atendimento."
    )

    report = await agent.digest(raw, source_name="atendimento.txt")

    assert isinstance(report, DigestionReport)
    assert report.source_name == "atendimento.txt"
    assert report.format_detected == "text"
    assert report.total_chunks == len(report.chunks) == 1
    assert report.duplicates_removed == 1
    assert report.pii_redacted is True
    assert report.persisted_to_mnemos is False
    assert {"cpf", "cnpj", "email", "phone_br"}.issubset(set(report.pii_findings))

    chunk = report.chunks[0]
    assert isinstance(chunk, DocumentChunk)
    assert "123.456.789-01" not in chunk.content
    assert "12.345.678/0001-99" not in chunk.content
    assert "maria.silva@pantheon.test" not in chunk.content
    assert "98765-4321" not in chunk.content
    assert "[REDACTED_CPF]" in chunk.content
    assert "[REDACTED_EMAIL]" in chunk.content
    assert "\ufeff" not in chunk.content
    assert "\x07" not in chunk.content
    assert chunk.sha256 == hashlib.sha256(chunk.content.encode("utf-8")).hexdigest()
    assert chunk.token_estimate >= 1
    assert chunk.to_dict()["chunk_id"] == chunk.chunk_id
    assert report.to_dict()["total_chunks"] == 1


@pytest.mark.asyncio
async def test_digest_markdown_csv_json_and_jsonl_formats() -> None:
    agent = DemeterDigestAgent()

    # Markdown (auto-detect sem extensão)
    md_content = (
        "<!-- comentario oculto -->\n"
        "# Arquitetura Pantheon\n\n"
        "- Pilar ZIOS\n"
        "- Pilar TAS\n\n"
        "## Seguranca\n\n"
        "Heimdall protege todos os eventos."
    )
    md_report = await agent.digest(md_content, source_name="guia_sem_extensao")
    assert md_report.format_detected == "markdown"
    assert md_report.total_chunks == 1
    assert "comentario oculto" not in md_report.chunks[0].content
    assert "Arquitetura Pantheon" in md_report.chunks[0].metadata["sections"]
    assert md_report.pii_redacted is False

    # CSV com delimitador ponto-e-vírgula, linha duplicada e coluna sensível
    csv_content = (
        "nome;cargo;password;email\n"
        "Ana;Engenheira;senha-teste-1;ana@exemplo.org\n"
        "Ana;Engenheira;senha-teste-1;ana@exemplo.org\n"
        "Bruno;Analista;senha-teste-2;bruno@exemplo.org\n"
    )
    csv_report = await agent.digest(csv_content, source_name="equipe_sem_ext")
    assert csv_report.format_detected == "csv"
    assert csv_report.total_chunks == 2
    assert csv_report.duplicates_removed == 1
    assert csv_report.pii_redacted is True
    for chunk in csv_report.chunks:
        assert "senha-teste" not in chunk.content
        assert "@exemplo.org" not in chunk.content
        assert "password: ***" in chunk.content

    # JSON lista com registro duplicado
    json_payload = json.dumps(
        [
            {"service": "tas", "status": "healthy", "owner": "tas@pantheon.test"},
            {"service": "tas", "status": "healthy", "owner": "tas@pantheon.test"},
            {"service": "iris", "status": "active", "latency_ms": 14},
        ]
    )
    json_report = await agent.digest(json_payload, source_name="status_feed")
    assert json_report.format_detected == "json"
    assert json_report.total_chunks == 2
    assert json_report.duplicates_removed == 1
    assert json_report.pii_redacted is True
    assert all("tas@pantheon.test" not in c.content for c in json_report.chunks)

    # JSONL com linhas em branco e duplicata
    jsonl_content = (
        '{"event": "deploy", "env": "prod", "version": "2.0.0"}\n'
        "\n"
        '{"event": "deploy", "env": "prod", "version": "2.0.0"}\n'
        '{"event": "audit", "env": "prod", "score": 100}\n'
    )
    jsonl_report = await agent.digest(jsonl_content, source_name="audit_stream")
    assert jsonl_report.format_detected == "jsonl"
    assert jsonl_report.total_chunks == 2
    assert jsonl_report.duplicates_removed == 1
    assert jsonl_report.pii_redacted is False

    # Formato inválido explícito e JSON malformado
    with pytest.raises(UnsupportedFormatError):
        await agent.digest("conteudo", source_name="x.bin", fmt="xml")
    with pytest.raises(ValueError):
        await agent.digest("{invalido", source_name="broken.json", fmt="json")
    with pytest.raises(ValueError):
        await agent.digest('{"ok": 1}\n{invalido', source_name="broken.jsonl", fmt="jsonl")


@pytest.mark.asyncio
async def test_digest_persists_to_mnemos_and_publishes_mercurio_event() -> None:
    agent = DemeterDigestAgent()
    memory = ZiosMemory(user_id="pantheon-io", db_path=":memory:")
    vector_store = SemanticMemoryStore(db_path=":memory:")
    bus = MercurioEventBus()

    captured_events: list[PantheonEvent] = []
    bus.subscribe("demeter.#", lambda ev: captured_events.append(ev))

    content = (
        "# Memoria Estrategica\n\n"
        "O motor neural TAS prioriza sinais criticos vindos da IRIS com baixa latencia.\n\n"
        "Contato responsavel: suporte@pantheon.test."
    )
    report = await agent.digest(
        content,
        source_name="estrategia.md",
        project_id="pantheon-io",
        memory=memory,
        vector_store=vector_store,
        bus=bus,
    )

    assert report.persisted_to_mnemos is True
    assert report.mnemos_records_written == report.total_chunks
    assert report.vectors_upserted == report.total_chunks
    assert report.event_published is True
    assert report.pii_redacted is True

    # Consulta lexical no ZiosMemory
    recalled = memory.recall("motor neural TAS", limit=5)
    assert len(recalled) >= 1
    assert "motor neural TAS" in recalled[0]
    assert "suporte@pantheon.test" not in recalled[0]

    # Busca semântica no SemanticMemoryStore
    hits = vector_store.semantic_search("pantheon-io", "sinais criticos IRIS", top_k=3)
    assert len(hits) >= 1
    assert hits[0].similarity > 0.0
    assert "suporte@pantheon.test" not in hits[0].content

    # Evento publicado no MercurioEventBus
    assert len(captured_events) == 1
    event = captured_events[0]
    assert event.source == "demeter"
    assert event.topic == "demeter.data.digested"
    assert event.project_id == "pantheon-io"
    assert event.security.heimdall_verified is True
    assert event.payload["source_name"] == "estrategia.md"
    assert event.payload["format_detected"] == "markdown"
    assert event.payload["total_chunks"] == report.total_chunks
    assert event.payload["persisted_to_mnemos"] is True
    assert event.payload["chunk_hashes"] == [chunk.sha256 for chunk in report.chunks]


@pytest.mark.asyncio
async def test_ingest_file_and_digest_file_enforce_path_traversal_and_size_limit(
    tmp_path: Path,
) -> None:
    allowed_root = tmp_path / "vault"
    allowed_root.mkdir()
    outside_file = tmp_path / "secret_outside.txt"
    outside_file.write_text("segredo fora do sandbox", encoding="utf-8")

    nested_dir = allowed_root / "docs"
    nested_dir.mkdir()
    valid_md = nested_dir / "manual.md"
    valid_md.write_text(
        "# Manual DEMETER\n\nIngestao segura de documentos para MNEMOS.",
        encoding="utf-8",
    )

    oversized = allowed_root / "big.txt"
    oversized_body = "\n".join(
        f"Registro unico {idx:03d}: telemetria de ingestao DEMETER para MNEMOS."
        for idx in range(40)
    )
    oversized.write_text(oversized_body, encoding="utf-8")

    agent = DemeterDigestAgent(max_file_bytes=1024)
    bus = MercurioEventBus()
    received: list[PantheonEvent] = []
    bus.subscribe("demeter.data.digested", lambda ev: received.append(ev))

    # Leitura direta com caminho relativo válido
    raw_read = agent.ingest_file(Path("docs/manual.md"), allowed_root)
    assert "Manual DEMETER" in raw_read

    # Digestão completa via digest_file
    report = await agent.digest_file(
        valid_md,
        allowed_root=allowed_root,
        project_id="hemera-os",
        bus=bus,
    )
    assert report.format_detected == "markdown"
    assert report.source_name == "docs/manual.md"
    assert report.total_chunks == 1
    assert report.event_published is True
    assert len(received) == 1

    # Trava anti path-traversal (relativo com ..)
    with pytest.raises(PathTraversalError):
        agent.ingest_file(Path("../secret_outside.txt"), allowed_root)
    with pytest.raises(PathTraversalError):
        await agent.digest_file(Path("../secret_outside.txt"), allowed_root=allowed_root)

    # Trava anti path-traversal (absoluto fora de allowed_root)
    with pytest.raises(PathTraversalError):
        await agent.digest_file(outside_file, allowed_root=allowed_root)

    # Trava anti null byte
    with pytest.raises(PathTraversalError):
        agent.ingest_file(Path("docs/manual.md\x00.txt"), allowed_root)

    # Trava de limite de tamanho
    with pytest.raises(FileSizeLimitError):
        await agent.digest_file(oversized, allowed_root=allowed_root)

    # Override explícito de max_bytes permite arquivo maior quando autorizado
    override_report = await agent.digest_file(
        oversized,
        allowed_root=allowed_root,
        max_bytes=4096,
        chunk_size=500,
        overlap=50,
    )
    assert override_report.total_chunks >= 4

    # Diretório e arquivo inexistente
    with pytest.raises(IsADirectoryError):
        agent.ingest_file(nested_dir, allowed_root)
    with pytest.raises(FileNotFoundError):
        agent.ingest_file(Path("docs/inexistente.txt"), allowed_root)


@pytest.mark.asyncio
async def test_deduplicate_across_calls_and_cache_reset() -> None:
    agent = DemeterDigestAgent(deduplicate_across_calls=True)
    text = "Documento canonico unico para validacao de deduplicacao entre chamadas."

    first = await agent.digest(text, source_name="doc1.txt")
    second = await agent.digest(text, source_name="doc2.txt")

    assert first.total_chunks == 1
    assert first.duplicates_removed == 0
    assert second.total_chunks == 0
    assert second.duplicates_removed == 1

    agent.reset_dedup_cache()
    third = await agent.digest(text, source_name="doc3.txt")
    assert third.total_chunks == 1
    assert third.duplicates_removed == 0
