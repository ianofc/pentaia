/* PentaIA Command Deck — Client Controller (Aurora Glass Light Mode) */

const state = {
  overview: null,
  layerFilter: "all",
  streamTab: "events",
};

const LAYER_LABELS = {
  runtime_pillar: { text: "Runtime Pillar", cls: "pill-sky" },
  cross_cutting: { text: "Transversal", cls: "pill-emerald" },
  build_time: { text: "Build-Time CLI", cls: "pill-violet" },
};

function escapeHtml(text) {
  return String(text ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

async function apiJson(url, options = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const data = await res.json().catch(() => ({}));
  return { ok: res.ok, status: res.status, data };
}

function showResult(elementId, statusClass, title, payload) {
  const el = document.getElementById(elementId);
  el.hidden = false;
  el.className = `result-box ${statusClass}`;
  el.innerHTML = `
    <strong>${escapeHtml(title)}</strong>
    <pre class="result-pre">${escapeHtml(JSON.stringify(payload, null, 2))}</pre>
  `;
}

function renderKPIs(overview) {
  const skel = overview.skeleton_summary;
  const rt = overview.runtime_status;
  document.getElementById("kpi-agents").textContent = String(skel.agents_total);
  document.getElementById("kpi-functions").textContent =
    `${skel.functions_implemented}/${skel.functions_total} funções ativas`;
  document.getElementById("kpi-events").textContent = String(rt.events_processed);
  document.getElementById("kpi-dead-letters").textContent = `${rt.dead_letters} dead letters`;
  document.getElementById("kpi-decisions").textContent = String(rt.decisions_emitted);
  document.getElementById("kpi-deliveries").textContent = `${rt.broadcast_deliveries} entregas Broadcaster`;
  document.getElementById("kpi-finops").textContent = `$${Number(rt.finops.total_cost_usd || 0).toFixed(4)}`;
  document.getElementById("kpi-finops-calls").textContent = `${rt.finops.calls} chamadas LLM`;
}

function renderAgents(agents) {
  const grid = document.getElementById("agents-grid");
  const filtered =
    state.layerFilter === "all"
      ? agents
      : agents.filter((a) => a.layer === state.layerFilter);

  grid.innerHTML = filtered
    .map((agent) => {
      const badge = LAYER_LABELS[agent.layer] || { text: agent.layer, cls: "pill-indigo" };
      const portBadge = agent.port ? `<span class="agent-metric">:${agent.port}</span>` : "";
      return `
        <article class="glass-card agent-card" data-agent-code="${escapeHtml(agent.code)}" tabindex="0">
          <div class="agent-top">
            <span class="agent-name">${escapeHtml(agent.display_name)}</span>
            <span class="pill ${badge.cls}">${escapeHtml(badge.text)}</span>
          </div>
          <p class="agent-role">${escapeHtml(agent.role)}</p>
          <div class="agent-metrics">
            <span class="agent-metric">${agent.functions_implemented}/${agent.functions_total} funções</span>
            ${portBadge}
            <span class="agent-metric">Padrões: ${agent.learned_patterns}</span>
            <span class="agent-metric">Auto-caps: ${agent.promoted_capabilities}</span>
          </div>
        </article>
      `;
    })
    .join("");

  grid.querySelectorAll(".agent-card").forEach((card) => {
    card.addEventListener("click", () => {
      const code = card.getAttribute("data-agent-code");
      const target = agents.find((a) => a.code === code);
      if (target) openAgentModal(target);
    });
  });
}

function openAgentModal(agent) {
  const modal = document.getElementById("agent-modal");
  document.getElementById("modal-title").textContent = agent.display_name;
  document.getElementById("modal-subtitle").textContent =
    `${agent.role} • Protocolo: ${agent.protocol_name}`;
  document.getElementById("modal-body").innerHTML = agent.functions
    .map(
      (fn) => `
      <div class="stream-item">
        <div class="stream-head">
          <strong>${escapeHtml(fn.name)}</strong>
          <span class="pill ${fn.status === "implemented" ? "pill-emerald" : "pill-amber"}">${escapeHtml(fn.status)}</span>
        </div>
        <span class="mono">${escapeHtml(fn.signature)}</span>
        <span>${escapeHtml(fn.responsibility)}</span>
        <span class="mono">Arquivo: ${escapeHtml(fn.location)}</span>
      </div>
    `
    )
    .join("");
  modal.showModal();
}

function renderEventStream(overview) {
  const container = document.getElementById("event-stream");
  if (state.streamTab === "events") {
    const events = overview.recent_events || [];
    if (!events.length) {
      container.innerHTML = `<p class="muted-empty">Nenhum evento trafegado ainda. Dispare um sinal no painel ao lado.</p>`;
      return;
    }
    container.innerHTML = events
      .map(
        (ev) => `
        <div class="stream-item">
          <div class="stream-head">
            <strong>${escapeHtml(ev.topic)}</strong>
            <span class="pill pill-indigo">${escapeHtml(ev.source)} → ${escapeHtml(ev.target || "*")}</span>
          </div>
          <span class="mono">corr=${escapeHtml(ev.correlation_id)} | proj=${escapeHtml(ev.project_id)} | pii_redacted=${Boolean(ev.security?.pii_redacted)}</span>
          <span>${escapeHtml(ev.payload?.summary || JSON.stringify(ev.payload))}</span>
        </div>
      `
      )
      .join("");
  } else {
    const dls = overview.dead_letters || [];
    if (!dls.length) {
      container.innerHTML = `<p class="muted-empty">Zero dead letters ou bloqueios registrados.</p>`;
      return;
    }
    container.innerHTML = dls
      .map(
        (dl) => `
        <div class="stream-item">
          <div class="stream-head">
            <strong>${escapeHtml(dl.topic)}</strong>
            <span class="pill pill-rose">Bloqueado / DLQ</span>
          </div>
          <span class="mono">corr=${escapeHtml(dl.correlation_id)}</span>
          <span>${escapeHtml(dl.reason)}</span>
        </div>
      `
      )
      .join("");
  }
}

async function refreshCapabilities() {
  const { ok, data } = await apiJson("/api/evolution/capabilities");
  const container = document.getElementById("capabilities-list");
  if (!ok) return;
  const entries = [];
  for (const [svc, caps] of Object.entries(data.capabilities || {})) {
    for (const [capName, meta] of Object.entries(caps)) {
      entries.push({ svc, capName, meta });
    }
  }
  if (!entries.length) {
    container.innerHTML = `<p class="muted-empty">Nenhuma capacidade auto-implementada promovida ainda nesta sessão.</p>`;
    return;
  }
  container.innerHTML = entries
    .map(
      ({ svc, capName, meta }) => `
      <div class="stream-item">
        <div class="stream-head">
          <strong>${escapeHtml(svc)}.${escapeHtml(capName)} (v${meta.version})</strong>
          <button class="btn-danger-sm" type="button" data-rb-svc="${escapeHtml(svc)}" data-rb-cap="${escapeHtml(capName)}">Rollback</button>
        </div>
        <span>${escapeHtml(meta.goal)}</span>
        <span class="mono">sha256=${escapeHtml(String(meta.sha256 || "").slice(0, 14))} | status=${escapeHtml(meta.status)}</span>
      </div>
    `
    )
    .join("");

  container.querySelectorAll("[data-rb-svc]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const service_name = btn.getAttribute("data-rb-svc");
      const capability_name = btn.getAttribute("data-rb-cap");
      const resp = await apiJson("/api/evolution/rollback", {
        method: "POST",
        body: JSON.stringify({ service_name, capability_name }),
      });
      showResult(
        "evo-result",
        resp.ok ? "status-warn" : "status-blocked",
        resp.ok ? `Rollback cirúrgico concluído (${service_name}.${capability_name})` : "Falha no rollback",
        resp.data
      );
      await refreshAll();
    });
  });
}

