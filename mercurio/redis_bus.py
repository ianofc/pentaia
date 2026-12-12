"""Mercúrio Redis Event Bus Adapter: transporte distribuído Pub/Sub com fallback local.

Envolve o `MercurioEventBus` aplicando o gate Heimdall ANTES da publicação remota no
Redis (Pub/Sub e/ou Stream), prevenindo loops entre nós via `node_id` e degradando
com segurança para o barramento local em memória quando o Redis não estiver disponível.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable
from uuid import uuid4

from mercurio.bus import MercurioEventBus, PentaEvent, PublishResult


@runtime_checkable
class RedisPubSubClientProtocol(Protocol):
    """Interface mínima compatível com `redis.asyncio.Redis` para Pub/Sub."""

    async def publish(self, channel: str, message: str) -> Any: ...


@dataclass(slots=True)
class RemotePublishOutcome:
    local_result: PublishResult
    remote_published: bool
    channel: str
    backend: str
    error: str | None = None


class RedisEventBusAdapter:
    """Adaptador Pub/Sub distribuído para o `MercurioEventBus`."""

    def __init__(
        self,
        local_bus: MercurioEventBus | None = None,
        *,
        redis_client: RedisPubSubClientProtocol | None = None,
        channel_prefix: str = "pentaia:events",
        node_id: str | None = None,
    ) -> None:
        self.local_bus = local_bus or MercurioEventBus()
        self.redis_client = redis_client
        self.channel_prefix = channel_prefix.rstrip(":")
        self.node_id = node_id or f"node-{uuid4().hex[:8]}"

    def channel_for_topic(self, topic: str) -> str:
        return f"{self.channel_prefix}:{topic.strip().lower()}"

    async def publish_remote(self, event: PentaEvent) -> RemotePublishOutcome:
        """Executa gate Heimdall + despacho local e publica o envelope sanitizado no Redis."""
        tagged_meta = {**event.metadata, "origin_node_id": self.node_id}
        tagged_event = event.model_copy(update={"metadata": tagged_meta})

        local_result = await self.local_bus.publish(tagged_event)
        channel = self.channel_for_topic(local_result.event.topic)

        if local_result.blocked or not local_result.accepted:
            return RemotePublishOutcome(
                local_result=local_result,
                remote_published=False,
                channel=channel,
                backend="blocked_by_heimdall",
            )

        if self.redis_client is None:
            return RemotePublishOutcome(
                local_result=local_result,
                remote_published=False,
                channel=channel,
                backend="memory_fallback",
            )

        envelope_json = local_result.event.model_dump_json()
        try:
            await self.redis_client.publish(channel, envelope_json)
            return RemotePublishOutcome(
                local_result=local_result,
                remote_published=True,
                channel=channel,
                backend="redis",
            )
        except Exception as exc:
            return RemotePublishOutcome(
                local_result=local_result,
                remote_published=False,
                channel=channel,
                backend="memory_fallback",
                error=f"{type(exc).__name__}: {exc}",
            )

    async def handle_remote_message(self, raw_message: str | bytes) -> PublishResult | None:
        """Recebe uma mensagem do Redis Pub/Sub e injeta nos subscribers locais evitando loop."""
        text = raw_message.decode("utf-8") if isinstance(raw_message, bytes) else str(raw_message)
        parsed = json.loads(text)
        origin_node = parsed.get("metadata", {}).get("origin_node_id")
        if origin_node == self.node_id:
            return None

        event = PentaEvent.model_validate(parsed)
        return await self.local_bus.publish(event)
