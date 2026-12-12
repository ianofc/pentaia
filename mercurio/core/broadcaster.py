"""Mercúrio Broadcaster: distribuição multi-canal assíncrona com guarda SSRF e histórico.

Substitui o stub anterior mantendo retrocompatibilidade de `distribute(data)` e
adicionando entrega assíncrona de `PentaEvent` para canais configurados (`log`,
`webhook` via `httpx.AsyncClient` com allowlist de hosts).
"""

from __future__ import annotations

import logging
import os
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

import httpx

logger = logging.getLogger("mercurio.broadcaster")


@dataclass(frozen=True, slots=True)
class DeliveryRecord:
    channel: str
    target: str
    delivered: bool
    status_code: int | None = None
    detail: str = ""
    recorded_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


def _is_webhook_url_allowed(url: str, allowed_hosts: set[str] | None = None) -> tuple[bool, str]:
    parsed = urlparse((url or "").strip())
    if parsed.scheme not in {"http", "https"}:
        return False, "invalid_scheme"
    host = (parsed.hostname or "").lower()
    if not host:
        return False, "missing_host"
    if allowed_hosts:
        if host not in {h.lower() for h in allowed_hosts}:
            return False, f"host_not_in_allowlist:{host}"
    return True, "ok"


class Broadcaster:
    """Distribuidor multi-canal do Mercúrio com histórico auditável e entrega assíncrona."""

    def __init__(
        self,
        *,
        webhook_urls: list[str] | None = None,
        allowed_hosts: set[str] | None = None,
        timeout_s: float = 3.0,
        max_records: int = 200,
    ) -> None:
        env_urls = [
            u.strip()
            for u in os.getenv("MERCURIO_WEBHOOK_URLS", "").split(",")
            if u.strip()
        ]
        env_hosts = {
            h.strip().lower()
            for h in os.getenv("MERCURIO_WEBHOOK_ALLOWED_HOSTS", "").split(",")
            if h.strip()
        }
        self.webhook_urls = list(webhook_urls) if webhook_urls is not None else env_urls
        self.allowed_hosts = allowed_hosts if allowed_hosts is not None else (env_hosts or None)
        self.timeout_s = max(0.5, float(timeout_s))
        self._deliveries: deque[DeliveryRecord] = deque(maxlen=max(1, max_records))

    def distribute(self, data: dict[str, Any] | None) -> DeliveryRecord | None:
        """Mantém compatibilidade síncrona para resumos de tendências/matches via logging estruturado."""
        if not data:
            return None
        trends = data.get("google_trends", [])
        matches = data.get("matches", [])
        top_trend = trends[0] if trends else "Nenhum"
        logger.info(
            "MERCURIO BROADCAST | top_trend=%s | matches=%d",
            top_trend,
            len(matches),
        )
        record = DeliveryRecord(
            channel="log",
            target="mercurio.broadcaster",
            delivered=True,
            detail=f"top_trend={top_trend};matches={len(matches)}",
        )
        self._deliveries.append(record)
        return record

    async def dispatch_event(
        self,
        event_payload: dict[str, Any],
        *,
        correlation_id: str = "",
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> list[DeliveryRecord]:
        """Entrega um evento sanitizado para todos os canais configurados (log + webhooks HTTP)."""
        records: list[DeliveryRecord] = []
        topic = str(event_payload.get("topic", "mercurio.event"))
        logger.info("MERCURIO DISPATCH | topic=%s | correlation_id=%s", topic, correlation_id)
        log_rec = DeliveryRecord(
            channel="log",
            target=topic,
            delivered=True,
            detail="logged",
        )
        self._deliveries.append(log_rec)
        records.append(log_rec)

        if not self.webhook_urls:
            return records

        headers = {"Content-Type": "application/json"}
        if correlation_id:
            headers["X-Correlation-ID"] = correlation_id

        async with httpx.AsyncClient(timeout=self.timeout_s, transport=transport) as client:
            for url in self.webhook_urls:
                ok, reason = _is_webhook_url_allowed(url, self.allowed_hosts)
                if not ok:
                    rec = DeliveryRecord(
                        channel="webhook",
                        target=url,
                        delivered=False,
                        detail=f"blocked:{reason}",
                    )
                    self._deliveries.append(rec)
                    records.append(rec)
                    continue

                try:
                    resp = await client.post(url, json=event_payload, headers=headers)
                    rec = DeliveryRecord(
                        channel="webhook",
                        target=url,
                        delivered=200 <= resp.status_code < 300,
                        status_code=resp.status_code,
                        detail=f"http_{resp.status_code}",
                    )
                except httpx.HTTPError as exc:
                    rec = DeliveryRecord(
                        channel="webhook",
                        target=url,
                        delivered=False,
                        detail=f"http_error:{type(exc).__name__}",
                    )
                self._deliveries.append(rec)
                records.append(rec)

        return records

    def recent_deliveries(self, limit: int = 50) -> list[DeliveryRecord]:
        return list(self._deliveries)[-max(1, limit) :]
