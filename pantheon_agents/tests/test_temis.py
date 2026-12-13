"""Suíte determinística ATENA para o agente TÊMIS (governança ética e autonomia progressiva)."""

from __future__ import annotations

from pathlib import Path

import pytest

from mercurio.bus import MercurioEventBus, PantheonEvent
from pantheon_agents.temis import (
    PendingDecision,
    TemisAgentProtocol,
    TemisGovernanceAgent,
    UserAutonomyProfile,
)


async def _promote_user_to_trusted(
    agent: TemisGovernanceAgent,
    user_id: str,
    *,
    bus: MercurioEventBus | None = None,
    grant_consent: bool = True,
) -> UserAutonomyProfile:
    """Helper determinístico para conduzir o usuário do estágio tutorial até autonomous_trusted."""
    if grant_consent:
        agent.set_consent(user_id, True)
    for idx in range(7):
        decision = await agent.submit_decision(
            user_id=user_id,
            action=f"Organizar rotina diária #{idx + 1}",
            rationale="Padrão recorrente observado nas interações do usuário.",
            risk_level="medium",
            project_id="hemera-os",
            bus=bus,
        )
        assert decision.status == "pending"
        await agent.review_decision(
            decision.decision_id,
            approved=True,
            feedback="Aprovado pelo usuário",
            bus=bus,
        )
    return agent.get_profile(user_id)


def test_protocol_conformance_and_initial_profile_defaults() -> None:
    agent = TemisGovernanceAgent()
    try:
        assert isinstance(agent, TemisAgentProtocol)

        profile = agent.get_profile("user-aoe-1")
        assert isinstance(profile, UserAutonomyProfile)
        assert profile.user_id == "user-aoe-1"
        assert profile.stage == "tutorial"
        assert profile.trust_score == pytest.approx(0.20)
        assert profile.approvals == 0
        assert profile.rejections == 0
        assert profile.consent_lgpd is False
    finally:
        agent.close()


@pytest.mark.asyncio
async def test_tutorial_observer_and_high_risk_always_require_confirmation() -> None:
    agent = TemisGovernanceAgent()
    bus = MercurioEventBus()
    events: list[PantheonEvent] = []
    bus.subscribe("temis.decision.#", lambda ev: events.append(ev))

    try:
        agent.set_consent("alice", True)

        # Em `tutorial`, mesmo risco `low` exige confirmação humana
        d_tutorial = await agent.submit_decision(
            "alice",
            "Silenciar notificações não urgentes por 30 minutos",
            "Você está em bloco de foco.",
            risk_level="low",
            project_id="hemera-os",
            bus=bus,
        )
        assert isinstance(d_tutorial, PendingDecision)
        assert d_tutorial.status == "pending"
        assert d_tutorial.decided_at is None
        assert events[-1].source == "temis"
        assert events[-1].topic == "temis.decision.proposed"
        assert events[-1].security.heimdall_verified is True

        # Aprova 2 decisões médias -> promove para `observer`
        await agent.review_decision(d_tutorial.decision_id, approved=True, bus=bus)
        d_med = await agent.submit_decision(
            "alice",
            "Arquivar lembretes concluídos",
            "Limpeza semanal sugerida pelo ZIOS.",
            risk_level="medium",
            bus=bus,
        )
        await agent.review_decision(d_med.decision_id, approved=True, bus=bus)

        observer_profile = agent.get_profile("alice")
        assert observer_profile.stage == "observer"
        assert observer_profile.approvals == 2

        # Em `observer`, risco `low` ainda exige confirmação humana
        d_observer_low = await agent.submit_decision(
            "alice",
            "Reordenar fila de leitura",
            "Priorizando tópicos que você leu pela manhã.",
            risk_level="low",
            bus=bus,
        )
        assert d_observer_low.status == "pending"
    finally:
        agent.close()


