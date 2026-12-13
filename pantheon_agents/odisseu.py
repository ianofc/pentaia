"""ODISSEU — Diretor Estratégico, Formação de Esquadrões & Campanhas DAG do Pantheon IO.

Arquétipo Vingador: **Nick Fury**.
Responsável por transformar objetivos complexos em linguagem natural ou grafos
acíclicos direcionados (DAG) em campanhas executáveis e auditáveis:
- Seleção determinística de esquadrões (`assemble_squad`) mapeando intenções em
  PT-BR e EN aos códigos canônicos reais do Pantheon IO, garantindo guarda
  Zero-Trust `heimdall` sempre que houver ações críticas ou externas.
- Validação estrita de DAG e ordenação topológica em camadas paralelizáveis
  (`stages`) via algoritmo de Kahn, com detecção explícita de ciclos
  (`CyclicDependencyError`), `task_id` duplicado e dependências ausentes.
- Execução real (executores síncronos ou assíncronos registrados por agente) ou
  simulação segura (`dry_run=True`), com política `stop_on_failure` marcando
  tarefas dependentes/restantes como `skipped=True`.
- Blindagem Zero-Trust `HeimdallSanitizer` (`detect_threats` + `sanitize_text` /
  `sanitize_payload`) em `objective`, `action`, `payload` e `project_id`.
- Telemetria de eventos no `MercurioEventBus` (`odisseu.mission.planned` e
  `odisseu.mission.completed`, `source="odisseu"`).
"""

from __future__ import annotations

import asyncio
import copy
import inspect
import math
import re
import time
import unicodedata
from collections import deque
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator

from heimdall.sanitizer import HeimdallSanitizer
from mercurio.bus import EventPriority, MercurioEventBus, PantheonEvent

AgentExecutor = Callable[..., Any | Awaitable[Any]]

_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")
_AGENT_CODE_RE = re.compile(r"^[a-z0-9_-]{1,64}$")
_TASK_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,96}$")

CANONICAL_AGENTS: tuple[str, ...] = (
    "heimdall",
    "iris",
    "mercurio",
    "tas",
    "zios",
    "atena",
    "mnemos",
    "chronos",
    "clio",
    "atlas",
    "temis",
    "orfeu",
    "demeter",
    "hipnos",
    "perseu",
    "argos",
    "thor",
    "prometeu",
    "loki",
    "odisseu",
    "ariadne",
)

_CRITICAL_OR_EXTERNAL_AGENTS: frozenset[str] = frozenset(
    {
        "perseu",
        "atlas",
        "loki",
        "thor",
        "iris",
        "temis",
        "mercurio",
    }
)


@dataclass(frozen=True, slots=True)
class _AgentCapabilityProfile:
    """Perfil determinístico de capacidades e fase tática de um agente do Pantheon IO."""

    code: str
    phase_index: int
    phase_name: str
    default_action: str
    exact_terms: tuple[str, ...]
    prefix_terms: tuple[str, ...] = ()


