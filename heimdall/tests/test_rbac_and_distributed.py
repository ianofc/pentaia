"""Testes determinísticos ATENA para `heimdall.rbac` e `heimdall.distributed`."""

from __future__ import annotations

import time
from typing import Any

import pytest

from heimdall import (
    DistributedRateLimiter,
    RedisAuditSink,
    SecurityEvent,
    issue_signed_token,
    verify_jwt_rbac,
)


class _FakeAsyncRedis:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.counters: dict[str, int] = {}
        self.lists: dict[str, list[str]] = {}
        self.ttls: dict[str, int] = {}

    async def incr(self, key: str) -> int:
        if self.fail:
            raise ConnectionError("redis down")
        self.counters[key] = self.counters.get(key, 0) + 1
        return self.counters[key]

    async def expire(self, key: str, seconds: int) -> bool:
        if self.fail:
            raise ConnectionError("redis down")
        self.ttls[key] = seconds
        return True

    async def lpush(self, key: str, value: str) -> int:
        if self.fail:
            raise ConnectionError("redis down")
        bucket = self.lists.setdefault(key, [])
        bucket.insert(0, value)
        return len(bucket)

    async def ltrim(self, key: str, start: int, end: int) -> bool:
        if self.fail:
            raise ConnectionError("redis down")
        bucket = self.lists.get(key, [])
        self.lists[key] = bucket[start : end + 1]
        return True

    async def lrange(self, key: str, start: int, end: int) -> list[Any]:
        if self.fail:
            raise ConnectionError("redis down")
        bucket = self.lists.get(key, [])
        return bucket[start : end + 1]


def test_jwt_rbac_issue_verify_scope_tenant_and_expiration() -> None:
    secret = "heimdall-super-secret-signing-key"
    token = issue_signed_token(
        "user-42",
        "editor",
        secret=secret,
        tenant_id="hemera-os",
        ttl_seconds=120,
    )

    ok = verify_jwt_rbac(
        f"Bearer {token}",
        "events:write",
        secret=secret,
        expected_tenant_id="hemera-os",
    )
    assert ok.allowed is True
    assert ok.claims is not None
    assert ok.claims.subject == "user-42"

    wrong_scope = verify_jwt_rbac(token, "admin:delete", secret=secret, expected_tenant_id="hemera-os")
    assert wrong_scope.allowed is False
    assert wrong_scope.reason == "missing_scope:admin:delete"

    wrong_tenant = verify_jwt_rbac(token, "events:write", secret=secret, expected_tenant_id="lyv")
    assert wrong_tenant.allowed is False
    assert wrong_tenant.reason == "tenant_mismatch"

    expired = verify_jwt_rbac(token, "events:write", secret=secret, now_ts=int(time.time()) + 9999)
    assert expired.allowed is False
    assert expired.reason == "token_expired"

    tampered = verify_jwt_rbac(token[:-2] + "aa", "events:write", secret=secret)
    assert tampered.allowed is False
    assert tampered.reason == "invalid_signature"


@pytest.mark.asyncio
async def test_distributed_rate_limiter_and_audit_sink_redis_and_fallback() -> None:
    redis_ok = _FakeAsyncRedis()
    limiter = DistributedRateLimiter(max_requests=2, window_seconds=60, redis_client=redis_ok)

    r1 = await limiter.check("ip:10.0.0.1")
    r2 = await limiter.check("ip:10.0.0.1")
    r3 = await limiter.check("ip:10.0.0.1")
    assert r1.allowed is True and r1.backend == "redis"
    assert r2.allowed is True and r2.remaining == 0
    assert r3.allowed is False and r3.backend == "redis"

    # Fallback automático quando Redis falha
    limiter_down = DistributedRateLimiter(max_requests=1, window_seconds=60, redis_client=_FakeAsyncRedis(fail=True))
    fb1 = await limiter_down.check("ip:10.0.0.2")
    fb2 = await limiter_down.check("ip:10.0.0.2")
    assert fb1.allowed is True and fb1.backend == "memory_fallback"
    assert fb2.allowed is False and fb2.backend == "memory_fallback"

    # Audit sink redige segredos no Redis e degrada com segurança no fallback
    sink = RedisAuditSink(redis_client=redis_ok)
    backend = await sink.record(
        SecurityEvent(
            event_type="auth_login",
            actor_id="user-42",
            source_ip="127.0.0.1",
            outcome="success",
            details={"password": "plain", "route": "/login"},
        )
    )
    assert backend == "redis"
    events = await sink.recent(limit=5)
    assert len(events) == 1
    assert events[0]["details"]["password"] == "***"

    sink_down = RedisAuditSink(redis_client=_FakeAsyncRedis(fail=True))
    fb_backend = await sink_down.record(
        SecurityEvent(
            event_type="auth_login",
            actor_id="user-42",
            source_ip="127.0.0.1",
            outcome="blocked",
            details={"token": "secret-val"},
        )
    )
    assert fb_backend == "memory_fallback"
    fb_events = await sink_down.recent(limit=5)
    assert fb_events[0]["details"]["token"] == "***"
