import { createAgentsController } from "./agents.mjs";
import { createIncidentsController } from "./incidents.mjs";
import {
  buildMarkdown,
  formatBytes,
  formatDuration,
  formatTimestamp,
  formatUptime,
  parseApiError,
  statusLabel,
  statusTone,
  truncate,
  validateQuery,
} from "./lib/format.mjs";

const MAX_QUERY = 8000;
const HISTORY_KEY = "tsa.history.v1";
const HISTORY_LIMIT = 25;
const HEALTH_INTERVAL_MS = 30000;
const VIEW_NAMES = {
  consult: "CONSULTA",
  incidents: "INCIDENTES",
  history: "HISTORIAL",
  system: "SISTEMA",
  settings: "CONFIGURACIÓN",
  agents: "AGENTES",
};

const $ = (id) => document.getElementById(id);

const els = {
  form: $("query-form"),
  query: $("query"),
  counter: $("query-counter"),
  incidentId: $("incident-id"),
  clientId: $("client-id"),
  submit: $("submit-btn"),
  cancel: $("cancel-btn"),
  clear: $("clear-btn"),
  formError: $("form-error"),
  result: $("result"),
  viewName: $("view-name"),
  connChip: $("conn-chip"),
  connText: $("conn-text"),
  railLed: $("rail-led"),
  clock: $("clock"),
  historyList: $("history-list"),
  clearHistory: $("clear-history-btn"),
  healthSummary: $("health-summary"),
  healthGrid: $("health-grid"),
  systemMeta: $("system-meta"),
  refreshHealth: $("refresh-health-btn"),
  settingsGroups: $("settings-groups"),
  settingsDeps: $("settings-deps"),
  settingsStatus: $("settings-status"),
  settingsSave: $("settings-save-btn"),
  settingsRefresh: $("settings-refresh-btn"),
  incidentsRefresh: $("incidents-refresh-btn"),
  incidentForm: $("incident-form"),
  incidentClient: $("incident-client"),
  incidentTitle: $("incident-title"),
  incidentCreate: $("incident-create-btn"),
  incidentFormError: $("incident-form-error"),
  incidentList: $("incident-list"),
  incidentDetail: $("incident-detail"),
  logModal: $("log-modal"),
  logModalTitle: $("log-modal-title"),
  logModalMeta: $("log-modal-meta"),
  logModalStatus: $("log-modal-status"),
  logView: $("log-view"),
  logModalClose: $("log-modal-close"),
  agentWizard: $("agent-wizard"),
  agentList: $("agent-list"),
  agentsRefresh: $("agents-refresh-btn"),
  agentsNew: $("agents-new-btn"),
  settingsRestart: $("settings-restart-btn"),
  restartModal: $("restart-modal"),
  restartModalMessage: $("restart-modal-message"),
  restartOptions: $("restart-options"),
  restartStatus: $("restart-status"),
  restartModalClose: $("restart-modal-close"),
  restartCancel: $("restart-cancel-btn"),
  restartConfirm: $("restart-confirm-btn"),
};

let incidents = null;
let agents = null;

const state = {
  view: "consult",
  current: null,
  controller: null,
  loadingTimer: null,
  loadingStarted: 0,
  healthTimer: null,
  health: null,
  settings: null,
  openwebui: null,
  incidents: [],
  selectedIncidentId: null,
  incidentDetail: null,
  incidentAnalysis: null,
  incidentNotice: null,
  incidentChat: [],
  incidentChatMeta: null,
  incidentChatStatus: null,
  agents: [],
};

/* ------------------------------------------------------------- utilities --- */

function el(tag, options = {}, children = []) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(options)) {
    if (value === undefined || value === null || value === false) continue;
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = String(value);
    else if (key === "dataset") Object.assign(node.dataset, value);
    else if (key === "on") {
      for (const [event, handler] of Object.entries(value)) node.addEventListener(event, handler);
    } else if (key === "hidden") node.hidden = Boolean(value);
    else node.setAttribute(key, String(value));
  }
  for (const child of [].concat(children)) {
    if (child === null || child === undefined) continue;
    node.append(typeof child === "string" ? document.createTextNode(child) : child);
  }
  return node;
}

function setResult(node, busy = false) {
  els.result.replaceChildren(node);
  els.result.setAttribute("aria-busy", busy ? "true" : "false");
}

function shortId(value) {
  return String(value || "").slice(0, 8).toUpperCase() || "SIN ID";
}

function classificationLabel(source) {
  if (source === "rules") return "reglas";
  if (source === "llm") return "LLM";
  return "sin clasificar";
}

function emptyNote(text) {
  return el("p", { class: "empty-note", text });
}

function bulletList(items) {
  return el(
    "ul",
    { class: "bullets" },
    items.map((item) => el("li", { text: item }))
  );
}

function statusBadge(status) {
  const tone = statusTone(status);
  return el("span", { class: "status-badge", dataset: { tone } }, [
    el("span", { class: "led", dataset: { tone } }),
    statusLabel(status),
  ]);
}

/* ------------------------------------------------------------------ views --- */

function setView(name) {
  state.view = name;
  for (const view of document.querySelectorAll(".view")) {
    view.hidden = view.id !== `view-${name}`;
  }
  for (const button of document.querySelectorAll(".rail-btn")) {
    const active = button.dataset.view === name;
    button.classList.toggle("is-active", active);
    if (active) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  }
  els.viewName.textContent = VIEW_NAMES[name] || name.toUpperCase();
  if (name === "incidents") incidents?.loadIncidents();
  if (name === "history") renderHistory();
  if (name === "system") refreshHealth();
  if (name === "settings") {
    refreshHealth();
    loadSettings();
  }
  if (name === "agents") {
    agents?.render();
    agents?.loadAgents();
  }
}

/* -------------------------------------------------------------- composer --- */

function updateCounter() {
  const length = els.query.value.length;
  els.counter.textContent = `${length} / ${MAX_QUERY}`;
  els.counter.classList.toggle("is-near", length > MAX_QUERY * 0.9);
}

function showFormError(message) {
  els.formError.textContent = message;
  els.formError.hidden = !message;
  els.query.setAttribute("aria-invalid", message ? "true" : "false");
}

function setLoading(isLoading) {
  els.submit.disabled = isLoading;
  els.submit.classList.toggle("is-loading", isLoading);
  els.submit.querySelector(".btn-label").textContent = isLoading ? "Analizando" : "Analizar consulta";
  els.cancel.hidden = !isLoading;
  els.query.disabled = isLoading;
}

function renderEmpty() {
  setResult(
    el("div", { class: "empty-state" }, [
      el("span", { class: "empty-glyph", text: "▤ INFORME" }),
      el("h2", { text: "El informe aparecerá acá" }),
      el(
        "p",
        {
          text:
            "El agente clasifica la consulta, elige el especialista y devuelve un diagnóstico " +
            "con evidencias, hipótesis e información faltante.",
        }
      ),
    ])
  );
}

