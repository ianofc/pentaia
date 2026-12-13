# 📘 Catálogo Completo dos 26 Agentes — Pantheon IO

> Referência prática de desenvolvimento baseada no código real (`agents_skeleton.py` · `pantheon_agents/__init__.py` · `pantheon_bootstrap.py`).

---

## 1. Visão Geral (26 Agentes · 0 Redundância)

| # | Agente | Camada | Arquétipo / Órgão | Módulo Principal | Tópico Mercúrio Principal |
| :-: | :--- | :--- | :--- | :--- | :--- |
| 1 | **ZIOS** | Runtime (`:8002`) | Córtex Pré-Frontal / Companheiro AoE | `zios/main.py` | `zios.decision.*` |
| 2 | **TAS** | Runtime (`:8001`) | Sistema Límbico (Thalamus/SARA/Accubens) | `tas/app/main.py` | `tas.accubens.prioritized` |
| 3 | **IRIS** | Runtime (`:8003`) | Olhos / Percepção & Webhooks | `iris/main.py` | `iris.*` |
| 4 | **MERCÚRIO** | Runtime (`:8004`) | Sistema Circulatório / EventBus | `mercurio/bus.py` | *(barramento central)* |
| 5 | **HEIMDALL** | Runtime (Lib/MW) | Sistema Imunológico / Zero-Trust | `heimdall/sanitizer.py` | *(gate obrigatório)* |
| 6 | **ATENA** | Transversal | Sistema de Reflexos / QA | `tests/` + `penta-spec qa` | — |
| 7 | **MNEMOS** | Transversal | Hipocampo / Memória & Vetores | `zios/db/vectors/store.py` | — |
| 8 | **CHRONOS** | Transversal | Relógio Biológico / Tracing & FinOps | `zios/core/finops.py` | `chronos.finops.*` |
| 9 | **CLIO** | Transversal | Escrita & Documentação Moderna | `penta-spec-cli/clio_docs.py` | — |
| 10 | **ATLAS** | Órgão Anatômico | Esqueleto / Infra & Self-Healing | `pantheon_agents/atlas.py` | `atlas.infra.healed`, `atlas.infra.escalation` |
| 11 | **TÊMIS** | Órgão Anatômico | Bússola Moral & Autonomia | `pantheon_agents/temis.py` | `temis.decision.approved` |
| 12 | **ORFEU** | Órgão Anatômico | Ouvidos & Voz (WAV/STT/TTS) | `pantheon_agents/orfeu.py` | `orfeu.audio.*` |
| 13 | **DEMÉTER** | Órgão Anatômico | Sistema Digestivo / ETL | `pantheon_agents/demeter.py` | `demeter.data.digested` |
| 14 | **HIPNOS** | Órgão Anatômico | Sono & Consolidação Noturna | `pantheon_agents/hipnos.py` | `hipnos.sleep.completed` |
| 15 | **PERSEU** | Órgão Anatômico | Pés / Workflows Zero-Trust | `pantheon_agents/perseu.py` | `perseu.action.completed`, `perseu.action.blocked` |
| 16 | **ARGOS** | Órgão Anatômico | Pele & Sensores Táteis | `pantheon_agents/argos.py` | `argos.sensor.reflex` |
| 17 | **THOR** | Vingadores | Tempestade Paralela (Fan-Out) | `pantheon_agents/thor.py` | `thor.storm.completed` |
| 18 | **PROMETEU** | Vingadores | Oráculo What-If & FinOps | `pantheon_agents/prometeu.py` | `prometeu.foresight.evaluated` |
| 19 | **LOKI** | Vingadores | Chaos Engineering & Red-Team | `pantheon_agents/loki.py` | `loki.chaos.completed` |
| 20 | **ODISSEU** | Vingadores | Estrategista Tático & DAG | `pantheon_agents/odisseu.py` | `odisseu.mission.planned`, `odisseu.mission.completed` |
| 21 | **ARIADNE** | Vingadores | Linhagem Causal & Grafos | `pantheon_agents/ariadne.py` | `ariadne.lineage.traced` |
| 22 | **APOLO** | Multiverso | Visão Espectral & Mídia | `pantheon_agents/apolo.py` | `apolo.media.inspected` |
| 23 | **PROTEU** | Multiverso | Adaptador Polimórfico de Schemas | `pantheon_agents/proteu.py` | `proteu.contract.adapted` |
| 24 | **DELFOS** | Multiverso | Oráculo Federado de Conhecimento | `pantheon_agents/delfos.py` | `delfos.oracle.answered` |
| 25 | **FÊNIX** | Multiverso | Disaster Recovery & Snapshots | `pantheon_agents/fenix.py` | `fenix.snapshot.created`, `fenix.recovery.completed` |
| 26 | **HEFESTO** | Build-Time (`:8787`) | Mãos / Forja CLI (`penta-spec-cli`) | `penta-spec-cli/spec_scanner.py` | — |

