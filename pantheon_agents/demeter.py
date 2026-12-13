"""DEMÉTER — Sistema Digestivo do Pantheon IO.

Responsável por ETL offline, ingestão segura de arquivos (com trava anti
path-traversal e limite de tamanho), detecção e normalização multi-formato
(`text`, `markdown`, `csv`, `json`, `jsonl`), limpeza de ruído, mascaramento
LGPD/PII via `HeimdallSanitizer`, chunking inteligente com overlap,
deduplicação determinística por SHA-256, persistência opcional no MNEMOS
(`ZiosMemory` + `SemanticMemoryStore`) e publicação do evento canônico
`demeter.data.digested` no `MercurioEventBus`.
"""

from __future__ import annotations

import asyncio
import csv
import hashlib
import io
import json
import math
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal, Protocol, runtime_checkable

from heimdall.sanitizer import HeimdallSanitizer
from mercurio.bus import MercurioEventBus, PantheonEvent
from zios.core.memory import ZiosMemory
from zios.db.vectors.store import SemanticMemoryStore

SupportedFormat = Literal["text", "markdown", "csv", "json", "jsonl"]
InputFormat = Literal["auto", "text", "markdown", "csv", "json", "jsonl"]

SUPPORTED_FORMATS: frozenset[str] = frozenset({"text", "markdown", "csv", "json", "jsonl"})
DEFAULT_CHUNK_SIZE: int = 400
DEFAULT_CHUNK_OVERLAP: int = 50
DEFAULT_MAX_FILE_BYTES: int = 5 * 1024 * 1024  # 5 MiB
MAX_JSON_DEPTH: int = 32

_EXTENSION_FORMAT_MAP: dict[str, SupportedFormat] = {
    ".md": "markdown",
    ".markdown": "markdown",
    ".csv": "csv",
    ".json": "json",
    ".jsonl": "jsonl",
    ".ndjson": "jsonl",
    ".txt": "text",
    ".log": "text",
    ".rst": "text",
}

_ZERO_WIDTH_RE = re.compile(r"[\ufeff\u200b\u200c\u200d\u2060]")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_HORIZONTAL_SPACE_RE = re.compile(r"[ \t\f\v]+")
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")
_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_MD_HEADING_RE = re.compile(r"(?m)^(#{1,6})\s+(.+?)\s*$")
_MD_FENCE_RE = re.compile(r"(?m)^```")
_MD_LINK_RE = re.compile(r"\[[^\]]+\]\([^)]+\)")
_MD_TABLE_RE = re.compile(r"(?m)^\|.+\|\s*\n\|[-:| ]+\|")
_MD_LIST_RE = re.compile(r"(?m)^\s*(?:[-*+]|\d+\.)\s+\S+")
_SLUG_RE = re.compile(r"[^a-z0-9_-]+")
_TRAVERSAL_TOKEN_RE = re.compile(r"(?:\.\./|\.\.\\)")


class DemeterError(Exception):
    """Erro base do agente DEMÉTER."""


class PathTraversalError(DemeterError, PermissionError):
    """Bloqueio Zero-Trust quando um caminho tenta escapar do diretório permitido."""


class FileSizeLimitError(DemeterError, ValueError):
    """Bloqueio quando um arquivo excede o limite máximo permitido para ingestão."""


class UnsupportedFormatError(DemeterError, ValueError):
    """Erro disparado quando um formato explícito não é suportado por DEMÉTER."""


class SecurityBlockedError(DemeterError, ValueError):
    """Erro disparado quando o Heimdall bloqueia uma ameaça (SQLi/NoSQLi/traversal) no conteúdo."""


@dataclass(slots=True)
class DocumentChunk:
    """Unidade atômica digerida, sanitizada e pronta para MNEMOS/TAS."""

    chunk_id: str
    source_name: str
    index: int
    content: str
    sha256: str
    token_estimate: int
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serializa o chunk em dicionário compatível com JSON."""
        return {
            "chunk_id": self.chunk_id,
            "source_name": self.source_name,
            "index": self.index,
            "content": self.content,
            "sha256": self.sha256,
            "token_estimate": self.token_estimate,
            "metadata": dict(self.metadata),
        }


@dataclass(slots=True)
class DigestionReport:
    """Relatório estruturado da digestão executada por DEMÉTER."""

    source_name: str
    format_detected: str
    total_chunks: int
    duplicates_removed: int
    pii_redacted: bool
    persisted_to_mnemos: bool
    chunks: list[DocumentChunk] = field(default_factory=list)
    pii_findings: list[str] = field(default_factory=list)
    mnemos_records_written: int = 0
    vectors_upserted: int = 0
    event_published: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Serializa o relatório em dicionário compatível com JSON."""
        return {
            "source_name": self.source_name,
            "format_detected": self.format_detected,
            "total_chunks": self.total_chunks,
            "duplicates_removed": self.duplicates_removed,
            "pii_redacted": self.pii_redacted,
            "persisted_to_mnemos": self.persisted_to_mnemos,
            "pii_findings": list(self.pii_findings),
            "mnemos_records_written": self.mnemos_records_written,
            "vectors_upserted": self.vectors_upserted,
            "event_published": self.event_published,
            "chunks": [chunk.to_dict() for chunk in self.chunks],
        }


