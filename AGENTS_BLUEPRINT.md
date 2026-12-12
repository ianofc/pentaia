# AGENTS_BLUEPRINT — Esqueleto Completo de Agentes e Funções (**Pantheon IO**)

> **De PentaIA (5) para Pantheon IO (8 Agentes + Build-Time CLI):**  
> O núcleo nasceu com **5 Pilares de Runtime** (**Heimdall**, **IRIS**, **Mercúrio**, **TAS**, **ZIOS**), mas a operação real de múltiplos produtos (**Hemera OS**, **Lyv**, **RPG Histórico**, **IO Hub** e projetos da **IO Santos Group**) fez emergir **3 Agentes Transversais** (**ATENA**, **MNEMOS**, **CHRONOS**) mais a **Malha de Auto-Evolução Segura (`EvolutionMesh`)** e os **Operadores de Build-Time** no `penta-spec-cli` / `pantheon-spec` — consolidando o nome oficial **Pantheon IO**.
>
> Este documento e seu espelho executável [`agents_skeleton.py`](agents_skeleton.py) definem o **esqueleto oficial de cada agente e de cada função**, separando o que já está **`[IMPLEMENTADO]`** no código real do que está **`[PENDENTE / NÃO IMPLEMENTADO]`**.

---

## 1. Mapa Geral das 3 Camadas (8 Agentes + Fábrica Build-Time)

```mermaid
flowchart TB
    subgraph RT["Camada 1 — 5 Pilares de Runtime (pentaia)"]
        IRIS["1. IRIS (:8003)<br/>Percepção & Coleta"]
        HEIMDALL["2. HEIMDALL (Middleware/Lib)<br/>Zero-Trust, PII & CRUD"]
        MERCURIO["3. MERCÚRIO (:8004 + bus.py)<br/>Hub & Barramento Pub/Sub"]
        TAS["4. TAS (:8001)<br/>Thalamus · SARA · Accubens"]
        ZIOS["5. ZIOS (:8002)<br/>Cognição, Proatividade & Orquestração"]

        IRIS --> HEIMDALL --> MERCURIO --> TAS --> ZIOS
        ZIOS -.-> MERCURIO
    end

    subgraph CC["Camada 2 — 3 Agentes Transversais (Qualidade, Memória & Tempo)"]
        ATENA["6. ATENA<br/>QA, Contratos & Testes"]
        MNEMOS["7. MNEMOS<br/>Memória Persistente & ADRs"]
        CHRONOS["8. CHRONOS<br/>Tracing, Latência, Doctor & FinOps"]
    end

    subgraph BT["Camada 3 — Build-Time & Governança (penta-spec-cli v2.0.0 + io_hub :8888)"]
        CLI["9. BUILD-TIME CLI<br/>Stack Selector · Construtor · Rollback"]
    end

    ZIOS -- "ZiosSelfCoder (auditoria obrigatória)" --> CLI
    ATENA -. "Valida contratos (*/tests/)" .-> RT
    MNEMOS -. "Persiste SQLite + .penta_memory/" .-> ZIOS
    CHRONOS -. "X-Correlation-ID + X-Process-Time-Ms" .-> HEIMDALL
```

---

## 2. Esqueleto Detalhado por Agente e Função

### 1. IRIS — Percepção, Coleta e Descoberta (`Runtime · :8003`)
**Papel:** Olhos do ecossistema — coleta sinais externos (tendências, RSS, APIs, scraping) e internos (eventos de repositório, logs, webhooks).

