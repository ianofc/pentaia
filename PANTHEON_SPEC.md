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

## 2. Os 26 Agentes do Pantheon IO (5 Pilares Runtime + 20 Transversais/Órgãos/Multiverso + HEFESTO Build-Time CLI)

| Agente | Camada | Órgão & Papel no Fluxo | Implementação Real no Repositório |
| :--- | :--- | :--- | :--- |
| **ZIOS** | Runtime (`:8002`) | **Córtex Pré-Frontal:** companheiro conversacional amigão (tutorial estilo *Age of Empires 1 e 2*) que aprende padrões e evolui para decisões autônomas observáveis, confirmáveis ou rejeitáveis pelo usuário | `zios/main.py`, `zios/core/{brain,zios,resonance,safety,coding,event_consumer,self_evolution}.py` |
| **TAS** | Runtime (`:8001`) | **Sistema Límbico:** triagem (**Thalamus**), atenção/embeddings (**SARA**) e priorização (**Accubens**) | `tas/app/main.py`, `tas/app/engines/{thalamus,sara,accubens}/`, `tas/app/services/{recommendation_service,event_triage}.py` |
| **IRIS** | Runtime (`:8003`) | **Olhos:** percepção, coleta SATTR, webhooks HMAC-SHA256 e scheduler assíncrono | `iris/main.py`, `iris/core/sattr_logic.py`, `iris/collectors/{google_trends,news_api,selenium_bot,webhooks}.py`, `iris/workers/scheduler.py` |
| **Mercúrio** | Runtime (`:8004`) | **Sistema Circulatório:** hub agregador assíncrono, barramento Pub/Sub (`MercurioEventBus`), Redis adapter e Broadcaster | `mercurio/main.py`, `mercurio/bus.py`, `mercurio/redis_bus.py`, `mercurio/core/{config,bridge,broadcaster}.py` |
| **Heimdall** | Runtime (Lib/MW) | **Sistema Imunológico:** Zero-Trust, JWT HS256/RBAC, rate limit distribuído, CIDR, sanitização PII/LGPD e guarda CRUD | `heimdall/{middleware,auth,rbac,rate_limit,distributed,threats,integrity,audit,sanitization,sanitizer,integration}.py` |
| **ATENA** | Transversal | **Sistema de Reflexos/QA:** cobertura estrutural, suítes determinísticas offline e matriz de contratos E2E | `*/tests/`, `tests/test_contract_matrix.py`, `tests/test_mesh_runtime.py` + `penta-spec qa` |
| **MNEMOS** | Transversal | **Hipocampo:** memória episódica SQLite, consolidação vetorial semântica e ADRs persistentes | `zios/core/memory.py`, `zios/db/vectors/store.py` + `penta-spec memory` |
| **CHRONOS** | Transversal | **Relógio Biológico:** tracing `X-Correlation-ID`, latência, FinOps LLM e score de saúde | `heimdall/middleware.py`, `zios/core/finops.py` + `penta-spec doctor` |
| **CLIO** | Transversal | **Escrita & História:** leitura integral de projetos e geração de documentação moderna em Markdown | `penta-spec-cli/clio_docs.py` + `penta-spec docs` + `/api/cli/docs` |
| **ATLAS** | Anatômico | **Esqueleto & Coluna Vertebral:** health-probes, circuit breaker, self-healing e isolamento de sandbox | `pantheon_agents/atlas.py` |
| **TÊMIS** | Anatômico | **Bússola Moral:** autonomia progressiva SQLite (`tutorial → observer → autonomous`), LGPD e explicabilidade | `pantheon_agents/temis.py` |
| **ORFEU** | Anatômico | **Ouvidos & Voz:** inspeção WAV PCM offline, transcrição STT, intenção vocal e síntese TTS | `pantheon_agents/orfeu.py` |
| **DEMÉTER** | Anatômico | **Sistema Digestivo:** ETL multi-formato (`text/md/csv/json/jsonl`), PII redaction, chunking, dedup SHA-256 e MNEMOS | `pantheon_agents/demeter.py` |
| **HIPNOS** | Anatômico | **Sono & Sonho:** poda pré-vetorização, consolidação MNEMOS multi-tenant, autonomia e FinOps | `pantheon_agents/hipnos.py` |
| **PERSEU** | Anatômico | **Pés / Sandálias Aladas:** ações HTTP e workflows Zero-Trust, allowlist/anti-SSRF, dry-run e idempotência | `pantheon_agents/perseu.py` |
| **ARGOS** | Anatômico | **Pele & Sensores Táteis:** telemetria local offline (CPU/RAM/disco/latência/dor) e reflexos imediatos | `pantheon_agents/argos.py` |
| **THOR** | Multiverso | **Tempestade Paralela:** fan-out/fan-in com semáforo, prioridade, retry/backoff, `fail_fast` e deadline global | `pantheon_agents/thor.py` |
| **PROMETEU** | Multiverso | **Oráculo What-If:** simulação de 4 cenários futuros com custos FinOps, SLO e aversão a risco | `pantheon_agents/prometeu.py` |
| **LOKI** | Multiverso | **Chaos & Red-Team:** bateria adversarial em sombra (`safe_mode=True`) contra Heimdall/Mercúrio/PERSEU/ATLAS + `inject_fault` | `pantheon_agents/loki.py` |
| **ODISSEU** | Multiverso | **Estrategista DAG:** `assemble_squad`, ordenação topológica Kahn (`plan_mission`) e execução multi-estágio | `pantheon_agents/odisseu.py` |
| **ARIADNE** | Multiverso | **Linhagem Causal:** rastreamento `correlation_id`, causa-raiz de dead-letters, ciclos (Tarjan+BFS) e Mermaid seguro | `pantheon_agents/ariadne.py` |
| **APOLO** | Multiverso | **Visão Espectral:** inspeção binária offline (PNG/JPEG/GIF/BMP/WebP/SVG), anti-XSS/XXE/polyglot e OCR/VLM plugáveis | `pantheon_agents/apolo.py` |
| **PROTEU** | Multiverso | **Adaptador Polimórfico:** tradução bidirecional de contratos do ecossistema ↔ `PantheonEvent` com duplo gate Heimdall | `pantheon_agents/proteu.py` |
| **DELFOS** | Multiverso | **Oráculo Federado:** busca isolada por tenant em Markdown/ADR + MNEMOS + fontes customizadas com citações | `pantheon_agents/delfos.py` |
| **FÊNIX** | Multiverso | **Disaster Recovery:** snapshots `sqlite3.backup()` + SHA-256, verificação `PRAGMA` read-only e restauração atômica | `pantheon_agents/fenix.py` |
| **HEFESTO** *(AI Agent CLI)* | Build-Time (`:8787`) | **Mãos / Forja:** engenharia orientada a contrato (`stack`, `scan`, `plan`, `build`/`run`, `audit`/`rollback`) e auditoria do `EvolutionMesh` | `C:\Users\Ian Santos\Desktop\VSCODE\penta-spec-cli` (`penta-spec` / `pantheon-spec`) |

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
