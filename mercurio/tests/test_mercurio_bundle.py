from __future__ import annotations

import re
import time
from typing import Any, Callable, Dict, List

import httpx
import pytest
from fastapi.testclient import TestClient

import mercurio.main as mercurio_main


client = TestClient(mercurio_main.app)


@pytest.fixture(autouse=True)
def reset_mercurio_state():
    mercurio_main.BUNDLE_CACHE["expires_at"] = 0.0
    mercurio_main.BUNDLE_CACHE["payload"] = None
    for source_name in ("tas", "iris"):
        mercurio_main.SOURCE_STATE[source_name]["failures"] = 0.0
        mercurio_main.SOURCE_STATE[source_name]["cooldown_until"] = 0.0
    yield
    mercurio_main.BUNDLE_CACHE["expires_at"] = 0.0
    mercurio_main.BUNDLE_CACHE["payload"] = None
    for source_name in ("tas", "iris"):
        mercurio_main.SOURCE_STATE[source_name]["failures"] = 0.0
        mercurio_main.SOURCE_STATE[source_name]["cooldown_until"] = 0.0


def _build_fake_async_client(
    handler: Callable[[str, Dict[str, Any] | None], httpx.Response],
    recorded_calls: List[str],
    recorded_headers: List[Dict[str, str]],
):
    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            self._headers = dict(kwargs.get("headers") or {})
            recorded_headers.append(self._headers)

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def get(self, url: str, params: Dict[str, Any] | None = None, timeout: Any = None):
            recorded_calls.append(url)
            return handler(url, params)

    return FakeAsyncClient


def _ok_json_response(url: str, payload: Dict[str, Any], status_code: int = 200) -> httpx.Response:
    return httpx.Response(
        status_code=status_code,
        json=payload,
        request=httpx.Request("GET", url),
    )


def test_mercurio_health_endpoint_and_chronos_headers():
    generated = client.get("/")
    assert generated.status_code == 200
    body = generated.json()
    assert body["status"] == "online"
    assert body["service"] == mercurio_main.SERVICE_NAME
    assert body["port"] == mercurio_main.SERVICE_PORT
    assert isinstance(body["timestamp"], str) and len(body["timestamp"]) > 0
    assert re.match(r"^[0-9a-f]{32}$", generated.headers.get("X-Correlation-ID", ""))
    assert re.match(r"^\d+\.\d{2}$", generated.headers.get("X-Process-Time-Ms", ""))

    custom_id = "chronos-mercurio-health-01"
    propagated = client.get("/", headers={"X-Correlation-ID": custom_id})
    assert propagated.status_code == 200
    assert propagated.headers.get("X-Correlation-ID") == custom_id
    assert re.match(r"^\d+\.\d{2}$", propagated.headers.get("X-Process-Time-Ms", ""))