| Função / Método | Status | Arquivo Real | Assinatura / Responsabilidade |
| :--- | :--- | :--- | :--- |
| `health_check()` | `[IMPLEMENTADO]` | [`iris/main.py`](iris/main.py) | `GET /` — status do nó IRIS e headers CHRONOS |
| `perform_full_spectrum_scan()` | `[IMPLEMENTADO]` | [`iris/main.py`](iris/main.py) | `GET /scan/full` — dispara varredura SATTR completa |
| `SATTR.perform_scan()` | `[IMPLEMENTADO]` | [`iris/core/sattr_logic.py`](iris/core/sattr_logic.py) | Agrega Google Trends, RSS, HN, Reddit + ressonância `google-genai` |
| `IRIS_Physics.calculate_momentum()` | `[IMPLEMENTADO]` | [`iris/core/sattr_logic.py`](iris/core/sattr_logic.py) | Calcula momento/velocidade com decaimento temporal real |
| `TrendsCollector.get_realtime_trends()` / `get_daily_trends()` | `[IMPLEMENTADO]` | [`iris/collectors/google_trends.py`](iris/collectors/google_trends.py) | Coleta tendências Google Trends |
| `NewsCollector.get_latest_news()` | `[IMPLEMENTADO]` | [`iris/collectors/news_api.py`](iris/collectors/news_api.py) | Coleta notícias via feeds/APIs |
| `IrisEye.scrape_headlines()` | `[IMPLEMENTADO]` | [`iris/collectors/selenium_bot.py`](iris/collectors/selenium_bot.py) | Scraping de manchetes via Selenium |
| `ingest_webhook_signal(source, payload)` | `[IMPLEMENTADO]` | [`iris/collectors/webhooks.py`](iris/collectors/webhooks.py) | Valida assinatura HMAC-SHA256, recebe webhooks (WhatsApp, GitHub, alertas) e publica `PentaEvent` no `mercurio/bus.py` |
| `schedule_periodic_scan(interval_s)` | `[IMPLEMENTADO]` | [`iris/workers/scheduler.py`](iris/workers/scheduler.py) | Coleta assíncrona recorrente em background com isolamento de falhas |

---

### 2. HEIMDALL — Guardião Zero-Trust, PII/LGPD e CRUD (`Runtime · Biblioteca/Middleware`)
**Papel:** Camada de defesa, autenticação, rate limit, sanitização LGPD/segredos e guarda CRUD embarcada em todos os nós.

| Função / Método | Status | Arquivo Real | Assinatura / Responsabilidade |
| :--- | :--- | :--- | :--- |
| `attach_heimdall(app, service_name)` | `[IMPLEMENTADO]` | [`heimdall/integration.py`](heimdall/integration.py) | Anexa middleware Zero-Trust + headers CHRONOS ao app FastAPI |
| `HeimdallMiddleware.dispatch(request, call_next)` | `[IMPLEMENTADO]` | [`heimdall/middleware.py`](heimdall/middleware.py) | Valida IP/CIDR, aplica rate limit, injeta `X-Correlation-ID` e `X-Process-Time-Ms` |
| `PasswordGuard.validate()` / `hash_token()` / `verify_token()` | `[IMPLEMENTADO]` | [`heimdall/auth.py`](heimdall/auth.py) | Política de senhas e hash seguro de tokens |
| `ThreatDetector.evaluate_ip()` | `[IMPLEMENTADO]` | [`heimdall/threats.py`](heimdall/threats.py) | Bloqueio por CIDR e detecção de origem suspeita |
| `SlidingWindowRateLimiter.check()` | `[IMPLEMENTADO]` | [`heimdall/rate_limit.py`](heimdall/rate_limit.py) | Rate limiting por janela deslizante em memória |
| `EndpointGuard.verify()` | `[IMPLEMENTADO]` | [`heimdall/integrity.py`](heimdall/integrity.py) | Integridade e políticas por rota |
| `AuditLogger.log()` / `recent()` + `redact()` | `[IMPLEMENTADO]` | [`heimdall/audit.py`](heimdall/audit.py), [`heimdall/sanitization.py`](heimdall/sanitization.py) | Trilha de auditoria com redação automática de campos sensíveis |
| `HeimdallSanitizer.sanitize_text()` / `sanitize_payload()` | `[IMPLEMENTADO]` | [`heimdall/sanitizer.py`](heimdall/sanitizer.py) | Redação LGPD/PII (CPF, CNPJ, e-mail, telefone BR, cartão Luhn) + JWT/Bearer/API keys |
| `HeimdallSanitizer.validate_crud_operation()` | `[IMPLEMENTADO]` | [`heimdall/sanitizer.py`](heimdall/sanitizer.py) | RBAC, bloqueio de SQLi, NoSQLi, path traversal e `DELETE` destrutivo sem filtro |
| `DistributedRateLimiter` / `RedisAuditSink` | `[IMPLEMENTADO]` | [`heimdall/distributed.py`](heimdall/distributed.py) | Rate limit e trilha de auditoria redigida em Redis com fallback local seguro |
| `verify_jwt_rbac(token, required_scope)` | `[IMPLEMENTADO]` | [`heimdall/rbac.py`](heimdall/rbac.py) | Emissão/validação JWT HS256 em tempo constante + isolamento de tenant e escopos RBAC |

---

### 3. MERCÚRIO — Mensageiro, Hub Agregador e Barramento de Eventos (`Runtime · :8004`)
**Papel:** Sistema circulatório — agrega bundles entre pilares com resiliência e transporta eventos assíncronos Pub/Sub.