_AGENT_PROFILES: tuple[_AgentCapabilityProfile, ...] = (
    _AgentCapabilityProfile(
        code="heimdall",
        phase_index=0,
        phase_name="security_gate",
        default_action="enforce_zero_trust_guard",
        exact_terms=(
            "heimdall",
            "zero-trust",
            "zerotrust",
            "firewall",
            "pii",
            "lgpd",
            "gdpr",
            "jwt",
            "rbac",
            "auth",
            "sqli",
            "ssrf",
            "threat",
            "threats",
            "compliance",
            "token",
            "tokens",
            "secret",
            "secrets",
            "segredo",
            "segredos",
            "blindagem",
            "security",
            "audit",
            "auditoria",
        ),
        prefix_terms=(
            "seguranc",
            "sanitiz",
            "autenticac",
            "criptograf",
            "vulnerabil",
            "ameac",
            "proteca",
            "protect",
            "encrypt",
        ),
    ),
    _AgentCapabilityProfile(
        code="temis",
        phase_index=0,
        phase_name="security_gate",
        default_action="evaluate_governance_policy",
        exact_terms=(
            "temis",
            "etica",
            "ethic",
            "ethics",
            "moral",
            "risco",
            "risk",
            "regra",
            "regras",
            "rule",
            "rules",
            "policy",
            "policies",
            "politica",
            "politicas",
        ),
        prefix_terms=(
            "governanc",
            "autonom",
            "aprovac",
            "approv",
            "permiss",
        ),
    ),
    _AgentCapabilityProfile(
        code="iris",
        phase_index=1,
        phase_name="recon_and_ingestion",
        default_action="collect_spectral_signals",
        exact_terms=(
            "iris",
            "sattr",
            "scraping",
            "scrape",
            "crawler",
            "crawl",
            "trend",
            "trends",
            "rss",
            "feed",
            "feeds",
            "radar",
            "osint",
            "news",
            "noticias",
            "noticia",
            "visao",
            "vision",
            "web search",
            "pesquisa web",
        ),
        prefix_terms=(
            "tendenci",
            "colet",
        ),
    ),
    _AgentCapabilityProfile(
        code="argos",
        phase_index=1,
        phase_name="recon_and_ingestion",
        default_action="sense_system_vitals",
        exact_terms=(
            "argos",
            "sensor",
            "sensores",
            "cpu",
            "ram",
            "disco",
            "disk",
            "pressao",
            "pressure",
            "temperatura",
            "temperature",
            "reflexo",
            "reflex",
            "sobrecarga",
            "overload",
        ),
        prefix_terms=(
            "anomali",
            "monitorament",
            "monitoring",
            "observabil",
        ),
    ),
    _AgentCapabilityProfile(
        code="demeter",
        phase_index=1,
        phase_name="recon_and_ingestion",
        default_action="digest_structured_data",
        exact_terms=(
            "demeter",
            "etl",
            "csv",
            "json",
            "jsonl",
            "markdown",
            "chunk",
            "chunking",
            "parse",
            "parsing",
            "planilha",
            "spreadsheet",
            "data pipeline",
            "pipeline de dados",
            "dados",
        ),
        prefix_terms=(
            "ingesta",
            "ingest",
            "digesta",
            "digest",
            "document",
        ),
    ),
    _AgentCapabilityProfile(
        code="orfeu",
        phase_index=1,
        phase_name="recon_and_ingestion",
        default_action="process_audio_voice",
        exact_terms=(
            "orfeu",
            "audio",
            "voz",
            "voice",
            "fala",
            "speech",
            "stt",
            "tts",
            "wav",
            "pcm",
            "podcast",
            "microfone",
            "microphone",
            "sintese vocal",
        ),
        prefix_terms=(
            "transcric",
            "transcrib",
        ),
    ),
    _AgentCapabilityProfile(
        code="ariadne",
        phase_index=1,
        phase_name="recon_and_ingestion",
        default_action="trace_dependency_lineage",
        exact_terms=(
            "ariadne",
            "labirinto",
            "labyrinth",
            "linhagem",
            "lineage",
            "causa raiz",
            "root cause",
            "grafo",
            "graph",
            "impact analysis",
            "analise de impacto",
            "debug",
            "debugging",
            "rota",
            "pathfinding",
            "trace",
        ),
        prefix_terms=(
            "rastreament",
            "dependenci",
            "navegac",
        ),
    ),
    _AgentCapabilityProfile(
        code="tas",
        phase_index=2,
        phase_name="triage_and_strategy",
        default_action="triage_and_rank_signals",
        exact_terms=(
            "tas",
            "triagem",
            "triage",
            "ranking",
            "rank",
            "relevancia",
            "relevance",
            "thalamus",
            "sara",
            "accumbens",
            "filtro semantico",
        ),
        prefix_terms=(
            "recomendac",
            "recommend",
            "personalizac",
            "prioriz",
            "prioritiz",
        ),
    ),
    _AgentCapabilityProfile(
        code="mnemos",
        phase_index=2,
        phase_name="triage_and_strategy",
        default_action="query_persistent_memory",
        exact_terms=(
            "mnemos",
            "memoria",
            "memory",
            "vetor",
            "vetores",
            "vector",
            "vectors",
            "embedding",
            "embeddings",
            "rag",
            "conhecimento",
            "knowledge",
            "historico",
            "history",
            "lembrar",
            "recall",
            "sqlite",
            "pgvector",
        ),
        prefix_terms=(
            "persistenc",
        ),
    ),
    _AgentCapabilityProfile(
        code="zios",
        phase_index=2,
        phase_name="triage_and_strategy",
        default_action="synthesize_proactive_decision",
        exact_terms=(
            "zios",
            "llm",
            "gemini",
            "ia",
            "ai",
            "cerebro",
            "brain",
            "chat",
            "raciocinio",
            "reasoning",
            "sintese",
            "synthesis",
            "decisao",
            "decision",
            "proativo",
            "proactive",
            "auto-evolucao",
            "self-evolution",
            "prompt",
        ),
        prefix_terms=(),
    ),
    _AgentCapabilityProfile(
        code="prometeu",
        phase_index=2,
        phase_name="triage_and_strategy",
        default_action="forge_prototype_artifact",
        exact_terms=(
            "prometeu",
            "scaffold",
            "scaffolding",
            "arquitetura",
            "architecture",
            "forjar",
            "forge",
            "code generation",
            "geracao de codigo",
            "mvp",
        ),
        prefix_terms=(
            "inovac",
            "innovat",
            "prototip",
            "prototyp",
            "refatorac",
            "refactor",
            "experiment",
        ),
    ),
    _AgentCapabilityProfile(
        code="odisseu",
        phase_index=2,
        phase_name="triage_and_strategy",
        default_action="coordinate_campaign_strategy",
        exact_terms=(
            "odisseu",
            "estrategia",
            "strategy",
            "campanha",
            "campaign",
            "esquadrao",
            "squad",
            "dag",
            "roadmap",
            "multi-agente",
            "multi-agent",
            "plano de missao",
            "mission plan",
        ),
        prefix_terms=(
            "orquestrac",
            "orchestrat",
            "coordenac",
            "coordinat",
        ),
    ),
    _AgentCapabilityProfile(
        code="perseu",
        phase_index=3,
        phase_name="execution_and_ops",
        default_action="execute_external_workflow",
        exact_terms=(
            "perseu",
            "acao externa",
            "external action",
            "workflow",
            "workflows",
            "http",
            "webhook",
            "webhooks",
            "api externa",
            "external api",
            "disparo",
            "parceiro",
            "partner",
            "idempotencia",
            "idempotency",
            "pagamento",
            "payment",
            "pedido",
            "order",
        ),
        prefix_terms=(
            "integrac",
            "integrat",
            "automac",
            "automat",
        ),
    ),
    _AgentCapabilityProfile(
        code="atlas",
        phase_index=3,
        phase_name="execution_and_ops",
        default_action="stabilize_infrastructure",
        exact_terms=(
            "atlas",
            "infra",
            "deploy",
            "deployment",
            "docker",
            "container",
            "containers",
            "kubernetes",
            "k8s",
            "sandbox",
            "self-heal",
            "self-healing",
            "autocura",
            "circuit breaker",
            "probe",
            "healthcheck",
            "servidor",
            "server",
            "restart",
        ),
        prefix_terms=(
            "infraestrutur",
            "infrastructur",
            "resilienc",
        ),
    ),
    _AgentCapabilityProfile(
        code="thor",
        phase_index=3,
        phase_name="execution_and_ops",
        default_action="execute_load_benchmark",
        exact_terms=(
            "thor",
            "carga",
            "load test",
            "stress",
            "benchmark",
            "throughput",
            "performance",
            "desempenho",
            "forca bruta",
            "burst",
            "paralelo",
            "parallel",
            "pico",
            "spike",
            "alta demanda",
            "high load",
            "escala",
            "scale",
        ),
        prefix_terms=(),
    ),
    _AgentCapabilityProfile(
        code="loki",
        phase_index=3,
        phase_name="execution_and_ops",
        default_action="run_chaos_experiment",
        exact_terms=(
            "loki",
            "caos",
            "chaos",
            "red-team",
            "red team",
            "adversarial",
            "fuzz",
            "fuzzing",
            "fault injection",
            "injecao de falha",
            "pentest",
            "ataque",
            "attack",
            "simulacao de falha",
            "failure simulation",
            "sabotagem",
            "edge case",
        ),
        prefix_terms=(),
    ),
    _AgentCapabilityProfile(
        code="mercurio",
        phase_index=3,
        phase_name="execution_and_ops",
        default_action="broadcast_mission_events",
        exact_terms=(
            "mercurio",
            "evento",
            "eventos",
            "event",
            "events",
            "pubsub",
            "pub/sub",
            "barramento",
            "bus",
            "mensageria",
            "messaging",
            "broadcast",
            "alerta",
            "alertas",
            "alert",
            "alerts",
            "fila",
            "queue",
            "redis",
            "dispatch",
        ),
        prefix_terms=(
            "notificac",
            "notificat",
            "distribuic",
        ),
    ),
    _AgentCapabilityProfile(
        code="atena",
        phase_index=4,
        phase_name="verification_and_closure",
        default_action="run_quality_verification",
        exact_terms=(
            "atena",
            "teste",
            "testes",
            "test",
            "tests",
            "pytest",
            "qa",
            "qualidade",
            "quality",
            "regressao",
            "regression",
            "cobertura",
            "coverage",
            "spec",
            "contrato",
            "contract",
        ),
        prefix_terms=(
            "validac",
            "verificac",
            "verify",
        ),
    ),
    _AgentCapabilityProfile(
        code="chronos",
        phase_index=4,
        phase_name="verification_and_closure",
        default_action="audit_telemetry_finops",
        exact_terms=(
            "chronos",
            "telemetria",
            "telemetry",
            "finops",
            "custo",
            "custos",
            "cost",
            "costs",
            "orcamento",
            "budget",
            "latencia",
            "latency",
            "slo",
            "sla",
            "tracing",
            "metrica",
            "metricas",
            "metric",
            "metrics",
            "doctor",
            "diagnostico",
            "cron",
            "schedule",
        ),
        prefix_terms=(
            "agendament",
        ),
    ),
    _AgentCapabilityProfile(
        code="hipnos",
        phase_index=4,
        phase_name="verification_and_closure",
        default_action="consolidate_and_prune_state",
        exact_terms=(
            "hipnos",
            "sono",
            "sleep",
            "poda",
            "pruning",
            "limpeza",
            "cleanup",
            "garbage",
            "otimizacao noturna",
        ),
        prefix_terms=(
            "consolidac",
            "compactac",
            "manutenc",
            "maintenanc",
        ),
    ),
    _AgentCapabilityProfile(
        code="clio",
        phase_index=4,
        phase_name="verification_and_closure",
        default_action="publish_mission_report",
        exact_terms=(
            "clio",
            "docs",
            "readme",
            "changelog",
            "relatorio",
            "relatorios",
            "report",
            "reports",
            "manual",
            "ata",
            "narrativa",
            "resumo executivo",
            "executive summary",
        ),
        prefix_terms=(
            "documentac",
            "especificac",
        ),
    ),
)