@pytest.mark.asyncio
async def test_progressive_autonomy_auto_execution_and_high_risk_guard() -> None:
    agent = TemisGovernanceAgent()
    bus = MercurioEventBus()
    events: list[PantheonEvent] = []
    bus.subscribe("temis.decision.#", lambda ev: events.append(ev))

    try:
        profile = await _promote_user_to_trusted(agent, "bruno", bus=bus, grant_consent=True)
        assert profile.stage == "autonomous_trusted"
        assert profile.trust_score >= 0.85
        assert profile.approvals == 7
        assert profile.consent_lgpd is True

        # Em `autonomous_trusted` + risco `low` + LGPD consentido -> auto_executed com trilha auditável
        auto_decision = await agent.submit_decision(
            "bruno",
            "Gerar resumo matinal offline",
            "Horário habitual confirmado nas últimas 7 sessões.",
            risk_level="low",
            project_id="pantheon-io",
            bus=bus,
        )
        assert auto_decision.status == "auto_executed"
        assert auto_decision.decided_at is not None
        assert events[-1].source == "temis"
        assert events[-1].topic == "temis.decision.auto_executed"
        assert events[-1].payload["decision_id"] == auto_decision.decision_id

        # Mesmo em `autonomous_trusted`, risco `high` SEMPRE exige confirmação humana
        high_risk = await agent.submit_decision(
            "bruno",
            "Excluir histórico antigo de projetos arquivados",
            "Liberar espaço no repositório local.",
            risk_level="high",
            project_id="pantheon-io",
            bus=bus,
        )
        assert high_risk.status == "pending"
        assert high_risk.decided_at is None
        assert events[-1].topic == "temis.decision.proposed"
        assert events[-1].priority == "high"

        # E risco `medium` continua exigindo confirmação humana
        med_risk = await agent.submit_decision(
            "bruno",
            "Alterar recorrência de relatórios",
            "Ajuste de cadência operacional.",
            risk_level="medium",
            project_id="pantheon-io",
            bus=bus,
        )
        assert med_risk.status == "pending"

        explanation = agent.explain_decision(auto_decision.decision_id)
        assert explanation["status"] == "auto_executed"
        assert explanation["policy_evaluation"]["auto_execution_allowed"] is True
        assert explanation["policy_evaluation"]["lgpd_compliant"] is True
        assert len(explanation["audit_trail"]) == 1
        assert explanation["audit_trail"][0]["event_type"] == "decision_auto_executed"
    finally:
        agent.close()


@pytest.mark.asyncio
async def test_lgpd_consent_blocks_trusted_auto_execution_and_revocation_demotes() -> None:
    agent = TemisGovernanceAgent()
    try:
        # Sem consentimento LGPD, mesmo após 7 aprovações não atinge `autonomous_trusted`
        no_consent_profile = await _promote_user_to_trusted(
            agent, "clara", grant_consent=False
        )
        assert no_consent_profile.consent_lgpd is False
        assert no_consent_profile.stage == "autonomous_with_confirmation"
        assert no_consent_profile.trust_score >= 0.85

        blocked_auto = await agent.submit_decision(
            "clara",
            "Ajustar lembrete leve",
            "Sugestão de rotina com baixo impacto.",
            risk_level="low",
        )
        assert blocked_auto.status == "pending"
        explanation = agent.explain_decision(blocked_auto.decision_id)
        assert explanation["policy_evaluation"]["policy_rule"] == "lgpd_consent_required"
        assert "consentimento LGPD" in explanation["human_summary"]

        # Ao conceder consentimento LGPD, promove para `autonomous_trusted`
        consented = agent.set_consent("clara", True)
        assert consented.consent_lgpd is True
        assert consented.stage == "autonomous_trusted"

        auto_ok = await agent.submit_decision(
            "clara",
            "Sincronizar tags locais",
            "Baixo risco após consentimento explícito.",
            risk_level="low",
        )
        assert auto_ok.status == "auto_executed"

        # Revogar consentimento rebaixa imediatamente e impede novas auto-execuções
        revoked = agent.set_consent("clara", False)
        assert revoked.consent_lgpd is False
        assert revoked.stage == "autonomous_with_confirmation"

        after_revoke = await agent.submit_decision(
            "clara",
            "Sincronizar tags locais novamente",
            "Consentimento foi revogado pelo titular.",
            risk_level="low",
        )
        assert after_revoke.status == "pending"
    finally:
        agent.close()