| Função / Método | Status | Arquivo Real | Assinatura / Responsabilidade |
| :--- | :--- | :--- | :--- |
| `health()` | `[IMPLEMENTADO]` | [`mercurio/main.py`](mercurio/main.py) | `GET /` — healthcheck do gateway Mercúrio |
| `get_integrated_bundle()` | `[IMPLEMENTADO]` | [`mercurio/main.py`](mercurio/main.py) | `GET /api/v1/mercurio/bundle` — agrega TAS + IRIS + Heimdall via `httpx.AsyncClient`, cache TTL e circuit breaker |
| `MercurioEventBus.subscribe()` / `unsubscribe()` | `[IMPLEMENTADO]` | [`mercurio/bus.py`](mercurio/bus.py) | Assinatura Pub/Sub com wildcards AMQP (`*` e `#`) |
| `MercurioEventBus.publish(event: PentaEvent)` | `[IMPLEMENTADO]` | [`mercurio/bus.py`](mercurio/bus.py) | Gate Heimdall obrigatório + entrega assíncrona + `dead_letters` + `history` |
| `get_event_json_schema()` | `[IMPLEMENTADO]` | [`mercurio/bus.py`](mercurio/bus.py) | Exporta JSON Schema Draft 2020-12 de `PentaEvent` |
| `IrisBridge.get_trends()` | `[IMPLEMENTADO]` | [`mercurio/core/bridge.py`](mercurio/core/bridge.py) | Ponte HTTP auxiliar com `IRIS_URL` |
| `Broadcaster.distribute(data)` | `[IMPLEMENTADO]` *(stub local)* | [`mercurio/core/broadcaster.py`](mercurio/core/broadcaster.py) | Distribuição de alertas — conectores reais WhatsApp/E-mail/Push: `[PENDENTE / NÃO IMPLEMENTADO]` |
| `RedisEventBusAdapter` | `[IMPLEMENTADO]` | [`mercurio/redis_bus.py`](mercurio/redis_bus.py) | Transporte distribuído via Redis Pub/Sub com gate Heimdall prévio, anti-loop e fallback em memória |
| `POST /api/v1/mercurio/events` & `GET /events` & `/schema` | `[IMPLEMENTADO]` | [`mercurio/main.py`](mercurio/main.py) | Endpoints HTTP protegidos pelo Heimdall para publicar, listar histórico/dead_letters e consultar JSON Schema no `MercurioEventBus` |

---

### 4. TAS — Triagem (Thalamus), Atenção/RAG (SARA) e Priorização (Accubens) (`Runtime · :8001`)
**Papel:** Filtro de estímulos, alinhamento semântico/vetorial e ranqueamento de impacto/engajamento com orçamento de latência.

| Função / Método | Status | Arquivo Real | Assinatura / Responsabilidade |
| :--- | :--- | :--- | :--- |
| `ThalamusFilter.apply()` | `[IMPLEMENTADO]` | [`tas/app/engines/thalamus/filters.py`](tas/app/engines/thalamus/filters.py) | Filtra e roteia candidatos por contexto e segurança |
| `SaraEncoder.encode()` | `[IMPLEMENTADO]` | [`tas/app/engines/sara/encoders.py`](tas/app/engines/sara/encoders.py) | Gera embeddings com carregamento lazy (`SARA_LOAD_LOCAL_MODEL`) e fallback determinístico offline |
| `SaraEngine.align()` | `[IMPLEMENTADO]` | [`tas/app/engines/sara/vector_search.py`](tas/app/engines/sara/vector_search.py) | Alinhamento vetorial e foco atencional |
| `AccumbensRanker.rank()` + `DopamineWeights` | `[IMPLEMENTADO]` | [`tas/app/engines/accumbens/ranker.py`](tas/app/engines/accumbens/ranker.py), [`scoring_math.py`](tas/app/engines/accumbens/scoring_math.py) | Pontuação e priorização por impacto/recompensa |
| `RecommendationService.get_feed_with_meta()` / `get_trends()` | `[IMPLEMENTADO]` | [`tas/app/services/recommendation_service.py`](tas/app/services/recommendation_service.py) | Orquestra Thalamus → SARA → Accumbens com degradação controlada por timeout |
| Endpoints REST `/api/v1/recommend/*`, `/events`, `/search`, `/user` | `[IMPLEMENTADO]` | [`tas/app/api/v1/endpoints/`](tas/app/api/v1/endpoints/recommend.py) | Ingestão de eventos, busca semântica e feed personalizado |
| `triage_penta_event(event: PentaEvent)` / `TasEventTriageService` | `[IMPLEMENTADO]` | [`tas/app/services/event_triage.py`](tas/app/services/event_triage.py) | Consome `iris.#` do `MercurioEventBus` (Thalamus → SARA → Accubens) e publica `tas.accubens.prioritized` para o ZIOS |