---

## 2. Bootstrap Unificado em 4 Linhas (`PantheonMeshRuntime`)

```python
import asyncio
from pantheon_bootstrap import PantheonMeshRuntime

async def main() -> None:
    runtime = PantheonMeshRuntime(data_dir="./sandbox/demo_runtime")
    res = await runtime.ingest_signal(
        "whatsapp",
        {"summary": "Alerta operacional no cluster Hemera"},
        project_id="hemera-os",
    )
    print(res["accepted"], len(res["decisions"]), runtime.status()["multiverse_agents"].keys())

asyncio.run(main())
```

---

## 3. Os 5 Pilares de Runtime & 4 Transversais

- **ZIOS** (`zios/main.py`, `zios/core/{brain,zios,coding,event_consumer,self_evolution}.py`): companheiro conversacional progressivo, consumidor de eventos priorizados do TAS e coordenador do `EvolutionMesh`.
- **TAS** (`tas/app/main.py`, `tas/app/engines/{thalamus,sara,accubens}/`, `tas/app/services/event_triage.py`): filtragem de estímulos, embeddings lazy offline (`SARA_LOAD_LOCAL_MODEL=false`) e priorização de impacto.
- **IRIS** (`iris/main.py`, `iris/collectors/webhooks.py`, `iris/workers/scheduler.py`): ingestão externa (Trends, RSS, G1, HN, Reddit) e webhooks assinados com HMAC-SHA256 (`IRIS_WEBHOOK_SECRET`).
- **MERCÚRIO** (`mercurio/main.py`, `mercurio/bus.py`, `mercurio/redis_bus.py`, `mercurio/core/broadcaster.py`): agregador HTTP com circuit breaker, barramento Pub/Sub com wildcards (`*` e `#`), `dead_letters` e Broadcaster anti-SSRF.
- **HEIMDALL** (`heimdall/{middleware,sanitizer,auth,rbac,rate_limit,distributed,integration}.py`): anexo em 1 linha (`attach_heimdall(app, service_name=...)`), redação automática de PII/LGPD (CPF, e-mail, telefone, chaves/segredos) e bloqueio de SQLi/NoSQLi/path traversal.
- **ATENA** (`pytest`, `tests/test_contract_matrix.py`, `penta-spec qa`): validação determinística offline (`203` testes verdes).
- **MNEMOS** (`zios/core/memory.py`, `zios/db/vectors/store.py`): SQLite episódico + consolidação vetorial por cosseno com isolamento por tenant.
- **CHRONOS** (`heimdall/middleware.py`, `zios/core/finops.py`, `penta-spec doctor`): tracing distribuído (`X-Correlation-ID`, `X-Process-Time-Ms`) e ledger FinOps de tokens/USD por projeto.
- **CLIO** (`penta-spec-cli/clio_docs.py`, `POST /api/cli/docs`): inspeção integral de repositórios e geração de documentação Markdown moderna.

---

