# 🚀 Checklist de Deploy Piloto (7 Dias) — Caminho Crítico Hemera OS / Lyv

> Estratégia de travessia segura do ambiente local para staging/produção sem ligar todos os 26 agentes na nuvem ao mesmo tempo.

---

## 1. Escopo Travado do Caminho Crítico (MVP de Produção)

| Camada | Ativo em Produção Real (Piloto) | Mantido em Modo Determinístico / Offline |
| :--- | :--- | :--- |
| **Entrada & Segurança** | `IRIS (:8003)` + `Heimdall` + `Mercúrio (:8004 + Redis)` | — |
| **Cérebro & Memória** | `TAS (:8001)` + `ZIOS (:8002)` + `TÊMIS` + `MNEMOS (Postgres/pgvector)` | — |
| **LLM (`google-genai`)** | **Apenas `ZIOS` e `TAS`** (com `TraceBudget`: corte em `70%` / `3s`) | `IRIS`, `ORFEU`, `APOLO`, `LOKI`, `HIPNOS`, `DEMÉTER`, `CLIO` |
| **Observabilidade** | **Command Deck (`:8080` · Light Mode)** com painel **AAR** ao vivo | — |

---

## 2. Pré-Flight (Dia 1 — Segredos & Ambiente)

- [ ] Copiar `.env.example` para `.env` (**nunca** commitar `.env`).
- [ ] Gerar `POSTGRES_PASSWORD` forte, `HEIMDALL_JWT_SECRET` (>= 32 chars aleatórios) e `IRIS_WEBHOOK_SECRET`.
- [ ] Definir `GEMINI_API_KEY` (usada exclusivamente por `zios` e `tas` no `docker-compose.yml`).
- [ ] Definir `ZIOS_REQUIRE_JWT=true` em staging/produção e configurar `*_CORS_ALLOW_ORIGINS` com os domínios exatos do Hemera OS / Lyv (proibido `*`).
- [ ] Confirmar `PANTHEON_CRITICAL_PATH_ONLY=true` e `PANTHEON_SECONDARY_AGENTS_MODE=deterministic`.

---

## 3. Subida do Docker Compose & Smoke Test (Dia 2)

```powershell
# 1. Subir toda a malha do Caminho Crítico (Redis + Postgres/pgvector + TAS + ZIOS + IRIS + Mercúrio + Command Deck)
docker compose up -d --build

# 2. Verificar healthchecks de todos os containers
docker compose ps
```

### Smoke Test Obrigatório (HTTP + Zero-Trust + AAR + Budget)
```powershell
# Health checks (todos devem retornar 200 OK com header X-Correlation-ID)
curl -i http://127.0.0.1:8001/health
curl -i http://127.0.0.1:8002/health
curl -i http://127.0.0.1:8004/api/v1/mercurio/mesh/health
curl -i http://127.0.0.1:8080/api/health

# Validar portão híbrido + corte de TraceBudget (deve degradar pro -> flash em 75% de tokens)
curl -X POST http://127.0.0.1:8080/api/routing/simulate -H "Content-Type: application/json" -d "{\"text\":\"Diagnosticar causa raiz e propor arquitetura\",\"used_tokens\":6000,\"max_tokens\":8000,\"elapsed_ms\":800}"

# Validar painel AAR ZIOS + TÊMIS (deve retornar 200 com contadores e regra 90%/10x)
curl http://127.0.0.1:8080/api/autonomy/aar
```

---

## 4. Calibração com 3 a 5 Usuários Piloto (Dias 3 a 6)

- [ ] Conectar o cliente do **Hemera OS** ou **Lyv** ao endpoint `ZIOS` + `Mercúrio` usando `project_id` dedicado (`hemera-os` ou `lyv`).
- [ ] Registrar no painel **Telemetria AAR (`:8080`)** todos os 4 eventos reais:
  - `proposta_gerada`
  - `confirmada_sem_edicao`
  - `editada_pelo_usuario`
  - `rejeitada`
- [ ] Verificar diariamente:
  - `dead_letters == 0` no Mercúrio (`GET /api/v1/mercurio/mesh/health`);
  - `%` de intents resolvidos no portão determinístico (meta inicial: `>= 70%` sem consumir tokens);
  - Custo por projeto no `CHRONOS FinOps` (`GET /api/v1/finops/summary`).

---

## 5. Critérios de Saída & Rollback (Dia 7)

### Critérios para Liberar Autonomia Silenciosa (por Padrão e Usuário)
- `window_confirmed_without_edit >= 10` **E** `window_aar_unmodified_pct > 90.0%` (aplicado automaticamente pela **TÊMIS** em `pantheon_agents/temis.py`).
- **Qualquer rejeição única (`rejeitada`)** em modo autônomo rebaixa o padrão imediatamente de volta para `require_confirmation` e dispara alerta `temis.autonomy.demoted` (`priority="high"`).

### Plano de Rollback Seguro (**FÊNIX**)
- Antes de qualquer atualização em staging/produção, rodar snapshot **FÊNIX** dos volumes SQLite/configs (`FenixRecoveryAgent.create_snapshot(...)`) e validar `verify_snapshot(...).intact == True`.
- Em caso de anomalia, interromper o container afetado (`docker compose stop zios`), restaurar atomicamente via `FenixRecoveryAgent.restore_snapshot(..., dry_run=False)` e subir a versão anterior.