---

### 5. ZIOS — Núcleo Cognitivo, Proatividade e Auto-Evolução (`Runtime · :8002`)
**Papel:** Cérebro central — raciocínio com `google-genai`, intervenção proativa, identidade adaptativa e proposição de auto-evoluções auditadas.

| Função / Método | Status | Arquivo Real | Assinatura / Responsabilidade |
| :--- | :--- | :--- | :--- |
| `chat_ask()` / `get_chat_history()` / `clear_chat_history()` | `[IMPLEMENTADO]` | [`zios/main.py`](zios/main.py) | Endpoints `/v1/chat/ask` e `/v1/chat/history/{user_id}` |
| `heimdall_check()` / `zios_status()` | `[IMPLEMENTADO]` | [`zios/main.py`](zios/main.py) | `/v1/proactive/heimdall/check` e `/api/v1/zios/status` |
| `ZiosBrain.think()` | `[IMPLEMENTADO]` | [`zios/core/brain.py`](zios/core/brain.py) | Inferência cognitiva usando SDK oficial `google-genai` |
| `ZiosOrchestrator.process()` | `[IMPLEMENTADO]` | [`zios/core/zios.py`](zios/core/zios.py) | Coordena segurança, memória, ressonância e cérebro |
| `ResonanceEngine.should_intervene()` | `[IMPLEMENTADO]` | [`zios/core/resonance.py`](zios/core/resonance.py) | Decide quando agir proativamente |
| `evaluate_safety()` | `[IMPLEMENTADO]` | [`zios/core/safety.py`](zios/core/safety.py) | Guardrails contra prompt injection e comandos destrutivos |
| `ZiosSelfCoder.propose_evolution()` / `audit_script()` / `run_tool()` | `[IMPLEMENTADO]` | [`zios/core/coding.py`](zios/core/coding.py) | Ponte obrigatória com `penta-spec-cli` (Heimdall v2) + AST sandbox + timeout |
| `get_user_priors()` / `get_liquid_prompt()` | `[IMPLEMENTADO]` | [`zios/identity/priors.py`](zios/identity/priors.py) | Identidade e contexto adaptativo por usuário |
| `analyze_task()` / `life_cycle()` | `[IMPLEMENTADO]` | [`zios/routers/v1/analyst.py`](zios/routers/v1/analyst.py), [`zios/workers/heart_beat.py`](zios/workers/heart_beat.py) | Análise de tarefas e heartbeat proativo |
| `handle_prioritized_event(event: PentaEvent)` / `ZiosEventConsumer` | `[IMPLEMENTADO]` | [`zios/core/event_consumer.py`](zios/core/event_consumer.py) | Consome `tas.accubens.prioritized` do `MercurioEventBus` (`evaluate_safety` + MNEMOS + `ResonanceEngine`) e dispara `zios.decision.created` |
| `EvolutionMesh` / `AutonomousAgentLoop` | `[IMPLEMENTADO]` | [`zios/core/self_evolution.py`](zios/core/self_evolution.py) | Malha universal que habilita TODOS os 8 agentes/microsserviços a aprender continuamente (MNEMOS + vetores) e se auto-implementar com auditoria obrigatória `penta-spec-cli` (Heimdall v2) + verificação ATENA + rollback automático |

---

### 6. ATENA — QA, Cobertura e Validação de Contratos (`Transversal · Runtime + Build-Time`)
**Papel:** Garante que nenhum contrato entre pilares quebre e que toda funcionalidade tenha testes determinísticos offline.

| Função / Método | Status | Arquivo Real | Assinatura / Responsabilidade |
| :--- | :--- | :--- | :--- |
| Suítes determinísticas dos 5 pilares (`32` testes) | `[IMPLEMENTADO]` | `heimdall/tests/`, `iris/tests/`, `mercurio/tests/`, `tas/tests/`, `zios/tests/` | Validação offline via `python -m pytest -v` (`pyproject.toml`) |
| `penta-spec qa --offline` / `--generate` | `[IMPLEMENTADO]` | `C:\Users\Ian Santos\Desktop\VSCODE\penta-spec-cli\spec_scanner.py` | Análise de lacunas de cobertura e geração de testes via CLI |
| `run_contract_matrix()` | `[IMPLEMENTADO]` | [`tests/test_contract_matrix.py`](tests/test_contract_matrix.py) | Matriz automatizada E2E dos 8 agentes + `EvolutionMesh` rodando 100% offline em CI |

