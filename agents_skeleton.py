"""Esqueleto executável e tipado de todos os agentes e funções do **Pantheon IO** (anteriormente PentaIA).

Formaliza a evolução dos 5 pilares de Runtime (Heimdall, IRIS, Mercúrio, TAS, ZIOS)
para o ecossistema completo **Pantheon IO** de 8 agentes (+3 transversais: ATENA, MNEMOS, CHRONOS)
integrado à camada Build-Time (`penta-spec-cli` / `pantheon-spec` v2.0.0).

Este módulo contém:
- Interfaces Python (`Protocol`) para cada um dos 8 agentes + operador Build-Time.
- Catálogo estruturado (`ECOSYSTEM_AGENTS`) mapeando cada função ao seu arquivo real
  (`implemented`) ou alvo planejado (`pending`), sem placeholders nem código incompleto.
- Utilitários de inspeção e verificação de integridade (`validate_real_paths`).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol, runtime_checkable

AgentLayer = Literal["runtime_pillar", "cross_cutting", "build_time"]
FunctionStatus = Literal["implemented", "pending"]


# =============================================================================
# 1. Contratos Tipados (Python Protocols) — Os 8 Agentes + Build-Time
# =============================================================================


@runtime_checkable
class IrisAgentProtocol(Protocol):
    """Agente 1 — IRIS: percepção, coleta espectral externa e sinais internos."""

    async def scan_external(self, scope: str, *, project_id: str) -> dict[str, Any]: ...

    async def ingest_signal(self, source: str, payload: dict[str, Any]) -> dict[str, Any]: ...


@runtime_checkable
class HeimdallAgentProtocol(Protocol):
    """Agente 2 — Heimdall: Zero-Trust, PII/LGPD sanitizer, rate limit e guarda CRUD."""

    def sanitize_text(self, text: str) -> tuple[str, list[str]]: ...

    def sanitize_payload(
        self,
        payload: dict[str, Any],
        *,
        extra_sensitive_fields: set[str] | None = None,
    ) -> Any: ...

    def validate_crud_operation(
        self,
        operation: Literal["CREATE", "READ", "UPDATE", "DELETE"],
        resource: str,
        payload: dict[str, Any] | None = None,
        *,
        actor_role: str = "service",
        allow_destructive: bool = False,
    ) -> Any: ...


@runtime_checkable
class MercurioAgentProtocol(Protocol):
    """Agente 3 — Mercúrio: mensageiro, hub agregador e barramento assíncrono Pub/Sub."""

    def subscribe(
        self,
        topic_pattern: str,
        handler: Callable[[Any], Awaitable[None] | None],
    ) -> str: ...

    def unsubscribe(self, subscription_id: str) -> bool: ...

    async def publish(self, event: Any) -> Any: ...


@runtime_checkable
class TasAgentProtocol(Protocol):
    """Agente 4 — TAS: triagem (Thalamus), atenção/RAG (SARA) e priorização (Accubens)."""

    def filter_candidates(self, candidates: list[dict[str, Any]], context: dict[str, Any]) -> list[dict[str, Any]]: ...

    def rank_priority(self, candidates: list[dict[str, Any]], user_profile: dict[str, Any]) -> list[dict[str, Any]]: ...


@runtime_checkable
class ZiosAgentProtocol(Protocol):
    """Agente 5 — ZIOS: núcleo cognitivo, proatividade e orquestração."""

    def think(self, prompt: str, *, context: dict[str, Any] | None = None) -> str: ...

    def propose_evolution(self, goal: str, code: str, tool_name: str = "generated_tool.py") -> dict[str, Any]: ...


@runtime_checkable
class AtenaAgentProtocol(Protocol):
    """Agente 6 — ATENA: QA, cobertura de testes e validação de contratos."""

    def analyze_coverage(self, project_root: Path) -> dict[str, Any]: ...

    def run_contract_suite(self, project_root: Path) -> dict[str, Any]: ...


@runtime_checkable
class MnemosAgentProtocol(Protocol):
    """Agente 7 — MNEMOS: memória persistente de runtime, ADRs e lições aprendidas."""

    def persist(self, input_data: Any, output_data: Any) -> Any: ...

    def recall(self, query: str, limit: int = 5) -> list[dict[str, Any]]: ...


@runtime_checkable
class ChronosAgentProtocol(Protocol):
    """Agente 8 — CHRONOS: tracing distribuído, latência, doctor e FinOps."""

    def health_score(self, project_root: Path) -> dict[str, Any]: ...

    def record_telemetry(self, metric_name: str, value: float, *, correlation_id: str) -> None: ...


@runtime_checkable
class ClioAgentProtocol(Protocol):
    """Agente 9 — CLIO: leitura integral de projetos e geração de documentação moderna em Markdown."""

    def inspect_project_for_docs(self, project_root: Path) -> Any: ...

    def run_clio_docs(
        self,
        project_root: Path,
        *,
        mode: Literal["readme", "architecture", "full"] = "readme",
        write: bool = False,
        offline: bool = True,
    ) -> Any: ...


@runtime_checkable
class BuildTimeOperatorProtocol(Protocol):
    """Camada Build-Time — HEFESTO (`penta-spec-cli` / `pantheon-spec` v2.0.0): forja e auditoria estática."""

    def audit_script(self, rel_file: str) -> dict[str, Any]: ...


from pantheon_agents import (  # noqa: E402
    ArgosAgentProtocol,
    AtlasAgentProtocol,
    DemeterAgentProtocol,
    HipnosAgentProtocol,
    OrfeuAgentProtocol,
    PerseuAgentProtocol,
    TemisAgentProtocol,
)


# =============================================================================
# 2. Catálogo Estrutural de Agentes e Funções (Baseado no Código Real)
# =============================================================================


@dataclass(frozen=True, slots=True)
class FunctionSkeleton:
    name: str
    signature: str
    responsibility: str
    status: FunctionStatus
    location: str
    external_repo: bool = False


@dataclass(frozen=True, slots=True)
class AgentSkeleton:
    code: str
    display_name: str
    layer: AgentLayer
    role: str
    port: int | None = None
    protocol_name: str = ""
    functions: tuple[FunctionSkeleton, ...] = field(default_factory=tuple)


ECOSYSTEM_AGENTS: tuple[AgentSkeleton, ...] = (
    AgentSkeleton(
        code="iris",
        display_name="IRIS (Scanner Interno & Externo)",
        layer="runtime_pillar",
        role="Percepção, coleta espectral de tendências, APIs, scraping e detecção de eventos",
        port=8003,
        protocol_name="IrisAgentProtocol",
        functions=(
            FunctionSkeleton(
                name="health_check",
                signature="GET / -> dict",
                responsibility="Healthcheck do nó IRIS com headers CHRONOS",
                status="implemented",
                location="iris/main.py",
            ),
            FunctionSkeleton(
                name="perform_full_spectrum_scan",
                signature="GET /scan/full -> dict",
                responsibility="Executa varredura espectral completa via motor SATTR",
                status="implemented",
                location="iris/main.py",
            ),
            FunctionSkeleton(
                name="SATTR.perform_scan",
                signature="perform_scan() -> dict",
                responsibility="Consolida Google Trends, RSS, HN, Reddit e ressonância google-genai",
                status="implemented",
                location="iris/core/sattr_logic.py",
            ),
            FunctionSkeleton(
                name="IRIS_Physics.calculate_momentum",
                signature="calculate_momentum(volume, age_hours) -> float",
                responsibility="Calcula momentum com decaimento temporal real",
                status="implemented",
                location="iris/core/sattr_logic.py",
            ),
            FunctionSkeleton(
                name="TrendsCollector.get_realtime_trends",
                signature="get_realtime_trends() -> list",
                responsibility="Coleta tendências em tempo real via Google Trends",
                status="implemented",
                location="iris/collectors/google_trends.py",
            ),
            FunctionSkeleton(
                name="NewsCollector.get_latest_news",
                signature="get_latest_news() -> list",
                responsibility="Coleta notícias externas por feeds/API",
                status="implemented",
                location="iris/collectors/news_api.py",
            ),
            FunctionSkeleton(
                name="IrisEye.scrape_headlines",
                signature="scrape_headlines() -> list",
                responsibility="Scraping de manchetes via Selenium",
                status="implemented",
                location="iris/collectors/selenium_bot.py",
            ),
            FunctionSkeleton(
                name="ingest_webhook_signal",
                signature="async ingest_webhook_signal(source, payload, ...) -> PentaEvent",
                responsibility="Valida HMAC-SHA256, normaliza sinais de WhatsApp/GitHub/alertas e publica no barramento Mercúrio",
                status="implemented",
                location="iris/collectors/webhooks.py",
            ),
            FunctionSkeleton(
                name="schedule_periodic_scan",
                signature="async schedule_periodic_scan(scan_fn, interval_s, ...) -> SchedulerStats",
                responsibility="Agendador assíncrono periódico de coletas IRIS com isolamento de falhas e publicação Pub/Sub",
                status="implemented",
                location="iris/workers/scheduler.py",
            ),
        ),
    ),
    AgentSkeleton(
        code="heimdall",
        display_name="Heimdall (Guardião Zero-Trust)",
        layer="runtime_pillar",
        role="Autenticação, RBAC, rate limit, bloqueio CIDR, sanitização PII/LGPD e guarda CRUD",
        port=None,
        protocol_name="HeimdallAgentProtocol",
        functions=(
            FunctionSkeleton(
                name="attach_heimdall",
                signature="attach_heimdall(app, service_name) -> None",
                responsibility="Anexa HeimdallMiddleware e políticas Zero-Trust a serviços FastAPI",
                status="implemented",
                location="heimdall/integration.py",
            ),
            FunctionSkeleton(
                name="HeimdallMiddleware.dispatch",
                signature="async dispatch(request, call_next) -> Response",
                responsibility="Valida IP/CIDR, rate limit e injeta headers CHRONOS",
                status="implemented",
                location="heimdall/middleware.py",
            ),
            FunctionSkeleton(
                name="PasswordGuard.validate",
                signature="validate(password) -> list[str]",
                responsibility="Política de complexidade de senhas e hash/verify de tokens",
                status="implemented",
                location="heimdall/auth.py",
            ),
            FunctionSkeleton(
                name="ThreatDetector.evaluate_ip",
                signature="evaluate_ip(ip_address) -> ThreatVerdict",
                responsibility="Avalia IPs contra blocklists CIDR",
                status="implemented",
                location="heimdall/threats.py",
            ),
            FunctionSkeleton(
                name="SlidingWindowRateLimiter.check",
                signature="check(key) -> LimitResult",
                responsibility="Controle de taxa em janela deslizante",
                status="implemented",
                location="heimdall/rate_limit.py",
            ),
            FunctionSkeleton(
                name="EndpointGuard.verify",
                signature="verify(method, path, headers) -> bool",
                responsibility="Valida políticas de integridade por endpoint",
                status="implemented",
                location="heimdall/integrity.py",
            ),
            FunctionSkeleton(
                name="AuditLogger.log",
                signature="log(event: SecurityEvent) -> None",
                responsibility="Registra eventos de segurança com redação de campos sensíveis",
                status="implemented",
                location="heimdall/audit.py",
            ),
            FunctionSkeleton(
                name="HeimdallSanitizer.sanitize_payload",
                signature="sanitize_payload(payload) -> SanitizationReport",
                responsibility="Redige PII/LGPD (CPF, CNPJ, e-mail, tel, cartão) e segredos/JWT/API keys",
                status="implemented",
                location="heimdall/sanitizer.py",
            ),
            FunctionSkeleton(
                name="HeimdallSanitizer.validate_crud_operation",
                signature="validate_crud_operation(op, resource, payload, actor_role) -> CrudValidationResult",
                responsibility="RBAC e bloqueio de SQLi, NoSQLi, path traversal e DELETE sem filtro",
                status="implemented",
                location="heimdall/sanitizer.py",
            ),
            FunctionSkeleton(
                name="DistributedRateLimiter",
                signature="async check(key) -> DistributedLimitResult",
                responsibility="Rate limit e trilha de auditoria (`RedisAuditSink`) distribuídos em Redis com fallback local",
                status="implemented",
                location="heimdall/distributed.py",
            ),
            FunctionSkeleton(
                name="verify_jwt_rbac",
                signature="verify_jwt_rbac(token, required_scope, ...) -> RbacVerdict",
                responsibility="Emissão/validação JWT HS256 em tempo constante, tenant isolation e escopos RBAC",
                status="implemented",
                location="heimdall/rbac.py",
            ),
        ),
    ),
    AgentSkeleton(
        code="mercurio",
        display_name="Mercúrio (Mensageiro & Barramento)",
        layer="runtime_pillar",
        role="Agregação resiliente de bundles, Pub/Sub assíncrono, webhooks e entrega sem perda",
        port=8004,
        protocol_name="MercurioAgentProtocol",
        functions=(
            FunctionSkeleton(
                name="health",
                signature="GET / -> dict",
                responsibility="Healthcheck do hub Mercúrio",
                status="implemented",
                location="mercurio/main.py",
            ),
            FunctionSkeleton(
                name="get_integrated_bundle",
                signature="GET /api/v1/mercurio/bundle -> dict",
                responsibility="Agrega TAS, IRIS e Heimdall via httpx.AsyncClient com cache TTL e circuit breaker",
                status="implemented",
                location="mercurio/main.py",
            ),
            FunctionSkeleton(
                name="MercurioEventBus.publish",
                signature="async publish(event: PentaEvent) -> PublishResult",
                responsibility="Gate Heimdall obrigatório + entrega Pub/Sub com wildcards e dead_letters",
                status="implemented",
                location="mercurio/bus.py",
            ),
            FunctionSkeleton(
                name="MercurioEventBus.subscribe",
                signature="subscribe(topic_pattern, handler) -> str",
                responsibility="Registra assinantes síncronos/assíncronos por padrão AMQP",
                status="implemented",
                location="mercurio/bus.py",
            ),
            FunctionSkeleton(
                name="get_event_json_schema",
                signature="get_event_json_schema() -> dict",
                responsibility="Exporta JSON Schema Draft 2020-12 do envelope PentaEvent",
                status="implemented",
                location="mercurio/bus.py",
            ),
            FunctionSkeleton(
                name="Broadcaster.distribute",
                signature="distribute(data) -> None",
                responsibility="Distribuição de alertas (conectores externos reais pendentes)",
                status="implemented",
                location="mercurio/core/broadcaster.py",
            ),
            FunctionSkeleton(
                name="publish_mercurio_event",
                signature="POST/GET /api/v1/mercurio/events (+ /schema) -> dict",
                responsibility="Expõe publicação, histórico sanitizado, dead_letters e JSON Schema do MercurioEventBus via HTTP",
                status="implemented",
                location="mercurio/main.py",
            ),
            FunctionSkeleton(
                name="RedisEventBusAdapter",
                signature="async publish_remote(event: PentaEvent) -> RemotePublishOutcome",
                responsibility="Backend Pub/Sub distribuído em Redis com gate Heimdall prévio, anti-loop e fallback local",
                status="implemented",
                location="mercurio/redis_bus.py",
            ),
        ),
    ),
    AgentSkeleton(
        code="tas",
        display_name="TAS (Thalamus · SARA · Accubens)",
        layer="runtime_pillar",
        role="Triagem/roteamento (Thalamus), atenção/embeddings (SARA) e priorização/recompensa (Accubens)",
        port=8001,
        protocol_name="TasAgentProtocol",
        functions=(
            FunctionSkeleton(
                name="ThalamusFilter.apply",
                signature="apply(candidates, context) -> list",
                responsibility="Filtra estímulos e aplica políticas de segurança contextual",
                status="implemented",
                location="tas/app/engines/thalamus/filters.py",
            ),
            FunctionSkeleton(
                name="SaraEncoder.encode",
                signature="encode(text) -> list[float]",
                responsibility="Geração de embeddings com carregamento lazy e fallback offline",
                status="implemented",
                location="tas/app/engines/sara/encoders.py",
            ),
            FunctionSkeleton(
                name="SaraEngine.align",
                signature="align(candidates, query_vector) -> list",
                responsibility="Alinhamento vetorial e foco atencional",
                status="implemented",
                location="tas/app/engines/sara/vector_search.py",
            ),
            FunctionSkeleton(
                name="AccumbensRanker.rank",
                signature="rank(candidates, profile) -> list",
                responsibility="Ranqueamento de impacto e engajamento com DopamineWeights",
                status="implemented",
                location="tas/app/engines/accumbens/ranker.py",
            ),
            FunctionSkeleton(
                name="RecommendationService.get_feed_with_meta",
                signature="async get_feed_with_meta(...) -> tuple",
                responsibility="Executa pipeline Thalamus -> SARA -> Accumbens com orçamento de latência",
                status="implemented",
                location="tas/app/services/recommendation_service.py",
            ),
            FunctionSkeleton(
                name="triage_penta_event",
                signature="async triage_penta_event(event: PentaEvent) -> PentaEvent | None",
                responsibility="Consome eventos iris.# do barramento via Thalamus/SARA/Accubens e publica tas.accubens.prioritized",
                status="implemented",
                location="tas/app/services/event_triage.py",
            ),
        ),
    ),
    AgentSkeleton(
        code="zios",
        display_name="ZIOS (Núcleo Cognitivo & Observacional)",
        layer="runtime_pillar",
        role="Orquestração central, raciocínio LLM, proatividade, identidade líquida e auto-evolução segura",
        port=8002,
        protocol_name="ZiosAgentProtocol",
        functions=(
            FunctionSkeleton(
                name="chat_ask",
                signature="POST /v1/chat/ask -> ChatResponse",
                responsibility="Interface cognitiva de conversação com histórico persistido",
                status="implemented",
                location="zios/main.py",
            ),
            FunctionSkeleton(
                name="heimdall_check",
                signature="GET /v1/proactive/heimdall/check -> dict",
                responsibility="Checagem proativa de integridade junto ao Heimdall",
                status="implemented",
                location="zios/main.py",
            ),
            FunctionSkeleton(
                name="ZiosBrain.think",
                signature="think(prompt, context) -> str",
                responsibility="Raciocínio via SDK oficial google-genai (gemini-2.5-flash/pro)",
                status="implemented",
                location="zios/core/brain.py",
            ),
            FunctionSkeleton(
                name="ZiosOrchestrator.process",
                signature="process(user_id, message) -> dict",
                responsibility="Coordena segurança, memória MNEMOS, ressonância e ZiosBrain",
                status="implemented",
                location="zios/core/zios.py",
            ),
            FunctionSkeleton(
                name="ResonanceEngine.should_intervene",
                signature="should_intervene(signal) -> bool",
                responsibility="Avalia gatilhos para intervenção proativa",
                status="implemented",
                location="zios/core/resonance.py",
            ),
            FunctionSkeleton(
                name="evaluate_safety",
                signature="evaluate_safety(content: str) -> bool",
                responsibility="Guardrails contra prompt injection e instruções destrutivas",
                status="implemented",
                location="zios/core/safety.py",
            ),
            FunctionSkeleton(
                name="ZiosSelfCoder.run_tool",
                signature="run_tool(code, tool_name, goal, timeout_seconds) -> dict",
                responsibility="Delega auditoria ao penta-spec-cli (Heimdall v2) + AST sandbox antes de executar",
                status="implemented",
                location="zios/core/coding.py",
            ),
            FunctionSkeleton(
                name="handle_prioritized_event",
                signature="async handle_prioritized_event(event: PentaEvent) -> PentaEvent",
                responsibility="Consome tas.accubens.prioritized do Mercúrio (safety + MNEMOS + Resonance) e emite zios.decision.created",
                status="implemented",
                location="zios/core/event_consumer.py",
            ),
            FunctionSkeleton(
                name="EvolutionMesh.for_service",
                signature="observe() -> self_implement() -> rollback_capability()",
                responsibility="Motor universal de auto-aprendizagem (MNEMOS + vetores) e auto-implementação segura auditada pelo penta-spec-cli para TODOS os 8 agentes",
                status="implemented",
                location="zios/core/self_evolution.py",
            ),
        ),
    ),
    AgentSkeleton(
        code="atena",
        display_name="ATENA (QA, Cobertura & Contratos)",
        layer="cross_cutting",
        role="Validação determinística offline, testes de contrato e detecção de lacunas de cobertura",
        port=None,
        protocol_name="AtenaAgentProtocol",
        functions=(
            FunctionSkeleton(
                name="heimdall_test_suite",
                signature="pytest heimdall/tests -v",
                responsibility="Testes de auth, rate limit, ameaças, middleware, auditoria e sanitizer",
                status="implemented",
                location="heimdall/tests/test_sanitizer.py",
            ),
            FunctionSkeleton(
                name="iris_contract_suite",
                signature="pytest iris/tests -v",
                responsibility="Testes determinísticos offline de contrato HTTP e CORS do IRIS",
                status="implemented",
                location="iris/tests/test_iris_api.py",
            ),
            FunctionSkeleton(
                name="mercurio_contract_and_bus_suite",
                signature="pytest mercurio/tests -v",
                responsibility="Testes de agregação, circuit breaker, fallback e Event Bus Pub/Sub",
                status="implemented",
                location="mercurio/tests/test_bus.py",
            ),
            FunctionSkeleton(
                name="tas_budget_and_filter_suite",
                signature="pytest tas/tests -v",
                responsibility="Testes de orçamento de latência e filtro Thalamus",
                status="implemented",
                location="tas/tests/test_recommendation_service_budget.py",
            ),
            FunctionSkeleton(
                name="zios_self_coder_suite",
                signature="pytest zios/tests -v",
                responsibility="Valida bloqueio de código inseguro via penta-spec-cli + AST sandbox",
                status="implemented",
                location="zios/tests/test_self_coder.py",
            ),
            FunctionSkeleton(
                name="cli_qa_coverage",
                signature="penta-spec qa -p . --offline",
                responsibility="Analisa cobertura estrutural e gera testes via Gemini (--generate)",
                status="implemented",
                location="penta-spec-cli/spec_scanner.py",
                external_repo=True,
            ),
            FunctionSkeleton(
                name="run_contract_matrix",
                signature="async run_contract_matrix(workspace_dir) -> dict",
                responsibility="Matriz automatizada E2E dos 8 agentes + EvolutionMesh em pipeline offline/CI",
                status="implemented",
                location="tests/test_contract_matrix.py",
            ),
        ),
    ),
    AgentSkeleton(
        code="mnemos",
        display_name="MNEMOS (Memória Persistente & ADRs)",
        layer="cross_cutting",
        role="Memória episódica/SQLite em runtime e ADRs/lições aprendidas em build-time",
        port=None,
        protocol_name="MnemosAgentProtocol",
        functions=(
            FunctionSkeleton(
                name="ZiosMemory.persist",
                signature="persist(input_data, output_data) -> int",
                responsibility="Persiste interações em SQLite local com suporte a ZIOS_MEMORY_DB_PATH",
                status="implemented",
                location="zios/core/memory.py",
            ),
            FunctionSkeleton(
                name="ZiosMemory.recall",
                signature="recall(query, limit=5) -> list[dict]",
                responsibility="Recuperação lexical segura da memória persistida",
                status="implemented",
                location="zios/core/memory.py",
            ),
            FunctionSkeleton(
                name="cli_memory_store",
                signature="penta-spec memory add/show -p .",
                responsibility="Persiste ADRs, restrições e lições do Heimdall em .penta_memory/memory.json",
                status="implemented",
                location="penta-spec-cli/spec_scanner.py",
                external_repo=True,
            ),
            FunctionSkeleton(
                name="consolidate_semantic_memory",
                signature="consolidate_semantic_memory(user_id, ...) -> dict",
                responsibility="Consolidação vetorial de longo prazo em SQLite com busca por similaridade de cosseno",
                status="implemented",
                location="zios/db/vectors/store.py",
            ),
        ),
    ),
    AgentSkeleton(
        code="chronos",
        display_name="CHRONOS (Observabilidade, Doctor & FinOps)",
        layer="cross_cutting",
        role="Tracing X-Correlation-ID, medição de latência, score de saúde e controle de custos LLM",
        port=None,
        protocol_name="ChronosAgentProtocol",
        functions=(
            FunctionSkeleton(
                name="HeimdallMiddleware._attach_chronos_headers",
                signature="_attach_chronos_headers(response, correlation_id, elapsed_ms) -> None",
                responsibility="Injeta X-Correlation-ID e X-Process-Time-Ms em todas as respostas HTTP",
                status="implemented",
                location="heimdall/middleware.py",
            ),
            FunctionSkeleton(
                name="PentaEvent.child_event",
                signature="child_event(source, topic, payload) -> PentaEvent",
                responsibility="Propaga correlation_id em toda a cadeia assíncrona de eventos",
                status="implemented",
                location="mercurio/bus.py",
            ),
            FunctionSkeleton(
                name="cli_doctor_telemetry",
                signature="penta-spec doctor -p .",
                responsibility="Score de saúde (0-100), mapa de serviços e telemetria .penta_memory/telemetry.jsonl",
                status="implemented",
                location="penta-spec-cli/spec_scanner.py",
                external_repo=True,
            ),
            FunctionSkeleton(
                name="track_llm_finops",
                signature="async track_llm_finops(model, tokens_in, tokens_out, project_id) -> dict",
                responsibility="Contabilidade SQLite de tokens/USD e alertas de orçamento via MercurioEventBus",
                status="implemented",
                location="zios/core/finops.py",
            ),
        ),
    ),
    AgentSkeleton(
        code="clio",
        display_name="CLIO (Documentação Moderna & Conhecimento)",
        layer="cross_cutting",
        role="Lê qualquer repositório por completo e gera README.md, ARCHITECTURE.md e CONTRIBUTING.md modernos",
        port=None,
        protocol_name="ClioAgentProtocol",
        functions=(
            FunctionSkeleton(
                name="inspect_project_for_docs",
                signature="inspect_project_for_docs(project_root) -> ClioProjectDossier",
                responsibility="Extrai manifestos, stack, módulos, rotas HTTP, subcomandos CLI, env vars, Docker e testes reais",
                status="implemented",
                location="penta-spec-cli/clio_docs.py",
                external_repo=True,
            ),
            FunctionSkeleton(
                name="run_clio_docs",
                signature="penta-spec docs -p <repo> --mode readme|architecture|full",
                responsibility="Gera Markdown moderno com badges, diagrama Mermaid e backup automático (offline ou Gemini)",
                status="implemented",
                location="penta-spec-cli/clio_docs.py",
                external_repo=True,
            ),
        ),
    ),
    AgentSkeleton(
        code="atlas",
        display_name="ATLAS (Esqueleto & Coluna Vertebral / Infra)",
        layer="cross_cutting",
        role="Sustentação estrutural: health-probes, circuit breaker, self-healing e isolamento de sandbox",
        port=None,
        protocol_name="AtlasAgentProtocol",
        functions=(
            FunctionSkeleton(
                name="AtlasInfraAgent.probe_all",
                signature="async probe_all() -> dict[str, HealthProbeResult]",
                responsibility="Executa health-probes assíncronos concorrentes em todos os nós monitorados",
                status="implemented",
                location="pantheon_agents/atlas.py",
            ),
            FunctionSkeleton(
                name="AtlasInfraAgent.self_heal",
                signature="async self_heal(name, *, bus, project_id) -> SelfHealOutcome",
                responsibility="Self-healing com cooldown, orçamento de reinícios, circuit breaker e eventos Mercúrio",
                status="implemented",
                location="pantheon_agents/atlas.py",
            ),
            FunctionSkeleton(
                name="AtlasInfraAgent.build_sandbox_isolation_plan",
                signature="build_sandbox_isolation_plan(service_name, ...) -> SandboxIsolationPlan",
                responsibility="Gera plano endurecido de isolamento (Docker/Podman, seccomp, cap-drop ALL, read-only)",
                status="implemented",
                location="pantheon_agents/atlas.py",
            ),
        ),
    ),
    AgentSkeleton(
        code="temis",
        display_name="TÊMIS (Bússola Moral & Autonomia Progressiva)",
        layer="cross_cutting",
        role="Governança ética, consentimento LGPD, aprovação humana e escala progressiva do ZIOS (Age of Empires → autônomo)",
        port=None,
        protocol_name="TemisAgentProtocol",
        functions=(
            FunctionSkeleton(
                name="TemisGovernanceAgent.submit_decision",
                signature="async submit_decision(user_id, action, rationale, ...) -> PendingDecision",
                responsibility="Avalia política ética/LGPD, bloqueia ameaças e decide entre revisão humana ou auto-execução",
                status="implemented",
                location="pantheon_agents/temis.py",
            ),
            FunctionSkeleton(
                name="TemisGovernanceAgent.review_decision",
                signature="async review_decision(decision_id, *, approved, feedback) -> PendingDecision",
                responsibility="Processa confirmação/rejeição humana atomicamente e recalibra confiança e estágio de autonomia",
                status="implemented",
                location="pantheon_agents/temis.py",
            ),
            FunctionSkeleton(
                name="TemisGovernanceAgent.explain_decision",
                signature="explain_decision(decision_id) -> dict",
                responsibility="Entrega explicação transparente e trilha auditável completa de cada decisão",
                status="implemented",
                location="pantheon_agents/temis.py",
            ),
        ),
    ),
    AgentSkeleton(
        code="orfeu",
        display_name="ORFEU (Ouvidos & Voz — Canal Multimodal)",
        layer="cross_cutting",
        role="Inspeção WAV PCM offline, escuta/transcrição STT, detecção de intenção vocal e síntese de voz TTS",
        port=None,
        protocol_name="OrfeuAgentProtocol",
        functions=(
            FunctionSkeleton(
                name="OrfeuAudioAgent.inspect_wav",
                signature="inspect_wav(audio_bytes) -> AudioMetadata",
                responsibility="Inspeciona cabeçalhos WAV PCM (8/16/24/32-bit), calcula RMS/pico e detecta silêncio/VAD",
                status="implemented",
                location="pantheon_agents/orfeu.py",
            ),
            FunctionSkeleton(
                name="OrfeuAudioAgent.listen",
                signature="async listen(audio_bytes, *, language, bus) -> TranscriptionResult",
                responsibility="Transcreve áudio (STT plugável ou fallback offline), redige PII e classifica intenção vocal",
                status="implemented",
                location="pantheon_agents/orfeu.py",
            ),
            FunctionSkeleton(
                name="OrfeuAudioAgent.speak",
                signature="async speak(text, *, voice_profile, bus) -> SpeechSynthesisResult",
                responsibility="Sanitiza texto e sintetiza áudio WAV PCM válido (TTS plugável ou offline) publicando no Mercúrio",
                status="implemented",
                location="pantheon_agents/orfeu.py",
            ),
        ),
    ),
    AgentSkeleton(
        code="demeter",
        display_name="DEMÉTER (Sistema Digestivo — ETL & Chunking)",
        layer="cross_cutting",
        role="Ingestão segura multi-formato (text, markdown, csv, json, jsonl), limpeza, PII redaction, chunking e MNEMOS",
        port=None,
        protocol_name="DemeterAgentProtocol",
        functions=(
            FunctionSkeleton(
                name="DemeterDigestAgent.ingest_file",
                signature="ingest_file(path, allowed_root, *, max_bytes) -> str",
                responsibility="Ingestão segura de arquivos com trava anti path-traversal e leitura limitada",
                status="implemented",
                location="pantheon_agents/demeter.py",
            ),
            FunctionSkeleton(
                name="DemeterDigestAgent.digest",
                signature="async digest(raw_content, *, source_name, fmt, memory, vector_store, bus) -> DigestionReport",
                responsibility="Pipeline completo ETL: limpeza, redação PII, chunking com overlap, dedup SHA-256 e MNEMOS",
                status="implemented",
                location="pantheon_agents/demeter.py",
            ),
            FunctionSkeleton(
                name="DemeterDigestAgent.digest_file",
                signature="async digest_file(file_path, *, allowed_root, ...) -> DigestionReport",
                responsibility="Lê arquivo sob sandbox e executa digestão completa para MNEMOS e Mercúrio",
                status="implemented",
                location="pantheon_agents/demeter.py",
            ),
        ),
    ),
    AgentSkeleton(
        code="hipnos",
        display_name="HIPNOS (Sono & Sonho — Consolidação Noturna)",
        layer="cross_cutting",
        role="Consolidação periódica MNEMOS → vetores, poda de duplicatas/ruído, recalibração de autonomia e FinOps",
        port=None,
        protocol_name="HipnosAgentProtocol",
        functions=(
            FunctionSkeleton(
                name="HipnosSleepAgent.detect_memory_redundancy",
                signature="detect_memory_redundancy(records) -> dict",
                responsibility="Detecta registros duplicados normalizados e ruído de baixo sinal antes da vetorização",
                status="implemented",
                location="pantheon_agents/hipnos.py",
            ),
            FunctionSkeleton(
                name="HipnosSleepAgent.run_sleep_cycle",
                signature="async run_sleep_cycle(*, user_id, memory, vector_store, finops, approval_stats, bus) -> SleepCycleReport",
                responsibility="Executa ciclo completo de sono: poda, vetores semânticos isolados por tenant, autonomia e FinOps",
                status="implemented",
                location="pantheon_agents/hipnos.py",
            ),
        ),
    ),
    AgentSkeleton(
        code="perseu",
        display_name="PERSEU (Pés / Sandálias Aladas — Ação Externa)",
        layer="cross_cutting",
        role="Execução Zero-Trust de ações externas HTTP e workflows idempotentes com anti-SSRF, allowlist e dry-run",
        port=None,
        protocol_name="PerseuAgentProtocol",
        functions=(
            FunctionSkeleton(
                name="PerseuActionAgent.validate_url",
                signature="validate_url(url) -> tuple[bool, list[str]]",
                responsibility="Valida destinos contra SSRF, IPs de metadata/privados, traversal codificado e allowlist estrita",
                status="implemented",
                location="pantheon_agents/perseu.py",
            ),
            FunctionSkeleton(
                name="PerseuActionAgent.execute_step",
                signature="async execute_step(step, *, dry_run, bus) -> StepExecutionResult",
                responsibility="Executa passo HTTP ou handler local com Heimdall, lock idempotente e telemetria Mercúrio",
                status="implemented",
                location="pantheon_agents/perseu.py",
            ),
            FunctionSkeleton(
                name="PerseuActionAgent.execute_workflow",
                signature="async execute_workflow(steps, *, dry_run, stop_on_error, bus) -> WorkflowExecutionReport",
                responsibility="Orquestra workflows multi-passo correlacionados com política de parada e auditoria",
                status="implemented",
                location="pantheon_agents/perseu.py",
            ),
        ),
    ),
    AgentSkeleton(
        code="argos",
        display_name="ARGOS (Pele & Sensores Táteis — Telemetria)",
        layer="cross_cutting",
        role="Sensores ambientais offline (CPU/RAM/disco/latência/dor) e disparo imediato de reflexos no Mercúrio",
        port=None,
        protocol_name="ArgosAgentProtocol",
        functions=(
            FunctionSkeleton(
                name="ArgosSensorAgent.read_local_environment",
                signature="read_local_environment(path='.') -> SensoryReading",
                responsibility="Lê sinais vitais do ambiente local 100% offline via stdlib (sem exigir psutil)",
                status="implemented",
                location="pantheon_agents/argos.py",
            ),
            FunctionSkeleton(
                name="ArgosSensorAgent.sense",
                signature="async sense(reading, *, project_id, bus) -> SensoryAssessment",
                responsibility="Avalia limiares (calm/warm/pain/critical_reflex) e dispara reflexos para ATLAS e HIPNOS",
                status="implemented",
                location="pantheon_agents/argos.py",
            ),
            FunctionSkeleton(
                name="ArgosSensorAgent.attach_latency_probe",
                signature="attach_latency_probe(service_name, latency_ms) -> None",
                responsibility="Registra sondas de latência por serviço com validação estrita anti-injeção",
                status="implemented",
                location="pantheon_agents/argos.py",
            ),
        ),
    ),
    AgentSkeleton(
        code="thor",
        display_name="THOR (Tempestade Paralela — Fan-Out/Fan-In)",
        layer="cross_cutting",
        role="Execução paralela massiva com semáforo, prioridade, retry/backoff exponencial, fail-fast e deadline global",
        port=None,
        protocol_name="ThorAgentProtocol",
        functions=(
            FunctionSkeleton(
                name="ThorStormOrchestrator.strike",
                signature="async strike(tasks, *, worker_fn, max_concurrency, fail_fast, bus) -> StormExecutionReport",
                responsibility="Executa rajadas fan-out/fan-in sync/async blindadas pelo Heimdall e publicadas no Mercúrio",
                status="implemented",
                location="pantheon_agents/thor.py",
            ),
            FunctionSkeleton(
                name="ThorStormOrchestrator.compute_backoff_delay",
                signature="compute_backoff_delay(attempt, *, task_id) -> float",
                responsibility="Calcula backoff exponencial com jitter determinístico e teto seguro",
                status="implemented",
                location="pantheon_agents/thor.py",
            ),
        ),
    ),
    AgentSkeleton(
        code="prometeu",
        display_name="PROMETEU (Oráculo What-If & Simulação FinOps)",
        layer="cross_cutting",
        role="Simula múltiplos futuros (optimistic/nominal/stress/degraded) com custos FinOps, SLO e aversão a risco",
        port=None,
        protocol_name="PrometeuAgentProtocol",
        functions=(
            FunctionSkeleton(
                name="PrometeuForesightAgent.simulate",
                signature="async simulate(goal, options, *, budget_usd, latency_slo_ms, risk_aversion, bus) -> ForesightReport",
                responsibility="Avalia cenários What-If determinísticos, recomenda a melhor rota e emite alerta FinOps",
                status="implemented",
                location="pantheon_agents/prometeu.py",
            ),
        ),
    ),
    AgentSkeleton(
        code="loki",
        display_name="LOKI (Chaos Engineering & Red-Team Zero-Trust)",
        layer="cross_cutting",
        role="Exercícios adversariais em sombra (safe_mode) contra Heimdall, Mercúrio, PERSEU e ATLAS + injeção de falhas",
        port=None,
        protocol_name="LokiAgentProtocol",
        functions=(
            FunctionSkeleton(
                name="LokiChaosAgent.run_red_team_drill",
                signature="async run_red_team_drill(*, sanitizer, bus, perseu, atlas) -> ChaosResilienceReport",
                responsibility="Executa bateria Red-Team sem poluir DLQ nem alertas vivos e calcula score de resiliência",
                status="implemented",
                location="pantheon_agents/loki.py",
            ),
            FunctionSkeleton(
                name="LokiChaosAgent.inject_fault",
                signature="async inject_fault(fn, *, fail_rate, latency_ms, seed) -> Any",
                responsibility="Injeta falhas e latência determinísticas em callables sync/async com sanitização Heimdall",
                status="implemented",
                location="pantheon_agents/loki.py",
            ),
        ),
    ),
    AgentSkeleton(
        code="odisseu",
        display_name="ODISSEU (Estrategista Tático & Orquestrador DAG)",
        layer="cross_cutting",
        role="Seleciona esquadrões Pantheon IO, sintetiza DAGs topológicos (Kahn) e coordena missões multi-estágio",
        port=None,
        protocol_name="OdisseuAgentProtocol",
        functions=(
            FunctionSkeleton(
                name="OdisseuStrategistAgent.assemble_squad",
                signature="assemble_squad(objective) -> list[str]",
                responsibility="Monta esquadrão ótimo de agentes com garantia Zero-Trust de Heimdall em ações críticas",
                status="implemented",
                location="pantheon_agents/odisseu.py",
            ),
            FunctionSkeleton(
                name="OdisseuStrategistAgent.plan_mission",
                signature="async plan_mission(objective, tasks, *, bus) -> MissionPlan",
                responsibility="Valida e ordena DAG de tarefas em estágios paralelizáveis detectando ciclos",
                status="implemented",
                location="pantheon_agents/odisseu.py",
            ),
            FunctionSkeleton(
                name="OdisseuStrategistAgent.execute_mission",
                signature="async execute_mission(plan, *, dry_run, stop_on_failure, bus) -> MissionExecutionReport",
                responsibility="Executa missões multi-estágio com isolamento defensivo e sanitização de saídas",
                status="implemented",
                location="pantheon_agents/odisseu.py",
            ),
        ),
    ),
    AgentSkeleton(
        code="ariadne",
        display_name="ARIADNE (Fio de Linhagem Causal & Grafos)",
        layer="cross_cutting",
        role="Reconstrói trilhas de correlation_id, causa-raiz de dead-letters, ciclos em grafos (Tarjan) e Mermaid",
        port=None,
        protocol_name="AriadneAgentProtocol",
        functions=(
            FunctionSkeleton(
                name="AriadneLineageAgent.trace_correlation",
                signature="async trace_correlation(correlation_id, *, bus, publish_report) -> LineageTraceReport",
                responsibility="Reconstrói linhagem de eventos e dead-letters gerando diagrama Mermaid sanitizado",
                status="implemented",
                location="pantheon_agents/ariadne.py",
            ),
            FunctionSkeleton(
                name="AriadneLineageAgent.analyze_dependency_graph",
                signature="analyze_dependency_graph(edges) -> DependencyGraphAnalysis",
                responsibility="Detecta ciclos exatos (Tarjan + BFS), raízes, folhas e gargalos de dependência",
                status="implemented",
                location="pantheon_agents/ariadne.py",
            ),
        ),
    ),
    AgentSkeleton(
        code="apolo",
        display_name="APOLO (Visão Espectral & Inspeção de Mídia)",
        layer="cross_cutting",
        role="Inspeção binária offline (PNG/JPEG/GIF/BMP/WebP/SVG), anti-XSS/XXE, anti-polyglot e OCR/VLM plugáveis",
        port=None,
        protocol_name="ApoloAgentProtocol",
        functions=(
            FunctionSkeleton(
                name="ApoloVisionAgent.inspect_bytes",
                signature="async inspect_bytes(data, *, filename, run_ocr, bus) -> MediaInspectionReport",
                responsibility="Valida magic bytes, dimensões, SHA-256, XSS/XXE em SVG e sanitiza saídas OCR/VLM",
                status="implemented",
                location="pantheon_agents/apolo.py",
            ),
            FunctionSkeleton(
                name="ApoloVisionAgent.inspect_file",
                signature="async inspect_file(path, *, allowed_root, bus) -> MediaInspectionReport",
                responsibility="Lê mídia local com trava anti path-traversal e proteção anti-OOM",
                status="implemented",
                location="pantheon_agents/apolo.py",
            ),
        ),
    ),
    AgentSkeleton(
        code="proteu",
        display_name="PROTEU (Adaptador Polimórfico de Schemas)",
        layer="cross_cutting",
        role="Traduz contratos bidirecionais (Hemera, Lyv, WhatsApp, GitHub, RPG ↔ PantheonEvent) com Heimdall pré/pós",
        port=None,
        protocol_name="ProteuAgentProtocol",
        functions=(
            FunctionSkeleton(
                name="ProteuAdapterAgent.adapt",
                signature="async adapt(payload, *, source_format, target_format, bus) -> AdaptationReport",
                responsibility="Converte schemas por dot-path seguro com coerções determinísticas e duplo gate Heimdall",
                status="implemented",
                location="pantheon_agents/proteu.py",
            ),
            FunctionSkeleton(
                name="ProteuAdapterAgent.register_adapter",
                signature="register_adapter(spec) -> ContractAdapterSpec",
                responsibility="Registra adaptadores polimórficos customizados sem eval/exec e sem colisão de paths",
                status="implemented",
                location="pantheon_agents/proteu.py",
            ),
        ),
    ),
    AgentSkeleton(
        code="delfos",
        display_name="DELFOS (Oráculo Federado de Conhecimento)",
        layer="cross_cutting",
        role="Consulta federada isolada por tenant sobre Markdown/ADR, MNEMOS vetorial e fontes customizadas com citações",
        port=None,
        protocol_name="DelfosAgentProtocol",
        functions=(
            FunctionSkeleton(
                name="DelfosOracleAgent.ask",
                signature="async ask(query, *, project_id, top_k, bus) -> OracleQueryReport",
                responsibility="Executa busca federada PT-BR com tenant isolation estrito, redação PII e síntese citada",
                status="implemented",
                location="pantheon_agents/delfos.py",
            ),
            FunctionSkeleton(
                name="DelfosOracleAgent.register_markdown_root",
                signature="register_markdown_root(root, *, project_id) -> Path",
                responsibility="Indexa raízes Markdown/ADR isoladas por tenant com trava anti path-traversal",
                status="implemented",
                location="pantheon_agents/delfos.py",
            ),
        ),
    ),
    AgentSkeleton(
        code="fenix",
        display_name="FÊNIX (Disaster Recovery & Renascimento Atômico)",
        layer="cross_cutting",
        role="Snapshots versionados com SHA-256 e sqlite3.backup(), verificação PRAGMA e restauração atômica com rollback",
        port=None,
        protocol_name="FenixAgentProtocol",
        functions=(
            FunctionSkeleton(
                name="FenixRecoveryAgent.create_snapshot",
                signature="async create_snapshot(source_paths, *, label, project_id, bus) -> SnapshotManifest",
                responsibility="Cria snapshot consistente de bancos SQLite e configs com manifesto assinado por SHA-256",
                status="implemented",
                location="pantheon_agents/fenix.py",
            ),
            FunctionSkeleton(
                name="FenixRecoveryAgent.verify_snapshot",
                signature="verify_snapshot(snapshot_id) -> IntegrityReport",
                responsibility="Audita manifesto, SHA-256, arquivos inesperados e PRAGMA integrity_check somente-leitura",
                status="implemented",
                location="pantheon_agents/fenix.py",
            ),
            FunctionSkeleton(
                name="FenixRecoveryAgent.restore_snapshot",
                signature="async restore_snapshot(snapshot_id, target_root, *, dry_run, bus) -> RecoveryReport",
                responsibility="Restaura atomicamente via staging + os.replace com backup prévio e rollback em falha parcial",
                status="implemented",
                location="pantheon_agents/fenix.py",
            ),
        ),
    ),
    AgentSkeleton(
        code="build_time_cli",
        display_name="HEFESTO · Penta-Spec CLI (Fábrica Build-Time v2.0.0)",
        layer="build_time",
        role="Mãos/Forja do Pantheon IO: Seletor de Stack, IRIS-Code, ZIOS Arquiteto, Construtor Cirúrgico e Rollback",
        port=8787,
        protocol_name="BuildTimeOperatorProtocol",
        functions=(
            FunctionSkeleton(
                name="stack_selector",
                signature="penta-spec stack <descricao> --offline",
                responsibility="Escolhe estritamente 1 stack (Python, Node.js TS ou Java)",
                status="implemented",
                location="penta-spec-cli/spec_scanner.py",
                external_repo=True,
            ),
            FunctionSkeleton(
                name="iris_code_scan",
                signature="penta-spec scan <repo_local_ou_github>",
                responsibility="Mapeia arquivos/manifestos reais e gera PROJECT_SPEC.md",
                status="implemented",
                location="penta-spec-cli/spec_scanner.py",
                external_repo=True,
            ),
            FunctionSkeleton(
                name="zios_architect_plan",
                signature="penta-spec plan <meta> -s <repo>",
                responsibility="Quebra meta em tarefas atômicas (MVP_PLAN.md) com memória MNEMOS",
                status="implemented",
                location="penta-spec-cli/spec_scanner.py",
                external_repo=True,
            ),
            FunctionSkeleton(
                name="surgical_builder_run",
                signature="penta-spec run <task_n> --max-retries 2 --auto-test",
                responsibility="Loop fechado build -> audit -> auto-fix com backup e rollback cirúrgico",
                status="implemented",
                location="penta-spec-cli/spec_scanner.py",
                external_repo=True,
            ),
            FunctionSkeleton(
                name="heimdall_static_audit_and_rollback",
                signature="penta-spec audit / rollback",
                responsibility="Auditoria estática Zero-Trust v2, Light Mode, AST e reversão limpa",
                status="implemented",
                location="penta-spec-cli/spec_scanner.py",
                external_repo=True,
            ),
        ),
    ),
)


def get_agent_catalog() -> dict[str, AgentSkeleton]:
    """Retorna o catálogo indexado pelo código canônico de cada agente."""
    return {agent.code: agent for agent in ECOSYSTEM_AGENTS}


def get_agent(code: str) -> AgentSkeleton:
    """Busca um agente pelo código (`iris`, `heimdall`, `mercurio`, `tas`, `zios`, `atena`, `mnemos`, `chronos`, `build_time_cli`)."""
    catalog = get_agent_catalog()
    key = code.strip().lower()
    if key not in catalog:
        available = ", ".join(sorted(catalog))
        raise KeyError(f"Agente desconhecido '{code}'. Disponíveis: {available}")
    return catalog[key]


def list_agents(layer: AgentLayer | None = None) -> list[AgentSkeleton]:
    """Lista todos os agentes ou filtra por camada (`runtime_pillar`, `cross_cutting`, `build_time`)."""
    if layer is None:
        return list(ECOSYSTEM_AGENTS)
    return [agent for agent in ECOSYSTEM_AGENTS if agent.layer == layer]


def list_pending_functions() -> list[tuple[str, FunctionSkeleton]]:
    """Lista todas as funções ainda marcadas como `pending` no ecossistema."""
    pending: list[tuple[str, FunctionSkeleton]] = []
    for agent in ECOSYSTEM_AGENTS:
        for fn in agent.functions:
            if fn.status == "pending":
                pending.append((agent.code, fn))
    return pending


def validate_real_paths(repo_root: Path | None = None) -> list[str]:
    """Verifica se todos os caminhos locais marcados como `implemented` existem no repositório."""
    root = (repo_root or Path(__file__).resolve().parent).resolve()
    missing: list[str] = []
    for agent in ECOSYSTEM_AGENTS:
        for fn in agent.functions:
            if fn.status == "implemented" and not fn.external_repo:
                target = root / fn.location
                if not target.exists():
                    missing.append(f"{agent.code}.{fn.name} -> {fn.location}")
    return missing


def render_summary() -> dict[str, Any]:
    """Retorna um resumo estruturado de contagem por camada e status de implementação."""
    total_functions = sum(len(agent.functions) for agent in ECOSYSTEM_AGENTS)
    implemented = sum(
        1 for agent in ECOSYSTEM_AGENTS for fn in agent.functions if fn.status == "implemented"
    )
    pending = total_functions - implemented
    return {
        "agents_total": len(ECOSYSTEM_AGENTS),
        "runtime_pillars": len(list_agents("runtime_pillar")),
        "cross_cutting_agents": len(list_agents("cross_cutting")),
        "build_time_operators": len(list_agents("build_time")),
        "functions_total": total_functions,
        "functions_implemented": implemented,
        "functions_pending": pending,
    }
