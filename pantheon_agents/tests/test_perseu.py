"""Suíte de testes determinísticos ATENA para o agente PERSEU (`pantheon_agents.perseu`).

100% offline: utiliza exclusivamente `httpx.MockTransport`, handlers locais em
memória e `MercurioEventBus` com `HeimdallSanitizer` real.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from mercurio.bus import MercurioEventBus, PantheonEvent
from pantheon_agents.perseu import (
    ActionStep,
    PerseuActionAgent,
    PerseuAgentProtocol,
    StepExecutionResult,
    WorkflowExecutionReport,
)


def test_protocol_conformance_and_action_step_validation() -> None:
    agent = PerseuActionAgent(allowed_hosts={"api.partner.example"})
    assert isinstance(agent, PerseuAgentProtocol)

    step = ActionStep(
        step_id="step-01",
        name="Criar pedido",
        action_type="http_request",
        target_url_or_handler="https://api.partner.example/v1/orders",
        method="post",
        payload={"item": "atlas-license"},
        idempotency_key="order-001",
    )
    assert step.method == "POST"

    with pytest.raises(ValidationError):
        ActionStep(
            step_id="step-bad",
            name="Método inválido",
            action_type="http_request",
            target_url_or_handler="https://api.partner.example/v1/orders",
            method="TRACE",  # type: ignore[arg-type]
            payload={},
            idempotency_key="idem-bad",
        )

    with pytest.raises(ValueError):
        agent.register_handler("invalid handler name!", lambda payload: payload)

    with pytest.raises(TypeError):
        agent.register_handler("not_callable", "invalid")  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_http_request_allowed_host_sanitizes_pii_and_emits_event() -> None:
    captured_requests: list[tuple[str, dict[str, str], dict[str, Any]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        captured_requests.append((str(request.url), dict(request.headers), body))
        return httpx.Response(201, json={"accepted": True, "order_id": "ord-77"})

    transport = httpx.MockTransport(handler)
    bus = MercurioEventBus()
    events: list[PantheonEvent] = []
    bus.subscribe("perseu.#", lambda ev: events.append(ev))

    agent = PerseuActionAgent(allowed_hosts={"api.partner.example"})
    step = ActionStep(
        step_id="step-http-1",
        name="Notificar parceiro",
        action_type="http_request",
        target_url_or_handler="https://api.partner.example/v1/orders",
        method="POST",
        payload={
            "note": "Cliente CPF 111.222.333-44 email cliente@empresa.com.br",
            "password": "plain-test-value",
            "amount": 199.9,
        },
        idempotency_key="idem-http-001",
    )

    result = await agent.execute_step(
        step,
        transport=transport,
        bus=bus,
        project_id="hemera-os",
        correlation_id="corr-perseu-001",
    )

    assert isinstance(result, StepExecutionResult)
    assert result.status == "completed"
    assert result.succeeded is True
    assert result.blocked is False
    assert result.deduplicated is False
    assert result.status_code == 201
    assert result.response_data == {"accepted": True, "order_id": "ord-77"}

    # Garante que o Heimdall sanitizou PII e campos sensíveis ANTES de enviar pela rede
    assert len(captured_requests) == 1
    sent_url, sent_headers, sent_body = captured_requests[0]
    assert sent_url == "https://api.partner.example/v1/orders"
    assert sent_headers["idempotency-key"] == "idem-http-001"
    assert sent_headers["x-correlation-id"] == "corr-perseu-001"
    assert "111.222.333-44" not in sent_body["note"]
    assert "cliente@empresa.com.br" not in sent_body["note"]
    assert sent_body["password"] == "***"
    assert sent_body["amount"] == 199.9

    # Evento emitido no MercurioEventBus com source="perseu" e tópico canônico
    assert len(events) == 1
    assert events[0].source == "perseu"
    assert events[0].topic == "perseu.action.completed"
    assert events[0].project_id == "hemera-os"
    assert events[0].correlation_id == "corr-perseu-001"
    assert events[0].security.heimdall_verified is True


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("bad_url", "expected_reason_fragment"),
    [
        ("file:///etc/passwd", "invalid_scheme"),
        ("ftp://api.partner.example/export.csv", "invalid_scheme"),
        ("gopher://api.partner.example/1", "invalid_scheme"),
        ("https://evil.untrusted.example/steal", "host_not_in_allowlist"),
        ("http://169.254.169.254/latest/meta-data/", "metadata_or_link_local_ip"),
        ("http://metadata.google.internal/computeMetadata/v1/", "metadata_host"),
        ("http://127.0.0.1:8002/internal", "private_or_loopback_ip"),
        ("https://user:pass@api.partner.example/v1/hook", "embedded_credentials_forbidden"),
    ],
)
async def test_ssrf_and_allowlist_protection_blocks_before_network(
    bad_url: str,
    expected_reason_fragment: str,
) -> None:
    network_calls = 0

    def fail_if_called(request: httpx.Request) -> httpx.Response:
        nonlocal network_calls
        network_calls += 1
        return httpx.Response(200, json={"unexpected": True})

    transport = httpx.MockTransport(fail_if_called)
    bus = MercurioEventBus()
    blocked_events: list[PantheonEvent] = []
    bus.subscribe("perseu.action.blocked", lambda ev: blocked_events.append(ev))

    # Mesmo que alguém tente incluir 169.254.169.254 ou metadata na allowlist, deve bloquear!
    agent = PerseuActionAgent(
        allowed_hosts={
            "api.partner.example",
            "169.254.169.254",
            "metadata.google.internal",
            "127.0.0.1",
        }
    )

    step = ActionStep(
        step_id="step-ssrf",
        name="Tentativa SSRF",
        action_type="http_request",
        target_url_or_handler=bad_url,
        method="GET",
        payload={},
        idempotency_key=f"idem-ssrf-{expected_reason_fragment}",
    )

    result = await agent.execute_step(step, transport=transport, bus=bus)

    assert network_calls == 0
    assert result.status == "blocked"
    assert result.blocked is True
    assert result.succeeded is False
    assert any(expected_reason_fragment in reason for reason in result.block_reasons)
    assert len(blocked_events) == 1
    assert blocked_events[0].source == "perseu"
    assert blocked_events[0].topic == "perseu.action.blocked"
    assert len(bus.dead_letters()) == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("malicious_payload", "expected_fragment"),
    [
        ({"query": "admin' OR 1=1 --"}, "sql_injection"),
        ({"sql": "DROP TABLE users"}, "sql_injection"),
        ({"filter": {"$where": "this.role == 'admin'"}}, "nosql_injection"),
        ({"filepath": "../../etc/shadow"}, "path_traversal"),
    ],
)
async def test_heimdall_blocks_sqli_nosqli_and_path_traversal_before_acting(
    malicious_payload: dict[str, Any],
    expected_fragment: str,
) -> None:
    handler_calls = 0
    network_calls = 0

    def local_fn(payload: dict[str, Any]) -> dict[str, Any]:
        nonlocal handler_calls
        handler_calls += 1
        return {"ok": True, "echo": payload}

    def http_fn(request: httpx.Request) -> httpx.Response:
        nonlocal network_calls
        network_calls += 1
        return httpx.Response(200, json={"ok": True})

    bus = MercurioEventBus()
    events: list[PantheonEvent] = []
    bus.subscribe("perseu.action.blocked", lambda ev: events.append(ev))

    agent = PerseuActionAgent(allowed_hosts={"api.partner.example"})
    agent.register_handler("sync_records", local_fn)

    http_step = ActionStep(
        step_id="step-mal-http",
        name="HTTP malicioso",
        action_type="http_request",
        target_url_or_handler="https://api.partner.example/v1/query",
        payload=malicious_payload,
        idempotency_key=f"idem-mal-http-{expected_fragment}",
    )
    local_step = ActionStep(
        step_id="step-mal-local",
        name="Local malicioso",
        action_type="local_handler",
        target_url_or_handler="sync_records",
        payload=malicious_payload,
        idempotency_key=f"idem-mal-local-{expected_fragment}",
    )

    http_res = await agent.execute_step(
        http_step,
        transport=httpx.MockTransport(http_fn),
        bus=bus,
    )
    local_res = await agent.execute_step(local_step, bus=bus)

    assert network_calls == 0
    assert handler_calls == 0
    assert http_res.blocked is True
    assert local_res.blocked is True
    assert any(expected_fragment in r for r in http_res.block_reasons)
    assert any(expected_fragment in r for r in local_res.block_reasons)
    # Ambos eventos de bloqueio devem trafegar limpos no MercurioEventBus (0 dead_letters)
    assert len(events) == 2
    assert len(bus.dead_letters()) == 0


@pytest.mark.asyncio
async def test_idempotency_prevents_duplicate_side_effects_for_http_and_local() -> None:
    http_calls = 0
    local_calls = 0

    def mock_http(request: httpx.Request) -> httpx.Response:
        nonlocal http_calls
        http_calls += 1
        return httpx.Response(200, json={"charge_id": f"chg-{http_calls}"})

    async def local_charge(payload: dict[str, Any]) -> dict[str, Any]:
        nonlocal local_calls
        local_calls += 1
        return {"ledger_seq": local_calls, "amount": payload["amount"]}

    transport = httpx.MockTransport(mock_http)
    agent = PerseuActionAgent(allowed_hosts={"billing.partner.example"})
    agent.register_handler("ledger_commit", local_charge)

    http_step = ActionStep(
        step_id="pay-1",
        name="Cobrança externa",
        action_type="http_request",
        target_url_or_handler="https://billing.partner.example/v1/charges",
        payload={"amount": 500},
        idempotency_key="charge-key-999",
    )

    first_http = await agent.execute_step(http_step, transport=transport)
    second_http = await agent.execute_step(http_step, transport=transport)

    assert http_calls == 1
    assert first_http.succeeded is True
    assert first_http.deduplicated is False
    assert first_http.response_data == {"charge_id": "chg-1"}
    assert second_http.succeeded is True
    assert second_http.deduplicated is True
    assert second_http.status_code == 200
    assert second_http.response_data == {"charge_id": "chg-1"}

    local_step = ActionStep(
        step_id="ledger-1",
        name="Lançamento contábil",
        action_type="local_handler",
        target_url_or_handler="ledger_commit",
        payload={"amount": 500},
        idempotency_key="ledger-key-999",
    )

    first_local = await agent.execute_step(local_step)
    second_local = await agent.execute_step(local_step)

    assert local_calls == 1
    assert first_local.deduplicated is False
    assert first_local.response_data == {"ledger_seq": 1, "amount": 500}
    assert second_local.deduplicated is True
    assert second_local.response_data == {"ledger_seq": 1, "amount": 500}

    assert agent.get_cached_result("ledger-key-999") is not None
    agent.clear_idempotency_cache()
    assert agent.get_cached_result("ledger-key-999") is None


@pytest.mark.asyncio
async def test_dry_run_validates_zero_trust_simulates_without_side_effects_or_cache_pollution() -> None:
    network_calls = 0
    local_calls = 0

    def mock_http(request: httpx.Request) -> httpx.Response:
        nonlocal network_calls
        network_calls += 1
        return httpx.Response(200, json={"live": True})

    def mock_local(payload: dict[str, Any]) -> dict[str, Any]:
        nonlocal local_calls
        local_calls += 1
        return {"live_local": True, "payload": payload}

    transport = httpx.MockTransport(mock_http)
    bus = MercurioEventBus()
    events: list[PantheonEvent] = []
    bus.subscribe("perseu.#", lambda ev: events.append(ev))

    agent = PerseuActionAgent(allowed_hosts={"api.partner.example"})
    agent.register_handler("dispatch_report", mock_local)

    valid_http = ActionStep(
        step_id="dry-1",
        name="Simulação HTTP",
        action_type="http_request",
        target_url_or_handler="https://api.partner.example/v1/reports",
        payload={"quarter": "Q4"},
        idempotency_key="report-q4",
    )
    valid_local = ActionStep(
        step_id="dry-2",
        name="Simulação local",
        action_type="local_handler",
        target_url_or_handler="dispatch_report",
        payload={"quarter": "Q4"},
        idempotency_key="local-report-q4",
    )
    blocked_dry = ActionStep(
        step_id="dry-3",
        name="Simulação bloqueada por allowlist",
        action_type="http_request",
        target_url_or_handler="https://forbidden.example/v1/reports",
        payload={"quarter": "Q4"},
        idempotency_key="blocked-q4",
    )

    dry_http_res = await agent.execute_step(valid_http, dry_run=True, transport=transport, bus=bus)
    dry_local_res = await agent.execute_step(valid_local, dry_run=True, bus=bus)
    dry_blocked_res = await agent.execute_step(
        blocked_dry,
        dry_run=True,
        transport=transport,
        bus=bus,
    )

    assert network_calls == 0
    assert local_calls == 0
    assert dry_http_res.status == "dry_run"
    assert dry_http_res.dry_run is True
    assert dry_http_res.succeeded is True
    assert dry_http_res.response_data["simulated"] is True

    assert dry_local_res.status == "dry_run"
    assert dry_local_res.dry_run is True
    assert dry_local_res.succeeded is True

    assert dry_blocked_res.status == "blocked"
    assert dry_blocked_res.blocked is True
    assert dry_blocked_res.dry_run is True

    # Execução real posterior com as MESMAS chaves deve rodar normalmente (dry_run não suja cache!)
    live_http_res = await agent.execute_step(valid_http, dry_run=False, transport=transport)
    live_local_res = await agent.execute_step(valid_local, dry_run=False)

    assert network_calls == 1
    assert local_calls == 1
    assert live_http_res.status == "completed"
    assert live_http_res.deduplicated is False
    assert live_http_res.response_data == {"live": True}
    assert live_local_res.status == "completed"
    assert live_local_res.deduplicated is False


@pytest.mark.asyncio
async def test_execute_workflow_stop_on_error_and_continue_modes_with_bus_correlation() -> None:
    executed_order: list[str] = []

    def step_handler(payload: dict[str, Any], step: ActionStep) -> dict[str, Any]:
        executed_order.append(step.step_id)
        return {"handled": step.step_id, "tag": payload.get("tag")}

    def http_mock(request: httpx.Request) -> httpx.Response:
        executed_order.append("http")
        return httpx.Response(200, json={"synced": True})

    transport = httpx.MockTransport(http_mock)
    bus = MercurioEventBus()
    bus_events: list[PantheonEvent] = []
    bus.subscribe("perseu.#", lambda ev: bus_events.append(ev))

    agent = PerseuActionAgent(allowed_hosts={"hooks.partner.example"})
    agent.register_handler("prepare", step_handler)

    steps = [
        ActionStep(
            step_id="wf-1",
            name="Preparar contexto",
            action_type="local_handler",
            target_url_or_handler="prepare",
            payload={"tag": "alpha"},
            idempotency_key="wf-key-1",
        ),
        ActionStep(
            step_id="wf-2",
            name="Passo bloqueado por host não autorizado",
            action_type="http_request",
            target_url_or_handler="https://unauthorized.example/fail",
            payload={"tag": "beta"},
            idempotency_key="wf-key-2",
        ),
        ActionStep(
            step_id="wf-3",
            name="Webhook final",
            action_type="http_request",
            target_url_or_handler="https://hooks.partner.example/v1/done",
            payload={"tag": "gamma"},
            idempotency_key="wf-key-3",
        ),
    ]

    # 1. stop_on_error=True interrompe no passo 2 e não executa o passo 3
    report_stop = await agent.execute_workflow(
        steps,
        stop_on_error=True,
        transport=transport,
        bus=bus,
        project_id="lyv",
        correlation_id="corr-wf-stop-001",
    )
    assert isinstance(report_stop, WorkflowExecutionReport)
    assert report_stop.total_steps == 3
    assert report_stop.executed_steps == 2
    assert report_stop.completed_steps == 1
    assert report_stop.blocked_steps == 1
    assert report_stop.failed_steps == 0
    assert report_stop.halted_early is True
    assert report_stop.succeeded is False
    assert executed_order == ["wf-1"]

    # Todos os eventos do workflow preservam o mesmo correlation_id
    assert len(bus_events) == 2
    assert [ev.topic for ev in bus_events] == [
        "perseu.action.completed",
        "perseu.action.blocked",
    ]
    assert all(ev.correlation_id == "corr-wf-stop-001" for ev in bus_events)
    assert all(ev.project_id == "lyv" for ev in bus_events)

    # 2. stop_on_error=False executa todos os passos; wf-1 é deduplicado e wf-3 roda via HTTP
    report_continue = await agent.execute_workflow(
        steps,
        stop_on_error=False,
        transport=transport,
        bus=bus,
        project_id="lyv",
    )
    assert report_continue.executed_steps == 3
    assert report_continue.completed_steps == 2
    assert report_continue.blocked_steps == 1
    assert report_continue.deduplicated_steps == 1
    assert report_continue.halted_early is False
    assert report_continue.succeeded is False
    assert executed_order == ["wf-1", "http"]


@pytest.mark.asyncio
async def test_failed_http_and_handler_errors_are_not_cached_and_can_be_retried() -> None:
    attempts = 0

    def flaky_http(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(503, json={"error": "temporary_unavailable"})
        return httpx.Response(200, json={"recovered": True})

    def broken_handler(payload: dict[str, Any]) -> dict[str, Any]:
        raise RuntimeError("falha transitória simulada")

    transport = httpx.MockTransport(flaky_http)
    bus = MercurioEventBus()
    events: list[PantheonEvent] = []
    bus.subscribe("perseu.#", lambda ev: events.append(ev))

    agent = PerseuActionAgent(allowed_hosts={"api.partner.example"})
    agent.register_handler("broken_op", broken_handler)

    http_step = ActionStep(
        step_id="retry-1",
        name="Chamada resiliente",
        action_type="http_request",
        target_url_or_handler="https://api.partner.example/v1/sync",
        payload={"batch": 1},
        idempotency_key="retry-idem-1",
    )

    first = await agent.execute_step(http_step, transport=transport, bus=bus)
    assert first.status == "failed"
    assert first.succeeded is False
    assert first.status_code == 503
    assert agent.get_cached_result("retry-idem-1") is None

    # Segunda tentativa com a mesma chave deve reexecutar porque a primeira falhou
    second = await agent.execute_step(http_step, transport=transport, bus=bus)
    assert second.status == "completed"
    assert second.succeeded is True
    assert second.deduplicated is False
    assert second.response_data == {"recovered": True}
    assert attempts == 2

    # Handler não registrado bloqueia; handler que lança exceção falha de forma isolada
    unregistered = await agent.execute_step(
        ActionStep(
            step_id="unreg-1",
            name="Handler ausente",
            action_type="local_handler",
            target_url_or_handler="missing_handler",
            payload={},
            idempotency_key="unreg-idem-1",
        ),
        bus=bus,
    )
    assert unregistered.blocked is True
    assert "unregistered_handler:missing_handler" in unregistered.block_reasons

    failing_local = await agent.execute_step(
        ActionStep(
            step_id="fail-local-1",
            name="Handler com erro",
            action_type="local_handler",
            target_url_or_handler="broken_op",
            payload={},
            idempotency_key="fail-local-idem-1",
        ),
        bus=bus,
    )
    assert failing_local.status == "failed"
    assert failing_local.succeeded is False
    assert failing_local.error is not None
    assert "RuntimeError" in failing_local.error
    assert len(agent.recent_executions(limit=10)) >= 4
    assert agent.registered_handlers() == ["broken_op"]
