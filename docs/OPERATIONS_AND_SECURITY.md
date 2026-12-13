# 🛡️ Operações, Segurança Zero-Trust & Runbooks — Pantheon IO

> Guia operacional para subir serviços, configurar variáveis de ambiente reais, executar auditorias/testes e operar os runbooks de resiliência (**LOKI**, **FÊNIX** e **ARIADNE**).

---

## 1. Execução Local & Servidores ao Vivo

### Pré-requisitos
- **Python 3.11+** (validado em Python 3.11.8)
- Dependências do pacote instaladas via `pip install -e ".[dev]"` (ou `requirements.txt` nos microsserviços)

### Subir o Ecossistema Principal (Command Deck + AI Agent CLI)
```powershell
# 1. Pantheon IO Command Deck (Aurora Glass Light Mode · 26 agentes) -> http://127.0.0.1:8080
python -m uvicorn frontend.server:app --host 127.0.0.1 --port 8080

# 2. Forja Build-Time HEFESTO (AI Agent CLI) -> http://127.0.0.1:8787
penta-spec serve -p . --port 8787
```

### Subir os 4 Microsserviços de Runtime Individualmente (ou via Docker Compose)
```powershell
# Docker Compose (todos os serviços de runtime)
docker compose up --build

# Ou localmente em terminais separados:
python -m uvicorn tas.app.main:app --host 127.0.0.1 --port 8001
python -m uvicorn zios.main:app --host 127.0.0.1 --port 8002
python -m uvicorn iris.main:app --host 127.0.0.1 --port 8003
python -m uvicorn mercurio.main:app --host 127.0.0.1 --port 8004
```

---

## 2. Variáveis de Ambiente Reais (`51` variáveis no código)

Nunca versione arquivos `.env` reais — use `.env.example` e rotacione segredos periodicamente.

| Grupo | Variáveis Reais | Finalidade |
| :--- | :--- | :--- |
| **Heimdall (Zero-Trust)** | `HEIMDALL_ENABLED`, `HEIMDALL_JWT_SECRET`, `HEIMDALL_RATE_LIMIT_REQUESTS`, `HEIMDALL_RATE_LIMIT_WINDOW_SECONDS`, `HEIMDALL_BLOCKED_NETWORKS`, `HEIMDALL_TRUSTED_PROXIES`, `HEIMDALL_SENSITIVE_FIELDS`, `HEIMDALL_CHECK_URL` | Controle do middleware, JWT HS256/RBAC, rate limit, CIDR bloqueados e campos sensíveis extras. |
| **ZIOS / MNEMOS / FinOps** | `GEMINI_API_KEY`, `GOOGLE_API_KEY`, `GEMINI_MODEL`, `ZIOS_REQUIRE_JWT`, `ZIOS_ALLOW_SELF_CODER`, `ZIOS_EVOLUTION_SANDBOX_DIR`, `ZIOS_MEMORY_DB_PATH`, `ZIOS_VECTORS_DB_PATH`, `ZIOS_FINOPS_DB_PATH` | Modelo Gemini 2.5, obrigatoriedade JWT, sandbox do `EvolutionMesh` e caminhos SQLite. |
| **Mercúrio** | `MERCURIO_PORT`, `MERCURIO_TIMEOUT`, `MERCURIO_REDIS_URL`, `REDIS_URL`, `MERCURIO_BUNDLE_CACHE_TTL_S`, `MERCURIO_CIRCUIT_COOLDOWN_S`, `MERCURIO_CIRCUIT_FAILURE_LIMIT`, `MERCURIO_CORRELATION_HEADER`, `MERCURIO_TOPIC_ALIASES`, `MERCURIO_WEBHOOK_ALLOWED_HOSTS`, `MERCURIO_WEBHOOK_URLS`, `MERCURIO_WEIGHT_API`, `MERCURIO_WEIGHT_LYV`, `MERCURIO_WEIGHT_RSS` | Barramento Redis opcional, cache TTL, circuit breaker, allowlist SSRF de webhooks e pesos de agregação. |
| **IRIS** | `IRIS_URL`, `IRIS_SCAN_URL`, `IRIS_SCAN_INTERVAL_S`, `IRIS_WEBHOOK_SECRET`, `IRIS_DEFAULT_PROJECT_ID` | Scheduler de varredura e assinatura HMAC-SHA256 de webhooks. |
| **TAS** | `DATABASE_URL`, `TAS_CORS_ALLOW_ORIGINS`, `TAS_TRENDS_URL`, `SARA_LOAD_LOCAL_MODEL`, `SARA_MODEL_NAME` | Banco async, CORS explícito e controle de carregamento lazy de embeddings no SARA. |
| **Command Deck & CLI** | `PANTHEON_CONSOLE_DATA_DIR`, `PENTAIA_CONSOLE_DATA_DIR`, `PENTAIA_CONSOLE_HOST`, `PENTAIA_CONSOLE_PORT`, `PENTAIA_CONSOLE_CORS_ALLOW_ORIGINS`, `PENTA_SPEC_CLI_DIR`, `PENTA_SPEC_CLI_URL`, `HOST`, `PORT`, `RELOAD` | Diretório de persistência do console, CORS e URL da forja `penta-spec-cli`. |

