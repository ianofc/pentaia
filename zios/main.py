#!/usr/bin/env python3
"""
ZIOS - Proactive Intelligence
Motor de IA com Gemini, memória de sessão e interface de chat real.
Endpoint principal: POST /v1/chat/ask
"""

import os
import sys
import logging
from collections import OrderedDict
from datetime import datetime
from pathlib import Path
from typing import Optional, List, Dict, Any

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | ZIOS_NODE: %(message)s"
)
logger = logging.getLogger("ZIOS_MAIN")

from fastapi import FastAPI, Query, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

DEFAULT_CORS_ORIGINS = "http://localhost:8080,http://127.0.0.1:8080"


def _parse_cors_origins(env_var: str, default: str = DEFAULT_CORS_ORIGINS) -> List[str]:
    raw = os.getenv(env_var, default)
    origins: List[str] = []
    for item in raw.split(","):
        origin = item.strip()
        if not origin:
            continue
        if origin == "*":
            logger.warning(
                "Origem wildcard '*' ignorada em %s por incompatibilidade Zero-Trust com allow_credentials=True.",
                env_var,
            )
            continue
        origins.append(origin)
    if not origins:
        origins = [item.strip() for item in default.split(",") if item.strip()]
    return origins


def _read_positive_int_env(
    env_var: str, default: int, minimum: int = 1, maximum: int = 10000
) -> int:
    raw = os.getenv(env_var)
    if raw is None:
        return default
    try:
        value = int(raw.strip())
    except ValueError:
        logger.warning("Valor inválido para %s=%r; usando padrão %d.", env_var, raw, default)
        return default
    return max(minimum, min(value, maximum))


# ─── Importação do núcleo ZIOS ────────────────────────────────────────────────
try:
    from core.zios import ZiosOrchestrator
    ZIOS_CORE_AVAILABLE = True
    logger.info("✅ ZiosOrchestrator carregado com sucesso.")
except Exception as e:
    ZIOS_CORE_AVAILABLE = False
    logger.warning(f"⚠️ ZiosOrchestrator indisponível ({e}). Usando fallback.")

# ─── Importação do Heimdall (segurança) ───────────────────────────────────────
def _load_heimdall():
    try:
        from heimdall import attach_heimdall, settings_from_env, ThreatDetector
        return attach_heimdall, settings_from_env, ThreatDetector
    except ModuleNotFoundError as exc:
        if exc.name != "heimdall":
            raise
        repo_root = Path(__file__).resolve().parent.parent
        if (repo_root / "heimdall").is_dir():
            repo_root_str = str(repo_root)
            if repo_root_str not in sys.path:
                sys.path.insert(0, repo_root_str)
            from heimdall import attach_heimdall, settings_from_env, ThreatDetector
            return attach_heimdall, settings_from_env, ThreatDetector

        logger.warning(
            "Pacote 'heimdall' indisponível no ambiente isolado; usando fallback de segurança."
        )

        def _fallback_attach_heimdall(*args, **kwargs) -> bool:
            return False

        class _FallbackThreatDetector:
            @classmethod
            def from_cidrs(cls, cidrs):
                return cls()

            def evaluate_ip(self, ip):
                class Verdict:
                    allowed = True
                    reason = "Heimdall indisponível"
                return Verdict()

        def _fallback_settings_from_env():
            class Settings:
                blocked_networks = set()
            return Settings()

        return _fallback_attach_heimdall, _fallback_settings_from_env, _FallbackThreatDetector


attach_heimdall, settings_from_env, ThreatDetector = _load_heimdall()

# ─── Memória de Sessão em memória (por user_id, com limite LRU) ───────────────
# Estrutura: { user_id: [{"role": "user"|"zios", "text": str}, ...] }
SESSION_MEMORY: "OrderedDict[str, List[Dict[str, str]]]" = OrderedDict()
MAX_SESSION_HISTORY = _read_positive_int_env(
    "ZIOS_MAX_SESSION_HISTORY", default=20, minimum=2, maximum=200
)
MAX_ACTIVE_SESSIONS = _read_positive_int_env(
    "ZIOS_MAX_ACTIVE_SESSIONS", default=500, minimum=1, maximum=10000
)
MAX_MESSAGE_CHARS = _read_positive_int_env(
    "ZIOS_MAX_MESSAGE_CHARS", default=4000, minimum=100, maximum=32000
)


