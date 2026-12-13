"""Testes determinísticos ATENA para o agente APOLO (Visão Computacional & Inspeção de Mídia)."""

from __future__ import annotations

import hashlib
import struct
from pathlib import Path

import pytest
from pydantic import ValidationError

from mercurio.bus import MercurioEventBus, PantheonEvent
from pantheon_agents.apolo import (
    APOLO_MEDIA_TOPIC,
    APOLO_SOURCE,
    ApoloAgentProtocol,
    ApoloVisionAgent,
    MediaInspectionReport,
)


def _make_png(width: int, height: int, bit_depth: int = 8, color_type: int = 2) -> bytes:
    ihdr_data = struct.pack(">IIBBBBB", width, height, bit_depth, color_type, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + ihdr_data + b"\x00\x00\x00\x00"


def _make_jpeg(width: int, height: int, sof_marker: int = 0xC0) -> bytes:
    app0 = b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    sof_body = struct.pack(">BHHB", 8, height, width, 3) + b"\x01\x11\x00\x02\x11\x01\x03\x11\x01"
    sof = bytes([0xFF, sof_marker]) + struct.pack(">H", len(sof_body) + 2) + sof_body
    return b"\xff\xd8" + app0 + sof + b"\xff\xd9"


def _make_gif(width: int, height: int, version: bytes = b"GIF89a") -> bytes:
    return version + struct.pack("<HH", width, height) + b"\x00\x00\x00"


def _make_bmp(width: int, height: int, *, core: bool = False) -> bytes:
    if core:
        dib = struct.pack("<IHHHH", 12, width, height, 1, 24)
    else:
        dib = struct.pack("<IiiHHIIiiII", 40, width, height, 1, 24, 0, 0, 2835, 2835, 0, 0)
    file_hdr = b"BM" + struct.pack("<IHHI", 14 + len(dib), 0, 0, 14 + len(dib))
    return file_hdr + dib


def _make_webp_vp8(width: int, height: int) -> bytes:
    chunk = b"\x00\x00\x00" + b"\x9d\x01\x2a" + struct.pack("<HH", width, height)
    return b"RIFF" + struct.pack("<I", 4 + 8 + len(chunk)) + b"WEBP" + b"VP8 " + struct.pack("<I", len(chunk)) + chunk


def _make_webp_vp8l(width: int, height: int) -> bytes:
    bits = ((width - 1) & 0x3FFF) | (((height - 1) & 0x3FFF) << 14)
    chunk = b"\x2f" + struct.pack("<I", bits)
    return b"RIFF" + struct.pack("<I", 4 + 8 + len(chunk)) + b"WEBP" + b"VP8L" + struct.pack("<I", len(chunk)) + chunk


def _make_webp_vp8x(width: int, height: int) -> bytes:
    chunk = b"\x00\x00\x00\x00" + (width - 1).to_bytes(3, "little") + (height - 1).to_bytes(3, "little")
    return b"RIFF" + struct.pack("<I", 4 + 8 + len(chunk)) + b"WEBP" + b"VP8X" + struct.pack("<I", len(chunk)) + chunk


def test_protocol_conformance_and_strict_pydantic_model() -> None:
    agent = ApoloVisionAgent()
    assert isinstance(agent, ApoloAgentProtocol)

    with pytest.raises(ValidationError):
        MediaInspectionReport(
            format="png",
            mime_type="image/png",
            byte_size=33,
            width=10,
            height=10,
            sha256="a" * 64,
            safe=True,
            unexpected_field="boom",  # type: ignore[call-arg]
        )

    with pytest.raises(ValueError):
        ApoloVisionAgent(max_bytes=0)
    with pytest.raises(ValueError):
        ApoloVisionAgent(max_history=True)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        agent.register_ocr_backend("not_callable")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        agent.register_vlm_backend(123)  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_offline_binary_headers_all_raster_formats() -> None:
    agent = ApoloVisionAgent()
    cases = [
        ("photo.png", _make_png(640, 480), "png", "image/png", 640, 480),
        ("baseline.jpg", _make_jpeg(800, 600, 0xC0), "jpeg", "image/jpeg", 800, 600),
        ("progressive.jpeg", _make_jpeg(1024, 768, 0xC2), "jpeg", "image/jpeg", 1024, 768),
        ("anim.gif", _make_gif(320, 240), "gif", "image/gif", 320, 240),
        ("topdown.bmp", _make_bmp(128, -64), "bmp", "image/bmp", 128, 64),
        ("core.bmp", _make_bmp(32, 16, core=True), "bmp", "image/bmp", 32, 16),
        ("lossy.webp", _make_webp_vp8(400, 300), "webp", "image/webp", 400, 300),
        ("lossless.webp", _make_webp_vp8l(512, 256), "webp", "image/webp", 512, 256),
        ("extended.webp", _make_webp_vp8x(1920, 1080), "webp", "image/webp", 1920, 1080),
    ]

    for fname, raw, expected_fmt, expected_mime, exp_w, exp_h in cases:
        report = await agent.inspect_bytes(raw, filename=fname)
        assert report.format == expected_fmt
        assert report.mime_type == expected_mime
        assert report.width == exp_w
        assert report.height == exp_h
        assert report.byte_size == len(raw)
        assert report.sha256 == hashlib.sha256(raw).hexdigest()
        assert report.safe is True
        assert report.security_flags == []


@pytest.mark.asyncio
async def test_svg_safe_parsing_and_anti_xss_xxe_shields() -> None:
    agent = ApoloVisionAgent()

    safe_svg = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100"><rect width="200" height="100"/></svg>'
    ok = await agent.inspect_bytes(safe_svg, filename="logo.svg")
    assert ok.format == "svg"
    assert ok.mime_type == "image/svg+xml"
    assert ok.width == 200 and ok.height == 100
    assert ok.safe is True
    assert ok.metadata["xml_parsed"] is True

    attack_cases = [
        (b'<svg><script>alert(1)</script></svg>', "svg_xss_script"),
        (b'<svg onload="alert(1)"><circle r="5"/></svg>', "svg_xss_event_handler"),
        (b'<svg><image onerror="steal()" href="x"/></svg>', "svg_xss_event_handler"),
        (b'<svg><a href="javascript:alert(1)"><text>x</text></a></svg>', "svg_xss_javascript_uri"),
        (b'<svg><foreignObject><body>hi</body></foreignObject></svg>', "svg_xss_foreign_object"),
        (
            b'<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><svg>&xxe;</svg>',
            "svg_xxe_entity",
        ),
    ]

    for payload, expected_flag in attack_cases:
        res = await agent.inspect_bytes(payload, filename="vector.svg")
        assert res.format == "svg"
        assert res.safe is False
        assert expected_flag in res.security_flags


@pytest.mark.asyncio
async def test_rejects_empty_oversized_unknown_and_spoofed_media() -> None:
    agent = ApoloVisionAgent(max_bytes=128)

    with pytest.raises(ValueError, match="vazio"):
        await agent.inspect_bytes(b"")

    with pytest.raises(ValueError, match="limite"):
        await agent.inspect_bytes(b"\x00" * 129)

    unknown = await agent.inspect_bytes(b"NOT_AN_IMAGE_BINARY_STREAM")
    assert unknown.format == "unknown"
    assert unknown.mime_type == "application/octet-stream"
    assert unknown.safe is False
    assert "unknown_media_format" in unknown.security_flags

    spoofed = await agent.inspect_bytes(_make_png(16, 16), filename="disguised.jpg")
    assert spoofed.format == "png"
    assert spoofed.safe is False
    assert "extension_mismatch" in spoofed.security_flags

    truncated_png = await agent.inspect_bytes(b"\x89PNG\r\n\x1a\n\x00\x00")
    assert truncated_png.format == "png"
    assert truncated_png.safe is False
    assert "malformed_png_ihdr" in truncated_png.security_flags


@pytest.mark.asyncio
async def test_pluggable_ocr_and_vlm_backends_with_heimdall_sanitization() -> None:
    agent = ApoloVisionAgent()
    png_bytes = _make_png(120, 80)

    ocr_calls = 0

    async def ocr_pii(data: bytes, fmt: str) -> str:
        nonlocal ocr_calls
        ocr_calls += 1
        return f"Cliente CPF 123.456.789-00 email ana@pantheon.io formato={fmt} bytes={len(data)}"

    def vlm_pii(_data: bytes) -> list[str]:
        return ["documento", "contato@pantheon.io", "documento"]

    agent.register_ocr_backend(ocr_pii)
    agent.register_vlm_backend(vlm_pii)

    # run_ocr=False não chama OCR, mas VLM sanitiza PII e deduplica
    no_ocr = await agent.inspect_bytes(png_bytes, run_ocr=False)
    assert ocr_calls == 0
    assert no_ocr.extracted_text is None
    assert no_ocr.labels == ["documento", "[REDACTED_EMAIL]"]
    assert no_ocr.safe is True

    # run_ocr=True redige PII no texto OCR mantendo safe=True
    with_ocr = await agent.inspect_bytes(png_bytes, run_ocr=True)
    assert ocr_calls == 1
    assert with_ocr.extracted_text is not None
    assert "123.456.789-00" not in with_ocr.extracted_text
    assert "ana@pantheon.io" not in with_ocr.extracted_text
    assert "[REDACTED_CPF]" in with_ocr.extracted_text
    assert "[REDACTED_EMAIL]" in with_ocr.extracted_text
    assert with_ocr.safe is True

    # Backends retornando SQLi e XSS são bloqueados e sinalizados
    agent.register_ocr_backend(lambda _b: "'; DROP TABLE users; --")
    agent.register_vlm_backend(lambda _b: ["banner", "<script>alert(1)</script>"])
    blocked = await agent.inspect_bytes(png_bytes, run_ocr=True)
    assert blocked.extracted_text is None
    assert blocked.labels == ["banner"]
    assert blocked.safe is False
    assert "ocr_threat_blocked" in blocked.security_flags
    assert "vlm_label_threat_blocked" in blocked.security_flags


@pytest.mark.asyncio
async def test_inspect_file_and_anti_path_traversal(tmp_path: Path) -> None:
    agent = ApoloVisionAgent(max_bytes=512)
    allowed_dir = tmp_path / "uploads"
    allowed_dir.mkdir()
    valid_file = allowed_dir / "card.png"
    valid_file.write_bytes(_make_png(250, 125))

    outside_file = tmp_path / "secret.png"
    outside_file.write_bytes(_make_png(10, 10))

    ok = await agent.inspect_file(valid_file, allowed_root=allowed_dir)
    assert ok.format == "png"
    assert ok.width == 250 and ok.height == 125
    assert ok.safe is True

    # Tentativa de path traversal via '..' e caminho fora do allowed_root
    with pytest.raises(ValueError, match="Path traversal"):
        await agent.inspect_file(allowed_dir / ".." / "secret.png", allowed_root=allowed_dir)

    with pytest.raises(ValueError, match="Path traversal"):
        await agent.inspect_file(outside_file, allowed_root=allowed_dir)

    # Arquivo vazio e arquivo acima de max_bytes rejeitados antes da leitura completa
    empty_file = allowed_dir / "empty.png"
    empty_file.write_bytes(b"")
    with pytest.raises(ValueError, match="vazio"):
        await agent.inspect_file(empty_file, allowed_root=allowed_dir)

    big_file = allowed_dir / "big.png"
    big_file.write_bytes(_make_png(10, 10) + b"\x00" * 600)
    with pytest.raises(ValueError, match="limite"):
        await agent.inspect_file(big_file, allowed_root=allowed_dir)


@pytest.mark.asyncio
async def test_mercurio_event_bus_and_defensive_history_copies() -> None:
    bus = MercurioEventBus()
    agent = ApoloVisionAgent()
    captured: list[PantheonEvent] = []
    bus.subscribe(APOLO_MEDIA_TOPIC, lambda ev: captured.append(ev))

    safe_rep = await agent.inspect_bytes(
        _make_png(64, 64),
        filename="icon.png",
        project_id="hemera-os",
        correlation_id="corr-apolo-001",
        bus=bus,
    )
    unsafe_rep = await agent.inspect_bytes(
        b'<svg onload="evil()"><rect width="10" height="10"/></svg>',
        filename="xss.svg",
        project_id="hemera-os",
        correlation_id="corr-apolo-002",
        bus=bus,
    )

    assert safe_rep.event_published is True
    assert unsafe_rep.event_published is True
    assert len(captured) == 2

    ev_safe, ev_unsafe = captured
    assert ev_safe.source == APOLO_SOURCE
    assert ev_safe.topic == APOLO_MEDIA_TOPIC
    assert ev_safe.priority == "normal"
    assert ev_safe.security.heimdall_verified is True
    assert ev_safe.payload["safe"] is True

    assert ev_unsafe.source == APOLO_SOURCE
    assert ev_unsafe.topic == APOLO_MEDIA_TOPIC
    assert ev_unsafe.priority == "high"
    assert ev_unsafe.payload["safe"] is False
    assert "svg_xss_event_handler" in ev_unsafe.payload["security_flags"]

    # Cópias defensivas no histórico
    recent = agent.recent_inspections(limit=10)
    assert len(recent) == 2
    recent[0].labels.append("mutated")
    recent[1].security_flags.clear()
    fresh = agent.recent_inspections(limit=10)
    assert fresh[0].labels == []
    assert "svg_xss_event_handler" in fresh[1].security_flags
    assert agent.recent_inspections(limit=0) == []