async function refreshCliStatus() {
  const { ok, data } = await apiJson("/api/cli/status");
  if (!ok) return;
  const pill = document.getElementById("cli-status-pill");
  const sub = document.getElementById("cli-status-subtitle");
  const link = document.getElementById("cli-standalone-link");
  if (data.available) {
    pill.textContent = "penta-spec-cli Conectado";
    pill.className = "pill pill-emerald";
    sub.textContent = `Motor oficial: ${data.module_path}`;
  } else {
    pill.textContent = "CLI Indisponível";
    pill.className = "pill pill-rose";
  }
  if (data.standalone_url && link) {
    link.href = data.standalone_url;
  }
}

async function refreshAarTelemetry() {
  const { ok, data } = await apiJson("/api/autonomy/aar");
  if (!ok) return;
  const pill = document.getElementById("aar-rate-pill");
  const box = document.getElementById("aar-summary-box");
  if (!pill || !box) return;

  pill.textContent = `AAR s/ edição: ${data.aar_unmodified_pct}%`;
  pill.className = data.aar_unmodified_pct >= 90 ? "pill pill-emerald" : "pill pill-indigo";

  const c = data.counts || {};
  const patternsHtml = (data.patterns || [])
    .slice(0, 6)
    .map(
      (p) => `
      <div class="stream-item">
        <div class="stream-head">
          <strong>${escapeHtml(p.user_id)} · ${escapeHtml(p.pattern_key)}</strong>
          <span class="pill ${p.mode === "autonomous_silent" ? "pill-emerald" : "pill-sky"}">${escapeHtml(p.mode)}</span>
        </div>
        <span class="mono">janela=${p.window_confirmed_without_edit}/${p.window_reviewed} (${p.window_aar_unmodified_pct}%) | rebaixamentos=${p.demotions}</span>
      </div>`
    )
    .join("");

  box.hidden = false;
  box.innerHTML = `
    <div class="mono" style="margin-bottom:8px;">
      proposta_gerada=${c.proposta_gerada || 0} | confirmada_sem_edicao=${c.confirmada_sem_edicao || 0} | editada=${c.editada_pelo_usuario || 0} | rejeitada=${c.rejeitada || 0}
    </div>
    ${patternsHtml || '<p class="muted-empty">Nenhum padrão avaliado ainda.</p>'}
  `;
}