def _append_session_message(user_id: str, role: str, text: str) -> List[Dict[str, str]]:
    if user_id in SESSION_MEMORY:
        SESSION_MEMORY.move_to_end(user_id)
    else:
        while len(SESSION_MEMORY) >= MAX_ACTIVE_SESSIONS:
            SESSION_MEMORY.popitem(last=False)
        SESSION_MEMORY[user_id] = []

    history = SESSION_MEMORY[user_id]
    history.append({"role": role, "text": text[:MAX_MESSAGE_CHARS]})
    if len(history) > MAX_SESSION_HISTORY:
        SESSION_MEMORY[user_id] = history[-MAX_SESSION_HISTORY:]
    return SESSION_MEMORY[user_id]


# ─── Modelos Pydantic ─────────────────────────────────────────────────────────
class ChatRequest(BaseModel):
    user_id: str = "anonymous"
    message: str
    mode: str = "geral"  # geral, pedagogico, juridico, dev, estrategico
    context: Optional[Dict[str, Any]] = None

class ChatResponse(BaseModel):
    user_id: str
    message: str
    response: str
    mode: str
    timestamp: str
    engine: str
    session_length: int

class ChatHistoryItem(BaseModel):
    role: str
    text: str

# ─── App FastAPI ──────────────────────────────────────────────────────────────
app = FastAPI(
    title="ZIOS — Pantheon IO Proactive Intelligence",
    description="Núcleo cognitivo autônomo do ecossistema Pantheon IO (anteriormente PentaIA).",
    version="3.1.0"
)

heimdall_active = attach_heimdall(app, service_name="zios")
try:
    _heimdall_detector = ThreatDetector.from_cidrs(settings_from_env().blocked_networks)
except Exception as exc:
    logger.warning("Falha ao configurar ThreatDetector do Heimdall: %s", exc)
    _heimdall_detector = ThreatDetector.from_cidrs(set())

cors_origins = _parse_cors_origins("ZIOS_CORS_ALLOW_ORIGINS")
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ─── Fallback de resposta quando Gemini está indisponível ─────────────────────
FALLBACK_RESPONSES = {
    "quem é você": "Sou o ZIOS — Zona de Inteligência Operacional Suprema. Começo como um tutorial de jogo, mas vou aprendendo com você para otimizar sua vida no LYV e tomar decisões cada vez mais autônomas.",
    "ajuda": "Posso ajudar a: escrever posts, resumir notícias do Mercúrio, sugerir conexões, analisar seu feed e responder perguntas. O que precisa?",
    "olá": "Sistema online. Pronto para otimizar sua experiência no LYV. Qual é sua missão?",
}

def _zios_fallback(message: str) -> str:
    msg_lower = message.lower()
    for key, response in FALLBACK_RESPONSES.items():
        if key in msg_lower:
            return response
    return f"Processando: '{message[:50]}...'. Meu núcleo neural está sincronizando com os servidores PentaIA. Tente novamente em instantes."

# ─── Importação dos subsistemas autônomos (EvolutionMesh, FinOps, MNEMOS, RBAC) ─
def _ensure_repo_root() -> None:
    repo_root = str(Path(__file__).resolve().parent.parent)
    if repo_root not in sys.path:
        sys.path.insert(0, repo_root)


_ensure_repo_root()

from heimdall.rbac import verify_jwt_rbac
from mercurio.bus import MercurioEventBus
from zios.core.finops import ChronosFinOpsTracker
from zios.core.memory import ZiosMemory
from zios.core.self_evolution import EvolutionMesh
from zios.db.vectors import SemanticMemoryStore, consolidate_semantic_memory

ZIOS_EVENT_BUS = MercurioEventBus()
EVOLUTION_MESH = EvolutionMesh(
    sandbox_root=os.getenv("ZIOS_EVOLUTION_SANDBOX_DIR", "sandbox/runtime/evolution"),
    bus=ZIOS_EVENT_BUS,
)
FINOPS_TRACKER = ChronosFinOpsTracker(
    db_path=os.getenv("ZIOS_FINOPS_DB_PATH", ":memory:"),
)
SEMANTIC_STORE = SemanticMemoryStore(
    db_path=os.getenv("ZIOS_VECTORS_DB_PATH", ":memory:"),
)