function renderLoading(query) {
  const elapsed = el("span", { class: "loading-meta", text: "0,0 s" });
  const panel = el("div", { class: "loading-state" }, [
    el("div", { class: "loading-title" }, [
      el("span", { class: "loading-bars" }, [el("i"), el("i"), el("i")]),
      "Consultando al especialista",
    ]),
    elapsed,
    el("p", { class: "loading-query", text: truncate(query, 240) }),
  ]);
  setResult(panel, true);
  state.loadingStarted = Date.now();
  clearInterval(state.loadingTimer);
  state.loadingTimer = setInterval(() => {
    elapsed.textContent = formatDuration(Date.now() - state.loadingStarted);
  }, 200);
}

function stopLoading() {
  clearInterval(state.loadingTimer);
  state.loadingTimer = null;
  state.controller = null;
  setLoading(false);
}

function renderError(message, status, query) {
  const panel = el("div", { class: "error-state", role: "alert" }, [
    el("span", { class: "error-code", text: status ? `HTTP ${status}` : "SIN CONEXIÓN" }),
    el("h2", { text: "No se pudo completar el análisis" }),
    el("pre", { class: "error-detail", text: message }),
    el("div", { class: "error-actions" }, [
      el(
        "button",
        {
          class: "btn btn-ghost",
          type: "button",
          on: {
            click: () => {
              if (query) {
                els.query.value = query;
                updateCounter();
                els.form.requestSubmit();
              }
            },
          },
        },
        "Reintentar"
      ),
      el("button", { class: "btn btn-quiet", type: "button", on: { click: renderEmpty } }, "Descartar"),
    ]),
  ]);
  setResult(panel);
}

async function onSubmit(event) {
  event.preventDefault();
  const query = els.query.value.trim();
  const check = validateQuery(query, MAX_QUERY);
  if (!check.ok) {
    showFormError(check.message);
    els.query.focus();
    return;
  }
  showFormError("");

  const body = { query };
  const incidentId = els.incidentId.value.trim();
  const clientId = els.clientId.value.trim();
  if (incidentId) body.incident_id = incidentId;
  if (clientId) body.client_id = clientId;

  state.controller?.abort();
  state.controller = new AbortController();
  setLoading(true);
  renderLoading(query);

  try {
    const response = await fetch("/api/v1/agent/query", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal: state.controller.signal,
    });
    const payload = await response.json().catch(() => null);
    if (!response.ok) {
      renderError(parseApiError(payload, response.status), response.status, query);
      return;
    }
    const entry = {
      id: globalThis.crypto?.randomUUID?.() ?? String(Date.now()),
      createdAt: new Date().toISOString(),
      query,
      incidentId,
      clientId,
      response: payload,
    };
    state.current = entry;
    renderReport(entry);
    saveEntry(entry);
  } catch (error) {
    if (error.name === "AbortError") {
      renderEmpty();
      return;
    }
    renderError("No se pudo contactar al backend. Verificá que el servicio esté en ejecución.", 0, query);
  } finally {
    stopLoading();
  }
}

/* ---------------------------------------------------------------- report --- */

function metaItem(label, value) {
  return el("span", {}, [`${label}: `, el("b", { text: value })]);
}

function reportHeader(entry) {
  const response = entry.response;
  const title = response.technology_label || response.technology || "Consulta sin clasificar";
  return el("header", { class: "report-head" }, [
    el("div", { class: "report-topline" }, [
      el("span", { class: "report-id", text: `INFORME ${shortId(response.conversation_id)}` }),
      statusBadge(response.status),
    ]),
    el("h2", { class: "report-title", text: title }),
    el("div", { class: "report-sub" }, [
      metaItem("Especialista", response.specialist || "—"),
      metaItem("Modelo", response.meta?.model || "—"),
      metaItem("Latencia", formatDuration(response.meta?.latency_ms)),
      metaItem("Clasificación", classificationLabel(response.meta?.classification_source)),
      metaItem("Fecha", formatTimestamp(entry.createdAt)),
    ]),
  ]);
}

function balanceBlock(report) {
  const facts = report.facts?.length || 0;
  const hypotheses = report.hypotheses?.length || 0;
  const missing =
    (report.additional_information_needed?.length || 0) + (report.not_available?.length || 0);
  const cell = (label, value, tone) =>
    el("div", { class: "balance-cell", dataset: tone ? { tone } : {} }, [
      el("span", { class: "balance-num", text: String(value) }),
      el("span", { class: "balance-label", text: label }),
    ]);
  return el("div", { class: "balance" }, [
    cell("Hechos", facts, "info"),
    cell("Hipótesis", hypotheses, hypotheses ? "warn" : ""),
    cell("Datos faltantes", missing, missing ? "warn" : ""),
  ]);
}

function factsBlock(facts) {
  return el("div", { class: "facts" }, [
    el("p", { class: "facts-title", text: "Hechos comprobados" }),
    bulletList(facts),
  ]);
}

function evidenceBlock(items) {
  if (!items?.length) return emptyNote("No se aportaron evidencias verificables.");
  const wrap = el("div", { class: "evidence" });
  for (const item of items) {
    wrap.append(
      el("div", { class: "evidence-row" }, [
        el("span", { class: "evidence-file", text: item.file || "consulta" }),
        el("span", { class: "evidence-line", text: item.line ? `:${item.line}` : "—" }),
        el("span", { class: "evidence-msg", text: item.message }),
        item.timestamp ? el("span", { class: "evidence-ts", text: item.timestamp }) : null,
      ])
    );
  }
  return wrap;
}

function timelineBlock(items) {
  if (!items?.length) return emptyNote("Sin eventos ordenados.");
  const list = el("ol", { class: "timeline" });
  for (const item of items) {
    list.append(
      el("li", {}, [
        el("time", { text: item.timestamp || "sin timestamp" }),
        el("span", { class: "event", text: item.event }),
        item.file
          ? el("span", { class: "where", text: ` ${item.file}${item.line ? `:${item.line}` : ""}` })
          : null,
      ])
    );
  }
  return list;
}

function hypothesesBlock(items) {
  if (!items?.length) return emptyNote("No se formularon hipótesis.");
  const wrap = el("div", { class: "hypotheses" });
  for (const item of items) {
    const probability = String(item.probability || "baja").toLowerCase();
    wrap.append(
      el("article", { class: "hypothesis", dataset: { prob: probability } }, [
        el("div", { class: "hypothesis-head" }, [
          el("p", { class: "hypothesis-statement", text: item.statement }),
          el("span", { class: "prob", text: `prob. ${probability}` }),
        ]),
        el("p", {}, [el("span", { class: "label", text: "Fundamento · " }), item.reasoning]),
        el("p", {}, [el("span", { class: "label", text: "Validación · " }), item.validation]),
      ])
    );
  }
  return wrap;
}

