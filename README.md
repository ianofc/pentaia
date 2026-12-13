# 🏛️ Pantheon IO — Ecossistema Multi-Agente de Inteligência & Segurança

> *(Anteriormente **PentaIA** — renomeado para **Pantheon IO** e expandido para um organismo vivo completo de **26 agentes**: 5 Pilares de Runtime + 4 Transversais Originais + 7 Órgãos Anatômicos + 5 Vingadores + 4 Multiverso + 1 Forja Build-Time **HEFESTO**, integrados à Malha de Auto-Evolução Segura `EvolutionMesh` e ao Command Deck Aurora Glass.)*

<div align="center">

**Um organismo multi-agente desacoplado de inteligência conversacional, percepção espectral, triagem neural, barramento assíncrono, segurança Zero-Trust, voz/visão, ETL, consolidação noturna, ética human-in-the-loop, paralelismo, simulação What-If, chaos engineering, estratégia DAG, linhagem causal, adaptação polimórfica, oráculo federado, disaster recovery e auto-evolução controlada.**

[![Python](https://img.shields.io/badge/Python-3.11+-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Pydantic](https://img.shields.io/badge/Pydantic-v2-E92063?logo=pydantic&logoColor=white)](https://docs.pydantic.dev/)
[![Gemini](https://img.shields.io/badge/Google_GenAI-Gemini_2.5-4285F4?logo=google&logoColor=white)](https://ai.google.dev/)
[![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)](https://www.docker.com/)
[![Pytest](https://img.shields.io/badge/Pytest-203_Testes_Verdes-0A9EDC?logo=pytest&logoColor=white)](https://docs.pytest.org/)
[![Heimdall](https://img.shields.io/badge/Heimdall_Zero--Trust-APROVADO-059669)](#testes--auditoria)

</div>

---

## 📖 Sumário

- [Visão Geral](#-visão-geral)
- [Os 26 Agentes do Pantheon IO](#-os-26-agentes-do-pantheon-io)
  - [ZIOS — O Companheiro Conversacional (Estilo Age of Empires)](#zios--o-companheiro-conversacional-estilo-age-of-empires)
  - [Ciclo de Vida de uma Ação](#ciclo-de-vida-de-uma-ação-fluxo-padrão)
- [Fronteira Runtime vs. Build-Time (`penta-spec-cli`)](#-fronteira-runtime-vs-build-time-penta-spec-cli)
- [Stack & Tecnologias Reais](#-stack--tecnologias-reais)
- [Estrutura de Pastas](#-estrutura-de-pastas)
- [Documentação Completa (`docs/`)](#-documentação-completa-docs)
- [Como Executar Localmente & Docker](#-como-executar-localmente--docker)
- [Testes & Auditoria](#-testes--auditoria)

---

## 🌟 Visão Geral

O **Pantheon IO** é o sistema nervoso multi-agente desenvolvido pelo **IO Santos Group / MultiVerso IO** para sustentar qualquer produto do ecossistema — incluindo **LYV**, **Hemera OS**, **RPG Histórico**, **IO Hub** e soluções corporativas — sem misturar regras de domínio dos produtos no núcleo de inteligência.

Ele combina **orquestração em código Python próprio (sem caixas-pretas)**, **segurança Zero-Trust embarcada (Heimdall)**, **autonomia progressiva centrada no usuário (ZIOS)** e **auto-evolução auditada em sandbox (`EvolutionMesh`)**.

---

## 🚀 Os 26 Agentes do Pantheon IO

### 5 Pilares de Runtime (`pantheon-io`)

| Agente | Órgão Anatômico | Porta / Tipo | Responsabilidade Técnica |
| :--- | :--- | :---: | :--- |
| **ZIOS** | **Córtex Pré-Frontal / Companheiro** | `:8002` | **Chatbot amigão** que começa como um **tutorial interativo estilo Age of Empires 1 e 2** ensinando o usuário a usar a plataforma. Com o tempo, aprende padrões e passa a **tomar decisões sozinho**, sempre transparentes — permitindo ao usuário **observar, confirmar ou rejeitar** cada ação (governado pela **TÊMIS**). |
| **TAS** *(Thalamus · SARA · Accubens)* | **Sistema Límbico / Triagem** | `:8001` | **Thalamus** (roteia e filtra estímulos), **SARA** (atenção, urgência contextual e embeddings lazy offline) e **Accubens** (ranqueamento de impacto e recompensa com orçamento de latência). |
| **IRIS** | **Olhos** | `:8003` | Coleta tendências externas (Google Trends, RSS, HN, Reddit, notícias), recebe webhooks assinados via **HMAC-SHA256** e roda scheduler assíncrono publicando eventos no barramento. |
| **Mercúrio** | **Sistema Circulatório / Nervos** | `:8004` | Sistema circulatório assíncrono: agrega bundles com `httpx.AsyncClient`, cache TTL e circuit breaker; opera o `MercurioEventBus` (Pub/Sub com gate Heimdall, wildcards AMQP e `dead_letters`), adaptador Redis e Broadcaster multi-canal com guarda SSRF. |
| **Heimdall** | **Sistema Imunológico** | Lib / MW | Middleware Zero-Trust em todos os serviços HTTP: JWT HS256/RBAC multi-tenant, rate limit distribuído, CIDR, sanitização automática de **PII/LGPD** e guarda CRUD contra SQLi/NoSQLi/path traversal. |

### 4 Agentes Transversais Originais (Qualidade, Memória, Tempo & Documentação)

| Agente | Órgão Anatômico | Implementação Real |
| :--- | :--- | :--- |
| **ATENA** | **Sistema de Reflexos / QA** | Suítes determinísticas offline (`120` testes verdes no núcleo + matriz E2E em [`tests/test_contract_matrix.py`](tests/test_contract_matrix.py)) e análise de cobertura no CLI (`penta-spec qa`). |
| **MNEMOS** | **Hipocampo / Memória** | Memória episódica em SQLite ([`zios/core/memory.py`](zios/core/memory.py)), consolidação vetorial semântica por cosseno ([`zios/db/vectors/store.py`](zios/db/vectors/store.py)) e ADRs em `.penta_memory/memory.json`. |
| **CHRONOS** | **Relógio Biológico / Pulso** | Headers distribuídos `X-Correlation-ID` e `X-Process-Time-Ms` ([`heimdall/middleware.py`](heimdall/middleware.py)), ledger FinOps de tokens/USD por tenant ([`zios/core/finops.py`](zios/core/finops.py)) e diagnóstico (`penta-spec doctor`). |
| **CLIO** | **Escrita & Registro Histórico** | Lê qualquer repositório por completo e gera `README.md`, `docs/ARCHITECTURE.md` e `docs/CONTRIBUTING.md` modernos com badges, Mermaid e backup (`penta-spec docs`). |

### 7 Novos Órgãos Anatômicos (`pantheon_agents/`)

| Agente | Órgão Anatômico | Implementação Real |
| :--- | :--- | :--- |
| **ATLAS** | **Esqueleto & Coluna Vertebral** | Health-probes assíncronos concorrentes, self-healing com cooldown + lock por serviço + circuit breaker e planos de isolamento Docker/Podman/seccomp ([`pantheon_agents/atlas.py`](pantheon_agents/atlas.py)). |
| **TÊMIS** | **Bússola Moral & Consciência Ética** | Autonomia progressiva persistida em SQLite (`tutorial → observer → autonomous_with_confirmation → autonomous_trusted`), consentimento LGPD explícito, revisão atômica e explicabilidade ([`pantheon_agents/temis.py`](pantheon_agents/temis.py)). |
| **ORFEU** | **Ouvidos & Voz (Áudio/STT/TTS)** | Inspeção WAV PCM offline via `wave` (8/16/24/32-bit, RMS/VAD), transcrição STT plugável, intenção vocal e síntese TTS WAV real sanitizada ([`pantheon_agents/orfeu.py`](pantheon_agents/orfeu.py)). |
| **DEMÉTER** | **Sistema Digestivo (ETL)** | Ingestão anti path-traversal, normalização multi-formato (`text`, `markdown`, `csv`, `json`, `jsonl`), redação PII/LGPD, chunking com overlap, dedup SHA-256 e MNEMOS multi-tenant ([`pantheon_agents/demeter.py`](pantheon_agents/demeter.py)). |
| **HIPNOS** | **Sono & Sonho (Consolidação)** | Ciclos de consolidação noturna: poda de duplicatas/ruído pré-vetorização, vetores MNEMOS isolados por tenant, recalibração de autonomia e otimização FinOps ([`pantheon_agents/hipnos.py`](pantheon_agents/hipnos.py)). |
| **PERSEU** | **Pés / Sandálias Aladas (Ação)** | Execução Zero-Trust de ações HTTP e workflows com allowlist estrita, anti-SSRF (IPv4-mapped/metadata/localhost/traversal), anti-header-injection, `dry_run` e idempotência concorrente ([`pantheon_agents/perseu.py`](pantheon_agents/perseu.py)). |
| **ARGOS** | **Pele & Sensores Táteis** | Leitura ambiental 100% offline via stdlib (CPU, RAM, disco, latência, dor/erros) e disparo imediato de reflexos (`calm → warm → pain → critical_reflex`) para ATLAS/HIPNOS ([`pantheon_agents/argos.py`](pantheon_agents/argos.py)). |

### 9 Agentes Vingadores & Multiverso (`pantheon_agents/`)

| Agente | Arquétipo | Implementação Real |
| :--- | :--- | :--- |
| **THOR** | **Tempestade Paralela** *(Thor / Tempestade / Super Choque / Mancha Solar)* | Fan-out/fan-in massivo com semáforo, prioridade, retry/backoff exponencial, `fail_fast`, deadline global e Heimdall ([`pantheon_agents/thor.py`](pantheon_agents/thor.py)). |
| **PROMETEU** | **Oráculo What-If** *(Doutor Estranho / Sr. Destino / Zatanna)* | Simulação determinística de 4 futuros (`optimistic`/`nominal`/`stress`/`degraded`) com FinOps, SLO e aversão a risco ([`pantheon_agents/prometeu.py`](pantheon_agents/prometeu.py)). |
| **LOKI** | **Chaos & Red-Team** *(Loki / Deadpool / Constantine)* | Bateria adversarial em sombra (`safe_mode=True`, zero poluição de DLQ) contra Heimdall/Mercúrio/PERSEU/ATLAS + `inject_fault` ([`pantheon_agents/loki.py`](pantheon_agents/loki.py)). |
| **ODISSEU** | **Estrategista DAG** *(Nick Fury / Ciclope / Iluminati)* | Seleção de esquadrão (`assemble_squad`), ordenação topológica Kahn (`plan_mission`) e execução multi-estágio ([`pantheon_agents/odisseu.py`](pantheon_agents/odisseu.py)). |
| **ARIADNE** | **Linhagem Causal** *(Homem-Formiga / Átomo / Questão)* | Reconstrução por `correlation_id`, causa-raiz de dead-letters, detecção exata de ciclos (Tarjan+BFS) e Mermaid seguro ([`pantheon_agents/ariadne.py`](pantheon_agents/ariadne.py)). |
| **APOLO** | **Visão Espectral** *(Superman Visão / Ciclope / Fogo)* | Inspeção binária offline (PNG/JPEG/GIF/BMP/WebP/SVG), anti-XSS/XXE/polyglot, SHA-256 e OCR/VLM plugáveis ([`pantheon_agents/apolo.py`](pantheon_agents/apolo.py)). |
| **PROTEU** | **Adaptador Polimórfico** *(Mística / Caçador de Marte / Mutano)* | Tradução bidirecional Hemera/Lyv/WhatsApp/GitHub/RPG ↔ `PantheonEvent` com dot-paths seguros e duplo gate Heimdall ([`pantheon_agents/proteu.py`](pantheon_agents/proteu.py)). |
| **DELFOS** | **Oráculo Federado** *(Professor X / Oráculo / Brainiac 5)* | Busca federada PT-BR em Markdown/ADR + MNEMOS + fontes customizadas com isolamento estrito por tenant e citações ([`pantheon_agents/delfos.py`](pantheon_agents/delfos.py)). |
| **FÊNIX** | **Disaster Recovery** *(Jean Grey / Fênix / Mulher-Gavião)* | Snapshots versionados (`sqlite3.backup()` + SHA-256), `PRAGMA integrity_check` read-only e restauração atômica com rollback ([`pantheon_agents/fenix.py`](pantheon_agents/fenix.py)). |

### 26º Agente — Forja Build-Time (`HEFESTO · AI Agent CLI · penta-spec-cli`)

| Agente | Órgão Anatômico | Porta / Comando | Implementação Real |
| :--- | :--- | :---: | :--- |
| **HEFESTO** *(AI Agent CLI)* | **Mãos / Forja de Código** | `:8787` · `penta-spec` / `pantheon-spec` | Vive desacoplado em `penta-spec-cli` (v2.0.0): `stack`, `scan`, `plan`, `build`/`run`/`rollback`, `qa`, `memory`, `doctor`, `docs` (**CLIO**) e audita obrigatoriamente toda auto-implementação do `EvolutionMesh`. |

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
├── AGENTS_BLUEPRINT.md       # Blueprint completo do organismo vivo + Build-Time CLI
├── agents_skeleton.py        # Catálogo executável e Protocols Python dos 26 agentes
├── pantheon_bootstrap.py     # PantheonMeshRuntime (shim: pentaia_bootstrap.py)
├── docker-compose.yml        # Orquestração Redis + Postgres/pgvector + 4 nós HTTP
├── .env.example              # Modelo seguro de variáveis de ambiente
├── docs/                     # Portal completo de documentação (Arquitetura, 26 Agentes, APIs, Runbooks, Contribuição)
├── pantheon_agents/          # 16 agentes especializados (7 Órgãos + 5 Vingadores + 4 Multiverso) + API Heimdall
├── frontend/                 # Pantheon IO Command Deck (Aurora Glass Light Mode :8080)
├── heimdall/                 # Guardião Zero-Trust (middleware, JWT/RBAC, sanitizer, distributed)
├── iris/                     # Percepção SATTR, webhooks HMAC e scheduler (:8003)
├── mercurio/                 # Hub agregador, EventBus Pub/Sub, Redis adapter e Broadcaster (:8004)
├── tas/                      # Thalamus · SARA · Accubens + Event Triage (:8001)
├── zios/                     # Companheiro ZIOS, MNEMOS, FinOps, SelfCoder & EvolutionMesh (:8002)
└── tests/                    # Matriz E2E ATENA cross-service e testes do MeshRuntime
```

---

## 📚 Documentação Completa (`docs/`)

| Guia | Descrição |
| :--- | :--- |
| [**docs/INDEX.md**](docs/INDEX.md) | Portal central de navegação por perfil (Dev, SRE, Segurança, Arquiteto). |
| [**docs/ARCHITECTURE.md**](docs/ARCHITECTURE.md) | Topologia completa, diagramas Mermaid, ciclo de eventos, `EvolutionMesh` e fronteira Build-Time. |
| [**docs/AGENTS_CATALOG.md**](docs/AGENTS_CATALOG.md) | Manual técnico dos **26 agentes** com módulos reais, `Protocol`, métodos, tópicos e exemplos. |
| [**docs/API_AND_EVENTS.md**](docs/API_AND_EVENTS.md) | Todas as rotas HTTP reais (`:8001`–`:8004`, `:8080`, `pantheon_agents`), headers e contrato `PantheonEvent`. |
| [**docs/OPERATIONS_AND_SECURITY.md**](docs/OPERATIONS_AND_SECURITY.md) | Variáveis de ambiente (`51`), execução local/Docker, Zero-Trust e runbooks (**LOKI**, **FÊNIX**, **ARIADNE**). |
| [**docs/CONTRIBUTING.md**](docs/CONTRIBUTING.md) | Governança em 3 Ondas, Hard Constraints e checklist para adicionar novos agentes. |
| [**pantheon_agents/README.md**](pantheon_agents/README.md) | Referência rápida do pacote `pantheon_agents` (16 agentes especializados). |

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
# Suíte completa ATENA (203 testes determinísticos offline)
python -m pytest -v

# Diagnóstico CHRONOS + Auditoria Heimdall v2
penta-spec doctor -p .
```

---

<div align="center">
Desenvolvido por <b>IO Santos Group / MultiVerso IO</b> · <b>Pantheon IO</b>
</div>
