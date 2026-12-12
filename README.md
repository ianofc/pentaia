# 🏛️ Pantheon IO — Ecossistema Multi-Agente de Inteligência & Segurança

> *(Anteriormente **PentaIA** — renomeado para **Pantheon IO** após evoluir dos 5 pilares de Runtime para 8 agentes + Malha de Auto-Evolução Segura `EvolutionMesh` + Command Deck Aurora Glass.)*

<div align="center">

**Um ecossistema multi-agente desacoplado de inteligência, percepção espectral, triagem neural, barramento assíncrono, segurança Zero-Trust e auto-evolução controlada.**

[![Python](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.100+-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Docker](https://img.shields.io/badge/Docker-Ready-2496ED?logo=docker&logoColor=white)](https://www.docker.com/)

</div>

---

## 📖 Sumário

- [Visão Geral](#-visão-geral)
- [Os 5 Pilares do Ecossistema](#-os-5-pilares-do-ecossistema)
  - [Heimdall (Segurança)](#1-heimdall-segurança)
  - [Mercurio (Hub de Distribuição)](#2-mercurio-hub-de-distribuição)
  - [Iris (Extração e Varredura)](#3-iris-extração-e-varredura)
  - [Tas (Tendências e Recomendações)](#4-tas-tendências-e-recomendações)
  - [Zios (Monitoramento Proativo)](#5-zios-monitoramento-proativo)
- [Arquitetura & Tecnologias](#-arquitetura--tecnologias)
- [Estrutura de Pastas](#-estrutura-de-pastas)
- [Como Executar Localmente](#-como-executar-localmente)
- [Diretrizes de Manutenção do Projeto](#-diretrizes-de-manutenção-do-projeto)

---

## 🌟 Visão Geral

O **PentaIA** (também conhecido como ecossistema **LYV**) é uma arquitetura de microsserviços escalável desenvolvida pelo **IO Santos Group**. 

Ele foi projetado para atuar como uma infraestrutura centralizada que orquestra a coleta de dados externos, análise de tendências, distribuição de eventos em tempo real e segurança robusta "secure-by-default". O nome "Penta" faz referência aos seus 5 nós principais que operam em conjunto para entregar inteligência contínua com baixa latência e alta tolerância a falhas.

---

## 🚀 Os 5 Pilares do Ecossistema

Na arquitetura universal da **PentaIA**, os cinco pilares operam como um sistema nervoso integrado capaz de sustentar qualquer produto do ecossistema — seja o **Hemera OS**, o **Lyv**, o **RPG Histórico**, ferramentas internas como o `spec_scanner.py` ou soluções corporativas da **IO Santos Group**.

| Módulo | Papel no Fluxo de Projetos | Responsabilidade Técnica |
| --- | --- | --- |
| **ZIOS** *(Núcleo Cognitivo e Observacional)* | **Orquestração, raciocínio e proatividade** | Atua como o cérebro central (evoluído do IO ConscIOs). Observa o estado do projeto, interpreta intenções do usuário ou desenvolvedor, cruza dados históricos com o contexto atual e toma decisões proativas (sugerir refatorações, gerar planos em `PROJECT_SPEC.md`/`MVP_PLAN.md`, responder consultas complexas e coordenar os demais agentes). |
| **TAS** *(Thalamus, Accubens, SARA)* | **Triagem, motivação/priorização e memória** | Divide-se em três subfunções neuro-inspiradas: **Thalamus** (roteia e filtra estímulos/requisições para o subsistema certo), **Accubens** (sistema de recompensa, gamificação, métricas de engajamento e priorização de tarefas de alto impacto) e **SARA** (sistema de ativação e atenção, mantendo o foco no que é crítico e consolidando a memória de curto e longo prazo/RAG). |
| **IRIS** *(Scanner Interno e Externo)* | **Percepção, indexação e descoberta** | Funciona como os olhos do ecossistema. **Internamente**, varre repositórios Git, árvores de arquivos, bancos de dados, logs e documentos do projeto para manter o mapa técnico atualizado. **Externamente**, monitora fontes como grupos de WhatsApp, APIs, documentações, repositórios públicos e tendências, extraindo artefatos úteis e transformando dados brutos em conhecimento estruturado. |
| **Mercúrio** *(Mensageiro e Barramento de Eventos)* | **Comunicação assíncrona, webhooks e integração** | É o sistema circulatório de dados. Gerencia filas de mensagens, *event buses* (Pub/Sub), webhooks e protocolos de comunicação entre microserviços internos e canais externos (WhatsApp, e-mail, notificações push, interfaces do usuário), garantindo que a informação entregue pela IRIS ou decidida pelo ZIOS chegue ao destino sem perda de pacotes. |
| **Heimdall** *(Guardião e Segurança)* | **Proteção, governança, criptografia e CRUD** | Atua como a camada de defesa e integridade. Controla autenticação, autorização (RBAC), criptografia de ponta a ponta, sanitização de PII (dados pessoais/LGPD), backups automáticos antes de alterações de código e validação estrita de operações CRUD no banco de dados, bloqueando injeções, vazamentos ou modificações destrutivas. |

### 🔄 Ciclo de Vida de uma Ação na PentaIA (Fluxo Padrão)

1. **Percepção (`IRIS`):** Detecta um novo evento (um *commit* no repositório, uma mensagem relevante num grupo, um erro em produção ou uma demanda do usuário).
2. **Blindagem (`Heimdall`):** Valida a origem, remove dados sensíveis e verifica permissões de leitura/escrita antes de permitir a entrada no núcleo.
3. **Transporte (`Mercúrio`):** Encaminha o evento padronizado pelo barramento interno até o núcleo de processamento.
4. **Triagem e Priorização (`TAS`):** O *Thalamus* direciona o pacote, o *SARA* aciona o nível de urgência e o *Accubens* define o peso/prioridade da ação dentro do contexto do projeto.
5. **Decisão e Execução (`ZIOS`):** Processa o contexto completo, formula a solução ou resposta e dispara comandos de volta via **Mercúrio** (sob supervisão do **Heimdall**) para atualizar o sistema ou notificar você.

---

### 1. 🛡️ Heimdall (Segurança)
A fundação de segurança do ecossistema. Funciona como um middleware plugável (FastAPI/Starlette) que protege e audita todos os acessos.
- **Controle de Acesso:** Login/registro e validação de tokens.
- **Defesa Ativa:** Rate limiter de janela deslizante e bloqueio de IPs/redes suspeitas.
- **Auditoria e Privacidade:** Log de eventos com mascaramento automático de dados sensíveis.
- **Telemetria:** Endpoints de saúde e status de integridade.

### 2. 🛰️ Mercurio (Hub de Distribuição)
O serviço de ponte e distribuição de dados em tempo real.
- **Bundles Dinâmicos:** Consolida dados de múltiplas fontes (ZIOS, TAS, IRIS) para entrega otimizada aos clientes.
- **Broadcasting:** Roteamento de eventos e fallback automático caso serviços adjacentes falhem.
- **Integração de Segurança:** Consulta constante de integridade junto ao Heimdall e Zios.

### 3. 👁️ Iris (Extração e Varredura)
O motor de coleta de dados e *scrapping*.
- **Varreduras:** Busca de dados estruturados e não-estruturados externos.
- **Integrações Específicas:** Inclui a API de Notícias do G1, utilizando Selenium e web scraping em Python.

### 4. 📈 Tas (Tendências e Recomendações)
O motor analítico para recomendação.
- **Tendências:** Processa os dados recebidos para extrair tópicos em alta, hashtags e volume de discussões.
- **Sinergia:** O Mercurio consome ativamente a API do Tas (`/api/v1/recommend/trends`) para enriquecer a experiência do usuário.

### 5. ⚙️ Zios (Monitoramento Proativo)
O cérebro backend focado em operação inteligente e estabilidade.
- Trabalha ao lado do Heimdall (através de rotas como `/v1/proactive/heimdall/check`) para garantir que tudo opere dentro das políticas de segurança.
- Gerencia o processamento mais pesado de inteligência do ecossistema.

---

## 🛠️ Arquitetura & Tecnologias

A stack centraliza Python moderno para IA, velocidade e segurança.

- **Backend Core:** Python 3.11+
- **Framework Web:** FastAPI (com uvicorn e Starlette)
- **Scraping / Crawling:** Selenium, Beautiful Soup 4, Requests
- **Segurança:** Políticas de Redação de Logs, Rate Limiting nativo
- **Infraestrutura:** Docker e Docker Compose para orquestração local

---

## 📁 Estrutura de Pastas

```text
pentaia/
├── heimdall/             # Core de Segurança e Middleware
├── iris/                 # Motor de Scraping (ex: Notícias G1)
├── mercurio/             # Hub de Distribuição (API Gateway / Bridge)
├── tas/                  # Motor de Recomendações e Trends
└── zios/                 # Backend de Monitoramento e Lógica de IA
```

---

## 💻 Como Executar Localmente

### Pré-requisitos

- [Docker](https://www.docker.com/) e Docker Compose
- [Python 3.11+](https://www.python.org/)

### Executando com Docker Compose (Recomendado)

Cada microsserviço possui configurações para ser executado via container. Para levantar todo o ecossistema ou um nó específico (ex: Mercurio):

```bash
docker-compose up --build
```
*(Consulte os READMEs individuais de cada pasta para comandos específicos, como `docker compose up --build mercurio` ou executar a API do Iris localmente).*

---

## 📌 Diretrizes de Manutenção do Projeto

> [!IMPORTANT]
> **Arquitetura Desacoplada:**
> Cada microsserviço (Heimdall, Iris, Mercurio, Tas, Zios) deve manter sua independência funcional. Modificações nos contratos de API devem ser comunicadas a todos os nós que dependem da informação, especialmente ao **Mercurio**, que atua como o agregador central.

---

<div align="center">
Desenvolvido por <b>IO Santos Group</b> para o ecossistema <b>LYV</b>.
</div>
