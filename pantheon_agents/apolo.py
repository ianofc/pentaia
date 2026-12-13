"""APOLO — Visão Computacional & Inspeção de Mídia Zero-Trust do Pantheon IO.

Arquétipo: Visão Espectral (Superman Visão / Ciclope / Mancha Solar / Fogo) —
inspeção binária 100% offline via magic bytes e headers reais, blindagem
anti-XSS/XXE em SVG, trava anti path-traversal e integração com backends
plugáveis de OCR/VLM sanitizados pelo Heimdall e publicados no `MercurioEventBus`.
"""

from __future__ import annotations

import asyncio
import hashlib
import html
import inspect
import math
import re
import struct
import xml.etree.ElementTree as ET
from collections import deque
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import Any, Literal, Protocol, runtime_checkable
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, StrictInt

from heimdall.sanitizer import HeimdallSanitizer
from mercurio.bus import EventPriority, MercurioEventBus, PantheonEvent

APOLO_SOURCE = "apolo"
APOLO_MEDIA_TOPIC = "apolo.media.inspected"
DEFAULT_PROJECT_ID = "pantheon-io"
DEFAULT_MAX_BYTES = 10 * 1024 * 1024
DEFAULT_MAX_HISTORY = 100
DEFAULT_MAX_PIXELS = 100_000_000

MediaFormat = Literal["png", "jpeg", "gif", "bmp", "webp", "svg", "unknown"]
OcrBackend = Callable[..., str | None | Awaitable[str | None]]
VlmBackend = Callable[..., Sequence[str] | Awaitable[Sequence[str]]]
_ParseOutcome = tuple[int | None, int | None, dict[str, Any], list[str]]

