"""Suíte de testes determinísticos ATENA para o agente ODISSEU (`pantheon_agents.odisseu`).

100% offline: valida protocolo, heurística de formação de esquadrões PT-BR/EN,
algoritmo de Kahn (camadas paralelizáveis, detecção de ciclos, dependências
ausentes e IDs duplicados), execução real sync/async, `dry_run=True`, falha com
`skipped=True`, blindagem Zero-Trust Heimdall (PII/SQLi/NoSQLi/path traversal)
e publicação de eventos no `MercurioEventBus` (`source="odisseu"`).
"""

from __future__ import annotations

import math
from typing import Any

import pytest
from pydantic import ValidationError

from mercurio.bus import MercurioEventBus, PantheonEvent
from pantheon_agents.odisseu import (
    CANONICAL_AGENTS,
    CyclicDependencyError,
    MissionExecutionReport,
    MissionPlan,
    MissionTask,
    MissionTaskOutcome,
    OdisseuAgentProtocol,
    OdisseuStrategistAgent,
)


def test_protocol_conformance_and_strict_pydantic_models() -> None:
    agent = OdisseuStrategistAgent()
    assert isinstance(agent, OdisseuAgentProtocol)

    task = MissionTask(
        task_id="step-01",
        agent_code="  IRIS  ",
        action="  coletar tendencias  ",
        depends_on=["init-00", "init-00"],
        payload={"limit": 10},
    )
    assert task.agent_code == "iris"
    assert task.action == "coletar tendencias"
    assert task.depends_on == ["init-00"]

    with pytest.raises(ValidationError):
        MissionTask(
            task_id="step-extra",
            agent_code="iris",
            action="scan",
            unexpected_field="nope",  # type: ignore[call-arg]
        )

    with pytest.raises(ValidationError):
        MissionTaskOutcome(
            task_id="step-nan",
            agent_code="iris",
            succeeded=True,
            duration_ms=math.nan,
        )

    with pytest.raises(ValidationError):
        MissionTask(task_id="../escape", agent_code="iris", action="scan")

    with pytest.raises(ValueError):
        agent.register_agent_executor("invalid agent!", lambda t: t)

    with pytest.raises(TypeError):
        agent.register_agent_executor("iris", "not-callable")  # type: ignore[arg-type]

    agent.register_agent_executor("IRIS", lambda t: {"ok": True})
    assert agent.registered_agents() == ["iris"]
    assert agent.unregister_agent_executor("iris") is True
    assert agent.unregister_agent_executor("iris") is False


def test_assemble_squad_ptbr_and_en_scenarios_with_heimdall_guard() -> None:
    agent = OdisseuStrategistAgent()

    # Cenário 1: Ação externa / produção / deploy + testes + monitoramento -> garante Heimdall
    deploy_squad = agent.assemble_squad(
        "Realizar deploy seguro em produção via Docker, disparar webhook para parceiro, "
        "rodar testes pytest de regressão e monitorar CPU e latência"
    )
    assert deploy_squad[0] == "heimdall"
    assert {"heimdall", "atlas", "perseu", "atena", "argos", "chronos"}.issubset(set(deploy_squad))
    assert all(code in CANONICAL_AGENTS for code in deploy_squad)

    # Cenário 2: Inteligência de notícias, ETL, memória vetorial, IA e relatório executivo
    intel_squad = agent.assemble_squad(
        "Collect market news with RSS scraping, ingest CSV and JSON ETL documents into "
        "vector RAG memory, run Gemini LLM triage and publish executive summary report"
    )
    assert "heimdall" in intel_squad  # iris está no esquadrão (coleta externa)
    assert {"iris", "demeter", "mnemos", "tas", "zios", "clio"}.issubset(set(intel_squad))

    # Cenário 3: Voz/Áudio + Governança + Consolidação noturna + Linhagem de causa raiz
    voice_gov_squad = agent.assemble_squad(
        "Transcrever áudio WAV de voz, avaliar política de governança e autonomia, "
        "rastrear causa raiz no grafo de dependência e executar limpeza noturna de sono"
    )
    assert {"orfeu", "temis", "ariadne", "hipnos", "heimdall"}.issubset(set(voice_gov_squad))

    # Cenário 4: Carga pesada + Engenharia do Caos + Inovação + Barramento de eventos
    resilience_squad = agent.assemble_squad(
        "Executar load test de benchmark em paralelo com chaos red-team fuzzing, "
        "forjar protótipo de arquitetura e disparar alertas no barramento pub/sub"
    )
    assert resilience_squad[0] == "heimdall"
    assert {"thor", "loki", "prometeu", "mercurio", "heimdall"}.issubset(set(resilience_squad))

    # Cenário 5: Objetivo genérico sem palavras-chave específicas -> fallback tático determinístico
    generic_squad = agent.assemble_squad("Alinhar metas trimestrais do time interno")
    assert generic_squad == ["heimdall", "odisseu", "zios"]

    # Verificação de fronteira de palavra: "diario" não deve ativar "ia" (zios) nem "email" ativar "ai"
    boundary_squad = agent.assemble_squad("Revisar manual de processo diário interno")
    assert "clio" in boundary_squad
    assert "zios" not in boundary_squad


