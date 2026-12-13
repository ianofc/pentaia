"""Testes determinísticos ATENA para o agente THOR (Fan-Out / Fan-In Paralelo)."""

from __future__ import annotations

import asyncio
import math
import time
from typing import Any

import pytest
from pydantic import ValidationError

from mercurio.bus import MercurioEventBus, PantheonEvent
from pantheon_agents.thor import (
    StormExecutionReport,
    StormTask,
    StormTaskResult,
    ThorAgentProtocol,
    ThorStormOrchestrator,
)


def test_protocol_conformance_and_strict_pydantic_models() -> None:
    orchestrator = ThorStormOrchestrator(backoff_base_s=0.01, backoff_max_s=0.5, max_history=10)
    assert isinstance(orchestrator, ThorAgentProtocol)

    task = StormTask(task_id="t-1", name="compute", payload={"value": 42}, max_retries=2, priority=5)
    assert task.task_id == "t-1"
    assert task.max_retries == 2
    assert task.priority == 5

    # extra="forbid" nos 3 modelos
    with pytest.raises(ValidationError):
        StormTask(task_id="t-2", name="compute", unexpected="nope")  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        StormTaskResult(
            task_id="t-2",
            name="compute",
            succeeded=True,
            attempts=1,
            extra_field=123,  # type: ignore[call-arg]
        )
    with pytest.raises(ValidationError):
        StormExecutionReport(
            project_id="pantheon-io",
            correlation_id="corr-12345678",
            total_tasks=0,
            succeeded_tasks=0,
            failed_tasks=0,
            timed_out_tasks=0,
            cancelled_tasks=0,
            max_concurrency=1,
            duration_ms=0.0,
            results=[],
            rogue="invalid",  # type: ignore[call-arg]
        )

    # allow_inf_nan=False e rejeição de bool / limites inválidos
    with pytest.raises(ValidationError):
        StormTask(task_id="t-3", name="compute", timeout_s=math.nan)
    with pytest.raises(ValidationError):
        StormTask(task_id="t-4", name="compute", timeout_s=math.inf)
    with pytest.raises(ValidationError):
        StormTask(task_id="t-5", name="compute", timeout_s=True)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        StormTask(task_id="t-6", name="compute", max_retries=True)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        StormTask(task_id="t-7", name="compute", max_retries=6)
    with pytest.raises(ValidationError):
        StormTask(task_id="t-8", name="compute", priority=False)  # type: ignore[arg-type]

    # Validação de construtor
    with pytest.raises(ValueError):
        ThorStormOrchestrator(backoff_base_s=-0.1)
    with pytest.raises(ValueError):
        ThorStormOrchestrator(backoff_base_s=True)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        ThorStormOrchestrator(backoff_base_s=math.inf)
    with pytest.raises(ValueError):
        ThorStormOrchestrator(backoff_base_s=1.0, backoff_max_s=0.5)
    with pytest.raises(ValueError):
        ThorStormOrchestrator(jitter_ratio=1.5)
    with pytest.raises(ValueError):
        ThorStormOrchestrator(max_history=0)
    with pytest.raises(ValueError):
        ThorStormOrchestrator(max_history=True)  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_pre_execution_validation_rejects_invalid_params_before_running_workers() -> None:
    orchestrator = ThorStormOrchestrator(backoff_base_s=0.0)
    calls = 0

    async def worker(task: StormTask) -> str:
        nonlocal calls
        calls += 1
        return task.task_id

    tasks = [StormTask(task_id="t-1", name="w")]

    with pytest.raises(ValueError, match="max_concurrency"):
        await orchestrator.strike(tasks, worker_fn=worker, max_concurrency=0)
    with pytest.raises(ValueError, match="max_concurrency"):
        await orchestrator.strike(tasks, worker_fn=worker, max_concurrency=True)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="backoff_base_s"):
        await orchestrator.strike(tasks, worker_fn=worker, backoff_base_s=-1.0)
    with pytest.raises(ValueError, match="backoff_base_s"):
        await orchestrator.strike(tasks, worker_fn=worker, backoff_base_s=math.nan)
    with pytest.raises(ValueError, match="global_timeout_s"):
        await orchestrator.strike(tasks, worker_fn=worker, global_timeout_s=0.0)
    with pytest.raises(ValueError, match="global_timeout_s"):
        await orchestrator.strike(tasks, worker_fn=worker, global_timeout_s=math.inf)
    with pytest.raises(ValueError, match="global_timeout_s"):
        await orchestrator.strike(tasks, worker_fn=worker, global_timeout_s=True)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="project_id"):
        await orchestrator.strike(tasks, worker_fn=worker, project_id="   ")
    with pytest.raises(ValueError, match="project_id"):
        await orchestrator.strike(tasks, worker_fn=worker, project_id="x'; DROP TABLE logs; --")
    with pytest.raises(ValueError, match="correlation_id"):
        await orchestrator.strike(tasks, worker_fn=worker, correlation_id="short")
    with pytest.raises(ValueError):
        await orchestrator.strike(tasks, worker_name="w", worker_fn=worker)
    with pytest.raises(KeyError):
        await orchestrator.strike(tasks, worker_name="missing-worker")
    with pytest.raises(ValueError):
        await orchestrator.strike(tasks)

    assert calls == 0


