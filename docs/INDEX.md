# 📚 Portal de Documentação — Pantheon IO

> **Organismo Vivo Multi-Agente MultiVerso IO / IO Santos Group**  
> **26 Agentes** · **104/104 Funções Implementadas** · **203 Testes Verdes** · **Zero-Trust Heimdall** · **Aurora Glass Light Mode**

Bem-vindo à documentação oficial e unificada do **Pantheon IO** *(evolução oficial da antiga PentaIA)*. Todos os documentos abaixo refletem estritamente o código real validado no repositório.

---

## 🗺️ Mapa Rápido da Documentação

| Documento | Público-Alvo | Conteúdo Principal |
| :--- | :--- | :--- |
| [**README.md**](../README.md) | Todos | Visão executiva, os 26 agentes em tabela, ciclo de vida e início rápido local/Docker. |
| [**docs/ARCHITECTURE.md**](ARCHITECTURE.md) | Arquitetos & Tech Leads | Topologia completa, diagramas Mermaid, 5 Pilares + 20 Agentes Especializados + HEFESTO Build-Time, `PantheonMeshRuntime`, `EvolutionMesh` e fronteira Runtime vs Build-Time. |
| [**docs/AGENTS_CATALOG.md**](AGENTS_CATALOG.md) | Desenvolvedores Python | Manual de referência dos **26 agentes**: módulos reais, `Protocol`, classes, métodos, tópicos Mercúrio e exemplos prontos de uso. |
| [**docs/API_AND_EVENTS.md**](API_AND_EVENTS.md) | Integradores & Backend | Catálogo real de todas as rotas HTTP (`TAS :8001`, `ZIOS :8002`, `IRIS :8003`, `Mercúrio :8004`, `Command Deck :8080`, `pantheon_agents`), headers `Heimdall`/`CHRONOS`, contrato `PantheonEvent` e taxonomia de tópicos. |
| [**docs/OPERATIONS_AND_SECURITY.md**](OPERATIONS_AND_SECURITY.md) | SRE, DevSecOps & Operadores | Variáveis de ambiente reais (`51`), execução local/Docker, suíte `pytest` (`203` testes), workflows `penta-spec` CLI, Zero-Trust Hard Constraints, Runbook de Disaster Recovery (**FÊNIX**) e Chaos Drill (**LOKI**). |
| [**docs/PILOT_DEPLOY_CHECKLIST.md**](PILOT_DEPLOY_CHECKLIST.md) | Tech Leads & Piloto | Checklist de deploy em 7 dias (Caminho Crítico `Redis + Postgres/pgvector + FastAPI`), smoke tests, critério AAR (`>90%` em `10+`) e rollback **FÊNIX**. |
| [**docs/CONTRIBUTING.md**](CONTRIBUTING.md) | Contribuidores & IA | Governança em 3 Ondas (1 Criador → Bug Hunters independentes → Verificadores de Usabilidade), Hard Constraints e passo a passo para evoluir ou criar novos agentes. |
| [**pantheon_agents/README.md**](../pantheon_agents/README.md) | Desenvolvedores | Guia focado no pacote Python `pantheon_agents` (os 16 agentes especializados: 7 Órgãos Anatômicos + 5 Vingadores + 4 Multiverso). |

---

## 📜 Especificações & Contratos Canônicos na Raiz

| Arquivo | Papel |
| :--- | :--- |
| [**PANTHEON_SPEC.md**](../PANTHEON_SPEC.md) | Especificação arquitetural universal oficial do Pantheon IO e tabela de retrocompatibilidade. |
| [**PROJECT_SPEC.md**](../PROJECT_SPEC.md) | Contrato de engenharia do repositório gerado/validado pelo `penta-spec-cli` (Hard Constraints obrigatórias). |
| [**ECOSYSTEM_ARCHITECTURE.md**](../ECOSYSTEM_ARCHITECTURE.md) | Fronteira arquitetural entre Runtime (`pantheon-io`) e Build-Time (`penta-spec-cli`). |
| [**AGENTS_BLUEPRINT.md**](../AGENTS_BLUEPRINT.md) | Blueprint conceitual do organismo vivo e mapeamento mitológico. |
| [**MVP_PLAN.md**](../MVP_PLAN.md) | Plano de entregas atômicas e histórico de tarefas executadas. |
| [**heimdall/README.md**](../heimdall/README.md) | Documentação específica da biblioteca/middleware Zero-Trust **Heimdall**. |
| [**mercurio/README.md**](../mercurio/README.md) | Documentação específica do serviço/barramento **Mercúrio**. |
| [**tas/README_TAS.md**](../tas/README_TAS.md) | Documentação específica dos motores neurais **TAS** (Thalamus, SARA, Accubens). |

---

## ⚡ Guias por Persona

- **Quero subir e testar em 2 minutos:** vá para [OPERATIONS_AND_SECURITY.md — Início Rápido](OPERATIONS_AND_SECURITY.md#1-execucao-local--servidores-ao-vivo).
- **Quero usar um agente em Python (`THOR`, `DELFOS`, `FÊNIX`, `APOLO`, etc.):** consulte [AGENTS_CATALOG.md](AGENTS_CATALOG.md) ou [pantheon_agents/README.md](../pantheon_agents/README.md).
- **Quero integrar um produto externo (Hemera OS, Lyv, RPG, WhatsApp, GitHub):** veja [API_AND_EVENTS.md](API_AND_EVENTS.md) e o adaptador polimórfico **PROTEU** em [AGENTS_CATALOG.md#proteu](AGENTS_CATALOG.md#proteu--adaptador-polimorfico-de-schemas).
- **Quero rodar auditoria de segurança, Chaos ou Disaster Recovery:** veja [OPERATIONS_AND_SECURITY.md — Runbooks](OPERATIONS_AND_SECURITY.md#5-runbooks-operacionais-loki--fenix--ariadne).
- **Quero contribuir com código ou criar um agente novo:** siga rigorosamente [CONTRIBUTING.md](CONTRIBUTING.md).
