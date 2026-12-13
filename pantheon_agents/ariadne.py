"""ARIADNE — Fio de Ariadne: Linhagem Causal, Causa-Raiz & Grafos do Pantheon IO.

Arquétipo: Detetive Quântico — rastreabilidade causal ponta a ponta no labirinto
multi-agente do Pantheon IO:
- Reconstrói a linha do tempo causal de qualquer `correlation_id` a partir do
  `MercurioEventBus` (histórico de eventos + `dead_letters`).
- Identifica os agentes envolvidos em ordem causal, destaca bloqueios Zero-Trust
  do Heimdall e falhas de entrega em subscribers (causa-raiz em PT-BR).
- Analisa grafos de dependência de forma determinística (SCC iterativo + DFS
  ordenado) para detectar ciclos reais, raízes, folhas e nós críticos (bottlenecks).
- Exporta diagramas Mermaid (`flowchart LR`) limpos com labels entre aspas e sem
  tags HTML, prontos para documentação e UI em Tema Claro.
- Publica o evento `ariadne.lineage.traced` (`source="ariadne"`) no
  `MercurioEventBus` sem autorreferência nem loops infinitos.
"""

from __future__ import annotations

import hashlib
import re
from collections import deque
from collections.abc import Iterable, Mapping
from datetime import datetime, timezone
from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

from heimdall.sanitizer import HeimdallSanitizer
from mercurio.bus import EventPriority, MercurioEventBus, PantheonEvent

ARIADNE_SOURCE = "ariadne"
ARIADNE_LINEAGE_TOPIC = "ariadne.lineage.traced"
DEFAULT_PROJECT_ID = "pantheon-io"
DEFAULT_MAX_SCAN = 500
DEFAULT_MAX_TRACE_HISTORY = 100
DEFAULT_MAX_CYCLES = 100
DEFAULT_MAX_DFS_STEPS = 10_000
_MAX_IDENTIFIER_LEN = 256

_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")
_HTML_TAG_RE = re.compile(r"<[^>]*>")
_WHITESPACE_RE = re.compile(r"\s+")
_THREAT_SANITIZE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)\b(?:drop|truncate)\s+table\b"), "[SQLI_REDACTED]"),
    (re.compile(r"(?i)\bunion\s+(?:all\s+)?select\b"), "[SQLI_REDACTED]"),
    (re.compile(r"(?i)(?:'|\")\s*or\s+['\"]?1['\"]?\s*=\s*['\"]?1"), "[SQLI_REDACTED]"),
    (re.compile(r"(?i)(?:'|\")\s*;\s*--"), "[SQLI_REDACTED]"),
    (re.compile(r"(?:\.\./|\.\.\\)"), "[TRAVERSAL_REDACTED]"),
)


