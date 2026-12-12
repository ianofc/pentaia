# ECOSYSTEM_ARCHITECTURE — Separação Oficial MultiVerso IO (**Pantheon IO**)

> **Lei de Ouro do Ecossistema:**
> - **Pantheon IO** *(anteriormente PentaIA)* cuida do **software, da malha de 8 agentes e da experiência do usuário** (*Runtime*).
> - **AI Agent CLI (`penta-spec-cli` / `pantheon-spec`)** cuida do **código e da auto-evolução segura** (*Build-Time*).
> - **Produtos (`hemera_workspace`, `LYV`, `RPG Histórico`, etc.)** cuidam do **domínio e interface final** do usuário.
> - **IO Hub (`io_hub`)** é a **sala de controle visual** (*Control Plane*) para operar os 92 projetos e governar evoluções.

---

## 1. Fronteiras Estritas dos 4 Repositórios

| Repositório | Caminho Oficial | Camada | Responsabilidade Exclusiva | Proibido Misturar Aqui |
| :--- | :--- | :--- | :--- | :--- |
| **`pentaia`** | `C:\Users\Ian Santos\Desktop\VSCODE\MultiVerso IO\pentaia` | **Runtime · IA & Experiência do Usuário** | Os 5 pilares de runtime em Python/FastAPI: **Heimdall** (escudo HTTP/Zero-Trust), **IRIS (`8003`)** (tendências externas SATTR), **TAS (`8001`)** (recomendação *Thalamus/SARA/Accumbens*), **Mercúrio (`8004`)** (gateway/bundles/circuit breaker) e **ZIOS (`8002`)** (assistente proativo multi-modo). Aprende com o usuário e **propõe** novos scripts/evoluções via `ZiosSelfCoder`. | Regras escolares do Hemera; scanner de repositórios; execução cega de código gerado sem auditoria do `penta-spec-cli`. |
| **`penta-spec-cli`** | `C:\Users\Ian Santos\Desktop\VSCODE\penta-spec-cli` | **Build-Time · Motor de Código & Auto-Evolução** | CLI headless (`penta-spec`) com 7 agentes de engenharia (**IRIS-Code**, **ZIOS-Architect**, **Construtor**, **ATENA QA**, **Heimdall Static/Security v2**, **MNEMOS ADRs**, **CHRONOS Doctor**). Escreve, testa, audita e reverte código **para o criador, para o IO Hub e pela PentaIA**. | Concorrer com o `io_hub` como painel visual principal; assumir responsabilidades de experiência do usuário final (chat/feed de runtime). |
| **`hemera_workspace`** | `C:\Users\Ian Santos\Downloads\hemera-react\hemera_workspace-main\hemera_workspace-main` | **Runtime · Produto Educacional (AVA + Escola)** | Domínio 100% escolar (Node.js 22 / TypeScript + React Aurora Glass Light Mode): Auth multi-tenant, Turmas, Alunos/Matrícula, Mural isolado, Chamada (`<75%`), Diário de Classe, Planos de Aula, Grade Horária, Média Ponderada, Boletim CSV, Carteirinha QR, Materiais e Sala de Aula. **Consome** a PentaIA via `pentaiaClient.ts` (BFF Adapter com fallback offline). | Reimplementar os motores internos do ZIOS/TAS/IRIS/Mercúrio como fonte de verdade; dark mode ou marcas Lovable. |
| **`io_hub`** | `C:\Users\Ian Santos\Desktop\VSCODE\io_hub` | **Control Plane · Vitrine & Governança (`:8888`)** | Interface única estilo Netflix (Aurora Glass Light Mode) listando os 4 pilares, repos locais/GitHub e os 92 projetos por complexidade. Dispara o `penta-spec-cli` em 1 clique (`Scan`, `Plan`, `Build/Auto-Fix`, `Audit`, `QA`, `Memory`, `Doctor`, `Rollback`) e governa evoluções da PentaIA. | Duplicar parsers/AST/lógica interna de auditoria de código (deve delegar ao `penta-spec-cli`); conter lógica escolar/social. |

---

## 2. Ciclo Fechado de Auto-Evolução Segura (PentaIA + AI Agent CLI)

```text
[1. RUNTIME — EXPERIÊNCIA DO USUÁRIO]
  Usuário (Hemera / LYV) ──▶ PentaIA (ZIOS :8002 · TAS :8001 · IRIS :8003 · Mercúrio :8004)
                                │
                                │  Aprende necessidade recorrente / falta de script
                                ▼
[2. BUILD-TIME — AUTO-EVOLUÇÃO DE CÓDIGO (delegada ao AI Agent CLI)]
  ZiosSelfCoder ──▶ penta-spec-cli (Heimdall v2 + ATENA QA + MNEMOS + Backup/Rollback)
                                │
                                │  Bloqueia qualquer código com violação CRITICAL
                                ▼
[3. CONTROL PLANE — GOVERNANÇA]
  IO Hub (:8888) exibe saúde (CHRONOS), auditoria e fila de evoluções aprovadas
```

