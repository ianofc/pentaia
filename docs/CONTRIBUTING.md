# 🤝 Guia de Contribuição & Governança em 3 Ondas — Pantheon IO

> Todo código adicionado ao **Pantheon IO** segue rigorosamente os contratos de `PROJECT_SPEC.md`, `PANTHEON_SPEC.md` e a Governança Multi-Agente em 3 Ondas.

---

## 1. Regras Inegociáveis (Hard Constraints)

1. **Contrato Primeiro:** leia `PROJECT_SPEC.md` e `PANTHEON_SPEC.md` antes de alterar qualquer módulo.
2. **Baseie-se no Código Real:** nunca presuma rotas, campos, tabelas ou bibliotecas inexistentes; valide contra `pyproject.toml` e a árvore real de arquivos.
3. **Zero Placeholders:** proibido entregar código truncado, `TODO: implement` ou `NotImplementedError`.
4. **Pydantic v2 Estrito:** todos os modelos de entrada/saída de agentes devem usar `model_config = ConfigDict(extra="forbid")` e validar tipos estritamente (rejeitando `bool` em campos `int` e `NaN`/`Inf` em `float`).
5. **Heimdall + Mercúrio Obrigatórios:** toda entrada de usuário/payload passa por `HeimdallSanitizer` (PII/LGPD + bloqueio de SQLi/NoSQLi/path traversal) e publica telemetria limpa no `MercurioEventBus` sem gerar `dead_letters` inesperadas.
6. **UI Estritamente em Light Mode:** qualquer alteração em `frontend/` deve preservar o padrão **Aurora Glass · Light Mode** (sem `dark:*`, `bg-slate-900`, `bg-zinc-950`, `bg-black` ou `data-theme="dark"`).
7. **Sem Marcas de Terceiros:** proibido introduzir referências ou ícones de plataformas geradoras externas.

---

## 2. Governança em 3 Ondas para Novos Agentes

Todo novo agente adicionado ao Pantheon IO passa obrigatoriamente por **3 papéis estritamente separados**:

1. **Onda 1 — Criação Cirúrgica (1 Criador exclusivo por agente):**
   - Cria apenas `pantheon_agents/<nome>.py` + `pantheon_agents/tests/test_<nome>.py`.
   - Implementa `@runtime_checkable class <Nome>AgentProtocol(Protocol)`, classe concreta, modelos Pydantic estritos, cópias defensivas (`model_copy(deep=True)`) em histórico `deque`, zero dependências externas desnecessárias e testes 100% offline.
2. **Onda 2 — Auditoria Adversarial Independente (Bug Hunters diferentes dos criadores):**
   - Revisa exclusivamente em modo leitura procurando bypasses de Heimdall/XSS/SSRF/symlink/path-traversal, ReDoS, concorrência/cancelamento, vazamentos de PII e colisões de estado.
   - Todo achado `CRITICAL` e `WARNING` é corrigido e coberto por testes de regressão permanentes (`test_*_regressions.py`).
3. **Onda 3 — Certificação de Usabilidade Independente (Verificadores diferentes de Criadores e Bug Hunters):**
   - Executa cenários reais ponta a ponta (sem editar arquivos), valida ergonomia de imports, mensagens de erro, serialização JSON (`model_dump_json()`), integração com `MercurioEventBus` (0 `dead_letters`) e emite veredito explícito **`USABLE`** antes da integração final.

---

## 3. Checklist de Integração de um Novo Agente

Ao integrar um agente certificado no ecossistema:

- [ ] Adicionar o identificador do agente em `PillarName` em [`mercurio/bus.py`](../mercurio/bus.py).
- [ ] Re-exportar classe, protocolo e modelos em [`pantheon_agents/__init__.py`](../pantheon_agents/__init__.py).
- [ ] Registrar em `ANATOMICAL_ORGANS` em [`pantheon_agents/api.py`](../pantheon_agents/api.py).
- [ ] Incluir o código em `ALL_ECOSYSTEM_SERVICES` em [`zios/core/self_evolution.py`](../zios/core/self_evolution.py).
- [ ] Instanciar e expor no `status()` em [`pantheon_bootstrap.py`](../pantheon_bootstrap.py).
- [ ] Registrar metadados e funções reais em [`agents_skeleton.py`](../agents_skeleton.py) e confirmar `validate_real_paths() == []`.
- [ ] Atualizar [`frontend/static/index.html`](../frontend/static/index.html) (contagem + dropdown `#evo-service`) preservando Light Mode.
- [ ] Atualizar contagens em `zios/tests/test_agents_skeleton.py`, `zios/tests/test_governance_api.py` e `frontend/tests/test_frontend_console.py`.
- [ ] Atualizar `README.md`, `PANTHEON_SPEC.md`, `docs/AGENTS_CATALOG.md` e `pantheon_agents/README.md`.
- [ ] Validar 100% verde com `python -m pytest -v` e `penta-spec audit --static-only --no-rollback`.