@pytest.mark.asyncio
async def test_consecutive_rejections_recalibrate_trust_and_demote_autonomy() -> None:
    agent = TemisGovernanceAgent()
    bus = MercurioEventBus()
    events: list[PantheonEvent] = []
    bus.subscribe("temis.decision.#", lambda ev: events.append(ev))

    try:
        trusted = await _promote_user_to_trusted(agent, "diego", bus=bus, grant_consent=True)
        assert trusted.stage == "autonomous_trusted"
        initial_trust = trusted.trust_score

        # 1ª rejeição: derruba imediatamente de `autonomous_trusted` para `autonomous_with_confirmation`
        d1 = await agent.submit_decision(
            "diego",
            "Reagendar sprint automaticamente",
            "Ajuste de agenda proposto pelo ZIOS.",
            risk_level="medium",
            bus=bus,
        )
        proposed_corr_id = events[-1].correlation_id
        r1 = await agent.review_decision(
            d1.decision_id,
            approved=False,
            feedback="Prefiro aprovar mudanças de sprint manualmente.",
            bus=bus,
        )
        assert r1.status == "rejected"
        assert r1.feedback == "Prefiro aprovar mudanças de sprint manualmente."
        assert events[-1].topic == "temis.decision.rejected"
        assert events[-1].correlation_id == proposed_corr_id

        p1 = agent.get_profile("diego")
        assert p1.stage == "autonomous_with_confirmation"
        assert p1.trust_score < initial_trust
        assert p1.rejections == 1
        assert p1.consecutive_rejections == 1

        # 2ª rejeição consecutiva: penalidade extra e queda para `observer`
        d2 = await agent.submit_decision(
            "diego",
            "Enviar resumo semanal externo",
            "Proposta automática de comunicação.",
            risk_level="medium",
            bus=bus,
        )
        await agent.review_decision(d2.decision_id, approved=False, feedback="Não enviar", bus=bus)
        p2 = agent.get_profile("diego")
        assert p2.stage == "observer"
        assert p2.trust_score < p1.trust_score
        assert p2.consecutive_rejections == 2

        # 3ª rejeição consecutiva: queda para `tutorial`
        d3 = await agent.submit_decision(
            "diego",
            "Alterar prioridade de alerta crítico",
            "Reclassificação sugerida.",
            risk_level="high",
            bus=bus,
        )
        await agent.review_decision(d3.decision_id, approved=False, feedback="Volte ao modo guiado", bus=bus)
        p3 = agent.get_profile("diego")
        assert p3.stage == "tutorial"
        assert p3.trust_score < p2.trust_score
        assert p3.rejections == 3
        assert p3.consecutive_rejections == 3
    finally:
        agent.close()


