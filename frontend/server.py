"""Pantheon IO Command Deck — Servidor FastAPI + Frontend Aurora Glass (Light Mode).

Serve a interface web interativa em Tema Claro (Aurora Glass) e expõe a API REST
ao vivo conectada ao `PantheonMeshRuntime` (todos os 8 agentes + EvolutionMesh +
MNEMOS vetorial + CHRONOS FinOps + Mercúrio Event Bus + Heimdall Zero-Trust).
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from agents_skeleton import ECOSYSTEM_AGENTS, render_summary
from heimdall import attach_heimdall
from mercurio.trace_budget import HybridIntentRouter, TraceBudget
from pantheon_bootstrap import PantheonMeshRuntime


def _load_penta_spec_cli():
    """Carrega o pacote global `penta-spec-cli` (Build-Time) sem duplicar sua lógica."""
    try:
        import spec_scanner as cli_core  # type: ignore

        return cli_core
    except ImportError:
        cli_dir = Path(os.getenv("PENTA_SPEC_CLI_DIR", r"C:\Users\Ian Santos\Desktop\VSCODE\penta-spec-cli"))
        if cli_dir.is_dir() and str(cli_dir) not in sys.path:
            sys.path.insert(0, str(cli_dir))
            import spec_scanner as cli_core  # type: ignore

            return cli_core
        return None


def _resolve_target_project(raw_path: str | None) -> Path:
    target = Path(raw_path.strip()).expanduser() if raw_path and raw_path.strip() else _REPO_ROOT
    resolved = target.resolve()
    if not resolved.exists() or not resolved.is_dir():
        raise HTTPException(status_code=400, detail=f"Diretório alvo não encontrado: {resolved}")
    return resolved

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | PENTAIA_CONSOLE: %(message)s",
)
logger = logging.getLogger("PENTAIA_CONSOLE")

STATIC_DIR = Path(__file__).resolve().parent / "static"
DEFAULT_CORS_ORIGINS = "http://localhost:8080,http://127.0.0.1:8080"


def _parse_cors_origins() -> list[str]:
    raw = os.getenv("PENTAIA_CONSOLE_CORS_ALLOW_ORIGINS", DEFAULT_CORS_ORIGINS)
    origins = [o.strip() for o in raw.split(",") if o.strip() and o.strip() != "*"]
    return origins or [o.strip() for o in DEFAULT_CORS_ORIGINS.split(",")]


class SignalRequest(BaseModel):
    source: str = Field(default="whatsapp", min_length=1)
    project_id: str = Field(default="hemera-os", min_length=1)
    summary: str = Field(..., min_length=1)
    priority: str = Field(default="high")
    weight: int = Field(default=3, ge=0, le=10)
    extra: dict[str, Any] = Field(default_factory=dict)


class ObserveRequest(BaseModel):
    service_name: str = Field(..., min_length=1)
    pattern_key: str = Field(..., min_length=1)
    signal: str = Field(..., min_length=1)
    outcome: str = Field(default="gap")
    latency_ms: float = Field(default=42.0, ge=0.0)


class EvolveRequest(BaseModel):
    service_name: str = Field(..., min_length=1)
    capability_name: str = Field(..., min_length=1)
    goal: str = Field(..., min_length=1)
    code: str = Field(..., min_length=1)
    verification_snippet: str = Field(default="")
    project_id: str = Field(default="pentaia", min_length=1)


class RollbackRequest(BaseModel):
    service_name: str = Field(..., min_length=1)
    capability_name: str = Field(..., min_length=1)
    project_id: str = Field(default="pentaia", min_length=1)


class FinOpsTrackRequest(BaseModel):
    model: str = Field(default="gemini-2.5-flash")
    tokens_in: int = Field(default=1200, ge=0)
    tokens_out: int = Field(default=450, ge=0)
    project_id: str = Field(default="hemera-os", min_length=1)
    service_name: str = Field(default="zios", min_length=1)


class CliProjectRequest(BaseModel):
    project_path: str = Field(default="")


class CliStackRequest(BaseModel):
    description: str = Field(..., min_length=3)


class CliDocsRequest(BaseModel):
    project_path: str = Field(default="")
    mode: str = Field(default="readme")
    write: bool = Field(default=False)
    offline: bool = Field(default=True)


class AutonomyAarEventRequest(BaseModel):
    user_id: str = Field(default="operador-piloto", min_length=1)
    pattern_key: str = Field(default="hemera.aviso_turma", min_length=1)
    event_type: str = Field(default="proposta_gerada", min_length=1)
    project_id: str = Field(default="hemera-os", min_length=1)
    notes: str = Field(default="")


class HybridRoutingSimRequest(BaseModel):
    text: str = Field(..., min_length=1)
    used_tokens: int = Field(default=0, ge=0)
    max_tokens: int = Field(default=8000, ge=0)
    elapsed_ms: float = Field(default=150.0, ge=0.0)
    deadline_ms: float = Field(default=3000.0, gt=0.0)
    requires_deep_reasoning: bool = Field(default=False)
    local_cosine_similarity: float = Field(default=0.0, ge=0.0, le=1.0)


def create_app(*, data_dir: str | Path | None = None) -> FastAPI:
    """Cria a aplicação FastAPI do Command Deck conectada a uma instância `PantheonMeshRuntime`."""
    resolved_dir = data_dir
    if resolved_dir is None:
        env_dir = os.getenv("PANTHEON_CONSOLE_DATA_DIR") or os.getenv("PENTAIA_CONSOLE_DATA_DIR", "").strip()
        resolved_dir = Path(env_dir) if env_dir else (_REPO_ROOT / "sandbox" / "runtime" / "console_data")

    runtime = PantheonMeshRuntime(
        data_dir=resolved_dir,
        project_budgets_usd={
            "hemera-os": 1.0,
            "lyv": 1.0,
            "pantheon-io": 2.0,
            "pentaia": 2.0,
            "rpg-historico": 1.0,
        },
        auto_evolve_threshold=2,
    )

    application = FastAPI(
        title="Pantheon IO Command Deck — Ecossistema Multi-Agente",
        description="Painel operacional Aurora Glass (Light Mode) dos 8 agentes do Pantheon IO + EvolutionMesh.",
        version="2.0.0",
    )
    heimdall_active = attach_heimdall(application, service_name="frontend")

    application.add_middleware(
        CORSMiddleware,
        allow_origins=_parse_cors_origins(),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    application.state.runtime = runtime
    application.state.heimdall_active = heimdall_active

    if STATIC_DIR.is_dir():
        application.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @application.get("/", include_in_schema=False)
    async def serve_index():
        index_path = STATIC_DIR / "index.html"
        if not index_path.is_file():
            raise HTTPException(status_code=404, detail="Frontend index.html não encontrado.")
        return FileResponse(str(index_path))

    @application.get("/api/health")
    async def api_health():
        return {
            "status": "OPERATIONAL",
            "service": "pantheon-io-command-deck",
            "platform": "Pantheon IO",
            "theme": "aurora-glass-light",
            "heimdall_active": bool(application.state.heimdall_active),
        }

    @application.get("/api/overview")
    async def api_overview():
        rt: PantheonMeshRuntime = application.state.runtime
        mesh = rt.evolution_mesh.mesh_status()
        agents_payload = []
        for agent in ECOSYSTEM_AGENTS:
            evo_info = mesh["per_service"].get(agent.code, {})
            agents_payload.append(
                {
                    "code": agent.code,
                    "display_name": agent.display_name,
                    "layer": agent.layer,
                    "role": agent.role,
                    "port": agent.port,
                    "protocol_name": agent.protocol_name,
                    "functions_total": len(agent.functions),
                    "functions_implemented": sum(1 for f in agent.functions if f.status == "implemented"),
                    "learned_patterns": evo_info.get("learned_patterns", 0),
                    "promoted_capabilities": evo_info.get("promoted_capabilities", 0),
                    "functions": [
                        {
                            "name": f.name,
                            "signature": f.signature,
                            "responsibility": f.responsibility,
                            "status": f.status,
                            "location": f.location,
                        }
                        for f in agent.functions
                    ],
                }
            )
        return {
            "skeleton_summary": render_summary(),
            "runtime_status": rt.status(),
            "agents": agents_payload,
            "recent_events": [ev.model_dump(mode="json") for ev in rt.bus.history(limit=30)][::-1],
            "dead_letters": [
                {
                    "event_id": dl.event_id,
                    "correlation_id": dl.correlation_id,
                    "topic": dl.topic,
                    "reason": dl.reason,
                    "recorded_at": dl.recorded_at.isoformat(),
                }
                for dl in rt.bus.dead_letters(limit=20)
            ][::-1],
        }

    @application.post("/api/signals")
    async def api_ingest_signal(body: SignalRequest, request: Request):
        rt: PantheonMeshRuntime = application.state.runtime
        payload: dict[str, Any] = {
            "summary": body.summary,
            "priority": body.priority,
            "weight": body.weight,
            **body.extra,
        }
        result = await rt.ingest_signal(
            body.source,
            payload,
            project_id=body.project_id,
            correlation_id=request.headers.get("X-Correlation-ID"),
        )
        if result["blocked"]:
            raise HTTPException(
                status_code=403,
                detail={
                    "error": "blocked_by_heimdall",
                    "message": "Payload bloqueado pela blindagem Zero-Trust do Heimdall.",
                    "correlation_id": result["event"].correlation_id,
                },
            )
        return {
            "accepted": result["accepted"],
            "event": result["event"].model_dump(mode="json"),
            "decisions": [d.model_dump(mode="json") for d in result["decisions"]],
        }

    @application.post("/api/evolution/observe")
    async def api_evolution_observe(body: ObserveRequest):
        rt: PantheonMeshRuntime = application.state.runtime
        loop = rt.evolution_mesh.for_service(body.service_name)
        valid_outcome = body.outcome if body.outcome in {"success", "failure", "slow", "gap"} else "gap"
        obs = loop.observe(
            pattern_key=body.pattern_key,
            signal=body.signal,
            outcome=valid_outcome,  # type: ignore[arg-type]
            latency_ms=body.latency_ms,
        )
        return {
            "service_name": obs.service_name,
            "pattern_key": obs.pattern_key,
            "occurrences": obs.occurrences,
            "should_evolve": obs.should_evolve,
            "semantic_hits": obs.semantic_hits,
        }

    @application.post("/api/evolution/implement")
    async def api_evolution_implement(body: EvolveRequest, request: Request):
        rt: PantheonMeshRuntime = application.state.runtime
        outcome = await rt.evolve_service(
            body.service_name,
            capability_name=body.capability_name,
            goal=body.goal,
            code=body.code,
            verification_snippet=body.verification_snippet,
            project_id=body.project_id,
            correlation_id=request.headers.get("X-Correlation-ID"),
        )
        return {
            "service_name": outcome.service_name,
            "capability_name": outcome.capability_name,
            "version": outcome.version,
            "status": outcome.status,
            "promoted": outcome.promoted,
            "rolled_back": outcome.rolled_back,
            "audit_passed": outcome.audit_passed,
            "sha256": outcome.sha256,
            "stdout": outcome.stdout,
            "stderr": outcome.stderr,
        }

    @application.post("/api/evolution/rollback")
    async def api_evolution_rollback(body: RollbackRequest, request: Request):
        rt: PantheonMeshRuntime = application.state.runtime
        loop = rt.evolution_mesh.for_service(body.service_name)
        res = await loop.rollback_capability(
            body.capability_name,
            project_id=body.project_id,
            correlation_id=request.headers.get("X-Correlation-ID"),
        )
        if not res.get("rolled_back"):
            raise HTTPException(status_code=404, detail=res)
        return res

    @application.get("/api/evolution/capabilities")
    async def api_list_capabilities():
        rt: PantheonMeshRuntime = application.state.runtime
        mesh_status = rt.evolution_mesh.mesh_status()
        result: dict[str, Any] = {}
        for svc in mesh_status["services_enabled"]:
            caps = rt.evolution_mesh.for_service(svc).list_capabilities()
            if caps:
                result[svc] = caps
        return {"capabilities": result}

    @application.post("/api/mnemos/consolidate")
    async def api_mnemos_consolidate():
        rt: PantheonMeshRuntime = application.state.runtime
        return rt.consolidate_memory()

    @application.get("/api/mnemos/search")
    async def api_mnemos_search(q: str = Query(..., min_length=1), top_k: int = Query(default=5, ge=1, le=20)):
        rt: PantheonMeshRuntime = application.state.runtime
        rt.consolidate_memory()
        hits = rt.vectors.semantic_search(rt.memory.user_id, q, top_k=top_k)
        return {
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

    @application.post("/api/finops/record")
    async def api_finops_record(body: FinOpsTrackRequest, request: Request):
        rt: PantheonMeshRuntime = application.state.runtime
        res = await rt.finops.record(
            model=body.model,
            tokens_in=body.tokens_in,
            tokens_out=body.tokens_out,
            project_id=body.project_id,
            service_name=body.service_name,
            correlation_id=request.headers.get("X-Correlation-ID") or "console-finops",
            bus=rt.bus,
        )
        return {
            "project_id": res.project_id,
            "model": res.model,
            "cost_usd": res.cost_usd,
            "total_project_cost_usd": res.total_project_cost_usd,
            "budget_limit_usd": res.budget_limit_usd,
            "budget_status": res.budget_status,
        }

    @application.get("/api/cli/status")
    async def api_cli_status():
        cli_core = _load_penta_spec_cli()
        return {
            "available": cli_core is not None,
            "module_path": str(getattr(cli_core, "__file__", "")) if cli_core else None,
            "default_project": str(_REPO_ROOT),
            "standalone_url": os.getenv("PENTA_SPEC_CLI_URL", "http://127.0.0.1:8787"),
        }

    @application.post("/api/cli/doctor")
    async def api_cli_doctor(body: CliProjectRequest):
        cli_core = _load_penta_spec_cli()
        if cli_core is None:
            raise HTTPException(status_code=503, detail="penta-spec-cli não está instalado neste ambiente.")
        target = _resolve_target_project(body.project_path)
        report = cli_core.run_project_doctor(target)
        return report.model_dump(mode="json")

    @application.post("/api/cli/qa")
    async def api_cli_qa(body: CliProjectRequest):
        cli_core = _load_penta_spec_cli()
        if cli_core is None:
            raise HTTPException(status_code=503, detail="penta-spec-cli não está instalado neste ambiente.")
        target = _resolve_target_project(body.project_path)
        report = cli_core.analyze_qa_coverage(target)
        return report.model_dump(mode="json")

    @application.post("/api/cli/stack")
    async def api_cli_stack(body: CliStackRequest):
        cli_core = _load_penta_spec_cli()
        if cli_core is None:
            raise HTTPException(status_code=503, detail="penta-spec-cli não está instalado neste ambiente.")
        rec = cli_core.choose_project_stack_offline(body.description)
        return rec.model_dump(mode="json")

    @application.get("/api/cli/memory")
    async def api_cli_memory(project_path: str = Query(default="")):
        cli_core = _load_penta_spec_cli()
        if cli_core is None:
            raise HTTPException(status_code=503, detail="penta-spec-cli não está instalado neste ambiente.")
        target = _resolve_target_project(project_path)
        return cli_core.load_project_memory(target)

    @application.post("/api/cli/docs")
    async def api_cli_docs(body: CliDocsRequest):
        cli_core = _load_penta_spec_cli()
        if cli_core is None:
            raise HTTPException(status_code=503, detail="penta-spec-cli não está instalado neste ambiente.")
        target = _resolve_target_project(body.project_path)
        mode = body.mode if body.mode in {"readme", "architecture", "full"} else "readme"
        report = cli_core.run_clio_docs(
            target,
            mode=mode,
            write=body.write,
            offline=body.offline,
        )
        return report.model_dump(mode="json")

    @application.get("/api/autonomy/aar")
    async def api_autonomy_aar(user_id: str | None = Query(default=None)):
        rt: PantheonMeshRuntime = application.state.runtime
        return rt.temis.aar_summary(user_id=user_id)

    @application.post("/api/autonomy/event")
    async def api_autonomy_event(body: AutonomyAarEventRequest):
        rt: PantheonMeshRuntime = application.state.runtime
        try:
            return await rt.temis.record_aar_event(
                user_id=body.user_id,
                pattern_key=body.pattern_key,
                event_type=body.event_type,  # type: ignore[arg-type]
                project_id=body.project_id,
                notes=body.notes,
                bus=rt.bus,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @application.post("/api/routing/simulate")
    async def api_routing_simulate(body: HybridRoutingSimRequest):
        router = HybridIntentRouter(
            default_max_tokens=body.max_tokens,
            default_deadline_ms=body.deadline_ms,
        )
        budget = TraceBudget(
            trace_id="console-routing-sim",
            max_tokens=body.max_tokens,
            used_tokens=body.used_tokens,
            elapsed_ms=body.elapsed_ms,
            deadline_ms=body.deadline_ms,
        )
        decision = router.route(
            body.text,
            budget=budget,
            requires_deep_reasoning=body.requires_deep_reasoning,
            local_cosine_similarity=body.local_cosine_similarity,
        )
        return decision.model_dump(mode="json")

    return application


app = create_app()


if __name__ == "__main__":
    import uvicorn

    port = int(os.getenv("PENTAIA_CONSOLE_PORT", "8080"))
    host = os.getenv("PENTAIA_CONSOLE_HOST", "127.0.0.1")
    logger.info("Iniciando PentaIA Command Deck (Aurora Glass Light Mode) em http://%s:%d", host, port)
    uvicorn.run(app, host=host, port=port, log_level="info")
