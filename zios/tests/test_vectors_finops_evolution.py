"""Testes determinísticos ATENA para MNEMOS vectors, CHRONOS FinOps e EvolutionMesh universal."""

from __future__ import annotations

from pathlib import Path

import pytest

from mercurio.bus import MercurioEventBus, PentaEvent
from zios.core.finops import ChronosFinOpsTracker, track_llm_finops
from zios.core.memory import ZiosMemory
from zios.core.self_evolution import ALL_ECOSYSTEM_SERVICES, EvolutionMesh
from zios.db.vectors import SemanticMemoryStore, consolidate_semantic_memory


def test_mnemos_semantic_memory_consolidation_and_search(tmp_path: Path) -> None:
    mem = ZiosMemory(user_id="ian", db_path=tmp_path / "ep.db")
    mem.persist("Configurar CORS seguro no FastAPI", "Usar variavel de ambiente explicita")
    mem.persist("Receita de cafe espresso", "Moagem fina e agua a 92 graus")

    store = SemanticMemoryStore(db_path=tmp_path / "vec.db")
    res1 = consolidate_semantic_memory("ian", memory=mem, vector_store=store)
    res2 = consolidate_semantic_memory("ian", memory=mem, vector_store=store)

    assert res1["consolidated_count"] == 2
    assert res2["consolidated_count"] == 0  # Deduplicado por hash

    hits = store.semantic_search("ian", "FastAPI CORS seguro", top_k=2)
    assert len(hits) == 2
    assert "CORS" in hits[0].content
    assert hits[0].similarity >= hits[1].similarity


@pytest.mark.asyncio
async def test_chronos_finops_tracks_costs_and_emits_budget_alert(tmp_path: Path) -> None:
    bus = MercurioEventBus()
    alerts: list[PentaEvent] = []
    bus.subscribe("chronos.finops.*", lambda ev: alerts.append(ev))

    tracker = ChronosFinOpsTracker(
        db_path=tmp_path / "finops.db",
        project_budgets_usd={"hemera-os": 0.001},
        warning_ratio=0.5,
    )

    first = await tracker.record(
        model="gemini-2.5-flash",
        tokens_in=1000,
        tokens_out=1000,
        project_id="hemera-os",
        service_name="zios",
        correlation_id="corr-finops-01",
        bus=bus,
    )
    assert first.budget_status == "warning"
    assert len(alerts) == 1

    second = await tracker.record(
        model="gemini-2.5-flash",
        tokens_in=2000,
        tokens_out=1000,
        project_id="hemera-os",
        service_name="iris",
        correlation_id="corr-finops-02",
        bus=bus,
    )
    assert second.budget_status == "exceeded"
    assert len(alerts) == 2
    assert tracker.summary("hemera-os")["calls"] == 2

    quick = await track_llm_finops("gemini-2.5-pro", 500, 500, project_id="lyv")
    assert quick["cost_usd"] > 0


@pytest.mark.asyncio
async def test_evolution_mesh_enables_all_8_services_to_learn_self_implement_and_rollback(tmp_path: Path) -> None:
    bus = MercurioEventBus()
    evo_events: list[PentaEvent] = []
    bus.subscribe("zios.evolution.*", lambda ev: evo_events.append(ev))

    mesh = EvolutionMesh(sandbox_root=tmp_path / "mesh", bus=bus, auto_evolve_threshold=2)
    status = mesh.mesh_status()
    assert status["total_services"] == len(ALL_ECOSYSTEM_SERVICES)
    assert set(status["services_enabled"]) == set(ALL_ECOSYSTEM_SERVICES)

    # 1. Qualquer microsserviço (ex.: mercurio) aprende com falhas repetidas ate atingir limiar
    mercurio_loop = mesh.for_service("mercurio")
    o1 = mercurio_loop.observe(pattern_key="dedup_slug", signal="Slug collision", outcome="failure", latency_ms=15.0)
    o2 = mercurio_loop.observe(pattern_key="dedup_slug", signal="Slug collision", outcome="failure", latency_ms=18.0)
    assert o1.should_evolve is False
    assert o2.should_evolve is True

    # 2. Auto-implementacao v1 valida passa pelo penta-spec-cli (Heimdall v2) + AST + ATENA
    v1 = await mercurio_loop.self_implement(
        capability_name="dedup_slug",
        goal="Normalizar e deduplicar slugs de topicos",
        code="def normalize_slug(raw: str) -> str:\n    return '-'.join(raw.lower().strip().split())\n",
        verification_snippet="assert normalize_slug('  Penta IA  ') == 'penta-ia'\nprint('v1_ok')",
        project_id="pentaia",
        correlation_id="corr-evo-001",
    )
    assert v1.promoted is True
    assert v1.audit_passed is True
    assert v1.version == 1
    assert "v1_ok" in v1.stdout

    # 3. Codigo malicioso (import os) e BLOQUEADO pelo Heimdall v2 + AST mantendo v1 intacta
    malicious = await mercurio_loop.self_implement(
        capability_name="dedup_slug",
        goal="Tentativa insegura",
        code="import os\nprint(os.listdir('.'))\n",
        project_id="pentaia",
    )
    assert malicious.promoted is False
    assert malicious.audit_passed is False
    assert malicious.status == "blocked_by_heimdall"
    assert mercurio_loop.list_capabilities()["dedup_slug"]["version"] == 1

    # 4. Codigo v2 limpo no Heimdall mas que falha no teste ATENA sofre ROLLBACK automatico para v1
    broken_v2 = await mercurio_loop.self_implement(
        capability_name="dedup_slug",
        goal="Alteracao com regressao",
        code="def normalize_slug(raw: str) -> str:\n    return raw.upper()\n",
        verification_snippet="assert normalize_slug('Penta IA') == 'penta-ia'",
        project_id="pentaia",
    )
    assert broken_v2.promoted is False
    assert broken_v2.rolled_back is True
    assert broken_v2.status == "verification_failed_rolled_back"
    assert Path(v1.capability_file or "").read_text(encoding="utf-8").startswith("def normalize_slug")
    assert "lower()" in Path(v1.capability_file or "").read_text(encoding="utf-8")

    # 5. Rollback manual cirurgico remove v1 (pois nao havia v0)
    rb = await mercurio_loop.rollback_capability("dedup_slug")
    assert rb["rolled_back"] is True
    assert rb["restored_version"] == 0
    assert len(evo_events) >= 4
