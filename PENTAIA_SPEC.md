# PENTAIA_SPEC — Especificação Arquitetural Universal & Contratos de Integração

> **Documento Canônico do Ecossistema IO Santos Group / MultiVerso IO**  
> Formaliza os 5 pilares cognitivos e operacionais da **PentaIA**, a fronteira validada com o **AI Agent CLI (`penta-spec-cli`)**, o ciclo de vida padrão de eventos, o contrato JSON Schema do barramento **Mercúrio**, as interfaces Python (`Protocol`) e a árvore padrão de diretórios.

---

## 1. Visão & Escopo Universal

A **PentaIA** opera como um **sistema nervoso integrado em Runtime** capaz de sustentar qualquer produto do ecossistema — incluindo **Hemera OS**, **Lyv**, **RPG Histórico**, ferramentas internas e soluções corporativas da **IO Santos Group** — sem misturar regras de domínio dos produtos no núcleo de inteligência.

- **Stack oficial do núcleo (`pentaia`):** Python 3.11+ / FastAPI / Pydantic v2 / Uvicorn / `google-genai` / `httpx`.
- **Portas padrão dos serviços HTTP:**
  - `tas`: `8001`
  - `zios`: `8002`
  - `iris`: `8003`
  - `mercurio`: `8004`
  - `heimdall`: biblioteca/middleware plugável embarcado em todos os nós HTTP e no barramento `mercurio/bus.py`.

---

## 2. Os Cinco Pilares Cognitivos e Operacionais

| Módulo | Papel no Fluxo de Projetos | Responsabilidade Técnica | Estado Real no Repositório |
| :--- | :--- | :--- | :--- |
| **ZIOS** *(Núcleo Cognitivo e Observacional)* | **Orquestração, raciocínio e proatividade** | Cérebro central (evoluído do IO ConscIOs). Observa o estado do projeto, interpreta intenções do usuário/desenvolvedor, cruza histórico com contexto atual, toma decisões proativas e coordena os demais pilares. | **Implementado** (`zios/main.py`, `zios/core/{brain,memory,coding,safety}.py`, porta `8002`). Memória SQLite local ativa; integração de eventos assíncronos via `mercurio/bus.py` disponível por protocolo. |
| **TAS** *(Thalamus, Accubens, SARA)* | **Triagem, motivação/priorização e memória** | **Thalamus** (roteia e filtra estímulos/requisições), **Accubens** (recompensa, gamificação, engajamento e priorização de impacto) e **SARA** (ativação, atenção ao que é crítico e memória curto/longo prazo / RAG). | **Implementado** (`tas/app/engines/{thalamus,sara,accumbens}/`, `tas/app/services/recommendation_service.py`, porta `8001`, carregamento lazy offline). Unificação final de `tas/main.py` com `tas/app/main.py`: `[PENDENTE / NÃO IMPLEMENTADO]`. |
| **IRIS** *(Scanner Interno e Externo)* | **Percepção, indexação e descoberta** | Olhos do ecossistema. **Internamente**, observa eventos de repositórios, bancos, logs e documentos. **Externamente**, coleta tendências, feeds, APIs, notícias e canais configurados, estruturando conhecimento útil. | **Implementado (externo)** (`iris/main.py`, `iris/core/sattr_logic.py`, `iris/collectors/`, porta `8003`). Coletores WhatsApp/Git webhooks em runtime: `[PENDENTE / NÃO IMPLEMENTADO]`. *(Varredura estática de código-fonte em build-time pertence ao `penta-spec-cli`.)* |
| **Mercúrio** *(Mensageiro e Barramento de Eventos)* | **Comunicação assíncrona, webhooks e integração** | Sistema circulatório de dados. Gerencia o barramento Pub/Sub assíncrono (`mercurio/bus.py`), agregação resiliente de bundles com circuit breaker (`mercurio/main.py`), webhooks e entrega a canais externos sem perda de pacotes. | **Implementado** (`mercurio/main.py`, `mercurio/bus.py`, `mercurio/core/config.py`, porta `8004`). Backend distribuído Redis Pub/Sub real e conectores WhatsApp/e-mail/push em `mercurio/core/broadcaster.py`: `[PENDENTE / NÃO IMPLEMENTADO]`. |
| **Heimdall** *(Guardião e Segurança)* | **Proteção, governança, criptografia e CRUD** | Defesa e integridade Zero-Trust. Controla autenticação, RBAC, rate limit, CIDR blocklist, sanitização de PII/LGPD e segredos (`heimdall/sanitizer.py`), auditoria redigida (`heimdall/audit.py`), headers CHRONOS e validação de operações CRUD. | **Implementado** (`heimdall/{middleware,auth,rate_limit,threats,integrity,audit,sanitization,sanitizer,integration}.py`). Rate limit/auditoria distribuídos em Redis e criptografia KMS: `[PENDENTE / NÃO IMPLEMENTADO]`. |

