# PROJECT_SPEC — PentaIA (Ecossistema de Agentes & Microsserviços LYV)

## 1. Identidade & Stack Real
- **Projeto:** `pentaia` — Ecossistema desacoplado de microsserviços de inteligência, coleta espectral, recomendação, distribuição em tempo real e segurança Zero-Trust (`origin`: `https://github.com/ianofc/pentaia.git`, branch `main`).
- **Stack Principal (Aderência à Matriz Penta-Spec):** **Python 3.11+ / FastAPI / Uvicorn** — escolha aderente para IA/LLMs, pipelines de dados, recomendação vetorial e orquestração de agentes.
- **Dependências reais por serviço:**
  - `heimdall/` — Biblioteca/middleware plugável Starlette/FastAPI (stdlib + Starlette/FastAPI; sem `requirements.txt` próprio).
  - `iris/requirements.txt` — `fastapi`, `uvicorn`, `requests`, `pytrends`, `feedparser`, `beautifulsoup4`, `lxml`, `google-generativeai` *(legado — migrar para `google-genai`)*, `python-dotenv`, `urllib3<2`.
  - `mercurio/requirements.txt` — `fastapi`, `uvicorn`, `requests`, `schedule`, `python-dotenv`, `redis` *(instalado, ainda não utilizado no código)*.
  - `tas/requirements.txt` — `fastapi`, `uvicorn`, `sqlalchemy`, `asyncpg`, `psycopg2-binary`, `python-dotenv`, `numpy`, `sentence-transformers`.
  - `zios/requirements.txt` — `fastapi`, `uvicorn`, `requests`, `python-dotenv`, `google-genai` *(dessincronizado com `zios/core/brain.py`, que ainda importa `google.generativeai`)*, `vecs`, `pydantic-settings`, `python-multipart`, `psycopg2-binary`, `sqlalchemy`.
- **Portas padrão reais:** `tas` (`8001`), `zios` (`8002`), `iris` (`8003`), `mercurio` (`8004`).

## 2. Mapa de Arquitetura & Pastas
```text
pentaia/
├── heimdall/          # Core de segurança Zero-Trust (middleware, auth, rate_limit, threats, audit, sanitization, integrity) + tests/ (8 testes passando via python -m pytest)
├── iris/              # Nó de visão/scraping SATTR (porta 8003): main.py (GET /, GET /scan/full), core/sattr_logic.py, collectors/, Api_Noticias_G1/
├── mercurio/          # Hub agregador/broadcaster (porta 8004): main.py (GET /, GET /api/v1/mercurio/bundle), core/config.py, core/bridge.py, core/broadcaster.py
├── tas/               # Motor de recomendação Thalamus/SARA/Accumbens (porta 8001): main.py (entrypoint mockado usado pelo Dockerfile), app/main.py (motor real), app/services/recommendation_service.py, app/engines/{thalamus,sara,accumbens}/, tests/
├── zios/              # Cérebro IA proativo (porta 8002): main.py (GET /, GET /health, POST /v1/chat/ask, GET/DELETE /v1/chat/history/{user_id}, GET /v1/proactive/heimdall/check, GET /api/v1/zios/status), core/{zios,brain,memory,resonance,safety,coding}.py, identity/, routers/, workers/, io_conscios/ (legado)
└── README.md          # Documentação geral do ecossistema
```

## 3. Regras Inegociáveis (Hard Constraints)
- **Zero-Trust / Segurança Heimdall:**
  - PROIBIDO `allow_origins=["*"]` combinado com `allow_credentials=True` em qualquer serviço; configurar origens explicitamente via variável de ambiente.
  - PROIBIDO versionar arquivos `.env`, bancos `.db` ou credenciais hardcoded no código ou no git.
  - Todos os microsserviços HTTP (`iris`, `mercurio`, `tas`, `zios` e futuros agentes) devem anexar `attach_heimdall(app, service_name=...)` por padrão.
  - PROIBIDO executar código gerado dinamicamente (`ZiosSelfCoder`) via `subprocess.run` direto no host sem sandbox/timeout isolado.
- **SDK Oficial & Assincronismo:**
  - Usar exclusivamente o SDK oficial `google-genai` (`from google import genai`) com `gemini-2.5-flash` / `gemini-2.5-pro`; PROIBIDO `google.generativeai` legado.
  - PROIBIDO chamadas HTTP síncronas bloqueantes (`requests.*`) dentro de rotas `async def`; usar `httpx.AsyncClient` com timeouts e concorrência controlada.
  - PROIBIDO downloads de rede no *import time* (ex.: `SentenceTransformer` em `tas/app/engines/sara/encoders.py` deve usar carregamento lazy + fallback offline seguro para testes/CI).