_PROFILE_BY_CODE: dict[str, _AgentCapabilityProfile] = {
    profile.code: profile for profile in _AGENT_PROFILES
}

_CRITICAL_EXTERNAL_EXACT_TERMS: tuple[str, ...] = (
    "external",
    "producao",
    "production",
    "deploy",
    "deployment",
    "webhook",
    "webhooks",
    "http",
    "https",
    "api",
    "delete",
    "deletar",
    "excluir",
    "remover",
    "pagamento",
    "payment",
    "pix",
    "database",
    "db",
    "credencial",
    "credential",
    "segredo",
    "secret",
    "token",
    "auth",
    "pii",
    "lgpd",
    "gdpr",
    "critico",
    "critica",
    "critical",
    "ataque",
    "attack",
    "caos",
    "chaos",
    "pentest",
    "red-team",
    "red team",
    "publicar",
    "publish",
    "parceiro",
    "partner",
    "servidor",
    "server",
    "sandbox",
    "cliente",
    "customer",
)

_CRITICAL_EXTERNAL_PREFIX_TERMS: tuple[str, ...] = (
    "extern",
    "migrac",
    "transfer",
    "envi",
)


def _compile_term_patterns(
    exact_terms: tuple[str, ...],
    prefix_terms: tuple[str, ...],
) -> tuple[re.Pattern[str], ...]:
    patterns: list[re.Pattern[str]] = []
    for term in exact_terms:
        escaped = re.escape(term)
        patterns.append(re.compile(rf"(?<![a-z0-9]){escaped}(?![a-z0-9])"))
    for prefix in prefix_terms:
        escaped = re.escape(prefix)
        patterns.append(re.compile(rf"(?<![a-z0-9]){escaped}[a-z0-9_-]*"))
    return tuple(patterns)


_COMPILED_AGENT_PATTERNS: dict[str, tuple[re.Pattern[str], ...]] = {
    profile.code: _compile_term_patterns(profile.exact_terms, profile.prefix_terms)
    for profile in _AGENT_PROFILES
}

_COMPILED_CRITICAL_PATTERNS: tuple[re.Pattern[str], ...] = _compile_term_patterns(
    _CRITICAL_EXTERNAL_EXACT_TERMS,
    _CRITICAL_EXTERNAL_PREFIX_TERMS,
)


class CyclicDependencyError(ValueError):
    """Exceção levantada quando o grafo de tarefas da campanha possui um ciclo."""


