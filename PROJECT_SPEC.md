# PROJECT_SPEC — Pantheon IO *(anteriormente PentaIA · Ecossistema Multi-Agente MultiVerso IO)*

## 1. Identidade & Stack Real
- **Projeto:** `pantheon-io` (**Pantheon IO**, anteriormente `pentaia` — `origin`: `https://github.com/ianofc/pentaia.git`, branch `main`). Ecossistema desacoplado multi-agente de inteligência, coleta espectral, triagem neural, distribuição em tempo real, segurança Zero-Trust e auto-evolução segura.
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
- **Diagnóstico CHRONOS atual:** Score `100/100` (`0 CRITICAL`, `0 WARNING`, `python -m pytest -v` 100% verde em todos os pilares + matriz de contratos + `PentaIAMeshRuntime`).
- **Implementado:**
  - Fundação e Infraestrutura: `.gitignore`, `.env.example`, `pyproject.toml`, `docker-compose.yml` unificado na raiz (Redis + PostgreSQL/pgvector + `tas`/`zios`/`iris`/`mercurio` em rede `pentaia-mesh`), `PENTAIA_SPEC.md`, `AGENTS_BLUEPRINT.md`, `agents_skeleton.py` (`63/63` funções implementadas, `0` pendentes) e `pentaia_bootstrap.py` (`PentaIAMeshRuntime`).
  - `heimdall`: middleware Zero-Trust + headers CHRONOS (`X-Correlation-ID`, `X-Process-Time-Ms`), auth/CIDR/rate limit, sanitizador LGPD/PII e guarda CRUD (`heimdall/sanitizer.py`), JWT HS256 & RBAC multi-tenant (`heimdall/rbac.py`), rate limit & auditoria distribuídos Redis com fallback local (`heimdall/distributed.py`), pasta typo `heimdall/secutiry/` removida.
  - `iris`: endpoints `GET /`, `GET /scan/full`, `POST /api/v1/iris/webhooks/{source}` (HMAC-SHA256) e `/api/v1/iris/scheduler/{status,trigger}`, CORS via env, `attach_heimdall()`, SDK oficial `google-genai` (`gemini-2.5-flash`).
  - `mercurio`: `GET /api/v1/mercurio/bundle` assíncrono (`httpx.AsyncClient`), `MercurioEventBus` Pub/Sub com gate Heimdall (`mercurio/bus.py`), `RedisEventBusAdapter` (`mercurio/redis_bus.py`), `Broadcaster` assíncrono com guarda SSRF/allowlist (`mercurio/core/broadcaster.py`), endpoints `/api/v1/mercurio/events`, `/events/schema` e `/mesh/health`.
  - `tas`: pipeline real Thalamus + SARA (lazy offline) + Accumbens em `tas/app/main.py` (com `attach_heimdall()` e CORS via env), `TasEventTriageService` (`tas/app/services/event_triage.py`).
  - `zios`: chat/histórico/proativo com `google-genai`, memória SQLite MNEMOS (`zios/core/memory.py`) + vetores semânticos (`zios/db/vectors/store.py`), `ZiosEventConsumer` (`zios/core/event_consumer.py`), CHRONOS FinOps (`zios/core/finops.py`), `ZiosSelfCoder` (`zios/core/coding.py`) e **Malha Universal de Auto-Aprendizagem e Auto-Implementação Segura (`zios/core/self_evolution.py` · `EvolutionMesh`)** + API REST de governança protegida por JWT/RBAC em `zios/main.py`.
- **Lacunas operacionais externas (`[PENDENTE / NÃO IMPLEMENTADO]`):**
  - **[PENDENTE / NÃO IMPLEMENTADO]** Rotação de credenciais previamente presentes nos arquivos `.env` legados do histórico git anterior antes do `git push`.
  - **[PENDENTE / NÃO IMPLEMENTADO]** Conectores de produção específicos de terceiros (ex.: Meta WhatsApp Cloud API / SMTP prod) — o `Broadcaster` já suporta webhooks HTTPS com allowlist.

## 5. Critério de Pronto (DoD) & Prompt de Inicialização
- **DoD:**
  - `python -m pytest -v` verde em todos os nós (`heimdall`, `iris`, `mercurio`, `tas`, `zios`) sem travar em rede externa.
  - `penta-spec doctor -p .` com `0 CRITICAL`, `0 WARNING` e score >= `90/100` (usando o comando global `penta-spec-cli`, ver [ECOSYSTEM_ARCHITECTURE.md](ECOSYSTEM_ARCHITECTURE.md)).
  - `git status` limpo de `.env`, `*.db` e `*.backup` rastreados.
  - Auto-evolução (`zios/core/coding.py`) delegada obrigatoriamente ao `penta-spec-cli` (Heimdall v2) antes de executar qualquer script.
- **Prompt de Inicialização:** "Leia o `PROJECT_SPEC.md` na raiz do workspace `pentaia`, consulte a memória persistente `.penta_memory/memory.json` (MNEMOS) e execute estritamente uma tarefa atômica por vez do `MVP_PLAN.md` respeitando todas as Hard Constraints."
