"""Testes determinísticos ATENA para `iris.collectors.webhooks` e `iris.workers.scheduler`."""

from __future__ import annotations

import json

import pytest

from iris.collectors.webhooks import (
    IrisWebhookIngestor,
    ingest_webhook_signal,
    sign_webhook_payload,
    verify_webhook_signature,
)
from iris.workers.scheduler import IrisAsyncScheduler, schedule_periodic_scan
from mercurio.bus import MercurioEventBus, PentaEvent


@pytest.mark.asyncio
async def test_webhook_ingestor_verifies_hmac_and_sanitizes_via_bus() -> None:
    bus = MercurioEventBus()
    captured: list[PentaEvent] = []
    bus.subscribe("iris.#", lambda ev: captured.append(ev))

    secret = "iris-webhook-secret-key"
    payload = {"message": "Erro critico reportado por maria@escola.edu.br", "priority": "high"}
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    valid_sig = sign_webhook_payload(raw, secret)

    assert verify_webhook_signature(raw, valid_sig, secret) is True
    assert verify_webhook_signature(raw, "sha256=invalida", secret) is False

    ingestor = IrisWebhookIngestor(bus=bus, webhook_secret=secret, default_project_id="hemera-os")
    with pytest.raises(PermissionError):
        await ingestor.ingest("whatsapp", payload, signature="sha256=errada")

    event = await ingest_webhook_signal(
        "WhatsApp Group",
        payload,
        project_id="hemera-os",
        bus=bus,
        correlation_id="corr-iris-wh-01",
        signature=valid_sig,
        secret=secret,
    )
    assert event.topic == "iris.whatsapp_group.signal"
    assert event.correlation_id == "corr-iris-wh-01"
    assert len(captured) == 1
    assert "maria@escola.edu.br" not in captured[0].payload["message"]


@pytest.mark.asyncio
async def test_async_scheduler_runs_periodically_and_isolates_failures() -> None:
    bus = MercurioEventBus()
    attempts = {"count": 0}

    async def flaky_scan() -> dict[str, object]:
        attempts["count"] += 1
        if attempts["count"] == 1:
            raise RuntimeError("transient upstream error")
        return {"trends": ["#Python", "#PentaIA"], "summary": "Scan ok"}

    scheduler = IrisAsyncScheduler(flaky_scan, interval_s=0.01, bus=bus, project_id="lyv")
    stats = await scheduler.run_loop(max_iterations=2)

    assert stats.runs_failed == 1
    assert stats.runs_completed == 1
    assert stats.events_published == 1
    assert len(bus.history(topic_pattern="iris.trends.detected")) == 1

    quick_stats = await schedule_periodic_scan(
        lambda: {"trends": ["#Hemera"]},
        interval_s=0.01,
        bus=bus,
        project_id="hemera-os",
        max_iterations=1,
    )
    assert quick_stats.runs_completed == 1
    assert quick_stats.events_published == 1
