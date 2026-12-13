# 🏛️ Arquitetura do Ecossistema Pantheon IO

> **Documento Técnico de Arquitetura** — Baseado integralmente na árvore real de módulos de `pantheon-io` v2.0.0 (`26 agentes`, `104/104 funções`, `203 testes`).

---

## 1. Visão Sistêmica: O Organismo Vivo de 26 Agentes

O **Pantheon IO** desacopla completamente a camada de inteligência/segurança dos produtos de negócio (**Hemera OS**, **Lyv**, **RPG Histórico**, **IO Hub** e clientes corporativos). Cada agente possui responsabilidade única, contrato estrito em Python (`@runtime_checkable Protocol` + Pydantic v2 `extra="forbid"`), blindagem Zero-Trust (**Heimdall**) e comunicação assíncrona via barramento (**Mercúrio**).

```mermaid
flowchart TD
    subgraph EXT["Canais & Produtos (Multi-Tenant)"]
        P1["Hemera OS / Lyv / RPG"]
        P2["WhatsApp / GitHub / Webhooks"]
        UI["Command Deck (:8080 · Light Mode)"]
    end

    subgraph CORE["5 Pilares de Runtime (pantheon-io)"]
        IRIS["IRIS (:8003)<br/>Olhos · Webhooks HMAC · Scheduler"]
        HEIMDALL["HEIMDALL (Lib/MW)<br/>Zero-Trust · PII/LGPD · JWT/RBAC · CRUD"]
        MERCURIO["MERCÚRIO (:8004 + bus.py)<br/>EventBus Pub/Sub · Redis · Broadcaster"]
        TAS["TAS (:8001)<br/>Thalamus · SARA · Accubens"]
        ZIOS["ZIOS (:8002)<br/>Companheiro AoE · Decisão · EvolutionMesh"]
    end

    subgraph TRANS["4 Transversais Originais"]
        ATENA["ATENA (QA/Testes)"]
        MNEMOS["MNEMOS (SQLite + Vetores)"]
        CHRONOS["CHRONOS (Tracing + FinOps)"]
        CLIO["CLIO (Docs Markdown)"]
    end

    subgraph SPEC["16 Agentes Especializados (pantheon_agents/)"]
        ORG["7 Órgãos Anatômicos<br/>ATLAS · TÊMIS · ORFEU · DEMÉTER<br/>HIPNOS · PERSEU · ARGOS"]
        AVG["5 Vingadores<br/>THOR · PROMETEU · LOKI<br/>ODISSEU · ARIADNE"]
        MV["4 Multiverso<br/>APOLO · PROTEU · DELFOS · FÊNIX"]
    end

    subgraph BUILD["Camada Build-Time (Desacoplada)"]
        HEFESTO["HEFESTO · penta-spec-cli (:8787)<br/>stack · scan · plan · run · audit · doctor · docs"]
    end

    P1 --> PROTEU_NODE["PROTEU / Webhooks"] --> IRIS
    P2 --> IRIS
    IRIS --> HEIMDALL --> MERCURIO
    MERCURIO --> TAS --> ZIOS
    ZIOS <--> MNEMOS
    ZIOS <--> CHRONOS
    ZIOS <--> ORG
    ZIOS <--> AVG
    ZIOS <--> MV
    UI <--> MERCURIO
    UI <--> ZIOS
    ZIOS -. "Auto-Evolução Auditada" .-> HEFESTO
    HEFESTO -. "Heimdall v2 + AST + Rollback" .-> ATENA
```

---

## 2. As 5 Camadas Arquiteturais