class MissionTask(BaseModel):
    """Unidade atômica de execução em uma campanha DAG coordenada por ODISSEU."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    task_id: str = Field(..., min_length=1, max_length=96)
    agent_code: str = Field(..., min_length=1, max_length=64)
    action: str = Field(..., min_length=1, max_length=256)
    depends_on: list[str] = Field(default_factory=list)
    payload: dict[str, Any] = Field(default_factory=dict)

    @field_validator("task_id")
    @classmethod
    def _validate_task_id(cls, value: str) -> str:
        clean = _CONTROL_CHAR_RE.sub("", value).strip()
        if not clean or ".." in clean or not _TASK_ID_RE.match(clean):
            raise ValueError(
                f"task_id inválido '{value}': use 1-96 caracteres [A-Za-z0-9_.:-] sem path traversal."
            )
        return clean

    @field_validator("agent_code")
    @classmethod
    def _validate_agent_code(cls, value: str) -> str:
        clean = _CONTROL_CHAR_RE.sub("", value).strip().lower()
        if not clean or not _AGENT_CODE_RE.match(clean):
            raise ValueError(
                f"agent_code inválido '{value}': use 1-64 caracteres minúsculos [a-z0-9_-]."
            )
        return clean

    @field_validator("action")
    @classmethod
    def _validate_action(cls, value: str) -> str:
        clean = _CONTROL_CHAR_RE.sub("", value).strip()
        if not clean:
            raise ValueError("action não pode ser vazio.")
        return clean

    @field_validator("depends_on")
    @classmethod
    def _validate_depends_on(cls, values: list[str]) -> list[str]:
        normalized: list[str] = []
        seen: set[str] = set()
        for raw_dep in values:
            if not isinstance(raw_dep, str):
                raise ValueError("Cada item em depends_on deve ser uma string.")
            dep = _CONTROL_CHAR_RE.sub("", raw_dep).strip()
            if not dep:
                raise ValueError("depends_on não pode conter identificador vazio.")
            if dep not in seen:
                seen.add(dep)
                normalized.append(dep)
        return normalized


class MissionPlan(BaseModel):
    """Plano estratégico de campanha DAG ordenado topologicamente em camadas paralelizáveis."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    mission_id: str = Field(..., min_length=1)
    objective: str = Field(..., min_length=1)
    project_id: str = Field(..., min_length=1)
    correlation_id: str = Field(..., min_length=8)
    selected_squad: list[str]
    execution_order: list[str]
    stages: list[list[str]]
    tasks: list[MissionTask]
    event_published: bool = False


class MissionTaskOutcome(BaseModel):
    """Resultado individual da execução de uma `MissionTask` dentro da campanha."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    task_id: str = Field(..., min_length=1)
    agent_code: str = Field(..., min_length=1)
    succeeded: bool
    skipped: bool = False
    output: Any = None
    error: str | None = None
    duration_ms: float = Field(default=0.0, ge=0.0)


class MissionExecutionReport(BaseModel):
    """Relatório consolidado da execução de uma campanha DAG de ODISSEU."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    mission_id: str = Field(..., min_length=1)
    project_id: str = Field(..., min_length=1)
    correlation_id: str = Field(..., min_length=8)
    dry_run: bool
    succeeded: bool
    total_tasks: int = Field(..., ge=0)
    completed_tasks: int = Field(..., ge=0)
    failed_tasks: int = Field(..., ge=0)
    skipped_tasks: int = Field(..., ge=0)
    outcomes: list[MissionTaskOutcome]
    duration_ms: float = Field(..., ge=0.0)
    event_published: bool = False


@runtime_checkable
class OdisseuAgentProtocol(Protocol):
    """Interface formal do agente ODISSEU (Diretor Estratégico & Campanhas DAG)."""

    def assemble_squad(self, objective: str) -> list[str]: ...

    async def plan_mission(
        self,
        objective: str,
        tasks: list[MissionTask] | None = None,
        *,
        project_id: str = "pantheon-io",
        bus: MercurioEventBus | None = None,
        correlation_id: str | None = None,
    ) -> MissionPlan: ...

    async def execute_mission(
        self,
        plan: MissionPlan,
        *,
        dry_run: bool = False,
        stop_on_failure: bool = True,
        bus: MercurioEventBus | None = None,
    ) -> MissionExecutionReport: ...


def _fold_text(text: str) -> str:
    """Normaliza acentos e caixa para correspondência determinística PT-BR/EN."""
    decomposed = unicodedata.normalize("NFKD", text)
    ascii_only = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return ascii_only.lower()


def _neutralize_error_text(raw: str, sanitizer: HeimdallSanitizer) -> str:
    """Sanitiza mensagens de erro para evitar vazamento de PII ou tokens de injeção (fail-closed)."""
    cleaned = _CONTROL_CHAR_RE.sub("", str(raw or "")).strip()
    cleaned, _ = sanitizer.sanitize_text(cleaned)
    if sanitizer.detect_threats(cleaned, path="error"):
        cleaned = re.sub(
            r"""(?i)(drop|truncate|delete|union|select|script|['"]?\s*or\s+['"]?1['"]?\s*=\s*['"]?1|\.\./|\.\.\\|\.\.|;\s*--|;|\$where|\$ne)""",
            "[redacted]",
            cleaned,
        )
    if cleaned and sanitizer.detect_threats(cleaned, path="error"):
        return "execution_error_redacted"
    return cleaned[:300] or "execution_error"


def _build_odisseu_event(
    *,
    topic: str,
    priority: EventPriority,
    project_id: str,
    correlation_id: str,
    payload: dict[str, Any],
    metadata: dict[str, Any],
) -> PantheonEvent:
    """Constrói `PantheonEvent` canônico com `source='odisseu'`."""
    return PantheonEvent(
        source="odisseu",
        topic=topic,
        priority=priority,
        project_id=project_id,
        correlation_id=correlation_id,
        payload=payload,
        metadata=metadata,
    )