## 4. Os 7 Órgãos Anatômicos (`pantheon_agents/`)

Todos podem ser importados diretamente do pacote raiz `from pantheon_agents import ...`:

### ATLAS — Esqueleto & Infraestrutura
- **Classe / Protocolo:** `AtlasInfraAgent` / `AtlasAgentProtocol` (`pantheon_agents/atlas.py`)
- **Principais métodos:** `register_node(spec)`, `probe_all()`, `self_heal(name, bus=...)`, `build_sandbox_isolation_plan(service_name, ...)`, `topology_snapshot()`.
- **Garantias:** health-probes assíncronos concorrentes, circuit breaker, cooldown + orçamento de reinícios e planos Docker/Podman endurecidos (`cap-drop ALL`, `read-only`, `seccomp`).

### TÊMIS — Bússola Moral & Autonomia Progressiva
- **Classe / Protocolo:** `TemisGovernanceAgent` / `TemisAgentProtocol` (`pantheon_agents/temis.py`)
- **Principais métodos:** `submit_decision(...)`, `review_decision(decision_id, approved=..., feedback=...)`, `explain_decision(decision_id)`, `list_pending()`, `get_profile(user_id)`.
- **Garantias:** persistência SQLite, consentimento LGPD explícito, transições atômicas de revisão humana e explicabilidade completa.

### ORFEU — Ouvidos & Voz (Áudio / STT / TTS)
- **Classe / Protocolo:** `OrfeuAudioAgent` / `OrfeuAgentProtocol` (`pantheon_agents/orfeu.py`)
- **Principais métodos:** `inspect_wav(audio_bytes)`, `listen(audio_bytes, ...)`, `speak(text, ...)`, `register_stt_backend(fn)`, `register_tts_backend(fn)`.
- **Garantias:** parser WAV PCM offline (8/16/24/32-bit, RMS/VAD), serialização base64 em `SpeechSynthesisResult` e sanitização Heimdall de transcrições e falas.

### DEMÉTER — Sistema Digestivo (ETL & Chunking)
- **Classe / Protocolo:** `DemeterDigestAgent` / `DemeterAgentProtocol` (`pantheon_agents/demeter.py`)
- **Principais métodos:** `ingest_file(path, allowed_root, ...)`, `digest(raw_content, fmt=..., memory=..., vector_store=..., bus=...)`, `digest_file(...)`.
- **Garantias:** suporte nativo a `text`, `markdown`, `csv`, `json`, `jsonl`; anti path-traversal; redação PII; chunking com overlap e deduplicação SHA-256.

### HIPNOS — Sono & Consolidação Noturna
- **Classe / Protocolo:** `HipnosSleepAgent` / `HipnosAgentProtocol` (`pantheon_agents/hipnos.py`)
- **Principais métodos:** `detect_memory_redundancy(records)`, `run_sleep_cycle(user_id=..., memory=..., vector_store=..., finops=..., bus=...)`, `recent_cycles()`.
- **Garantias:** poda de duplicatas/ruído antes da vetorização, consolidação MNEMOS isolada por tenant e resumo FinOps.

### PERSEU — Pés / Sandálias Aladas (Ação Externa)
- **Classe / Protocolo:** `PerseuActionAgent` / `PerseuAgentProtocol` (`pantheon_agents/perseu.py`)
- **Principais métodos:** `validate_url(url)`, `register_handler(name, fn)`, `execute_step(step, dry_run=...)`, `execute_workflow(steps, ...)`, `recent_executions()`.
- **Garantias:** allowlist estrita de hosts, bloqueio SSRF (IPs privados, metadata cloud, IPv4-mapped IPv6, `localhost`), anti-header-injection, `dry_run` e lock idempotente concorrente.