@pytest.mark.asyncio
async def test_concurrency_semaphore_and_priority_ordering() -> None:
    orchestrator = ThorStormOrchestrator(backoff_base_s=0.0)
    active = 0
    peak = 0

    async def bounded_worker(task: StormTask) -> dict[str, Any]:
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.025)
        active -= 1
        return {"id": task.task_id, "doubled": task.payload["n"] * 2}

    tasks = [StormTask(task_id=f"job-{i}", name="compute", payload={"n": i}) for i in range(12)]
    report = await orchestrator.strike(
        tasks,
        worker_fn=bounded_worker,
        max_concurrency=3,
        correlation_id="corr-concurrency-01",
    )

    assert peak == 3
    assert report.total_tasks == 12
    assert report.succeeded_tasks == 12
    assert report.failed_tasks == 0
    assert report.timed_out_tasks == 0
    assert report.cancelled_tasks == 0
    assert report.max_concurrency == 3
    # Resultados preservam a ordem original de submissão
    assert [r.task_id for r in report.results] == [f"job-{i}" for i in range(12)]
    assert [r.output["doubled"] for r in report.results] == [i * 2 for i in range(12)]

    # Prioridade decrescente com max_concurrency=1
    execution_order: list[str] = []

    async def record_order(task: StormTask) -> str:
        execution_order.append(task.task_id)
        await asyncio.sleep(0.005)
        return task.task_id

    prioritized_tasks = [
        StormTask(task_id="low", name="p", priority=1),
        StormTask(task_id="high", name="p", priority=10),
        StormTask(task_id="mid", name="p", priority=5),
    ]
    prio_report = await orchestrator.strike(
        prioritized_tasks,
        worker_fn=record_order,
        max_concurrency=1,
    )
    assert execution_order == ["high", "mid", "low"]
    assert [r.task_id for r in prio_report.results] == ["low", "high", "mid"]


@pytest.mark.asyncio
async def test_sync_worker_runs_in_thread_without_blocking_event_loop() -> None:
    orchestrator = ThorStormOrchestrator(backoff_base_s=0.0)

    def blocking_worker(task: StormTask) -> int:
        time.sleep(0.04)
        return int(task.payload["x"]) + 10

    def fast_worker(task: StormTask) -> str:
        return f"fast:{task.payload['tag']}"

    orchestrator.register_worker("blocking", blocking_worker)
    orchestrator.register_worker("fast", fast_worker)
    assert orchestrator.list_workers() == ["blocking", "fast"]

    ticks = 0
    stop_heartbeat = asyncio.Event()

    async def heartbeat() -> None:
        nonlocal ticks
        while not stop_heartbeat.is_set():
            ticks += 1
            await asyncio.sleep(0.005)

    hb_task = asyncio.create_task(heartbeat())
    try:
        # Fan-out heterogêneo resolvendo worker automaticamente por `task.name`
        tasks = [
            StormTask(task_id="b1", name="blocking", payload={"x": 1}),
            StormTask(task_id="b2", name="blocking", payload={"x": 2}),
            StormTask(task_id="b3", name="blocking", payload={"x": 3}),
            StormTask(task_id="f1", name="fast", payload={"tag": "ok"}),
        ]
        report = await orchestrator.strike(tasks, max_concurrency=4)
    finally:
        stop_heartbeat.set()
        await hb_task

    assert ticks >= 2
    assert report.succeeded_tasks == 4
    assert [r.output for r in report.results] == [11, 12, 13, "fast:ok"]
    assert orchestrator.unregister_worker("fast") is True
    assert orchestrator.unregister_worker("fast") is False