@pytest.mark.asyncio
async def test_plan_mission_topological_stages_diamond_dag() -> None:
    agent = OdisseuStrategistAgent()
    tasks = [
        MissionTask(task_id="t-report", agent_code="clio", action="gerar relatorio", depends_on=["t-triage", "t-digest"]),
        MissionTask(task_id="t-triage", agent_code="tas", action="priorizar sinais", depends_on=["t-guard"]),
        MissionTask(task_id="t-digest", agent_code="demeter", action="digerir json", depends_on=["t-guard"]),
        MissionTask(task_id="t-guard", agent_code="heimdall", action="validar politica"),
    ]

    plan = await agent.plan_mission(
        "Campanha diamante de inteligência e digestão",
        tasks=tasks,
        project_id="pantheon-io",
        correlation_id="corr-diamond-001",
    )

    assert isinstance(plan, MissionPlan)
    assert plan.correlation_id == "corr-diamond-001"
    assert plan.project_id == "pantheon-io"
    assert plan.stages == [
        ["t-guard"],
        ["t-triage", "t-digest"],
        ["t-report"],
    ]
    assert plan.execution_order == ["t-guard", "t-triage", "t-digest", "t-report"]
    assert plan.selected_squad == ["clio", "tas", "demeter", "heimdall"]
    assert plan.event_published is False
    assert len(agent.recent_plans()) == 1


@pytest.mark.asyncio
async def test_plan_mission_auto_synthesizes_multistage_dag_when_tasks_omitted() -> None:
    agent = OdisseuStrategistAgent()
    plan = await agent.plan_mission(
        "Coletar notícias via scraping, processar CSV em ETL, sintetizar decisão com Gemini, "
        "executar webhook externo e validar testes pytest",
        project_id="hemera-os",
    )

    assert plan.selected_squad[0] == "heimdall"
    assert len(plan.tasks) == len(plan.selected_squad)
    assert len(plan.stages) >= 3
    # Camada 0 deve conter a guarda Heimdall antes das camadas de coleta/execução/QA
    assert "task-heimdall" in plan.stages[0]
    assert set(plan.execution_order) == {t.task_id for t in plan.tasks}
    assert [tid for stage in plan.stages for tid in stage] == plan.execution_order


@pytest.mark.asyncio
async def test_plan_mission_detects_cycles_missing_deps_and_duplicates() -> None:
    agent = OdisseuStrategistAgent()

    # 1. Ciclo direto de 2 nós (a <-> b)
    two_node_cycle = [
        MissionTask(task_id="a", agent_code="iris", action="step a", depends_on=["b"]),
        MissionTask(task_id="b", agent_code="tas", action="step b", depends_on=["a"]),
    ]
    with pytest.raises(CyclicDependencyError) as exc_info:
        await agent.plan_mission("Campanha cíclica", tasks=two_node_cycle)
    assert isinstance(exc_info.value, ValueError)

    # 2. Ciclo de 3 nós com raiz válida (root -> x -> y -> z -> x)
    three_node_cycle = [
        MissionTask(task_id="root", agent_code="heimdall", action="guard"),
        MissionTask(task_id="x", agent_code="iris", action="step x", depends_on=["root", "z"]),
        MissionTask(task_id="y", agent_code="tas", action="step y", depends_on=["x"]),
        MissionTask(task_id="z", agent_code="zios", action="step z", depends_on=["y"]),
    ]
    with pytest.raises(CyclicDependencyError):
        await agent.plan_mission("Campanha com subciclo", tasks=three_node_cycle)

    # 3. Auto-dependência (self-loop)
    self_loop = [
        MissionTask(task_id="solo", agent_code="zios", action="loop", depends_on=["solo"]),
    ]
    with pytest.raises(CyclicDependencyError):
        await agent.plan_mission("Campanha auto-ciclo", tasks=self_loop)

    # 4. Dependência ausente / inexistente
    missing_dep = [
        MissionTask(task_id="t1", agent_code="iris", action="scan", depends_on=["ghost-task"]),
    ]
    with pytest.raises(ValueError, match="Dependência desconhecida"):
        await agent.plan_mission("Campanha dependência ausente", tasks=missing_dep)

    # 5. task_id duplicado
    duplicate_ids = [
        MissionTask(task_id="dup", agent_code="iris", action="scan 1"),
        MissionTask(task_id="dup", agent_code="tas", action="scan 2"),
    ]
    with pytest.raises(ValueError, match="duplicado"):
        await agent.plan_mission("Campanha duplicada", tasks=duplicate_ids)

    # 6. Lista vazia de tarefas
    with pytest.raises(ValueError):
        await agent.plan_mission("Campanha vazia", tasks=[])


