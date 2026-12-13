"""DELFOS — Oráculo Federado de Conhecimento do Pantheon IO.

Arquétipo: Professor X / Oráculo (Barbara Gordon) / Brainiac 5.
Consulta federada 100% offline com isolamento estrito por `project_id` sobre raízes
Markdown/ADR (com trava anti path-traversal), memória vetorial MNEMOS
(`SemanticMemoryStore` ou store compatível) e fontes customizadas sync/async, com
ranking lexical determinístico PT-BR, síntese citada (`[1]`, `[2]`...), blindagem
`HeimdallSanitizer` e publicação segura no `MercurioEventBus`.
"""

from __future__ import annotations

import hashlib
import inspect
import json
import math
import os
import re
import unicodedata
from collections import Counter, deque
from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, Literal, Protocol, runtime_checkable
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from heimdall.sanitizer import HeimdallSanitizer
from mercurio.bus import MercurioEventBus, PantheonEvent

DELFOS_SOURCE = "delfos"
DELFOS_ANSWERED_TOPIC = "delfos.oracle.answered"
DEFAULT_PROJECT_ID = "pantheon-io"
DEFAULT_MAX_HISTORY = 200
DEFAULT_MAX_MARKDOWN_FILES = 250
DEFAULT_MAX_FILE_BYTES = 256 * 1024
DEFAULT_SNIPPET_CHARS = 320

SourceType = Literal["mnemos", "markdown", "adr", "custom"]
KnowledgeSourceFn = Callable[..., Sequence[Any] | Awaitable[Sequence[Any]]]

_TOKEN_RE = re.compile(r"[a-z0-9_]{2,}")
_WHITESPACE_RE = re.compile(r"\s+")
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f\u200b-\u200f\ufeff]")
_SOURCE_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,63}\Z")
_PROJECT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}\Z")
_CORRELATION_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{8,128}\Z")
_NOSQL_INLINE_RE = re.compile(r"(?i)(?:^|[\s{\[,:\"'(=])\$(?:where|ne|gt|gte|lt|lte|regex|expr|function)\b")
_BUS_THREAT_NEUTRALIZE_RE = re.compile(
    r"(?i)(?:drop\s+table|truncate\s+table|union\s+(?:all\s+)?select|(?:'|\")\s*or\s+['\"]?1['\"]?\s*=\s*['\"]?1['\"]?|(?:'|\")\s*;\s*--|\.\./|\.\.\\)"
)
_SKIP_DIRS: frozenset[str] = frozenset({".git", "node_modules", "__pycache__", ".venv", "venv"})
_STOPWORDS: frozenset[str] = frozenset({
    "de", "da", "do", "das", "dos", "em", "no", "na", "nos", "nas",
    "para", "por", "com", "sem", "que", "como", "qual", "quais",
    "uma", "um", "os", "as", "ao", "aos", "ou", "se", "sobre",
    "the", "and", "for", "with", "from", "into",
})


class DelfosSecurityError(ValueError):
    """Bloqueio Zero-Trust quando o Heimdall detecta SQLi, NoSQLi ou path traversal."""


class KnowledgeCitation(BaseModel):
    """Evidência rastreável retornada por uma fonte federada do DELFOS."""

    model_config = ConfigDict(extra="forbid")

    source_type: SourceType
    source_ref: str = Field(..., min_length=1)
    project_id: str = Field(..., min_length=1)
    snippet: str = Field(..., min_length=1)
    score: float = Field(..., ge=0.0, allow_inf_nan=False)
    metadata: dict[str, Any] = Field(default_factory=dict)


class OracleQueryReport(BaseModel):
    """Relatório auditável de uma consulta federada respondida pelo DELFOS."""

    model_config = ConfigDict(extra="forbid")

    query: str
    project_id: str = Field(..., min_length=1)
    correlation_id: str = Field(..., min_length=8)
    citations: list[KnowledgeCitation] = Field(default_factory=list)
    sources_consulted: list[str] = Field(default_factory=list)
    synthesized_answer: str
    pii_redacted: bool = False
    event_published: bool = False