@pytest.mark.asyncio
async def test_list_pending_filtering_and_pii_sanitization() -> None:
    agent = TemisGovernanceAgent()
    bus = MercurioEventBus()
    received: list[PantheonEvent] = []
    bus.subscribe("temis.decision.#", lambda ev: received.append(ev))

    try:
        d_alice = await agent.submit_decision(
            "alice",
            "Notificar cliente CPF 123.456.789-00",
            "Contato solicitado via email titular@exemplo.com",
            risk_level="medium",
            project_id="lyv",
            bus=bus,
        )
        d_bob = await agent.submit_decision(
            "bob",
            "Atualizar painel matinal",
            "Organização de cartões de prioridade.",
            risk_level="low",
            project_id="hemera-os",
            bus=bus,
        )

        # PII deve ter sido redigida antes da persistência e da publicação
        assert "123.456.789-00" not in d_alice.action
        assert "[REDACTED_CPF]" in d_alice.action
        assert "titular@exemplo.com" not in d_alice.rationale
        assert "[REDACTED_EMAIL]" in d_alice.rationale
        assert "123.456.789-00" not in received[0].payload["action"]

        all_pending = agent.list_pending()
        assert [d.decision_id for d in all_pending] == [d_alice.decision_id, d_bob.decision_id]

        alice_pending = agent.list_pending(user_id="alice")
        assert [d.decision_id for d in alice_pending] == [d_alice.decision_id]

        # Aprovar com feedback contendo e-mail também sanitiza o feedback
        reviewed = await agent.review_decision(
            d_alice.decision_id,
            approved=True,
            feedback="Confirmado por gestor@exemplo.com",
            bus=bus,
        )
        assert reviewed.status == "approved"
        assert "gestor@exemplo.com" not in reviewed.feedback
        assert "[REDACTED_EMAIL]" in reviewed.feedback

        assert agent.list_pending(user_id="alice") == []
        assert [d.decision_id for d in agent.list_pending()] == [d_bob.decision_id]

        explanation = agent.explain_decision(d_alice.decision_id)
        assert explanation["policy_evaluation"]["pii_redacted"] is True
        assert set(explanation["policy_evaluation"]["pii_findings"]) == {"cpf", "email"}
        assert len(explanation["audit_trail"]) == 2
        assert explanation["audit_trail"][0]["event_type"] == "decision_proposed"
        assert explanation["audit_trail"][1]["event_type"] == "decision_approved"
    finally:
        agent.close()


@pytest.mark.asyncio
async def test_sqlite_file_persistence_across_restarts(tmp_path: Path) -> None:
    db_file = tmp_path / "temis_state.db"

    agent_a = TemisGovernanceAgent(db_path=db_file)
    agent_a.set_consent("elena", True)
    pending = await agent_a.submit_decision(
        "elena",
        "Consolidar backlog semanal",
        "Agrupamento de tarefas semelhantes.",
        risk_level="medium",
        project_id="io-hub",
    )

    # Nova instância apontando para o mesmo arquivo SQLite recupera todo o estado
    agent_b = TemisGovernanceAgent(db_path=db_file)
    restored_profile = agent_b.get_profile("elena")
    assert restored_profile.consent_lgpd is True
    assert restored_profile.stage == "tutorial"

    restored_pending = agent_b.list_pending("elena")
    assert len(restored_pending) == 1
    assert restored_pending[0].decision_id == pending.decision_id

    approved = await agent_b.review_decision(
        pending.decision_id,
        approved=True,
        feedback="Perfeito, pode seguir.",
    )
    assert approved.status == "approved"

    explanation = agent_b.explain_decision(pending.decision_id)
    assert explanation["status"] == "approved"
    assert explanation["autonomy_context"]["current_trust_score"] == pytest.approx(0.30)
    assert len(agent_b.get_audit_trail(user_id="elena")) >= 4


@pytest.mark.asyncio
async def test_error_handling_for_invalid_inputs_and_duplicate_reviews() -> None:
    agent = TemisGovernanceAgent()
    try:
        with pytest.raises(ValueError):
            agent.get_profile("   ")

        with pytest.raises(ValueError):
            await agent.submit_decision("user-x", "", "Motivo válido")

        with pytest.raises(ValueError):
            await agent.submit_decision(
                "user-x",
                "Ação válida",
                "Motivo válido",
                risk_level="critical",  # type: ignore[arg-type]
            )

        with pytest.raises(KeyError):
            await agent.review_decision("dec-inexistente", approved=True)

        with pytest.raises(KeyError):
            agent.explain_decision("dec-inexistente")

        decision = await agent.submit_decision(
            "user-x",
            "Criar rascunho de relatório",
            "Economiza tempo no fechamento diário.",
        )
        await agent.review_decision(decision.decision_id, approved=True)

        with pytest.raises(ValueError):
            await agent.review_decision(decision.decision_id, approved=False)
    finally:
        agent.close()
