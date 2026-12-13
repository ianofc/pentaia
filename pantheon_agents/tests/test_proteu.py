"""Testes determinísticos ATENA para o agente PROTEU (Adaptador Polimórfico de Contratos)."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from mercurio.bus import MercurioEventBus, PantheonEvent
from pantheon_agents.proteu import (
    PROTEU_ADAPTED_TOPIC,
    PROTEU_SOURCE,
    AdaptationReport,
    ContractAdapterSpec,
    ProteuAdapterAgent,
    ProteuAgentProtocol,
    SchemaMappingRule,
)


def test_protocol_conformance_strict_models_and_builtin_adapters() -> None:
    agent = ProteuAdapterAgent()
    assert isinstance(agent, ProteuAgentProtocol)

    with pytest.raises(ValidationError):
        SchemaMappingRule(source_path="a.b", target_path="c.d", unknown="x")  # type: ignore[call-arg]

    with pytest.raises(ValidationError):
        SchemaMappingRule(source_path="user.__proto__.pollute", target_path="actor.id")

    with pytest.raises(ValidationError):
        SchemaMappingRule(source_path=".".join(f"k{i}" for i in range(15)), target_path="a.b")

    with pytest.raises(ValidationError):
        ContractAdapterSpec(
            name="loop_spec",
            source_format="custom_a",
            target_format="custom_a",
            rules=[SchemaMappingRule(source_path="a", target_path="b")],
        )

    with pytest.raises(ValidationError):
        AdaptationReport(
            source_format="a",
            target_format="b",
            project_id="pantheon-io",
            correlation_id="corr-12345678",
            extra_field=True,  # type: ignore[call-arg]
        )

    pairs = {(a.source_format, a.target_format) for a in agent.list_adapters()}
    expected_externals = {
        "hemera_student_event",
        "lyv_social_post",
        "whatsapp_webhook",
        "github_push_webhook",
        "rpg_turn_action",
    }
    for ext in expected_externals:
        assert (ext, "pantheon_event") in pairs
        assert ("pantheon_event", ext) in pairs


@pytest.mark.asyncio
async def test_bidirectional_ecosystem_contracts_roundtrip() -> None:
    agent = ProteuAdapterAgent()

    samples: list[tuple[str, dict[str, Any], str]] = [
        (
            "hemera_student_event",
            {
                "student": {"id": 101, "name": "  Lucas Silva  "},
                "course": {"id": "PY-311"},
                "event_type": "LESSON_COMPLETED",
                "progress_pct": "87.5",
                "occurred_at": "2026-12-10T10:00:00Z",
                "legacy_flag": True,
            },
            "hemera.student.event",
        ),
        (
            "lyv_social_post",
            {
                "post_id": 9001,
                "author": {"handle": "IANA_DEV"},
                "content": {"text": "  Pantheon IO online!  "},
                "metrics": {"likes": "42"},
                "visibility": "PUBLIC",
            },
            "lyv.social.post",
        ),
        (
            "whatsapp_webhook",
            {
                "message": {"id": "wamid-01", "body": "  Olá equipe  ", "type": "TEXT"},
                "sender": {"name": "Maria"},
                "channel": {"phone_number_id": "ch-55"},
                "timestamp": "1734000000",
            },
            "whatsapp.message.received",
        ),
        (
            "github_push_webhook",
            {
                "repository": {"full_name": "multiverso/pantheon-io"},
                "ref": "refs/heads/main",
                "after": "abc1234",
                "pusher": {"name": "Ian Santos"},
                "head_commit": {"message": "feat: add proteu"},
                "forced": "false",
            },
            "github.push.received",
        ),
        (
            "rpg_turn_action",
            {
                "campaign_id": "camp-07",
                "turn_number": "4",
                "character": {"id": "char-9", "name": "  Lyra  "},
                "action": {"type": "CAST_SPELL", "target": "boss-1", "roll": "20", "critical": "true"},
            },
            "rpg.turn.action",
        ),
    ]

    for ext_format, raw_payload, expected_topic in samples:
        to_can = await agent.adapt(raw_payload, source_format=ext_format, target_format="pantheon_event")
        assert to_can.blocked is False
        assert to_can.transformed_payload["topic"] == expected_topic
        assert to_can.mapped_fields >= 5

        back = await agent.adapt(
            to_can.transformed_payload,
            source_format="pantheon_event",
            target_format=ext_format,
        )
        assert back.blocked is False
        assert back.mapped_fields >= 5

    # Valida unmapped_fields e coerções específicas
    hemera_res = await agent.adapt(samples[0][1], source_format="hemera_student_event")
    assert hemera_res.transformed_payload["payload"]["student_id"] == "101"
    assert hemera_res.transformed_payload["payload"]["student_name"] == "Lucas Silva"
    assert hemera_res.transformed_payload["payload"]["progress_pct"] == 87.5
    assert "legacy_flag" in hemera_res.unmapped_fields

    rpg_res = await agent.adapt(samples[4][1], source_format="rpg_turn_action")
    assert rpg_res.transformed_payload["payload"]["turn_number"] == 4
    assert rpg_res.transformed_payload["payload"]["dice_roll"] == 20
    assert rpg_res.transformed_payload["metadata"]["critical"] is True


@pytest.mark.asyncio
async def test_custom_adapter_nested_dotpaths_defaults_and_coercions() -> None:
    agent = ProteuAdapterAgent()
    spec = ContractAdapterSpec(
        name="crm_lead_adapter",
        source_format="crm_lead",
        target_format="pantheon_event",
        static_fields={"source": "external", "topic": "crm.lead.captured"},
        rules=[
            SchemaMappingRule(source_path="sender.code", target_path="actor.code", coercion="upper", required=True),
            SchemaMappingRule(source_path="sender.alias", target_path="actor.alias", coercion="lower"),
            SchemaMappingRule(source_path="sender.note", target_path="actor.note", coercion="strip"),
            SchemaMappingRule(source_path="score.raw", target_path="metrics.score", coercion="float"),
            SchemaMappingRule(source_path="score.rank", target_path="metrics.rank", coercion="int"),
            SchemaMappingRule(source_path="flags.vip", target_path="metrics.vip", coercion="bool"),
            SchemaMappingRule(source_path="meta.region", target_path="metadata.region", coercion="str", default="BR"),
        ],
    )
    registered = agent.register_adapter(spec)
    assert registered.name == "crm_lead_adapter"

    report = await agent.adapt(
        {
            "sender": {"code": "ld-42", "alias": "  NEO_USER", "note": "  prioridade alta  "},
            "score": {"raw": "9.75", "rank": "3"},
            "flags": {"vip": "sim"},
            "unused": {"tag": "legacy"},
        },
        source_format="crm_lead",
    )
    assert report.blocked is False
    assert report.transformed_payload["actor"]["code"] == "LD-42"
    assert report.transformed_payload["actor"]["alias"] == "  neo_user"
    assert report.transformed_payload["actor"]["note"] == "prioridade alta"
    assert report.transformed_payload["metrics"] == {"score": 9.75, "rank": 3, "vip": True}
    assert report.transformed_payload["metadata"]["region"] == "BR"
    assert report.unmapped_fields == ["unused.tag"]

    with pytest.raises(ValueError, match="obrigatório"):
        await agent.adapt({"score": {"raw": 1.0}}, source_format="crm_lead")

    with pytest.raises(KeyError):
        await agent.adapt({"x": 1}, source_format="unknown_format")


@pytest.mark.asyncio
async def test_heimdall_pre_and_post_pii_redaction() -> None:
    agent = ProteuAdapterAgent()

    # Gate 1 (ANTES): PII no payload de entrada (email, telefone BR e CPF)
    pre_report = await agent.adapt(
        {
            "message": {"id": "m-1", "body": "Meu CPF é 123.456.789-00 e email ana@empresa.com.br"},
            "sender": {"phone": "+55 11 98765-4321", "name": "Ana"},
        },
        source_format="whatsapp_webhook",
    )
    assert pre_report.blocked is False
    assert pre_report.pii_redacted is True
    payload_out = pre_report.transformed_payload["payload"]
    assert "123.456.789-00" not in payload_out["text"]
    assert "ana@empresa.com.br" not in payload_out["text"]
    assert "[REDACTED_CPF]" in payload_out["text"]
    assert "[REDACTED_EMAIL]" in payload_out["text"]
    assert payload_out["sender_phone"] == "[REDACTED_PHONE]"

    # Gate 2 (DEPOIS): PII introduzido por default/static_fields durante transformação
    agent.register_adapter(
        ContractAdapterSpec(
            name="post_pii_spec",
            source_format="minimal_in",
            target_format="pantheon_event",
            static_fields={"metadata.support": "suporte@pantheon.io"},
            rules=[
                SchemaMappingRule(source_path="id", target_path="payload.id", coercion="str"),
                SchemaMappingRule(
                    source_path="contact",
                    target_path="payload.contact",
                    default="contato@multiverso.io",
                    coercion="lower",
                ),
            ],
        )
    )
    post_report = await agent.adapt({"id": "42"}, source_format="minimal_in")
    assert post_report.blocked is False
    assert post_report.pii_redacted is True
    assert post_report.transformed_payload["metadata"]["support"] == "[REDACTED_EMAIL]"
    assert post_report.transformed_payload["payload"]["contact"] == "[REDACTED_EMAIL]"


@pytest.mark.asyncio
async def test_heimdall_blocks_threats_pre_and_post_without_leaking_to_bus() -> None:
    bus = MercurioEventBus()
    received: list[PantheonEvent] = []
    bus.subscribe("proteu.#", lambda ev: received.append(ev))
    agent = ProteuAdapterAgent()

    # 1) SQLi, NoSQLi e Path Traversal ANTES da transformação
    sqli = await agent.adapt(
        {"message": {"id": "m-sqli", "body": "hello'; DROP TABLE users; --"}},
        source_format="whatsapp_webhook",
        bus=bus,
    )
    nosqli = await agent.adapt(
        {"filter": {"$where": "this.a > 1"}, "message": {"id": "m-nosql", "body": "ok"}},
        source_format="whatsapp_webhook",
        bus=bus,
    )
    traversal = await agent.adapt(
        {"repository": {"full_name": "../../etc/passwd"}, "ref": "main"},
        source_format="github_push_webhook",
        bus=bus,
    )

    for rep in (sqli, nosqli, traversal):
        assert rep.blocked is True
        assert rep.transformed_payload == {}
        assert len(rep.block_reasons) >= 1
        assert rep.event_published is True

    # 2) Ameaça introduzida DEPOIS da transformação (via static_fields)
    agent.register_adapter(
        ContractAdapterSpec(
            name="unsafe_post_spec",
            source_format="safe_in",
            target_format="pantheon_event",
            static_fields={"payload.path": "../../secrets.env"},
            rules=[SchemaMappingRule(source_path="id", target_path="payload.id", coercion="str")],
        )
    )
    post_blocked = await agent.adapt({"id": "7"}, source_format="safe_in", bus=bus)
    assert post_blocked.blocked is True
    assert post_blocked.transformed_payload == {}
    assert any("path_traversal" in reason for reason in post_blocked.block_reasons)
    assert post_blocked.event_published is True

    # Garante que NENHUM evento publicado no Mercúrio vazou payload bloqueado
    assert len(received) == 4
    for ev in received:
        assert ev.source == PROTEU_SOURCE
        assert ev.topic == PROTEU_ADAPTED_TOPIC
        assert ev.payload["blocked"] is True
        assert "transformed_payload" not in ev.payload
        assert "DROP TABLE" not in str(ev.payload)
        assert "secrets.env" not in str(ev.payload)


@pytest.mark.asyncio
async def test_cycle_and_max_depth_protection() -> None:
    agent = ProteuAdapterAgent(max_depth=5)

    cyclic: dict[str, Any] = {"message": {"id": "c-1", "body": "loop"}}
    cyclic["self"] = cyclic
    cyc_report = await agent.adapt(cyclic, source_format="whatsapp_webhook")
    assert cyc_report.blocked is True
    assert cyc_report.transformed_payload == {}
    assert cyc_report.block_reasons == ["payload_cycle_detected"]

    deep: dict[str, Any] = {"leaf": "ok"}
    for _ in range(8):
        deep = {"nested": deep}
    depth_report = await agent.adapt(deep, source_format="whatsapp_webhook")
    assert depth_report.blocked is True
    assert depth_report.transformed_payload == {}
    assert depth_report.block_reasons == ["payload_max_depth_exceeded"]


@pytest.mark.asyncio
async def test_mercurio_publication_and_history_defensive_copies() -> None:
    bus = MercurioEventBus()
    received: list[PantheonEvent] = []
    bus.subscribe("proteu.contract.adapted", lambda ev: received.append(ev))

    agent = ProteuAdapterAgent(max_history=2)
    r1 = await agent.adapt(
        {"campaign_id": "c1", "turn_number": 1, "character": {"id": "p1", "name": "Aria"}},
        source_format="rpg_turn_action",
        project_id="multiverso-rpg",
        correlation_id="corr-proteu-0001",
        bus=bus,
    )
    assert r1.event_published is True
    assert r1.correlation_id == "corr-proteu-0001"
    assert len(received) == 1
    assert received[0].source == PROTEU_SOURCE
    assert received[0].topic == PROTEU_ADAPTED_TOPIC
    assert received[0].project_id == "multiverso-rpg"
    assert received[0].payload["transformed_payload"]["payload"]["character_name"] == "Aria"

    # Mutação externa não pode corromper histórico interno
    r1.transformed_payload["payload"]["character_name"] = "TAMPERED"
    snap = agent.recent_adaptations(limit=5)
    assert len(snap) == 1
    assert snap[0].transformed_payload["payload"]["character_name"] == "Aria"
    snap[0].transformed_payload["payload"]["character_name"] = "TAMPERED_2"
    assert agent.recent_adaptations(limit=1)[0].transformed_payload["payload"]["character_name"] == "Aria"

    # Verifica limite circular max_history=2
    await agent.adapt({"campaign_id": "c2", "turn_number": 2}, source_format="rpg_turn_action")
    await agent.adapt({"campaign_id": "c3", "turn_number": 3}, source_format="rpg_turn_action")
    recent = agent.recent_adaptations(limit=10)
    assert len(recent) == 2
    assert [item.transformed_payload["payload"]["campaign_id"] for item in recent] == ["c2", "c3"]
