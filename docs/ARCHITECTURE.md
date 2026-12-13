# Arquitetura Técnica — pantheon-io

> **Versão:** `2.0.0` | **Stack Principal:** `Python`

## 1. Visão Topológica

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

## 2. Responsabilidade dos Módulos

### `docs/`
- **Arquivos mapeados:** 7
- **Container próprio (Dockerfile):** Não
- **Propósito identificado:** Módulo `docs`

### `frontend/`
- **Arquivos mapeados:** 6
- **Container próprio (Dockerfile):** Sim
- **Propósito identificado:** Pacote de interface web Aurora Glass (Light Mode) da PentaIA.

### `heimdall/`
- **Arquivos mapeados:** 20
- **Container próprio (Dockerfile):** Não
- **Propósito identificado:** Heimdall: camada central de segurança para Lyv e projetos relacionados.

### `io_conscios/`
- **Arquivos mapeados:** 22
- **Container próprio (Dockerfile):** Sim
- **Propósito identificado:** Módulo `io_conscios`

### `iris/`
- **Arquivos mapeados:** 25
- **Container próprio (Dockerfile):** Sim
- **Propósito identificado:** Módulo `iris`

### `mercurio/`
- **Arquivos mapeados:** 12
- **Container próprio (Dockerfile):** Sim
- **Propósito identificado:** 🛰️ Mercurio (Hub de Distribuição PentaIA)

### `pantheon_agents/`
- **Arquivos mapeados:** 40
- **Container próprio (Dockerfile):** Não
- **Propósito identificado:** Pacote oficial dos 16 agentes especializados do **Pantheon IO** (26 agentes no ecossistema total).

### `tas/`
- **Arquivos mapeados:** 42
- **Container próprio (Dockerfile):** Sim
- **Propósito identificado:** TAS - Thalamus Accumbens SARA System

### `tests/`
- **Arquivos mapeados:** 2
- **Container próprio (Dockerfile):** Não
- **Propósito identificado:** Módulo `tests`

### `zios/`
- **Arquivos mapeados:** 59
- **Container próprio (Dockerfile):** Sim
- **Propósito identificado:** ZIOS - Proactive Intelligence

## 3. Superfícies de Integração

- **Rotas HTTP mapeadas:** 40
- **Subcomandos CLI mapeados:** 0
- **Variáveis de ambiente detectadas:** 40

*Mantido pelo Agente CLIO (`Pantheon IO · penta-spec-cli`).*
