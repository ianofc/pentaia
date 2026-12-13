"""Testes determinísticos da Telemetria AAR (ZIOS + TÊMIS) e rotas do Command Deck."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from frontend.server import create_app
from mercurio.bus import MercurioEventBus, PantheonEvent
from pantheon_agents.temis import TemisGovernanceAgent


@pytest.mark.asyncio
async def test_temis_aar_promotion_above_90pct_at_10_and_instant_demotion_on_single_rejection() -> None:
    bus = MercurioEventBus(enforce_heimdall=True)
    events: list[PantheonEvent] = []
    bus.subscribe("temis.#", lambda e: events.append(e))

    temis = TemisGovernanceAgent(":memory:", default_bus=bus)

    # 1) Proposta gerada + 9 confirmações sem edição -> ainda exige confirmação (< 10)
    await temis.record_aar_event(
        user_id="prof-ana", pattern_key="hemera.aviso_turma", event_type="proposta_gerada", project_id="hemera-os"
    )
    for _ in range(9):
        res = await temis.record_aar_event(
            user_id="prof-ana", pattern_key="hemera.aviso_turma", event_type="confirmada_sem_edicao", project_id="hemera-os"
        )
        assert res["current_mode"] == "require_confirmation"

    # 2) 10ª confirmação sem edição (10/10 = 100% > 90%) -> promove para autonomous_silent
    promoted = await temis.record_aar_event(
        user_id="prof-ana", pattern_key="hemera.aviso_turma", event_type="confirmada_sem_edicao", project_id="hemera-os"
    )
    assert promoted["current_mode"] == "autonomous_silent"
    assert promoted["transition"] == "promoted_to_autonomous_silent"
    assert any(e.topic == "temis.autonomy.promoted" for e in events)

    # 3) 1 única rejeição em modo autônomo -> rebaixamento IMEDIATO para require_confirmation
    demoted = await temis.record_aar_event(
        user_id="prof-ana", pattern_key="hemera.aviso_turma", event_type="rejeitada", project_id="hemera-os", notes="enviou para turma errada"
    )
    assert demoted["current_mode"] == "require_confirmation"
    assert demoted["transition"] == "demoted_to_require_confirmation"
    assert any(e.topic == "temis.autonomy.demoted" and e.priority == "high" for e in events)

    # 4) Após rebaixamento, precisa reconquistar 10 confirmações limpas na nova janela
    after_demotion = await temis.record_aar_event(
        user_id="prof-ana", pattern_key="hemera.aviso_turma", event_type="confirmada_sem_edicao", project_id="hemera-os"
    )
    assert after_demotion["current_mode"] == "require_confirmation"
    assert after_demotion["window_confirmed_without_edit"] == 1

    # 5) Resumo consolidado e 0 dead letters
    summary = temis.aar_summary(user_id="prof-ana")
    assert summary["counts"]["proposta_gerada"] == 1
    assert summary["counts"]["confirmada_sem_edicao"] == 11
    assert summary["counts"]["rejeitada"] == 1
    assert summary["patterns"][0]["demotions"] == 1
    assert len(bus.dead_letters()) == 0


def test_command_deck_aar_and_hybrid_routing_endpoints(tmp_path: Path) -> None:
    app = create_app(data_dir=tmp_path / "aar_console")
    client = TestClient(app)

    # Registra eventos AAR via HTTP
    for ev in ("proposta_gerada", "confirmada_sem_edicao", "editada_pelo_usuario"):
        r = client.post(
            "/api/autonomy/event",
            json={
                "user_id": "piloto-01",
                "pattern_key": "lyv.resumo_feed",
                "event_type": ev,
                "project_id": "lyv",
            },
        )
        assert r.status_code == 200

    aar = client.get("/api/autonomy/aar", params={"user_id": "piloto-01"})
    assert aar.status_code == 200
    body = aar.json()
    assert body["counts"]["proposta_gerada"] == 1
    assert body["counts"]["confirmada_sem_edicao"] == 1
    assert body["counts"]["editada_pelo_usuario"] == 1
    assert body["aar_unmodified_pct"] == 50.0
    assert body["aar_accepted_pct"] == 100.0

    # Simulador de roteamento híbrido degradando pro -> flash acima de 70% de tokens
    sim = client.post(
        "/api/routing/simulate",
        json={
            "text": "Diagnosticar causa raiz e propor arquitetura multi-regiao",
            "used_tokens": 6000,
            "max_tokens": 8000,
            "elapsed_ms": 800.0,
        },
    )
    assert sim.status_code == 200
    sim_data = sim.json()
    assert sim_data["requested_tier"] == "gemini-2.5-pro"
    assert sim_data["selected_tier"] == "gemini-2.5-flash"
    assert sim_data["degraded"] is True

    # HTML Light Mode preservado com novo painel AAR
    html = client.get("/").text
    assert "Telemetria AAR" in html
    assert "Roteamento Híbrido" in html
    for forbidden in ("dark:", "bg-slate-900", "bg-zinc-950", "bg-black", 'data-theme="dark"'):
        assert forbidden not in html
