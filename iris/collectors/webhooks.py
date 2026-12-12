"""IRIS Webhook Ingestor: recebe sinais externos/internos e publica no barramento Mercúrio.

Normaliza eventos de canais como WhatsApp, GitHub, alertas de produção ou webhooks
genéricos em `PentaEvent`, valida assinatura HMAC-SHA256 opcional e despacha para o
`MercurioEventBus` (onde o Heimdall sanitiza PII e bloqueia ameaças).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
from typing import Any

from mercurio.bus import EventPriority, MercurioEventBus, PentaEvent, PublishResult

_CHANNEL_RE = re.compile(r"[^a-z0-9_-]+")

_CRITICAL_KEYWORDS: tuple[str, ...] = ("outage", "critical", "breach", "down", "p0", "panic")
_HIGH_KEYWORDS: tuple[str, ...] = ("error", "erro", "alert", "alerta", "failure", "falha", "security")


def _normalize_channel(source: str) -> str:
    clean = _CHANNEL_RE.sub("_", (source or "generic").strip().lower()).strip("_")
    return clean or "generic"


def _infer_priority(channel: str, payload: dict[str, Any]) -> EventPriority:
    explicit = str(payload.get("priority", "")).strip().lower()
    if explicit in {"low", "normal", "high", "critical"}:
        return explicit  # type: ignore[return-value]
    serialized = f"{channel} {payload}".lower()
    if any(kw in serialized for kw in _CRITICAL_KEYWORDS):
        return "critical"
    if any(kw in serialized for kw in _HIGH_KEYWORDS):
        return "high"
    return "normal"


def sign_webhook_payload(raw_body: bytes, secret: str) -> str:
    """Gera assinatura HMAC-SHA256 no padrão `sha256=<hex>`."""
    digest = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def verify_webhook_signature(raw_body: bytes, signature: str | None, secret: str | None) -> bool:
    """Valida assinatura HMAC-SHA256 em tempo constante quando um segredo está configurado."""
    if not secret:
        return True
    if not signature:
        return False
    expected = sign_webhook_payload(raw_body, secret)
    return hmac.compare_digest(expected, signature.strip())


class IrisWebhookIngestor:
    """Normaliza webhooks externos/internos em `PentaEvent` e encaminha ao Mercúrio."""

    def __init__(
        self,
        *,
        bus: MercurioEventBus | None = None,
        webhook_secret: str | None = None,
        default_project_id: str = "pentaia",
    ) -> None:
        self.bus = bus
        self.webhook_secret = webhook_secret
        self.default_project_id = default_project_id

    async def ingest(
        self,
        source: str,
        payload: dict[str, Any],
        *,
        project_id: str | None = None,
        correlation_id: str | None = None,
        signature: str | None = None,
        raw_body: bytes | None = None,
    ) -> tuple[PentaEvent, PublishResult | None]:
        """Valida assinatura opcional, monta `PentaEvent` e publica no `MercurioEventBus`."""
        body_bytes = (
            raw_body
            if raw_body is not None
            else json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
        )
        if not verify_webhook_signature(body_bytes, signature, self.webhook_secret):
            raise PermissionError("Assinatura HMAC-SHA256 do webhook invalida ou ausente.")

        channel = _normalize_channel(source)
        priority = _infer_priority(channel, payload)
        summary = str(
            payload.get("summary")
            or payload.get("message")
            or payload.get("text")
            or payload.get("title")
            or f"Signal received from {channel}"
        )

        event_kwargs: dict[str, Any] = {
            "source": "iris",
            "target": "tas",
            "topic": f"iris.{channel}.signal",
            "priority": priority,
            "project_id": project_id or str(payload.get("project_id") or self.default_project_id),
            "payload": {
                **payload,
                "channel": channel,
                "summary": summary,
            },
            "metadata": {
                "ingested_by": "iris.collectors.webhooks",
                "signature_verified": bool(self.webhook_secret),
            },
        }
        if correlation_id and len(correlation_id.strip()) >= 8:
            event_kwargs["correlation_id"] = correlation_id.strip()

        event = PentaEvent(**event_kwargs)
        result: PublishResult | None = None
        if self.bus is not None:
            result = await self.bus.publish(event)
            event = result.event
        return event, result


async def ingest_webhook_signal(
    source: str,
    payload: dict[str, Any],
    *,
    project_id: str = "pentaia",
    bus: MercurioEventBus | None = None,
    correlation_id: str | None = None,
    signature: str | None = None,
    secret: str | None = None,
) -> PentaEvent:
    """Atalho assíncrono para ingerir um sinal de webhook pelo pilar IRIS."""
    ingestor = IrisWebhookIngestor(
        bus=bus,
        webhook_secret=secret,
        default_project_id=project_id,
    )
    event, _ = await ingestor.ingest(
        source,
        payload,
        project_id=project_id,
        correlation_id=correlation_id,
        signature=signature,
    )
    return event