@pytest.mark.asyncio
async def test_execute_mission_real_sync_and_async_executors_and_dry_run() -> None:
    agent = OdisseuStrategistAgent()
    call_log: list[str] = []

    def heimdall_sync(task: MissionTask) -> dict[str, Any]:
        call_log.append(f"{task.task_id}:{task.agent_code}")
        return {"verified": True, "action": task.action}

    async def iris_async(task: MissionTask, context: dict[str, Any]) -> dict[str, Any]:
        call_log.append(f"{task.task_id}:{task.agent_code}")
        assert context["previous_outputs"]["t-guard"]["verified"] is True
        return {"signals": 3, "mission_id": context["mission_id"]}

    def clio_action_payload(action: str, payload: dict[str, Any]) -> dict[str, Any]:
        call_log.append(f"clio:{action}")
        return {"summary": action, "format": payload.get("format")}

    agent.register_agent_executor("heimdall", heimdall_sync)
    agent.register_agent_executor("iris", iris_async)
    agent.register_agent_executor("clio", clio_action_payload)

    tasks = [
        MissionTask(task_id="t-guard", agent_code="heimdall", action="validar contexto"),
        MissionTask(task_id="t-scan", agent_code="iris", action="coletar radar", depends_on=["t-guard"]),
        MissionTask(
            task_id="t-report",
            agent_code="clio",
            action="publicar resumo",
            depends_on=["t-scan"],
            payload={"format": "markdown"},
        ),
    ]
    plan = await agent.plan_mission(
        "Executar campanha real de monitoramento",
        tasks=tasks,
        project_id="pantheon-io",
        correlation_id="corr-real-exec-01",
    )

    # 1. Simulação dry_run=True não invoca nenhum executor
    dry_report = await agent.execute_mission(plan, dry_run=True)
    assert isinstance(dry_report, MissionExecutionReport)
    assert dry_report.dry_run is True
    assert dry_report.succeeded is True
    assert dry_report.total_tasks == 3
    assert dry_report.completed_tasks == 3
    assert dry_report.failed_tasks == 0
    assert dry_report.skipped_tasks == 0
    assert call_log == []
    assert all(out.output["dry_run"] is True for out in dry_report.outcomes)

    # 2. Execução real chama executores sync e async respeitando a ordem do DAG
    real_report = await agent.execute_mission(plan, dry_run=False)
    assert real_report.dry_run is False
    assert real_report.succeeded is True
    assert real_report.total_tasks == 3
    assert real_report.completed_tasks == 3
    assert real_report.failed_tasks == 0
    assert real_report.skipped_tasks == 0
    assert real_report.duration_ms >= 0.0
    assert call_log == ["t-guard:heimdall", "t-scan:iris", "clio:publicar resumo"]
    assert real_report.outcomes[1].output["signals"] == 3
    assert real_report.outcomes[2].output == {"summary": "publicar resumo", "format": "markdown"}
    assert len(agent.recent_reports()) == 2