def _is_strict_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _to_utc_datetime(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _neutralize_threats_text(text: str) -> str:
    cleaned = text
    for _ in range(3):
        updated = cleaned
        for pattern, replacement in _THREAT_SANITIZE_PATTERNS:
            updated = pattern.sub(replacement, updated)
        if updated == cleaned:
            break
        cleaned = updated
    return cleaned


def _sanitize_mermaid_label(raw: str, *, max_length: int = 120) -> str:
    """Remove tags HTML, diretivas `%%`, barras invertidas, backticks e ameaças no Mermaid."""
    text = _HTML_TAG_RE.sub(" ", str(raw))
    text = _CONTROL_CHAR_RE.sub(" ", text)
    # Substitui caracteres perigosos por espaço/barra segura sem nunca remontar aspas SQLi
    text = (
        text.replace("\\", "/")
        .replace('"', " ")
        .replace("`", " ")
        .replace("<", " ")
        .replace(">", " ")
    )
    while "%%" in text:
        text = text.replace("%%", " ")
    text = _neutralize_threats_text(text)
    text = _WHITESPACE_RE.sub(" ", text).strip()
    if not text:
        return "vazio"
    if len(text) > max_length:
        return f"{text[: max_length - 3].rstrip()}..."
    return text


def _build_ariadne_event(
    *,
    correlation_id: str,
    project_id: str,
    priority: EventPriority,
    payload: dict[str, Any],
    metadata: dict[str, Any],
) -> PantheonEvent:
    """Constrói `PantheonEvent` canônico com `source="ariadne"`."""
    event_correlation_id = (
        correlation_id if len(correlation_id) >= 8 else f"ariadne-{correlation_id}"
    )
    return PantheonEvent(
        correlation_id=event_correlation_id,
        source="ariadne",
        topic=ARIADNE_LINEAGE_TOPIC,
        priority=priority,
        project_id=project_id,
        payload=payload,
        metadata=metadata,
    )


class LineageHop(BaseModel):
    """Salto individual reconstruído na linha do tempo causal de um `correlation_id`."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    step_index: int = Field(..., ge=0)
    event_id: str = Field(..., min_length=1)
    timestamp: str = Field(..., min_length=1)
    source: str = Field(..., min_length=1)
    target: str | None = None
    topic: str = Field(..., min_length=1)
    priority: str = Field(..., min_length=1)
    heimdall_verified: bool = False
    pii_redacted: bool = False


class DeadLetterFinding(BaseModel):
    """Registro de bloqueio Heimdall ou falha de subscriber capturado em `dead_letters`."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    event_id: str = Field(..., min_length=1)
    topic: str = Field(..., min_length=1)
    reason: str = Field(..., min_length=1)
    subscriber_id: str | None = None
    recorded_at: str = Field(..., min_length=1)


class LineageTraceReport(BaseModel):
    """Relatório completo de linhagem causal, causa-raiz e diagrama Mermaid de um fluxo."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    correlation_id: str = Field(..., min_length=1)
    project_id: str = Field(..., min_length=1)
    found: bool
    total_hops: int = Field(..., ge=0)
    agents_involved: list[str] = Field(default_factory=list)
    hops: list[LineageHop] = Field(default_factory=list)
    dead_letters: list[DeadLetterFinding] = Field(default_factory=list)
    root_cause_summary: str = Field(..., min_length=1)
    mermaid_diagram: str = Field(..., min_length=1)
    event_published: bool = False


class DependencyGraphAnalysis(BaseModel):
    """Diagnóstico estrutural de um grafo direcionado de dependências entre agentes/serviços."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    nodes: list[str] = Field(default_factory=list)
    edge_count: int = Field(..., ge=0)
    has_cycles: bool = False
    cycles: list[list[str]] = Field(default_factory=list)
    root_nodes: list[str] = Field(default_factory=list)
    leaf_nodes: list[str] = Field(default_factory=list)
    most_connected_node: str | None = None
    mermaid_diagram: str = Field(..., min_length=1)


@runtime_checkable
class AriadneAgentProtocol(Protocol):
    """Interface formal do agente ARIADNE (Linhagem Causal, Causa-Raiz & Grafos)."""

    async def trace_correlation(
        self,
        correlation_id: str,
        *,
        bus: MercurioEventBus,
        project_id: str = DEFAULT_PROJECT_ID,
        publish_report: bool = False,
    ) -> LineageTraceReport: ...

    def analyze_dependency_graph(
        self,
        edges: dict[str, list[str]],
    ) -> DependencyGraphAnalysis: ...


class AriadneLineageAgent:
    """Agente ARIADNE: rastreabilidade causal, análise de causa-raiz e grafos de dependência."""

    def __init__(
        self,
        *,
        sanitizer: HeimdallSanitizer | None = None,
        max_scan: int = DEFAULT_MAX_SCAN,
        max_trace_history: int = DEFAULT_MAX_TRACE_HISTORY,
        max_cycles: int = DEFAULT_MAX_CYCLES,
    ) -> None:
        if not _is_strict_int(max_scan) or max_scan < 1:
            raise ValueError("`max_scan` deve ser um inteiro >= 1.")
        if not _is_strict_int(max_trace_history) or max_trace_history < 1:
            raise ValueError("`max_trace_history` deve ser um inteiro >= 1.")
        if not _is_strict_int(max_cycles) or max_cycles < 1:
            raise ValueError("`max_cycles` deve ser um inteiro >= 1.")

        self.sanitizer = sanitizer or HeimdallSanitizer()
        self.max_scan = max_scan
        self.max_cycles = max_cycles
        self._recent_traces: deque[LineageTraceReport] = deque(maxlen=max_trace_history)

    def _validate_identifier(self, value: Any, *, field_name: str) -> str:
        """Valida e sanitiza identificadores (`correlation_id`, `project_id`, nomes de nós)."""
        if not isinstance(value, str):
            raise ValueError(
                f"'{field_name}' deve ser uma string válida; recebido {type(value).__name__}."
            )
        if _CONTROL_CHAR_RE.search(value):
            raise ValueError(
                f"'{field_name}' contém caracteres de controle não permitidos pelo Heimdall."
            )

        stripped = value.strip()
        if not stripped:
            raise ValueError(f"'{field_name}' não pode ser vazio.")
        if len(stripped) > _MAX_IDENTIFIER_LEN:
            raise ValueError(
                f"'{field_name}' excede o limite máximo de {_MAX_IDENTIFIER_LEN} caracteres."
            )

        # Inspeciona o texto cru E após remoção de tags HTML para bloquear remontagem de ataques
        dehtml = _WHITESPACE_RE.sub(" ", _HTML_TAG_RE.sub(" ", stripped)).strip()
        dehtml = dehtml.replace("<", " ").replace(">", " ")
        for candidate in (stripped, dehtml):
            threats = self.sanitizer.detect_threats({field_name: candidate, candidate: candidate})
            if threats:
                raise ValueError(
                    f"Entrada bloqueada pelo Heimdall em '{field_name}': {', '.join(sorted(set(threats)))}."
                )

        if field_name == "graph_node":
            cleaned_node = _WHITESPACE_RE.sub(" ", dehtml).strip()
            if not cleaned_node:
                raise ValueError(f"'{field_name}' não pode ficar vazio após remover marcação HTML.")
            sanitized, findings = self.sanitizer.sanitize_text(cleaned_node)
            if findings:
                # Sufixo determinístico evita colisão entre nós PII distintos (sem ciclo fantasma)
                short_hash = hashlib.sha256(stripped.encode("utf-8")).hexdigest()[:6]
                return f"{sanitized}#{short_hash}"
            return sanitized

        sanitized, _findings = self.sanitizer.sanitize_text(stripped)
        return sanitized

    def _sanitize_reason(self, reason: str) -> str:
        """Remove HTML/controle primeiro, depois redige PII e neutraliza ameaças (fail-closed)."""
        text = _CONTROL_CHAR_RE.sub(" ", str(reason))
        text = _HTML_TAG_RE.sub(" ", text)
        text = text.replace("<", " ").replace(">", " ").replace("`", " ")
        text = _WHITESPACE_RE.sub(" ", text).strip()
        sanitized, _findings = self.sanitizer.sanitize_text(text)
        sanitized = _neutralize_threats_text(sanitized)
        sanitized = _WHITESPACE_RE.sub(" ", sanitized).strip()
        if sanitized and self.sanitizer.detect_threats({"reason": sanitized}):
            return "erro_sanitizado_heimdall"
        return sanitized or "erro_desconhecido"

    def _build_root_cause_summary(
        self,
        *,
        correlation_id: str,
        hops: list[LineageHop],
        dead_letters: list[DeadLetterFinding],
        agents_involved: list[str],
    ) -> str:
        if not hops and not dead_letters:
            return (
                f"Nenhum evento ou dead-letter encontrado para correlation_id "
                f"'{correlation_id}' no barramento Mercúrio."
            )

        chain_label = " -> ".join(agents_involved) if agents_involved else "sem agentes identificados"
        parts: list[str] = []

        if not dead_letters:
            parts.append(
                f"Fluxo encerrado limpo sem falhas ou bloqueios "
                f"({len(hops)} salto(s) auditado(s); cadeia causal: {chain_label})."
            )
            redacted_hops = sum(1 for hop in hops if hop.pii_redacted)
            if redacted_hops > 0:
                parts.append(
                    f"Heimdall redigiu PII/segredos automaticamente em {redacted_hops} salto(s)."
                )
            unverified_hops = sum(1 for hop in hops if not hop.heimdall_verified)
            if unverified_hops > 0:
                parts.append(
                    f"Aviso: {unverified_hops} salto(s) trafegaram sem verificação Heimdall ativa."
                )
            return " ".join(parts)

        heimdall_blocks = [
            dl for dl in dead_letters if dl.reason.startswith("heimdall_blocked:")
        ]
        handler_errors = [
            dl for dl in dead_letters if dl.reason.startswith("handler_error:")
        ]
        other_errors = [
            dl
            for dl in dead_letters
            if not dl.reason.startswith("heimdall_blocked:")
            and not dl.reason.startswith("handler_error:")
        ]

        first_failure = dead_letters[0]
        if first_failure.reason.startswith("heimdall_blocked:"):
            primary_cause = (
                f"Causa-raiz: bloqueio Zero-Trust do Heimdall no tópico '{first_failure.topic}' "
                f"({first_failure.reason})."
            )
        elif first_failure.reason.startswith("handler_error:"):
            sub_ref = first_failure.subscriber_id or "desconhecido"
            primary_cause = (
                f"Causa-raiz: falha de entrega no subscriber '{sub_ref}' ao processar "
                f"o tópico '{first_failure.topic}' ({first_failure.reason})."
            )
        else:
            primary_cause = (
                f"Causa-raiz: falha registrada em dead-letter no tópico '{first_failure.topic}' "
                f"({first_failure.reason})."
            )

        parts.append(primary_cause)
        parts.append(
            f"Resumo do rastreio: {len(hops)} salto(s) confirmado(s), "
            f"{len(dead_letters)} dead-letter(s) e agentes envolvidos [{chain_label}]."
        )

        if heimdall_blocks:
            topics = ", ".join(dict.fromkeys(dl.topic for dl in heimdall_blocks))
            parts.append(
                f"Bloqueios Heimdall ({len(heimdall_blocks)}): {topics}."
            )
        if handler_errors:
            subs = ", ".join(
                dict.fromkeys(dl.subscriber_id or "desconhecido" for dl in handler_errors)
            )
            parts.append(
                f"Erros em subscribers ({len(handler_errors)}): {subs}."
            )
        if other_errors:
            parts.append(f"Outras falhas em dead-letters ({len(other_errors)}).")

        return " ".join(parts)

    def _build_lineage_mermaid(
        self,
        *,
        correlation_id: str,
        hops: list[LineageHop],
        dead_letters: list[DeadLetterFinding],
    ) -> str:
        lines: list[str] = ["flowchart LR"]

        if not hops and not dead_letters:
            empty_label = _sanitize_mermaid_label(f"Sem eventos para {correlation_id}")
            lines.append(f'    empty["{empty_label}"]')
            return "\n".join(lines)

        hop_node_by_event_id: dict[str, str] = {}
        prev_hop_node: str | None = None

        for hop in hops:
            node_id = f"h{hop.step_index}"
            hop_node_by_event_id[hop.event_id] = node_id
            route_desc = (
                f"{hop.source} para {hop.target}" if hop.target else hop.source
            )
            flags: list[str] = []
            if hop.heimdall_verified:
                flags.append("Heimdall OK")
            if hop.pii_redacted:
                flags.append("PII redigida")
            suffix = f" [{', '.join(flags)}]" if flags else ""
            label = _sanitize_mermaid_label(
                f"#{hop.step_index + 1} {route_desc} | {hop.topic}{suffix}"
            )
            lines.append(f'    {node_id}["{label}"]')
            if prev_hop_node is not None:
                lines.append(f"    {prev_hop_node} --> {node_id}")
            prev_hop_node = node_id

        for idx, finding in enumerate(dead_letters):
            dl_node_id = f"dl{idx}"
            if finding.reason.startswith("heimdall_blocked:"):
                kind = "Bloqueio Heimdall"
                edge_label = "bloqueio Heimdall"
            elif finding.reason.startswith("handler_error:"):
                sub_ref = finding.subscriber_id or "subscriber"
                kind = f"Falha {sub_ref}"
                edge_label = "erro subscriber"
            else:
                kind = "Dead-Letter"
                edge_label = "falha"

            dl_label = _sanitize_mermaid_label(
                f"{kind} | {finding.topic} | {finding.reason}"
            )
            lines.append(f'    {dl_node_id}["{dl_label}"]')

            anchor = hop_node_by_event_id.get(finding.event_id)
            if anchor is None and hops:
                # Escolhe o último hop com timestamp <= recorded_at para evitar inversão temporal
                for hop in reversed(hops):
                    if hop.timestamp <= finding.recorded_at:
                        anchor = f"h{hop.step_index}"
                        break
            if anchor is not None:
                lines.append(f'    {anchor} -. "{edge_label}" .-> {dl_node_id}')
            else:
                origin_id = f"origin{idx}"
                origin_label = _sanitize_mermaid_label(f"Entrada | {finding.topic}")
                lines.append(f'    {origin_id}["{origin_label}"]')
                lines.append(f'    {origin_id} -. "{edge_label}" .-> {dl_node_id}')

        return "\n".join(lines)

    async def trace_correlation(
        self,
        correlation_id: str,
        *,
        bus: MercurioEventBus,
        project_id: str = DEFAULT_PROJECT_ID,
        publish_report: bool = False,
    ) -> LineageTraceReport:
        """Reconstrói a linhagem causal completa de um `correlation_id` no `MercurioEventBus`."""
        if (
            bus is None
            or not callable(getattr(bus, "history", None))
            or not callable(getattr(bus, "dead_letters", None))
        ):
            raise ValueError("`bus` deve ser uma instância válida de `MercurioEventBus`.")
        if not isinstance(publish_report, bool):
            raise TypeError("`publish_report` deve ser um booleano explícito (`True` ou `False`).")

        clean_correlation_id = self._validate_identifier(
            correlation_id, field_name="correlation_id"
        )
        clean_project_id = self._validate_identifier(project_id, field_name="project_id")

        raw_history = bus.history(limit=self.max_scan)
        raw_dead_letters = bus.dead_letters(limit=self.max_scan)

        matched_events = [
            (idx, ev)
            for idx, ev in enumerate(raw_history)
            if ev.correlation_id == clean_correlation_id
            and ev.topic != ARIADNE_LINEAGE_TOPIC
        ]
        matched_events.sort(key=lambda pair: (_to_utc_datetime(pair[1].timestamp), pair[0]))

        matched_dead_letters = [
            (idx, dl)
            for idx, dl in enumerate(raw_dead_letters)
            if dl.correlation_id == clean_correlation_id
            and dl.topic != ARIADNE_LINEAGE_TOPIC
        ]
        matched_dead_letters.sort(
            key=lambda pair: (_to_utc_datetime(pair[1].recorded_at), pair[0])
        )

        hops: list[LineageHop] = []
        agents_involved: list[str] = []
        seen_agents: set[str] = set()

        def _register_agent(name: str | None) -> None:
            if name and name not in seen_agents:
                seen_agents.add(name)
                agents_involved.append(name)

        for step_index, (_orig_idx, ev) in enumerate(matched_events):
            source_name = str(ev.source)
            target_name = str(ev.target) if ev.target is not None else None
            _register_agent(source_name)
            _register_agent(target_name)
            hops.append(
                LineageHop(
                    step_index=step_index,
                    event_id=ev.event_id,
                    timestamp=ev.timestamp.isoformat(),
                    source=source_name,
                    target=target_name,
                    topic=ev.topic,
                    priority=str(ev.priority),
                    heimdall_verified=bool(ev.security.heimdall_verified),
                    pii_redacted=bool(ev.security.pii_redacted),
                )
            )

        dead_letter_findings: list[DeadLetterFinding] = []
        for _orig_idx, dl in matched_dead_letters:
            clean_reason = self._sanitize_reason(dl.reason)
            clean_topic = self._sanitize_reason(dl.topic)
            clean_sub = (
                self._sanitize_reason(dl.subscriber_id)
                if dl.subscriber_id is not None
                else None
            )
            if clean_reason.startswith("heimdall_blocked:"):
                _register_agent("heimdall")
            dead_letter_findings.append(
                DeadLetterFinding(
                    event_id=dl.event_id,
                    topic=clean_topic,
                    reason=clean_reason,
                    subscriber_id=clean_sub,
                    recorded_at=dl.recorded_at.isoformat(),
                )
            )

        found = bool(hops or dead_letter_findings)
        root_cause_summary = self._build_root_cause_summary(
            correlation_id=clean_correlation_id,
            hops=hops,
            dead_letters=dead_letter_findings,
            agents_involved=agents_involved,
        )
        mermaid_diagram = self._build_lineage_mermaid(
            correlation_id=clean_correlation_id,
            hops=hops,
            dead_letters=dead_letter_findings,
        )

        event_published = False
        if publish_report:
            if not callable(getattr(bus, "publish", None)):
                raise ValueError("`bus` não suporta publicação assíncrona (`publish`).")
            priority: EventPriority = "high" if dead_letter_findings else "normal"
            event = _build_ariadne_event(
                correlation_id=clean_correlation_id,
                project_id=clean_project_id,
                priority=priority,
                payload={
                    "correlation_id": clean_correlation_id,
                    "found": found,
                    "total_hops": len(hops),
                    "agents_involved": list(agents_involved),
                    "dead_letter_count": len(dead_letter_findings),
                    "root_cause_summary": root_cause_summary,
                    "mermaid_diagram": mermaid_diagram,
                },
                metadata={
                    "agent": ARIADNE_SOURCE,
                    "traced_correlation_id": clean_correlation_id,
                    "has_dead_letters": bool(dead_letter_findings),
                },
            )
            publish_result = await bus.publish(event)
            event_published = bool(publish_result.accepted and not publish_result.blocked)

        report = LineageTraceReport(
            correlation_id=clean_correlation_id,
            project_id=clean_project_id,
            found=found,
            total_hops=len(hops),
            agents_involved=agents_involved,
            hops=hops,
            dead_letters=dead_letter_findings,
            root_cause_summary=root_cause_summary,
            mermaid_diagram=mermaid_diagram,
            event_published=event_published,
        )
        self._recent_traces.append(report)
        return report

    def _compute_sccs_iterative(
        self, nodes: list[str], adj: dict[str, list[str]]
    ) -> list[list[str]]:
        """Computa Componentes Fortemente Conexas (Tarjan iterativo) em ordem determinística."""
        index_counter = 0
        indices: dict[str, int] = {}
        lowlink: dict[str, int] = {}
        on_stack: set[str] = set()
        tarjan_stack: list[str] = []
        sccs: list[list[str]] = []

        for start in nodes:
            if start in indices:
                continue

            indices[start] = lowlink[start] = index_counter
            index_counter += 1
            tarjan_stack.append(start)
            on_stack.add(start)
            call_stack: list[tuple[str, int]] = [(start, 0)]

            while call_stack:
                node, neighbor_pos = call_stack[-1]
                neighbors = adj[node]
                if neighbor_pos < len(neighbors):
                    call_stack[-1] = (node, neighbor_pos + 1)
                    nxt = neighbors[neighbor_pos]
                    if nxt not in indices:
                        indices[nxt] = lowlink[nxt] = index_counter
                        index_counter += 1
                        tarjan_stack.append(nxt)
                        on_stack.add(nxt)
                        call_stack.append((nxt, 0))
                    elif nxt in on_stack:
                        if indices[nxt] < lowlink[node]:
                            lowlink[node] = indices[nxt]
                else:
                    call_stack.pop()
                    if call_stack:
                        parent = call_stack[-1][0]
                        if lowlink[node] < lowlink[parent]:
                            lowlink[parent] = lowlink[node]
                    if lowlink[node] == indices[node]:
                        component: list[str] = []
                        while True:
                            member = tarjan_stack.pop()
                            on_stack.remove(member)
                            component.append(member)
                            if member == node:
                                break
                        component.sort()
                        sccs.append(component)

        sccs.sort(key=lambda comp: comp[0])
        return sccs

    @staticmethod
    def _find_witness_cycle_in_scc(
        component: list[str], adj: dict[str, list[str]]
    ) -> list[str] | None:
        """Garante pelo menos 1 ciclo testemunha curto em O(V+E) para qualquer SCC com >= 2 nós."""
        comp_set = set(component)
        start = component[0]
        queue: deque[list[str]] = deque([[start]])
        visited: set[str] = {start}
        while queue:
            path = queue.popleft()
            curr = path[-1]
            for nxt in adj[curr]:
                if nxt not in comp_set or nxt == curr:
                    continue
                if nxt == start:
                    return [*path, start]
                if nxt not in visited:
                    visited.add(nxt)
                    queue.append([*path, nxt])
        return None

    def _find_cycles_deterministic(
        self, nodes: list[str], adj: dict[str, list[str]]
    ) -> tuple[bool, list[list[str]]]:
        """Detecta ciclos reais sem falso negativo: has_cycles exato via Tarjan + ciclos testemunha."""
        cycles: list[list[str]] = []
        seen_cycles: set[tuple[str, ...]] = set()

        def _record_cycle(cycle: list[str]) -> bool:
            key = tuple(cycle)
            if key not in seen_cycles:
                seen_cycles.add(key)
                cycles.append(cycle)
            return len(cycles) >= self.max_cycles

        has_self_loop = any(node in adj[node] for node in nodes)
        sccs = self._compute_sccs_iterative(nodes, adj)
        cyclic_sccs = [comp for comp in sccs if len(comp) >= 2]
        has_cycles = has_self_loop or bool(cyclic_sccs)

        if not has_cycles:
            return False, []

        # 1. Auto-laços diretos (u -> u)
        for node in nodes:
            if node in adj[node]:
                if _record_cycle([node, node]):
                    return True, sorted(cycles)

        # 2. Ciclos elementares por SCC com orçamento isolado por SCC + testemunha garantida
        for component in cyclic_sccs:
            if len(cycles) >= self.max_cycles:
                break
            comp_set = set(component)
            scc_cycles_before = len(cycles)
            scc_steps = 0
            budget_hit = False

            for idx, start in enumerate(component):
                if budget_hit or len(cycles) >= self.max_cycles:
                    break
                allowed = set(component[idx:])
                path: list[str] = [start]
                in_path: set[str] = {start}
                dfs_stack: list[tuple[str, list[str], int]] = [
                    (
                        start,
                        [
                            nxt
                            for nxt in adj[start]
                            if nxt != start and nxt in comp_set and nxt in allowed
                        ],
                        0,
                    )
                ]

                while dfs_stack:
                    if scc_steps >= DEFAULT_MAX_DFS_STEPS or len(cycles) >= self.max_cycles:
                        budget_hit = True
                        break
                    scc_steps += 1
                    current, neighbors, pos = dfs_stack[-1]
                    if pos >= len(neighbors):
                        dfs_stack.pop()
                        popped = path.pop()
                        in_path.discard(popped)
                        continue

                    dfs_stack[-1] = (current, neighbors, pos + 1)
                    nxt = neighbors[pos]
                    if nxt == start:
                        if _record_cycle([*path, start]):
                            break
                    elif nxt not in in_path:
                        path.append(nxt)
                        in_path.add(nxt)
                        next_neighbors = [
                            candidate
                            for candidate in adj[nxt]
                            if candidate != nxt
                            and candidate in comp_set
                            and (candidate == start or candidate in allowed)
                        ]
                        dfs_stack.append((nxt, next_neighbors, 0))

            if len(cycles) == scc_cycles_before and len(cycles) < self.max_cycles:
                witness = self._find_witness_cycle_in_scc(component, adj)
                if witness is not None:
                    _record_cycle(witness)

        cycles.sort()
        return True, cycles

    def _build_graph_mermaid(
        self,
        *,
        nodes: list[str],
        adj: dict[str, list[str]],
        cycles: list[list[str]],
    ) -> str:
        lines: list[str] = ["flowchart LR"]
        if not nodes:
            lines.append('    empty["Grafo vazio"]')
            return "\n".join(lines)

        cycle_edges: set[tuple[str, str]] = set()
        for cycle in cycles:
            for idx in range(len(cycle) - 1):
                cycle_edges.add((cycle[idx], cycle[idx + 1]))

        node_ids: dict[str, str] = {node: f"n{idx}" for idx, node in enumerate(nodes)}
        for node in nodes:
            safe_label = _sanitize_mermaid_label(node)
            lines.append(f'    {node_ids[node]}["{safe_label}"]')

        for src in nodes:
            for dst in adj[src]:
                src_id = node_ids[src]
                dst_id = node_ids[dst]
                if (src, dst) in cycle_edges:
                    lines.append(f'    {src_id} -. "ciclo" .-> {dst_id}')
                else:
                    lines.append(f"    {src_id} --> {dst_id}")

        return "\n".join(lines)

    def analyze_dependency_graph(
        self,
        edges: dict[str, list[str]],
    ) -> DependencyGraphAnalysis:
        """Analisa um grafo direcionado de dependências detectando ciclos, raízes, folhas e gargalos."""
        if not isinstance(edges, Mapping):
            raise ValueError(
                f"`edges` deve ser um mapeamento `dict[str, list[str]]`; recebido {type(edges).__name__}."
            )

        normalized_sets: dict[str, set[str]] = {}
        all_nodes_set: set[str] = set()

        for raw_src, raw_targets in edges.items():
            clean_src = self._validate_identifier(raw_src, field_name="graph_node")
            all_nodes_set.add(clean_src)
            target_bucket = normalized_sets.setdefault(clean_src, set())

            if isinstance(raw_targets, (str, bytes, bytearray)) or not isinstance(
                raw_targets, Iterable
            ):
                raise ValueError(
                    f"Lista de destinos inválida para o nó '{clean_src}': esperado iterável de nomes de nós."
                )

            for raw_dst in raw_targets:
                clean_dst = self._validate_identifier(raw_dst, field_name="graph_node")
                all_nodes_set.add(clean_dst)
                normalized_sets.setdefault(clean_dst, set())
                target_bucket.add(clean_dst)

        nodes = sorted(all_nodes_set)
        adj: dict[str, list[str]] = {
            node: sorted(normalized_sets.get(node, set())) for node in nodes
        }

        in_degree: dict[str, int] = {node: 0 for node in nodes}
        out_degree: dict[str, int] = {node: len(adj[node]) for node in nodes}
        edge_count = 0

        for src in nodes:
            for dst in adj[src]:
                in_degree[dst] += 1
                edge_count += 1

        root_nodes = [node for node in nodes if in_degree[node] == 0]
        leaf_nodes = [node for node in nodes if out_degree[node] == 0]

        most_connected_node: str | None = None
        if nodes and edge_count > 0:
            most_connected_node = min(
                nodes,
                key=lambda node: (
                    -(in_degree[node] + out_degree[node]),
                    -in_degree[node],
                    node,
                ),
            )

        has_cycles, cycles = self._find_cycles_deterministic(nodes, adj)
        mermaid_diagram = self._build_graph_mermaid(
            nodes=nodes,
            adj=adj,
            cycles=cycles,
        )

        return DependencyGraphAnalysis(
            nodes=nodes,
            edge_count=edge_count,
            has_cycles=has_cycles,
            cycles=cycles,
            root_nodes=root_nodes,
            leaf_nodes=leaf_nodes,
            most_connected_node=most_connected_node,
            mermaid_diagram=mermaid_diagram,
        )

    def recent_traces(self, limit: int = 20) -> list[LineageTraceReport]:
        """Retorna cópias defensivas dos relatórios recentes de rastreamento causal em memória."""
        if not _is_strict_int(limit) or limit < 0:
            raise ValueError("`limit` deve ser um inteiro >= 0.")
        if limit == 0:
            return []
        return [item.model_copy(deep=True) for item in list(self._recent_traces)[-limit:]]

    def health_snapshot(self) -> dict[str, Any]:
        """Snapshot operacional leve do agente ARIADNE."""
        return {
            "agent": ARIADNE_SOURCE,
            "max_scan": self.max_scan,
            "max_cycles": self.max_cycles,
            "traces_recorded": len(self._recent_traces),
            "last_correlation_id": (
                self._recent_traces[-1].correlation_id if self._recent_traces else None
            ),
        }


__all__ = [
    "ARIADNE_LINEAGE_TOPIC",
    "ARIADNE_SOURCE",
    "AriadneAgentProtocol",
    "AriadneLineageAgent",
    "DeadLetterFinding",
    "DependencyGraphAnalysis",
    "LineageHop",
    "LineageTraceReport",
]