### ARGOS — Pele & Sensores Táteis
- **Classe / Protocolo:** `ArgosSensorAgent` / `ArgosAgentProtocol` (`pantheon_agents/argos.py`)
- **Principais métodos:** `read_local_environment(path=".")`, `sense(reading, ...)`, `attach_latency_probe(service_name, latency_ms)`, `health_snapshot()`.
- **Garantias:** leitura ambiental 100% offline (stdlib, sem exigir `psutil`) e disparo de reflexos (`calm → warm → pain → critical_reflex`) para ATLAS e HIPNOS.

---

## 5. Os 5 Vingadores (`pantheon_agents/`)

### THOR — Tempestade Paralela (Fan-Out / Fan-In)
- **Classe / Protocolo:** `ThorStormOrchestrator` / `ThorAgentProtocol` (`pantheon_agents/thor.py`)
- **Principais métodos:** `strike(tasks, worker_fn=..., max_concurrency=5, global_timeout_s=..., fail_fast=False, bus=...)`, `register_worker(name, fn)`, `compute_backoff_delay(attempt)`, `recent_storms()`.
- **Exemplo:**
```python
from pantheon_agents import StormTask, ThorStormOrchestrator

thor = ThorStormOrchestrator()
report = await thor.strike(
    [StormTask(task_id="t1", name="enrich", payload={"item": "hemera"}, priority=10)],
    worker_fn=lambda task: {"ok": True, "id": task.task_id},
    max_concurrency=4,
    fail_fast=True,
)
```

### PROMETEU — Oráculo *What-If* & Simulação FinOps
- **Classe / Protocolo:** `PrometeuForesightAgent` / `PrometeuAgentProtocol` (`pantheon_agents/prometeu.py`)
- **Principais métodos:** `simulate(goal, options, budget_usd=..., latency_slo_ms=..., risk_aversion=0.5, bus=...)`, `recent_simulations()`.
- **Garantias:** projeta 4 cenários (`optimistic`, `nominal`, `stress`, `degraded`), usa tabela FinOps real do CHRONOS e alerta estouros de orçamento/SLO.

### LOKI — Chaos Engineering & Red-Team Zero-Trust
- **Classe / Protocolo:** `LokiChaosAgent` / `LokiAgentProtocol` (`pantheon_agents/loki.py`)
- **Principais métodos:** `run_red_team_drill(sanitizer=..., bus=..., perseu=..., atlas=..., probe_live_bus=False)`, `inject_fault(fn, fail_rate=0.0, latency_ms=0.0, seed=42)`, `recent_drills()`.
- **Garantias:** `safe_mode=True` por padrão usando instâncias sombra (*shadow probing*) — **zero poluição** na fila `dead_letters` real e **zero alertas falsos** em produção.

### ODISSEU — Estrategista Tático & Orquestrador DAG
- **Classe / Protocolo:** `OdisseuStrategistAgent` / `OdisseuAgentProtocol` (`pantheon_agents/odisseu.py`)
- **Principais métodos:** `assemble_squad(objective)`, `plan_mission(objective, tasks=None, bus=...)`, `execute_mission(plan, dry_run=False, stop_on_failure=True, bus=...)`, `register_agent_executor(code, fn)`.
- **Garantias:** ordenação topológica via algoritmo de Kahn (estágios paralelizáveis), rejeição de ciclos (`CyclicDependencyError`), garantia de `heimdall` na posição 0 em missões críticas e sanitização recursiva de saídas.

### ARIADNE — Linhagem Causal & Grafos
- **Classe / Protocolo:** `AriadneLineageAgent` / `AriadneAgentProtocol` (`pantheon_agents/ariadne.py`)
- **Principais métodos:** `trace_correlation(correlation_id, bus=..., publish_report=False)`, `analyze_dependency_graph(edges)`, `recent_traces()`.
- **Garantias:** reconstrução completa de saltos e dead-letters sem auto-loop, detecção exata de ciclos via Tarjan + BFS, desambiguação de nós PII por hash curto e geração de Mermaid sanitizado (sem diretivas `%%` ou `<script>`).

---

## 6. Os 4 Agentes do Multiverso (`pantheon_agents/`)

