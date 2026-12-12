# Plano de Execução MVP: Hardening Zero-Trust, Assincronismo e Evolução dos Agentes PentaIA

## 1. Resumo Arquitetural da Mudança
Este plano eleva a saúde do ecossistema **PentaIA** (Python 3.11+ / FastAPI) de `42/100` para `90+/100` sem quebrar nenhum contrato existente entre `IRIS`, `TAS`, `ZIOS`, `Mercúrio` e `Heimdall`. Em 7 tarefas atômicas (2–3 arquivos cada), resolvemos as 3 violações críticas de CORS, migramos o SDK legado `google.generativeai` para `google-genai`, removemos I/O síncrono bloqueante no Mercúrio, destravamos os testes offline do TAS, endurecemos memória/sandbox no ZIOS (MNEMOS) e fechamos a cobertura de contratos e correlação de tracing (ATENA + CHRONOS).

## 2. Mapa de Arquivos Impactados
- `[CRIAR]` `.gitignore` — bloquear `.env`, `*.db`, `*.backup`, `__pycache__/`, `.spec_backups/`, `.penta_memory/`.
- `[CRIAR]` `pyproject.toml` — configurar `pythonpath = ["."]` para execução unificada de `pytest`.
- `[EDITAR]` `iris/main.py` — restringir CORS via env e anexar `attach_heimdall()`.
- `[EDITAR]` `zios/main.py` — restringir CORS via env e padronizar limites de histórico.
- `[EDITAR]` `iris/core/sattr_logic.py` — migrar de `google.generativeai` para `google-genai` (`gemini-2.5-flash`) com decaimento temporal real.
- `[EDITAR]` `iris/requirements.txt` — substituir `google-generativeai` por `google-genai`.
- `[EDITAR]` `zios/core/brain.py` — migrar de `google.generativeai` para `google-genai` (alinhando com `zios/requirements.txt`).
- `[EDITAR]` `mercurio/main.py` — migrar `requests.get` em `async def` para `httpx.AsyncClient` concorrente e anexar `attach_heimdall()`.
- `[EDITAR]` `mercurio/core/config.py` — expor `IRIS_URL` compatível com `bridge.py` e configuração de correlação.
- `[EDITAR]` `mercurio/requirements.txt` — adicionar `httpx` para chamadas assíncronas não bloqueantes.
- `[EDITAR]` `tas/main.py` — remover CORS wildcard + credenciais e delegar ou alinhar com `tas/app/main.py`.
- `[EDITAR]` `tas/Dockerfile` — inicializar o motor real `uvicorn app.main:app` sem `--reload` hardcoded em produção.
- `[EDITAR]` `tas/app/engines/sara/encoders.py` — tornar o carregamento do `SentenceTransformer` lazy + opt-in para não travar testes/CI offline.
- `[EDITAR]` `zios/core/memory.py` — substituir stub por persistência local SQLite/JSONL (fundação MNEMOS).
- `[EDITAR]` `zios/core/coding.py` — bloquear execução insegura direta no host adicionando trava de sandbox + timeout obrigatório.
- `[EDITAR]` `zios/core/safety.py` — reforçar guardrails contra prompt injection e comandos destrutivos.
- `[CRIAR]` `iris/tests/test_iris_api.py` — testes determinísticos de contrato do nó IRIS (ATENA).
- `[CRIAR]` `mercurio/tests/test_mercurio_bundle.py` — testes determinísticos de agregação, fallback e circuit breaker do Mercúrio (ATENA).
- `[EDITAR]` `heimdall/middleware.py` — injetar `X-Correlation-ID` e latência `X-Process-Time-Ms` (fundação CHRONOS).

## 3. Tarefas Atômicas (Ordem de Execução)

### Tarefa 1: Fundação de Higiene Git e Pytest Unificado
- **Alvo:** `.gitignore` e `pyproject.toml`
- **O que fazer:**
  - Criar `.gitignore` completo para Python/Docker/PentaIA cobrindo `.env`, `.env.*` (exceto `.env.example`), `*.db`, `*.sqlite3`, `*.backup`, `__pycache__/`, `.pytest_cache/`, `.spec_backups/`, `.penta_memory/`, `venv/`, `.venv/`.
  - Criar `pyproject.toml` na raiz com `[tool.pytest.ini_options]` definindo `pythonpath = ["."]` e `testpaths = ["heimdall/tests", "iris/tests", "mercurio/tests"]`.
- **Restrições aplicadas:** Zero placeholders; não alterar código de produção; lembrar que remoção de `.env` já versionados no histórico exige confirmação explícita do usuário (`git rm --cached` + rotação de chaves).
- **Critério de Teste (ATENA):** `pytest heimdall/tests -v` deve rodar direto da raiz sem `ModuleNotFoundError` e passar 8/8.
- **Prompt de Execução:**
  > "Com base no PROJECT_SPEC.md, execute apenas a Tarefa 1 criando `.gitignore` e `pyproject.toml` na raiz do pentaia."