@runtime_checkable
class DemeterAgentProtocol(Protocol):
    """Contrato formal do agente DEMÉTER (Sistema Digestivo do Pantheon IO)."""

    def chunk_text(
        self,
        text: str,
        *,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        overlap: int = DEFAULT_CHUNK_OVERLAP,
    ) -> list[str]: ...

    def ingest_file(
        self,
        path: Path,
        allowed_root: Path,
        *,
        max_bytes: int | None = None,
    ) -> str: ...

    async def digest(
        self,
        raw_content: str,
        *,
        source_name: str,
        fmt: str = "auto",
        project_id: str = "pantheon-io",
        memory: ZiosMemory | None = None,
        vector_store: SemanticMemoryStore | None = None,
        bus: MercurioEventBus | None = None,
    ) -> DigestionReport: ...

    async def digest_file(
        self,
        file_path: Path,
        *,
        allowed_root: Path,
        source_name: str | None = None,
        fmt: str = "auto",
        project_id: str = "pantheon-io",
        memory: ZiosMemory | None = None,
        vector_store: SemanticMemoryStore | None = None,
        bus: MercurioEventBus | None = None,
    ) -> DigestionReport: ...


def _sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _slugify(value: str) -> str:
    lowered = value.strip().lower()
    slug = _SLUG_RE.sub("-", lowered).strip("-")
    return slug[:40] or "doc"


def _sanitize_source_label(source_name: str) -> str:
    cleaned = _CONTROL_CHARS_RE.sub("", source_name or "").strip()
    # Remove iterativamente segmentos de traversal (`..`, `.`, `....//`) preservando caminhos relativos limpos
    parts = [
        seg
        for seg in re.split(r"[/\\]+", cleaned)
        if seg and seg not in {".", ".."} and ".." not in seg
    ]
    rebuilt = "/".join(parts)
    rebuilt = _TRAVERSAL_TOKEN_RE.sub("", rebuilt).strip("/")
    return rebuilt or "unnamed-source"


def _validate_json_depth(value: Any, *, max_depth: int = MAX_JSON_DEPTH) -> None:
    """Impede DoS por RecursionError em payloads JSON profundamente aninhados."""
    stack: list[tuple[Any, int]] = [(value, 0)]
    while stack:
        current, depth = stack.pop()
        if depth > max_depth:
            raise ValueError(
                f"Profundidade máxima de aninhamento JSON ({max_depth}) excedida."
            )
        if isinstance(current, dict):
            for item in current.values():
                if isinstance(item, (dict, list)):
                    stack.append((item, depth + 1))
        elif isinstance(current, list):
            for item in current:
                if isinstance(item, (dict, list)):
                    stack.append((item, depth + 1))


def _flatten_json_value(
    value: Any,
    *,
    prefix: str = "",
    _depth: int = 0,
    max_depth: int = MAX_JSON_DEPTH,
) -> list[str]:
    """Achata recursivamente objetos JSON em pares legíveis `chave: valor` com limite de profundidade."""
    if _depth > max_depth:
        raise ValueError(f"Profundidade máxima de aninhamento JSON ({max_depth}) excedida.")
    lines: list[str] = []
    if isinstance(value, dict):
        for key, item in value.items():
            key_str = str(key).strip()
            path = f"{prefix}.{key_str}" if prefix else key_str
            lines.extend(_flatten_json_value(item, prefix=path, _depth=_depth + 1, max_depth=max_depth))
    elif isinstance(value, list):
        if not value:
            return lines
        if all(not isinstance(elem, (dict, list)) for elem in value):
            joined = ", ".join(
                str(elem).strip() for elem in value if elem is not None and str(elem).strip()
            )
            if joined:
                lines.append(f"{prefix}: {joined}" if prefix else joined)
        else:
            for idx, elem in enumerate(value):
                child_prefix = f"{prefix}[{idx}]" if prefix else f"[{idx}]"
                lines.extend(
                    _flatten_json_value(elem, prefix=child_prefix, _depth=_depth + 1, max_depth=max_depth)
                )
    elif value is not None:
        text_val = str(value).strip()
        if text_val:
            lines.append(f"{prefix}: {text_val}" if prefix else text_val)
    return lines


