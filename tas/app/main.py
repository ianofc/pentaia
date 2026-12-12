"""TAS Engine (Thalamus · SARA · Accubens) — Entrypoint principal FastAPI."""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

_REPO_ROOT = str(Path(__file__).resolve().parent.parent.parent)
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

try:
    from tas.app.api.v1.api import api_router
except ImportError:
    from app.api.v1.api import api_router

try:
    from heimdall import attach_heimdall
except ImportError:  # compatibilidade para execução isolada do serviço
    def attach_heimdall(*args, **kwargs):
        return False

logger = logging.getLogger("TAS_APP")
DEFAULT_CORS_ORIGINS = "http://localhost:8080,http://127.0.0.1:8080"


def _parse_cors_origins() -> list[str]:
    raw = os.getenv("TAS_CORS_ALLOW_ORIGINS", DEFAULT_CORS_ORIGINS)
    origins = [o.strip() for o in raw.split(",") if o.strip() and o.strip() != "*"]
    return origins or [o.strip() for o in DEFAULT_CORS_ORIGINS.split(",")]


app = FastAPI(title="TAS Engine — Pantheon IO", version="2.0.0")
heimdall_active = attach_heimdall(app, service_name="tas")

app.add_middleware(
    CORSMiddleware,
    allow_origins=_parse_cors_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.exception("Erro interno no TAS Engine: %s", exc)
    return JSONResponse(status_code=500, content={"detail": "Internal TAS error"})


app.include_router(api_router, prefix="/api/v1")


@app.get("/")
async def root():
    return {"status": "online", "service": "tas", "heimdall_active": bool(heimdall_active)}


@app.get("/health")
async def health():
    return {
        "status": "online",
        "security": {"heimdall": "active" if heimdall_active else "inactive"},
    }