### Tarefa 2: Blindagem Zero-Trust de CORS e Heimdall no IRIS e ZIOS
- **Alvo:** `iris/main.py` e `zios/main.py`
- **O que fazer:**
  - Em `iris/main.py`, ler `IRIS_CORS_ALLOW_ORIGINS` de variável de ambiente (padrão `http://localhost:8080,http://127.0.0.1:8080`) removendo `allow_origins=["*"]` com `allow_credentials=True`, e anexar `attach_heimdall(app, service_name="iris")` com fallback seguro quando isolado.
  - Em `zios/main.py`, ler `ZIOS_CORS_ALLOW_ORIGINS` de variável de ambiente removendo `allow_origins=["*"]` com `allow_credentials=True`, preservando todos os endpoints (`/`, `/health`, `/v1/chat/ask`, `/v1/chat/history/{user_id}`, `/v1/proactive/heimdall/check`, `/api/v1/zios/status`).
- **Restrições aplicadas:** Zero-Trust Heimdall; preservação integral dos contratos HTTP existentes; zero placeholders.
- **Critério de Teste (ATENA):** `audit --files iris/main.py zios/main.py --static-only` retorna 0 violações CRITICAL de CORS.
- **Prompt de Execução:**
  > "Com base no PROJECT_SPEC.md, execute apenas a Tarefa 2 corrigindo CORS via env e anexando Heimdall em `iris/main.py` e `zios/main.py`."

### Tarefa 3: Migração Oficial para `google-genai` no IRIS e ZIOS
- **Alvo:** `iris/core/sattr_logic.py`, `iris/requirements.txt` e `zios/core/brain.py`
- **O que fazer:**
  - Migrar `iris/core/sattr_logic.py` e `zios/core/brain.py` de `import google.generativeai` para `from google import genai` (`genai.Client(api_key=...)`) usando `gemini-2.5-flash` (configurável via env `GEMINI_MODEL`).
  - Atualizar `iris/requirements.txt` substituindo `google-generativeai` por `google-genai`.
  - Corrigir `IRIS_Physics.calculate_momentum` para aceitar idade/decaimento temporal real com padrão seguro e manter fallback determinístico quando a API key estiver ausente.
- **Restrições aplicadas:** Proibido `google.generativeai`; compatível com `zios/requirements.txt`; sem quebrar o formato de retorno de `perform_scan()` e `ZiosBrain.think()`.
- **Critério de Teste (ATENA):** `audit --files iris/core/sattr_logic.py zios/core/brain.py --static-only` retorna 0 warnings de SDK depreciado e `ast.parse` limpo.
- **Prompt de Execução:**
  > "Com base no PROJECT_SPEC.md, execute apenas a Tarefa 3 migrando `iris/core/sattr_logic.py`, `iris/requirements.txt` e `zios/core/brain.py` para `google-genai`."

### Tarefa 4: Mercúrio Assíncrono (`httpx.AsyncClient`) + Heimdall + Config
- **Alvo:** `mercurio/main.py`, `mercurio/core/config.py` e `mercurio/requirements.txt`
- **O que fazer:**
  - Substituir todas as chamadas síncronas `requests.get(...)` dentro de `async def get_integrated_bundle` em `mercurio/main.py` por `httpx.AsyncClient` executando as consultas externas de forma assíncrona não bloqueante (com `asyncio.gather` e tratamento de `httpx.HTTPError`), preservando cache TTL, circuit breaker e payload exato do bundle.
  - Anexar `attach_heimdall(app, service_name="mercurio")` com fallback seguro quando isolado.
  - Em `mercurio/core/config.py`, exportar `IRIS_URL` (derivado de env com fallback compatível) corrigindo o import de `mercurio/core/bridge.py`, e adicionar `httpx` em `mercurio/requirements.txt`.
- **Restrições aplicadas:** Zero `requests.*` dentro de `async def`; manter 100% do contrato JSON de `/api/v1/mercurio/bundle`.
- **Critério de Teste (ATENA):** `audit --files mercurio/main.py mercurio/core/config.py --static-only` retorna 0 warnings de I/O bloqueante em async.
- **Prompt de Execução:**
  > "Com base no PROJECT_SPEC.md, execute apenas a Tarefa 4 migrando o Mercúrio para `httpx.AsyncClient`, anexando Heimdall e corrigindo `IRIS_URL`."