async function refreshAll() {
  const { ok, data } = await apiJson("/api/overview");
  if (!ok) return;
  state.overview = data;
  renderKPIs(data);
  renderAgents(data.agents);
  renderEventStream(data);
  await refreshCapabilities();
  await refreshCliStatus();
  await refreshAarTelemetry();
}

function bindEvents() {
  document.getElementById("refresh-btn").addEventListener("click", refreshAll);
  document.getElementById("modal-close").addEventListener("click", () => {
    document.getElementById("agent-modal").close();
  });

  document.querySelectorAll(".filter-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".filter-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.layerFilter = btn.getAttribute("data-layer");
      if (state.overview) renderAgents(state.overview.agents);
    });
  });

  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.streamTab = btn.getAttribute("data-stream");
      if (state.overview) renderEventStream(state.overview);
    });
  });

  // Presets de sinal
  const signalPresets = {
    pii: {
      source: "whatsapp",
      priority: "high",
      summary: "Critical outage alert reported by CPF 123.456.789-01 email ops@escola.edu.br",
    },
    sqli: {
      source: "custom",
      priority: "high",
      summary: "Tentativa maliciosa '; DROP TABLE students; --",
    },
    trend: {
      source: "github",
      priority: "normal",
      summary: "Nova tendência Python AI detectada no repositório Hemera OS",
    },
  };
  document.querySelectorAll("[data-signal-preset]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const p = signalPresets[btn.getAttribute("data-signal-preset")];
      if (!p) return;
      document.getElementById("sig-source").value = p.source;
      document.getElementById("sig-priority").value = p.priority;
      document.getElementById("sig-summary").value = p.summary;
    });
  });

  // Presets de auto-implementação
  const evoPresets = {
    clean: {
      capability: "normalize_slug",
      goal: "Normalizar slugs de tópicos sem caracteres inválidos",
      code: 'def normalize_slug(raw: str) -> str:\n    return "-".join(raw.lower().strip().split())',
      verify: 'assert normalize_slug("  PentaIA Mesh  ") == "pentaia-mesh"\nprint("ATENA_VERIFIED_OK")',
    },
    malicious: {
      capability: "unsafe_probe",
      goal: "Testar bloqueio Zero-Trust do Heimdall v2",
      code: 'import os\nprint(os.listdir("."))',
      verify: "",
    },
    regression: {
      capability: "normalize_slug",
      goal: "Testar auto-rollback quando verificação ATENA falha",
      code: "def normalize_slug(raw: str) -> str:\n    return raw.upper()",
      verify: 'assert normalize_slug("PentaIA Mesh") == "pentaia-mesh"',
    },
  };
  document.querySelectorAll("[data-evo-preset]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const p = evoPresets[btn.getAttribute("data-evo-preset")];
      if (!p) return;
      document.getElementById("evo-capability").value = p.capability;
      document.getElementById("evo-goal").value = p.goal;
      document.getElementById("evo-code").value = p.code;
      document.getElementById("evo-verify").value = p.verify;
    });
  });

  // Submit de sinal
  document.getElementById("signal-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const resp = await apiJson("/api/signals", {
      method: "POST",
      body: JSON.stringify({
        source: document.getElementById("sig-source").value,
        project_id: document.getElementById("sig-project").value,
        priority: document.getElementById("sig-priority").value,
        summary: document.getElementById("sig-summary").value,
      }),
    });
    if (resp.ok) {
      showResult("signal-result", "status-ok", "Sinal processado pelos 5 Pilares (Heimdall Verified)", resp.data);
    } else {
      showResult("signal-result", "status-blocked", `Bloqueado pelo Heimdall (HTTP ${resp.status})`, resp.data);
    }
    await refreshAll();
  });

  // Observe MNEMOS
  document.getElementById("evo-observe-btn").addEventListener("click", async () => {
    const resp = await apiJson("/api/evolution/observe", {
      method: "POST",
      body: JSON.stringify({
        service_name: document.getElementById("evo-service").value,
        pattern_key: document.getElementById("evo-capability").value,
        signal: document.getElementById("evo-goal").value,
        outcome: "gap",
      }),
    });
    const title = resp.data?.should_evolve
      ? "Gatilho de Auto-Evolução Atingido (should_evolve=true)"
      : "Experiência registrada no MNEMOS";
    showResult("evo-result", resp.data?.should_evolve ? "status-warn" : "status-ok", title, resp.data);
    await refreshAll();
  });

  // Submit de auto-implementação
  document.getElementById("evo-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const resp = await apiJson("/api/evolution/implement", {
      method: "POST",
      body: JSON.stringify({
        service_name: document.getElementById("evo-service").value,
        capability_name: document.getElementById("evo-capability").value,
        goal: document.getElementById("evo-goal").value,
        code: document.getElementById("evo-code").value,
        verification_snippet: document.getElementById("evo-verify").value,
      }),
    });
    const d = resp.data || {};
    if (d.promoted) {
      showResult("evo-result", "status-ok", `Promovido com sucesso (v${d.version}) — Heimdall v2 + ATENA OK`, d);
    } else if (!d.audit_passed) {
      showResult("evo-result", "status-blocked", "Bloqueado pelo Heimdall v2 (penta-spec-cli + AST)", d);
    } else {
      showResult("evo-result", "status-warn", "Falha na verificação ATENA — Auto-Rollback executado", d);
    }
    await refreshAll();
  });

  // Busca semântica MNEMOS
  document.getElementById("mnemos-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const q = document.getElementById("mnemos-query").value.trim();
    const { ok, data } = await apiJson(`/api/mnemos/search?q=${encodeURIComponent(q)}&top_k=5`);
    const container = document.getElementById("mnemos-hits");
    if (!ok || !(data.hits || []).length) {
      container.innerHTML = `<p class="muted-empty">Nenhuma memória correspondente encontrada.</p>`;
      return;
    }
    container.innerHTML = data.hits
      .map(
        (h) => `
        <div class="stream-item">
          <div class="stream-head">
            <strong>Memória #${h.memory_id}</strong>
            <span class="pill pill-emerald">similaridade ${(h.similarity * 100).toFixed(1)}%</span>
          </div>
          <span>${escapeHtml(h.content)}</span>
        </div>
      `
      )
      .join("");
  });

  // FinOps record
  document.getElementById("finops-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const tokensIn = Number(document.getElementById("finops-tokens").value || 1000);
    const resp = await apiJson("/api/finops/record", {
      method: "POST",
      body: JSON.stringify({
        model: document.getElementById("finops-model").value,
        project_id: document.getElementById("finops-project").value,
        tokens_in: tokensIn,
        tokens_out: Math.round(tokensIn * 0.4),
      }),
    });
    const cls =
      resp.data?.budget_status === "exceeded"
        ? "status-blocked"
        : resp.data?.budget_status === "warning"
        ? "status-warn"
        : "status-ok";
    showResult("finops-result", cls, `CHRONOS FinOps (${resp.data?.budget_status || "ok"})`, resp.data);
    await refreshAll();
  });

  // AI Agent CLI (penta-spec-cli) controles ao vivo
  document.getElementById("cli-doctor-btn").addEventListener("click", async () => {
    const project_path = document.getElementById("cli-project-path").value.trim();
    const resp = await apiJson("/api/cli/doctor", {
      method: "POST",
      body: JSON.stringify({ project_path }),
    });
    const score = resp.data?.health_score;
    const cls = resp.ok && score >= 90 ? "status-ok" : resp.ok ? "status-warn" : "status-blocked";
    showResult(
      "cli-result",
      cls,
      resp.ok ? `CHRONOS Doctor — Score ${score}/100` : "Erro ao rodar Doctor",
      resp.data
    );
  });

  document.getElementById("cli-qa-btn").addEventListener("click", async () => {
    const project_path = document.getElementById("cli-project-path").value.trim();
    const resp = await apiJson("/api/cli/qa", {
      method: "POST",
      body: JSON.stringify({ project_path }),
    });
    showResult(
      "cli-result",
      resp.ok ? "status-ok" : "status-blocked",
      resp.ok ? `ATENA QA — Cobertura Estrutural` : "Erro ao rodar ATENA QA",
      resp.data
    );
  });

  document.getElementById("cli-docs-btn").addEventListener("click", async () => {
    const project_path = document.getElementById("cli-project-path").value.trim();
    const resp = await apiJson("/api/cli/docs", {
      method: "POST",
      body: JSON.stringify({ project_path, mode: "readme", write: false, offline: true }),
    });
    const previewPayload = resp.ok && resp.data?.files?.length
      ? {
          project: resp.data.dossier.project_name,
          technologies: resp.data.dossier.technologies,
          endpoints_detected: resp.data.dossier.endpoints.length,
          markdown_preview: resp.data.files[0].content.slice(0, 2200),
        }
      : resp.data;
    showResult(
      "cli-result",
      resp.ok ? "status-ok" : "status-blocked",
      resp.ok ? `CLIO Docs — README.md gerado (${resp.data.files[0]?.bytes_size || 0} bytes)` : "Erro ao executar CLIO",
      previewPayload
    );
  });

  document.getElementById("cli-memory-btn").addEventListener("click", async () => {
    const project_path = document.getElementById("cli-project-path").value.trim();
    const resp = await apiJson(`/api/cli/memory?project_path=${encodeURIComponent(project_path)}`);
    showResult(
      "cli-result",
      resp.ok ? "status-ok" : "status-blocked",
      resp.ok ? "MNEMOS — ADRs & Lições Persistidas (.penta_memory/memory.json)" : "Erro ao ler MNEMOS",
      resp.data
    );
  });

  document.getElementById("cli-stack-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const description = document.getElementById("cli-stack-desc").value.trim();
    const resp = await apiJson("/api/cli/stack", {
      method: "POST",
      body: JSON.stringify({ description }),
    });
    showResult(
      "cli-result",
      resp.ok ? "status-ok" : "status-blocked",
      resp.ok ? `Stack Recomendada: ${resp.data?.display_name || resp.data?.stack || ""}` : "Erro no Seletor de Stack",
      resp.data
    );
  });

  document.querySelectorAll("[data-aar-event]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const event_type = btn.getAttribute("data-aar-event");
      const user_id = document.getElementById("aar-user").value.trim() || "operador-piloto";
      const pattern_key = document.getElementById("aar-pattern").value.trim() || "hemera.aviso_turma";
      const project_id = document.getElementById("aar-project").value;
      await apiJson("/api/autonomy/event", {
        method: "POST",
        body: JSON.stringify({ user_id, pattern_key, event_type, project_id }),
      });
      await refreshAll();
    });
  });

  const routeForm = document.getElementById("routing-sim-form");
  if (routeForm) {
    routeForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const resp = await apiJson("/api/routing/simulate", {
        method: "POST",
        body: JSON.stringify({
          text: document.getElementById("route-text").value.trim(),
          used_tokens: Number(document.getElementById("route-used-tokens").value || 0),
          elapsed_ms: Number(document.getElementById("route-elapsed-ms").value || 0),
          local_cosine_similarity: Number(document.getElementById("route-cosine").value || 0),
        }),
      });
      showResult(
        "routing-sim-result",
        resp.ok ? (resp.data?.degraded ? "status-warn" : "status-ok") : "status-blocked",
        resp.ok
          ? `Tier: ${resp.data.selected_tier} (pressão ${resp.data.budget_pressure_pct}%${resp.data.degraded ? " · DOWNGRADE" : ""})`
          : "Erro na simulação",
        resp.data
      );
    });
  }
}

document.addEventListener("DOMContentLoaded", async () => {
  bindEvents();
  await refreshAll();
});