---

## 3. Onde Entra o AI Agent CLI (`penta-spec-cli`) — Validação Arquitetural

> **Regra de Ouro (ver [ECOSYSTEM_ARCHITECTURE.md](ECOSYSTEM_ARCHITECTURE.md)):**  
> A **PentaIA** (`MultiVerso IO/pentaia`) é a camada de **Runtime** (opera o software e a experiência do usuário).  
> O **AI Agent CLI** (`C:\Users\Ian Santos\Desktop\VSCODE\penta-spec-cli`, v2.0.0, comando global `penta-spec`) é a camada de **Build-Time & Governança de Código** (escreve, testa, audita e reverte código-fonte).

O `penta-spec-cli` **não é um 6º pilar dentro de `pentaia/`** e não deve ser duplicado neste repositório. Ele entra em **três pontos exatos e complementares** do ciclo de engenharia:

1. **Bootstrap & Evolução Orientada a Contrato (Desenvolvedor → `penta-spec-cli` → qualquer repo):**
   - Mapeia repositórios locais ou GitHub (`penta-spec scan` → `PROJECT_SPEC.md`), planeja tarefas atômicas (`penta-spec plan` → `MVP_PLAN.md`), executa edições cirúrgicas com backup/rollback (`build`/`run`), gera testes (`qa`), persiste ADRs (`memory`) e calcula o score de saúde (`doctor`).
2. **Ponte de Auto-Evolução Segura em Runtime (`ZIOS` → `penta-spec-cli`):**
   - Quando o **ZIOS** (`zios/core/coding.py` · `ZiosSelfCoder`) propõe criar ou evoluir um script em runtime, ele **delega obrigatoriamente** a auditoria estática Zero-Trust ao pacote global `penta-spec-cli` (`spec_scanner.run_static_checks`) somada à defesa AST local antes de permitir qualquer execução com timeout em `sandbox/runtime/evolutions/`.
3. **Governança Visual Multi-Projeto (`io_hub :8888` → `penta-spec-cli`):**
   - O Control Plane (`io_hub`) aciona o `penta-spec-cli` para auditar, pontuar (`CHRONOS`) e aprovar evoluções nos 4 pilares e nos produtos consumidores.

### Mapeamento 1-para-1 (Runtime vs. Build-Time)

| Conceito | Na PentaIA (`Runtime`) | No `penta-spec-cli` (`Build-Time`) |
| :--- | :--- | :--- |
| **IRIS** | Percepção de tendências, APIs e eventos operacionais (`:8003`) | Scanner estático de código/manifestos (`scan` → `PROJECT_SPEC.md`) |
| **ZIOS** | Núcleo cognitivo proativo, chat e orquestração (`:8002`) | Arquiteto de tarefas atômicas (`plan` → `MVP_PLAN.md`) |
| **Heimdall** | Middleware HTTP, RBAC, PII/LGPD (`sanitizer.py`), CRUD guard | Auditor estático Zero-Trust v2, Light Mode, AST & `rollback` |
| **Mercúrio** | Hub agregador + Event Bus Pub/Sub (`:8004`, `mercurio/bus.py`) | API headless local (`serve :8787`) consumida pelo `io_hub` |
| **TAS** | Triagem (Thalamus), Priorização (Accubens), Atenção/RAG (SARA) (`:8001`) | Seletor de stack (`stack`: Python / Node.js / Java) |
| **ATENA / MNEMOS / CHRONOS** | Suítes `*/tests/`, SQLite `zios/core/memory.py`, headers `X-Correlation-ID` | Subcomandos `qa`, `memory` (`.penta_memory/`) e `doctor` |

