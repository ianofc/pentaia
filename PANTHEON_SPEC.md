# PANTHEON_SPEC — Especificação Arquitetural Universal do Pantheon IO

> **Documento Canônico do Ecossistema IO Santos Group / MultiVerso IO**  
> **Pantheon IO** *(evolução oficial da antiga PentaIA)* unifica os **5 Pilares de Runtime** (**ZIOS, TAS, IRIS, Mercúrio, Heimdall**), a **Tríade Transversal** (**ATENA, MNEMOS, CHRONOS**), a **Malha de Auto-Evolução Segura (`EvolutionMesh`)** e a integração validada com o **AI Agent CLI (`penta-spec-cli` / `pantheon-spec`)**.

---

## 1. Visão & Escopo Universal

O **Pantheon IO** opera como um **sistema nervoso multi-agente em Runtime** capaz de sustentar qualquer produto do ecossistema — incluindo **Hemera OS**, **Lyv**, **RPG Histórico**, **IO Hub** e soluções corporativas da **IO Santos Group** — sem limite fixo de agentes e sem misturar regras de domínio dos produtos no núcleo de inteligência.

- **Stack oficial do núcleo (`pantheon-io`):** Python 3.11+ / FastAPI / Pydantic v2 / Uvicorn / `google-genai` / `httpx`.
- **Portas padrão dos serviços HTTP:**
  - `tas`: `8001`
  - `zios`: `8002`
  - `iris`: `8003`
  - `mercurio`: `8004`
  - `frontend` (`Pantheon IO Command Deck`): `8080`
  - `heimdall`: biblioteca/middleware Zero-Trust embarcado em todos os nós HTTP e no `mercurio/bus.py`.

---

## 2. Os 10 Agentes do Pantheon IO (5 Pilares Runtime + 4 Transversais + 1 Build-Time CLI)

| Agente | Camada | Papel no Fluxo | Implementação Real no Repositório |
| :--- | :--- | :--- | :--- |
| **ZIOS** | Runtime (`:8002`) | **Companheiro conversacional amigão** (tutorial guiado estilo *Age of Empires 1 e 2*) que aprende padrões do usuário e evolui para **decisões autônomas observáveis, confirmáveis ou rejeitáveis pelo usuário**, além de governança RBAC e `EvolutionMesh` | `zios/main.py`, `zios/core/{brain,zios,resonance,safety,coding,event_consumer,self_evolution}.py` |
| **TAS** | Runtime (`:8001`) | Triagem (**Thalamus**), atenção/embeddings (**SARA**) e priorização (**Accubens**) | `tas/app/main.py`, `tas/app/engines/{thalamus,sara,accubens}/`, `tas/app/services/{recommendation_service,event_triage}.py` |
| **IRIS** | Runtime (`:8003`) | Percepção, coleta SATTR, webhooks HMAC-SHA256 e scheduler assíncrono | `iris/main.py`, `iris/core/sattr_logic.py`, `iris/collectors/{google_trends,news_api,selenium_bot,webhooks}.py`, `iris/workers/scheduler.py` |
| **Mercúrio** | Runtime (`:8004`) | Hub agregador assíncrono, barramento Pub/Sub (`MercurioEventBus`), Redis adapter e Broadcaster | `mercurio/main.py`, `mercurio/bus.py`, `mercurio/redis_bus.py`, `mercurio/core/{config,bridge,broadcaster}.py` |
| **Heimdall** | Runtime (Lib/MW) | Zero-Trust: auth, JWT HS256/RBAC, rate limit distribuído, CIDR, sanitização PII/LGPD e guarda CRUD | `heimdall/{middleware,auth,rbac,rate_limit,distributed,threats,integrity,audit,sanitization,sanitizer,integration}.py` |
| **ATENA** | Transversal | QA, cobertura estrutural, suítes determinísticas offline e matriz de contratos E2E | `*/tests/`, `tests/test_contract_matrix.py`, `tests/test_mesh_runtime.py` + `penta-spec qa` |
| **MNEMOS** | Transversal | Memória episódica SQLite, consolidação vetorial semântica e ADRs persistentes | `zios/core/memory.py`, `zios/db/vectors/store.py` + `penta-spec memory` |
| **CHRONOS** | Transversal | Tracing `X-Correlation-ID`, latência `X-Process-Time-Ms`, FinOps LLM e score de saúde | `heimdall/middleware.py`, `zios/core/finops.py` + `penta-spec doctor` |
| **CLIO** | Transversal | Leitura integral de qualquer projeto e geração de documentação moderna em Markdown (`README.md`, `ARCHITECTURE.md`, `CONTRIBUTING.md`) com badges, Mermaid e backup | `penta-spec-cli/clio_docs.py` + `penta-spec docs` + `/api/cli/docs` |
| **AI Agent CLI** | Build-Time (`:8787`) | Fábrica de engenharia orientada a contrato (`stack`, `scan`, `plan`, `build`/`run`, `audit`/`rollback`, `serve`) e auditoria obrigatória do `EvolutionMesh` | `C:\Users\Ian Santos\Desktop\VSCODE\penta-spec-cli` (`penta-spec` / `pantheon-spec`) |

