"""Aplicação HTTP FastAPI protegida pelo Heimdall para os 16 agentes especializados do Pantheon IO."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI

from heimdall.integration import attach_heimdall

ANATOMICAL_ORGANS: tuple[dict[str, str], ...] = (
    # 7 Órgãos Anatômicos
    {"code": "atlas", "mythology": "ATLAS", "organ": "Esqueleto & Coluna Vertebral", "module": "pantheon_agents.atlas"},
    {"code": "temis", "mythology": "TÊMIS", "organ": "Bússola Moral & Consciência Ética", "module": "pantheon_agents.temis"},
    {"code": "orfeu", "mythology": "ORFEU", "organ": "Ouvidos & Voz (Áudio/STT/TTS)", "module": "pantheon_agents.orfeu"},
    {"code": "demeter", "mythology": "DEMÉTER", "organ": "Sistema Digestivo (ETL & Chunking)", "module": "pantheon_agents.demeter"},
    {"code": "hipnos", "mythology": "HIPNOS", "organ": "Sono & Sonho (Consolidação Noturna)", "module": "pantheon_agents.hipnos"},
    {"code": "perseu", "mythology": "PERSEU", "organ": "Pés / Sandálias Aladas (Ação Externa)", "module": "pantheon_agents.perseu"},
    {"code": "argos", "mythology": "ARGOS", "organ": "Pele & Sensores Táteis (Telemetria)", "module": "pantheon_agents.argos"},
    # 5 Vingadores
    {"code": "thor", "mythology": "THOR", "organ": "Tempestade Paralela (Fan-Out/Fan-In)", "module": "pantheon_agents.thor"},
    {"code": "prometeu", "mythology": "PROMETEU", "organ": "Oráculo What-If & Simulação FinOps", "module": "pantheon_agents.prometeu"},
    {"code": "loki", "mythology": "LOKI", "organ": "Chaos Engineering & Red-Team Zero-Trust", "module": "pantheon_agents.loki"},
    {"code": "odisseu", "mythology": "ODISSEU", "organ": "Estrategista Tático & Orquestrador DAG", "module": "pantheon_agents.odisseu"},
    {"code": "ariadne", "mythology": "ARIADNE", "organ": "Fio de Linhagem Causal & Grafos", "module": "pantheon_agents.ariadne"},
    # 4 Multiverso (Marvel / DC / X-Men / BR)
    {"code": "apolo", "mythology": "APOLO", "organ": "Visão Espectral & Inspeção de Mídia", "module": "pantheon_agents.apolo"},
    {"code": "proteu", "mythology": "PROTEU", "organ": "Adaptador Polimórfico de Schemas", "module": "pantheon_agents.proteu"},
    {"code": "delfos", "mythology": "DELFOS", "organ": "Oráculo Federado de Conhecimento", "module": "pantheon_agents.delfos"},
    {"code": "fenix", "mythology": "FÊNIX", "organ": "Disaster Recovery & Renascimento Atômico", "module": "pantheon_agents.fenix"},
)


def create_pantheon_agents_app() -> FastAPI:
    """Cria a aplicação FastAPI protegida pelo Heimdall para inspeção dos 16 agentes especializados."""
    app = FastAPI(
        title="Pantheon IO · Órgãos & Agentes Multiverso",
        version="2.1.0",
        description="Camada de 16 agentes especializados do Pantheon IO protegida pelo HeimdallMiddleware.",
    )
    attach_heimdall(app, service_name="pantheon_agents")

    @app.get("/health")
    async def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "service": "pantheon_agents",
            "organs_count": len(ANATOMICAL_ORGANS),
            "organs": [item["code"] for item in ANATOMICAL_ORGANS],
        }

    @app.get("/organs")
    async def list_organs() -> dict[str, Any]:
        return {
            "total": len(ANATOMICAL_ORGANS),
            "organs": list(ANATOMICAL_ORGANS),
        }

    return app


app = create_pantheon_agents_app()

__all__ = ["ANATOMICAL_ORGANS", "app", "create_pantheon_agents_app"]