def _is_strict_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _validate_project_id(project_id: str, sanitizer: HeimdallSanitizer | None = None) -> str:
    if not isinstance(project_id, str) or _CONTROL_CHAR_RE.search(project_id):
        raise ValueError("project_id inválido: informe um identificador de tenant sem caracteres de controle.")
    clean = project_id.strip()
    if not clean or ".." in clean or not _PROJECT_ID_RE.match(clean):
        raise ValueError("project_id inválido: informe um identificador de tenant seguro [A-Za-z0-9_.:-].")
    san = sanitizer or HeimdallSanitizer()
    if san.detect_threats({"project_id": clean}):
        raise ValueError("project_id bloqueado pelo Heimdall.")
    _, findings = san.sanitize_text(clean)
    if findings:
        raise ValueError("project_id não pode conter PII.")
    return clean


def _fold_text(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text or "")
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return _WHITESPACE_RE.sub(" ", stripped.lower()).strip()


def _tokenize(text: str) -> list[str]:
    tokens = _TOKEN_RE.findall(_fold_text(text))
    filtered = [tok for tok in tokens if tok not in _STOPWORDS]
    return filtered or tokens


def _lexical_score(query_folded: str, query_tokens: list[str], text: str) -> float:
    doc_tokens = _tokenize(text)
    if not query_tokens or not doc_tokens:
        return 0.0
    unique_query = list(dict.fromkeys(query_tokens))
    doc_counts = Counter(doc_tokens)
    matched = [tok for tok in unique_query if tok in doc_counts]
    if not matched:
        return 0.0
    coverage = len(matched) / len(unique_query)
    tf_norm = min(1.0, sum(1.0 + math.log1p(doc_counts[tok]) for tok in matched) / (len(unique_query) * 2.5))
    phrase_bonus = 0.15 if len(query_folded) >= 4 and query_folded in _fold_text(text) else 0.0
    return round(min(1.0, 0.65 * coverage + 0.25 * tf_norm + phrase_bonus), 4)


def _extract_best_snippet(text: str, query_folded: str, query_tokens: list[str], max_chars: int = DEFAULT_SNIPPET_CHARS) -> str:
    blocks = [_WHITESPACE_RE.sub(" ", blk).strip() for blk in re.split(r"\n\s*\n+", text or "") if blk.strip()]
    if not blocks:
        return ""
    best = max(blocks, key=lambda blk: (_lexical_score(query_folded, query_tokens, blk), -len(blk)))
    return best if len(best) <= max_chars else f"{best[: max_chars - 3].rstrip()}..."


def _is_adr_path(rel_path: Path) -> bool:
    return bool({part.lower() for part in rel_path.parts[:-1]} & {"adr", "adrs"}) or "adr-" in rel_path.name.lower()


def _detect_query_threats(query: str, sanitizer: HeimdallSanitizer) -> list[str]:
    stripped_ctrl = _CONTROL_CHAR_RE.sub("", query)
    threats: list[str] = []
    for candidate in (query, stripped_ctrl):
        threats.extend(sanitizer.detect_threats({"query": candidate}))
        if _NOSQL_INLINE_RE.search(candidate):
            threats.append("nosql_injection_operator:query")
        trimmed = candidate.strip()
        if trimmed.startswith("{") and trimmed.endswith("}"):
            try:
                parsed = json.loads(trimmed)
            except ValueError:
                parsed = None
            if isinstance(parsed, (dict, list)):
                threats.extend(sanitizer.detect_threats(parsed, path="query_json"))
    return list(dict.fromkeys(threats))


def _neutralize_bus_text(text: str, sanitizer: HeimdallSanitizer) -> str:
    clean, _ = sanitizer.sanitize_text(_CONTROL_CHAR_RE.sub("", text or ""))
    if sanitizer.detect_threats(clean, path="bus"):
        clean = _BUS_THREAT_NEUTRALIZE_RE.sub("[redacted]", clean)
    clean = re.sub(r"\.\.[/\\]", "[redacted]/", clean)
    if sanitizer.detect_threats(clean, path="bus"):
        return "[redacted_content]"
    return clean


