"""Testes ATENA de integração para PentaIAMeshRuntime, IRIS webhooks/scheduler e Broadcaster."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from iris import main as iris_main
from iris.collectors.webhooks import IrisWebhookIngestor, sign_webhook_payload
from mercurio import main as mercurio_main
from mercurio.bus import MercurioEventBus
from mercurio.core.broadcaster import Broadcaster
from pentaia_bootstrap import PentaIAMeshRuntime


@pytest.mark.asyncio
async def test_pentaia_mesh_runtime_full_autonomous_cycle(tmp_path: Path) -> None:
    runtime = PentaIAMeshRuntime(
        data_dir=tmp_path / "mesh_data",
        project_budgets_usd={"hemera-os": 1.0},
        auto_evolve_threshold=2,
    )

    # 1. Sinal com PII atravessa IRIS -> Heimdall -> Mercúrio -> TAS -> ZIOS -> Broadcaster
    res = await runtime.ingest_signal(
        "whatsapp",
        {
            "summary": "Critical outage alert sent by CPF 111.222.333-44",
            "weight": 3,
        },
        project_id="hemera-os",
        correlation_id="corr-runtime-0001",
    )
    assert res["accepted"] is True
    assert res["blocked"] is False
    assert len(res["decisions"]) == 1
    decision = res["decisions"][0]
    assert decision.correlation_id == "corr-runtime-0001"
    assert "111.222.333-44" not in decision.payload["summary"]

    # 2. Consolida memoria MNEMOS da malha
    cons = runtime.consolidate_memory()
    assert cons["consolidated_count"] >= 1

    # 3. Qualquer serviço da malha pode se auto-implementar via EvolutionMesh auditado
    evo = await runtime.evolve_service(
        "heimdall",
        capability_name="mask_plate",
        goal="Mascarar placas de veiculos em logs operacionais",
        code="import re\ndef mask_plate(s: str) -> str:\n    return re.sub(r'[A-Z]{3}-\\d{4}', '[PLATE]', s)\n",
        verification_snippet="assert mask_plate('Carro ABC-1234') == 'Carro [PLATE]'\nprint('plate_ok')",
        project_id="pentaia",
        correlation_id="corr-runtime-0001",
    )
    assert evo.promoted is True
    assert evo.audit_passed is True

    snap = runtime.status()
    assert snap["events_processed"] >= 3
    assert snap["decisions_emitted"] == 1
    assert snap["broadcast_deliveries"] >= 1
    assert snap["evolution_mesh"]["per_service"]["heimdall"]["promoted_capabilities"] == 1


def test_iris_http_webhooks_and_scheduler_endpoints(monkeypatch) -> None:
    secret = "iris-http-webhook-secret"
    isolated_bus = MercurioEventBus()
    monkeypatch.setattr(iris_main, "IRIS_EVENT_BUS", isolated_bus)
    monkeypatch.setattr(
        iris_main,
        "IRIS_WEBHOOK_INGESTOR",
        IrisWebhookIngestor(bus=isolated_bus, webhook_secret=secret, default_project_id="hemera-os"),
    )
    monkeypatch.setattr(
        iris_main.IRIS_SCHEDULER,
        "scan_fn",
        lambda: {"google_trends": ["#PentaIA"], "summary": "Mocked scheduled scan"},
    )
    monkeypatch.setattr(iris_main.IRIS_SCHEDULER, "bus", isolated_bus)

    client = TestClient(iris_main.app)

    payload = {"message": "Alerta de sistema", "project_id": "hemera-os"}
    raw = json.dumps(payload).encode("utf-8")
    bad = client.post("/api/v1/iris/webhooks/github", content=raw, headers={"Content-Type": "application/json", "X-PentaIA-Signature": "sha256=wrong"})
    assert bad.status_code == 401

    good_sig = sign_webhook_payload(raw, secret)
    good = client.post(
        "/api/v1/iris/webhooks/github",
        content=raw,
        headers={
            "Content-Type": "application/json",
            "X-PentaIA-Signature": good_sig,
            "X-Correlation-ID": "corr-iris-http-01",
        },
    )
    assert good.status_code == 200
    assert good.json()["event"]["correlation_id"] == "corr-iris-http-01"

    trig = client.post("/api/v1/iris/scheduler/trigger")
    assert trig.status_code == 200
    assert trig.json()["triggered"] is True

    st = client.get("/api/v1/iris/scheduler/status")
    assert st.status_code == 200
    assert st.json()["runs_completed"] >= 1


@pytest.mark.asyncio
async def test_mercurio_broadcaster_async_dispatch_and_mesh_health() -> None:
    delivered_urls: list[str] = []

    def _mock_handler(request: httpx.Request) -> httpx.Response:
        delivered_urls.append(str(request.url))
        return httpx.Response(202, json={"ok": True})

    transport = httpx.MockTransport(_mock_handler)
    broadcaster = Broadcaster(
        webhook_urls=[
            "https://hooks.iosantos.internal/notify",
            "https://evil.example.com/exfil",
        ],
        allowed_hosts={"hooks.iosantos.internal"},
    )

    records = await broadcaster.dispatch_event(
        {"topic": "zios.decision.created", "summary": "Proactive alert"},
        correlation_id="corr-bc-0001",
        transport=transport,
    )
    assert any(r.channel == "webhook" and r.delivered and r.status_code == 202 for r in records)
    assert any(r.channel == "webhook" and not r.delivered and "allowlist" in r.detail for r in records)
    assert delivered_urls == ["https://hooks.iosantos.internal/notify"]

    client = TestClient(mercurio_main.app)
    mh = client.get("/api/v1/mercurio/mesh/health")
    assert mh.status_code == 200
    assert mh.json()["service"] == "mercurio"