@pytest.mark.asyncio
async def test_execute_mission_failure_marks_dependents_skipped_and_supports_continue() -> None:
    agent = OdisseuStrategistAgent()
    executed: list[str] = []

    def ok_exec(task: MissionTask) -> dict[str, Any]:
        executed.append(task.task_id)
        return {"status": "ok"}

    async def failing_exec(task: MissionTask) -> dict[str, Any]:
        executed.append(task.task_id)
        raise RuntimeError("Falha ao processar cliente CPF 123.456.789-00")

    agent.register_agent_executor("heimdall", ok_exec)
    agent.register_agent_executor("perseu", failing_exec)
    agent.register_agent_executor("atena", ok_exec)
    agent.register_agent_executor("clio", ok_exec)

    tasks = [
        MissionTask(task_id="t1-guard", agent_code="heimdall", action="guard"),
        MissionTask(task_id="t2-action", agent_code="perseu", action="dispatch", depends_on=["t1-guard"]),
        MissionTask(task_id="t3-qa", agent_code="atena", action="verify", depends_on=["t2-action"]),
        MissionTask(task_id="t4-independent", agent_code="clio", action="log", depends_on=["t1-guard"]),
    ]
    plan = await agent.plan_mission("Campanha com falha controlada", tasks=tasks)

    # Modo padrão stop_on_failure=True: t2 falha, t4 (restante) e t3 (dependente) são marcadas skipped=True
    stop_report = await agent.execute_mission(plan, stop_on_failure=True)
    assert stop_report.succeeded is False
    assert stop_report.total_tasks == 4
    assert stop_report.completed_tasks == 1
    assert stop_report.failed_tasks == 1
    assert stop_report.skipped_tasks == 2

    by_id = {outcome.task_id: outcome for outcome in stop_report.outcomes}
    assert by_id["t1-guard"].succeeded is True
    assert by_id["t2-action"].succeeded is False
    assert by_id["t2-action"].skipped is False
    assert by_id["t2-action"].error is not None
    assert "123.456.789-00" not in by_id["t2-action"].error
    assert "[REDACTED_CPF]" in by_id["t2-action"].error
    assert by_id["t3-qa"].skipped is True
    assert by_id["t4-independent"].skipped is True

    # Modo stop_on_failure=False: ramo independente (t4) executa e t3 dependente continua skipped=True
    executed.clear()
    continue_report = await agent.execute_mission(plan, stop_on_failure=False)
    assert continue_report.succeeded is False
    assert continue_report.completed_tasks == 2
    assert continue_report.failed_tasks == 1
    assert continue_report.skipped_tasks == 1

    cont_by_id = {outcome.task_id: outcome for outcome in continue_report.outcomes}
    assert cont_by_id["t4-independent"].succeeded is True
    assert cont_by_id["t4-independent"].skipped is False
    assert cont_by_id["t3-qa"].skipped is True

    # Executor ausente falha de forma limpa sem lançar exceção não tratada
    unregistered_plan = await agent.plan_mission(
        "Tarefa sem executor",
        tasks=[MissionTask(task_id="t-missing", agent_code="thor", action="hammer")],
    )
    missing_report = await agent.execute_mission(unregistered_plan)
    assert missing_report.succeeded is False
    assert missing_report.failed_tasks == 1
    assert "Nenhum executor registrado" in (missing_report.outcomes[0].error or "")