function documentationBlock(items) {
  if (!items?.length) return emptyNote("No hay documentación indexada disponible (fase 5).");
  const wrap = el("div");
  for (const item of items) {
    const meta = [item.source, item.version, item.note].filter(Boolean).join(" · ");
    wrap.append(
      el("div", { class: "doc" }, [
        el("div", { class: "doc-title", text: item.title }),
        meta ? el("div", { class: "doc-meta", text: meta }) : null,
      ])
    );
  }
  return wrap;
}

function missingBlock(report) {
  const needed = report.additional_information_needed || [];
  const notAvailable = report.not_available || [];
  if (!needed.length && !notAvailable.length) {
    return emptyNote("No se identificó información faltante.");
  }
  const wrap = el("div");
  const block = (title, items, tone) =>
    el("div", { class: "subblock", dataset: { tone } }, [
      el("p", { class: "facts-title", text: title }),
      bulletList(items),
    ]);
  if (needed.length) wrap.append(block("Solicitada", needed, "warn"));
  if (notAvailable.length) wrap.append(block("No disponible", notAvailable, "info"));
  return wrap;
}

const SECTIONS = [
  { title: "Resumen", build: (r) => el("p", { class: "prose", text: r.summary || "—" }) },
  {
    title: "Entorno",
    build: (r) => (r.environment?.length ? bulletList(r.environment) : emptyNote("No informado.")),
  },
  { title: "Evidencias", build: (r) => evidenceBlock(r.evidence) },
  { title: "Cronología", build: (r) => timelineBlock(r.timeline) },
  {
    title: "Análisis técnico",
    build: (r) => el("p", { class: "prose", text: r.technical_analysis || "No informado." }),
  },
  { title: "Hipótesis", build: (r) => hypothesesBlock(r.hypotheses) },
  { title: "Documentación relacionada", build: (r) => documentationBlock(r.related_documentation) },
  {
    title: "Procedimientos de validación",
    build: (r) =>
      r.validation_procedures?.length ? bulletList(r.validation_procedures) : emptyNote("No informado."),
  },
  {
    title: "Próximos pasos",
    build: (r) => (r.next_steps?.length ? bulletList(r.next_steps) : emptyNote("No informado.")),
  },
  { title: "Información faltante", build: (r) => missingBlock(r) },
];

function section(number, title, content) {
  return el("section", { class: "section" }, [
    el("div", { class: "section-head" }, [
      el("span", { class: "section-num", text: String(number).padStart(2, "0") }),
      el("h3", { class: "section-title", text: title }),
    ]),
    content,
  ]);
}

function reportBody(report) {
  const body = el("div", { class: "report-body" });
  if (report.facts?.length) body.append(factsBlock(report.facts));
  SECTIONS.forEach((item, index) => body.append(section(index + 1, item.title, item.build(report))));
  return body;
}

function tabsWithPanels(entry) {
  const reportPanel = el("div", { class: "tab-panel", role: "tabpanel" }, [
    reportBody(entry.response.report),
  ]);
  const jsonPanel = el("pre", {
    class: "json-view tab-panel",
    role: "tabpanel",
    hidden: true,
    text: JSON.stringify(entry.response, null, 2),
  });
  const reportTab = el(
    "button",
    { class: "tab is-active", type: "button", role: "tab", "aria-selected": "true" },
    "Informe"
  );
  const jsonTab = el("button", { class: "tab", type: "button", role: "tab", "aria-selected": "false" }, "JSON");
  const select = (showJson) => {
    reportTab.classList.toggle("is-active", !showJson);
    jsonTab.classList.toggle("is-active", showJson);
    reportTab.setAttribute("aria-selected", String(!showJson));
    jsonTab.setAttribute("aria-selected", String(showJson));
    reportPanel.hidden = showJson;
    jsonPanel.hidden = !showJson;
  };
  reportTab.addEventListener("click", () => select(false));
  jsonTab.addEventListener("click", () => select(true));
  return el("div", {}, [
    el("div", { class: "tabs", role: "tablist" }, [reportTab, jsonTab]),
    reportPanel,
    jsonPanel,
  ]);
}

function warningsBlock(warnings) {
  return el("div", { class: "warnings" }, [
    el("p", { class: "warnings-title", text: "Avisos del sistema" }),
    bulletList(warnings),
  ]);
}

async function copyText(text, button) {
  const original = button.textContent;
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
    } else {
      const helper = el("textarea", { class: "clipboard-helper" });
      helper.value = text;
      document.body.append(helper);
      helper.select();
      document.execCommand("copy");
      helper.remove();
    }
    button.textContent = "Copiado";
  } catch {
    button.textContent = "Error al copiar";
  }
  setTimeout(() => {
    button.textContent = original;
  }, 1600);
}

