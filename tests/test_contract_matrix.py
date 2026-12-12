"""ATENA Contract Matrix: validação E2E determinística de todos os 8 agentes + EvolutionMesh."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from heimdall import DistributedRateLimiter, issue_signed_token, verify_jwt_rbac
from iris.collectors.webhooks import ingest_webhook_signal, sign_webhook_payload
from iris.workers.scheduler import schedule_periodic_scan
from mercurio.bus import MercurioEventBus, PentaEvent
from mercurio.redis_bus import RedisEventBusAdapter
from tas.app.services.event_triage import TasEventTriageService
from zios.core.event_consumer import ZiosEventConsumer
from zios.core.finops import ChronosFinOpsTracker
from zios.core.memory import ZiosMemory
from zios.core.self_evolution import EvolutionMesh
from zios.db.vectors import SemanticMemoryStore, consolidate_semantic_memory


@dataclass(frozen=True, slots=True)
class ContractCheckResult:
    name: str
    passed: bool
    detail: str


async def run_contract_matrix(workspace_dir: Path) -> dict[str, Any]:
    """Executa a matriz completa cross-service dos 8 agentes sem depender de rede externa."""
    checks: list[ContractCheckResult] = []
    bus = MercurioEventBus()
    decisions: list[PentaEvent] = []

    # 1. Heimdall RBAC + Rate Limit distribuído (fallback local)
    jwt_secret = "pentaia-contract-matrix-secret-2026"
    token = issue_signed_token("iris-worker", "service", secret=jwt_secret, tenant_id="hemera-os")
    verdict = verify_jwt_rbac(token, "events:write", secret=jwt_secret, expected_tenant_id="hemera-os")
    limiter = DistributedRateLimiter(max_requests=5, window_seconds=60)
    limit_res = await limiter.check("iris-worker")
    checks.append(
        ContractCheckResult(
            name="heimdall_rbac_and_distributed_rate_limit",
            passed=verdict.allowed and limit_res.allowed,
            detail=f"rbac={verdict.reason}, rl_backend={limit_res.backend}",
        )
    )

    # 2. Liga TAS + ZIOS + EvolutionMesh no MercurioEventBus
    memory = ZiosMemory(user_id="matrix-user", db_path=workspace_dir / "matrix_mnemos.db")
    tas_triage = TasEventTriageService()
    zios_consumer = ZiosEventConsumer(memory=memory)
    mesh = EvolutionMesh(sandbox_root=workspace_dir / "evolution_mesh", bus=bus, auto_evolve_threshold=2)

    tas_triage.attach(bus, topic_pattern="iris.#")
    zios_consumer.attach(bus, topic_pattern="tas.accubens.prioritized")
    bus.subscribe("zios.decision.*", lambda ev: decisions.append(ev))

    # 3. IRIS Webhook (assinado HMAC) -> Heimdall -> Mercúrio -> TAS -> ZIOS
    payload = {
        "summary": "Critical incident alert reported by CPF 123.456.789-01",
        "weight": 3,
    }
    import json

    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    sig = sign_webhook_payload(raw, "webhook-secret-key")
    webhook_event = await ingest_webhook_signal(
        "whatsapp",
        payload,
        project_id="hemera-os",
        bus=bus,
        correlation_id="corr-matrix-0001",
        signature=sig,
        secret="webhook-secret-key",
    )
    e2e_ok = (
        len(decisions) == 1
        and decisions[0].correlation_id == "corr-matrix-0001"
        and "123.456.789-01" not in decisions[0].payload["summary"]
        and decisions[0].payload["proactive"] is True
    )
    checks.append(
        ContractCheckResult(
            name="iris_heimdall_mercurio_tas_zios_e2e",
            passed=e2e_ok,
            detail=f"webhook_topic={webhook_event.topic}, decisions={len(decisions)}",
        )
    )

    # 4. IRIS Scheduler + Mercúrio Redis Adapter (fallback offline)
    sched_stats = await schedule_periodic_scan(
        lambda: {"trends": ["#PentaIA"], "summary": "Scheduled contract trend"},
        interval_s=0.01,
        bus=bus,
        project_id="lyv",
        max_iterations=1,
    )
    redis_adapter = RedisEventBusAdapter(local_bus=bus)
    remote_out = await redis_adapter.publish_remote(
        PentaEvent(source="mercurio", topic="mercurio.heartbeat.ping", project_id="pentaia", payload={"ok": True})
    )
    checks.append(
        ContractCheckResult(
            name="iris_scheduler_and_mercurio_redis_adapter",
            passed=sched_stats.runs_completed == 1 and remote_out.local_result.accepted,
            detail=f"runs={sched_stats.runs_completed}, adapter_backend={remote_out.backend}",
        )
    )

    # 5. MNEMOS Consolidação Semântica + CHRONOS FinOps
    vec_store = SemanticMemoryStore(db_path=workspace_dir / "matrix_vectors.db")
    consolidation = consolidate_semantic_memory("matrix-user", memory=memory, vector_store=vec_store)
    vec_hits = vec_store.semantic_search("matrix-user", "incident alert", top_k=2)

    finops = ChronosFinOpsTracker(db_path=workspace_dir / "matrix_finops.db", project_budgets_usd={"hemera-os": 0.001})
    usage = await finops.record(
        model="gemini-2.5-flash",
        tokens_in=5000,
        tokens_out=2000,
        project_id="hemera-os",
        service_name="zios",
        correlation_id="corr-matrix-0001",
        bus=bus,
    )
    checks.append(
        ContractCheckResult(
            name="mnemos_vectors_and_chronos_finops",
            passed=consolidation["consolidated_count"] >= 1 and len(vec_hits) >= 1 and usage.budget_status == "exceeded",
            detail=f"vectors={consolidation['consolidated_count']}, finops_status={usage.budget_status}",
        )
    )

    # 6. Auto-Aprendizagem e Auto-Implementação Segura (EvolutionMesh em serviço arbitrário)
    iris_loop = mesh.for_service("iris")
    iris_loop.observe(pattern_key="parse_feed", signal="RSS parser timeout", outcome="gap", latency_ms=120.0)
    obs2 = iris_loop.observe(pattern_key="parse_feed", signal="RSS parser timeout", outcome="gap", latency_ms=135.0)
    evo = await iris_loop.self_implement(
        capability_name="normalize_title",
        goal="Normalizar titulos de noticias com fallback deterministico",
        code="def normalize_title(t: str) -> str:\n    return ' '.join(t.strip().split()).title()\n",
        verification_snippet="assert normalize_title('  pentaia   mesh ') == 'Pentaia Mesh'\nprint('OK')",
        project_id="pentaia",
        correlation_id="corr-matrix-0001",
    )
    checks.append(
        ContractCheckResult(
            name="autonomous_self_learning_and_self_implementation",
            passed=obs2.should_evolve and evo.promoted and evo.audit_passed,
            detail=f"service=iris, version={evo.version}, status={evo.status}",
        )
    )

    all_passed = all(c.passed for c in checks)
    return {
        "passed": all_passed,
        "total_checks": len(checks),
        "checks": [
            {"name": c.name, "passed": c.passed, "detail": c.detail}
            for c in checks
        ],
    }


@pytest.mark.asyncio
async def test_atena_contract_matrix_all_8_agents_and_evolution_mesh(tmp_path: Path) -> None:
    report = await run_contract_matrix(tmp_path)
    assert report["passed"] is True, f"Falhas na matriz ATENA: {report['checks']}"
    assert report["total_checks"] == 5