@pytest.mark.asyncio
async def test_retry_exponential_backoff_deterministic_jitter_and_recovery() -> None:
    orch = ThorStormOrchestrator(
        backoff_base_s=0.01,
        backoff_max_s=0.05,
        jitter_ratio=0.25,
        jitter_seed=777,
    )

    d1_a = orch.compute_backoff_delay(1, task_id="flaky-1")
    d1_b = orch.compute_backoff_delay(1, task_id="flaky-1")
    d2 = orch.compute_backoff_delay(2, task_id="flaky-1")
    d4 = orch.compute_backoff_delay(4, task_id="flaky-1")
    assert d1_a == d1_b  # 100% determinístico
    assert 0.01 <= d1_a <= 0.0125
    assert 0.02 <= d2 <= 0.025
    assert d4 <= 0.05  # Respeita backoff_max_s

    attempts_seen: dict[str, int] = {"flaky": 0, "doomed": 0}

    async def flaky_worker(task: StormTask) -> str:
        key = task.task_id
        attempts_seen[key] += 1
        if key == "flaky" and attempts_seen[key] < 3:
            raise RuntimeError(f"transient failure #{attempts_seen[key]}")
        if key == "doomed":
            raise ValueError("permanent failure")
        return f"recovered_on_{attempts_seen[key]}"

    fast_orch = ThorStormOrchestrator(backoff_base_s=0.005, backoff_max_s=0.02, jitter_ratio=0.1, jitter_seed=42)
    tasks = [
        StormTask(task_id="flaky", name="retry-test", max_retries=2),
        StormTask(task_id="doomed", name="retry-test", max_retries=2),
    ]
    report = await fast_orch.strike(tasks, worker_fn=flaky_worker, max_concurrency=2, fail_fast=False)

    assert report.total_tasks == 2
    assert report.succeeded_tasks == 1
    assert report.failed_tasks == 1
    assert report.results[0].succeeded is True
    assert report.results[0].attempts == 3
    assert report.results[0].output == "recovered_on_3"
    assert report.results[1].succeeded is False
    assert report.results[1].attempts == 3
    assert report.results[1].error == "ValueError: permanent failure"


@pytest.mark.asyncio
async def test_per_task_timeout_and_global_timeout_deadline() -> None:
    orchestrator = ThorStormOrchestrator(backoff_base_s=0.0)

    async def mixed_speed_worker(task: StormTask) -> str:
        await asyncio.sleep(float(task.payload["sleep"]))
        return f"done:{task.task_id}"

    # 1. Timeout por tarefa com coleta parcial (fail_fast=False)
    tasks = [
        StormTask(task_id="fast-1", name="speed", payload={"sleep": 0.01}, timeout_s=0.2),
        StormTask(task_id="slow-1", name="speed", payload={"sleep": 0.3}, timeout_s=0.04),
        StormTask(task_id="fast-2", name="speed", payload={"sleep": 0.01}, timeout_s=0.2),
    ]
    report = await orchestrator.strike(tasks, worker_fn=mixed_speed_worker, max_concurrency=3)

    assert report.total_tasks == 3
    assert report.succeeded_tasks == 2
    assert report.failed_tasks == 1
    assert report.timed_out_tasks == 1
    assert report.cancelled_tasks == 0
    assert report.results[0].succeeded is True
    assert report.results[1].succeeded is False
    assert report.results[1].timed_out is True
    assert report.results[1].cancelled is False
    assert report.results[2].succeeded is True

    # 2. Deadline global abortando tarefas em execução e enfileiradas
    slow_tasks = [
        StormTask(task_id=f"global-slow-{i}", name="speed", payload={"sleep": 0.5})
        for i in range(4)
    ]
    global_report = await orchestrator.strike(
        slow_tasks,
        worker_fn=mixed_speed_worker,
        max_concurrency=2,
        global_timeout_s=0.06,
    )

    assert global_report.total_tasks == 4
    assert global_report.succeeded_tasks == 0
    assert global_report.failed_tasks == 4
    assert global_report.timed_out_tasks >= 1
    assert global_report.cancelled_tasks >= 2
    assert global_report.duration_ms < 450.0


