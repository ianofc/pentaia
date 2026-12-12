"""Testes determinísticos ATENA para `tas.app.services.event_triage`."""

from __future__ import annotations

import pytest

from mercurio.bus import MercurioEventBus, PentaEvent
from tas.app.services.event_triage import TasEventTriageService, triage_penta_event


@pytest.mark.asyncio
async def test_thalamus_filters_unsafe_or_blacklisted_events() -> None:
    service = TasEventTriageService(
        default_context="STUDY",
        user_profile={"blacklisted_tags": ["spam"]},
    )

    unsafe_event = PentaEvent(
        source="iris",
        topic="iris.feed.item",
        project_id="hemera-os",
        payload={"title": "Item fora de contexto", "safety": "unsafe"},
    )
    decision = await service.triage(unsafe_event)
    assert decision.accepted is False
    assert decision.reason == "filtered_by_thalamus"
    assert decision.prioritized_event is None

    blacklisted_event = PentaEvent(
        source="iris",
        topic="iris.feed.item",
        project_id="hemera-os",
        payload={"title": "Anuncio", "tags": ["spam"]},
    )
    decision_tag = await service.triage(blacklisted_event)
    assert decision_tag.accepted is False
    assert len(service.filtered_events) == 2


@pytest.mark.asyncio
async def test_sara_and_accubens_prioritize_incident_and_publish_to_bus() -> None:
    bus = MercurioEventBus()
    received_for_zios: list[PentaEvent] = []

    service = TasEventTriageService()
    service.attach(bus, topic_pattern="iris.#")
    bus.subscribe("tas.accubens.prioritized", lambda ev: received_for_zios.append(ev))

    incident = PentaEvent(
        correlation_id="corr-tas-incident-01",
        source="iris",
        topic="iris.security.alert",
        priority="high",
        project_id="hemera-os",
        payload={
            "summary": "Critical security error detected in auth worker",
            "weight": 3,
        },
    )
    await bus.publish(incident)

    assert len(received_for_zios) == 1
    prioritized = received_for_zios[0]
    assert prioritized.correlation_id == "corr-tas-incident-01"
    assert prioritized.source == "tas"
    assert prioritized.target == "zios"
    assert prioritized.priority in {"high", "critical"}
    assert prioritized.payload["urgency"] > 0.8
    assert prioritized.payload["impact_score"] >= 0.75

    # Testa também o atalho funcional isolado
    standalone = await triage_penta_event(incident)
    assert standalone is not None
    assert standalone.topic == "tas.accubens.prioritized"