def test_mercurio_bundle_normalization_origin_weights_dedup_and_correlation(monkeypatch):
    recorded_calls: List[str] = []
    recorded_headers: List[Dict[str, str]] = []

    def fake_handler(url: str, params: Dict[str, Any] | None) -> httpx.Response:
        if url == mercurio_main.HEIMDALL_CHECK_URL:
            return _ok_json_response(
                url,
                {
                    "status": "PROTECTED",
                    "shield_level": "ZERO_TRUST",
                    "client_ip": (params or {}).get("ip", "unknown"),
                },
            )
        if url == mercurio_main.TAS_TRENDS_URL:
            return _ok_json_response(
                url,
                {
                    "trends": [
                        {
                            "id": "tas_ia",
                            "hashtag": "IA",
                            "topic": "Inteligência Artificial",
                            "category": "Tecnologia",
                            "engagement": 500,
                            "related_posts_count": 40,
                            "related_news_count": 5,
                        }
                    ]
                },
            )
        if url == mercurio_main.IRIS_SCAN_URL:
            return _ok_json_response(
                url,
                {
                    "google_trends": [
                        {
                            "id": "iris_dup_ia",
                            "hashtag": "#IA",
                            "topic": "Inteligência Artificial",
                            "source": "HackerNews",
                            "link": "https://news.ycombinator.com/item?id=1",
                            "momentum": 9.9,
                        },
                        {
                            "id": "iris_rss_1",
                            "hashtag": "#EconomiaGlobal",
                            "topic": "Economia Global",
                            "source": "G1 RSS",
                            "link": "https://g1.globo.com/rss/g1/economia",
                            "momentum": 5.0,
                        },
                        {
                            "id": "iris_api_1",
                            "hashtag": "#OpenSourceLLM",
                            "topic": "Open Source LLM",
                            "source": "HackerNews",
                            "link": "https://news.ycombinator.com/item?id=2",
                            "momentum": 8.0,
                        },
                    ],
                    "news": [
                        {
                            "source": "HackerNews",
                            "title": "API News Story",
                            "link": "https://news.ycombinator.com/item?id=2",
                            "published": "2026-12-12T00:00:00Z",
                        },
                        {
                            "source": "G1 RSS",
                            "title": "RSS Feed Story",
                            "link": "https://g1.globo.com/rss/g1/economia",
                            "published": "2026-12-12T00:00:00Z",
                        },
                    ],
                },
            )
        raise AssertionError(f"Unexpected upstream URL: {url}")

    monkeypatch.setattr(
        mercurio_main.httpx,
        "AsyncClient",
        _build_fake_async_client(fake_handler, recorded_calls, recorded_headers),
    )

    correlation_id = "chronos-mercurio-bundle-42"
    response = client.get(
        "/api/v1/mercurio/bundle",
        headers={"X-Correlation-ID": correlation_id},
    )

    assert response.status_code == 200
    assert response.headers.get("X-Correlation-ID") == correlation_id
    assert re.match(r"^\d+\.\d{2}$", response.headers.get("X-Process-Time-Ms", ""))
    assert recorded_headers and recorded_headers[0].get(mercurio_main.CORRELATION_HEADER) == correlation_id

    data = response.json()
    assert data["security"]["shield_level"] == "ZERO_TRUST"
    assert data["metadata"]["source"] == "LYV_NETWORK"
    assert data["metadata"]["sources"] == ["LYV_NETWORK", "EXTERNAL_FEEDS"]
    assert data["metadata"]["cache_hit"] is False
    assert data["metadata"]["weight_policy"] == {
        "LYV_NETWORK": mercurio_main.MERCURIO_WEIGHT_LYV,
        "RSS": mercurio_main.MERCURIO_WEIGHT_RSS,
        "API_NEWS": mercurio_main.MERCURIO_WEIGHT_API,
    }

    trends = data["trends"]
    assert len(trends) == 3
    assert [t["origin"] for t in trends] == ["LYV_NETWORK", "RSS", "API_NEWS"]
    assert [t["weight"] for t in trends] == [
        mercurio_main.MERCURIO_WEIGHT_LYV,
        mercurio_main.MERCURIO_WEIGHT_RSS,
        mercurio_main.MERCURIO_WEIGHT_API,
    ]
    assert trends[0]["hashtag"] == "#IA"
    assert trends[0]["id"] == "tas_ia"

    news = data["news"]
    assert len(news) == 2
    assert [n["origin"] for n in news] == ["RSS", "API_NEWS"]
    assert news[0]["weight"] > news[1]["weight"]


def test_mercurio_bundle_cache_ttl_hit_and_expiration(monkeypatch):
    recorded_calls: List[str] = []
    recorded_headers: List[Dict[str, str]] = []

    def fake_handler(url: str, params: Dict[str, Any] | None) -> httpx.Response:
        if url == mercurio_main.HEIMDALL_CHECK_URL:
            return _ok_json_response(url, {"status": "PROTECTED", "shield_level": "OPTIMAL"})
        if url == mercurio_main.TAS_TRENDS_URL:
            return _ok_json_response(url, {"trends": [{"id": "t1", "hashtag": "#Lyv", "topic": "Lyv"}]})
        if url == mercurio_main.IRIS_SCAN_URL:
            return _ok_json_response(url, {"google_trends": [], "news": []})
        raise AssertionError(f"Unexpected upstream URL: {url}")

    monkeypatch.setattr(
        mercurio_main.httpx,
        "AsyncClient",
        _build_fake_async_client(fake_handler, recorded_calls, recorded_headers),
    )

    first = client.get("/api/v1/mercurio/bundle")
    assert first.status_code == 200
    assert first.json()["metadata"]["cache_hit"] is False
    assert len(recorded_calls) == 3

    second = client.get("/api/v1/mercurio/bundle")
    assert second.status_code == 200
    assert second.json()["metadata"]["cache_hit"] is True
    assert len(recorded_calls) == 3

    mercurio_main.BUNDLE_CACHE["expires_at"] = time.time() - 1.0

    third = client.get("/api/v1/mercurio/bundle")
    assert third.status_code == 200
    assert third.json()["metadata"]["cache_hit"] is False
    assert len(recorded_calls) == 6


