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
- **Diagnóstico CHRONOS inicial:** Score `42/100` (`3 CRITICAL`, `3 WARNING`, cobertura estrutural ATENA `4.3%` — 92 arquivos-fonte vs. 10 arquivos de teste).
- **Implementado:**
  - `heimdall`: núcleo de middleware, validação de senha/token, CIDR blocklist, rate limiter em memória, redação de logs e 8 testes passando (`python -m pytest heimdall/tests -v`).
  - `iris`: endpoints `GET /` e `GET /scan/full` com `pytrends`, RSS, HackerNews e Reddit.
  - `mercurio`: endpoint `GET /api/v1/mercurio/bundle` com normalização, aliases, ponderação por origem, cache em memória e circuit breaker local.
  - `tas`: pipeline real Thalamus + SARA + Accumbens em `tas/app/` com orçamentos de latência por estágio e testes unitários em `tas/tests/`.
  - `zios`: endpoints de chat, histórico e `/v1/proactive/heimdall/check`.
- **Lacunas críticas detectadas (`[PENDENTE / NÃO IMPLEMENTADO]`):**
  - **[PENDENTE / NÃO IMPLEMENTADO]** `.gitignore` na raiz e remoção do tracking git de `iris/.env`, `tas/.env`, `zios/.env`, `zios/io_conscios/.env`, `zios/io_conscios/conscios_brain.db` e arquivos `*.backup`.
  - **[PENDENTE / NÃO IMPLEMENTADO]** `pyproject.toml` na raiz configurando `pythonpath = ["."]` para execução unificada de `pytest`.
  - **[PENDENTE / NÃO IMPLEMENTADO]** Correção de CORS inseguro (`allow_origins=["*"]` + `allow_credentials=True`) em `iris/main.py`, `tas/main.py` e `zios/main.py`.
  - **[PENDENTE / NÃO IMPLEMENTADO]** Migração de `google.generativeai` -> `google-genai` em `iris/core/sattr_logic.py` e `zios/core/brain.py` (corrigindo a dessincronia com `zios/requirements.txt`).
  - **[PENDENTE / NÃO IMPLEMENTADO]** Substituição de `requests.get` bloqueante por `httpx.AsyncClient` + Redis real + correção de `mercurio/core/bridge.py` (`IRIS_URL` ausente) e `mercurio/core/broadcaster.py` (stub `print()`).
  - **[PENDENTE / NÃO IMPLEMENTADO]** Unificação do entrypoint do `tas` (`tas/Dockerfile` ainda sobe o mock `tas/main.py` em vez de `tas/app/main.py`) e carregamento lazy do `SentenceTransformer` em `tas/app/engines/sara/encoders.py` (atualmente trava a coleta de testes offline).
  - **[PENDENTE / NÃO IMPLEMENTADO]** Middleware `attach_heimdall()` em `iris/main.py` e `mercurio/main.py`, além de persistência de auditoria/rate limit distribuído (Redis) no `heimdall` e limpeza da pasta com typo `heimdall/secutiry/`.
  - **[PENDENTE / NÃO IMPLEMENTADO]** Memória persistente real (**Agente MNEMOS**) substituindo o stub `zios/core/memory.py` e `SESSION_MEMORY` volátil.
  - **[PENDENTE / NÃO IMPLEMENTADO]** Testes automatizados e validação de contratos para `iris` e `mercurio` (**Agente ATENA**).
  - **[PENDENTE / NÃO IMPLEMENTADO]** Observabilidade, `X-Correlation-ID`, scheduler assíncrono de coleta do IRIS e FinOps de LLM (**Agente CHRONOS**), além de `docker-compose.yml` unificado na raiz com empacotamento do módulo `heimdall`.

## 5. Critério de Pronto (DoD) & Prompt de Inicialização
- **DoD:**
  - `python -m pytest -v` verde em todos os nós (`heimdall`, `iris`, `mercurio`, `tas`, `zios`) sem travar em rede externa.
  - `penta-spec doctor -p .` com `0 CRITICAL`, `0 WARNING` e score >= `90/100` (usando o comando global `penta-spec-cli`, ver [ECOSYSTEM_ARCHITECTURE.md](ECOSYSTEM_ARCHITECTURE.md)).
  - `git status` limpo de `.env`, `*.db` e `*.backup` rastreados.
  - Auto-evolução (`zios/core/coding.py`) delegada obrigatoriamente ao `penta-spec-cli` (Heimdall v2) antes de executar qualquer script.
- **Prompt de Inicialização:** "Leia o `PROJECT_SPEC.md` na raiz do workspace `pentaia`, consulte a memória persistente `.penta_memory/memory.json` (MNEMOS) e execute estritamente uma tarefa atômica por vez do `MVP_PLAN.md` respeitando todas as Hard Constraints."
