"""Testes determinísticos ATENA para `mercurio.redis_bus`."""

from __future__ import annotations

import pytest

from mercurio.bus import MercurioEventBus, PentaEvent
from mercurio.redis_bus import RedisEventBusAdapter


class _FakePubSubRedis:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.published: list[tuple[str, str]] = []

    async def publish(self, channel: str, message: str) -> int:
        if self.fail:
            raise ConnectionError("redis pubsub unreachable")
        self.published.append((channel, message))
        return 1


@pytest.mark.asyncio
async def test_redis_event_bus_adapter_publishes_sanitized_blocks_threats_and_prevents_loops() -> None:
    redis_client = _FakePubSubRedis()
    bus_a = MercurioEventBus()
    bus_b = MercurioEventBus()

    received_b: list[PentaEvent] = []
    bus_b.subscribe("iris.#", lambda ev: received_b.append(ev))

    adapter_a = RedisEventBusAdapter(local_bus=bus_a, redis_client=redis_client, node_id="node-a")
    adapter_b = RedisEventBusAdapter(local_bus=bus_b, redis_client=redis_client, node_id="node-b")

    # 1. Publicacao limpa com PII -> sanitizada antes de chegar no Redis
    out = await adapter_a.publish_remote(
        PentaEvent(
            correlation_id="corr-redis-001",
            source="iris",
            topic="iris.trends.detected",
            project_id="lyv",
            payload={"text": "Autor email dev@iosantos.com.br"},
        )
    )
    assert out.remote_published is True
    assert out.backend == "redis"
    assert len(redis_client.published) == 1
    channel, raw_msg = redis_client.published[0]
    assert channel == "pentaia:events:iris.trends.detected"
    assert "dev@iosantos.com.br" not in raw_msg

    # 2. Loop prevention no proprio no A vs entrega normal no no B
    assert await adapter_a.handle_remote_message(raw_msg) is None
    res_b = await adapter_b.handle_remote_message(raw_msg)
    assert res_b is not None and res_b.delivered_count == 1
    assert len(received_b) == 1
    assert received_b[0].correlation_id == "corr-redis-001"

    # 3. Payload SQLi bloqueado pelo Heimdall ANTES do Redis
    blocked = await adapter_a.publish_remote(
        PentaEvent(
            source="external",
            topic="iris.webhook.signal",
            project_id="lyv",
            payload={"q": "'; DROP TABLE users; --"},
        )
    )
    assert blocked.remote_published is False
    assert blocked.backend == "blocked_by_heimdall"
    assert len(redis_client.published) == 1

    # 4. Fallback em memoria quando Redis cai
    adapter_down = RedisEventBusAdapter(local_bus=MercurioEventBus(), redis_client=_FakePubSubRedis(fail=True))
    fb = await adapter_down.publish_remote(
        PentaEvent(source="zios", topic="zios.decision.created", project_id="pentaia", payload={"ok": True})
    )
    assert fb.local_result.accepted is True
    assert fb.remote_published is False
    assert fb.backend == "memory_fallback"