def test_mercurio_bundle_resilient_fallback_when_upstreams_fail(monkeypatch):
    recorded_calls: List[str] = []
    recorded_headers: List[Dict[str, str]] = []

    def failing_handler(url: str, params: Dict[str, Any] | None) -> httpx.Response:
        raise httpx.ConnectError("upstream unreachable", request=httpx.Request("GET", url))

    monkeypatch.setattr(
        mercurio_main.httpx,
        "AsyncClient",
        _build_fake_async_client(failing_handler, recorded_calls, recorded_headers),
    )

    response = client.get("/api/v1/mercurio/bundle")

    assert response.status_code == 200
    data = response.json()
    assert data["metadata"]["source"] == "FALLBACK"
    assert data["metadata"]["sources"] == ["FALLBACK"]
    assert data["trends"][0]["id"] == "fallback_1"
    assert data["trends"][0]["origin"] == "SYSTEM"
    assert data["trends"][0]["weight"] == 0
    assert data["news"][0]["origin"] == "SYSTEM"
    assert data["security"]["status"] == "PROTECTED"
    assert data["security"]["shield_level"] == "OPTIMAL"


def test_mercurio_bundle_circuit_breaker_opens_and_skips_failing_sources(monkeypatch):
    recorded_calls: List[str] = []
    recorded_headers: List[Dict[str, str]] = []

    def degraded_handler(url: str, params: Dict[str, Any] | None) -> httpx.Response:
        if url == mercurio_main.HEIMDALL_CHECK_URL:
            return _ok_json_response(url, {"status": "PROTECTED", "shield_level": "OPTIMAL"})
        if url == mercurio_main.TAS_TRENDS_URL:
            return _ok_json_response(url, {"detail": "unavailable"}, status_code=503)
        if url == mercurio_main.IRIS_SCAN_URL:
            raise httpx.TimeoutException("iris timeout", request=httpx.Request("GET", url))
        raise AssertionError(f"Unexpected upstream URL: {url}")

    monkeypatch.setattr(
        mercurio_main.httpx,
        "AsyncClient",
        _build_fake_async_client(degraded_handler, recorded_calls, recorded_headers),
    )

    for _ in range(mercurio_main.MERCURIO_CIRCUIT_FAILURE_LIMIT):
        mercurio_main.BUNDLE_CACHE["payload"] = None
        mercurio_main.BUNDLE_CACHE["expires_at"] = 0.0
        res = client.get("/api/v1/mercurio/bundle")
        assert res.status_code == 200
        assert res.json()["metadata"]["source"] == "FALLBACK"

    assert mercurio_main._is_circuit_open("tas") is True
    assert mercurio_main._is_circuit_open("iris") is True

    recorded_calls.clear()
    mercurio_main.BUNDLE_CACHE["payload"] = None
    mercurio_main.BUNDLE_CACHE["expires_at"] = 0.0

    cooldown_res = client.get("/api/v1/mercurio/bundle")
    assert cooldown_res.status_code == 200
    assert cooldown_res.json()["metadata"]["source"] == "FALLBACK"
    assert mercurio_main.TAS_TRENDS_URL not in recorded_calls
    assert mercurio_main.IRIS_SCAN_URL not in recorded_calls
    assert mercurio_main.HEIMDALL_CHECK_URL in recorded_calls


def test_mercurio_cors_allows_configured_origin_and_blocks_untrusted():
    allowed = client.get("/", headers={"Origin": "http://localhost:8080"})
    assert allowed.status_code == 200
    assert allowed.headers.get("access-control-allow-origin") == "http://localhost:8080"
    assert allowed.headers.get("access-control-allow-credentials") == "true"

    blocked = client.get("/", headers={"Origin": "https://untrusted.example.com"})
    assert blocked.status_code == 200
    assert "access-control-allow-origin" not in blocked.headers