---

## 3. Suíte de Testes (ATENA) & Auditoria (Heimdall / CHRONOS)

```powershell
# Suíte completa determinística offline (203 testes verdes)
python -m pytest -v

# Apenas os 16 agentes especializados + regressões das 3 ondas
python -m pytest pantheon_agents/tests -v

# Auditoria estática Zero-Trust Heimdall v2 (sem rollback)
penta-spec audit -p . --files pantheon_agents/apolo.py pantheon_agents/proteu.py pantheon_agents/delfos.py pantheon_agents/fenix.py --static-only --no-rollback

# Diagnóstico de saúde e telemetria do projeto
penta-spec doctor -p .
```

---

## 4. Hard Constraints de Segurança (Inegociáveis)

1. **Zero-Trust HTTP:** proibido combinar `allow_origins=["*"]` com `allow_credentials=True`; todo serviço FastAPI deve anexar `attach_heimdall(app, service_name=...)`.
2. **Privacidade LGPD:** PII (CPF, e-mail, telefone, tokens/chaves) deve ser redigida antes de persistir em logs, memórias, relatórios ou publicar no `MercurioEventBus`.
3. **Anti-SSRF & Anti-Path-Traversal:** toda chamada externa (**PERSEU** / **Mercúrio Broadcaster**) valida allowlist + bloqueio de IPs privados/metadata; toda leitura/escrita em disco (**DEMÉTER**, **APOLO**, **DELFOS**, **FÊNIX**) exige confinamento via `resolve().is_relative_to(allowed_root)` e bloqueia escapes por symlink.
4. **Tema Claro Estrito (UI):** `frontend/` opera exclusivamente em **Aurora Glass · Light Mode** — proibido `dark:*`, `bg-slate-900`, `bg-zinc-950`, `bg-black` ou `data-theme="dark"`.
5. **Zero Placeholders & Zero Segredos Hardcoded:** proibido commitar `.env`, `*.db`, chaves ou trechos `TODO`/`NotImplementedError`.

---

## 5. Runbooks Operacionais (LOKI · FÊNIX · ARIADNE)

### 5.1 Runbook de Red-Team & Resiliência (`LOKI`)
Executa bateria adversarial **em sombra** (`safe_mode=True`, sem poluir `dead_letters` nem disparar alertas falsos):

```python
import asyncio
from pantheon_bootstrap import PantheonMeshRuntime

async def run_drill() -> None:
    rt = PantheonMeshRuntime()
    report = await rt.loki.run_red_team_drill()
    assert report.passed and report.resilience_score == 100.0
    print(f"LOKI Score: {report.resilience_score}% ({report.defended_probes}/{report.total_probes})")

asyncio.run(run_drill())
```

### 5.2 Runbook de Backup & Disaster Recovery (`FÊNIX`)
Cria snapshot consistente de SQLite WAL + configs, audita SHA-256/`PRAGMA integrity_check` e restaura atomicamente (com backup de segurança prévio e rollback automático em falha parcial):

```python
import asyncio
from pathlib import Path
from pantheon_agents import FenixRecoveryAgent

async def disaster_recovery_drill() -> None:
    fenix = FenixRecoveryAgent(vault_dir=Path("./sandbox/fenix_vault"), allowed_root=Path("./sandbox/prod_data"))
    manifest = await fenix.create_snapshot([Path("./sandbox/prod_data")], label="pre-release")
    integrity = fenix.verify_snapshot(manifest.snapshot_id)
    assert integrity.intact, f"Snapshot corrompido: {integrity.corrupted_files}"

    # 1. Simulação sem tocar no disco
    dry = await fenix.restore_snapshot(manifest.snapshot_id, Path("./sandbox/prod_data"), dry_run=True)
    # 2. Restauração atômica real (com safety backup automático)
    live = await fenix.restore_snapshot(manifest.snapshot_id, Path("./sandbox/prod_data"), dry_run=False, create_safety_backup=True)
    print(f"Restaurados: {live.restored_files} | Pós-verificado: {live.post_restore_verified} | Safety: {live.rollback_snapshot_id}")

asyncio.run(disaster_recovery_drill())
```

### 5.3 Runbook de Investigação de Incidente (`ARIADNE`)
Dado um `X-Correlation-ID` de uma falha em produção, reconstrói a trilha completa e gera diagrama Mermaid pronto para post-mortem:

```python
import asyncio
from pantheon_bootstrap import PantheonMeshRuntime

async def post_mortem(correlation_id: str) -> None:
    rt = PantheonMeshRuntime()
    trace = await rt.ariadne.trace_correlation(correlation_id, bus=rt.bus, publish_report=False)
    print(trace.root_cause_summary)
    print(trace.mermaid_diagram)

asyncio.run(post_mortem("corr-incidente-001"))
```