---

## 4. Ciclo de Vida Padrão de uma Ação na PentaIA

```text
[1. IRIS] ──(evento bruto)──▶ [2. HEIMDALL] ──(PII/segredos redigidos + RBAC/CRUD ok)──▶ [3. MERCÚRIO (bus.py)]
                                                                                                 │
                                                                                         (Pub/Sub + Correlation-ID)
                                                                                                 ▼
[5. ZIOS] ◀──(pacote priorizado: Thalamus/SARA/Accubens)────────────────────────────────── [4. TAS]
   │
   ├──(ação operacional / resposta)──▶ [MERCÚRIO] ──▶ [HEIMDALL] ──▶ Produto (Hemera / Lyv / RPG / Webhook)
   │
   └──(auto-evolução de código)──────▶ [ZiosSelfCoder] ──▶ [penta-spec-cli (Heimdall v2 + AST)] ──▶ sandbox/evolutions/
```

1. **Percepção (`IRIS`):** Detecta um evento (tendência externa, webhook, commit, erro em produção ou demanda do usuário) e monta o payload inicial.
2. **Blindagem (`Heimdall`):** Valida origem/permissões, aplica sanitização PII/LGPD e redação de segredos (`heimdall/sanitizer.py`) e bloqueia payloads SQLi/NoSQLi/destrutivos antes da entrada no núcleo.
3. **Transporte (`Mercúrio`):** Encaminha o envelope `PentaEvent` padronizado pelo barramento assíncrono (`mercurio/bus.py`) preservando `correlation_id` e isolando falhas em `dead_letters`.
4. **Triagem e Priorização (`TAS`):** *Thalamus* filtra e roteia o estímulo, *SARA* avalia urgência/contexto de memória e *Accubens* define prioridade/recompensa dentro do projeto.
5. **Decisão e Execução (`ZIOS`):** Processa o contexto consolidado, formula a resposta ou comando e devolve a ação via **Mercúrio** sob supervisão do **Heimdall**. Caso exija gerar/alterar código, delega a auditoria ao **`penta-spec-cli`**.

---

## 5. Contrato do Barramento de Eventos (JSON Schema)

Todos os eventos publicados no `mercurio/bus.py` obedecem ao envelope canônico **`PentaEvent`** (alinhado com `mercurio.bus.get_event_json_schema()`):

### Convenção de Tópicos
- `iris.<dominio>.<acao>` (ex.: `iris.trends.detected`, `iris.repo.commit`)
- `heimdall.<categoria>.<acao>` (ex.: `heimdall.pii.redacted`, `heimdall.crud.blocked`)
- `tas.<estagio>.<acao>` (ex.: `tas.thalamus.routed`, `tas.accubens.prioritized`)
- `zios.<dominio>.<acao>` (ex.: `zios.decision.created`, `zios.evolution.proposed`)
- `mercurio.<canal>.<acao>` (ex.: `mercurio.webhook.dispatched`, `mercurio.bundle.updated`)
- `cli.<agente>.<acao>` (ex.: `cli.heimdall.audited`, `cli.chronos.reported`)

