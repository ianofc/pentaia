from __future__ import annotations

import re
import sys
from unittest.mock import patch

from fastapi.testclient import TestClient

import iris.core.sattr_logic as sattr_logic

if "iris.main" not in sys.modules:
    with patch.object(sattr_logic, "TrendReq", None):
        import iris.main as iris_main
else:
    import iris.main as iris_main


client = TestClient(iris_main.app)


def test_iris_health_check_contract():
    response = client.get("/")

    assert response.status_code == 200
    body = response.json()
    assert body["node_id"] == "IRIS-OMEGA-UNIT-01"
    assert body["service"] == "IRIS"
    assert body["status"] == "OPERATIONAL"
    assert body["mode"] == "REALTIME_SPECTRAL_SCAN"
    assert body["engine_ready"] is True
    assert body["heimdall_active"] is True
    assert isinstance(body["timestamp"], str) and len(body["timestamp"]) > 0


def test_iris_scan_full_returns_mocked_payload_and_engine_header(monkeypatch):
    mock_scan_payload = {
        "status": "synchronized",
        "engine": "IRIS-OMEGA-GEMINI-2.2",
        "engine_version": "2.2-atena",
        "timestamp": "2026-12-12T00:00:00",
        "stats": {
            "raw_captured": 2,
            "neural_resonance": False,
        },
        "google_trends": [
            {
                "id": "abc1234567",
                "hashtag": "#InteligenciaArtificialBrasilAgora",
                "topic": "Inteligência Artificial no Brasil",
                "category": "Tecnologia",
                "context": "Monitoramento de pulso ativo via SATTR padrão.",
                "related_posts_count": 42,
                "related_news_count": 2,
                "link": "https://example.com/ia",
                "momentum": 8.5,
                "confidence": "High",
            }
        ],
        "news": [
            {
                "source": "G1",
                "title": "Avanço em IA no Brasil",
                "link": "https://g1.globo.com/rss/g1/ia",
                "published": "2026-12-12T00:00:00Z",
            }
        ],
    }

    calls = {"count": 0}

    def fake_perform_scan():
        calls["count"] += 1
        return mock_scan_payload

    monkeypatch.setattr(iris_main.sattr_engine, "perform_scan", fake_perform_scan)

    response = client.get("/scan/full")

    assert response.status_code == 200
    assert calls["count"] == 1
    assert response.headers.get("X-PentaIA-Engine") == "2.2-atena"
    assert response.json() == mock_scan_payload


def test_iris_scan_full_returns_500_on_engine_error(monkeypatch):
    def failing_scan():
        raise RuntimeError("offline sensor failure")

    monkeypatch.setattr(iris_main.sattr_engine, "perform_scan", failing_scan)

    response = client.get(
        "/scan/full",
        headers={"X-Correlation-ID": "chronos-iris-err-500"},
    )

    assert response.status_code == 500
    detail = response.json()["detail"]
    assert detail["error"] == "Neural Vision Disruption"
    assert response.headers.get("X-Correlation-ID") == "chronos-iris-err-500"
    assert re.match(r"^\d+\.\d{2}$", response.headers.get("X-Process-Time-Ms", ""))


def test_iris_chronos_headers_generated_and_propagated():
    generated_resp = client.get("/")
    assert generated_resp.status_code == 200
    generated_id = generated_resp.headers.get("X-Correlation-ID", "")
    assert re.match(r"^[0-9a-f]{32}$", generated_id)
    assert re.match(r"^\d+\.\d{2}$", generated_resp.headers.get("X-Process-Time-Ms", ""))

    custom_id = "chronos-iris-trace-001"
    propagated_resp = client.get("/", headers={"X-Correlation-ID": custom_id})
    assert propagated_resp.status_code == 200
    assert propagated_resp.headers.get("X-Correlation-ID") == custom_id
    assert re.match(r"^\d+\.\d{2}$", propagated_resp.headers.get("X-Process-Time-Ms", ""))


def test_iris_cors_allows_configured_origin_and_blocks_untrusted_or_wildcard(monkeypatch):
    allowed = client.get("/", headers={"Origin": "http://localhost:8080"})
    assert allowed.status_code == 200
    assert allowed.headers.get("access-control-allow-origin") == "http://localhost:8080"
    assert allowed.headers.get("access-control-allow-credentials") == "true"

    blocked = client.get("/", headers={"Origin": "https://untrusted.example.com"})
    assert blocked.status_code == 200
    assert "access-control-allow-origin" not in blocked.headers

    monkeypatch.setenv("IRIS_CORS_ALLOW_ORIGINS", "*, https://trusted.lyv.local")
    parsed = iris_main._parse_cors_origins("IRIS_CORS_ALLOW_ORIGINS")
    assert "*" not in parsed
    assert parsed == ["https://trusted.lyv.local"]
