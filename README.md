# 🏛️ Pantheon IO — Ecossistema Multi-Agente de Inteligência & Segurança

> *(Anteriormente **PentaIA** — renomeado para **Pantheon IO** após evoluir dos 5 pilares de Runtime para **10 agentes/blocos** — 5 Pilares Runtime + 4 Transversais + 1 AI Agent CLI Build-Time — com Malha de Auto-Evolução Segura `EvolutionMesh` e Command Deck Aurora Glass.)*

<div align="center">

**Um ecossistema multi-agente desacoplado de inteligência conversacional, percepção espectral, triagem neural, barramento assíncrono, segurança Zero-Trust, documentação automática e auto-evolução controlada.**

[![Python](https://img.shields.io/badge/Python-3.11+-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Pydantic](https://img.shields.io/badge/Pydantic-v2-E92063?logo=pydantic&logoColor=white)](https://docs.pydantic.dev/)
[![Gemini](https://img.shields.io/badge/Google_GenAI-Gemini_2.5-4285F4?logo=google&logoColor=white)](https://ai.google.dev/)
[![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)](https://www.docker.com/)
[![Pytest](https://img.shields.io/badge/Pytest-54_Testes_Verdes-0A9EDC?logo=pytest&logoColor=white)](https://docs.pytest.org/)

</div>

---

## 📖 Sumário

- [Visão Geral](#-visão-geral)
- [Os 10 Agentes do Pantheon IO](#-os-10-agentes-do-pantheon-io)
  - [ZIOS — O Companheiro Conversacional (Estilo Age of Empires)](#zios--o-companheiro-conversacional-estilo-age-of-empires)
  - [Ciclo de Vida de uma Ação](#ciclo-de-vida-de-uma-ação-fluxo-padrão)
- [Fronteira Runtime vs. Build-Time (`penta-spec-cli`)](#-fronteira-runtime-vs-build-time-penta-spec-cli)
- [Stack & Tecnologias Reais](#-stack--tecnologias-reais)
- [Estrutura de Pastas](#-estrutura-de-pastas)
- [Como Executar Localmente & Docker](#-como-executar-localmente--docker)
- [Testes & Auditoria](#-testes--auditoria)

---

## 🌟 Visão Geral

O **Pantheon IO** é o sistema nervoso multi-agente desenvolvido pelo **IO Santos Group / MultiVerso IO** para sustentar qualquer produto do ecossistema — incluindo **LYV**, **Hemera OS**, **RPG Histórico**, **IO Hub** e soluções corporativas — sem misturar regras de domínio dos produtos no núcleo de inteligência.

Ele combina **orquestração em código Python próprio (sem caixas-pretas)**, **segurança Zero-Trust embarcada (Heimdall)**, **autonomia progressiva centrada no usuário (ZIOS)** e **auto-evolução auditada em sandbox (`EvolutionMesh`)**.

---

## 🚀 Os 10 Agentes do Pantheon IO

### 5 Pilares de Runtime (`pantheon-io`)

| Agente | Porta / Tipo | Papel no Ecossistema | Responsabilidade Técnica |
| :--- | :---: | :--- | :--- |
| **ZIOS** | `:8002` | **Companheiro conversacional, tutorial guiado e autonomia progressiva** | **Chatbot amigão** que começa como um **tutorial interativo estilo Age of Empires 1 e 2** ensinando o usuário a usar a plataforma. Com o tempo, aprende os padrões e preferências do usuário e passa a **tomar decisões sozinho**, sempre de forma transparente — permitindo ao usuário **observar, confirmar ou rejeitar** cada ação para calibrar a autonomia dele. |
| **TAS** *(Thalamus · SARA · Accubens)* | `:8001` | **Triagem, atenção/RAG e priorização** | **Thalamus** (roteia e filtra estímulos/regras de segurança), **SARA** (ativação, urgência contextual e embeddings lazy offline) e **Accubens** (ranqueamento de impacto, recompensa e engajamento com orçamento de latência). |
| **IRIS** | `:8003` | **Percepção, pesquisa e coleta** | Coleta tendências externas (Google Trends, RSS, HN, Reddit, notícias), recebe webhooks assinados via **HMAC-SHA256** e roda scheduler assíncrono em background publicando eventos no barramento. |
| **Mercúrio** | `:8004` | **Mensageiro, Hub agregador e Barramento Pub/Sub** | Sistema circulatório assíncrono: agrega bundles com `httpx.AsyncClient`, cache TTL e circuit breaker; opera o `MercurioEventBus` (Pub/Sub com gate Heimdall, wildcards AMQP e `dead_letters`), adaptador Redis e Broadcaster multi-canal com guarda SSRF. |
| **Heimdall** | Lib / MW | **Guardião Zero-Trust, LGPD e CRUD** | Middleware plugável em todos os serviços HTTP: autenticação JWT HS256/RBAC multi-tenant, rate limit distribuído (Redis + fallback local), bloqueio CIDR, sanitização automática de **PII/LGPD** (CPF, CNPJ, e-mail, telefone, cartão, tokens) e guarda CRUD contra SQLi/NoSQLi/path traversal. |

### 4 Agentes Transversais (Qualidade, Memória, Tempo & Documentação)

| Agente | Papel | Implementação Real |
| :--- | :--- | :--- |
| **ATENA** | **QA, Cobertura & Contratos** | Suítes determinísticas offline (`54` testes no núcleo + matriz E2E cross-service em [`tests/test_contract_matrix.py`](tests/test_contract_matrix.py)) e análise de cobertura no CLI (`penta-spec qa`). |
| **MNEMOS** | **Memória Persistente, Vetores & ADRs** | Memória episódica em SQLite ([`zios/core/memory.py`](zios/core/memory.py)), consolidação vetorial semântica por cosseno ([`zios/db/vectors/store.py`](zios/db/vectors/store.py)) e ADRs persistidos em `.penta_memory/memory.json`. |
| **CHRONOS** | **Observabilidade, Tracing, Doctor & FinOps** | Headers distribuídos `X-Correlation-ID` e `X-Process-Time-Ms` ([`heimdall/middleware.py`](heimdall/middleware.py)), ledger FinOps de tokens/USD por tenant ([`zios/core/finops.py`](zios/core/finops.py)) e diagnóstico de saúde (`penta-spec doctor`). |
| **CLIO** | **Documentação Moderna Automática** | Lê qualquer repositório por completo (manifestos, rotas, CLI, env vars, Docker, testes) e gera `README.md`, `docs/ARCHITECTURE.md` e `docs/CONTRIBUTING.md` modernos com badges, diagrama Mermaid e backup automático (`penta-spec docs`). |

### 10º Agente — Fábrica Build-Time (`AI Agent CLI · penta-spec-cli`)

| Agente | Porta / Comando | Papel | Implementação Real |
| :--- | :---: | :--- | :--- |
| **10. AI Agent CLI** *(Construtor Cirúrgico & Orquestrador Build-Time)* | `:8787` · `penta-spec` / `pantheon-spec` | **Engenharia orientada a contrato e auto-evolução segura de código** | Vive desacoplado em `penta-spec-cli` (v2.0.0): escolhe stack (`stack`), mapeia repos (`scan` → `PROJECT_SPEC.md`), planeja tarefas atômicas (`plan` → `MVP_PLAN.md`), constrói em loop fechado com auto-fix e rollback cirúrgico (`build`/`run`/`rollback`), roda `qa`, `memory`, `doctor`, `docs` (**CLIO**) e audita obrigatoriamente toda auto-implementação proposta pelo `EvolutionMesh`. |

---

### ZIOS — O Companheiro Conversacional (Estilo Age of Empires)

Diferente de um bot genérico ou de uma caixa-preta invasiva, o **ZIOS** evolui em **3 estágios naturais junto com o usuário**:

1. **Estágio 1 — Chatbot Amigão & Tutorial Guiado:** no início da jornada (como o tutorial de *Age of Empires 1 e 2*), ele apresenta a plataforma de forma amigável, contextual e sem fricção.
2. **Estágio 2 — Aprendiz de Padrões:** observa silenciosamente as escolhas, horários, preferências e histórico do usuário (via **MNEMOS** + sinais do **TAS**).
3. **Estágio 3 — Autonomia Progressiva Transparente (Human-in-the-Loop):** começa a propor e executar decisões sozinho, mas **sempre visíveis e controláveis** — o usuário pode **observar**, **confirmar** ou **recusar** cada decisão, e cada feedback recalibra o nível de confiança e comportamento futuro do ZIOS.

---

### Ciclo de Vida de uma Ação (Fluxo Padrão)

```mermaid
flowchart LR
    IRIS["1. IRIS<br/>Percepção & Webhooks"] --> HEIMDALL["2. HEIMDALL<br/>LGPD · RBAC · Zero-Trust"]
    HEIMDALL --> MERCURIO["3. MERCÚRIO<br/>EventBus Pub/Sub"]
    MERCURIO --> TAS["4. TAS<br/>Thalamus · SARA · Accubens"]
    TAS --> ZIOS["5. ZIOS<br/>Decisão + Confirmação Usuário"]
    ZIOS -. "Ação / Notificação" .-> MERCURIO
    ZIOS -. "Auto-Evolução Auditada" .-> CLI["penta-spec-cli<br/>Heimdall v2 + AST + Rollback"]
```

1. **Percepção (`IRIS`):** detecta um evento (tendência externa, webhook, alerta ou demanda do usuário).
2. **Blindagem (`Heimdall`):** valida origem/permissões, redige PII/LGPD e bloqueia injeções antes da entrada no núcleo.
3. **Transporte (`Mercúrio`):** despacha o envelope `PantheonEvent` (`PentaEvent`) pelo barramento assíncrono preservando `X-Correlation-ID`.
4. **Triagem e Priorização (`TAS`):** *Thalamus* filtra, *SARA* avalia urgência/contexto e *Accubens* define prioridade/impacto.
5. **Decisão & Interação (`ZIOS`):** aprende com o contexto, orienta ou decide proativamente (com observação/confirmação ou recusa pelo usuário) e devolve ações via **Mercúrio** sob guarda do **Heimdall**.

---

## 🧭 Fronteira Runtime vs. Build-Time (`penta-spec-cli`)

- **Pantheon IO (`pantheon-io`) — Runtime:** opera os produtos, o ZIOS, o barramento, o `EvolutionMesh` e o **Pantheon IO Command Deck** (`:8080`).
- **AI Agent CLI (`penta-spec-cli` / `pantheon-spec`, `:8787`) — Build-Time:** fábrica headless de código que executa `stack`, `scan`, `plan`, `build`/`run`, `qa`, `memory`, `doctor`, `docs` (**CLIO**) e audita obrigatoriamente toda auto-implementação proposta pelo `EvolutionMesh` (`zios/core/self_evolution.py`) antes de qualquer execução em sandbox.
- Consulte detalhes completos em [PANTHEON_SPEC.md](PANTHEON_SPEC.md), [ECOSYSTEM_ARCHITECTURE.md](ECOSYSTEM_ARCHITECTURE.md) e [AGENTS_BLUEPRINT.md](AGENTS_BLUEPRINT.md).

---

## 🛠️ Stack & Tecnologias Reais

- **Núcleo dos Agentes & CLI:** **Python 3.11+** com **orquestração em código próprio** (sem LangChain/CrewAI).
- **Web, Contratos & Assincronismo:** **FastAPI**, **Pydantic v2**, **httpx** (`AsyncClient`), **Uvicorn**.
- **Modelos LLM:** SDK oficial **`google-genai`** (`gemini-2.5-flash` / `gemini-2.5-pro`) com fallbacks determinísticos offline.
- **Dados, Memória & Mensageria:** **SQLite** (MNEMOS episódico, vetores semânticos e FinOps), **Redis** (rate limit, auditoria e Pub/Sub distribuídos) e **PostgreSQL + `pgvector`** via Docker Compose.
- **UI & Produtos:** **Pantheon IO Command Deck** em **Aurora Glass Light Mode** (HTML/CSS/JS leve + FastAPI) e **Node.js / TypeScript + React** nos produtos finais (ex.: Hemera OS).

---

## 📁 Estrutura de Pastas

```text
pantheon-io/
├── PANTHEON_SPEC.md          # Especificação arquitetural universal e contratos
├── PROJECT_SPEC.md           # Contrato técnico real do repositório
├── ECOSYSTEM_ARCHITECTURE.md # Fronteiras Runtime vs. Build-Time vs. Control Plane
├── AGENTS_BLUEPRINT.md       # Blueprint completo dos 9 agentes + Build-Time CLI
├── agents_skeleton.py        # Catálogo executável e Protocols Python dos agentes
├── pantheon_bootstrap.py     # PantheonMeshRuntime (shim: pentaia_bootstrap.py)
├── docker-compose.yml        # Orquestração Redis + Postgres/pgvector + 4 nós HTTP
├── .env.example              # Modelo seguro de variáveis de ambiente
├── frontend/                 # Pantheon IO Command Deck (Aurora Glass Light Mode :8080)
├── heimdall/                 # Guardião Zero-Trust (middleware, JWT/RBAC, sanitizer, distributed)
├── iris/                     # Percepção SATTR, webhooks HMAC e scheduler (:8003)
├── mercurio/                 # Hub agregador, EventBus Pub/Sub, Redis adapter e Broadcaster (:8004)
├── tas/                      # Thalamus · SARA · Accubens + Event Triage (:8001)
├── zios/                     # Companheiro ZIOS, MNEMOS, FinOps, SelfCoder & EvolutionMesh (:8002)
└── tests/                    # Matriz E2E ATENA cross-service e testes do MeshRuntime
```

---

## 💻 Como Executar Localmente & Docker

### 1. Subir o Pantheon IO Command Deck (`:8080`)
```bash
python -m uvicorn frontend.server:app --host 127.0.0.1 --port 8080
```
Acesse **http://127.0.0.1:8080** (interface Aurora Glass Light Mode conectada ao `PantheonMeshRuntime` e ao `penta-spec-cli`).

### 2. Subir o AI Agent CLI (`:8787`) & Agente CLIO
```bash
penta-spec serve -p . --port 8787
# ou gerar documentação moderna em qualquer repositório:
penta-spec docs -p "C:\caminho\do\projeto" --mode full --offline
```

### 3. Subir a malha completa via Docker Compose
```bash
cp .env.example .env
docker compose up --build
```

---

## ✅ Testes & Auditoria

```bash
# Suíte completa ATENA (54 testes determinísticos offline)
python -m pytest -v

# Diagnóstico CHRONOS + Auditoria Heimdall v2 (meta: Score 100/100)
penta-spec doctor -p .
```

---

<div align="center">
Desenvolvido por <b>IO Santos Group / MultiVerso IO</b> · <b>Pantheon IO</b>
</div>