def _enforce_rbac(
    request: Request,
    required_scope: str,
    *,
    tenant_id: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Valida JWT/RBAC quando ZIOS_REQUIRE_JWT=true ou quando header Authorization é enviado."""
    require_jwt = os.getenv("ZIOS_REQUIRE_JWT", "false").strip().lower() in {"1", "true", "yes", "on"}
    auth_header = request.headers.get("authorization", "").strip()
    if not require_jwt and not auth_header:
        return None
    if not auth_header:
        raise HTTPException(status_code=401, detail="Authorization Bearer JWT obrigatório.")

    verdict = verify_jwt_rbac(
        auth_header,
        required_scope,
        secret=os.getenv("HEIMDALL_JWT_SECRET"),
        expected_tenant_id=tenant_id,
    )
    if not verdict.allowed:
        status_code = 403 if verdict.reason.startswith("missing_scope") or verdict.reason == "tenant_mismatch" else 401
        raise HTTPException(status_code=status_code, detail={"error": "rbac_denied", "reason": verdict.reason})
    return {
        "subject": verdict.claims.subject if verdict.claims else "",
        "role": verdict.claims.role if verdict.claims else "",
        "tenant_id": verdict.claims.tenant_id if verdict.claims else "",
    }


class EvolutionObserveRequest(BaseModel):
    service_name: str = Field(..., min_length=1)
    pattern_key: str = Field(..., min_length=1)
    signal: str = Field(..., min_length=1)
    outcome: str = "success"
    latency_ms: float = 0.0


class EvolutionProposeRequest(BaseModel):
    service_name: str = Field(..., min_length=1)
    capability_name: str = Field(..., min_length=1)
    goal: str = Field(..., min_length=1)
    code: str = Field(..., min_length=1)
    verification_snippet: str = ""
    project_id: str = "pentaia"


class EvolutionRollbackRequest(BaseModel):
    service_name: str = Field(..., min_length=1)
    capability_name: str = Field(..., min_length=1)
    project_id: str = "pentaia"


class FinOpsRecordRequest(BaseModel):
    model: str = "gemini-2.5-flash"
    tokens_in: int = Field(ge=0)
    tokens_out: int = Field(ge=0)
    project_id: str = "pentaia"
    service_name: str = "zios"
    latency_ms: float = 0.0


class MnemosConsolidateRequest(BaseModel):
    user_id: str = "anonymous"
    memory_db_path: Optional[str] = None


# ─── Endpoints ────────────────────────────────────────────────────────────────

@app.get("/")
async def root():
    return {
        "status": "OPERATIONAL",
        "engine": "ZIOS_PENTAIA_v3",
        "service": "Proactive-Intelligence",
        "core_available": ZIOS_CORE_AVAILABLE,
        "port": 8002,
        "timestamp": datetime.now().isoformat()
    }

@app.get("/health")
async def health():
    return {
        "status": "OPERATIONAL",
        "components": {
            "brain": "ACTIVE" if ZIOS_CORE_AVAILABLE else "FALLBACK",
            "memory": "ACTIVE",
            "resonance": "ACTIVE",
            "heimdall": "ACTIVE" if heimdall_active else "INACTIVE"
        }
    }


@app.post("/v1/chat/ask", response_model=ChatResponse)
async def chat_ask(req: ChatRequest):
    """
    Endpoint principal do ZIOS. Recebe uma mensagem do usuário e retorna
    a resposta do motor de IA (Gemini via ZiosOrchestrator).
    Mantém histórico de sessão por user_id em memória.
    """
    user_id = req.user_id or "anonymous"
    message = req.message.strip()

    if not message:
        raise HTTPException(status_code=400, detail="Mensagem não pode ser vazia.")

    # Adiciona mensagem do usuário ao histórico com limite LRU padronizado
    session_history = _append_session_message(user_id, "user", message)

    # Tenta processar com o núcleo real do ZIOS
    response_text = ""
    engine_used = "FALLBACK"

    if ZIOS_CORE_AVAILABLE:
        try:
            # Constrói contexto rico para o ZIOS
            context = {
                "user_id": user_id,
                "mode": req.mode,
                "session_history": session_history[-10:],  # Últimas 10 mensagens
                **(req.context or {})
            }

            orchestrator = ZiosOrchestrator(user_id)
            response_text = orchestrator.process(message, context)
            engine_used = "ZIOS_GEMINI_v3"
            logger.info(f"🧠 ZIOS respondeu para {user_id} no modo '{req.mode}'")
        except Exception as e:
            logger.error(f"❌ Erro no ZiosOrchestrator: {e}")
            response_text = _zios_fallback(message)
            engine_used = "ZIOS_FALLBACK"
    else:
        response_text = _zios_fallback(message)
        engine_used = "ZIOS_FALLBACK"

    # Adiciona resposta do ZIOS ao histórico respeitando limites de sessão e histórico
    session_history = _append_session_message(user_id, "zios", response_text)

    return ChatResponse(
        user_id=user_id,
        message=message,
        response=response_text,
        mode=req.mode,
        timestamp=datetime.now().isoformat(),
        engine=engine_used,
        session_length=len(session_history)
    )


@app.get("/v1/chat/history/{user_id}")
async def get_chat_history(user_id: str):
    """Retorna o histórico de sessão de um usuário."""
    if user_id in SESSION_MEMORY:
        SESSION_MEMORY.move_to_end(user_id)
        history = list(SESSION_MEMORY[user_id])
    else:
        history = []
    return {
        "user_id": user_id,
        "history": history,
        "count": len(history),
        "timestamp": datetime.now().isoformat()
    }


@app.delete("/v1/chat/history/{user_id}")
async def clear_chat_history(user_id: str):
    """Limpa o histórico de sessão de um usuário."""
    if user_id in SESSION_MEMORY:
        del SESSION_MEMORY[user_id]
    return {"status": "cleared", "user_id": user_id}


@app.get("/v1/proactive/heimdall/check")
async def heimdall_check(ip: str = Query(...)):
    logger.info(f"🔒 Heimdall verificando IP: {ip}")
    verdict = _heimdall_detector.evaluate_ip(ip)
    threat_detected = not verdict.allowed
    return {
        "status": "PROTECTED" if not threat_detected else "WARNING",
        "shield_level": "ELEVATED" if threat_detected else "OPTIMAL",
        "client_ip": ip,
        "threat_detected": threat_detected,
        "reason": verdict.reason,
        "heimdall": "active" if heimdall_active else "inactive",
        "recommendations": ["Ativar 2FA", "Revisar sessões ativas"] if threat_detected else [],
    }


@app.get("/api/v1/zios/status")
async def zios_status():
    return {
        "brain": "online" if ZIOS_CORE_AVAILABLE else "fallback",
        "memory_system": "synced",
        "resonance_engine": "calibrated",
        "active_sessions": len(SESSION_MEMORY),
        "gemini": "connected" if ZIOS_CORE_AVAILABLE else "disconnected",
        "evolution_mesh": EVOLUTION_MESH.mesh_status(),
    }


@app.get("/api/v1/evolution/mesh")
async def get_evolution_mesh_status(request: Request):
    """Status evolutivo de todos os 8 agentes/microsserviços (consumido pelo IO Hub)."""
    _enforce_rbac(request, "events:read")
    return EVOLUTION_MESH.mesh_status()


@app.post("/api/v1/evolution/observe")
async def observe_service_experience(body: EvolutionObserveRequest, request: Request):
    """Registra experiência de qualquer agente/microsserviço em MNEMOS e avalia gatilho evolutivo."""
    _enforce_rbac(request, "memory:write")
    valid_outcome = body.outcome if body.outcome in {"success", "failure", "slow", "gap"} else "success"
    loop = EVOLUTION_MESH.for_service(body.service_name)
    res = loop.observe(
        pattern_key=body.pattern_key,
        signal=body.signal,
        outcome=valid_outcome,  # type: ignore[arg-type]
        latency_ms=body.latency_ms,
    )
    return {
        "service_name": res.service_name,
        "pattern_key": res.pattern_key,
        "occurrences": res.occurrences,
        "should_evolve": res.should_evolve,
        "semantic_hits": res.semantic_hits,
    }


@app.post("/api/v1/evolution/propose")
async def propose_self_implementation(body: EvolutionProposeRequest, request: Request):
    """Submete auto-implementação segura auditada pelo penta-spec-cli (Heimdall v2) + ATENA."""
    _enforce_rbac(request, "evolution:propose", tenant_id=body.project_id if os.getenv("ZIOS_REQUIRE_JWT") == "true" else None)
    corr_id = request.headers.get("X-Correlation-ID")
    loop = EVOLUTION_MESH.for_service(body.service_name)
    outcome = await loop.self_implement(
        capability_name=body.capability_name,
        goal=body.goal,
        code=body.code,
        verification_snippet=body.verification_snippet,
        project_id=body.project_id,
        correlation_id=corr_id,
    )
    if not outcome.audit_passed:
        raise HTTPException(
            status_code=403,
            detail={
                "error": "blocked_by_heimdall",
                "service_name": outcome.service_name,
                "capability_name": outcome.capability_name,
                "stderr": outcome.stderr,
            },
        )
    return {
        "service_name": outcome.service_name,
        "capability_name": outcome.capability_name,
        "version": outcome.version,
        "status": outcome.status,
        "promoted": outcome.promoted,
        "rolled_back": outcome.rolled_back,
        "sha256": outcome.sha256,
        "stdout": outcome.stdout,
        "stderr": outcome.stderr,
    }


@app.post("/api/v1/evolution/rollback")
async def rollback_service_capability(body: EvolutionRollbackRequest, request: Request):
    """Reverte cirurgicamente uma capacidade auto-implementada para a versão anterior."""
    _enforce_rbac(request, "evolution:propose")
    loop = EVOLUTION_MESH.for_service(body.service_name)
    result = await loop.rollback_capability(
        body.capability_name,
        project_id=body.project_id,
        correlation_id=request.headers.get("X-Correlation-ID"),
    )
    if not result.get("rolled_back"):
        raise HTTPException(status_code=404, detail=result)
    return result


@app.post("/api/v1/finops/record")
async def record_finops_usage(body: FinOpsRecordRequest, request: Request):
    """Registra consumo LLM no ledger CHRONOS FinOps e emite alerta se ultrapassar orçamento."""
    _enforce_rbac(request, "events:write")
    corr_id = request.headers.get("X-Correlation-ID") or "chronos-http-finops"
    res = await FINOPS_TRACKER.record(
        model=body.model,
        tokens_in=body.tokens_in,
        tokens_out=body.tokens_out,
        project_id=body.project_id,
        service_name=body.service_name,
        latency_ms=body.latency_ms,
        correlation_id=corr_id,
        bus=ZIOS_EVENT_BUS,
    )
    return {
        "project_id": res.project_id,
        "service_name": res.service_name,
        "model": res.model,
        "cost_usd": res.cost_usd,
        "total_project_cost_usd": res.total_project_cost_usd,
        "budget_limit_usd": res.budget_limit_usd,
        "budget_status": res.budget_status,
    }


@app.get("/api/v1/finops/summary")
async def get_finops_summary(request: Request, project_id: Optional[str] = Query(default=None)):
    """Retorna o consolidado CHRONOS FinOps global ou por projeto."""
    _enforce_rbac(request, "events:read")
    return FINOPS_TRACKER.summary(project_id=project_id)


@app.post("/api/v1/mnemos/consolidate")
async def consolidate_user_memory(body: MnemosConsolidateRequest, request: Request):
    """Consolida memória episódica SQLite de um usuário em vetores semânticos MNEMOS."""
    _enforce_rbac(request, "memory:write")
    mem = ZiosMemory(user_id=body.user_id, db_path=body.memory_db_path)
    return consolidate_semantic_memory(body.user_id, memory=mem, vector_store=SEMANTIC_STORE)


@app.get("/api/v1/mnemos/search")
async def search_semantic_memory(
    request: Request,
    user_id: str = Query(...),
    q: str = Query(..., min_length=1),
    top_k: int = Query(default=5, ge=1, le=20),
):
    """Busca memórias consolidadas MNEMOS por similaridade de cosseno."""
    _enforce_rbac(request, "memory:read")
    hits = SEMANTIC_STORE.semantic_search(user_id, q, top_k=top_k)
    return {
        "user_id": user_id,
        "query": q,
        "hits": [
            {
                "memory_id": h.memory_id,
                "content": h.content,
                "similarity": h.similarity,
                "created_at": h.created_at,
            }
            for h in hits
        ],
    }


if __name__ == "__main__":
    import uvicorn

    port = int(os.getenv("PORT", "8002"))
    host = os.getenv("HOST", "0.0.0.0")
    reload = os.getenv("RELOAD", "true").lower() == "true"

    logger.info(f"🧠 Iniciando ZIOS v3 em {host}:{port}")

    uvicorn.run(
        "main:app",
        host=host,
        port=port,
        reload=reload,
        reload_dirs=["/app"] if reload else None,
        workers=1
    )