def _topological_sort_kahn(
    tasks: list[MissionTask],
) -> tuple[list[str], list[list[str]], dict[str, MissionTask]]:
    """Valida o DAG e computa ordem topológica e camadas paralelizáveis via algoritmo de Kahn."""
    if not tasks:
        raise ValueError("A campanha deve conter pelo menos uma tarefa.")

    task_map: dict[str, MissionTask] = {}
    order_index: dict[str, int] = {}
    for idx, task in enumerate(tasks):
        if task.task_id in task_map:
            raise ValueError(f"task_id duplicado na campanha: '{task.task_id}'.")
        task_map[task.task_id] = task
        order_index[task.task_id] = idx

    in_degree: dict[str, int] = {tid: 0 for tid in task_map}
    dependents: dict[str, list[str]] = {tid: [] for tid in task_map}

    for task in tasks:
        for dep in task.depends_on:
            if dep not in task_map:
                raise ValueError(
                    f"Dependência desconhecida '{dep}' referenciada pela tarefa '{task.task_id}'."
                )
            dependents[dep].append(task.task_id)
            in_degree[task.task_id] += 1

    current_stage = [tid for tid in task_map if in_degree[tid] == 0]
    stages: list[list[str]] = []
    execution_order: list[str] = []

    while current_stage:
        stages.append(list(current_stage))
        execution_order.extend(current_stage)
        next_candidates: list[str] = []
        for tid in current_stage:
            for child in dependents[tid]:
                in_degree[child] -= 1
                if in_degree[child] == 0:
                    next_candidates.append(child)
        next_candidates.sort(key=lambda item: order_index[item])
        current_stage = next_candidates

    if len(execution_order) != len(task_map):
        cycle_nodes = [tid for tid in task_map if in_degree[tid] > 0]
        raise CyclicDependencyError(
            f"Ciclo detectado no DAG da campanha envolvendo as tarefas: {', '.join(cycle_nodes)}."
        )

    return execution_order, stages, task_map


def _invoke_executor(
    executor: AgentExecutor,
    task: MissionTask,
    context: dict[str, Any],
) -> Any:
    """Invoca o executor registrado adaptando assinaturas sem nunca capturar erros do próprio executor."""
    try:
        sig: inspect.Signature | None = inspect.signature(executor)
    except (TypeError, ValueError):
        sig = None

    if sig is None:
        return executor(task)

    positional = [
        param
        for param in sig.parameters.values()
        if param.kind
        in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
    ]
    has_varargs = any(
        param.kind == inspect.Parameter.VAR_POSITIONAL for param in sig.parameters.values()
    )
    param_names = [param.name for param in positional]

    if len(param_names) >= 2 and param_names[0] == "action" and param_names[1] == "payload":
        return executor(task.action, task.payload)
    if len(positional) >= 2:
        return executor(task, context)
    if len(positional) == 1 or has_varargs:
        return executor(task)
    return executor()


