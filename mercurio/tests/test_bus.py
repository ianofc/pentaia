"""Testes determinísticos ATENA para `mercurio.bus` e o ciclo dos 5 pilares."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from mercurio import main as mercurio_main
from mercurio.bus import (
    MercurioBusProtocol,
    MercurioEventBus,
    PentaEvent,
    get_event_json_schema,
    topic_matches,
)


def test_event_schema_and_topic_matching() -> None:
    schema = get_event_json_schema()
    assert schema["title"] == "PentaEvent"
    assert schema["$schema"].endswith("2020-12/schema")
    assert "correlation_id" in schema["properties"]
    assert "security" in schema["properties"]

    assert topic_matches("iris.*", "iris.trends") is True
    assert topic_matches("iris.*", "iris.trends.detected") is False
    assert topic_matches("iris.#", "iris.trends.detected") is True
    assert topic_matches("#", "zios.decision.created") is True
    assert topic_matches("tas.*.routed", "tas.thalamus.routed") is True

    with pytest.raises(ValidationError):
        PentaEvent(source="iris", topic="Invalid Topic!", project_id="pentaia")


@pytest.mark.asyncio
async def test_bus_applies_heimdall_sanitization_and_blocks_threats() -> None:
    bus = MercurioEventBus()
    assert isinstance(bus, MercurioBusProtocol)

    received: list[PentaEvent] = []
    bus.subscribe("iris.#", lambda ev: received.append(ev))

    clean_result = await bus.publish(
        PentaEvent(
            source="iris",
            target="tas",
            topic="iris.whatsapp.message",
            project_id="hemera-os",
            payload={
                "text": "Aluno CPF 111.222.333-44 email aluno@escola.edu.br",
                "password": "plain-password",
            },
        )
    )
    assert clean_result.accepted is True
    assert clean_result.blocked is False
    assert clean_result.delivered_count == 1
    assert len(received) == 1
    delivered = received[0]
    assert delivered.security.heimdall_verified is True
    assert delivered.security.pii_redacted is True
    assert "111.222.333-44" not in delivered.payload["text"]
    assert "aluno@escola.edu.br" not in delivered.payload["text"]
    assert delivered.payload["password"] == "***"

    # Payload com tentativa de SQLi deve ser bloqueado pelo Heimdall e ir para dead_letters
    blocked_result = await bus.publish(
        PentaEvent(
            source="external",
            topic="iris.webhook.inbound",
            project_id="hemera-os",
            payload={"query": "admin' OR 1=1 --"},
        )
    )
    assert blocked_result.accepted is False
    assert blocked_result.blocked is True
    assert blocked_result.delivered_count == 0
    assert len(received) == 1
    assert len(bus.dead_letters()) == 1
    assert "heimdall_blocked" in bus.dead_letters()[0].reason


@pytest.mark.asyncio
async def test_bus_isolates_subscriber_failures_and_preserves_5_pillar_lifecycle() -> None:
    bus = MercurioEventBus()
    trace: list[tuple[str, str]] = []

    async def failing_subscriber(_ev: PentaEvent) -> None:
        raise RuntimeError("falha simulada")

    async def tas_triage(ev: PentaEvent) -> None:
        trace.append(("tas", ev.correlation_id))
        await bus.publish(
            ev.child_event(
                source="tas",
                target="zios",
                topic="tas.accubens.prioritized",
                priority="high",
                payload={"score": 0.95, "origin_topic": ev.topic},
            )
        )

    async def zios_decide(ev: PentaEvent) -> None:
        trace.append(("zios", ev.correlation_id))

    failing_sub = bus.subscribe("iris.trends.*", failing_subscriber)
    bus.subscribe("iris.trends.*", tas_triage)
    bus.subscribe("tas.accubens.prioritized", zios_decide)

    initial = PentaEvent(
        correlation_id="corr-lifecycle-001",
        source="iris",
        target="tas",
        topic="iris.trends.detected",
        project_id="lyv",
        payload={"topic": "python-ai"},
    )
    result = await bus.publish(initial)

    assert result.accepted is True
    assert result.delivered_count == 1
    assert result.failed_count == 1
    assert trace == [
        ("tas", "corr-lifecycle-001"),
        ("zios", "corr-lifecycle-001"),
    ]
    assert len(bus.history()) == 2
    assert len(bus.dead_letters()) == 1
    assert bus.dead_letters()[0].subscriber_id == failing_sub

    assert bus.unsubscribe(failing_sub) is True
    assert bus.unsubscribe(failing_sub) is False


def test_mercurio_http_events_endpoints_sanitize_and_block(monkeypatch) -> None:
    isolated_bus = MercurioEventBus()
    monkeypatch.setattr(mercurio_main, "EVENT_BUS", isolated_bus)

    client = TestClient(mercurio_main.app)

    # 1. Schema endpoint
    schema_resp = client.get("/api/v1/mercurio/events/schema")
    assert schema_resp.status_code == 200
    assert schema_resp.json()["title"] == "PentaEvent"

    # 2. Publicacao com PII + propagacao X-Correlation-ID
    pub_resp = client.post(
        "/api/v1/mercurio/events",
        headers={"X-Correlation-ID": "corr-http-mercurio-01"},
        json={
            "source": "iris",
            "target": "tas",
            "topic": "iris.webhook.received",
            "project_id": "hemera-os",
            "payload": {"message": "Contato CPF 999.888.777-66"},
        },
    )
    assert pub_resp.status_code == 200
    body = pub_resp.json()
    assert body["accepted"] is True
    assert body["event"]["correlation_id"] == "corr-http-mercurio-01"
    assert body["event"]["security"]["heimdall_verified"] is True
    assert "999.888.777-66" not in body["event"]["payload"]["message"]

    # 3. Bloqueio 403 pelo Heimdall em caso de SQLi
    blocked_resp = client.post(
        "/api/v1/mercurio/events",
        json={
            "source": "external",
            "topic": "iris.webhook.received",
            "project_id": "hemera-os",
            "payload": {"query": "'; DROP TABLE users; --"},
        },
    )
    assert blocked_resp.status_code == 403
    assert blocked_resp.json()["detail"]["error"] == "blocked_by_heimdall"

    # 4. Listagem de historico e dead_letters
    list_resp = client.get("/api/v1/mercurio/events", params={"topic": "iris.#"})
    assert list_resp.status_code == 200
    data = list_resp.json()
    assert len(data["events"]) == 1
    assert len(data["dead_letters"]) == 1