### APOLO — Visão Espectral & Inspeção de Mídia
- **Classe / Protocolo:** `ApoloVisionAgent` / `ApoloAgentProtocol` (`pantheon_agents/apolo.py`)
- **Principais métodos:** `inspect_bytes(data, filename=..., run_ocr=False, bus=...)`, `inspect_file(path, allowed_root=..., bus=...)`, `register_ocr_backend(fn)`, `register_vlm_backend(fn)`, `recent_inspections()`.
- **Garantias:** parsers binários offline (PNG, JPEG, GIF, BMP, WebP, SVG), blindagem anti-XSS/XXE/SMIL/`<?xml-stylesheet?>`/ReDoS em SVG, detecção anti-polyglot (PNG+SVG), leitura limitada anti-OOM e sanitização Heimdall de OCR/VLM.

### PROTEU — Adaptador Polimórfico de Schemas
- **Classe / Protocolo:** `ProteuAdapterAgent` / `ProteuAgentProtocol` (`pantheon_agents/proteu.py`)
- **Principais métodos:** `adapt(payload, source_format=..., target_format="pantheon_event", bus=...)`, `register_adapter(spec)`, `list_adapters()`, `recent_adaptations()`.
- **Contratos nativos bidirecionais (`10` adaptadores):** `hemera_student_event`, `lyv_social_post`, `whatsapp_webhook`, `github_push_webhook` e `rpg_turn_action` `↔ pantheon_event`.
- **Garantias:** dot-paths seguros (sem `eval`, sem `__proto__`/`constructor`, sem colisão de prefixo), proteção anti-ciclo/profundidade/DAG explosion e duplo gate Heimdall (pré e pós-transformação, incluindo inspeção de `bytes` e `set`).

### DELFOS — Oráculo Federado de Conhecimento
- **Classe / Protocolo:** `DelfosOracleAgent` / `DelfosAgentProtocol` (`pantheon_agents/delfos.py`)
- **Principais métodos:** `register_markdown_root(root, project_id=...)`, `register_knowledge_source(name, fn)`, `ask(query, project_id=..., top_k=5, bus=...)`, `recent_queries()`.
- **Garantias:** isolamento estrito por `project_id` em Markdown/ADR, `SemanticMemoryStore` (MNEMOS) e fontes customizadas sync/async; ranking lexical PT-BR com normalização de acentos; bloqueio de SQLi/NoSQLi/`\x00` (`DelfosSecurityError`); redação de PII até em `source_ref`.

### FÊNIX — Disaster Recovery & Renascimento Atômico
- **Classe / Protocolo:** `FenixRecoveryAgent` / `FenixAgentProtocol` (`pantheon_agents/fenix.py`)
- **Principais métodos:** `create_snapshot(source_paths, label=..., project_id=..., bus=...)`, `verify_snapshot(snapshot_id)`, `restore_snapshot(snapshot_id, target_root, dry_run=False, create_safety_backup=True, bus=...)`, `list_snapshots()`, `recent_recoveries()`.
- **Garantias:** backup consistente de SQLite WAL via `sqlite3.Connection.backup()`, identificação por magic header, `PRAGMA integrity_check` read-only imutável, detecção de arquivos extras/adulterados, bloqueio de sobrescrita do `vault_dir` e restauração atômica via staging + `os.replace` com rollback automático em falha parcial.

---

## 7. O 26º Agente — HEFESTO (`penta-spec-cli`)

- **Localização:** `C:\Users\Ian Santos\Desktop\VSCODE\penta-spec-cli` (comandos `penta-spec` / `pantheon-spec`, painel web `:8787`).
- **Subcomandos reais:** `stack`, `scan` (IRIS), `plan` (ZIOS), `build`, `run` (loop fechado com auto-fix), `qa` (ATENA), `audit` (Heimdall v2), `rollback`, `memory` (MNEMOS), `doctor` (CHRONOS), `docs` (CLIO) e `serve`.