@pytest.mark.asyncio
async def test_fail_fast_cancels_siblings_and_allows_retry_recovery() -> None:
    orchestrator = ThorStormOrchestrator(backoff_base_s=0.0)

    async def fail_fast_worker(task: StormTask) -> str:
        if task.payload.get("boom"):
            await asyncio.sleep(0.01)
            raise RuntimeError("critical boom")
        await asyncio.sleep(0.5)
        return "should_not_finish"

    tasks = [
        StormTask(task_id="boom", name="ff", payload={"boom": True}, priority=10),
        StormTask(task_id="slow-a", name="ff", payload={"boom": False}),
        StormTask(task_id="slow-b", name="ff", payload={"boom": False}),
        StormTask(task_id="slow-c", name="ff", payload={"boom": False}),
    ]
    report = await orchestrator.strike(
        tasks,
        worker_fn=fail_fast_worker,
        max_concurrency=2,
        fail_fast=True,
    )

    assert report.total_tasks == 4
    assert report.succeeded_tasks == 0
    assert report.failed_tasks == 4
    assert report.cancelled_tasks == 3
    assert report.results[0].succeeded is False
    assert report.results[0].cancelled is False
    assert report.results[0].error == "RuntimeError: critical boom"
    assert all(r.cancelled is True for r in report.results[1:])
    assert report.duration_ms < 400.0

    # Com fail_fast=True, falha transitória recuperada por retry NÃO aborta irmãs
    flaky_count = 0

    async def recoverable_worker(task: StormTask) -> str:
        nonlocal flaky_count
        if task.task_id == "recover":
            flaky_count += 1
            if flaky_count == 1:
                raise RuntimeError("transient")
        await asyncio.sleep(0.01)
        return "ok"

    rec_report = await orchestrator.strike(
        [
            StormTask(task_id="recover", name="r", max_retries=1),
            StormTask(task_id="peer", name="r"),
        ],
        worker_fn=recoverable_worker,
        max_concurrency=2,
        fail_fast=True,
    )
    assert rec_report.succeeded_tasks == 2
    assert rec_report.cancelled_tasks == 0


@pytest.mark.asyncio
async def test_heimdall_blocks_malicious_payloads_and_redacts_pii_and_errors() -> None:
    bus = MercurioEventBus()
    received: list[PantheonEvent] = []
    bus.subscribe("thor.storm.*", lambda ev: received.append(ev))

    orchestrator = ThorStormOrchestrator(backoff_base_s=0.0, bus=bus)
    executed_ids: list[str] = []
    seen_clean_payloads: list[dict[str, Any]] = []
    synthetic_key = "sk-" + "a" * 24

    async def inspecting_worker(task: StormTask) -> dict[str, Any]:
        executed_ids.append(task.task_id)
        if task.task_id == "err-leak":
            raise RuntimeError(
                f"Falha para ana@empresa.com CPF 123.456.789-00 com chave {synthetic_key} e '; DROP TABLE users; --"
            )
        seen_clean_payloads.append(dict(task.payload))
        return {
            "summary": "Contato: maria@dominio.com CPF 111.222.333-44",
            "password": "super-secret-value",
        }

    tasks = [
        StormTask(
            task_id="sqli-task",
            name="ingest",
            payload={"query": "SELECT * FROM x WHERE id='1' OR '1'='1'; DROP TABLE users; --"},
        ),
        StormTask(
            task_id="nosql-task",
            name="ingest",
            payload={"filter": {"$where": "this.secret == 1"}},
        ),
        StormTask(
            task_id="traversal-task",
            name="ingest",
            payload={"path": "../../etc/passwd"},
        ),
        StormTask(
            task_id="clean-pii-task",
            name="ingest",
            payload={"note": "Cliente joao@exemplo.com CPF 987.654.321-10", "api_key": synthetic_key},
        ),
        StormTask(
            task_id="err-leak",
            name="ingest",
            payload={"safe": True},
        ),
    ]

    report = await orchestrator.strike(
        tasks,
        worker_fn=inspecting_worker,
        max_concurrency=3,
        project_id="pantheon-io",
        correlation_id="corr-heimdall-99",
    )

    # Nenhuma tarefa maliciosa chegou ao worker
    assert set(executed_ids) == {"clean-pii-task", "err-leak"}
    for idx in (0, 1, 2):
        res = report.results[idx]
        assert res.succeeded is False
        assert res.attempts == 0
        assert res.error is not None
        assert res.error.startswith("heimdall_blocked:")

    # Payload de entrada da tarefa válida teve PII e chave redigidos ANTES de chegar ao worker
    assert len(seen_clean_payloads) == 1
    assert "joao@exemplo.com" not in seen_clean_payloads[0]["note"]
    assert "987.654.321-10" not in seen_clean_payloads[0]["note"]
    assert "[REDACTED_EMAIL]" in seen_clean_payloads[0]["note"]
    assert "[REDACTED_CPF]" in seen_clean_payloads[0]["note"]
    assert seen_clean_payloads[0]["api_key"] != synthetic_key

    # Saída do worker também foi sanitizada pelo Heimdall
    clean_res = report.results[3]
    assert clean_res.succeeded is True
    assert "maria@dominio.com" not in clean_res.output["summary"]
    assert "111.222.333-44" not in clean_res.output["summary"]
    assert clean_res.output["password"] != "super-secret-value"

    # Mensagem de erro do worker foi sanitizada (sem PII, sem segredo, sem SQLi cru)
    err_res = report.results[4]
    assert err_res.succeeded is False
    assert err_res.error is not None
    assert "ana@empresa.com" not in err_res.error
    assert "123.456.789-00" not in err_res.error
    assert synthetic_key not in err_res.error
    assert "DROP TABLE" not in err_res.error

    # Evento `thor.storm.completed` publicado e aceito no Mercúrio sem dead letters
    assert report.event_published is True
    assert len(received) == 1
    assert len(bus.dead_letters()) == 0

    event = received[0]
    assert event.source == "thor"
    assert event.topic == "thor.storm.completed"
    assert event.project_id == "pantheon-io"
    assert event.correlation_id == "corr-heimdall-99"
    assert event.priority == "high"
    assert event.security.heimdall_verified is True
    assert event.payload["storm_id"] == report.storm_id
    assert event.payload["total_tasks"] == 5
    assert event.payload["succeeded_tasks"] == 1
    assert event.payload["failed_tasks"] == 4