### JSON Schema (Draft 2020-12)

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "https://iosantos.group/schemas/pentaia/penta-event.v1.json",
  "title": "PentaEvent",
  "type": "object",
  "additionalProperties": false,
  "required": [
    "event_id",
    "correlation_id",
    "timestamp",
    "source",
    "topic",
    "priority",
    "project_id",
    "payload",
    "security"
  ],
  "properties": {
    "event_id": {
      "type": "string",
      "format": "uuid",
      "description": "Identificador único do evento."
    },
    "correlation_id": {
      "type": "string",
      "minLength": 8,
      "description": "ID distribuído propagado no header X-Correlation-ID (CHRONOS)."
    },
    "timestamp": {
      "type": "string",
      "format": "date-time",
      "description": "Timestamp UTC em formato ISO 8601."
    },
    "source": {
      "type": "string",
      "enum": ["iris", "heimdall", "mercurio", "tas", "zios", "penta-spec-cli", "external"]
    },
    "target": {
      "type": ["string", "null"],
      "enum": ["iris", "heimdall", "mercurio", "tas", "zios", "penta-spec-cli", "external", null]
    },
    "topic": {
      "type": "string",
      "pattern": "^[a-z0-9_]+(\\.[a-z0-9_-]+)+$",
      "description": "Tópico hierárquico separado por pontos."
    },
    "priority": {
      "type": "string",
      "enum": ["low", "normal", "high", "critical"],
      "default": "normal"
    },
    "project_id": {
      "type": "string",
      "minLength": 1,
      "description": "Identificador do produto/tenant (ex.: pentaia, hemera-os, lyv, rpg-historico)."
    },
    "payload": {
      "type": "object",
      "description": "Corpo sanitizado do evento."
    },
    "security": {
      "type": "object",
      "additionalProperties": false,
      "required": ["heimdall_verified", "pii_redacted", "sanitized_fields"],
      "properties": {
        "heimdall_verified": { "type": "boolean" },
        "pii_redacted": { "type": "boolean" },
        "sanitized_fields": {
          "type": "array",
          "items": { "type": "string" }
        }
      }
    },
    "metadata": {
      "type": "object",
      "default": {}
    }
  }
}
```

---

## 6. Interfaces de Integração em Python (`Protocol`)

As interfaces formais garantem baixo acoplamento entre os 5 pilares e a ponte Build-Time:

```python
from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any, Literal, Protocol, runtime_checkable


@runtime_checkable
class IrisScannerProtocol(Protocol):
    """Pilar 1 (Percepção): coleta e estrutura sinais internos ou externos."""

    async def scan(self, scope: str, *, project_id: str) -> dict[str, Any]: ...


@runtime_checkable
class HeimdallSanitizerProtocol(Protocol):
    """Pilar 2 (Blindagem): sanitiza PII/segredos e valida operações CRUD."""

    def sanitize_text(self, text: str) -> tuple[str, list[str]]: ...

    def sanitize_payload(
        self,
        payload: dict[str, Any],
        *,
        extra_sensitive_fields: set[str] | None = None,
    ) -> Any: ...

    def validate_crud_operation(
        self,
        operation: Literal["CREATE", "READ", "UPDATE", "DELETE"],
        resource: str,
        payload: dict[str, Any] | None = None,
        *,
        actor_role: str = "service",
        allow_destructive: bool = False,
    ) -> Any: ...


@runtime_checkable
class MercurioBusProtocol(Protocol):
    """Pilar 3 (Transporte): barramento assíncrono Pub/Sub com gate Heimdall."""

    def subscribe(
        self,
        topic_pattern: str,
        handler: Callable[[Any], Awaitable[None] | None],
    ) -> str: ...

    def unsubscribe(self, subscription_id: str) -> bool: ...

    async def publish(self, event: Any) -> Any: ...


@runtime_checkable
class TasTriageProtocol(Protocol):
    """Pilar 4 (Triagem & Priorização): Thalamus + SARA + Accubens."""

    async def triage(self, event: Any) -> dict[str, Any]: ...


@runtime_checkable
class ZiosBrainProtocol(Protocol):
    """Pilar 5 (Cognição & Execução): raciocínio proativo e orquestração."""

    async def decide(self, context: dict[str, Any]) -> dict[str, Any]: ...


@runtime_checkable
class BuildTimeAuditorProtocol(Protocol):
    """Ponte oficial para o AI Agent CLI (penta-spec-cli) em auto-evolução."""

    def audit_script(self, rel_file: str) -> dict[str, Any]: ...