---

## 3. Contrato de Integração Entre Camadas

1. **Hemera OS → PentaIA:** via `Hemera_OS/server/src/lib/pentaiaClient.ts` usando `PENTAIA_ZIOS_URL` (`http://127.0.0.1:8002`), `PENTAIA_TAS_URL` (`http://127.0.0.1:8001`) e `PENTAIA_MERCURIO_URL` (`http://127.0.0.1:8004`), com fallback local seguro quando o mesh estiver desligado.
2. **PentaIA (`ZiosSelfCoder`) → AI Agent CLI:** `zios/core/coding.py` nunca executa código gerado sem antes auditar via `penta-spec-cli` (Heimdall Static & Security v2) e registrar a evolução em `sandbox/evolutions/`.
3. **IO Hub → AI Agent CLI:** `io_hub/server.py` consome o pacote global `penta-spec-cli` (instalado via `pip install -e .`) e expõe controles 1-clique (`scan`, `plan`, `run`, `audit`, `qa`, `memory`, `doctor`, `rollback`, `architecture`).

---

## 4. Arquitetura Universal dos 5 Pilares da PentaIA (Sistema Nervoso Integrado)

Os cinco pilares sustentam qualquer produto do ecossistema (**Hemera OS**, **Lyv**, **RPG Histórico**, ferramentas internas como `spec_scanner.py` e soluções corporativas da **IO Santos Group**):

| Módulo | Papel no Fluxo de Projetos | Responsabilidade Técnica |
| :--- | :--- | :--- |
| **ZIOS** *(Núcleo Cognitivo e Observacional)* | **Orquestração, raciocínio e proatividade** | Cérebro central (evoluído do IO ConscIOs). Observa o estado do projeto, interpreta intenções, cruza histórico com contexto atual e toma decisões proativas (refatorações, planos em `PROJECT_SPEC.md`/`MVP_PLAN.md`, consultas complexas e coordenação dos demais agentes). |
| **TAS** *(Thalamus, Accubens, SARA)* | **Triagem, motivação/priorização e memória** | **Thalamus** (roteia e filtra estímulos/requisições), **Accubens** (recompensa, gamificação, métricas de engajamento e priorização de alto impacto) e **SARA** (ativação, atenção ao que é crítico e consolidação de memória curto/longo prazo/RAG). |
| **IRIS** *(Scanner Interno e Externo)* | **Percepção, indexação e descoberta** | Olhos do ecossistema. **Internamente**, varre repositórios Git, arquivos, bancos, logs e documentos; **externamente**, monitora fontes como WhatsApp, APIs, documentações, repositórios públicos e tendências, estruturando conhecimento útil. |
| **Mercúrio** *(Mensageiro e Barramento de Eventos)* | **Comunicação assíncrona, webhooks e integração** | Sistema circulatório de dados. Gerencia filas, *event buses* (Pub/Sub), webhooks e protocolos entre microsserviços internos e canais externos (WhatsApp, e-mail, push, UIs) sem perda de pacotes. |
| **Heimdall** *(Guardião e Segurança)* | **Proteção, governança, criptografia e CRUD** | Defesa e integridade. Controla autenticação, RBAC, criptografia de ponta a ponta, sanitização de PII/LGPD, backups automáticos antes de alterações de código e validação estrita de operações CRUD contra injeções, vazamentos ou modificações destrutivas. |

### Ciclo de Vida de uma Ação na PentaIA (Fluxo Padrão)

1. **Percepção (`IRIS`):** Detecta um novo evento (um *commit*, mensagem relevante, erro em produção ou demanda do usuário).
2. **Blindagem (`Heimdall`):** Valida a origem, remove dados sensíveis e verifica permissões de leitura/escrita antes da entrada no núcleo.
3. **Transporte (`Mercúrio`):** Encaminha o evento padronizado pelo barramento interno até o núcleo de processamento.
4. **Triagem e Priorização (`TAS`):** O *Thalamus* direciona o pacote, o *SARA* aciona o nível de urgência e o *Accubens* define o peso/prioridade da ação no contexto do projeto.
5. **Decisão e Execução (`ZIOS`):** Processa o contexto completo, formula a solução ou resposta e dispara comandos de volta via **Mercúrio** (sob supervisão do **Heimdall**) para atualizar o sistema ou notificar o usuário.