| Camada | Qtd | Módulos / Localização | Papel Estrutural |
| :--- | :---: | :--- | :--- |
| **1. Pilares de Runtime** | `5` | `zios/`, `tas/`, `iris/`, `mercurio/`, `heimdall/` | Fluxo vital contínuo: percepção → blindagem → transporte → triagem → decisão. |
| **2. Transversais Originais** | `4` | `zios/core/{memory,finops}.py`, `zios/db/vectors/`, `heimdall/middleware.py`, `penta-spec-cli/clio_docs.py` | Qualidade (**ATENA**), Memória (**MNEMOS**), Tempo/FinOps (**CHRONOS**) e Documentação (**CLIO**). |
| **3. Órgãos Anatômicos** | `7` | `pantheon_agents/{atlas,temis,orfeu,demeter,hipnos,perseu,argos}.py` | Infra/self-healing, governança ética, áudio/voz, ETL, sono/consolidação, ação externa e sensores táteis. |
| **4. Vingadores** | `5` | `pantheon_agents/{thor,prometeu,loki,odisseu,ariadne}.py` | Fan-out paralelo, simulação What-If, chaos/red-team, orquestração DAG e linhagem causal. |
| **5. Multiverso + Build-Time** | `4 + 1` | `pantheon_agents/{apolo,proteu,delfos,fenix}.py` + `penta-spec-cli` | Visão/mídia, adaptação polimórfica, oráculo federado, disaster recovery e forja Build-Time (**HEFESTO**). |

**Total validado em `agents_skeleton.py`:** `26 agentes` (`5 runtime_pillar` + `20 cross_cutting` + `1 build_time`) · `104/104 funções` implementadas (`0 pendentes`).

---

## 3. Fluxo Ponta a Ponta de um Evento (`PantheonMeshRuntime`)

A classe `PantheonMeshRuntime` em [`pantheon_bootstrap.py`](../pantheon_bootstrap.py) (com alias retrocompatível `PentaIAMeshRuntime`) inicializa e conecta todos os pilares, os 16 agentes especializados e o `EvolutionMesh`:

```mermaid
sequenceDiagram
    participant Ext as Canal Externo / Webhook
    participant IRIS as IRIS (IrisWebhookIngestor)
    participant HD as Heimdall (Sanitizer + Gate)
    participant BUS as Mercúrio (MercurioEventBus)
    participant TAS as TAS (Thalamus/SARA/Accubens)
    participant ZIOS as ZIOS (EventConsumer + MNEMOS)
    participant BC as Broadcaster (Mercúrio)

    Ext->>IRIS: Sinal bruto (assinatura HMAC-SHA256)
    IRIS->>HD: Validar ameaças (SQLi/NoSQLi/Traversal) + redigir PII
    alt Payload malicioso
        HD-->>BUS: Bloqueia e registra em dead_letters (403)
    else Payload limpo
        HD->>BUS: Publica PantheonEvent (X-Correlation-ID)
        BUS->>TAS: Entrega em iris.#
        TAS->>BUS: Publica tas.accubens.prioritized (score + prioridade)
        BUS->>ZIOS: Entrega evento priorizado
        ZIOS->>ZIOS: Registra em MNEMOS + formula decisão
        ZIOS->>BUS: Publica zios.decision.*
        BUS->>BC: Despacha para assinantes/webhooks com guarda SSRF
    end
```

---

## 4. Autonomia Progressiva do ZIOS (Estilo *Age of Empires* + TÊMIS)

O **ZIOS** foi projetado como um companheiro conversacional transparente — nunca uma caixa-preta invasiva — cuja autonomia é governada e persistida em SQLite pela **TÊMIS** (`pantheon_agents/temis.py`):

1. **`tutorial` (Chatbot Amigão):** guia interativo no estilo do tutorial de *Age of Empires 1 e 2*, explicando cada ação e sempre exigindo confirmação humana.
2. **`observer` (Aprendiz de Padrões):** observa escolhas recorrentes via **MNEMOS** + **TAS** e propõe recomendações contextualizadas.
3. **`autonomous_with_confirmation` (Decisões Auditáveis):** prepara e sugere decisões proativas que o usuário pode **observar**, **confirmar** ou **rejeitar**.
4. **`autonomous_trusted` (Autonomia Calibrada):** executa automaticamente apenas ações de baixo risco dentro do escopo aprovado; qualquer rejeição recalibra o score de confiança instantaneamente e ações críticas continuam protegidas por LGPD/Heimdall.