function download(filename, text, type) {
  const blob = new Blob([text], { type });
  const url = URL.createObjectURL(blob);
  const link = el("a", { href: url, download: filename });
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function reportFooter(entry) {
  const response = entry.response;
  const json = JSON.stringify(response, null, 2);
  const base = `diagnostico-${String(response.conversation_id || "sin-id").slice(0, 8)}`;
  return el("div", { class: "report-foot" }, [
    el("div", { class: "report-meta" }, [
      el("span", { text: `conv ${response.conversation_id || "—"}` }),
      el("span", { text: `modelo ${response.meta?.model || "—"}` }),
      el("span", { text: formatDuration(response.meta?.latency_ms) }),
      el("span", { text: `clasificación ${classificationLabel(response.meta?.classification_source)}` }),
    ]),
    el("div", { class: "report-actions" }, [
      el(
        "button",
        { class: "btn btn-quiet", type: "button", on: { click: (event) => copyText(json, event.currentTarget) } },
        "Copiar JSON"
      ),
      el(
        "button",
        {
          class: "btn btn-quiet",
          type: "button",
          on: { click: () => download(`${base}.md`, buildMarkdown(entry), "text/markdown;charset=utf-8") },
        },
        "Descargar .md"
      ),
      el(
        "button",
        {
          class: "btn btn-quiet",
          type: "button",
          on: { click: () => download(`${base}.json`, json, "application/json;charset=utf-8") },
        },
        "Descargar .json"
      ),
    ]),
  ]);
}

function renderReport(entry) {
  const response = entry.response;
  const dossier = el("article", { class: "dossier" });
  dossier.append(reportHeader(entry));

  if (response.report) {
    dossier.append(balanceBlock(response.report));
    dossier.append(tabsWithPanels(entry));
  } else {
    dossier.append(
      el("div", { class: "report-body" }, [
        el("p", { class: "prose", text: response.message || "Sin resultado." }),
        el("p", {
          class: "hint",
          text:
            response.status === "unsupported"
              ? "Cuando exista un especialista para este producto, la consulta se derivará automáticamente."
              : "Revisá el estado del proveedor LLM en la vista Sistema y reintentá la consulta.",
        }),
      ])
    );
  }

  if (response.warnings?.length) dossier.append(warningsBlock(response.warnings));
  dossier.append(reportFooter(entry));
  setResult(dossier);
}

/* --------------------------------------------------------------- history --- */

function loadHistory() {
  try {
    const raw = localStorage.getItem(HISTORY_KEY);
    const parsed = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? parsed.filter((item) => item && item.response) : [];
  } catch {
    return [];
  }
}

function persistHistory(entries) {
  try {
    localStorage.setItem(HISTORY_KEY, JSON.stringify(entries));
  } catch {
    /* storage full or disabled: history is best effort */
  }
}

function saveEntry(entry) {
  const entries = [entry, ...loadHistory().filter((item) => item.id !== entry.id)];
  persistHistory(entries.slice(0, HISTORY_LIMIT));
  if (state.view === "history") renderHistory();
}

function historyItem(entry) {
  const response = entry.response;
  const open = () => {
    state.current = entry;
    setView("consult");
    renderReport(entry);
    els.result.scrollIntoView({ behavior: "smooth", block: "start" });
  };
  const remove = () => {
    persistHistory(loadHistory().filter((item) => item.id !== entry.id));
    renderHistory();
  };
  return el("article", { class: "history-item" }, [
    el("div", {}, [
      el("div", { class: "history-meta" }, [
        statusBadge(response.status),
        el("span", { text: response.technology_label || "sin tecnología" }),
        el("span", { text: formatTimestamp(entry.createdAt) }),
        el("span", { text: formatDuration(response.meta?.latency_ms) }),
      ]),
      el("p", { class: "history-query", text: entry.query }),
    ]),
    el("div", { class: "history-actions" }, [
      el("button", { class: "btn btn-quiet", type: "button", on: { click: open } }, "Abrir"),
      el("button", { class: "btn btn-quiet", type: "button", on: { click: remove } }, "Eliminar"),
    ]),
  ]);
}

function renderHistory() {
  const entries = loadHistory();
  els.historyList.replaceChildren();
  if (!entries.length) {
    els.historyList.append(
      el("div", { class: "empty-state" }, [
        el("span", { class: "empty-glyph", text: "▤ EXPEDIENTES" }),
        el("h2", { text: "Todavía no hay consultas" }),
        el("p", { text: "Las consultas que hagas quedan guardadas en este navegador." }),
      ])
    );
    return;
  }
  entries.forEach((entry) => els.historyList.append(historyItem(entry)));
}

/* ---------------------------------------------------------------- system --- */

const COMPONENT_STATUS = { ok: "ok", degraded: "degradado", unavailable: "no disponible" };

function healthTone(status) {
  if (status === "ok") return "ok";
  if (status === "degraded") return "warn";
  return "bad";
}

function applyConnection(status) {
  const tone = healthTone(status);
  els.connChip.dataset.tone = tone;
  els.railLed.dataset.tone = tone;
  els.connText.textContent =
    status === "ok" ? "operativo" : status === "degraded" ? "degradado" : "sin conexión";
}

function metaRow(label, value) {
  return [el("dt", { text: label }), el("dd", { text: value })];
}

function renderHealth(payload) {
  const overall =
    payload.status === "ok"
      ? "Sistema operativo"
      : payload.status === "degraded"
        ? "Sistema degradado"
        : "Sistema no disponible";
  els.healthSummary.replaceChildren(
    el("span", { class: "overall" }, [
      el("span", { class: "led", dataset: { tone: healthTone(payload.status) } }),
      overall,
    ]),
    el("span", {
      class: "health-meta",
      text: `v${payload.version || "—"} · ${payload.environment || "—"} · uptime ${formatUptime(payload.uptime_seconds)}`,
    }),
    el("span", { class: "health-meta", text: `chequeo ${formatTimestamp(payload.checked_at)}` })
  );

  const components = Array.isArray(payload.components) ? payload.components : [];
  els.healthGrid.replaceChildren(
    ...components.map((component) =>
      el("div", { class: "health-card" }, [
        el("div", { class: "health-card-top" }, [
          el("span", { class: "health-name", text: component.name }),
          el("span", { class: "health-status" }, [
            el("span", { class: "led", dataset: { tone: healthTone(component.status) } }),
            ` ${COMPONENT_STATUS[component.status] || component.status}`,
          ]),
        ]),
        el("p", { class: "health-detail", text: component.detail || "sin detalle" }),
        el("div", {
          class: "health-latency",
          text: `${formatDuration(component.latency_ms)}${component.critical ? " · crítico" : " · no crítico"}`,
        }),
      ])
    )
  );

  const rows = [
    metaRow("Versión", payload.version || "—"),
    metaRow("Entorno", payload.environment || "—"),
    metaRow("Uptime", formatUptime(payload.uptime_seconds)),
    metaRow("Último chequeo", formatTimestamp(payload.checked_at)),
    metaRow("Especialistas", "Cortex XDR (fase 2)"),
    metaRow("Modelo", "configurado en OLLAMA_CHAT_MODEL"),
    metaRow("Autenticación", "deshabilitada (uso interno)"),
  ];
  els.systemMeta.replaceChildren(...rows.flat());
}

async function refreshHealth() {
  try {
    const response = await fetch("/health", { cache: "no-store" });
    const payload = await response.json();
    state.health = payload;
    applyConnection(payload.status);
    if (state.view === "system") renderHealth(payload);
    if (state.view === "settings") renderDependencies();
  } catch {
    state.health = null;
    applyConnection("unavailable");
    if (state.view === "system") {
      els.healthSummary.replaceChildren(
        el("span", { class: "overall" }, [
          el("span", { class: "led", dataset: { tone: "bad" } }),
          "Sin conexión con el backend",
        ])
      );
      els.healthGrid.replaceChildren();
    }
  }
}

/* --------------------------------------------------------------- restart --- */

const RESTART_LABELS = {
  backend: "Backend (API y agentes)",
  postgres: "PostgreSQL",
  qdrant: "Qdrant",
  "open-webui": "Open WebUI",
};
let restartOptions = null;
let restartDefault = ["backend"];

function restartStatus(message, tone = "") {
  els.restartStatus.textContent = message;
  if (tone) els.restartStatus.dataset.tone = tone;
  else delete els.restartStatus.dataset.tone;
}

function renderRestartOptions() {
  const selected = new Set(restartDefault);
  const items = restartOptions?.items || [
    { name: "backend", label: RESTART_LABELS.backend, available: true, requires_docker: false },
  ];
  els.restartOptions.replaceChildren(
    ...items.map((item) =>
      el("label", { class: `tool-choice${item.available ? "" : " is-disabled"}` }, [
        el("input", {
          type: "checkbox",
          class: "setting-check",
          value: item.name,
          checked: selected.has(item.name),
          disabled: !item.available,
          "data-restart-component": item.name,
        }),
        el("span", { class: "tool-choice-body" }, [
          el("span", { class: "tool-choice-name", text: RESTART_LABELS[item.name] || item.name }),
          el("span", {
            class: "tool-choice-desc",
            text: item.requires_docker
              ? item.available
                ? "Requiere acceso al socket Docker."
                : "No disponible: montá docker-compose.restart.yml y configurá DOCKER_GID."
              : "Se reinicia solo; Docker lo vuelve a levantar.",
          }),
        ]),
      ])
    )
  );
}

async function openRestartModal(components = ["backend"], reason = "") {
  restartDefault = components;
  els.restartModalMessage.textContent =
    reason || "Los cambios quedaron guardados. Elegí los componentes que querés reiniciar.";
  restartStatus("");
  els.restartConfirm.disabled = true;
  renderRestartOptions();
  els.restartModal.showModal();
  try {
    const response = await fetch("/api/v1/system/components", { cache: "no-store" });
    const payload = await response.json().catch(() => null);
    if (response.ok) {
      restartOptions = payload;
      renderRestartOptions();
      if (!payload.enabled) {
        restartStatus("El reinicio desde la plataforma está deshabilitado.", "bad");
        return;
      }
      if (!payload.docker_available) {
        restartStatus(
          "Solo el backend está disponible. Para reiniciar dependencias, montá docker-compose.restart.yml.",
          "warn"
        );
      }
    }
  } catch {
    restartStatus("No se pudieron consultar los componentes; se ofrece el backend.", "warn");
  }
  els.restartConfirm.disabled = false;
}

function selectedRestartComponents() {
  return [...els.restartOptions.querySelectorAll("[data-restart-component]")]
    .filter((input) => input.checked && !input.disabled)
    .map((input) => input.value);
}

async function waitForBackendAndReload() {
  restartStatus("Backend reiniciando. Esperando a que vuelva a responder…", "warn");
  for (let attempt = 0; attempt < 60; attempt += 1) {
    await new Promise((resolve) => setTimeout(resolve, 1500));
    try {
      const response = await fetch("/health/live", { cache: "no-store" });
      if (response.ok) {
        window.location.reload();
        return;
      }
    } catch {
      // Expected while the backend is down.
    }
  }
  restartStatus("El backend no volvió a responder. Revisá los logs del contenedor.", "bad");
}

async function confirmRestart() {
  const components = selectedRestartComponents();
  if (!components.length) {
    restartStatus("Seleccioná al menos un componente.", "bad");
    return;
  }
  els.restartConfirm.disabled = true;
  restartStatus("Ejecutando reinicio…", "warn");
  try {
    const response = await fetch("/api/v1/system/restart", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ components, confirm: true }),
    });
    const payload = await response.json().catch(() => null);
    if (!response.ok) {
      restartStatus(parseApiError(payload, response.status), "bad");
      els.restartConfirm.disabled = false;
      return;
    }
    if (payload.errors && Object.keys(payload.errors).length) {
      const detail = Object.entries(payload.errors)
        .map(([name, message]) => `${RESTART_LABELS[name] || name}: ${message}`)
        .join(" ");
      restartStatus(detail, "bad");
      els.restartConfirm.disabled = false;
      return;
    }
    if (components.includes("backend")) {
      await waitForBackendAndReload();
      return;
    }
    restartStatus(payload.detail || "Componentes reiniciados.", "ok");
    setTimeout(() => els.restartModal.close(), 1200);
  } catch {
    restartStatus("No se pudo contactar al backend.", "bad");
    els.restartConfirm.disabled = false;
  }
}