@pytest.mark.asyncio
async def test_heimdall_pii_sanitization_and_injection_blocking() -> None:
    agent = OdisseuStrategistAgent()

    # 1. Sanitização de PII e campos sensíveis em objective, action e payload
    plan = await agent.plan_mission(
        "Auditar atendimento do cliente CPF 111.222.333-44 e email analista@empresa.com.br",
        tasks=[
            MissionTask(
                task_id="t-pii",
                agent_code="heimdall",
                action="notificar usuario@dominio.com.br sobre pedido",
                payload={
                    "contact": "Telefone (11) 98765-4321 e CPF 555.666.777-88",
                    "password": "test-placeholder-value",
                    "items": 2,
                },
            )
        ],
        project_id="pantheon-io",
    )

    assert "111.222.333-44" not in plan.objective
    assert "analista@empresa.com.br" not in plan.objective
    assert "[REDACTED_CPF]" in plan.objective
    assert "[REDACTED_EMAIL]" in plan.objective

    sanitized_task = plan.tasks[0]
    assert "usuario@dominio.com.br" not in sanitized_task.action
    assert "[REDACTED_EMAIL]" in sanitized_task.action
    assert "555.666.777-88" not in sanitized_task.payload["contact"]
    assert "98765-4321" not in sanitized_task.payload["contact"]
    assert sanitized_task.payload["password"] == "***"
    assert sanitized_task.payload["items"] == 2

    # 2. Bloqueio de SQL Injection em objective
    with pytest.raises(ValueError, match="Heimdall"):
        agent.assemble_squad("Analisar tabela; DROP TABLE users")

    with pytest.raises(ValueError, match="Heimdall"):
        await agent.plan_mission("Buscar dados ' OR '1'='1")

    # 3. Bloqueio de SQLi / NoSQLi / Path Traversal em action, payload e project_id
    with pytest.raises(ValueError, match="Heimdall"):
        await agent.plan_mission(
            "Missão válida",
            tasks=[
                MissionTask(
                    task_id="t-sqli",
                    agent_code="demeter",
                    action="exportar UNION SELECT * FROM accounts",
                )
            ],
        )

    with pytest.raises(ValueError, match="Heimdall"):
        await agent.plan_mission(
            "Missão válida",
            tasks=[
                MissionTask(
                    task_id="t-nosql",
                    agent_code="demeter",
                    action="filtrar registros",
                    payload={"query": {"$where": "this.active == true"}},
                )
            ],
        )

    with pytest.raises(ValueError, match="Heimdall"):
        await agent.plan_mission(
            "Missão válida",
            tasks=[
                MissionTask(
                    task_id="t-traversal",
                    agent_code="demeter",
                    action="ler arquivo",
                    payload={"path": "../../etc/passwd"},
                )
            ],
        )

    with pytest.raises(ValueError, match="Heimdall"):
        await agent.plan_mission("Missão válida", project_id="../escape-tenant")


@pytest.mark.asyncio
async def test_mercurio_event_bus_emits_planned_and_completed_events() -> None:
    bus = MercurioEventBus()
    received: list[PantheonEvent] = []
    bus.subscribe("odisseu.mission.*", lambda ev: received.append(ev))

    agent = OdisseuStrategistAgent(bus=bus)
    agent.register_agent_executor("heimdall", lambda task: {"guard": "ok"})
    agent.register_agent_executor("zios", lambda task: {"decision": "approved"})

    tasks = [
        MissionTask(task_id="t-guard", agent_code="heimdall", action="validar escopo"),
        MissionTask(task_id="t-decide", agent_code="zios", action="sintetizar plano", depends_on=["t-guard"]),
    ]

    plan = await agent.plan_mission(
        "Planejar e executar estratégia tática",
        tasks=tasks,
        project_id="pantheon-io",
        correlation_id="corr-mercurio-01",
    )
    assert plan.event_published is True

    report = await agent.execute_mission(plan)
    assert report.event_published is True
    assert report.succeeded is True

    assert len(received) == 2

    planned_ev, completed_ev = received
    assert planned_ev.source == "odisseu"
    assert planned_ev.topic == "odisseu.mission.planned"
    assert planned_ev.project_id == "pantheon-io"
    assert planned_ev.correlation_id == "corr-mercurio-01"
    assert planned_ev.security.heimdall_verified is True
    assert planned_ev.payload["mission_id"] == plan.mission_id
    assert planned_ev.payload["stages"] == [["t-guard"], ["t-decide"]]
    assert planned_ev.payload["task_count"] == 2

    assert completed_ev.source == "odisseu"
    assert completed_ev.topic == "odisseu.mission.completed"
    assert completed_ev.priority == "normal"
    assert completed_ev.project_id == "pantheon-io"
    assert completed_ev.correlation_id == "corr-mercurio-01"
    assert completed_ev.security.heimdall_verified is True
    assert completed_ev.payload["mission_id"] == plan.mission_id
    assert completed_ev.payload["succeeded"] is True
    assert completed_ev.payload["completed_tasks"] == 2
    assert completed_ev.payload["failed_tasks"] == 0
    assert completed_ev.payload["skipped_tasks"] == 0

    # Verifica que falha na execução eleva prioridade do evento completed para "high"
    failing_plan = await agent.plan_mission(
        "Missão com falha para validar prioridade",
        tasks=[MissionTask(task_id="t-unreg", agent_code="loki", action="chaos")],
        project_id="pantheon-io",
        correlation_id="corr-mercurio-02",
    )
    failing_report = await agent.execute_mission(failing_plan)
    assert failing_report.succeeded is False
    assert failing_report.event_published is True
    assert received[-1].topic == "odisseu.mission.completed"
    assert received[-1].priority == "high"
    assert received[-1].payload["failed_tasks"] == 1
