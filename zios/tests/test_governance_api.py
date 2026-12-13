"""Testes determinísticos ATENA para a API de governança autônoma do ZIOS."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from heimdall import issue_signed_token
from zios import main as zios_main
from zios.core.finops import ChronosFinOpsTracker
from zios.core.memory import ZiosMemory
from zios.core.self_evolution import EvolutionMesh
from zios.db.vectors import SemanticMemoryStore


def test_zios_evolution_finops_mnemos_and_jwt_rbac_api(tmp_path: Path, monkeypatch) -> None:
    isolated_mesh = EvolutionMesh(sandbox_root=tmp_path / "evo_api", auto_evolve_threshold=2)
    isolated_finops = ChronosFinOpsTracker(
        db_path=tmp_path / "finops_api.db",
        project_budgets_usd={"hemera-os": 0.002},
    )
    isolated_vectors = SemanticMemoryStore(db_path=tmp_path / "vectors_api.db")

    monkeypatch.setattr(zios_main, "EVOLUTION_MESH", isolated_mesh)
    monkeypatch.setattr(zios_main, "FINOPS_TRACKER", isolated_finops)
    monkeypatch.setattr(zios_main, "SEMANTIC_STORE", isolated_vectors)

    jwt_secret = "zios-governance-jwt-secret-2026"
    monkeypatch.setenv("HEIMDALL_JWT_SECRET", jwt_secret)
    monkeypatch.setenv("ZIOS_REQUIRE_JWT", "true")

    client = TestClient(zios_main.app)

    # 1. Sem JWT deve retornar 401 quando ZIOS_REQUIRE_JWT=true
    unauth = client.get("/api/v1/evolution/mesh")
    assert unauth.status_code == 401

    # 2. Viewer nao pode propor evolucao (403), service/admin pode
    viewer_token = issue_signed_token("viewer-1", "viewer", secret=jwt_secret, tenant_id="hemera-os")
    service_token = issue_signed_token("zios-bot", "service", secret=jwt_secret, tenant_id="hemera-os")
    viewer_headers = {"Authorization": f"Bearer {viewer_token}"}
    service_headers = {"Authorization": f"Bearer {service_token}", "X-Correlation-ID": "corr-zios-gov-01"}

    mesh_ok = client.get("/api/v1/evolution/mesh", headers=viewer_headers)
    assert mesh_ok.status_code == 200
    assert mesh_ok.json()["total_services"] == 25

    forbidden = client.post(
        "/api/v1/evolution/propose",
        headers=viewer_headers,
        json={
            "service_name": "tas",
            "capability_name": "boost_score",
            "goal": "Ajustar score",
            "code": "def boost(x: float) -> float:\n    return x * 1.1\n",
            "project_id": "hemera-os",
        },
    )
    assert forbidden.status_code == 403

    # 3. Observe + Propose limpo (aprovado) + Propose malicioso (403 Heimdall) + Rollback
    obs = client.post(
        "/api/v1/evolution/observe",
        headers=service_headers,
        json={
            "service_name": "tas",
            "pattern_key": "rank_boost",
            "signal": "Low score variance",
            "outcome": "gap",
            "latency_ms": 12.5,
        },
    )
    assert obs.status_code == 200
    assert obs.json()["occurrences"] == 1

    promoted = client.post(
        "/api/v1/evolution/propose",
        headers=service_headers,
        json={
            "service_name": "tas",
            "capability_name": "rank_boost",
            "goal": "Normalizar boost de impacto",
            "code": "def rank_boost(v: float) -> float:\n    return round(min(1.0, v * 1.1), 3)\n",
            "verification_snippet": "assert rank_boost(0.5) == 0.55\nprint('boost_ok')",
            "project_id": "hemera-os",
        },
    )
    assert promoted.status_code == 200
    assert promoted.json()["promoted"] is True
    assert promoted.json()["version"] == 1

    blocked = client.post(
        "/api/v1/evolution/propose",
        headers=service_headers,
        json={
            "service_name": "tas",
            "capability_name": "rank_boost",
            "goal": "Codigo malicioso",
            "code": "import subprocess\nprint('nope')\n",
            "project_id": "hemera-os",
        },
    )
    assert blocked.status_code == 403
    assert blocked.json()["detail"]["error"] == "blocked_by_heimdall"

    rb = client.post(
        "/api/v1/evolution/rollback",
        headers=service_headers,
        json={"service_name": "tas", "capability_name": "rank_boost", "project_id": "hemera-os"},
    )
    assert rb.status_code == 200
    assert rb.json()["rolled_back"] is True

    # 4. FinOps record & summary
    fin_rec = client.post(
        "/api/v1/finops/record",
        headers=service_headers,
        json={"model": "gemini-2.5-flash", "tokens_in": 1000, "tokens_out": 500, "project_id": "hemera-os"},
    )
    assert fin_rec.status_code == 200
    fin_sum = client.get("/api/v1/finops/summary?project_id=hemera-os", headers=viewer_headers)
    assert fin_sum.status_code == 200
    assert fin_sum.json()["calls"] == 1

    # 5. MNEMOS consolidate & semantic search
    ep_db = tmp_path / "ep_user.db"
    mem = ZiosMemory(user_id="ian-gov", db_path=ep_db)
    mem.persist("Ativar rate limit distribuido no Redis", "Configurar Heimdall DistributedRateLimiter")

    cons = client.post(
        "/api/v1/mnemos/consolidate",
        headers=service_headers,
        json={"user_id": "ian-gov", "memory_db_path": str(ep_db)},
    )
    assert cons.status_code == 200
    assert cons.json()["consolidated_count"] == 1

    search = client.get("/api/v1/mnemos/search?user_id=ian-gov&q=Redis+rate+limit", headers=service_headers)
    assert search.status_code == 200
    assert len(search.json()["hits"]) == 1