/* --------------------------------------------------------------- settings --- */

const SOURCE_LABELS = { override: "guardado", env: "entorno", default: "default" };
const DEPENDENCIES = [
  {
    name: "postgres",
    label: "PostgreSQL",
    service: "postgres",
    endpoint: (items) => {
      const host = items.get("postgres_host")?.value ?? "?";
      const port = items.get("postgres_port")?.value ?? "?";
      const database = items.get("postgres_db")?.value ?? "?";
      return `${host}:${port}/${database}`;
    },
  },
  {
    name: "qdrant",
    label: "Qdrant",
    service: "qdrant",
    endpoint: (items) => items.get("qdrant_url")?.value ?? "—",
  },
];

const LLM_DEPENDENCIES = {
  ollama: {
    name: "ollama",
    label: "Ollama",
    service: "ollama (externo)",
    endpoint: (items) => items.get("ollama_base_url")?.value ?? "—",
  },
  openrouter: {
    name: "openrouter",
    label: "OpenRouter",
    service: "openrouter (externo)",
    endpoint: (items) => items.get("openrouter_base_url")?.value ?? "—",
  },
};

function settingsStatus(message, tone = "") {
  els.settingsStatus.textContent = message;
  if (tone) els.settingsStatus.dataset.tone = tone;
  else delete els.settingsStatus.dataset.tone;
}

function settingsItemMap() {
  const map = new Map();
  for (const group of state.settings?.groups || []) {
    for (const item of group.items) map.set(item.key, item);
  }
  return map;
}

function controlFor(item) {
  if (!item.editable) return null;
  if (item.kind === "bool") {
    return el("input", {
      class: "setting-check",
      type: "checkbox",
      checked: Boolean(item.value),
      "data-key": item.key,
      "data-kind": "bool",
      "aria-label": item.label,
    });
  }
  if (item.choices) {
    return el(
      "select",
      { class: "setting-input", "data-key": item.key, "data-kind": "string", "aria-label": item.label },
      item.choices.map((choice) =>
        el("option", { value: choice, text: choice, selected: choice === item.value })
      )
    );
  }
  const numeric = item.kind === "int" || item.kind === "float";
  const secret = item.kind === "secret";
  return el("input", {
    class: "setting-input",
    type: secret ? "password" : numeric ? "number" : "text",
    value: secret ? "" : (item.value ?? ""),
    placeholder: secret ? "definir nueva clave (no se muestra)" : undefined,
    step: item.kind === "float" ? "0.1" : numeric ? "1" : undefined,
    min: item.minimum ?? undefined,
    max: item.maximum ?? undefined,
    "data-key": item.key,
    "data-kind": item.kind,
    "aria-label": item.label,
    autocomplete: secret ? "new-password" : "off",
    spellcheck: "false",
  });
}

function controlValue(control, kind) {
  if (kind === "bool") return control.checked;
  if (kind === "int" || kind === "float") {
    if (control.value.trim() === "") return null;
    return Number(control.value);
  }
  return control.value;
}

function isDirty(item, control) {
  const value = controlValue(control, item.kind);
  if (item.kind === "bool") return value !== Boolean(item.value);
  if (item.kind === "int" || item.kind === "float") {
    return value === null || Number(value) !== Number(item.value);
  }
  return String(value) !== String(item.value ?? "");
}