- **Código Completo & Interface:**
  - Zero placeholders (`// ... restante`, `# TODO: implement`, `NotImplementedError`) e nenhuma remoção silenciosa de endpoints/contratos existentes (especialmente contratos consumidos pelo `mercurio`).
  - Qualquer painel ou interface web gerada para o ecossistema deve seguir estritamente **Tema Claro (Light Mode / High Contrast / Aurora Glass)** — PROIBIDO dark mode (`dark:*`, `bg-slate-900`, `bg-black`, `data-theme="dark"`) e referências a Lovable.
- **Desacoplamento & Testes:**
  - Toda alteração em contrato de API entre nós deve vir acompanhada de teste automatizado determinístico (sem depender de rede externa ou chaves reais).

## 4. Estado Atual vs. Lacunas Detectadas
- **Diagnóstico CHRONOS atual:** Score `100/100` (`0 CRITICAL`, `0 WARNING`, `python -m pytest -v` com **26/26 testes verdes** em `heimdall`, `iris`, `mercurio`, `tas` e `zios`).
- **Implementado:**
  - Fundação de higiene e testes: `.gitignore` e `pyproject.toml` na raiz (`pythonpath = ["."]`) + remoção do índice git de `.env`, `*.db`, `*.backup` e `__pycache__/*.pyc` legados.
  - `heimdall`: núcleo de middleware Zero-Trust, validação de senha/token, CIDR blocklist, rate limiter em memória, redação de logs, headers CHRONOS (`X-Correlation-ID`, `X-Process-Time-Ms`) e 8 testes passando.
  - `iris`: endpoints `GET /` e `GET /scan/full` com CORS via env (`IRIS_CORS_ALLOW_ORIGINS`), `attach_heimdall()`, SDK oficial `google-genai` (`gemini-2.5-flash`), decaimento temporal real e 5 testes determinísticos de contrato (`iris/tests/test_iris_api.py`).
  - `mercurio`: endpoint `GET /api/v1/mercurio/bundle` 100% assíncrono (`httpx.AsyncClient` + `asyncio.gather`), `attach_heimdall()`, `IRIS_URL` em `core/config.py`, normalização ponderada, cache TTL, circuit breaker e 6 testes determinísticos (`mercurio/tests/test_mercurio_bundle.py`).
  - `tas`: pipeline real Thalamus + SARA + Accumbens em `tas/app/`, CORS restrito via env + `attach_heimdall()` em `tas/main.py`, `SentenceTransformer` lazy/opt-in (`SARA_LOAD_LOCAL_MODEL`), `tas/Dockerfile` apontando para `app.main:app` sem `--reload` hardcoded e 5 testes unitários offline.
  - `zios`: endpoints de chat/histórico/proativo com CORS via env, SDK oficial `google-genai` em `zios/core/brain.py`, memória persistente SQLite (MNEMOS) em `zios/core/memory.py`, guardrails em `zios/core/safety.py`, `ZiosSelfCoder` auditado por `penta-spec-cli` (Heimdall v2 + AST + timeout) em `zios/core/coding.py` e 2 testes em `zios/tests/test_self_coder.py`.
- **Lacunas remanescentes (`[PENDENTE / NÃO IMPLEMENTADO]`):**
  - **[PENDENTE / NÃO IMPLEMENTADO]** Persistência distribuída (Redis real) para cache/Pub-Sub no `mercurio` (`mercurio/core/broadcaster.py` real) e para auditoria/rate limit distribuído no `heimdall`.
  - **[PENDENTE / NÃO IMPLEMENTADO]** Limpeza da pasta com typo legado `heimdall/secutiry/` e unificação completa de `tas/main.py` com `tas/app/main.py`.
  - **[PENDENTE / NÃO IMPLEMENTADO]** Scheduler assíncrono de coleta do `iris`, FinOps de LLM (**CHRONOS**) e `docker-compose.yml` unificado na raiz com empacotamento do módulo `heimdall`.
  - **[PENDENTE / NÃO IMPLEMENTADO]** Rotação de credenciais previamente presentes nos arquivos `.env` legados do histórico git anterior.

## 5. Critério de Pronto (DoD) & Prompt de Inicialização
- **DoD:**
  - `python -m pytest -v` verde em todos os nós (`heimdall`, `iris`, `mercurio`, `tas`, `zios`) sem travar em rede externa.
  - `penta-spec doctor -p .` com `0 CRITICAL`, `0 WARNING` e score >= `90/100` (usando o comando global `penta-spec-cli`, ver [ECOSYSTEM_ARCHITECTURE.md](ECOSYSTEM_ARCHITECTURE.md)).
  - `git status` limpo de `.env`, `*.db` e `*.backup` rastreados.
  - Auto-evolução (`zios/core/coding.py`) delegada obrigatoriamente ao `penta-spec-cli` (Heimdall v2) antes de executar qualquer script.
- **Prompt de Inicialização:** "Leia o `PROJECT_SPEC.md` na raiz do workspace `pentaia`, consulte a memória persistente `.penta_memory/memory.json` (MNEMOS) e execute estritamente uma tarefa atômica por vez do `MVP_PLAN.md` respeitando todas as Hard Constraints."