def _looks_like_csv(text: str) -> bool:
    """Detecta CSV tabular com cabeçalho consistente evitando falsos positivos em prosa."""
    lines = [line for line in text.splitlines() if line.strip()][:20]
    if len(lines) < 2:
        return False

    for delimiter in (",", ";", "\t"):
        if delimiter not in lines[0]:
            continue
        try:
            rows = list(csv.reader(lines, delimiter=delimiter))
        except csv.Error:
            continue
        if len(rows) < 2:
            continue
        header = [col.strip() for col in rows[0]]
        if len(header) < 2 or any(not col or len(col) > 60 for col in header):
            continue
        col_count = len(header)
        if all(len(row) == col_count for row in rows[1:]):
            return True
    return False


def _detect_csv_delimiter(sample: str) -> str:
    first_lines = "\n".join(line for line in sample.splitlines()[:10] if line.strip())
    if not first_lines:
        return ","
    try:
        dialect = csv.Sniffer().sniff(first_lines, delimiters=",;\t")
        return dialect.delimiter
    except csv.Error:
        counts = {delim: first_lines.count(delim) for delim in (",", ";", "\t")}
        best = max(counts, key=lambda key: counts[key])
        return best if counts[best] > 0 else ","


class DemeterDigestAgent:
    """Agente DEMÉTER: ETL, limpeza, PII redaction, chunking e ingestão MNEMOS/Mercúrio."""

    def __init__(
        self,
        *,
        sanitizer: HeimdallSanitizer | None = None,
        default_chunk_size: int = DEFAULT_CHUNK_SIZE,
        default_overlap: int = DEFAULT_CHUNK_OVERLAP,
        max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
        deduplicate_across_calls: bool = False,
    ) -> None:
        self._validate_chunk_params(default_chunk_size, default_overlap)
        if max_file_bytes <= 0:
            raise ValueError("max_file_bytes deve ser maior que zero.")

        self.sanitizer = sanitizer or HeimdallSanitizer()
        self.default_chunk_size = default_chunk_size
        self.default_overlap = default_overlap
        self.max_file_bytes = max_file_bytes
        self.deduplicate_across_calls = deduplicate_across_calls
        self._global_seen_hashes: set[str] = set()

    @staticmethod
    def _validate_chunk_params(chunk_size: int, overlap: int) -> None:
        if not isinstance(chunk_size, int) or isinstance(chunk_size, bool) or chunk_size <= 0:
            raise ValueError("chunk_size deve ser um inteiro maior que zero.")
        if not isinstance(overlap, int) or isinstance(overlap, bool) or overlap < 0:
            raise ValueError("overlap deve ser um inteiro maior ou igual a zero.")
        if overlap >= chunk_size:
            raise ValueError("overlap deve ser estritamente menor que chunk_size.")

    def reset_dedup_cache(self) -> None:
        """Limpa o cache global de deduplicação entre execuções."""
        self._global_seen_hashes.clear()

    def estimate_tokens(self, text: str) -> int:
        """Estima tokens de forma determinística e 100% offline (~4 chars/token)."""
        cleaned = (text or "").strip()
        if not cleaned:
            return 0
        return max(1, math.ceil(len(cleaned) / 4))

    def clean_text(self, text: str) -> str:
        """Remove ruídos invisíveis, caracteres de controle e espaços excessivos."""
        if not text:
            return ""
        if not isinstance(text, str):
            raise TypeError("text deve ser uma string.")
        normalized = text.replace("\r\n", "\n").replace("\r", "\n")
        normalized = _ZERO_WIDTH_RE.sub("", normalized)
        normalized = _CONTROL_CHARS_RE.sub("", normalized)
        lines = [_HORIZONTAL_SPACE_RE.sub(" ", line).strip() for line in normalized.split("\n")]
        joined = "\n".join(lines)
        joined = _MULTI_NEWLINE_RE.sub("\n\n", joined)
        return joined.strip()

    def detect_format(self, raw_content: str, *, source_name: str = "") -> SupportedFormat:
        """Detecta o formato do conteúdo a partir da extensão e estrutura real."""
        ext = Path(source_name).suffix.lower() if source_name else ""
        if ext in _EXTENSION_FORMAT_MAP:
            return _EXTENSION_FORMAT_MAP[ext]

        stripped = _ZERO_WIDTH_RE.sub("", raw_content or "").strip()
        if not stripped:
            return "text"

        if stripped.startswith(("{", "[")):
            try:
                parsed = json.loads(stripped)
                if isinstance(parsed, (dict, list)):
                    return "json"
            except json.JSONDecodeError:
                pass

        non_empty_lines = [line.strip() for line in stripped.splitlines() if line.strip()]
        if len(non_empty_lines) >= 2 and all(
            line.startswith(("{", "[")) for line in non_empty_lines
        ):
            try:
                for line in non_empty_lines:
                    json.loads(line)
                return "jsonl"
            except json.JSONDecodeError:
                pass

        if (
            _MD_HEADING_RE.search(stripped)
            or _MD_FENCE_RE.search(stripped)
            or _MD_TABLE_RE.search(stripped)
            or (_MD_LINK_RE.search(stripped) and _MD_LIST_RE.search(stripped))
        ):
            return "markdown"

        if _looks_like_csv(stripped):
            return "csv"

        return "text"

    def chunk_text(
        self,
        text: str,
        *,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        overlap: int = DEFAULT_CHUNK_OVERLAP,
    ) -> list[str]:
        """Fatia texto em chunks inteligentes respeitando limites naturais e overlap."""
        if not isinstance(text, str):
            raise TypeError("text deve ser uma string.")
        self._validate_chunk_params(chunk_size, overlap)
        cleaned = self.clean_text(text)
        if not cleaned:
            return []
        if len(cleaned) <= chunk_size:
            return [cleaned]

        chunks: list[str] = []
        text_len = len(cleaned)
        start = 0

        while start < text_len:
            while start < text_len and cleaned[start].isspace():
                start += 1
            if start >= text_len:
                break

            max_end = min(start + chunk_size, text_len)
            if max_end == text_len:
                piece = cleaned[start:max_end].strip()
                if piece:
                    chunks.append(piece)
                break

            min_split = start + max(1, chunk_size // 2)
            end = self._find_best_split(cleaned, start, max_end, min_split)
            piece = cleaned[start:end].strip()
            if piece:
                chunks.append(piece)

            next_start = end - overlap
            if next_start <= start:
                next_start = max(start + 1, end)
            elif next_start < end and not cleaned[next_start - 1].isspace():
                # Alinha o início do overlap para a próxima fronteira de palavra sem perder sobreposição
                space_pos = cleaned.find(" ", next_start, end)
                if space_pos != -1 and space_pos + 1 < end:
                    next_start = space_pos + 1

            start = next_start

        return chunks

    @staticmethod
    def _find_best_split(text: str, start: int, max_end: int, min_split: int) -> int:
        window = text[min_split:max_end]
        for separator in ("\n\n", "\n", ". ", "! ", "? ", "; ", " "):
            pos = window.rfind(separator)
            if pos != -1:
                if separator in (". ", "! ", "? ", "; "):
                    return min_split + pos + 1
                return min_split + pos
        return max_end

    def _ingest_file_with_label(
        self,
        path: Path,
        allowed_root: Path,
        *,
        max_bytes: int | None = None,
        encoding: str = "utf-8",
    ) -> tuple[str, str]:
        """Lê arquivo com leitura limitada sem TOCTOU, trava anti path-traversal e retorna (texto, label)."""
        raw_path_str = str(path)
        raw_root_str = str(allowed_root)
        if "\x00" in raw_path_str or "\x00" in raw_root_str:
            raise PathTraversalError("Caminho inválido: caractere nulo detectado.")

        root_path = Path(allowed_root).resolve()
        if not root_path.exists() or not root_path.is_dir():
            raise ValueError(f"allowed_root inválido ou inexistente: '{allowed_root}'.")

        candidate = Path(path)
        resolved = (
            candidate.resolve() if candidate.is_absolute() else (root_path / candidate).resolve()
        )

        if not resolved.is_relative_to(root_path):
            raise PathTraversalError(
                f"Path traversal bloqueado: '{path}' resolve fora de '{root_path}'."
            )

        if resolved == root_path or resolved.is_dir():
            raise IsADirectoryError(f"Esperado arquivo regular, recebido diretório: '{resolved}'.")

        if not resolved.exists():
            raise FileNotFoundError(f"Arquivo não encontrado: '{resolved}'.")

        if not resolved.is_file():
            raise ValueError(f"Caminho não é um arquivo regular: '{resolved}'.")

        byte_limit = self.max_file_bytes if max_bytes is None else max_bytes
        if not isinstance(byte_limit, int) or isinstance(byte_limit, bool) or byte_limit <= 0:
            raise ValueError("max_bytes deve ser um inteiro maior que zero.")

        with resolved.open("rb") as fh:
            raw_bytes = fh.read(byte_limit + 1)

        if len(raw_bytes) > byte_limit:
            raise FileSizeLimitError(
                f"Arquivo '{resolved.name}' excede o limite de {byte_limit} bytes."
            )

        try:
            decoded = raw_bytes.decode(encoding)
        except UnicodeDecodeError as exc:
            raise UnsupportedFormatError(
                f"Arquivo '{resolved.name}' não pôde ser decodificado como {encoding} (possivelmente binário)."
            ) from exc

        relative_label = resolved.relative_to(root_path).as_posix()
        return decoded, relative_label

    def ingest_file(
        self,
        path: Path,
        allowed_root: Path,
        *,
        max_bytes: int | None = None,
        encoding: str = "utf-8",
    ) -> str:
        """Lê um arquivo localmente sob trava Zero-Trust anti path-traversal e limite de tamanho."""
        content, _ = self._ingest_file_with_label(
            path,
            allowed_root,
            max_bytes=max_bytes,
            encoding=encoding,
        )
        return content

    def _sanitize_structured_record(
        self,
        record: dict[str, Any],
    ) -> tuple[dict[str, Any], list[str], bool]:
        _validate_json_depth(record)
        report = self.sanitizer.sanitize_payload(record)
        if report.blocked:
            raise SecurityBlockedError(
                f"Conteúdo bloqueado pelo Heimdall: {', '.join(report.block_reasons)}."
            )
        findings = list(report.pii_findings)
        redacted = bool(report.redacted_fields or report.pii_findings or report.secrets_redacted > 0)
        for field_path in report.redacted_fields:
            safe_field_path, _ = self.sanitizer.sanitize_text(str(field_path))
            tag = f"field:{safe_field_path}"
            if tag not in findings:
                findings.append(tag)
        sanitized = report.sanitized_data if isinstance(report.sanitized_data, dict) else dict(record)
        return sanitized, findings, redacted

    def _extract_segments(
        self,
        raw_content: str,
        fmt: SupportedFormat,
    ) -> tuple[list[tuple[str, dict[str, Any]]], bool, list[str], bool]:
        """Converte o conteúdo bruto em segmentos normalizados (texto, metadados).

        Retorna `(segments, is_record_oriented, pii_findings, pii_redacted)`.
        """
        pii_findings: list[str] = []
        pii_redacted = False

        def _record_findings(new_findings: list[str], was_redacted: bool) -> None:
            nonlocal pii_redacted
            if was_redacted or new_findings:
                pii_redacted = True
            for item in new_findings:
                if item not in pii_findings:
                    pii_findings.append(item)

        if fmt == "text":
            cleaned = self.clean_text(raw_content)
            if not cleaned:
                return [], False, pii_findings, pii_redacted
            sanitized, findings = self.sanitizer.sanitize_text(cleaned)
            _record_findings(findings, bool(findings))
            paragraphs = [part.strip() for part in sanitized.split("\n\n") if part.strip()]
            return [(part, {"format": "text"}) for part in paragraphs], False, pii_findings, pii_redacted

        if fmt == "markdown":
            without_comments = _HTML_COMMENT_RE.sub("", raw_content or "")
            cleaned = self.clean_text(without_comments)
            if not cleaned:
                return [], False, pii_findings, pii_redacted
            sanitized, findings = self.sanitizer.sanitize_text(cleaned)
            _record_findings(findings, bool(findings))

            segments: list[tuple[str, dict[str, Any]]] = []
            current_section = "root"
            for block in [part.strip() for part in sanitized.split("\n\n") if part.strip()]:
                heading_match = _MD_HEADING_RE.match(block)
                if heading_match:
                    current_section = heading_match.group(2).strip()
                segments.append((block, {"format": "markdown", "section": current_section}))
            return segments, False, pii_findings, pii_redacted

        if fmt == "csv":
            cleaned_csv = _ZERO_WIDTH_RE.sub("", raw_content or "").strip()
            if not cleaned_csv:
                return [], True, pii_findings, pii_redacted
            delimiter = _detect_csv_delimiter(cleaned_csv)
            try:
                all_rows = list(csv.reader(io.StringIO(cleaned_csv), delimiter=delimiter))
            except csv.Error as exc:
                raise DemeterError(f"Conteúdo CSV inválido ou campo excede limite: {exc}") from exc

            non_empty_rows = [row for row in all_rows if any(self.clean_text(c) for c in row)]
            if not non_empty_rows:
                return [], True, pii_findings, pii_redacted

            segments = []
            # Cabeçalho tabular válido para >= 2 linhas (inclusive CSV de 1 coluna com header sensível!)
            if len(non_empty_rows) >= 2 and all(self.clean_text(h) for h in non_empty_rows[0]):
                raw_headers = [self.clean_text(h) for h in non_empty_rows[0]]
                # Desambigua cabeçalhos duplicados preservando dados sem sobrescrita silenciosa
                header_counts: dict[str, int] = {}
                headers: list[str] = []
                for h in raw_headers:
                    count = header_counts.get(h, 0) + 1
                    header_counts[h] = count
                    headers.append(h if count == 1 else f"{h}_{count}")

                for row_idx, row in enumerate(non_empty_rows[1:]):
                    clean_row: dict[str, Any] = {}
                    for col_idx, raw_val in enumerate(row):
                        key = headers[col_idx] if col_idx < len(headers) else f"extra_{col_idx - len(headers) + 1}"
                        val = self.clean_text(str(raw_val or ""))
                        if key and val:
                            clean_row[key] = val
                    if not clean_row:
                        continue
                    sanitized_row, row_findings, row_redacted = self._sanitize_structured_record(
                        clean_row
                    )
                    _record_findings(row_findings, row_redacted)
                    formatted = " | ".join(f"{k}: {v}" for k, v in sanitized_row.items())
                    segments.append((formatted, {"format": "csv", "row_index": row_idx}))
            else:
                for row_idx, row in enumerate(non_empty_rows):
                    joined = " | ".join(self.clean_text(cell) for cell in row if self.clean_text(cell))
                    if not joined:
                        continue
                    sanitized_row_text, row_findings = self.sanitizer.sanitize_text(joined)
                    _record_findings(row_findings, bool(row_findings))
                    segments.append((sanitized_row_text, {"format": "csv", "row_index": row_idx}))
            return segments, True, pii_findings, pii_redacted

        if fmt == "json":
            cleaned_json = _ZERO_WIDTH_RE.sub("", raw_content or "").strip()
            if not cleaned_json:
                return [], True, pii_findings, pii_redacted
            try:
                parsed = json.loads(cleaned_json)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Conteúdo JSON inválido: {exc.msg}.") from exc
            _validate_json_depth(parsed)

            segments = []
            if isinstance(parsed, list):
                for item_idx, item in enumerate(parsed):
                    if item is None:
                        continue
                    if isinstance(item, dict):
                        sanitized_item, item_findings, item_redacted = (
                            self._sanitize_structured_record(item)
                        )
                        _record_findings(item_findings, item_redacted)
                        flattened = " | ".join(_flatten_json_value(sanitized_item))
                    elif isinstance(item, list):
                        sanitized_wrap, item_findings, item_redacted = (
                            self._sanitize_structured_record({"items": item})
                        )
                        _record_findings(item_findings, item_redacted)
                        flattened = " | ".join(
                            _flatten_json_value(sanitized_wrap.get("items", []))
                        )
                    else:
                        raw_line = self.clean_text(str(item))
                        flattened, item_findings = self.sanitizer.sanitize_text(raw_line)
                        _record_findings(item_findings, bool(item_findings))
                    if flattened:
                        segments.append((flattened, {"format": "json", "record_index": item_idx}))
                return segments, True, pii_findings, pii_redacted

            if isinstance(parsed, dict):
                sanitized_obj, obj_findings, obj_redacted = self._sanitize_structured_record(parsed)
                _record_findings(obj_findings, obj_redacted)
                flattened_lines = _flatten_json_value(sanitized_obj)
                if flattened_lines:
                    segments.append(("\n".join(flattened_lines), {"format": "json"}))
                return segments, False, pii_findings, pii_redacted

            if parsed is None:
                return [], False, pii_findings, pii_redacted

            scalar_text, scalar_findings = self.sanitizer.sanitize_text(self.clean_text(str(parsed)))
            _record_findings(scalar_findings, bool(scalar_findings))
            if scalar_text:
                segments.append((scalar_text, {"format": "json"}))
            return segments, False, pii_findings, pii_redacted

        if fmt == "jsonl":
            cleaned_jsonl = _ZERO_WIDTH_RE.sub("", raw_content or "")
            if not cleaned_jsonl.strip():
                return [], True, pii_findings, pii_redacted
            segments = []
            for line_idx, raw_line in enumerate(cleaned_jsonl.splitlines()):
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    parsed_line = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise ValueError(
                        f"Linha {line_idx + 1} inválida no JSONL: {exc.msg}."
                    ) from exc
                _validate_json_depth(parsed_line)
                if parsed_line is None:
                    continue

                if isinstance(parsed_line, dict):
                    sanitized_item, item_findings, item_redacted = self._sanitize_structured_record(
                        parsed_line
                    )
                    _record_findings(item_findings, item_redacted)
                    flattened = " | ".join(_flatten_json_value(sanitized_item))
                elif isinstance(parsed_line, list):
                    sanitized_wrap, item_findings, item_redacted = self._sanitize_structured_record(
                        {"items": parsed_line}
                    )
                    _record_findings(item_findings, item_redacted)
                    flattened = " | ".join(
                        _flatten_json_value(sanitized_wrap.get("items", []))
                    )
                else:
                    flattened, item_findings = self.sanitizer.sanitize_text(
                        self.clean_text(str(parsed_line))
                    )
                    _record_findings(item_findings, bool(item_findings))
                if flattened:
                    segments.append((flattened, {"format": "jsonl", "line_index": line_idx}))
            return segments, True, pii_findings, pii_redacted

        raise UnsupportedFormatError(f"Formato não suportado: '{fmt}'.")

    def _resolve_format(self, fmt: str, raw_content: str, source_name: str) -> SupportedFormat:
        normalized = (fmt or "auto").strip().lower()
        if normalized == "auto":
            return self.detect_format(raw_content, source_name=source_name)
        if normalized not in SUPPORTED_FORMATS:
            raise UnsupportedFormatError(
                f"Formato '{fmt}' não suportado. Use 'auto' ou um de {sorted(SUPPORTED_FORMATS)}."
            )
        return normalized  # type: ignore[return-value]

    async def digest(
        self,
        raw_content: str,
        *,
        source_name: str,
        fmt: str = "auto",
        project_id: str = "pantheon-io",
        chunk_size: int | None = None,
        overlap: int | None = None,
        memory: ZiosMemory | None = None,
        vector_store: SemanticMemoryStore | None = None,
        bus: MercurioEventBus | None = None,
    ) -> DigestionReport:
        """Executa o pipeline completo de digestão ETL para MNEMOS/TAS e Mercúrio."""
        effective_chunk_size = self.default_chunk_size if chunk_size is None else chunk_size
        effective_overlap = self.default_overlap if overlap is None else overlap
        self._validate_chunk_params(effective_chunk_size, effective_overlap)

        clean_project_raw = (project_id or "").strip() if isinstance(project_id, str) else ""
        if not clean_project_raw:
            raise ValueError("project_id não pode ser vazio.")
        if self.sanitizer.detect_threats(clean_project_raw, path="project_id"):
            raise SecurityBlockedError("project_id contém padrão bloqueado pelo Heimdall.")
        clean_project, _ = self.sanitizer.sanitize_text(clean_project_raw)
        clean_project = clean_project.strip() or "pantheon-io"

        # Detecta formato com extensão original ANTES de redigir PII no rótulo da fonte
        raw_source_label = _sanitize_source_label(source_name)
        detected_format = self._resolve_format(fmt, raw_content, raw_source_label)

        sanitized_source_text, source_pii_findings = self.sanitizer.sanitize_text(raw_source_label)
        safe_source = _sanitize_source_label(sanitized_source_text)

        segments, is_record_oriented, pii_findings, pii_redacted = self._extract_segments(
            raw_content, detected_format
        )
        if source_pii_findings:
            pii_redacted = True
            for item in source_pii_findings:
                if item not in pii_findings:
                    pii_findings.append(item)

        # Deduplicação pré-chunking (elimina registros ou parágrafos idênticos por SHA-256)
        seen_segment_hashes: set[str] = (
            set(self._global_seen_hashes) if self.deduplicate_across_calls else set()
        )
        unique_segments: list[tuple[str, dict[str, Any]]] = []
        duplicates_removed = 0

        for seg_text, seg_meta in segments:
            cleaned_seg = self.clean_text(seg_text)
            if not cleaned_seg:
                continue
            seg_hash = _sha256_hex(cleaned_seg)
            if seg_hash in seen_segment_hashes:
                duplicates_removed += 1
                continue
            seen_segment_hashes.add(seg_hash)
            unique_segments.append((cleaned_seg, seg_meta))

        # Chunking inteligente com overlap
        candidate_chunks: list[tuple[str, dict[str, Any]]] = []
        if is_record_oriented:
            for seg_text, seg_meta in unique_segments:
                pieces = self.chunk_text(
                    seg_text, chunk_size=effective_chunk_size, overlap=effective_overlap
                )
                for piece in pieces:
                    candidate_chunks.append((piece, dict(seg_meta)))
        else:
            if unique_segments:
                combined_text = "\n\n".join(seg_text for seg_text, _ in unique_segments)
                section_names = [
                    str(meta["section"])
                    for _, meta in unique_segments
                    if meta.get("section")
                ]
                pieces = self.chunk_text(
                    combined_text, chunk_size=effective_chunk_size, overlap=effective_overlap
                )
                base_meta: dict[str, Any] = {"format": detected_format}
                if section_names:
                    base_meta["sections"] = list(dict.fromkeys(section_names))
                for piece in pieces:
                    candidate_chunks.append((piece, dict(base_meta)))

        # Deduplicação final por SHA-256 dos chunks + segunda passagem de garantia Heimdall
        seen_chunk_hashes: set[str] = (
            set(self._global_seen_hashes) if self.deduplicate_across_calls else set()
        )
        chunks: list[DocumentChunk] = []
        source_slug = _slugify(safe_source)
        ingested_at = datetime.now(timezone.utc).isoformat()

        for piece_text, piece_meta in candidate_chunks:
            final_text, extra_findings = self.sanitizer.sanitize_text(piece_text)
            if extra_findings:
                pii_redacted = True
                for item in extra_findings:
                    if item not in pii_findings:
                        pii_findings.append(item)

            final_text = self.clean_text(final_text)
            if not final_text:
                continue

            chunk_hash = _sha256_hex(final_text)
            if chunk_hash in seen_chunk_hashes:
                duplicates_removed += 1
                continue
            seen_chunk_hashes.add(chunk_hash)
            if self.deduplicate_across_calls:
                self._global_seen_hashes.add(chunk_hash)

            idx = len(chunks)
            chunk_meta = {
                **piece_meta,
                "format": detected_format,
                "project_id": clean_project,
                "char_length": len(final_text),
                "ingested_at": ingested_at,
            }
            chunks.append(
                DocumentChunk(
                    chunk_id=f"{source_slug}-{idx:04d}-{chunk_hash[:12]}",
                    source_name=safe_source,
                    index=idx,
                    content=final_text,
                    sha256=chunk_hash,
                    token_estimate=self.estimate_tokens(final_text),
                    metadata=chunk_meta,
                )
            )

        # Persistência opcional no MNEMOS (ZiosMemory + SemanticMemoryStore) com isolamento por tenant
        def _persist_batch() -> tuple[int, int]:
            written = 0
            upserted = 0
            for chunk in chunks:
                source_mem_id = chunk.index + 1
                if memory is not None:
                    source_mem_id = memory.persist(
                        input_data=f"[DEMETER:{chunk.source_name}#{chunk.index}]",
                        output_data=chunk.content,
                        user_id=clean_project,
                        metadata={
                            "chunk_id": chunk.chunk_id,
                            "sha256": chunk.sha256,
                            "source_name": chunk.source_name,
                            "format": detected_format,
                            "project_id": clean_project,
                            "token_estimate": chunk.token_estimate,
                        },
                    )
                    written += 1

                if vector_store is not None:
                    if vector_store.upsert(
                        user_id=clean_project,
                        source_memory_id=source_mem_id,
                        content=chunk.content,
                    ):
                        upserted += 1
            return written, upserted

        uses_disk_sqlite = (
            (memory is not None and getattr(memory, "db_path", ":memory:") != ":memory:")
            or (
                vector_store is not None
                and getattr(vector_store, "db_path", ":memory:") != ":memory:"
            )
        )
        if uses_disk_sqlite:
            mnemos_records_written, vectors_upserted = await asyncio.to_thread(_persist_batch)
        else:
            mnemos_records_written, vectors_upserted = _persist_batch()

        persisted_to_mnemos = (mnemos_records_written > 0) or (vectors_upserted > 0)

        # Publicação no barramento Mercúrio
        event_published = False
        if bus is not None:
            event = PantheonEvent(
                source="demeter",
                topic="demeter.data.digested",
                project_id=clean_project,
                payload={
                    "source_name": safe_source,
                    "format_detected": detected_format,
                    "total_chunks": len(chunks),
                    "duplicates_removed": duplicates_removed,
                    "pii_redacted": pii_redacted,
                    "pii_findings": list(pii_findings),
                    "persisted_to_mnemos": persisted_to_mnemos,
                    "chunk_ids": [chunk.chunk_id for chunk in chunks],
                    "chunk_hashes": [chunk.sha256 for chunk in chunks],
                },
                metadata={
                    "agent": "demeter",
                    "mnemos_records_written": mnemos_records_written,
                    "vectors_upserted": vectors_upserted,
                },
            )
            publish_result = await bus.publish(event)
            event_published = bool(publish_result.accepted and not publish_result.blocked)

        return DigestionReport(
            source_name=safe_source,
            format_detected=detected_format,
            total_chunks=len(chunks),
            duplicates_removed=duplicates_removed,
            pii_redacted=pii_redacted,
            persisted_to_mnemos=persisted_to_mnemos,
            chunks=chunks,
            pii_findings=list(pii_findings),
            mnemos_records_written=mnemos_records_written,
            vectors_upserted=vectors_upserted,
            event_published=event_published,
        )

    async def digest_file(
        self,
        file_path: Path,
        *,
        allowed_root: Path,
        source_name: str | None = None,
        fmt: str = "auto",
        project_id: str = "pantheon-io",
        chunk_size: int | None = None,
        overlap: int | None = None,
        max_bytes: int | None = None,
        encoding: str = "utf-8",
        memory: ZiosMemory | None = None,
        vector_store: SemanticMemoryStore | None = None,
        bus: MercurioEventBus | None = None,
    ) -> DigestionReport:
        """Ingere um arquivo de forma atômica anti path-traversal e executa a digestão completa."""
        raw_content, relative_label = await asyncio.to_thread(
            self._ingest_file_with_label,
            file_path,
            allowed_root,
            max_bytes=max_bytes,
            encoding=encoding,
        )
        effective_source = (source_name or "").strip() or relative_label

        return await self.digest(
            raw_content,
            source_name=effective_source,
            fmt=fmt,
            project_id=project_id,
            chunk_size=chunk_size,
            overlap=overlap,
            memory=memory,
            vector_store=vector_store,
            bus=bus,
        )


__all__ = [
    "DEFAULT_CHUNK_OVERLAP",
    "DEFAULT_CHUNK_SIZE",
    "DEFAULT_MAX_FILE_BYTES",
    "MAX_JSON_DEPTH",
    "SUPPORTED_FORMATS",
    "DemeterAgentProtocol",
    "DemeterDigestAgent",
    "DemeterError",
    "DigestionReport",
    "DocumentChunk",
    "FileSizeLimitError",
    "InputFormat",
    "PathTraversalError",
    "SecurityBlockedError",
    "SupportedFormat",
    "UnsupportedFormatError",
]