function renderOllamaModels(models, status, container) {
  const current =
    els.settingsGroups.querySelector('[data-key="ollama_chat_model"]')?.value ?? "";
  const names = models.map((model) => model.name);
  const select = el("select", {
    class: "setting-input ollama-model-select",
    "aria-label": "Modelo de chat disponible en Ollama",
  });
  select.append(el("option", { value: "", text: "Elegir modelo…" }));
  for (const name of names) {
    select.append(el("option", { value: name, text: name, selected: name === current }));
  }
  select.value = names.includes(current) ? current : "";
  select.addEventListener("change", () => {
    if (!select.value) return;
    const chatModel = els.settingsGroups.querySelector('[data-key="ollama_chat_model"]');
    if (!chatModel) return;
    chatModel.value = select.value;
    chatModel.dispatchEvent(new Event("input", { bubbles: true }));
    chatModel.dispatchEvent(new Event("change", { bubbles: true }));
    status.textContent = `Modelo ${select.value} seleccionado. Guardá los cambios para persistirlo.`;
    status.dataset.tone = "warn";
  });
  container.replaceChildren(
    el("div", { class: "ollama-models" }, [
      el("span", { class: "ollama-model-label", text: "Modelo de chat" }),
      select,
    ]),
    el("p", {
      class: "ollama-model-hint",
      text: "La selección actualiza OLLAMA_CHAT_MODEL; usá Guardar para persistirla.",
    })
  );
}

async function testOllamaConnection(input, button, status, container, panel) {
  const url = input.value.trim();
  panel.hidden = false;
  container.replaceChildren();
  delete status.dataset.tone;
  if (!url) {
    status.textContent = "Ingresá una URL antes de probar.";
    status.dataset.tone = "bad";
    return;
  }
  button.disabled = true;
  status.textContent = "Probando conexión…";
  try {
    const response = await fetch("/api/v1/settings/ollama/test", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ base_url: url }),
    });
    const payload = await response.json().catch(() => null);
    if (input.value.trim() !== url) return;
    if (!response.ok) {
      status.textContent = parseApiError(payload, response.status);
      status.dataset.tone = "bad";
      return;
    }
    if (!payload?.ok) {
      status.textContent = payload?.detail || "No se pudo conectar con Ollama.";
      status.dataset.tone = "bad";
      return;
    }
    status.textContent = `${payload.detail} (${payload.latency_ms} ms)`;
    status.dataset.tone = "ok";
    const models = Array.isArray(payload.models) ? payload.models : [];
    if (models.length) {
      renderOllamaModels(models, status, container);
    } else {
      container.replaceChildren(
        el("p", {
          class: "ollama-model-hint",
          text: "No hay modelos. Ejecutá ollama pull en el servidor externo y volvé a probar.",
        })
      );
    }
  } catch {
    if (input.value.trim() !== url) return;
    status.textContent = "No se pudo contactar al backend.";
    status.dataset.tone = "bad";
  } finally {
    button.disabled = false;
  }
}

function ollamaConnectionControls(input) {
  const status = el("p", { class: "ollama-status", role: "status", "aria-live": "polite" });
  const container = el("div", { class: "ollama-models-wrap" });
  const panel = el("div", { class: "ollama-connection", hidden: true }, [status, container]);
  const button = el(
    "button",
    { class: "btn btn-ghost btn-small", type: "button" },
    "Probar conexión"
  );
  button.addEventListener("click", () =>
    testOllamaConnection(input, button, status, container, panel)
  );
  input.addEventListener("input", () => {
    panel.hidden = true;
    status.textContent = "";
    delete status.dataset.tone;
    container.replaceChildren();
  });
  return { button, panel };
}

function renderOpenRouterModels(models, status, container) {
  const current = els.settingsGroups.querySelector('[data-key="openrouter_model"]')?.value ?? "";
  const names = models.map((model) => model.name);
  const select = el("select", {
    class: "setting-input ollama-model-select",
    "aria-label": "Modelo disponible en OpenRouter",
  });
  select.append(el("option", { value: "", text: "Elegir modelo…" }));
  for (const name of names) {
    select.append(el("option", { value: name, text: name, selected: name === current }));
  }
  select.value = names.includes(current) ? current : "";
  select.addEventListener("change", () => {
    if (!select.value) return;
    const model = els.settingsGroups.querySelector('[data-key="openrouter_model"]');
    if (!model) return;
    model.value = select.value;
    model.dispatchEvent(new Event("input", { bubbles: true }));
    model.dispatchEvent(new Event("change", { bubbles: true }));
    status.textContent = `Modelo ${select.value} seleccionado. Guardá los cambios para persistirlo.`;
    status.dataset.tone = "warn";
  });
  container.replaceChildren(
    el("div", { class: "ollama-models" }, [
      el("span", { class: "ollama-model-label", text: "Modelo de OpenRouter" }),
      select,
    ]),
    el("p", {
      class: "ollama-model-hint",
      text: "La selección actualiza OPENROUTER_MODEL; usá Guardar para persistirla.",
    })
  );
}

async function testOpenRouterConnection(input, button, status, container, panel) {
  const url = input.value.trim();
  panel.hidden = false;
  container.replaceChildren();
  delete status.dataset.tone;
  if (!url) {
    status.textContent = "Ingresá una URL antes de probar.";
    status.dataset.tone = "bad";
    return;
  }
  const apiKey = els.settingsGroups.querySelector('[data-key="openrouter_api_key"]')?.value ?? "";
  const model = els.settingsGroups.querySelector('[data-key="openrouter_model"]')?.value ?? "";
  button.disabled = true;
  status.textContent = "Probando conexión…";
  try {
    const response = await fetch("/api/v1/settings/openrouter/test", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        base_url: url,
        api_key: apiKey || null,
        model: model || null,
      }),
    });
    const payload = await response.json().catch(() => null);
    if (input.value.trim() !== url) return;
    if (!response.ok) {
      status.textContent = parseApiError(payload, response.status);
      status.dataset.tone = "bad";
      return;
    }
    if (!payload?.ok) {
      status.textContent = payload?.detail || "No se pudo conectar con OpenRouter.";
      status.dataset.tone = "bad";
      return;
    }
    status.textContent = `${payload.detail} (${payload.latency_ms} ms)`;
    status.dataset.tone = payload.model_available === false ? "warn" : "ok";
    const models = Array.isArray(payload.models) ? payload.models : [];
    if (models.length) {
      renderOpenRouterModels(models, status, container);
    } else {
      container.replaceChildren(
        el("p", {
          class: "ollama-model-hint",
          text: "OpenRouter no devolvió modelos para esta conexión.",
        })
      );
    }
  } catch {
    if (input.value.trim() !== url) return;
    status.textContent = "No se pudo contactar al backend.";
    status.dataset.tone = "bad";
  } finally {
    button.disabled = false;
  }
}

