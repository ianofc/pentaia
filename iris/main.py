# iris/main.py

import logging
import os
import sys
from datetime import datetime
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware

_REPO_ROOT = str(Path(__file__).resolve().parent.parent)
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

try:
    from iris.core.sattr_logic import SATTR
    from iris.collectors.webhooks import IrisWebhookIngestor
    from iris.workers.scheduler import IrisAsyncScheduler
except ModuleNotFoundError as exc:
    if exc.name not in {"iris", "iris.core", "iris.core.sattr_logic", "iris.collectors", "iris.workers"}:
        raise
    from core.sattr_logic import SATTR
    from collectors.webhooks import IrisWebhookIngestor
    from workers.scheduler import IrisAsyncScheduler

from mercurio.bus import MercurioEventBus

# --- CONFIGURAÇÃO DE LOGGING DE ALTA DISPONIBILIDADE ---
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | IRIS_NODE: %(message)s"
)
logger = logging.getLogger("IRIS_MAIN")

DEFAULT_CORS_ORIGINS = "http://localhost:8080,http://127.0.0.1:8080"


def _parse_cors_origins(env_var: str, default: str = DEFAULT_CORS_ORIGINS) -> list[str]:
    raw = os.getenv(env_var, default)
    origins: list[str] = []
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


def _load_attach_heimdall():
    try:
        from heimdall import attach_heimdall as _attach
        return _attach
    except ModuleNotFoundError as exc:
        if exc.name != "heimdall":
            raise
        repo_root = Path(__file__).resolve().parent.parent
        if (repo_root / "heimdall").is_dir():
            repo_root_str = str(repo_root)
            if repo_root_str not in sys.path:
                sys.path.insert(0, repo_root_str)
            from heimdall import attach_heimdall as _attach
            return _attach
        logger.warning(
            "Pacote 'heimdall' indisponível no ambiente isolado; IRIS iniciará sem middleware Heimdall."
        )
        return None


# --- INSTANCIAÇÃO DO CORE SATTR, BARRAMENTO, WEBHOOKS E SCHEDULER ---
# Inicializamos aqui para persistência de memória do motor pytrends
sattr_engine = SATTR()
IRIS_EVENT_BUS = MercurioEventBus()
IRIS_WEBHOOK_INGESTOR = IrisWebhookIngestor(
    bus=IRIS_EVENT_BUS,
    webhook_secret=os.getenv("IRIS_WEBHOOK_SECRET") or None,
    default_project_id=os.getenv("IRIS_DEFAULT_PROJECT_ID", "pentaia"),
)
IRIS_SCHEDULER = IrisAsyncScheduler(
    scan_fn=lambda: sattr_engine.perform_scan(),
    interval_s=float(os.getenv("IRIS_SCAN_INTERVAL_S", "300")),
    bus=IRIS_EVENT_BUS,
    project_id=os.getenv("IRIS_DEFAULT_PROJECT_ID", "pentaia"),
)

# --- DEFINIÇÃO DA APP COM METADADOS DE SÉCULO XXII ---
app = FastAPI(
    title="IRIS OMEGA - Neural Vision Interface",
    description="Portal de entrada do sistema SATTR (Systemic Algorithm for Real-time Trends & Resonance). Responsável pela varredura espectral de dados globais e intenção de busca.",
    version="2.0.1",
    contact={
        "name": "PentaIA Engineering Hub",
        "url": "http://pentaia.internal",
    }
)

# --- MIDDLEWARE: SEGURANÇA ZERO-TRUST (HEIMDALL) E CORS ---
attach_heimdall = _load_attach_heimdall()
heimdall_active = (
    attach_heimdall(app, service_name="iris") if attach_heimdall is not None else False
)

cors_origins = _parse_cors_origins("IRIS_CORS_ALLOW_ORIGINS")
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/", tags=["Diagnostic"])
async def health_check():
    """
    Retorna o status vital do Nó de Visão IRIS.
    Verifica se o motor SATTR está carregado e pronto para varredura.
    """
    return {
        "node_id": "IRIS-OMEGA-UNIT-01",
        "service": "IRIS",
        "status": "OPERATIONAL",
        "mode": "REALTIME_SPECTRAL_SCAN",
        "timestamp": datetime.now().isoformat(),
        "engine_ready": sattr_engine is not None,
        "heimdall_active": heimdall_active,
    }

