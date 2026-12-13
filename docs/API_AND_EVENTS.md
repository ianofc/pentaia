# 🔌 Referência de APIs HTTP & Barramento de Eventos — Pantheon IO

> Todas as rotas, headers e tópicos abaixo foram extraídos diretamente das aplicações FastAPI reais e do `mercurio/bus.py`.

---

## 1. Headers Padrão (Heimdall + CHRONOS)

Toda resposta HTTP dos 6 serviços protegidos por `attach_heimdall(app, service_name=...)` inclui automaticamente:

| Header | Direção | Descrição |
| :--- | :---: | :--- |
| `X-Correlation-ID` | Req / Res | Identificador distribuído propagado em toda a cadeia assíncrona (gerado automaticamente se ausente). |
| `X-Process-Time-Ms` | Res | Latência medida pelo middleware CHRONOS em milissegundos. |
| `Authorization` | Req | `Bearer <jwt_hs256>` quando `ZIOS_REQUIRE_JWT=true` (roles RBAC: `viewer`, `service`, `admin`). |
| `X-Hub-Signature-256` / assinatura HMAC | Req | Validação de integridade nos webhooks da **IRIS** quando `IRIS_WEBHOOK_SECRET` está configurado. |

---

## 2. Catálogo Completo de Rotas HTTP Reais

### 2.1 Pantheon IO Command Deck (`frontend/server.py` · `:8080`)

| Método | Rota | Descrição |
| :---: | :--- | :--- |
| `GET` | `/` | Interface web **Aurora Glass (Light Mode)** do Command Deck (`26 agentes`). |
| `GET` | `/api/health` | Status de saúde do Command Deck e dos subsistemas. |
| `GET` | `/api/overview` | Resumo completo do `agents_skeleton` (`agents_total=26`, `functions_implemented=104`, `functions_pending=0`), telemetria do `PantheonMeshRuntime` e lista de agentes. |
| `POST` | `/api/signals` | Injeta sinal real no pipeline `IRIS → Heimdall → Mercúrio → TAS → ZIOS → Broadcaster` (redige PII e retorna `403` em SQLi/ameaças). |
| `POST` | `/api/evolution/observe` | Registra experiência/lacuna no `EvolutionMesh` + MNEMOS para qualquer um dos 25 serviços. |
| `POST` | `/api/evolution/implement` | Submete código de auto-implementação à auditoria `penta-spec-cli` + AST + sandbox ATENA. |
| `POST` | `/api/evolution/rollback` | Executa rollback cirúrgico de uma capacidade auto-implementada. |
| `GET` | `/api/evolution/capabilities` | Lista capacidades versionadas promovidas no `EvolutionMesh`. |
| `POST` | `/api/mnemos/consolidate` | Dispara consolidação episódica → vetorial semântica no MNEMOS. |
| `GET` | `/api/mnemos/search` | Busca semântica por cosseno na memória MNEMOS (`?q=...`). |
| `POST` | `/api/finops/record` | Registra consumo de tokens/USD no ledger CHRONOS FinOps. |
| `GET` | `/api/cli/status` | Verifica conectividade/versão da forja Build-Time **HEFESTO** (`penta-spec-cli`). |
| `POST` | `/api/cli/doctor` | Executa diagnóstico **CHRONOS** (`penta-spec doctor`) via API. |
| `POST` | `/api/cli/qa` | Executa análise de qualidade **ATENA** (`penta-spec qa`). |
| `POST` | `/api/cli/stack` | Executa seletor de stack (`Python` vs `Node.js TS` vs `Java`). |
| `GET` | `/api/cli/memory` | Consulta memórias/ADRs persistentes do CLI. |
| `POST` | `/api/cli/docs` | Aciona o agente **CLIO** (`penta-spec docs`) para geração de documentação. |

### 2.2 ZIOS — Núcleo Cognitivo & Governança (`zios/main.py` · `:8002`)

