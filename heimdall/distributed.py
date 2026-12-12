"""Heimdall Distributed: rate limiting e trilha de auditoria em Redis com fallback local seguro.

Permite plugar qualquer cliente compatível com `redis.asyncio` (`RedisClientProtocol`)
mantendo fallback determinístico em memória quando o Redis não estiver configurado
ou ficar indisponível.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

from .audit import AuditLogger, SecurityEvent
from .rate_limit import LimitResult, SlidingWindowRateLimiter
from .sanitization import redact


@runtime_checkable
class RedisClientProtocol(Protocol):
    """Subconjunto mínimo compatível com `redis.asyncio.Redis`."""

    async def incr(self, key: str) -> int: ...

    async def expire(self, key: str, seconds: int) -> Any: ...

    async def lpush(self, key: str, value: str) -> Any: ...

    async def ltrim(self, key: str, start: int, end: int) -> Any: ...

    async def lrange(self, key: str, start: int, end: int) -> list[Any]: ...


@dataclass(frozen=True, slots=True)
class DistributedLimitResult:
    allowed: bool
    remaining: int
    retry_after_seconds: int
    backend: str


class DistributedRateLimiter:
    """Rate limiter distribuído via Redis com degradação graciosa para memória local."""

    def __init__(
        self,
        *,
        max_requests: int = 120,
        window_seconds: int = 60,
        redis_client: RedisClientProtocol | None = None,
        key_prefix: str = "heimdall:rl",
    ) -> None:
        self.max_requests = max(1, int(max_requests))
        self.window_seconds = max(1, int(window_seconds))
        self.redis_client = redis_client
        self.key_prefix = key_prefix
        self._fallback = SlidingWindowRateLimiter(
            requests=self.max_requests,
            window_seconds=self.window_seconds,
        )

    async def check(self, key: str) -> DistributedLimitResult:
        """Verifica cota de requisições no Redis (ou fallback local se indisponível)."""
        if self.redis_client is not None:
            bucket = int(time.time() // self.window_seconds)
            redis_key = f"{self.key_prefix}:{key}:{bucket}"
            try:
                current = int(await self.redis_client.incr(redis_key))
                if current == 1:
                    await self.redis_client.expire(redis_key, self.window_seconds)
                if current <= self.max_requests:
                    return DistributedLimitResult(
                        allowed=True,
                        remaining=max(0, self.max_requests - current),
                        retry_after_seconds=0,
                        backend="redis",
                    )
                retry_after = max(1, self.window_seconds - int(time.time() % self.window_seconds))
                return DistributedLimitResult(
                    allowed=False,
                    remaining=0,
                    retry_after_seconds=retry_after,
                    backend="redis",
                )
            except Exception:
                pass

        local: LimitResult = self._fallback.check(key)
        return DistributedLimitResult(
            allowed=local.allowed,
            remaining=local.remaining,
            retry_after_seconds=0 if local.allowed else max(1, local.reset_seconds),
            backend="memory_fallback",
        )


class RedisAuditSink:
    """Persistência de eventos de auditoria redigidos no Redis com fallback local."""

    def __init__(
        self,
        *,
        sensitive_fields: set[str] | None = None,
        redis_client: RedisClientProtocol | None = None,
        list_key: str = "heimdall:audit:events",
        max_entries: int = 500,
    ) -> None:
        fields = sensitive_fields or {"password", "token", "secret", "authorization", "api_key"}
        self.sensitive_fields = {f.lower() for f in fields}
        self.redis_client = redis_client
        self.list_key = list_key
        self.max_entries = max(1, int(max_entries))
        self._fallback_logger = AuditLogger(self.sensitive_fields)

    async def record(self, event: SecurityEvent) -> str:
        """Grava o evento já redigido no Redis (ou fallback local) e retorna o backend usado."""
        redacted_details = redact(event.details, self.sensitive_fields)
        payload = json.dumps(
            {
                "event_type": event.event_type,
                "actor_id": event.actor_id,
                "source_ip": event.source_ip,
                "outcome": event.outcome,
                "details": redacted_details,
                "timestamp": event.timestamp.isoformat(),
            },
            ensure_ascii=False,
        )

        if self.redis_client is not None:
            try:
                await self.redis_client.lpush(self.list_key, payload)
                await self.redis_client.ltrim(self.list_key, 0, self.max_entries - 1)
                return "redis"
            except Exception:
                pass

        self._fallback_logger.log(event)
        return "memory_fallback"

    async def recent(self, limit: int = 50) -> list[dict[str, Any]]:
        """Recupera eventos recentes do Redis ou do buffer local."""
        capped = max(1, min(limit, self.max_entries))
        if self.redis_client is not None:
            try:
                raw_items = await self.redis_client.lrange(self.list_key, 0, capped - 1)
                parsed: list[dict[str, Any]] = []
                for item in raw_items:
                    text = item.decode("utf-8") if isinstance(item, bytes) else str(item)
                    parsed.append(json.loads(text))
                return parsed
            except Exception:
                pass

        return [
            {
                "event_type": ev.event_type,
                "actor_id": ev.actor_id,
                "source_ip": ev.source_ip,
                "outcome": ev.outcome,
                "details": ev.details,
                "timestamp": ev.timestamp.isoformat(),
            }
            for ev in self._fallback_logger.recent(capped)
        ]