class OdisseuStrategistAgent:
    """Agente ODISSEU: estrategista de esquadrões e executor de campanhas DAG do Pantheon IO."""

    def __init__(
        self,
        *,
        bus: MercurioEventBus | None = None,
        sanitizer: HeimdallSanitizer | None = None,
        max_history: int = 200,
    ) -> None:
        if isinstance(max_history, bool) or not isinstance(max_history, int) or max_history < 1:
            raise ValueError("max_history deve ser um inteiro >= 1.")
        self.bus: MercurioEventBus | None = bus
        self.sanitizer: HeimdallSanitizer = sanitizer or HeimdallSanitizer()
        self._executors: dict[str, AgentExecutor] = {}
        self._plans: deque[MissionPlan] = deque(maxlen=max_history)
        self._reports: deque[MissionExecutionReport] = deque(maxlen=max_history)

    def register_agent_executor(self, agent_code: str, fn: Callable[..., Any]) -> None:
        """Registra um executor síncrono ou assíncrono para um código de agente."""
        if not isinstance(agent_code, str):
            raise ValueError("agent_code deve ser uma string.")
        normalized = _CONTROL_CHAR_RE.sub("", agent_code).strip().lower()
        if not normalized or not _AGENT_CODE_RE.match(normalized):
            raise ValueError(
                f"agent_code inválido '{agent_code}': use 1-64 caracteres minúsculos [a-z0-9_-]."
            )
        if not callable(fn):
            raise TypeError(f"Executor para '{normalized}' deve ser chamável (callable).")
        self._executors[normalized] = fn

    def unregister_agent_executor(self, agent_code: str) -> bool:
        """Remove um executor previamente registrado para o agente informado."""
        if not isinstance(agent_code, str):
            return False
        normalized = _CONTROL_CHAR_RE.sub("", agent_code).strip().lower()
        return self._executors.pop(normalized, None) is not None

    def registered_agents(self) -> list[str]:
        """Lista os códigos de agentes que possuem executor registrado."""
        return sorted(self._executors.keys())

    def _sanitize_text_field(self, value: str, *, field_name: str) -> str:
        if not isinstance(value, str):
            raise ValueError(f"{field_name} deve ser uma string.")
        cleaned = _CONTROL_CHAR_RE.sub("", value).strip()
        if not cleaned:
            raise ValueError(f"{field_name} não pode ser vazio.")
        threats = self.sanitizer.detect_threats(cleaned, path=field_name)
        if threats:
            raise ValueError(
                f"{field_name} contém padrão bloqueado pelo Heimdall: {', '.join(threats)}."
            )
        sanitized, _ = self.sanitizer.sanitize_text(cleaned)
        return sanitized

    def _sanitize_task(self, task: MissionTask) -> MissionTask:
        if not isinstance(task, MissionTask):
            raise TypeError(
                f"Cada item da campanha deve ser uma instância de MissionTask; recebido {type(task).__name__}."
            )
        task_id_threats = self.sanitizer.detect_threats(task.task_id, path="task_id")
        if task_id_threats:
            raise ValueError(
                f"task_id '{task.task_id}' bloqueado pelo Heimdall: {', '.join(task_id_threats)}."
            )
        _, task_id_pii = self.sanitizer.sanitize_text(task.task_id)
        if task_id_pii:
            raise ValueError(
                f"task_id contém PII não permitido pelo Heimdall ({', '.join(task_id_pii)})."
            )
        _, agent_code_pii = self.sanitizer.sanitize_text(task.agent_code)
        if agent_code_pii:
            raise ValueError(
                f"agent_code contém PII não permitido pelo Heimdall ({', '.join(agent_code_pii)})."
            )

        clean_action = self._sanitize_text_field(task.action, field_name=f"task.{task.task_id}.action")

        payload_report = self.sanitizer.sanitize_payload(task.payload)
        if payload_report.blocked:
            raise ValueError(
                f"Payload da tarefa '{task.task_id}' bloqueado pelo Heimdall: "
                f"{', '.join(payload_report.block_reasons)}."
            )

        return MissionTask(
            task_id=task.task_id,
            agent_code=task.agent_code,
            action=clean_action,
            depends_on=list(task.depends_on),
            payload=dict(payload_report.sanitized_data),
        )

    def _sanitize_output(
        self,
        output: Any,
        *,
        _seen: set[int] | None = None,
        _depth: int = 0,
    ) -> Any:
        """Sanitiza recursivamente saídas de executores bloqueando ameaças e floats não-finitos."""
        if _depth > 32:
            return "[max_depth_reached]"
        if output is None or isinstance(output, bool) or isinstance(output, int):
            return output
        if isinstance(output, float):
            if not math.isfinite(output):
                raise ValueError("Saída do executor contém número float não-finito (NaN/Inf).")
            return output
        if isinstance(output, str):
            threats = self.sanitizer.detect_threats(output, path="output")
            if threats:
                raise ValueError(
                    f"Saída do executor bloqueada pelo Heimdall: {', '.join(threats)}."
                )
            sanitized, _ = self.sanitizer.sanitize_text(output)
            return sanitized

        seen = _seen if _seen is not None else set()
        obj_id = id(output)
        if obj_id in seen:
            return "[cyclic_ref]"

        if isinstance(output, Mapping):
            seen.add(obj_id)
            try:
                plain: dict[str, Any] = {}
                for k, v in output.items():
                    key_str = str(k)
                    key_threats = self.sanitizer.detect_threats({key_str: ""}, path="output.key")
                    if key_threats:
                        raise ValueError(
                            f"Chave de saída bloqueada pelo Heimdall: {', '.join(key_threats)}."
                        )
                    safe_key, _ = self.sanitizer.sanitize_text(key_str)
                    plain[safe_key] = self._sanitize_output(v, _seen=seen, _depth=_depth + 1)
                report = self.sanitizer.sanitize_payload(plain)
                if report.blocked:
                    raise ValueError(
                        f"Saída do executor bloqueada pelo Heimdall: {', '.join(report.block_reasons)}."
                    )
                return dict(report.sanitized_data)
            finally:
                seen.discard(obj_id)

        if isinstance(output, (list, tuple, set, frozenset)):
            seen.add(obj_id)
            try:
                items = sorted(output, key=str) if isinstance(output, (set, frozenset)) else output
                return [
                    self._sanitize_output(item, _seen=seen, _depth=_depth + 1)
                    for item in items
                ]
            finally:
                seen.discard(obj_id)

        return output

    def _has_critical_or_external_intent(self, folded_objective: str, agents: list[str]) -> bool:
        if any(code in _CRITICAL_OR_EXTERNAL_AGENTS for code in agents):
            return True
        return any(pattern.search(folded_objective) for pattern in _COMPILED_CRITICAL_PATTERNS)

    def assemble_squad(self, objective: str) -> list[str]:
        """Seleciona determinísticamente o esquadrão Pantheon IO adequado ao objetivo."""
        sanitized_objective = self._sanitize_text_field(objective, field_name="objective")
        folded = _fold_text(sanitized_objective)

        scores: dict[str, int] = {}
        for profile in _AGENT_PROFILES:
            hits = sum(
                1 for pattern in _COMPILED_AGENT_PATTERNS[profile.code] if pattern.search(folded)
            )
            if hits > 0:
                scores[profile.code] = hits

        if not scores:
            selected = ["odisseu", "zios"]
        else:
            canonical_rank = {code: idx for idx, code in enumerate(CANONICAL_AGENTS)}
            selected = sorted(
                scores.keys(),
                key=lambda code: (-scores[code], canonical_rank[code]),
            )

        requires_heimdall = self._has_critical_or_external_intent(folded, selected) or not scores
        if requires_heimdall and "heimdall" not in selected:
            selected = ["heimdall", *selected]
        elif requires_heimdall and "heimdall" in selected and selected[0] != "heimdall":
            selected = ["heimdall", *[code for code in selected if code != "heimdall"]]

        return selected

    def _build_default_tasks(self, objective: str, squad: list[str]) -> list[MissionTask]:
        """Sintetiza um DAG tático em camadas paralelizáveis para o esquadrão selecionado."""
        phases: dict[int, list[str]] = {}
        for agent_code in squad:
            profile = _PROFILE_BY_CODE.get(agent_code)
            phase_idx = profile.phase_index if profile is not None else 2
            phases.setdefault(phase_idx, []).append(agent_code)

        tasks: list[MissionTask] = []
        previous_stage_ids: list[str] = []

        for phase_idx in sorted(phases.keys()):
            stage_task_ids: list[str] = []
            for agent_code in phases[phase_idx]:
                profile = _PROFILE_BY_CODE.get(agent_code)
                action = profile.default_action if profile is not None else f"execute_{agent_code}"
                phase_name = profile.phase_name if profile is not None else "triage_and_strategy"
                task_id = f"task-{agent_code}"
                tasks.append(
                    MissionTask(
                        task_id=task_id,
                        agent_code=agent_code,
                        action=action,
                        depends_on=list(previous_stage_ids),
                        payload={
                            "objective": objective,
                            "phase": phase_name,
                        },
                    )
                )
                stage_task_ids.append(task_id)
            previous_stage_ids = stage_task_ids

        return tasks

    async def plan_mission(
        self,
        objective: str,
        tasks: list[MissionTask] | None = None,
        *,
        project_id: str = "pantheon-io",
        bus: MercurioEventBus | None = None,
        correlation_id: str | None = None,
    ) -> MissionPlan:
        """Planeja e valida uma campanha DAG, selecionando esquadrão e publicando evento no Mercúrio."""
        sanitized_objective = self._sanitize_text_field(objective, field_name="objective")
        clean_project = self._sanitize_text_field(project_id, field_name="project_id")

        if correlation_id is not None:
            clean_corr = self._sanitize_text_field(correlation_id, field_name="correlation_id")
            if len(clean_corr) < 8:
                raise ValueError("correlation_id deve ter pelo menos 8 caracteres.")
        else:
            clean_corr = f"corr-{uuid4().hex[:12]}"

        if tasks is None:
            selected_squad = self.assemble_squad(sanitized_objective)
            raw_tasks = self._build_default_tasks(sanitized_objective, selected_squad)
            sanitized_tasks = [self._sanitize_task(task) for task in raw_tasks]
        else:
            if not tasks:
                raise ValueError("A lista de tarefas (tasks) não pode ser vazia.")
            sanitized_tasks = [self._sanitize_task(task) for task in tasks]
            seen_agents: list[str] = []
            for task in sanitized_tasks:
                if task.agent_code not in seen_agents:
                    seen_agents.append(task.agent_code)
            selected_squad = seen_agents

        execution_order, stages, _ = _topological_sort_kahn(sanitized_tasks)
        mission_id = f"msn-{uuid4().hex[:12]}"

        active_bus = bus if bus is not None else self.bus
        event_published = False

        if active_bus is not None:
            event = _build_odisseu_event(
                topic="odisseu.mission.planned",
                priority="normal",
                project_id=clean_project,
                correlation_id=clean_corr,
                payload={
                    "mission_id": mission_id,
                    "objective": sanitized_objective,
                    "selected_squad": list(selected_squad),
                    "execution_order": list(execution_order),
                    "stages": [list(stage) for stage in stages],
                    "task_count": len(sanitized_tasks),
                },
                metadata={
                    "agent": "odisseu",
                    "archetype": "strategist",
                    "stage_count": len(stages),
                },
            )
            publish_result = await active_bus.publish(event)
            event_published = bool(publish_result.accepted and not publish_result.blocked)

        plan = MissionPlan(
            mission_id=mission_id,
            objective=sanitized_objective,
            project_id=clean_project,
            correlation_id=clean_corr,
            selected_squad=selected_squad,
            execution_order=execution_order,
            stages=stages,
            tasks=sanitized_tasks,
            event_published=event_published,
        )
        self._plans.append(plan)
        return plan

    async def _run_single_task(
        self,
        task: MissionTask,
        *,
        mission_id: str,
        project_id: str,
        correlation_id: str,
        dry_run: bool,
        previous_outputs: dict[str, Any],
    ) -> MissionTaskOutcome:
        task_started = time.perf_counter()

        if dry_run:
            elapsed = round((time.perf_counter() - task_started) * 1000.0, 3)
            return MissionTaskOutcome(
                task_id=task.task_id,
                agent_code=task.agent_code,
                succeeded=True,
                skipped=False,
                output={
                    "dry_run": True,
                    "agent_code": task.agent_code,
                    "action": task.action,
                    "payload": dict(task.payload),
                },
                error=None,
                duration_ms=elapsed,
            )

        executor = self._executors.get(task.agent_code)
        if executor is None:
            elapsed = round((time.perf_counter() - task_started) * 1000.0, 3)
            return MissionTaskOutcome(
                task_id=task.task_id,
                agent_code=task.agent_code,
                succeeded=False,
                skipped=False,
                output=None,
                error=f"Nenhum executor registrado para o agente '{task.agent_code}'.",
                duration_ms=elapsed,
            )

        try:
            isolated_prev = copy.deepcopy(previous_outputs)
        except Exception:
            isolated_prev = dict(previous_outputs)

        context: dict[str, Any] = {
            "mission_id": mission_id,
            "project_id": project_id,
            "correlation_id": correlation_id,
            "previous_outputs": isolated_prev,
        }

        try:
            raw_output = _invoke_executor(executor, task, context)
            if inspect.isawaitable(raw_output):
                raw_output = await raw_output
            safe_output = self._sanitize_output(raw_output)
            elapsed = round((time.perf_counter() - task_started) * 1000.0, 3)
            return MissionTaskOutcome(
                task_id=task.task_id,
                agent_code=task.agent_code,
                succeeded=True,
                skipped=False,
                output=safe_output,
                error=None,
                duration_ms=elapsed,
            )
        except Exception as exc:
            elapsed = round((time.perf_counter() - task_started) * 1000.0, 3)
            safe_err = _neutralize_error_text(f"{type(exc).__name__}: {exc}", self.sanitizer)
            return MissionTaskOutcome(
                task_id=task.task_id,
                agent_code=task.agent_code,
                succeeded=False,
                skipped=False,
                output=None,
                error=safe_err,
                duration_ms=elapsed,
            )

    async def execute_mission(
        self,
        plan: MissionPlan,
        *,
        dry_run: bool = False,
        stop_on_failure: bool = True,
        bus: MercurioEventBus | None = None,
    ) -> MissionExecutionReport:
        """Executa uma campanha DAG respeitando camadas topológicas, Heimdall e `stop_on_failure`."""
        if not isinstance(plan, MissionPlan):
            raise TypeError(
                f"plan deve ser uma instância de MissionPlan; recebido {type(plan).__name__}."
            )
        clean_mission_id = self._sanitize_text_field(plan.mission_id, field_name="mission_id")
        self._sanitize_text_field(plan.objective, field_name="objective")
        clean_project = self._sanitize_text_field(plan.project_id, field_name="project_id")
        clean_corr = self._sanitize_text_field(plan.correlation_id, field_name="correlation_id")
        if len(clean_corr) < 8:
            raise ValueError("correlation_id deve ter pelo menos 8 caracteres.")

        sanitized_tasks = [self._sanitize_task(task) for task in plan.tasks]
        _, stages, task_map = _topological_sort_kahn(sanitized_tasks)

        started_at = time.perf_counter()
        outcomes: list[MissionTaskOutcome] = []
        outputs_by_task: dict[str, Any] = {}
        failed_or_skipped: set[str] = set()
        halted = False

        for stage in stages:
            if stop_on_failure:
                for task_id in stage:
                    task = task_map[task_id]
                    if halted or any(dep in failed_or_skipped for dep in task.depends_on):
                        failed_or_skipped.add(task.task_id)
                        outcomes.append(
                            MissionTaskOutcome(
                                task_id=task.task_id,
                                agent_code=task.agent_code,
                                succeeded=False,
                                skipped=True,
                                output=None,
                                error="Tarefa ignorada devido a falha anterior na campanha (stop_on_failure=True).",
                                duration_ms=0.0,
                            )
                        )
                        continue

                    outcome = await self._run_single_task(
                        task,
                        mission_id=clean_mission_id,
                        project_id=clean_project,
                        correlation_id=clean_corr,
                        dry_run=dry_run,
                        previous_outputs=outputs_by_task,
                    )
                    outcomes.append(outcome)
                    if outcome.succeeded:
                        outputs_by_task[task.task_id] = outcome.output
                    else:
                        failed_or_skipped.add(task.task_id)
                        halted = True
            else:
                runnable_tasks: list[MissionTask] = []
                stage_skipped: dict[str, MissionTaskOutcome] = {}

                for task_id in stage:
                    task = task_map[task_id]
                    blocking_deps = [dep for dep in task.depends_on if dep in failed_or_skipped]
                    if blocking_deps:
                        failed_or_skipped.add(task.task_id)
                        stage_skipped[task.task_id] = MissionTaskOutcome(
                            task_id=task.task_id,
                            agent_code=task.agent_code,
                            succeeded=False,
                            skipped=True,
                            output=None,
                            error=(
                                "Tarefa ignorada devido a dependência falha/ignorada: "
                                f"{', '.join(blocking_deps)}."
                            ),
                            duration_ms=0.0,
                        )
                    else:
                        runnable_tasks.append(task)

                ran_outcomes = await asyncio.gather(
                    *(
                        self._run_single_task(
                            task,
                            mission_id=clean_mission_id,
                            project_id=clean_project,
                            correlation_id=clean_corr,
                            dry_run=dry_run,
                            previous_outputs=outputs_by_task,
                        )
                        for task in runnable_tasks
                    )
                )
                ran_by_id = {item.task_id: item for item in ran_outcomes}

                for task_id in stage:
                    outcome = stage_skipped.get(task_id) or ran_by_id[task_id]
                    outcomes.append(outcome)
                    if outcome.succeeded and not outcome.skipped:
                        outputs_by_task[outcome.task_id] = outcome.output
                    else:
                        failed_or_skipped.add(outcome.task_id)

        total_duration_ms = round((time.perf_counter() - started_at) * 1000.0, 3)
        total_tasks = len(sanitized_tasks)
        completed_tasks = sum(1 for item in outcomes if item.succeeded and not item.skipped)
        failed_tasks = sum(1 for item in outcomes if not item.succeeded and not item.skipped)
        skipped_tasks = sum(1 for item in outcomes if item.skipped)
        mission_succeeded = (
            failed_tasks == 0 and skipped_tasks == 0 and completed_tasks == total_tasks
        )

        active_bus = bus if bus is not None else self.bus
        event_published = False

        if active_bus is not None:
            event = _build_odisseu_event(
                topic="odisseu.mission.completed",
                priority="normal" if mission_succeeded else "high",
                project_id=clean_project,
                correlation_id=clean_corr,
                payload={
                    "mission_id": clean_mission_id,
                    "dry_run": dry_run,
                    "succeeded": mission_succeeded,
                    "total_tasks": total_tasks,
                    "completed_tasks": completed_tasks,
                    "failed_tasks": failed_tasks,
                    "skipped_tasks": skipped_tasks,
                    "duration_ms": total_duration_ms,
                    "outcomes": [
                        {
                            "task_id": item.task_id,
                            "agent_code": item.agent_code,
                            "succeeded": item.succeeded,
                            "skipped": item.skipped,
                            "duration_ms": item.duration_ms,
                        }
                        for item in outcomes
                    ],
                },
                metadata={
                    "agent": "odisseu",
                    "dry_run": dry_run,
                    "stop_on_failure": stop_on_failure,
                },
            )
            publish_result = await active_bus.publish(event)
            event_published = bool(publish_result.accepted and not publish_result.blocked)

        report = MissionExecutionReport(
            mission_id=clean_mission_id,
            project_id=clean_project,
            correlation_id=clean_corr,
            dry_run=dry_run,
            succeeded=mission_succeeded,
            total_tasks=total_tasks,
            completed_tasks=completed_tasks,
            failed_tasks=failed_tasks,
            skipped_tasks=skipped_tasks,
            outcomes=outcomes,
            duration_ms=total_duration_ms,
            event_published=event_published,
        )
        self._reports.append(report)
        return report

    def recent_plans(self, limit: int = 50) -> list[MissionPlan]:
        """Retorna cópias defensivas dos planos recentes armazenados no histórico circular."""
        if isinstance(limit, bool) or not isinstance(limit, int):
            raise ValueError("limit deve ser um inteiro.")
        if limit <= 0:
            return []
        return [item.model_copy(deep=True) for item in list(self._plans)[-limit:]]

    def recent_reports(self, limit: int = 50) -> list[MissionExecutionReport]:
        """Retorna cópias defensivas dos relatórios recentes de execução."""
        if isinstance(limit, bool) or not isinstance(limit, int):
            raise ValueError("limit deve ser um inteiro.")
        if limit <= 0:
            return []
        return [item.model_copy(deep=True) for item in list(self._reports)[-limit:]]


__all__ = [
    "CANONICAL_AGENTS",
    "CyclicDependencyError",
    "MissionExecutionReport",
    "MissionPlan",
    "MissionTask",
    "MissionTaskOutcome",
    "OdisseuAgentProtocol",
    "OdisseuStrategistAgent",
]