function openrouterConnectionControls(input) {
  const status = el("p", { class: "ollama-status", role: "status", "aria-live": "polite" });
  const container = el("div", { class: "ollama-models-wrap" });
  const panel = el("div", { class: "ollama-connection", hidden: true }, [status, container]);
  const button = el(
    "button",
    { class: "btn btn-ghost btn-small", type: "button" },
    "Probar conexión"
  );
  button.addEventListener("click", () =>
    testOpenRouterConnection(input, button, status, container, panel)
  );
  input.addEventListener("input", () => {
    panel.hidden = true;
    status.textContent = "";
    delete status.dataset.tone;
    container.replaceChildren();
  });
  return { button, panel };
}

function settingRow(item) {
  const control = controlFor(item);
  const connection =
    item.key === "ollama_base_url" && control
      ? ollamaConnectionControls(control)
      : item.key === "openrouter_base_url" && control
        ? openrouterConnectionControls(control)
        : null;
  const readonlyValue = item.secret
    ? item.configured
      ? "definida"
      : "no definida"
    : item.value === "" || item.value === null || item.value === undefined
      ? "—"
      : String(item.value);
  const row = el("div", { class: "setting-row", dataset: { setting: item.key } }, [
    el("div", { class: "setting-info" }, [
      el("div", { class: "setting-title" }, [
        el("span", { class: "setting-label", text: item.label }),
        el("code", { class: "setting-env", text: item.env }),
      ]),
      item.description ? el("p", { class: "setting-desc", text: item.description }) : null,
    ]),
    el("div", { class: "setting-control" }, [
      control || el("code", { class: "setting-value", text: readonlyValue }),
      connection?.button,
      item.secret
        ? el("span", { class: "tag tag-default", text: item.configured ? "definida" : "no definida" })
        : null,
      el("span", { class: `tag tag-${item.source}`, text: SOURCE_LABELS[item.source] || item.source }),
      item.restart_required ? el("span", { class: "tag tag-warn", text: "requiere reinicio" }) : null,
      item.source === "override" && item.editable
        ? el(
            "button",
            {
              class: "setting-reset",
              type: "button",
              on: { click: () => resetSetting(item.key) },
            },
            "Restablecer"
          )
        : null,
      connection?.panel,
    ]),
  ]);

  if (control) {
    const onChange = () => {
      row.dataset.dirty = isDirty(item, control) ? "true" : "false";
      if (item.key === "llm_provider") renderDependencies();
      updateSaveState();
    };
    control.addEventListener("input", onChange);
    control.addEventListener("change", onChange);
  }
  return row;
}

function settingGroup(group) {
  return el("section", { class: "panel settings-group" }, [
    el("header", { class: "settings-group-head" }, [
      el("h2", { text: group.label }),
      group.description ? el("p", { class: "settings-group-desc", text: group.description }) : null,
    ]),
    el("div", { class: "settings-list" }, group.items.map(settingRow)),
  ]);
}

function updateSaveState() {
  const dirty = [...els.settingsGroups.querySelectorAll(".setting-row")].some(
    (row) => row.dataset.dirty === "true"
  );
  els.settingsSave.disabled = !dirty;
}

function renderDependencies() {
  const items = settingsItemMap();
  const components = new Map((state.health?.components || []).map((item) => [item.name, item]));
  const provider = items.get("llm_provider")?.value || "ollama";
  const dependencies = [...DEPENDENCIES, LLM_DEPENDENCIES[provider]].filter(Boolean);
  els.settingsDeps.replaceChildren(
    ...dependencies.map((dependency) => {
      const component = components.get(dependency.name);
      const status = component?.status || "unavailable";
      return el("div", { class: "dep-row" }, [
        el("span", { class: "dep-name" }, [
          el("span", { class: "led", dataset: { tone: healthTone(status) } }),
          dependency.label,
        ]),
        el("code", { class: "dep-endpoint", text: dependency.endpoint(items) }),
        el("span", {
          class: "dep-service",
          text: `${COMPONENT_STATUS[status] || status} · servicio ${dependency.service}`,
        }),
        el("span", { class: "dep-detail", text: component?.detail || "sin datos de health" }),
      ]);
    })
  );
}

function openwebuiStatusNode() {
  return el("p", { class: "settings-status", role: "status", "aria-live": "polite" });
}

async function applyOpenWebUI(status) {
  status.textContent = "Aplicando conexión en Open WebUI…";
  status.dataset.tone = "warn";
  try {
    const response = await fetch("/api/v1/integrations/openwebui/apply", { method: "POST" });
    const payload = await response.json().catch(() => null);
    if (!response.ok) {
      status.textContent = parseApiError(payload, response.status);
      status.dataset.tone = "bad";
      return;
    }
    status.textContent = payload.detail || "Conexión aplicada.";
    status.dataset.tone = "ok";
  } catch {
    status.textContent = "No se pudo contactar al backend.";
    status.dataset.tone = "bad";
  }
}

function openwebuiPanel() {
  const config = state.openwebui;
  if (!config) return null;
  const status = openwebuiStatusNode();
  const apply = el(
    "button",
    {
      class: "btn btn-primary btn-small",
      type: "button",
      disabled: !config.enabled,
      on: { click: () => applyOpenWebUI(status) },
    },
    "Aplicar conexión a Open WebUI"
  );
  const link = el("a", {
    class: "btn btn-quiet btn-small",
    href: config.public_url,
    target: "_blank",
    rel: "noopener noreferrer",
    text: "Abrir Open WebUI",
  });
  return el("section", { class: "panel settings-group openwebui-panel" }, [
    el("header", { class: "settings-group-head" }, [
      el("h2", { text: "Conexión con Open WebUI" }),
      el("p", {
        class: "settings-group-desc",
        text:
          "Estos valores salen de la configuración del backend. Aplicarlos escribe la " +
          "conexión OpenAI-compatible en Open WebUI sin cargarla a mano.",
      }),
    ]),
    el("dl", { class: "integration-grid" }, [
      el("dt", { text: "URL pública" }), el("dd", { text: config.public_url }),
      el("dt", { text: "URL interna" }), el("dd", { text: config.base_url }),
      el("dt", { text: "Endpoint OpenAI" }), el("dd", { text: config.openai_base_url }),
      el("dt", { text: "Modelo" }), el("dd", { text: config.model }),
      el("dt", { text: "API key del adaptador" }),
      el("dd", { text: config.api_key_configured ? "definida" : "sin autenticación" }),
      el("dt", { text: "API key de administración" }),
      el("dd", { text: config.admin_api_key_configured ? "definida" : "no definida" }),
    ]),
    el("div", { class: "actions" }, [apply, link]),
    el("p", {
      class: "hint",
      text:
        "Si Open WebUI tiene autenticación, cargá OPENWEBUI_ADMIN_API_KEY en Configuración. " +
        "El botón no modifica OLLAMA_BASE_URL ni reinicia servicios.",
    }),
    status,
  ]);
}