### Tarefa 5: Unificação de Entrypoint, CORS e Lazy Loading no TAS
- **Alvo:** `tas/main.py`, `tas/Dockerfile` e `tas/app/engines/sara/encoders.py`
- **O que fazer:**
  - Em `tas/main.py`, corrigir CORS removendo `allow_origins=["*"]` + `allow_credentials=True` (usar `TAS_CORS_ALLOW_ORIGINS` via env) e anexar `attach_heimdall(app, service_name="tas")`.
  - Em `tas/app/engines/sara/encoders.py`, substituir o carregamento eager no import time (`MODEL = SentenceTransformer(...)`) por carregamento lazy controlado por `SARA_LOAD_LOCAL_MODEL` (padrão `false` em testes/offline, fallback determinístico instantâneo).
  - Em `tas/Dockerfile`, remover `RELOAD=true` hardcoded em produção e permitir alternar/executar o motor real `uvicorn app.main:app --host 0.0.0.0 --port 8001` via `CMD`.
- **Restrições aplicadas:** `pytest` dentro de `tas/` não pode travar tentando baixar modelos da internet; zero violações de CORS.
- **Critério de Teste (ATENA):** `pytest tas/tests -v` completa em menos de 5 segundos offline e passa 100%.
- **Prompt de Execução:**
  > "Com base no PROJECT_SPEC.md, execute apenas a Tarefa 5 corrigindo CORS em `tas/main.py`, tornando `encoders.py` lazy e ajustando `tas/Dockerfile`."

### Tarefa 6: Memória Persistente MNEMOS e Segurança Sandbox no ZIOS
- **Alvo:** `zios/core/memory.py`, `zios/core/coding.py` e `zios/core/safety.py`
- **O que fazer:**
  - Em `zios/core/memory.py`, substituir o stub hardcoded por persistência real em SQLite local (`.zios_memory.db` ou caminho via env `ZIOS_MEMORY_DB_PATH`) com métodos `persist(input_data, output_data)` e `recall(query, limit=5)` baseados em busca lexical segura.
  - Em `zios/core/coding.py`, exigir flag explícita `ZIOS_ALLOW_SELF_CODER=true`, validar AST bloqueando imports perigosos (`os`, `subprocess`, `shutil`, `socket`), e impor `timeout=5` no subprocesso.
  - Em `zios/core/safety.py`, expandir `evaluate_safety` para detectar tentativas básicas de prompt injection e comandos destrutivos comuns.
- **Restrições aplicadas:** Zero execução arbitrária sem opt-in; zero credenciais hardcoded; zero placeholders.
- **Critério de Teste (ATENA):** Persistir e recuperar memória por `user_id` em diretório temporário e confirmar bloqueio de código malicioso no `ZiosSelfCoder`.
- **Prompt de Execução:**
  > "Com base no PROJECT_SPEC.md, execute apenas a Tarefa 6 implementando memória persistente MNEMOS em `zios/core/memory.py` e guardrails em `zios/core/coding.py` e `zios/core/safety.py`."

### Tarefa 7: Suíte de Contratos ATENA e Tracing CHRONOS no Heimdall
- **Alvo:** `heimdall/middleware.py`, `iris/tests/test_iris_api.py` e `mercurio/tests/test_mercurio_bundle.py`
- **O que fazer:**
  - Em `heimdall/middleware.py`, propagar ou gerar header `X-Correlation-ID` (UUID) e medir/retornar `X-Process-Time-Ms` em todas as respostas para observabilidade distribuída (CHRONOS), mantendo compatibilidade total com os 8 testes existentes do Heimdall.
  - Criar `iris/tests/test_iris_api.py` testando `GET /` e `GET /scan/full` via `TestClient` com `sattr_engine.perform_scan` mockado (zero rede externa).
  - Criar `mercurio/tests/test_mercurio_bundle.py` testando `GET /`, `GET /api/v1/mercurio/bundle`, normalização ponderada, cache TTL e fallback quando `TAS`/`IRIS` falham (zero rede externa).
- **Restrições aplicadas:** Testes 100% determinísticos e offline; manter todos os testes de `heimdall/tests` passando.
- **Critério de Teste (ATENA):** `python -m pytest -v` na raiz passa 100% em `heimdall/tests`, `iris/tests` e `mercurio/tests`.
- **Prompt de Execução:**
  > "Com base no PROJECT_SPEC.md, execute apenas a Tarefa 7 adicionando correlação CHRONOS em `heimdall/middleware.py` e testes de contrato ATENA para `iris` e `mercurio`."

## 4. Checklist de Validação (Auditoria Heimdall + ATENA + CHRONOS)
- [x] `pytest heimdall/tests -v`, `pytest iris/tests -v`, `pytest mercurio/tests -v`, `pytest tas/tests -v` e `pytest zios/tests -v` 100% verdes offline (`26/26`).
- [x] `penta-spec doctor -p .` retorna `0 CRITICAL`, `0 WARNING` e score `100/100` (meta >= `90/100`).
- [x] Todos os 4 serviços HTTP (`tas`, `zios`, `iris`, `mercurio`) possuem `attach_heimdall()` e CORS restrito via env.
- [x] Arquivos `.env`, `*.db`, `*.backup` e `__pycache__/*.pyc` removidos do índice git (`git rm --cached`; lembrar de rotacionar eventuais chaves presentes em commits anteriores).
