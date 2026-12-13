# pantheon-io

> *Integrante do ecossistema **MultiVerso IO · IO Santos Group** — documentação técnica mantida pelo **Agente CLIO** (`Pantheon IO · penta-spec-cli`).*

<div align="center">

**Pantheon IO (anteriormente PentaIA) — Ecossistema multi-agente de inteligência, percepção espectral, triagem neural, barramento assíncrono, segurança Zero-Trust e auto-evolução (MultiVerso IO).**

![Version](https://img.shields.io/badge/version-2.0.0-4f46e5)
![CSS3](https://img.shields.io/badge/CSS3-1572B6?logo=css3&logoColor=white)
![Django](https://img.shields.io/badge/Django-092E20?logo=django&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-334155?logo=flask&logoColor=white)
![Gemini](https://img.shields.io/badge/Google_GenAI-Gemini_2.5-4285F4?logo=google&logoColor=white)
![HTML5](https://img.shields.io/badge/HTML5-E34F26?logo=html5&logoColor=white)
![JavaScript](https://img.shields.io/badge/JavaScript-ES2023-F7DF1E?logo=javascript&logoColor=black)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-4169E1?logo=postgresql&logoColor=white)
![Pydantic](https://img.shields.io/badge/Pydantic-v2-E92063?logo=pydantic&logoColor=white)
![Pytest](https://img.shields.io/badge/Pytest-Tested-0A9EDC?logo=pytest&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.11+-3776AB?logo=python&logoColor=white)
![Redis](https://img.shields.io/badge/Redis-DC382D?logo=redis&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-003B57?logo=sqlite&logoColor=white)
![CLIO](https://img.shields.io/badge/CLIO_Docs-Pantheon_IO-059669)

</div>

---

## 📖 Sumário

- [Visão Geral](#-visão-geral)
- [Arquitetura & Fluxo](#-arquitetura--fluxo)
- [Stack & Tecnologias Reais](#-stack--tecnologias-reais)
- [Estrutura de Pastas](#-estrutura-de-pastas)
- [Endpoints HTTP Detectados](#-endpoints-http-detectados)
- [Variáveis de Ambiente](#-variáveis-de-ambiente)
- [Documentação Completa (`docs/`)](#-documentação-completa-docs)
- [Como Executar Localmente](#-como-executar-localmente)
- [Testes & Qualidade](#-testes--qualidade)

---

## 🌟 Visão Geral

Pantheon IO (anteriormente PentaIA) — Ecossistema multi-agente de inteligência, percepção espectral, triagem neural, barramento assíncrono, segurança Zero-Trust e auto-evolução (MultiVerso IO).

| Dimensão | Estado Mapeado no Repositório |
| :--- | :--- |
| **Stack Principal** | `Python` |
| **Versão** | `2.0.0` |
| **Base de Código** | `167` arquivo(s)-fonte · `50` arquivo(s) de teste |
| **Containerização** | Docker Compose + Dockerfiles disponíveis |
| **Endpoints / Scripts** | `40` rota(s) HTTP · `0` script(s) · `0` comando(s) CLI |

---

## 🏗️ Arquitetura & Fluxo

```mermaid
flowchart TB
    USER["Usuário / Cliente / API"]
    subgraph CORE["pantheon-io (Python)"]
        frontend["frontend (6 arq.)"]
        heimdall["heimdall (20 arq.)"]
        io_conscios["io_conscios (22 arq.)"]
        iris["iris (25 arq.)"]
        mercurio["mercurio (12 arq.)"]
        pantheon_agents["pantheon_agents (40 arq.)"]
        tas["tas (42 arq.)"]
        zios["zios (59 arq.)"]
    end
    USER --> frontend
    frontend --> heimdall
    heimdall --> io_conscios
    io_conscios --> iris
    iris --> mercurio
    mercurio --> pantheon_agents
    pantheon_agents --> tas
    tas --> zios
    subgraph INFRA["Dados, Mensageria & IA"]
        PG["PostgreSQL / pgvector"]
        REDIS["Redis Cache / PubSub"]
        SQLITE["SQLite Local Store"]
        GEMINI["Google Gemini API"]
    end
    zios -.-> PG
    zios -.-> REDIS
    zios -.-> SQLITE
    zios -.-> GEMINI
```

---

## 🛠️ Stack & Tecnologias Reais

| Categoria / Tecnologia | Status no Repositório |
| :--- | :--- |
| **CSS3** | Detectado nos manifestos e código-fonte real |
| **Django** | Detectado nos manifestos e código-fonte real |
| **Docker** | Detectado nos manifestos e código-fonte real |
| **FastAPI** | Detectado nos manifestos e código-fonte real |
| **Flask** | Detectado nos manifestos e código-fonte real |
| **Google GenAI** | Detectado nos manifestos e código-fonte real |
| **HTML5** | Detectado nos manifestos e código-fonte real |
| **JavaScript** | Detectado nos manifestos e código-fonte real |
| **PostgreSQL** | Detectado nos manifestos e código-fonte real |
| **Pydantic** | Detectado nos manifestos e código-fonte real |
| **Pytest** | Detectado nos manifestos e código-fonte real |
| **Python** | Detectado nos manifestos e código-fonte real |
| **Redis** | Detectado nos manifestos e código-fonte real |
| **SQLite** | Detectado nos manifestos e código-fonte real |

---

## 📁 Estrutura de Pastas

| Módulo | Caminho | Arquivos | Docker | Papel Identificado |
| :--- | :--- | :---: | :---: | :--- |
| **docs** | `docs/` | 7 | Não | Módulo `docs` |
| **frontend** | `frontend/` | 6 | Sim | Pacote de interface web Aurora Glass (Light Mode) da PentaIA. |
| **heimdall** | `heimdall/` | 20 | Não | Heimdall: camada central de segurança para Lyv e projetos relacionados. |
| **io_conscios** | `io_conscios/` | 22 | Sim | Módulo `io_conscios` |
| **iris** | `iris/` | 25 | Sim | Módulo `iris` |
| **mercurio** | `mercurio/` | 12 | Sim | 🛰️ Mercurio (Hub de Distribuição PentaIA) |
| **pantheon_agents** | `pantheon_agents/` | 40 | Não | Pacote oficial dos 16 agentes especializados do **Pantheon IO** (26 agentes no ecossistema total). |
| **tas** | `tas/` | 42 | Sim | TAS - Thalamus Accumbens SARA System |
| **tests** | `tests/` | 2 | Não | Módulo `tests` |
| **zios** | `zios/` | 59 | Sim | ZIOS - Proactive Intelligence |

```text
pentaia/
├── docs/
│   ├── AGENTS_CATALOG.md
│   ├── API_AND_EVENTS.md
│   ├── ARCHITECTURE.md
│   ├── CONTRIBUTING.md
│   ├── INDEX.md
│   ├── OPERATIONS_AND_SECURITY.md
│   └── PILOT_DEPLOY_CHECKLIST.md
├── frontend/
│   ├── static/
│   ├── tests/
│   ├── __init__.py
│   ├── Dockerfile
│   └── server.py
├── heimdall/
│   ├── tests/
│   ├── __init__.py
│   ├── audit.py
│   ├── auth.py
│   ├── config.py
│   ├── distributed.py
│   ├── health.py
│   ├── integration.py
│   ├── integrity.py
│   ├── middleware.py
│   ├── network.py
│   ├── rate_limit.py
│   ├── rbac.py
│   ├── README.md
│   ├── sanitization.py
│   ├── sanitizer.py
│   └── threats.py
├── io_conscios/
│   ├── core/
│   ├── db/
│   ├── routers/
│   ├── tests/
│   ├── .env
│   ├── conscios_brain.db
│   ├── docker-compose.yml
│   ├── Dockerfile
│   ├── main.py
│   ├── requirements.txt
│   └── run_local.py
├── iris/
│   ├── Api_Noticias_G1/
│   ├── collectors/
│   ├── core/
│   ├── tests/
│   ├── workers/
│   ├── .env
│   ├── Dockerfile
│   ├── main.py
│   └── requirements.txt
├── mercurio/
│   ├── core/
│   ├── tests/
│   ├── bus.py
│   ├── Dockerfile
│   ├── main.py
│   └── ...
└── ...
```

---

## 🔌 Endpoints HTTP Detectados

| Método | Rota | Arquivo |
| :---: | :--- | :--- |
| `GET` | `/` | `frontend/server.py` |
| `GET` | `/api/health` | `frontend/server.py` |
| `GET` | `/api/overview` | `frontend/server.py` |
| `POST` | `/api/signals` | `frontend/server.py` |
| `POST` | `/api/evolution/observe` | `frontend/server.py` |
| `POST` | `/api/evolution/implement` | `frontend/server.py` |
| `POST` | `/api/evolution/rollback` | `frontend/server.py` |
| `GET` | `/api/evolution/capabilities` | `frontend/server.py` |
| `POST` | `/api/mnemos/consolidate` | `frontend/server.py` |
| `GET` | `/api/mnemos/search` | `frontend/server.py` |
| `POST` | `/api/finops/record` | `frontend/server.py` |
| `GET` | `/api/cli/status` | `frontend/server.py` |
| `POST` | `/api/cli/doctor` | `frontend/server.py` |
| `POST` | `/api/cli/qa` | `frontend/server.py` |
| `POST` | `/api/cli/stack` | `frontend/server.py` |
| `GET` | `/api/cli/memory` | `frontend/server.py` |
| `POST` | `/api/cli/docs` | `frontend/server.py` |
| `GET` | `/api/autonomy/aar` | `frontend/server.py` |
| `POST` | `/api/autonomy/event` | `frontend/server.py` |
| `POST` | `/api/routing/simulate` | `frontend/server.py` |
| `POST` | `/v1/judge/action` | `io_conscios/main.py` |
| `POST` | `/v1/feed/strategy` | `io_conscios/main.py` |
| `POST` | `/v1/proactive/suggest` | `io_conscios/main.py` |
| `POST` | `/v1/legacy/consult` | `io_conscios/main.py` |
| `POST` | `/v1/chat/simple_interact` | `io_conscios/main.py` |
| `POST` | `/interact` | `io_conscios/routers/chat.py` |
| `POST` | `/exam` | `io_conscios/routers/education.py` |
| `POST` | `/lesson_plan` | `io_conscios/routers/education.py` |
| `POST` | `/activity` | `io_conscios/routers/education.py` |
| `POST` | `/analyze_student` | `io_conscios/routers/education.py` |

---

## 🔐 Variáveis de Ambiente

Configure estas variáveis em um arquivo `.env` local (nunca versione segredos no Git):

```env
APP_ENV=
GEMINI_API_KEY=
GEMINI_MODEL=
HEIMDALL_BLOCKED_NETWORKS=
HEIMDALL_ENABLED=
HEIMDALL_JWT_SECRET=
HEIMDALL_RATE_LIMIT_REQUESTS=
HEIMDALL_RATE_LIMIT_WINDOW_SECONDS=
HEIMDALL_SENSITIVE_FIELDS=
HEIMDALL_TRUSTED_PROXIES=
IRIS_CORS_ALLOW_ORIGINS=
IRIS_PORT=
IRIS_WEBHOOK_SECRET=
MERCURIO_CORS_ALLOW_ORIGINS=
MERCURIO_PORT=
PANTHEON_CONSOLE_DATA_DIR=
PANTHEON_CONSOLE_PORT=
PANTHEON_CRITICAL_PATH_ONLY=
PANTHEON_SECONDARY_AGENTS_MODE=
PENTAIA_CONSOLE_CORS_ALLOW_ORIGINS=
PENTAIA_CONSOLE_DATA_DIR=
PENTAIA_CONSOLE_HOST=
PENTAIA_CONSOLE_PORT=
PENTA_SPEC_CLI_DIR=
PENTA_SPEC_CLI_URL=
```

---

## 📚 Documentação Completa (`docs/`)

| Guia | Descrição |
| :--- | :--- |
| [**docs/ARCHITECTURE.md**](docs/ARCHITECTURE.md) | Topologia do sistema, diagrama Mermaid, responsabilidades dos módulos e superfícies de integração. |
| [**docs/CONTRIBUTING.md**](docs/CONTRIBUTING.md) | Fluxo de contribuição, padrões de commit e checklist de validação Zero-Trust. |

---

## 💻 Como Executar Localmente

### Python

```bash
# 1. Crie e ative o ambiente virtual
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1 | Linux/macOS: source .venv/bin/activate

# 2. Instale as dependências
pip install -r requirements.txt  # ou pip install -e .
```

### Com Docker Compose

```bash
cp .env.example .env
docker compose up --build
```

---

## ✅ Testes & Qualidade

```bash
python -m pytest -v
penta-spec doctor -p .
```

---

<div align="center">
Desenvolvido por <b>IO Santos Group / MultiVerso IO</b> · Documentado pelo <b>Agente CLIO (Pantheon IO)</b> em 2026-12-13 23:17 UTC
</div>