---

### 7. MNEMOS — Memória Persistente, ADRs e Lições Aprendidas (`Transversal · Runtime + Build-Time`)
**Papel:** Evita amnésia entre sessões, persiste histórico de conversas em runtime e ADRs/lições de auditoria em build-time.

| Função / Método | Status | Arquivo Real | Assinatura / Responsabilidade |
| :--- | :--- | :--- | :--- |
| `ZiosMemory.persist()` / `recall()` / `list_recent()` / `clear()` | `[IMPLEMENTADO]` | [`zios/core/memory.py`](zios/core/memory.py) | Persistência SQLite local com busca lexical segura |
| `penta-spec memory add/show` | `[IMPLEMENTADO]` | `C:\Users\Ian Santos\Desktop\VSCODE\penta-spec-cli\spec_scanner.py` | Armazena ADRs, constraints e lições do Heimdall em `.penta_memory/memory.json` |
| `consolidate_semantic_memory(user_id)` | `[IMPLEMENTADO]` | [`zios/db/vectors/store.py`](zios/db/vectors/store.py) | Consolidação vetorial de longo prazo em SQLite + busca por similaridade de cosseno |

---

### 8. CHRONOS — Observabilidade, Tracing, Doctor e FinOps (`Transversal · Runtime + Build-Time`)
**Papel:** Mede o tempo, rastreia requisições ponta a ponta, avalia a saúde estrutural do ecossistema e controla custos de LLM.

| Função / Método | Status | Arquivo Real | Assinatura / Responsabilidade |
| :--- | :--- | :--- | :--- |
| `HeimdallMiddleware._attach_chronos_headers()` | `[IMPLEMENTADO]` | [`heimdall/middleware.py`](heimdall/middleware.py) | Propaga/gera `X-Correlation-ID` e mede `X-Process-Time-Ms` em todas as rotas HTTP |
| `PentaEvent.correlation_id` & `child_event()` | `[IMPLEMENTADO]` | [`mercurio/bus.py`](mercurio/bus.py) | Preserva rastreabilidade distribuída em toda cadeia Pub/Sub |
| `penta-spec doctor -p .` | `[IMPLEMENTADO]` | `C:\Users\Ian Santos\Desktop\VSCODE\penta-spec-cli\spec_scanner.py` | Score de saúde (`0–100`), detecção de serviços e telemetria `.penta_memory/telemetry.jsonl` |
| `track_llm_finops(model, tokens_in, tokens_out)` | `[IMPLEMENTADO]` | [`zios/core/finops.py`](zios/core/finops.py) | Contabilidade SQLite de tokens/USD, orçamento por tenant e alertas no `MercurioEventBus` |

---

### 9. BUILD-TIME CLI — Fábrica de Engenharia (`penta-spec-cli` v2.0.0)
**Papel:** Motor headless externo (`C:\Users\Ian Santos\Desktop\VSCODE\penta-spec-cli`) operado pelo criador, pelo `io_hub :8888` e auditando evoluções do `ZiosSelfCoder`.

| Subcomando | Status | Responsabilidade |
| :--- | :--- | :--- |
| `penta-spec stack` | `[IMPLEMENTADO]` | Seleciona estritamente 1 stack (Python / Node.js TS / Java) |
| `penta-spec scan` | `[IMPLEMENTADO]` | Gera `PROJECT_SPEC.md` a partir de pasta local ou GitHub |
| `penta-spec plan` | `[IMPLEMENTADO]` | Quebra meta em tarefas atômicas (`MVP_PLAN.md`) com memória MNEMOS |
| `penta-spec build` / `run` | `[IMPLEMENTADO]` | Execução cirúrgica + loop fechado `build → audit → auto-fix` |
| `penta-spec audit` / `rollback` | `[IMPLEMENTADO]` | Auditoria estática Zero-Trust v2 + Light Mode + reversão limpa |

---

## 3. Sugestão de Evolução de Nomenclatura (Opcional)

Como o sistema já superou os 5 módulos originais, você pode manter **"PentaIA"** como marca do **Núcleo de Runtime (os 5 Pilares)** e chamar o conjunto completo com **ATENA, MNEMOS, CHRONOS** e **`penta-spec-cli`** de **PentaIA Core + Tríade de Governança (8 Agentes)** ou **MultiVerso OS / PentaIA Mesh** — preservando compatibilidade total com `pentaia`, `PENTAIA_SPEC.md` e todos os clientes existentes.