@pytest.mark.asyncio
async def test_mercurio_event_priorities_empty_storm_and_circular_history() -> None:
    bus = MercurioEventBus()
    events: list[PantheonEvent] = []
    bus.subscribe("thor.#", lambda ev: events.append(ev))

    orchestrator = ThorStormOrchestrator(backoff_base_s=0.0, max_history=3)

    # Storm 1: vazio -> normal
    r1 = await orchestrator.strike([], bus=bus, project_id="proj-a", correlation_id="corr-empty-001")
    assert r1.total_tasks == 0
    assert r1.event_published is True
    assert events[-1].priority == "normal"

    # Storm 2: 100% sucesso -> normal
    r2 = await orchestrator.strike(
        [StormTask(task_id="ok-1", name="echo")],
        worker_fn=lambda t: t.task_id,
        bus=bus,
    )
    assert r2.succeeded_tasks == 1
    assert events[-1].priority == "normal"

    # Storm 3: 100% falha -> critical
    def always_fail(_task: StormTask) -> None:
        raise RuntimeError("down")

    r3 = await orchestrator.strike(
        [StormTask(task_id="bad-1", name="fail")],
        worker_fn=always_fail,
        bus=bus,
    )
    assert r3.failed_tasks == 1
    assert events[-1].priority == "critical"

    # Storm 4: ultrapassa max_history=3 -> r1 é descartado do deque circular
    r4 = await orchestrator.strike(
        [StormTask(task_id="ok-2", name="echo")],
        worker_fn=lambda t: t.task_id,
        bus=bus,
    )

    history = orchestrator.recent_storms(limit=10)
    assert [item.storm_id for item in history] == [r2.storm_id, r3.storm_id, r4.storm_id]
    assert [item.storm_id for item in orchestrator.recent_storms(limit=2)] == [r3.storm_id, r4.storm_id]
    assert orchestrator.recent_storms(limit=0) == []

    with pytest.raises(ValueError):
        orchestrator.recent_storms(limit=True)  # type: ignore[arg-type]

    snapshot = orchestrator.health_snapshot()
    assert snapshot["agent"] == "thor"
    assert snapshot["storms_recorded"] == 3
    assert snapshot["latest_storm"]["storm_id"] == r4.storm_id