async def _invoke_custom_source(fn: KnowledgeSourceFn, *, query: str, project_id: str, top_k: int) -> tuple[Sequence[Any], bool]:
    params = inspect.signature(fn).parameters
    has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
    has_var_pos = any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in params.values())
    pos_only = [p for p in params.values() if p.kind == inspect.Parameter.POSITIONAL_ONLY]
    pos_or_kw = [p for p in params.values() if p.kind == inspect.Parameter.POSITIONAL_OR_KEYWORD]
    kw_only = {p.name: p for p in params.values() if p.kind == inspect.Parameter.KEYWORD_ONLY}
    passed_tenant = False

    if not params:
        outcome = fn()
    elif pos_only:
        all_pos = pos_only + pos_or_kw
        kwargs = {}
        if "top_k" in kw_only:
            kwargs["top_k"] = top_k
        if "project_id" in kw_only:
            kwargs["project_id"] = project_id
            passed_tenant = True
        if len(all_pos) >= 3:
            passed_tenant = True
            outcome = fn(query, project_id, top_k, **kwargs)
        elif len(all_pos) == 2:
            passed_tenant = True
            outcome = fn(query, project_id, **kwargs)
        else:
            outcome = fn(query, **kwargs)
    elif has_var_kw or ("query" in params and "project_id" in params):
        kwargs = {"query": query, "project_id": project_id}
        passed_tenant = True
        if has_var_kw or "top_k" in params:
            kwargs["top_k"] = top_k
        outcome = fn(**kwargs)
    elif kw_only and not pos_or_kw:
        kwargs = {}
        if "query" in kw_only:
            kwargs["query"] = query
        if "project_id" in kw_only:
            kwargs["project_id"] = project_id
            passed_tenant = True
        if "top_k" in kw_only:
            kwargs["top_k"] = top_k
        outcome = fn(**kwargs)
    elif has_var_pos:
        passed_tenant = True
        outcome = fn(query, project_id, top_k)
    else:
        if len(pos_or_kw) >= 3:
            passed_tenant = True
            outcome = fn(query, project_id, top_k)
        elif len(pos_or_kw) == 2:
            passed_tenant = True
            outcome = fn(query, project_id)
        else:
            outcome = fn(query)

    if inspect.isawaitable(outcome):
        outcome = await outcome
    items = outcome if isinstance(outcome, Sequence) and not isinstance(outcome, (str, bytes)) else []
    return items, passed_tenant


@runtime_checkable
class DelfosAgentProtocol(Protocol):
    """Interface formal do agente DELFOS (Oráculo Federado de Conhecimento)."""

    def register_markdown_root(self, root: Path, *, project_id: str) -> Path: ...
    def register_knowledge_source(self, name: str, fn: KnowledgeSourceFn) -> None: ...
    def recent_queries(self, limit: int = 20) -> list[OracleQueryReport]: ...

    async def ask(
        self,
        query: str,
        *,
        project_id: str = DEFAULT_PROJECT_ID,
        top_k: int = 5,
        correlation_id: str | None = None,
        bus: MercurioEventBus | None = None,
    ) -> OracleQueryReport: ...