```

- Implementações concretas disponíveis neste repositório:
  - `HeimdallSanitizer` em [`heimdall/sanitizer.py`](heimdall/sanitizer.py)
  - `MercurioEventBus` e `PentaEvent` em [`mercurio/bus.py`](mercurio/bus.py)
  - `ZiosSelfCoder` (implementando `BuildTimeAuditorProtocol`) em [`zios/core/coding.py`](zios/core/coding.py)

---

## 7. Estrutura Padrão de Diretórios

### 7.1 Núcleo Runtime (`pentaia`)

```text
pentaia/
├── PENTAIA_SPEC.md            # Esta especificação universal (contratos, schemas, protocolos)
├── PROJECT_SPEC.md            # Contrato técnico real do repositório PentaIA
├── ECOSYSTEM_ARCHITECTURE.md  # Fronteiras Runtime vs. Build-Time vs. Control Plane vs. Produtos
├── MVP_PLAN.md                # Tarefas atômicas de evolução
├── pyproject.toml             # Configuração unificada de pytest (pythonpath = ["."])
├── .gitignore                 # Bloqueia .env, *.db, *.backup, __pycache__, .penta_memory
├── heimdall/                  # Guardião Zero-Trust (middleware, auth, rate_limit, threats, audit, sanitization, sanitizer)
│   ├── sanitizer.py           # Sanitização LGPD/PII, redação de segredos e guarda CRUD
│   └── tests/
├── iris/                      # Nó de percepção & coleta SATTR (:8003)
│   ├── main.py
│   ├── core/
│   ├── collectors/
│   └── tests/
├── mercurio/                  # Mensageiro, Hub agregador & Event Bus (:8004)
│   ├── main.py
│   ├── bus.py                 # Barramento Pub/Sub assíncrono + contrato PentaEvent + gate Heimdall
│   ├── core/
│   └── tests/
├── tas/                       # Motor Thalamus / SARA / Accubens (:8001)
│   ├── main.py
│   ├── app/engines/{thalamus,sara,accubens}/
│   └── tests/
└── zios/                      # Núcleo cognitivo proativo (:8002)
    ├── main.py
    ├── core/{brain,memory,coding,safety,resonance,zios}.py
    └── tests/
```

### 7.2 Padrão para Produtos Consumidores (Hemera OS, Lyv, RPG Histórico, Clientes)

```text
<produto-repo>/
├── PROJECT_SPEC.md            # Contrato técnico do produto (gerado via penta-spec scan)
├── MVP_PLAN.md                # Plano atômico (gerado via penta-spec plan)
├── src/
│   ├── domain/                # 100% regras de domínio do produto
│   ├── adapters/
│   │   └── pentaiaClient.*    # BFF Adapter HTTP/Event para ZIOS, TAS, Mercúrio (com fallback offline)
│   └── ui/                    # Tema Claro estrito (Light Mode / High Contrast / Aurora Glass)
└── tests/                     # Suíte determinística ATENA
```

---

## 8. Hard Constraints & Critério de Pronto (DoD)

1. **Zero-Trust:** proibido CORS wildcard (`*`) combinado com credenciais habilitadas; proibido versionar `.env`, `*.db`, `*.backup` ou segredos hardcoded; todo serviço HTTP anexa `attach_heimdall()`.
2. **PII / LGPD no barramento:** todo `PentaEvent` publicado no `MercurioEventBus` passa obrigatoriamente pelo `HeimdallSanitizer` antes da entrega aos subscribers.
3. **Auto-evolução segura:** nenhum código gerado pelo ZIOS executa sem auditoria prévia do `penta-spec-cli` (Heimdall v2) + sandbox AST com timeout.
4. **Interface visual:** qualquer painel ou UI segue estritamente **Tema Claro (Light Mode / High Contrast / Aurora Glass)**, sem dark mode nem marcas de plataformas geradoras terceiras.
5. **DoD de validação:** `python -m pytest -v` 100% verde + `penta-spec doctor -p .` com `0 CRITICAL`, `0 WARNING` e score >= `90/100`.