| Método | Rota | Descrição |
| :---: | :--- | :--- |
| `GET` | `/` e `/health` | Identidade do serviço e health check. |
| `POST` | `/v1/chat/ask` | Conversa com o companheiro **ZIOS** (tutorial *Age of Empires* → decisões autônomas transparentes). |
| `GET` | `/v1/chat/history/{user_id}` | Recupera histórico episódico MNEMOS do usuário. |
| `DELETE` | `/v1/chat/history/{user_id}` | Limpa histórico episódico do usuário (conformidade LGPD). |
| `GET` | `/v1/proactive/heimdall/check` | Checagem proativa de postura de segurança junto ao Heimdall. |
| `GET` | `/api/v1/zios/status` | Telemetria de runtime do ZIOS. |
| `GET` | `/api/v1/evolution/mesh` | Status da malha de auto-evolução (`total_services=25`). |
| `POST` | `/api/v1/evolution/observe` | Observação de padrão/lacuna (RBAC: `service`/`admin`). |
| `POST` | `/api/v1/evolution/propose` | Proposta de auto-implementação com auditoria Heimdall + ATENA (retorna `403` se bloqueada). |
| `POST` | `/api/v1/evolution/rollback` | Rollback de capacidade auto-implementada. |
| `POST` | `/api/v1/finops/record` | Registro de custo LLM por projeto/tenant. |
| `GET` | `/api/v1/finops/summary` | Consolidado FinOps por modelo e tenant. |
| `POST` | `/api/v1/mnemos/consolidate` | Consolidação vetorial de memórias episódicas. |
| `GET` | `/api/v1/mnemos/search` | Busca semântica por similaridade de cosseno. |

### 2.3 TAS — Thalamus, SARA & Accubens (`tas/app/main.py` · `:8001`)

| Método | Rota | Descrição |
| :---: | :--- | :--- |
| `GET` | `/` e `/health` | Identidade e health check do motor neural TAS. |
| `POST` | `/api/v1/recommend/` | Ranqueamento e recomendação contextual (Thalamus + SARA + Accubens). |
| `GET` | `/api/v1/recommend/trends` | Recomendações orientadas a tendências detectadas pela IRIS. |
| `GET` | `/api/v1/recommend/friends` | Recomendações sociais/afinidade (ex.: produto Lyv). |
| `GET` | `/api/v1/events/ingest` | Ingestão de sinais de telemetria/comportamento no TAS. |
| `POST` | `/api/v1/user/update_profile` | Atualização de perfil vetorial de interesses do usuário. |
| `POST` | `/api/v1/search/` | Busca híbrida/semântica via motor SARA. |

### 2.4 IRIS — Percepção, Coleta & Webhooks (`iris/main.py` · `:8003`)

| Método | Rota | Descrição |
| :---: | :--- | :--- |
| `GET` | `/` | Identidade e status do scanner IRIS. |
| `GET` | `/scan/full` | Varredura completa multi-fonte (Google Trends, RSS, HN, Reddit, notícias). |
| `POST` | `/api/v1/iris/webhooks/{source}` | Receptor de webhooks com validação HMAC-SHA256 e publicação imediata no `MercurioEventBus`. |
| `GET` | `/api/v1/iris/scheduler/status` | Estado atual do scheduler assíncrono de coleta periódica. |
| `POST` | `/api/v1/iris/scheduler/trigger` | Disparo manual imediato de um ciclo do scheduler. |

### 2.5 Mercúrio — Barramento & Hub Agregador (`mercurio/main.py` · `:8004`)

| Método | Rota | Descrição |
| :---: | :--- | :--- |
| `GET` | `/` | Identidade do serviço Mercúrio. |
| `GET` | `/api/v1/mercurio/bundle` | Agregação assíncrona multi-origem com cache TTL e circuit breaker. |
| `POST` | `/api/v1/mercurio/events` | Publica um `PantheonEvent` validado pelo gate Heimdall no barramento. |
| `GET` | `/api/v1/mercurio/events` | Consulta histórico circular de eventos publicados. |
| `GET` | `/api/v1/mercurio/events/schema` | Exporta o JSON Schema Draft 2020-12 canônico do `PantheonEvent`. |
| `GET` | `/api/v1/mercurio/mesh/health` | Saúde do barramento, contagem de subscribers e `dead_letters`. |

