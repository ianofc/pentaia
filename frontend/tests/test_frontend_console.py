"""Testes determinísticos ATENA para o PentaIA Command Deck (`frontend/server.py`)."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from frontend.server import create_app


def test_frontend_aurora_light_mode_compliance_and_live_mesh_api(tmp_path: Path) -> None:
    app = create_app(data_dir=tmp_path / "console_data")
    client = TestClient(app)

    # 1. HTML + CSS + JS servidos com headers CHRONOS e conformidade estrita Light Mode
    html_resp = client.get("/")
    assert html_resp.status_code == 200
    assert "Pantheon IO Command Deck" in html_resp.text
    assert "X-Correlation-ID" in html_resp.headers
    assert "X-Process-Time-Ms" in html_resp.headers

    css_resp = client.get("/static/styles.css")
    assert css_resp.status_code == 200
    for forbidden in ("bg-slate-900", "bg-zinc-950", "bg-black", 'data-theme="dark"'):
        assert forbidden not in html_resp.text
        assert forbidden not in css_resp.text

    # 2. Overview retorna todos os 26 agentes (5 pilares + 20 transversais/órgãos/multiverso + HEFESTO Build-Time CLI) e 0 pendentes
    ov = client.get("/api/overview")
    assert ov.status_code == 200
    ov_data = ov.json()
    assert ov_data["skeleton_summary"]["agents_total"] == 26
    assert ov_data["skeleton_summary"]["functions_pending"] == 0

    # 3. Sinal com PII e sanitizado e atravessa os 5 pilares; SQLi e bloqueado (403)
    sig_ok = client.post(
        "/api/signals",
        json={
            "source": "whatsapp",
            "project_id": "hemera-os",
            "priority": "high",
            "summary": "Critical outage alert CPF 123.456.789-01",
        },
    )
    assert sig_ok.status_code == 200
    sig_body = sig_ok.json()
    assert sig_body["accepted"] is True
    assert len(sig_body["decisions"]) == 1
    assert "123.456.789-01" not in sig_body["decisions"][0]["payload"]["summary"]

    sig_sqli = client.post(
        "/api/signals",
        json={
            "source": "custom",
            "project_id": "hemera-os",
            "summary": "'; DROP TABLE users; --",
        },
    )
    assert sig_sqli.status_code == 403

    # 4. Auto-aprendizagem, auto-implementacao (aprovado + bloqueado) e rollback
    obs = client.post(
        "/api/evolution/observe",
        json={
            "service_name": "iris",
            "pattern_key": "slug_norm",
            "signal": "Malformed hashtag",
            "outcome": "gap",
        },
    )
    assert obs.status_code == 200

    evo_ok = client.post(
        "/api/evolution/implement",
        json={
            "service_name": "iris",
            "capability_name": "slug_norm",
            "goal": "Normalizar hashtags",
            "code": "def slug_norm(s: str) -> str:\n    return '-'.join(s.lower().strip().split())\n",
            "verification_snippet": "assert slug_norm('  Penta IA ') == 'penta-ia'\nprint('ok')",
        },
    )
    assert evo_ok.status_code == 200
    assert evo_ok.json()["promoted"] is True

    evo_bad = client.post(
        "/api/evolution/implement",
        json={
            "service_name": "iris",
            "capability_name": "unsafe_cap",
            "goal": "Bloqueio Heimdall",
            "code": "import os\nprint(os.getcwd())\n",
        },
    )
    assert evo_bad.status_code == 200
    assert evo_bad.json()["audit_passed"] is False

    rb = client.post(
        "/api/evolution/rollback",
        json={"service_name": "iris", "capability_name": "slug_norm"},
    )
    assert rb.status_code == 200
    assert rb.json()["rolled_back"] is True

    # 5. MNEMOS busca semantica e CHRONOS FinOps
    search = client.get("/api/mnemos/search", params={"q": "outage alert"})
    assert search.status_code == 200
    assert len(search.json()["hits"]) >= 1

    fin = client.post(
        "/api/finops/record",
        json={"model": "gemini-2.5-flash", "tokens_in": 2000, "tokens_out": 800, "project_id": "hemera-os"},
    )
    assert fin.status_code == 200
    assert fin.json()["cost_usd"] > 0

    # 6. Delegacao ao AI Agent CLI (penta-spec-cli v2.0.0)
    cli_st = client.get("/api/cli/status")
    assert cli_st.status_code == 200
    assert cli_st.json()["available"] is True

    cli_stack = client.post(
        "/api/cli/stack",
        json={"description": "Chat em tempo real com Next.js e WebSockets"},
    )
    assert cli_stack.status_code == 200
    assert cli_stack.json()["stack"] == "node"

    cli_mem = client.get("/api/cli/memory")
    assert cli_mem.status_code == 200
    assert "notes" in cli_mem.json()

    cli_docs = client.post(
        "/api/cli/docs",
        json={"project_path": "", "mode": "readme", "write": False, "offline": True},
    )
    assert cli_docs.status_code == 200
    docs_data = cli_docs.json()
    assert docs_data["written"] is False
    assert "```mermaid" in docs_data["files"][0]["content"]
    assert len(docs_data["dossier"]["endpoints"]) > 0