class DelfosOracleAgent:
    """Oráculo federado Zero-Trust sobre Markdown/ADR, MNEMOS e fontes customizadas."""

    def __init__(
        self,
        *,
        sanitizer: HeimdallSanitizer | None = None,
        vector_store: Any | None = None,
        max_history: int = DEFAULT_MAX_HISTORY,
        max_markdown_files: int = DEFAULT_MAX_MARKDOWN_FILES,
        max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
    ) -> None:
        if not _is_strict_int(max_history) or max_history < 1:
            raise ValueError("max_history deve ser um inteiro positivo.")
        if not _is_strict_int(max_markdown_files) or max_markdown_files < 1:
            raise ValueError("max_markdown_files deve ser um inteiro positivo.")
        if not _is_strict_int(max_file_bytes) or max_file_bytes < 64:
            raise ValueError("max_file_bytes deve ser um inteiro >= 64.")
        self.sanitizer = sanitizer or HeimdallSanitizer()
        self.vector_store = vector_store
        self.max_markdown_files = max_markdown_files
        self.max_file_bytes = max_file_bytes
        self._markdown_roots: dict[str, list[Path]] = {}
        self._custom_sources: dict[str, KnowledgeSourceFn] = {}
        self._history: deque[OracleQueryReport] = deque(maxlen=max_history)

    def register_markdown_root(self, root: Path, *, project_id: str) -> Path:
        """Registra diretório raiz de documentos Markdown/ADR isolado por `project_id`."""
        tenant = _validate_project_id(project_id, self.sanitizer)
        root_resolved = Path(root).resolve()
        if not root_resolved.exists() or not root_resolved.is_dir():
            raise ValueError(f"Raiz Markdown inexistente ou não é diretório: '{root}'.")
        roots = self._markdown_roots.setdefault(tenant, [])
        if root_resolved not in roots:
            roots.append(root_resolved)
        return root_resolved

    def register_knowledge_source(self, name: str, fn: KnowledgeSourceFn) -> None:
        """Registra fonte de conhecimento customizada (síncrona ou assíncrona)."""
        if not isinstance(name, str) or _CONTROL_CHAR_RE.search(name):
            raise ValueError(f"Nome de fonte inválido '{name}': use [A-Za-z0-9_.:-].")
        clean_name = name.strip()
        if not _SOURCE_NAME_RE.match(clean_name) or ".." in clean_name:
            raise ValueError(f"Nome de fonte inválido '{name}': use [A-Za-z0-9_.:-].")
        if not callable(fn):
            raise TypeError("A fonte customizada deve ser callable (sync ou async).")
        self._custom_sources[clean_name] = fn

    def recent_queries(self, limit: int = 20) -> list[OracleQueryReport]:
        """Retorna consultas recentes do histórico circular como cópias defensivas."""
        if not _is_strict_int(limit) or limit < 1:
            raise ValueError("limit deve ser um inteiro positivo.")
        return [item.model_copy(deep=True) for item in list(self._history)[-limit:]]

    def _sanitize_correlation_id(self, correlation_id: str | None) -> str:
        if correlation_id is None or not isinstance(correlation_id, str):
            return f"delfos-{uuid4().hex[:12]}"
        if _CONTROL_CHAR_RE.search(correlation_id):
            return f"delfos-{uuid4().hex[:12]}"
        clean = correlation_id.strip()
        if (
            not _CORRELATION_ID_RE.match(clean)
            or ".." in clean
            or self.sanitizer.detect_threats({"correlation_id": clean})
        ):
            return f"delfos-{uuid4().hex[:12]}"
        _, findings = self.sanitizer.sanitize_text(clean)
        if findings:
            return f"delfos-{uuid4().hex[:12]}"
        return clean

    async def ask(
        self,
        query: str,
        *,
        project_id: str = DEFAULT_PROJECT_ID,
        top_k: int = 5,
        correlation_id: str | None = None,
        bus: MercurioEventBus | None = None,
    ) -> OracleQueryReport:
        """Executa consulta federada isolada por tenant com blindagem Heimdall e síntese citada."""
        if not isinstance(query, str):
            raise ValueError("query deve ser uma string não vazia.")
        stripped_ctrl_query = _CONTROL_CHAR_RE.sub("", query).strip()
        if not stripped_ctrl_query:
            raise ValueError("query deve ser uma string não vazia.")
        if not _is_strict_int(top_k) or top_k < 1:
            raise ValueError("top_k deve ser um inteiro positivo.")

        tenant = _validate_project_id(project_id, self.sanitizer)
        corr = self._sanitize_correlation_id(correlation_id)
        threats = _detect_query_threats(query, self.sanitizer)
        if threats:
            raise DelfosSecurityError(f"Consulta bloqueada pelo Heimdall: {', '.join(threats)}")

        clean_query, query_pii = self.sanitizer.sanitize_text(stripped_ctrl_query)
        pii_redacted = bool(query_pii)
        query_folded, query_tokens = _fold_text(clean_query), _tokenize(clean_query)

        md_citations, sources_consulted = self._query_markdown_roots(tenant, query_folded, query_tokens)
        raw_citations: list[KnowledgeCitation] = list(md_citations)

        if self.vector_store is not None:
            sources_consulted.append("mnemos")
            raw_citations.extend(await self._query_vector_store(tenant, clean_query, query_folded, query_tokens, top_k))

        custom_citations, custom_sources = await self._query_custom_sources(tenant, clean_query, query_folded, query_tokens, top_k)
        sources_consulted.extend(custom_sources)
        raw_citations.extend(custom_citations)

        sanitized_citations: list[KnowledgeCitation] = []
        for item in raw_citations:
            if item.project_id != tenant:
                continue
            cleaned, had_pii = self._sanitize_citation(item)
            pii_redacted = pii_redacted or had_pii
            sanitized_citations.append(cleaned)

        ranked = self._deduplicate_and_rank(sanitized_citations, top_k=top_k)
        final_answer, ans_pii = self.sanitizer.sanitize_text(self._synthesize_answer(clean_query, tenant, ranked))
        pii_redacted = pii_redacted or bool(ans_pii)

        report = OracleQueryReport(
            query=clean_query,
            project_id=tenant,
            correlation_id=corr,
            citations=ranked,
            sources_consulted=list(dict.fromkeys(sources_consulted)),
            synthesized_answer=final_answer,
            pii_redacted=pii_redacted,
            event_published=False,
        )
        published = await self._publish_event(report, bus)
        final_report = report.model_copy(update={"event_published": published}, deep=True)
        self._history.append(final_report.model_copy(deep=True))
        return final_report.model_copy(deep=True)

    def _query_markdown_roots(self, project_id: str, query_folded: str, query_tokens: list[str]) -> tuple[list[KnowledgeCitation], list[str]]:
        roots = self._markdown_roots.get(project_id, [])
        if not roots:
            return [], []
        citations: list[KnowledgeCitation] = []
        consulted, scanned, visited, saw_adr = ["markdown"], 0, 0, False
        max_entries = max(self.max_markdown_files * 10, 500)
        for root_resolved in roots:
            if scanned >= self.max_markdown_files or visited >= max_entries:
                break
            for dirpath, dirnames, filenames in os.walk(root_resolved, followlinks=False):
                dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_DIRS)
                for filename in sorted(filenames):
                    if scanned >= self.max_markdown_files or visited >= max_entries:
                        break
                    visited += 1
                    candidate = Path(dirpath) / filename
                    if candidate.suffix.lower() != ".md":
                        continue
                    try:
                        resolved_file = candidate.resolve()
                        if not resolved_file.is_relative_to(root_resolved) or not resolved_file.is_file():
                            continue
                        size = resolved_file.stat().st_size
                    except OSError:
                        continue
                    if size <= 0 or size > self.max_file_bytes:
                        continue
                    scanned += 1
                    rel_path = resolved_file.relative_to(root_resolved)
                    is_adr = _is_adr_path(rel_path)
                    saw_adr = saw_adr or is_adr
                    try:
                        content = resolved_file.read_text(encoding="utf-8", errors="replace")
                    except OSError:
                        continue
                    score = _lexical_score(query_folded, query_tokens, f"{rel_path.stem} {content}")
                    snippet = _extract_best_snippet(content, query_folded, query_tokens) if score > 0.0 else ""
                    if score > 0.0 and snippet:
                        citations.append(KnowledgeCitation(
                            source_type="adr" if is_adr else "markdown",
                            source_ref=rel_path.as_posix(),
                            project_id=project_id,
                            snippet=snippet,
                            score=score,
                            metadata={"root": root_resolved.name, "bytes": size},
                        ))
                if scanned >= self.max_markdown_files or visited >= max_entries:
                    break
        if saw_adr:
            consulted.append("adr")
        return citations, consulted

    async def _query_vector_store(self, project_id: str, clean_query: str, query_folded: str, query_tokens: list[str], top_k: int) -> list[KnowledgeCitation]:
        store, candidate_k = self.vector_store, max(top_k * 2, 10)
        try:
            if hasattr(store, "semantic_search"):
                raw_hits = store.semantic_search(project_id, clean_query, top_k=candidate_k)
            elif hasattr(store, "search"):
                raw_hits = store.search(clean_query, project_id=project_id, top_k=candidate_k)
            else:
                return []
            if inspect.isawaitable(raw_hits):
                raw_hits = await raw_hits
        except Exception:
            return []

        citations: list[KnowledgeCitation] = []
        for idx, hit in enumerate(raw_hits or ()):
            if isinstance(hit, Mapping):
                hit_tenant = str(hit.get("project_id") or hit.get("user_id") or "").strip()
                content = str(hit.get("content") or hit.get("snippet") or "").strip()
                raw_sim_val = hit.get("similarity", hit.get("score", 0.0))
                raw_ref = str(hit.get("source_ref") or "").strip()
                ref = raw_ref or f"mnemos:{hit.get('memory_id', idx)}"
                extra_meta = {str(k): v for k, v in hit.items() if k not in {"content", "snippet", "user_id", "project_id"}}
            else:
                hit_tenant = str(getattr(hit, "project_id", None) or getattr(hit, "user_id", "")).strip()
                content = str(getattr(hit, "content", "") or getattr(hit, "snippet", "")).strip()
                raw_sim_val = getattr(hit, "similarity", getattr(hit, "score", 0.0))
                mem_id = getattr(hit, "memory_id", idx)
                ref = f"mnemos:{mem_id}"
                extra_meta = {"memory_id": mem_id, "created_at": str(getattr(hit, "created_at", ""))}

            if isinstance(raw_sim_val, bool):
                continue
            try:
                raw_sim = float(raw_sim_val)
            except (TypeError, ValueError):
                continue
            if hit_tenant != project_id or not content or not math.isfinite(raw_sim):
                continue
            lex, sim = _lexical_score(query_folded, query_tokens, content), max(0.0, min(1.0, raw_sim))
            score = round(min(1.0, 0.5 * lex + 0.5 * sim), 4) if lex > 0.0 else (round(sim * 0.8, 4) if sim >= 0.35 else 0.0)
            if score > 0.0:
                citations.append(KnowledgeCitation(
                    source_type="mnemos",
                    source_ref=ref,
                    project_id=project_id,
                    snippet=_extract_best_snippet(content, query_folded, query_tokens),
                    score=score,
                    metadata=extra_meta,
                ))
        return citations

    async def _query_custom_sources(self, project_id: str, clean_query: str, query_folded: str, query_tokens: list[str], top_k: int) -> tuple[list[KnowledgeCitation], list[str]]:
        citations: list[KnowledgeCitation] = []
        consulted: list[str] = []
        for name in sorted(self._custom_sources):
            consulted.append(f"custom:{name}")
            try:
                items, passed_tenant = await _invoke_custom_source(
                    self._custom_sources[name], query=clean_query, project_id=project_id, top_k=top_k
                )
            except Exception:
                continue
            for idx, item in enumerate(items):
                if isinstance(item, KnowledgeCitation):
                    if item.project_id == project_id and math.isfinite(item.score) and item.score > 0.0:
                        citations.append(item.model_copy(deep=True))
                    continue
                if not isinstance(item, Mapping):
                    continue
                raw_meta = item.get("metadata")
                meta = {str(k): v for k, v in raw_meta.items()} if isinstance(raw_meta, Mapping) else {}
                if "project_id" in item and not str(item["project_id"] or "").strip():
                    continue
                if "project_id" in meta and not str(meta["project_id"] or "").strip():
                    continue
                raw_pid = item.get("project_id", meta.get("project_id"))
                if raw_pid is not None and str(raw_pid).strip() != project_id:
                    continue
                if not passed_tenant and raw_pid is None:
                    continue
                text = ""
                for key in ("snippet", "content", "text"):
                    val = item.get(key)
                    if isinstance(val, str) and val.strip():
                        text = val.strip()
                        break
                if not text:
                    continue
                raw_score = item.get("score")
                if isinstance(raw_score, (int, float)) and not isinstance(raw_score, bool) and math.isfinite(raw_score):
                    score = round(max(0.0, float(raw_score)), 4)
                else:
                    score = _lexical_score(query_folded, query_tokens, text)
                if score > 0.0:
                    meta.setdefault("source_name", name)
                    citations.append(KnowledgeCitation(
                        source_type="custom",
                        source_ref=str(item.get("source_ref") or f"{name}:{idx}").strip() or f"{name}:{idx}",
                        project_id=project_id,
                        snippet=_extract_best_snippet(text, query_folded, query_tokens),
                        score=score,
                        metadata=meta,
                    ))
        return citations, consulted

    def _sanitize_citation(self, citation: KnowledgeCitation) -> tuple[KnowledgeCitation, bool]:
        raw_ref = _CONTROL_CHAR_RE.sub("", citation.source_ref).strip()
        clean_ref, ref_pii = self.sanitizer.sanitize_text(raw_ref)
        clean_snippet, snip_pii = self.sanitizer.sanitize_text(citation.snippet)
        meta_in = {str(k): v for k, v in citation.metadata.items()}
        meta_report = self.sanitizer.sanitize_payload(meta_in)
        raw_clean_meta = meta_report.sanitized_data if isinstance(meta_report.sanitized_data, dict) else {}
        if meta_report.blocked:
            clean_meta: dict[str, Any] = {}
            for k, v in raw_clean_meta.items():
                if k.startswith("$") or self.sanitizer.detect_threats({k: v}):
                    continue
                clean_meta[k] = v
        else:
            clean_meta = raw_clean_meta
        had_pii = bool(ref_pii or snip_pii or meta_report.pii_findings or meta_report.redacted_fields or meta_report.secrets_redacted)
        return citation.model_copy(
            update={
                "source_ref": clean_ref or "[REDACTED_REF]",
                "snippet": clean_snippet or "[REDACTED]",
                "metadata": clean_meta,
            },
            deep=True,
        ), had_pii

    def _deduplicate_and_rank(self, citations: list[KnowledgeCitation], *, top_k: int) -> list[KnowledgeCitation]:
        by_ref: set[tuple[str, str]] = set()
        by_hash: set[str] = set()
        unique: list[KnowledgeCitation] = []
        for item in sorted(citations, key=lambda c: (-c.score, c.source_type, c.source_ref)):
            ref_key = (item.source_type, item.source_ref.lower())
            content_hash = hashlib.sha256(_fold_text(item.snippet).encode("utf-8")).hexdigest()
            if ref_key in by_ref or content_hash in by_hash:
                continue
            by_ref.add(ref_key)
            by_hash.add(content_hash)
            unique.append(item)
            if len(unique) >= top_k:
                break
        return unique

    def _synthesize_answer(self, query: str, project_id: str, citations: list[KnowledgeCitation]) -> str:
        if not citations:
            return f"Nenhuma evidência relevante encontrada no projeto '{project_id}' para a consulta '{query}'."
        parts = [f"[{idx}] ({c.source_type}:{c.source_ref}) {c.snippet[:160].rstrip()}" for idx, c in enumerate(citations, start=1)]
        return f"Síntese DELFOS ({len(citations)} evidência(s) no projeto '{project_id}'): " + "; ".join(parts) + "."

    async def _publish_event(self, report: OracleQueryReport, bus: MercurioEventBus | None) -> bool:
        if bus is None:
            return False
        event = PantheonEvent(
            correlation_id=report.correlation_id,
            source=DELFOS_SOURCE,
            topic=DELFOS_ANSWERED_TOPIC,
            priority="normal",
            project_id=report.project_id,
            payload={
                "query": _neutralize_bus_text(report.query, self.sanitizer),
                "sources_consulted": list(report.sources_consulted),
                "citation_count": len(report.citations),
                "citations": [
                    {
                        "source_type": c.source_type,
                        "source_ref": _neutralize_bus_text(c.source_ref, self.sanitizer),
                        "score": c.score,
                        "snippet": _neutralize_bus_text(c.snippet, self.sanitizer),
                    }
                    for c in report.citations
                ],
                "synthesized_answer": _neutralize_bus_text(report.synthesized_answer, self.sanitizer),
                "pii_redacted": report.pii_redacted,
            },
            metadata={"agent": DELFOS_SOURCE, "project_id": report.project_id},
        )
        result = await bus.publish(event)
        return bool(result.accepted and not result.blocked)