---

## 5. Malha de Auto-Evolução Segura (`EvolutionMesh`)

Implementada em [`zios/core/self_evolution.py`](../zios/core/self_evolution.py) cobrindo todos os **25 agentes/serviços de runtime e transversais**:

```text
observe(sinal) -> learn(MNEMOS SQLite + Vetores) -> detect_gap(threshold)
  -> self_implement(código proposto)
  -> audit(penta-spec-cli Heimdall v2 + AST Sandbox em ZiosSelfCoder)
  -> verify(ATENA sandbox com timeout)
  -> PROMOTE (grava versão + SHA-256 + backup prévio) OU ROLLBACK cirúrgico
```

- **Isolamento:** cada agente tem seu próprio diretório `sandbox/runtime/evolution/<service_name>/` com `capabilities/`, `backups/`, `mnemos_learning.db` e `capabilities_catalog.json`.
- **Zero-Trust:** imports perigosos (`os`, `subprocess`, `socket`, `eval`, `exec`, etc.) são bloqueados pela AST + Heimdall antes de qualquer execução.

---

## 6. Fronteira Runtime vs. Build-Time (`HEFESTO · penta-spec-cli`)

| Dimensão | **Pantheon IO (`pantheon-io`) — Runtime** | **HEFESTO (`penta-spec-cli`) — Build-Time** |
| :--- | :--- | :--- |
| **Localização** | `c:\Users\Ian Santos\Desktop\VSCODE\MultiVerso IO\pentaia` | `C:\Users\Ian Santos\Desktop\VSCODE\penta-spec-cli` |
| **Portas** | `:8001` (TAS), `:8002` (ZIOS), `:8003` (IRIS), `:8004` (Mercúrio), `:8080` (Command Deck) | `:8787` (`penta-spec serve`) |
| **Responsabilidade** | Operar produtos, eventos, decisões, memória, sensores, DR e auto-evolução controlada | Escolher stack (`stack`), mapear repos (`scan`), planejar (`plan`), construir/corrigir (`run`), auditar (`audit`), diagnosticar (`doctor`) e documentar (`docs`) |
| **Acoplamento** | Invoca `penta-spec-cli` como gate externo de auditoria no `EvolutionMesh` e no Command Deck (`/api/cli/*`) | Roda 100% independente mesmo se todos os serviços de runtime estiverem parados |

---

## 7. Topologia de Portas e Pacotes

```text
pentaia/
├── heimdall/          # Biblioteca & Middleware Zero-Trust (JWT, RBAC, PII/LGPD, CRUD, Rate Limit)
├── mercurio/          # Serviço :8004 + MercurioEventBus + RedisEventBusAdapter + Broadcaster
├── iris/              # Serviço :8003 + SATTR + Webhooks HMAC-SHA256 + Scheduler
├── tas/               # Serviço :8001 + Thalamus, SARA (embeddings lazy) e Accubens
├── zios/              # Serviço :8002 + Brain, Memory (MNEMOS), Vectors, FinOps (CHRONOS), EvolutionMesh
├── pantheon_agents/   # 16 agentes especializados + API FastAPI protegida pelo Heimdall
├── frontend/          # Pantheon IO Command Deck (:8080 · Aurora Glass Light Mode)
├── docs/              # Suíte completa de documentação técnica
├── tests/             # Testes E2E de malha (test_mesh_runtime.py) e matriz de contratos
├── agents_skeleton.py # Catálogo executável dos 26 agentes e 104 funções (validate_real_paths)
└── pantheon_bootstrap.py # PantheonMeshRuntime (bootstrap completo em 1 objeto)
```