### 2.6 API dos 16 Agentes Especializados (`pantheon_agents/api.py`)

| Método | Rota | Descrição |
| :---: | :--- | :--- |
| `GET` | `/health` | Retorna `status="ok"`, `organs_count=16` e os códigos dos 16 agentes especializados. |
| `GET` | `/organs` | Lista completa de metadados (código, mitologia, função e módulo) dos 16 agentes em `pantheon_agents/`. |

---

## 3. Contrato Canônico de Evento (`PantheonEvent` / alias `PentaEvent`)

Definido em [`mercurio/bus.py`](../mercurio/bus.py) com validação estrita Pydantic v2 (`ConfigDict(extra="forbid")`):

```json
{
  "event_id": "uuid-v4",
  "correlation_id": "corr-12345678",
  "timestamp": "2026-12-12T23:00:00Z",
  "source": "iris | heimdall | mercurio | tas | zios | atena | mnemos | chronos | clio | atlas | temis | orfeu | demeter | hipnos | perseu | argos | thor | prometeu | loki | odisseu | ariadne | apolo | proteu | delfos | fenix | penta-spec-cli | external",
  "target": "mercurio",
  "topic": "dominio.recurso.acao",
  "priority": "low | normal | high | critical",
  "project_id": "pantheon-io",
  "payload": {},
  "security": {
    "heimdall_verified": true,
    "pii_redacted": false,
    "sanitized_fields": []
  },
  "metadata": {}
}
```

- **Roteamento por wildcards AMQP:** `*` casa exatamente 1 segmento (`thor.storm.*`), `#` casa 0 ou mais segmentos (`thor.#`, `iris.#`).
- **Isolamento de falhas:** eventos bloqueados pelo Heimdall ou falhas em subscribers são isolados em `bus.dead_letters()` sem derrubar os demais consumidores.

---

## 4. Taxonomia Oficial de Tópicos dos 16 Agentes Especializados

| Agente (`source`) | Tópico(s) Publicado(s) | Prioridade Elevada (`high`/`critical`) Quando |
| :--- | :--- | :--- |
| `atlas` | `atlas.infra.healed`, `atlas.infra.escalation` | Falha no self-healing ou escalonamento de circuit breaker |
| `temis` | `temis.decision.approved` | Decisões críticas ou bloqueadas por política ética |
| `orfeu` | `orfeu.audio.*` | Ameaça/erro na transcrição ou síntese |
| `demeter` | `demeter.data.digested` | Bloqueio por ameaça durante ingestão ETL |
| `hipnos` | `hipnos.sleep.completed` | Alertas de orçamento FinOps ou anomalias de poda |
| `perseu` | `perseu.action.completed`, `perseu.action.blocked` | Ação bloqueada por SSRF/allowlist/Heimdall |
| `argos` | `argos.sensor.reflex` | Estado `pain` ou `critical_reflex` (CPU/RAM/disco/latência) |
| `thor` | `thor.storm.completed` | Falha parcial (`high`) ou falha total (`critical`) |
| `prometeu` | `prometeu.foresight.evaluated` | Estouro de `budget_usd` (`>= 80%`) ou risco composto crítico |
| `loki` | `loki.chaos.completed` | Brecha real detectada (`score < pass_threshold`) |
| `odisseu` | `odisseu.mission.planned`, `odisseu.mission.completed` | Falha em tarefas críticas da missão DAG |
| `ariadne` | `ariadne.lineage.traced` | Presença de `dead_letters` na cadeia rastreada |
| `apolo` | `apolo.media.inspected` | `safe == False` (XSS/XXE/polyglot/resolução excessiva) |
| `proteu` | `proteu.contract.adapted` | `blocked == True` ou alertas Heimdall pré/pós |
| `delfos` | `delfos.oracle.answered` | Normal (consultas bloqueadas levantam `DelfosSecurityError`) |
| `fenix` | `fenix.snapshot.created`, `fenix.recovery.completed` | Falha na verificação pós-restauração |