function renderSettings() {
  if (!state.settings) return;
  const nodes = state.settings.groups.map(settingGroup);
  const integration = openwebuiPanel();
  if (integration) nodes.push(integration);
  els.settingsGroups.replaceChildren(...nodes);
  renderDependencies();
  updateSaveState();
}

function collectChanges() {
  const map = settingsItemMap();
  const values = {};
  const invalid = [];
  for (const control of els.settingsGroups.querySelectorAll("[data-key]")) {
    const item = map.get(control.dataset.key);
    if (!item || !isDirty(item, control)) continue;
    const value = controlValue(control, item.kind);
    if ((item.kind === "int" || item.kind === "float") && (value === null || Number.isNaN(value))) {
      invalid.push(item.label);
      continue;
    }
    values[item.key] = value;
  }
  return { values, invalid };
}

async function saveSettings() {
  const { values, invalid } = collectChanges();
  if (invalid.length) {
    settingsStatus(`Valores inválidos: ${invalid.join(", ")}.`, "bad");
    return;
  }
  if (!Object.keys(values).length) {
    settingsStatus("No hay cambios para guardar.");
    return;
  }
  els.settingsSave.disabled = true;
  try {
    const response = await fetch("/api/v1/settings", {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ values }),
    });
    const payload = await response.json().catch(() => null);
    if (!response.ok) {
      settingsStatus(parseApiError(payload, response.status), "bad");
      updateSaveState();
      return;
    }
    state.settings = payload.snapshot;
    renderSettings();
    const parts = [];
    if (payload.applied.length) parts.push(`Aplicado en caliente: ${payload.applied.join(", ")}`);
    if (payload.requires_restart.length) {
      parts.push(`Requiere reinicio: ${payload.requires_restart.join(", ")}`);
    }
    settingsStatus(`Guardado. ${parts.join(". ")}.`, payload.requires_restart.length ? "warn" : "ok");
    if (payload.requires_restart.length) {
      await openRestartModal(
        ["backend"],
        `Estos cambios requieren reiniciar el backend: ${payload.requires_restart.join(", ")}.`
      );
    }
  } catch {
    settingsStatus("No se pudo contactar al backend.", "bad");
    updateSaveState();
  }
}

async function resetSetting(key) {
  try {
    const response = await fetch(`/api/v1/settings/${encodeURIComponent(key)}`, { method: "DELETE" });
    const payload = await response.json().catch(() => null);
    if (!response.ok) {
      settingsStatus(parseApiError(payload, response.status), "bad");
      return;
    }
    state.settings = payload.snapshot;
    renderSettings();
    settingsStatus(`Restablecido: ${key}.`, "ok");
  } catch {
    settingsStatus("No se pudo contactar al backend.", "bad");
  }
}

async function loadSettings() {
  settingsStatus("Cargando configuración…");
  try {
    const [response, integrationResponse] = await Promise.all([
      fetch("/api/v1/settings", { cache: "no-store" }),
      fetch("/api/v1/integrations/openwebui", { cache: "no-store" }),
    ]);
    const payload = await response.json().catch(() => null);
    if (!response.ok) {
      settingsStatus(parseApiError(payload, response.status), "bad");
      return;
    }
    state.settings = payload;
    state.openwebui = integrationResponse.ok
      ? await integrationResponse.json().catch(() => null)
      : null;
    renderSettings();
    const overrides = payload.overrides.length;
    settingsStatus(
      `${overrides} override(s) guardados en PostgreSQL. Entorno: ${payload.environment}.`
    );
  } catch {
    settingsStatus("No se pudo contactar al backend.", "bad");
  }
}

/* ------------------------------------------------------------------ init --- */

function tickClock() {
  const time = new Date().toLocaleTimeString("es-AR", { timeZone: "UTC", hour12: false });
  els.clock.textContent = `${time} UTC`;
}

function init() {
  window.addEventListener("error", (event) => {
    renderError(`Error inesperado en la consola: ${event.message}`, 0, null);
  });
  window.addEventListener("unhandledrejection", (event) => {
    const reason = event.reason?.message || event.reason || "error desconocido";
    renderError(`Error inesperado en la consola: ${reason}`, 0, null);
  });

  document.querySelectorAll(".rail-btn").forEach((button) => {
    button.addEventListener("click", () => setView(button.dataset.view));
  });

  els.form.addEventListener("submit", onSubmit);
  els.query.addEventListener("input", updateCounter);
  els.query.addEventListener("keydown", (event) => {
    if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
      event.preventDefault();
      els.form.requestSubmit();
    }
  });
  els.cancel.addEventListener("click", () => state.controller?.abort());
  els.clear.addEventListener("click", () => {
    els.form.reset();
    updateCounter();
    showFormError("");
    renderEmpty();
  });
  document.querySelectorAll(".example").forEach((button) => {
    button.addEventListener("click", () => {
      els.query.value = button.dataset.example || "";
      updateCounter();
      showFormError("");
      els.query.focus();
    });
  });
  els.clearHistory.addEventListener("click", () => {
    if (!loadHistory().length) return;
    if (window.confirm("¿Vaciar todo el historial local de este navegador?")) {
      persistHistory([]);
      renderHistory();
    }
  });
  els.refreshHealth.addEventListener("click", refreshHealth);
  els.settingsSave.addEventListener("click", saveSettings);
  els.settingsRefresh.addEventListener("click", loadSettings);
  els.settingsRestart.addEventListener("click", () =>
    openRestartModal(["backend"], "Reinicio manual solicitado desde Configuración.")
  );
  els.restartModalClose.addEventListener("click", () => els.restartModal.close());
  els.restartCancel.addEventListener("click", () => els.restartModal.close());
  els.restartConfirm.addEventListener("click", confirmRestart);
  els.restartModal.addEventListener("click", (event) => {
    if (event.target === els.restartModal) els.restartModal.close();
  });
  agents = createAgentsController({
    els,
    state,
    el,
    emptyNote,
    parseApiError,
    formatTimestamp,
  });
  agents.render();
  incidents = createIncidentsController({
    els,
    state,
    el,
    emptyNote,
    statusBadge,
    bulletList,
    parseApiError,
    formatTimestamp,
    statusLabel,
    truncate,
    shortId,
    formatBytes,
  });
  els.incidentsRefresh.addEventListener("click", () => incidents.loadIncidents());
  els.incidentForm.addEventListener("submit", incidents.createIncident);
  els.agentsRefresh.addEventListener("click", () => agents.loadAgents());
  els.agentsNew.addEventListener("click", () => agents.startCreate());
  els.logModalClose.addEventListener("click", () => els.logModal.close());
  els.logModal.addEventListener("click", (event) => {
    if (event.target === els.logModal) els.logModal.close();
  });

  updateCounter();
  renderEmpty();
  renderHistory();
  setView("consult");
  tickClock();
  setInterval(tickClock, 1000);
  refreshHealth();
  state.healthTimer = setInterval(refreshHealth, HEALTH_INTERVAL_MS);
}

init();