@app.get("/scan/full", tags=["Intelligence"])
async def perform_full_spectrum_scan(response: Response):
    """
    Executa a varredura completa multicamada (Pytrends + RSS).
    Retorna o bundle de tendências ordenado por momentum gravitacional.
    """
    try:
        logger.info("Solicitação de varredura profunda recebida.")
        
        # Executa o algoritmo Iris-Omega
        scan_data = sattr_engine.perform_scan()
        
        # Adicionamos um Header customizado para o Mercúrio identificar a versão do motor
        response.headers["X-PentaIA-Engine"] = scan_data.get("engine_version", "unknown")
        
        if scan_data.get("status") == "waiting_pulse":
            logger.warning("Varredura concluída com dados de fallback (Modo de Espera).")
        else:
            logger.info(f"Varredura concluída. {len(scan_data.get('google_trends', []))} tendências filtradas.")

        return scan_data

    except Exception as e:
        logger.critical(f"Falha Crítica na Interface de Visão: {str(e)}")
        raise HTTPException(
            status_code=500,
            detail={
                "error": "Neural Vision Disruption",
                "message": "Ocorreu uma falha na ressonância dos dados durante a varredura profunda.",
                "remedy": "Verifique a conectividade do nó IRIS com os serviços externos."
            }
        )


@app.post("/api/v1/iris/webhooks/{source}", tags=["Webhooks"])
async def receive_iris_webhook(source: str, request: Request):
    """Recebe webhooks (WhatsApp, GitHub, alertas), valida HMAC e publica sob Heimdall."""
    raw_body = await request.body()
    try:
        payload = await request.json()
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Payload JSON inválido.") from exc

    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Payload JSON deve ser um objeto.")

    signature = (
        request.headers.get("X-PentaIA-Signature")
        or request.headers.get("X-Hub-Signature-256")
    )
    try:
        event, pub_result = await IRIS_WEBHOOK_INGESTOR.ingest(
            source,
            payload,
            project_id=payload.get("project_id"),
            correlation_id=request.headers.get("X-Correlation-ID"),
            signature=signature,
            raw_body=raw_body,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc

    if pub_result is not None and pub_result.blocked:
        raise HTTPException(
            status_code=403,
            detail={"error": "blocked_by_heimdall", "reasons": pub_result.block_reasons},
        )

    return {
        "accepted": True,
        "event": event.model_dump(mode="json"),
    }


@app.get("/api/v1/iris/scheduler/status", tags=["Scheduler"])
async def get_iris_scheduler_status():
    """Retorna métricas do agendador assíncrono de coletas do IRIS."""
    s = IRIS_SCHEDULER.stats
    return {
        "runs_completed": s.runs_completed,
        "runs_failed": s.runs_failed,
        "events_published": s.events_published,
        "last_run_at": s.last_run_at.isoformat() if s.last_run_at else None,
        "last_error": s.last_error,
        "interval_s": IRIS_SCHEDULER.interval_s,
    }


@app.post("/api/v1/iris/scheduler/trigger", tags=["Scheduler"])
async def trigger_iris_scheduled_scan():
    """Dispara uma coleta agendada sob demanda e publica no barramento Mercúrio."""
    event = await IRIS_SCHEDULER.run_once()
    if event is None:
        raise HTTPException(status_code=500, detail=IRIS_SCHEDULER.stats.last_error or "Falha na coleta.")
    return {
        "triggered": True,
        "event": event.model_dump(mode="json"),
        "runs_completed": IRIS_SCHEDULER.stats.runs_completed,
    }

# --- BOOTSTRAP DO SISTEMA ---
if __name__ == "__main__":
    # Rodando na porta 8003 conforme arquitetura PentaIA
    logger.info("Iniciando Nó IRIS OMEGA na porta 8003...")
    uvicorn.run(
        "main:app", 
        host="0.0.0.0", 
        port=8003, 
        reload=True, 
        reload_dirs=["/app"],  # Limita watch
        reload_includes=["*.py"],
        workers=1,
        access_log=True
    )