_MIME_BY_FORMAT: dict[MediaFormat, str] = {
    "png": "image/png",
    "jpeg": "image/jpeg",
    "gif": "image/gif",
    "bmp": "image/bmp",
    "webp": "image/webp",
    "svg": "image/svg+xml",
    "unknown": "application/octet-stream",
}
_EXT_TO_FORMAT: dict[str, MediaFormat] = {
    ".png": "png", ".jpg": "jpeg", ".jpeg": "jpeg",
    ".gif": "gif", ".bmp": "bmp", ".webp": "webp", ".svg": "svg",
}
_FORBIDDEN_MARKUP_EXTS = frozenset({".html", ".htm", ".xhtml", ".xml", ".js", ".mjs", ".svgz"})
_POLYGLOT_RASTER_RE = re.compile(rb"(?i)<\s*(?:script|svg)\b")
_JPEG_SOF_MARKERS = frozenset({0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF})
_SVG_DANGEROUS_TAGS = frozenset({
    "script", "foreignobject", "animate", "set", "animatemotion",
    "animatetransform", "iframe", "object", "embed", "handler",
})
_SVG_EXTERNAL_REF_TAGS = frozenset({"use", "image", "feimage"})
_SVG_SECURITY_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("svg_xxe_entity", re.compile(r"(?i)<!\s*ENTITY\b")),
    ("svg_xxe_doctype", re.compile(r"(?i)<!\s*DOCTYPE\b")),
    ("svg_xss_xml_stylesheet", re.compile(r"(?i)<\?\s*(?:xml-stylesheet|import)\b")),
    ("svg_xss_script", re.compile(r"(?i)<\s*script\b")),
    ("svg_xss_event_handler", re.compile(r"(?i)<\s*[a-zA-Z0-9:_-]+(?:\s+[^<>]{0,512})?\s+on[a-z]+\s*=")),
    ("svg_xss_javascript_uri", re.compile(r"(?i)(?:javascript|vbscript)\s*:")),
    ("svg_xss_foreign_object", re.compile(r"(?i)<\s*foreignobject\b")),
)
_TEXT_XSS_RE = re.compile(
    r"(?i)(?:<\s*(?:script|iframe|object|embed|foreignobject)\b|<\s*[a-zA-Z0-9:_-]+(?:\s+[^<>]{0,512})?\s+on[a-z]+\s*=|(?:javascript|vbscript)\s*:|data\s*:\s*(?:text/html|image/svg\+xml))"
)
_NUMERIC_DIM_RE = re.compile(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*(?:px|pt|pc|mm|cm|in|em|rem)?\s*\Z", re.I)
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_WHITESPACE_AND_CTRL_RE = re.compile(r"[\x00-\x20\x7f-\x9f]+")
_MAX_SVG_DIM = 1_000_000_000


def _is_strict_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _add_flag(flags: list[str], flag: str) -> None:
    if flag not in flags:
        flags.append(flag)


def _parse_svg_dim(raw: str | None) -> int | None:
    if not raw or "%" in raw:
        return None
    match = _NUMERIC_DIM_RE.match(raw)
    if not match:
        return None
    num_str = match.group(1)
    if len(num_str.split(".", 1)[0]) > 12:
        return _MAX_SVG_DIM
    parsed = float(num_str)
    if not math.isfinite(parsed) or parsed > _MAX_SVG_DIM:
        return _MAX_SVG_DIM
    val = int(round(parsed))
    return val if val > 0 else None


def _parse_png(data: bytes) -> _ParseOutcome:
    if len(data) < 24 or data[12:16] != b"IHDR":
        return None, None, {}, ["malformed_png_ihdr"]
    ihdr_len = struct.unpack(">I", data[8:12])[0]
    width, height = struct.unpack(">II", data[16:24])
    if ihdr_len != 13 or width <= 0 or height <= 0:
        return None, None, {}, ["malformed_png_ihdr"]
    meta: dict[str, Any] = {"bit_depth": data[24], "color_type": data[25]} if len(data) >= 26 else {}
    return width, height, meta, []


def _parse_jpeg(data: bytes) -> _ParseOutcome:
    pos, length = 2, len(data)
    while pos < length and data[pos] == 0xFF:
        while pos < length and data[pos] == 0xFF:
            pos += 1
        if pos >= length:
            break
        marker = data[pos]
        pos += 1
        if marker in (0xD9, 0xDA):
            break
        if marker in (0x01, 0xD8) or 0xD0 <= marker <= 0xD7:
            continue
        if pos + 2 > length:
            break
        seg_len = struct.unpack(">H", data[pos : pos + 2])[0]
        if seg_len < 2 or pos + seg_len > length:
            break
        if marker in _JPEG_SOF_MARKERS:
            if seg_len < 7:
                break
            height, width = struct.unpack(">HH", data[pos + 3 : pos + 7])
            if width > 0 and height > 0:
                return width, height, {"sof_marker": f"0x{marker:02x}", "precision": data[pos + 2]}, []
            break
        pos += seg_len
    return None, None, {}, ["malformed_jpeg_sof"]


def _parse_gif(data: bytes) -> _ParseOutcome:
    meta: dict[str, Any] = {"version": data[:6].decode("ascii", errors="ignore")}
    if len(data) < 10:
        return None, None, meta, ["malformed_gif_header"]
    width, height = struct.unpack("<HH", data[6:10])
    if width <= 0 or height <= 0:
        return None, None, meta, ["malformed_gif_header"]
    return width, height, meta, []


def _parse_bmp(data: bytes) -> _ParseOutcome:
    if len(data) < 22:
        return None, None, {}, ["malformed_bmp_dib"]
    dib_size = struct.unpack("<I", data[14:18])[0]
    meta: dict[str, Any] = {"dib_header_size": dib_size}
    if dib_size == 12:
        width, height = struct.unpack("<HH", data[18:22])
    elif dib_size >= 40 and len(data) >= 26:
        raw_w, raw_h = struct.unpack("<ii", data[18:26])
        width, height = raw_w, abs(raw_h)
        meta["top_down"] = raw_h < 0
    else:
        return None, None, meta, ["malformed_bmp_dib"]
    if width <= 0 or height <= 0:
        return None, None, meta, ["malformed_bmp_dib"]
    return width, height, meta, []


def _parse_webp(data: bytes) -> _ParseOutcome:
    if len(data) < 16:
        return None, None, {}, ["malformed_webp_chunk"]
    chunk = data[12:16]
    meta: dict[str, Any] = {"webp_chunk": chunk.decode("ascii", errors="ignore").strip()}
    if chunk == b"VP8 " and len(data) >= 30 and data[23:26] == b"\x9d\x01\x2a":
        raw_w, raw_h = struct.unpack("<HH", data[26:30])
        width, height = raw_w & 0x3FFF, raw_h & 0x3FFF
    elif chunk == b"VP8L" and len(data) >= 25 and data[20] == 0x2F:
        bits = struct.unpack("<I", data[21:25])[0]
        width, height = (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    elif chunk == b"VP8X" and len(data) >= 30:
        width = int.from_bytes(data[24:27], "little") + 1
        height = int.from_bytes(data[27:30], "little") + 1
    else:
        return None, None, meta, ["malformed_webp_chunk"]
    if width <= 0 or height <= 0:
        return None, None, meta, ["malformed_webp_chunk"]
    return width, height, meta, []


def _looks_like_svg(data: bytes) -> str | None:
    try:
        stripped = data.decode("utf-8").lstrip("\ufeff \t\r\n")
    except UnicodeDecodeError:
        return None
    lowered = stripped.lower()
    if lowered.startswith("<svg") or (
        (lowered.startswith("<?xml") or lowered.startswith("<!doctype")) and "<svg" in lowered
    ):
        return stripped
    return None


def _parse_svg(text: str) -> _ParseOutcome:
    flags: list[str] = []
    for flag_name, pattern in _SVG_SECURITY_PATTERNS:
        if pattern.search(text):
            _add_flag(flags, flag_name)
    if "svg_xxe_entity" in flags or "svg_xxe_doctype" in flags:
        return None, None, {"xml_parsed": False}, flags
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        _add_flag(flags, "svg_malformed_xml")
        return None, None, {"xml_parsed": False}, flags
    if root.tag.rsplit("}", 1)[-1].lower() != "svg":
        _add_flag(flags, "svg_invalid_root")
        return None, None, {"xml_parsed": False}, flags

    element_count = 0
    for elem in root.iter():
        element_count += 1
        tag = elem.tag.rsplit("}", 1)[-1].lower()
        if tag == "script":
            _add_flag(flags, "svg_xss_script")
        elif tag == "foreignobject":
            _add_flag(flags, "svg_xss_foreign_object")
        elif tag in _SVG_DANGEROUS_TAGS:
            _add_flag(flags, "svg_xss_dangerous_tag")
        for attr_key, attr_val in elem.attrib.items():
            attr_name = attr_key.rsplit("}", 1)[-1].lower()
            if attr_name.startswith("on"):
                _add_flag(flags, "svg_xss_event_handler")
            normalized_val = _WHITESPACE_AND_CTRL_RE.sub("", attr_val).lower()
            if "javascript:" in normalized_val or "vbscript:" in normalized_val:
                _add_flag(flags, "svg_xss_javascript_uri")
            if normalized_val.startswith("data:"):
                _add_flag(flags, "svg_xss_data_uri")
            if tag in _SVG_EXTERNAL_REF_TAGS and attr_name == "href":
                if normalized_val.startswith(("http:", "https:", "//", "data:")):
                    _add_flag(flags, "svg_external_reference")

    width, height = _parse_svg_dim(root.attrib.get("width")), _parse_svg_dim(root.attrib.get("height"))
    if (width is None or height is None) and "viewBox" in root.attrib:
        parts = re.split(r"[\s,]+", root.attrib["viewBox"].strip())
        if len(parts) == 4:
            width = width or _parse_svg_dim(parts[2])
            height = height or _parse_svg_dim(parts[3])
    return width, height, {"xml_parsed": True, "element_count": element_count}, flags


class MediaInspectionReport(BaseModel):
    """Relatório estruturado de inspeção de mídia produzido pelo agente APOLO."""

    model_config = ConfigDict(extra="forbid")

    format: MediaFormat
    mime_type: str = Field(..., min_length=1)
    byte_size: StrictInt = Field(..., ge=0)
    width: StrictInt | None = Field(default=None, ge=1)
    height: StrictInt | None = Field(default=None, ge=1)
    sha256: str = Field(..., min_length=64, max_length=64)
    safe: bool
    security_flags: list[str] = Field(default_factory=list)
    extracted_text: str | None = None
    labels: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
    event_published: bool = False


@runtime_checkable
class ApoloAgentProtocol(Protocol):
    """Interface formal do agente APOLO (Visão Computacional & Inspeção de Mídia)."""

    def register_ocr_backend(self, fn: OcrBackend) -> None: ...
    def register_vlm_backend(self, fn: VlmBackend) -> None: ...

    async def inspect_bytes(
        self, data: bytes, *, filename: str = "media.bin", project_id: str = DEFAULT_PROJECT_ID,
        correlation_id: str | None = None, bus: MercurioEventBus | None = None, run_ocr: bool = False,
    ) -> MediaInspectionReport: ...

    async def inspect_file(
        self, path: str | Path, *, allowed_root: Path | None = None, project_id: str = DEFAULT_PROJECT_ID,
        correlation_id: str | None = None, bus: MercurioEventBus | None = None, run_ocr: bool = False,
    ) -> MediaInspectionReport: ...

    def recent_inspections(self, limit: int = 20) -> list[MediaInspectionReport]: ...


class ApoloVisionAgent:
    """Agente APOLO: inspeção binária offline, blindagem SVG/PII e backends OCR/VLM."""

    def __init__(
        self,
        *,
        sanitizer: HeimdallSanitizer | None = None,
        max_bytes: int = DEFAULT_MAX_BYTES,
        max_history: int = DEFAULT_MAX_HISTORY,
        max_pixels: int = DEFAULT_MAX_PIXELS,
    ) -> None:
        if not _is_strict_int(max_bytes) or max_bytes < 1:
            raise ValueError("`max_bytes` deve ser um inteiro >= 1.")
        if not _is_strict_int(max_history) or max_history < 1:
            raise ValueError("`max_history` deve ser um inteiro >= 1.")
        if not _is_strict_int(max_pixels) or max_pixels < 1:
            raise ValueError("`max_pixels` deve ser um inteiro >= 1.")

        self.sanitizer = sanitizer or HeimdallSanitizer()
        self.max_bytes = max_bytes
        self.max_pixels = max_pixels
        self._ocr_backend: OcrBackend | None = None
        self._vlm_backend: VlmBackend | None = None
        self._history: deque[MediaInspectionReport] = deque(maxlen=max_history)

    def register_ocr_backend(self, fn: OcrBackend) -> None:
        if not callable(fn):
            raise TypeError("`fn` de OCR deve ser chamável.")
        self._ocr_backend = fn

    def register_vlm_backend(self, fn: VlmBackend) -> None:
        if not callable(fn):
            raise TypeError("`fn` de VLM deve ser chamável.")
        self._vlm_backend = fn

    @staticmethod
    async def _invoke_backend(fn: Callable[..., Any], data: bytes, fmt: MediaFormat) -> Any:
        params = list(inspect.signature(fn).parameters.values())
        pos = [p for p in params if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)]
        has_var = any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in params)
        res = fn(data, fmt) if (has_var or len(pos) >= 2) else fn(data)
        return await res if inspect.isawaitable(res) else res

    def _detect_and_parse(self, data: bytes) -> tuple[MediaFormat, int | None, int | None, dict[str, Any], list[str]]:
        if data.startswith(b"\x89PNG\r\n\x1a\n"):
            return ("png", *_parse_png(data))
        if data.startswith(b"\xff\xd8\xff"):
            return ("jpeg", *_parse_jpeg(data))
        if data.startswith((b"GIF87a", b"GIF89a")):
            return ("gif", *_parse_gif(data))
        if data.startswith(b"BM"):
            return ("bmp", *_parse_bmp(data))
        if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            return ("webp", *_parse_webp(data))
        svg_text = _looks_like_svg(data)
        if svg_text is not None:
            return ("svg", *_parse_svg(svg_text))
        return "unknown", None, None, {}, ["unknown_media_format"]

    def _sanitize_text_field(self, text: str, field_name: str) -> tuple[str | None, list[str], bool]:
        unescaped = html.unescape(text)
        compact = _WHITESPACE_AND_CTRL_RE.sub("", unescaped).lower()
        if (
            _TEXT_XSS_RE.search(text)
            or _TEXT_XSS_RE.search(unescaped)
            or "javascript:" in compact
            or "vbscript:" in compact
            or "data:text/html" in compact
            or "data:image/svg+xml" in compact
            or self.sanitizer.detect_threats({field_name: text})
            or self.sanitizer.detect_threats({field_name: unescaped})
        ):
            return None, [], True
        cleaned, findings = self.sanitizer.sanitize_text(text)
        return cleaned, findings, False

    def _clean_identifier(self, raw: str, field_name: str) -> str:
        if not isinstance(raw, str):
            raise ValueError(f"`{field_name}` deve ser uma string não vazia.")
        cleaned = _CONTROL_CHAR_RE.sub("", raw).strip()
        if not cleaned:
            raise ValueError(f"`{field_name}` deve ser uma string não vazia.")
        if self.sanitizer.detect_threats({field_name: cleaned}):
            raise ValueError(f"`{field_name}` bloqueado pelo Heimdall por padrão de ameaça.")
        return self.sanitizer.sanitize_text(cleaned)[0]

    async def inspect_bytes(
        self,
        data: bytes,
        *,
        filename: str = "media.bin",
        project_id: str = DEFAULT_PROJECT_ID,
        correlation_id: str | None = None,
        bus: MercurioEventBus | None = None,
        run_ocr: bool = False,
    ) -> MediaInspectionReport:
        """Inspeciona bytes offline, sanitiza OCR/VLM e publica evento no Mercúrio."""
        if not isinstance(data, (bytes, bytearray)):
            raise TypeError("`data` deve ser `bytes` ou `bytearray`.")
        byte_size = len(data)
        if byte_size == 0:
            raise ValueError("Payload de mídia vazio não é permitido.")
        if byte_size > self.max_bytes:
            raise ValueError(f"Arquivo excede o limite de {self.max_bytes} bytes (recebido {byte_size}).")
        raw = bytes(data)

        clean_project = self._clean_identifier(project_id, "project_id")
        corr = (
            self._clean_identifier(correlation_id, "correlation_id")
            if correlation_id is not None
            else f"apolo-{uuid4().hex[:12]}"
        )
        if len(corr) < 8:
            corr = f"apolo-{corr}"
        if len(corr) < 8:
            corr = f"{corr}-{uuid4().hex[:6]}"

        raw_name = Path(_CONTROL_CHAR_RE.sub("", str(filename))).name or "media.bin"
        clean_name, name_pii, name_blocked = self._sanitize_text_field(raw_name, "filename")
        pre_flags: list[str] = []
        if name_blocked or not clean_name:
            safe_name = "media.bin"
            _add_flag(pre_flags, "filename_threat_blocked")
        else:
            safe_name = clean_name

        fmt, width, height, metadata, flags = self._detect_and_parse(raw)
        for pf in pre_flags:
            _add_flag(flags, pf)
        metadata["filename"] = safe_name
        if name_pii:
            metadata["filename_pii_redacted"] = sorted(name_pii)
        sha256 = hashlib.sha256(raw).hexdigest()

        suffix = Path(raw_name).suffix.lower()
        expected_fmt = _EXT_TO_FORMAT.get(suffix)
        if (expected_fmt is not None and fmt != "unknown" and expected_fmt != fmt) or (
            suffix in _FORBIDDEN_MARKUP_EXTS and fmt != "unknown"
        ):
            _add_flag(flags, "extension_mismatch")
        if fmt not in ("svg", "unknown") and _POLYGLOT_RASTER_RE.search(raw):
            _add_flag(flags, "polyglot_payload_detected")
        if width is not None and height is not None and width * height > self.max_pixels:
            _add_flag(flags, "excessive_resolution")

        extracted_text: str | None = None
        if run_ocr and self._ocr_backend is not None:
            raw_ocr = await self._invoke_backend(self._ocr_backend, raw, fmt)
            if isinstance(raw_ocr, str) and raw_ocr:
                clean_ocr, pii, blocked = self._sanitize_text_field(raw_ocr, "ocr_text")
                if blocked:
                    _add_flag(flags, "ocr_threat_blocked")
                else:
                    extracted_text = clean_ocr
                    if pii:
                        metadata["ocr_pii_redacted"] = sorted(pii)

        labels: list[str] = []
        if self._vlm_backend is not None:
            raw_labels = await self._invoke_backend(self._vlm_backend, raw, fmt)
            if isinstance(raw_labels, Sequence) and not isinstance(raw_labels, (str, bytes)):
                seen: set[str] = set()
                vlm_pii: set[str] = set()
                for item in raw_labels:
                    if not isinstance(item, str) or not item.strip():
                        continue
                    clean_lbl, pii, blocked = self._sanitize_text_field(item.strip(), "vlm_label")
                    if blocked:
                        _add_flag(flags, "vlm_label_threat_blocked")
                    elif clean_lbl and clean_lbl not in seen:
                        seen.add(clean_lbl)
                        labels.append(clean_lbl)
                        vlm_pii.update(pii)
                if vlm_pii:
                    metadata["vlm_pii_redacted"] = sorted(vlm_pii)

        safe = len(flags) == 0
        event_published = False
        if bus is not None:
            priority: EventPriority = "high" if not safe else "normal"
            event = PantheonEvent(
                correlation_id=corr, source=APOLO_SOURCE, topic=APOLO_MEDIA_TOPIC,
                priority=priority, project_id=clean_project,
                payload={
                    "filename": safe_name, "format": fmt, "mime_type": _MIME_BY_FORMAT[fmt],
                    "byte_size": byte_size, "width": width, "height": height, "sha256": sha256,
                    "safe": safe, "security_flags": list(flags), "labels": list(labels),
                    "has_extracted_text": extracted_text is not None,
                },
                metadata={"agent": APOLO_SOURCE, "filename": safe_name},
            )
            pub = await bus.publish(event)
            event_published = bool(pub.accepted and not pub.blocked)

        report = MediaInspectionReport(
            format=fmt, mime_type=_MIME_BY_FORMAT[fmt], byte_size=byte_size, width=width,
            height=height, sha256=sha256, safe=safe, security_flags=flags,
            extracted_text=extracted_text, labels=labels, metadata=metadata,
            event_published=event_published,
        )
        self._history.append(report)
        return report.model_copy(deep=True)

    def _read_bounded_file_sync(self, candidate: Path, allowed_root: Path | None) -> tuple[bytes, str]:
        resolved = candidate.resolve()
        if allowed_root is not None:
            root_resolved = Path(allowed_root).resolve()
            if not resolved.is_relative_to(root_resolved):
                raise ValueError("Path traversal bloqueado pelo Heimdall: fora do diretório permitido.")
        elif ".." in candidate.parts:
            raise ValueError("Path traversal bloqueado pelo Heimdall: segmento '..' não permitido.")
        if not resolved.exists() or not resolved.is_file():
            raise FileNotFoundError(f"Arquivo de mídia não encontrado: '{candidate.name}'.")
        with resolved.open("rb") as fh:
            chunk = fh.read(self.max_bytes + 1)
        if not chunk:
            raise ValueError("Arquivo de mídia vazio não é permitido.")
        if len(chunk) > self.max_bytes:
            raise ValueError(f"Arquivo excede o limite de {self.max_bytes} bytes.")
        return chunk, (candidate.name or resolved.name)

    async def inspect_file(
        self,
        path: str | Path,
        *,
        allowed_root: Path | None = None,
        project_id: str = DEFAULT_PROJECT_ID,
        correlation_id: str | None = None,
        bus: MercurioEventBus | None = None,
        run_ocr: bool = False,
    ) -> MediaInspectionReport:
        """Lê e inspeciona arquivo local com trava anti path-traversal e leitura limitada anti-OOM."""
        raw_str = str(path)
        if not raw_str.strip() or "\x00" in raw_str:
            raise ValueError("Caminho de arquivo inválido.")
        candidate = Path(path)
        data, requested_name = await asyncio.to_thread(self._read_bounded_file_sync, candidate, allowed_root)
        return await self.inspect_bytes(
            data, filename=requested_name, project_id=project_id,
            correlation_id=correlation_id, bus=bus, run_ocr=run_ocr,
        )

    def recent_inspections(self, limit: int = 20) -> list[MediaInspectionReport]:
        """Retorna cópias defensivas das inspeções mais recentes registradas pelo APOLO."""
        if not _is_strict_int(limit) or limit <= 0:
            return []
        return [item.model_copy(deep=True) for item in list(self._history)[-limit:]]