---

## 3. Fronteira Validada com o AI Agent CLI (`penta-spec-cli` / `pantheon-spec`)

> **Regra de Ouro (ver [ECOSYSTEM_ARCHITECTURE.md](ECOSYSTEM_ARCHITECTURE.md)):**  
> O **Pantheon IO** é a camada de **Runtime** (opera o software, a experiência do usuário e a malha de agentes).  
> O **AI Agent CLI** (`C:\Users\Ian Santos\Desktop\VSCODE\penta-spec-cli`, v2.0.0, comandos `pantheon-spec` e `penta-spec`) é a camada de **Build-Time & Governança de Código**.

Ele atua em 3 pontos exatos:
1. **Bootstrap & Evolução de Projetos:** `scan`, `plan`, `build`/`run`, `qa`, `memory`, `doctor`, `audit`/`rollback`.
2. **Auditoria Obrigatória do `EvolutionMesh` (`zios/core/self_evolution.py` + `zios/core/coding.py`):** toda auto-implementação de qualquer um dos 8 agentes passa pelo `penta-spec-cli` (Heimdall v2) + AST sandbox + verificação ATENA antes da promoção (com rollback automático em caso de falha).
3. **Governança Visual (`io_hub :8888` e `Pantheon IO Command Deck :8080` → `:8787`).**

---

## 4. Ciclo de Vida Padrão & Auto-Evolução no Pantheon IO

```text
[1. IRIS] ──(sinal/webhook)──▶ [2. HEIMDALL] ──(PII redigida + RBAC/CRUD ok)──▶ [3. MERCÚRIO (bus.py)]
                                                                                           │
                                                                                   (Pub/Sub + Correlation-ID)
                                                                                           ▼
[5. ZIOS] ◀──(pacote priorizado: Thalamus/SARA/Accubens)──────────────────────────── [4. TAS]
   │
   ├──(ação operacional)──▶ [MERCÚRIO Broadcaster] ──▶ [HEIMDALL] ──▶ Hemera / Lyv / RPG / Webhook
   │
   └──(auto-aprendizagem & auto-implementação de qualquer agente)
        └──▶ [EvolutionMesh] ──▶ [penta-spec-cli (Heimdall v2 + AST)] ──▶ [ATENA Sandbox] ──▶ Promover ou Rollback
```

---

## 5. Contrato do Barramento de Eventos (`PantheonEvent` / alias `PentaEvent`)

Todos os eventos trafegados pelo `mercurio/bus.py` obedecem ao JSON Schema Draft 2020-12 exportado em `mercurio.bus.get_event_json_schema()` (`GET /api/v1/mercurio/events/schema`).

- **Retrocompatibilidade garantida:**
  - `PantheonEvent` e `PentaEvent` referenciam o mesmo modelo Pydantic v2.
  - `PantheonMeshRuntime` (`pantheon_bootstrap.py`) e `PentaIAMeshRuntime` (`pentaia_bootstrap.py`) referenciam o mesmo runtime unificado.
  - Clientes externos (`Hemera_OS/server/src/lib/pentaiaClient.ts`, `io_hub`, portas `8001–8004`) continuam 100% compatíveis sem quebra de contrato.

---

## 6. Hard Constraints & Critério de Pronto (DoD)

1. **Zero-Trust:** proibido CORS wildcard (`*`) combinado com credenciais habilitadas; proibido versionar `.env`, `*.db`, `*.backup` ou segredos hardcoded; todo serviço HTTP anexa `attach_heimdall()`.
2. **PII / LGPD no barramento:** todo evento publicado no `MercurioEventBus` passa obrigatoriamente pelo `HeimdallSanitizer`.
3. **Auto-evolução segura:** nenhum código auto-implementado executa sem auditoria prévia do `penta-spec-cli` (Heimdall v2) + sandbox AST com timeout + verificação ATENA.
4. **Interface visual:** qualquer painel ou UI segue estritamente **Tema Claro (Light Mode / High Contrast / Aurora Glass)**, sem dark mode nem marcas de plataformas geradoras terceiras.
5. **DoD de validação:** `python -m pytest -v` 100% verde + `penta-spec doctor -p .` com `0 CRITICAL`, `0 WARNING` e score >= `90/100`.
