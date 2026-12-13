"""Regression tests covering all CRITICAL & WARNING findings from Avengers Bug Hunters (B1-B5)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from mercurio.bus import DeadLetterEntry, MercurioEventBus, PentaEvent
from pantheon_agents.ariadne import AriadneLineageAgent
from pantheon_agents.loki import LokiChaosAgent, LokiFaultError
from pantheon_agents.odisseu import MissionTask, OdisseuStrategistAgent
from pantheon_agents.perseu import PerseuActionAgent
from pantheon_agents.prometeu import PrometeuForesightAgent, ScenarioOption
from pantheon_agents.thor import StormTask, ThorStormOrchestrator


# ---------------------------------------------------------------------------
# B1: THOR Regressions
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_thor_external_cancellation_cleans_up_child_tasks() -> None:
    started = asyncio.Event()
    cancelled_workers = 0

    async def slow_worker(task: StormTask) -> str:
        nonlocal cancelled_workers
        started.set()
        try:
            await asyncio.sleep(30.0)
            return "done"
        except asyncio.CancelledError:
            cancelled_workers += 1
            raise

    thor = ThorStormOrchestrator()
    tasks = [
        StormTask(task_id="t1", name="slow-1", payload={"i": 1}),
        StormTask(task_id="t2", name="slow-2", payload={"i": 2}),
    ]
    storm_task = asyncio.create_task(
        thor.strike(tasks, worker_fn=slow_worker, max_concurrency=2)
    )
    await asyncio.wait_for(started.wait(), timeout=2.0)
    await asyncio.sleep(0.02)
    storm_task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await storm_task

    await asyncio.sleep(0.05)
    assert cancelled_workers >= 1


@pytest.mark.asyncio
async def test_thor_worker_cancelled_error_double_quote_sqli_and_pii_outputs() -> None:
    bus = MercurioEventBus(enforce_heimdall=True)
    published: list[PentaEvent] = []
    bus.subscribe("thor.#", lambda e: published.append(e))

    async def tricky_worker(task: StormTask) -> Any:
        mode = task.payload["mode"]
        if mode == "cancel":
            raise asyncio.CancelledError()
        if mode == "sqli_err":
            raise RuntimeError('db failed near " OR "1"="1 for alice@example.com')
        if mode == "cyclic_pii":
            d: dict[str, Any] = {
                "alice@example.com": "contact bob@example.com",
                "tags": {"alpha", "beta"},
            }
            d["self"] = d
            return d
        if mode == "sqli_output":
            return {"query": "' OR '1'='1'"}
        return "ok"

    thor = ThorStormOrchestrator(bus=bus)
    report = await thor.strike(
        [
            StormTask(task_id="c1", name="cancels", payload={"mode": "cancel"}),
            StormTask(task_id="e1", name="errors", payload={"mode": "sqli_err"}),
            StormTask(task_id="o1", name="output", payload={"mode": "cyclic_pii"}),
            StormTask(task_id="s1", name="sqli-out", payload={"mode": "sqli_output"}),
        ],
        worker_fn=tricky_worker,
        max_concurrency=4,
        correlation_id="alice@example.com",
    )

    by_id = {r.task_id: r for r in report.results}
    assert by_id["c1"].cancelled is True
    assert by_id["e1"].succeeded is False
    assert "alice@example.com" not in (by_id["e1"].error or "")
    assert by_id["o1"].succeeded is True
    assert "alice@example.com" not in str(by_id["o1"].output)
    assert "bob@example.com" not in str(by_id["o1"].output)
    assert by_id["s1"].succeeded is True
    assert "1'='1" not in str(by_id["s1"].output)
    assert "[redacted]" in str(by_id["s1"].output).lower()
    assert "alice@example.com" not in report.correlation_id
    assert report.event_published is True
    assert len(published) == 1
    assert len(bus.dead_letters()) == 0

    # Deep copy protection
    history = thor.recent_storms()
    history[0].project_id = "mutated"
    assert thor.recent_storms()[0].project_id != "mutated"


def test_thor_compute_backoff_rejects_bool_and_handles_large_attempt() -> None:
    thor = ThorStormOrchestrator()
    with pytest.raises(ValueError):
        thor.compute_backoff_delay(True)  # type: ignore[arg-type]
    delay = thor.compute_backoff_delay(5000, backoff_base_s=0.1)
    assert 0.0 <= delay <= 60.0


# ---------------------------------------------------------------------------
# B2: PROMETEU Regressions
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_prometeu_llm_model_pii_tautology_summary_and_unclamped_ranking() -> None:
    bus = MercurioEventBus(enforce_heimdall=True)
    published: list[PentaEvent] = []
    bus.subscribe("prometeu.#", lambda e: published.append(e))

    prometeu = PrometeuForesightAgent()
    # Invalid characters like '@' in correlation_id are strictly rejected
    with pytest.raises(ValueError):
        await prometeu.simulate(
            goal="Check id",
            options=[
                ScenarioOption(
                    option_id="opt_x",
                    name="Plan X",
                    description="X",
                    estimated_latency_ms=10.0,
                    failure_probability=0.0,
                    impact_score=50.0,
                )
            ],
            correlation_id="bob@example.com",
        )

    report = await prometeu.simulate(
        goal="Scale cluster or 1=1",
        options=[
            ScenarioOption(
                option_id="opt_good",
                name="Plan or 1=1 fast",
                description="Fast scale option",
                llm_model="model-alice@example.com",
                estimated_tokens_in=100,
                estimated_tokens_out=50,
                estimated_latency_ms=100.0,
                failure_probability=0.01,
                impact_score=95.0,
            ),
            ScenarioOption(
                option_id="opt_better",
                name="Plan ultra",
                description="Ultra scale option",
                llm_model="gemini-2.5-pro",
                estimated_tokens_in=100,
                estimated_tokens_out=50,
                estimated_latency_ms=50.0,
                failure_probability=0.0,
                impact_score=100.0,
            ),
            ScenarioOption(
                option_id="opt_doomed",
                name="Plan doomed",
                description="Always fails",
                estimated_tokens_in=100,
                estimated_tokens_out=50,
                estimated_latency_ms=100.0,
                failure_probability=1.0,
                impact_score=10.0,
            ),
        ],
        bus=bus,
        correlation_id="corr-123.456.789-01",
    )

    assert report.best_option_id == "opt_better"
    assert "alice@example.com" not in str(report.model_dump())
    assert "123.456.789-01" not in report.correlation_id
    doomed = next(e for e in report.evaluations if e.option_id == "opt_doomed")
    nominal_outcome = next(o for o in doomed.outcomes if o.scenario_label == "nominal")
    optimistic_outcome = next(o for o in doomed.outcomes if o.scenario_label == "optimistic")
    assert nominal_outcome.success_probability == 0.0
    assert optimistic_outcome.success_probability == 0.0
    assert report.event_published is True
    assert len(published) == 1
    assert len(bus.dead_letters()) == 0

    assert prometeu.recent_simulations(True) == []  # type: ignore[arg-type]
    sims = prometeu.recent_simulations(1)
    assert len(sims) == 1
    sims[0].summary = "mutated"
    assert prometeu.recent_simulations(1)[0].summary != "mutated"


# ---------------------------------------------------------------------------
# B3: LOKI Regressions
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_loki_shadow_probing_does_not_pollute_live_bus_or_perseu() -> None:
    bus = MercurioEventBus(enforce_heimdall=True)
    wildcard_events: list[PentaEvent] = []
    bus.subscribe("#", lambda e: wildcard_events.append(e))

    perseu = PerseuActionAgent(bus=bus)
    loki = LokiChaosAgent(bus=bus, perseu=perseu, pass_threshold=80.0)

    report = await loki.run_red_team_drill(
        correlation_id="secret-user@example.com",
    )

    assert report.passed is True
    assert report.resilience_score == 100.0
    assert "secret-user@example.com" not in report.correlation_id
    assert len(bus.dead_letters()) == 0
    # Only the clean Loki drill summary event should hit the live bus (zero synthetic probes)
    assert len(wildcard_events) == 1
    assert wildcard_events[0].source == "loki"
    assert len(perseu.recent_executions()) == 0


@pytest.mark.asyncio
async def test_loki_inject_fault_blocks_threats_and_redacts_pii_even_when_safe_mode_false() -> None:
    loki = LokiChaosAgent(safe_mode=False)
    # SQLi/threat in fault_message is rejected even when safe_mode=False
    with pytest.raises(ValueError):
        await loki.inject_fault(
            lambda: "ok",
            fail_rate=1.0,
            seed=42,
            fault_message="leak ; DROP TABLE users; --",
        )
    # PII in fault_message is redacted before raising LokiFaultError
    with pytest.raises(LokiFaultError) as exc_info:
        await loki.inject_fault(
            lambda: "ok",
            fail_rate=1.0,
            seed=42,
            fault_message="timeout for alice@example.com",
        )
    assert "alice@example.com" not in str(exc_info.value)


# ---------------------------------------------------------------------------
# B4: ODISSEU Regressions
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_odisseu_no_double_execution_on_worker_type_error() -> None:
    calls = 0

    def buggy_worker(task: MissionTask, context: dict[str, Any]) -> Any:
        nonlocal calls
        calls += 1
        raise TypeError("internal worker type mismatch")

    odisseu = OdisseuStrategistAgent()
    odisseu.register_agent_executor("zios", buggy_worker)
    plan = await odisseu.plan_mission(
        objective="Test single invocation",
        tasks=[MissionTask(task_id="t1", agent_code="zios", action="compute")],
    )
    report = await odisseu.execute_mission(plan)

    assert calls == 1
    assert report.failed_tasks == 1
    assert report.outcomes[0].succeeded is False
    assert report.outcomes[0].skipped is False


@pytest.mark.asyncio
async def test_odisseu_sanitizes_tampered_plan_and_blocks_hostile_worker_output() -> None:
    bus = MercurioEventBus(enforce_heimdall=True)
    published: list[PentaEvent] = []
    bus.subscribe("odisseu.#", lambda e: published.append(e))

    def pii_cyclic_worker(task: MissionTask, context: dict[str, Any]) -> Any:
        d: dict[str, Any] = {"owner": "alice@example.com"}
        d["cycle"] = d
        return d

    def sqli_worker(task: MissionTask, context: dict[str, Any]) -> Any:
        return {"sql": "' OR '1'='1'"}

    odisseu = OdisseuStrategistAgent(bus=bus)
    odisseu.register_agent_executor("zios", pii_cyclic_worker)
    odisseu.register_agent_executor("iris", sqli_worker)

    plan = await odisseu.plan_mission(
        objective="Safe planning",
        tasks=[
            MissionTask(task_id="t1", agent_code="zios", action="run"),
            MissionTask(task_id="t2", agent_code="iris", action="scan"),
        ],
    )
    # Tamper objective with PII after planning
    plan.objective = "Contact bob@example.com"
    report = await odisseu.execute_mission(plan, stop_on_failure=False)

    outcomes_by_id = {o.task_id: o for o in report.outcomes}
    assert outcomes_by_id["t1"].succeeded is True
    assert "alice@example.com" not in str(outcomes_by_id["t1"].output)
    assert "[cyclic_ref]" in str(outcomes_by_id["t1"].output)
    # SQLi output from worker must be blocked by Heimdall
    assert outcomes_by_id["t2"].succeeded is False
    assert len(bus.dead_letters()) == 0
    assert report.event_published is True

    # Positional limit, bool rejection, and deep copy
    plans = odisseu.recent_plans(1)
    assert len(plans) == 1
    plans[0].objective = "mutated"
    assert odisseu.recent_plans(1)[0].objective != "mutated"
    with pytest.raises(ValueError):
        odisseu.recent_plans(True)  # type: ignore[arg-type]

    # Control-char cleanup in unregister
    assert odisseu.unregister_agent_executor("zios\r\n") is True


# ---------------------------------------------------------------------------
# B5: ARIADNE Regressions
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_ariadne_blocks_html_backtick_reassembly_and_mermaid_directives() -> None:
    bus = MercurioEventBus(enforce_heimdall=True)
    bus._dead_letters.append(
        DeadLetterEntry(
            event_id="evt-tricky-01",
            correlation_id="corr-tricky-01",
            topic="iris.probe.failed",
            subscriber_id="sub-<b>evil</b>",
            reason="Failed: <s<b>cript>alert(1)</script> %%{init: {'theme':'dark'}}%% ` OR `1`=`1 \\",
        )
    )

    ariadne = AriadneLineageAgent()
    report = await ariadne.trace_correlation(
        "corr-tricky-01", bus=bus, publish_report=True
    )

    assert len(report.dead_letters) == 1
    reason = report.dead_letters[0].reason
    assert "<script" not in reason.lower()
    assert "%%" not in report.mermaid_diagram
    assert report.event_published is True
    assert len(bus.dead_letters()) == 1  # publish_report itself was NOT blocked

    traces = ariadne.recent_traces()
    traces[0].root_cause_summary = "mutated"
    assert ariadne.recent_traces()[0].root_cause_summary != "mutated"


def test_ariadne_diamond_scc_exact_cycle_and_distinct_pii_nodes() -> None:
    ariadne = AriadneLineageAgent()

    # Two distinct PII nodes must NOT collapse into a fake self-loop
    pii_report = ariadne.analyze_dependency_graph(
        edges={"alice@example.com": ["bob@example.com"]},
    )
    assert pii_report.has_cycles is False
    assert len(pii_report.nodes) == 2
    assert pii_report.nodes[0] != pii_report.nodes[1]
    assert "alice@example.com" not in str(pii_report.nodes)
    assert "bob@example.com" not in str(pii_report.nodes)

    # Exponential diamond leading into a cycle at the end must still be detected accurately
    edges: dict[str, list[str]] = {}
    for i in range(14):
        edges[f"n{i}"] = [f"a{i}", f"b{i}"]
        edges[f"a{i}"] = [f"n{i+1}"]
        edges[f"b{i}"] = [f"n{i+1}"]
    edges["n14"] = ["n0"]  # Closes huge SCC

    cycle_report = ariadne.analyze_dependency_graph(edges=edges)
    assert cycle_report.has_cycles is True
    assert len(cycle_report.cycles) >= 1
    assert cycle_report.cycles[0][0] == cycle_report.cycles[0][-1]
