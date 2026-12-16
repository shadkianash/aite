/**
 * Agent catalog and editor.
 *
 * Profiles are data: the backend persists edits and rebuilds the supervisor.
 * Knowledge uploads go straight to the agent's RAG collections.
 */

const STEPS = ["Identidad", "Instrucciones", "Revisión"];
const FALLBACK_TOOLS = [
  {
    name: "get_incident_context",
    label: "Contexto del incidente",
    description: "Metadatos y archivos del incidente.",
    configured: true,
    requires_configuration: false,
  },
  {
    name: "search_documentation",
    label: "Repositorio documental",
    description: "Documentación aprobada en Qdrant.",
    configured: true,
    requires_configuration: false,
  },
  {
    name: "search_web",
    label: "Búsqueda web",
    description: "Requiere configurar WEB_SEARCH_URL.",
    configured: false,
    requires_configuration: true,
  },
  {
    name: "search_vendor_sites",
    label: "Sitios de fabricantes",
    description: "URLs configuradas por agente, con login opcional.",
    configured: true,
    requires_configuration: true,
  },
];

const AUTH_LABELS = {
  none: "Sin login",
  basic: "HTTP Basic",
  form: "Formulario POST",
};

function emptyDraft() {
  return {
    key: "",
    label: "",
    vendor: "",
    product: "",
    aliases: "",
    system_prompt: "",
    tools: ["get_incident_context", "search_documentation"],
    search_urls: "",
    search_auth_type: "none",
    search_login_url: "",
    search_username: "",
    search_password: "",
    clear_search_password: false,
    search_username_field: "username",
    search_password_field: "password",
    search_query_param: "q",
    search_result_selector: "",
    enabled: true,
  };
}

export function createAgentsController({
  els,
  state,
  el,
  emptyNote,
  parseApiError,
  formatTimestamp,
}) {
  let draft = emptyDraft();
  let step = 0;
  let tools = FALLBACK_TOOLS;
  let editingKey = null;
  let knowledge = [];
  let knowledgeStatus = null;
  state.agentCreating = false;

  function statusNode() {
    if (!state.agentStatus) return null;
    return el("p", {
      class: "settings-status",
      role: "status",
      dataset: { tone: state.agentStatus.tone || "" },
      text: state.agentStatus.message,
    });
  }

  function knowledgeStatusNode() {
    if (!knowledgeStatus) return null;
    return el("p", {
      class: "settings-status",
      role: "status",
      dataset: { tone: knowledgeStatus.tone || "" },
      text: knowledgeStatus.message,
    });
  }

  function setStatus(message, tone = "") {
    state.agentStatus = message ? { message, tone } : null;
  }

  function setKnowledgeStatus(message, tone = "") {
    knowledgeStatus = message ? { message, tone } : null;
  }

  function field(label, input, hint = null) {
    return el("div", { class: "field" }, [
      el("label", { text: label }),
      input,
      hint ? el("p", { class: "hint", text: hint }) : null,
    ]);
  }

  function textInput(key, placeholder, maxlength = "160", readonly = false) {
    return el("input", {
      type: "text",
      value: draft[key],
      maxlength,
      placeholder,
      autocomplete: "off",
      readonly: readonly || undefined,
      on: { input: (event) => { draft[key] = event.target.value; } },
    });
  }

  function textArea(key, rows, placeholder, maxlength = null) {
    return el("textarea", {
      rows,
      maxlength: maxlength || undefined,
      placeholder,
      on: { input: (event) => { draft[key] = event.target.value; } },
    }, draft[key]);
  }

  function selectInput(key, choices) {
    return el(
      "select",
      { on: { change: (event) => { draft[key] = event.target.value; } } },
      choices.map(([value, label]) =>
        el("option", { value, text: label, selected: value === draft[key] })
      )
    );
  }

  function parseAliases() {
    return draft.aliases
      .split(/[\n,]/)
      .map((value) => value.trim())
      .filter(Boolean);
  }

  function parseUrls() {
    return draft.search_urls
      .split(/\n/)
      .map((value) => value.trim())
      .filter(Boolean);
  }

  function validateIdentity(requireKey = true) {
    if (requireKey && !/^[a-z][a-z0-9_]{2,39}$/.test(draft.key.trim().toLowerCase())) {
      return "La clave debe empezar con minúscula y usar solo minúsculas, números y _ (3 a 40).";
    }
    if (draft.label.trim().length < 3) return "El nombre visible necesita al menos 3 caracteres.";
    if (draft.vendor.trim().length < 2) return "Indicá el fabricante.";
    if (draft.product.trim().length < 2) return "Indicá el producto.";
    if (!parseAliases().length) return "Indicá al menos un alias para detectar el producto.";
    return null;
  }

  function stepIndicator() {
    return el(
      "div",
      { class: "wizard-steps" },
      STEPS.map((label, index) =>
        el("span", {
          class:
            "wizard-step" +
            (index === step ? " is-active" : "") +
            (index < step ? " is-done" : ""),
          text: `${index + 1}. ${label}`,
        })
      )
    );
  }

  function toolChoices() {
    return el(
      "div",
      { class: "tool-choices" },
      tools.map((tool) => {
        const disabled = tool.requires_configuration && !tool.configured;
        const checkbox = el("input", {
          type: "checkbox",
          class: "setting-check",
          value: tool.name,
          checked: draft.tools.includes(tool.name),
          disabled,
          on: {
            change: (event) => {
              if (event.target.checked) {
                if (!draft.tools.includes(tool.name)) draft.tools.push(tool.name);
              } else {
                draft.tools = draft.tools.filter((name) => name !== tool.name);
              }
            },
          },
        });
        return el("label", { class: `tool-choice${disabled ? " is-disabled" : ""}` }, [
          checkbox,
          el("span", { class: "tool-choice-body" }, [
            el("span", { class: "tool-choice-name", text: tool.label }),
            el("span", { class: "tool-choice-desc", text: tool.description }),
            disabled
              ? el("span", {
                  class: "tool-choice-warning",
                  text: "Configurá la búsqueda web en Configuración para habilitarla.",
                })
              : null,
          ]),
        ]);
      })
    );
  }

  function identityStep() {
    return el("div", {}, [
      field("Clave técnica", textInput("key", "trellix_edr", "40"), "Única, sin espacios. Ej.: trellix_edr."),
      field("Nombre visible", textInput("label", "Trellix Endpoint Security"), null),
      field("Fabricante", textInput("vendor", "Trellix"), null),
      field("Producto", textInput("product", "Endpoint Security"), null),
      field(
        "Aliases de detección",
        el("textarea", {
          rows: "3",
          placeholder: "trellix, mcafee epo, mcafee ens",
          on: { input: (event) => { draft.aliases = event.target.value; } },
        }, draft.aliases),
        "Separados por coma o salto de línea. Se usan para enrutar consultas."
      ),
      el("div", { class: "wizard-nav" }, [
        el("button", { type: "button", class: "btn btn-primary", on: { click: nextFromIdentity } }, "Siguiente"),
      ]),
    ]);
  }

  function nextFromIdentity() {
    const error = validateIdentity();
    if (error) {
      setStatus(error, "bad");
      render();
      return;
    }
    draft.key = draft.key.trim().toLowerCase();
    draft.label = draft.label.trim();
    draft.vendor = draft.vendor.trim();
    draft.product = draft.product.trim();
    step = 1;
    setStatus("");
    render();
  }

  function instructionsStep() {
    return el("div", {}, [
      el("p", {
        class: "setting-desc",
        text:
          "Estas instrucciones se combinan con las reglas comunes de evidencia, seguridad y " +
          "prohibición de remediación automática. Si las dejás vacías, se usa una plantilla.",
      }),
      field("Herramientas", toolChoices(), "El agente solo ejecuta las herramientas seleccionadas."),
      field(
        "Instrucciones del especialista",
        el("textarea", {
          rows: "10",
          maxlength: "8000",
          placeholder: `Sos un especialista senior en ${draft.vendor} ${draft.product}...`,
          on: { input: (event) => { draft.system_prompt = event.target.value; } },
        }, draft.system_prompt),
        null
      ),
      el("div", { class: "wizard-nav" }, [
        el("button", { type: "button", class: "btn btn-quiet", on: { click: () => { step = 0; render(); } } }, "Atrás"),
        el("button", { type: "button", class: "btn btn-primary", on: { click: () => { step = 2; setStatus(""); render(); } } }, "Revisar"),
      ]),
    ]);
  }

  function reviewStep() {
    const aliases = parseAliases();
    return el("div", {}, [
      el("dl", { class: "wizard-review" }, [
        el("dt", { text: "Clave" }), el("dd", { text: draft.key }),
        el("dt", { text: "Nombre" }), el("dd", { text: draft.label }),
        el("dt", { text: "Fabricante / producto" }), el("dd", { text: `${draft.vendor} / ${draft.product}` }),
        el("dt", { text: "Aliases" }), el("dd", { text: aliases.join(", ") }),
        el("dt", { text: "Herramientas" }),
        el("dd", {
          text:
            draft.tools
              .map((name) => tools.find((tool) => tool.name === name)?.label || name)
              .join(", ") || "Ninguna",
        }),
        el("dt", { text: "Instrucciones" }),
        el("dd", { text: draft.system_prompt.trim() || "Plantilla automática" }),
      ]),
      el("div", { class: "wizard-nav" }, [
        el("button", { type: "button", class: "btn btn-quiet", on: { click: () => { step = 1; render(); } } }, "Atrás"),
        el(
          "button",
          {
            type: "button",
            class: "btn btn-primary",
            id: "agent-create-btn",
            disabled: state.agentCreating,
            on: { click: createAgent },
          },
          state.agentCreating ? "Creando…" : "Crear agente"
        ),
      ]),
    ]);
  }

  function editView() {
    const agent = state.agents.find((item) => item.key === editingKey);
    if (!agent) {
      editingKey = null;
      return null;
    }
    return el("div", { class: "agent-edit" }, [
      el("div", { class: "agent-edit-head" }, [
        el("div", {}, [
          el("p", { class: "eyebrow", text: agent.builtin ? "Perfil integrado" : "Perfil personalizado" }),
          el("h2", { text: `Editar ${agent.label}` }),
          el("p", {
            class: "hint",
            text: agent.builtin
              ? "Los cambios se guardan como override del perfil integrado."
              : "Los cambios se aplican al supervisor en caliente.",
          }),
        ]),
        el("span", { class: "agent-card-key", text: agent.key }),
      ]),
      statusNode(),
      field("Clave técnica", textInput("key", "", "40", true), "La clave no se puede cambiar."),
      field("Nombre visible", textInput("label", "Nombre del agente"), null),
      field("Fabricante", textInput("vendor", "Fabricante"), null),
      field("Producto", textInput("product", "Producto"), null),
      field(
        "Aliases de detección",
        textArea("aliases", 3, "trellix, mcafee epo"),
        "Separados por coma o salto de línea."
      ),
      field(
        "Instrucciones del especialista",
        textArea("system_prompt", 10, "Sos un especialista senior...", "8000"),
        "Se combinan con las reglas comunes de evidencia y seguridad."
      ),
      field("Herramientas", toolChoices(), "El agente solo ejecuta las herramientas seleccionadas."),
      el("label", { class: "tool-choice agent-enabled" }, [
        el("input", {
          type: "checkbox",
          class: "setting-check",
          checked: draft.enabled,
          on: { change: (event) => { draft.enabled = event.target.checked; } },
        }),
        el("span", { class: "tool-choice-body" }, [
          el("span", { class: "tool-choice-name", text: "Agente habilitado" }),
          el("span", {
            class: "tool-choice-desc",
            text: "Si lo deshabilitás, deja de estar disponible para el supervisor.",
          }),
        ]),
      ]),
      searchSection(),
      el("div", { class: "wizard-nav" }, [
        el("button", { type: "button", class: "btn btn-quiet", on: { click: cancelEdit } }, "Cancelar"),
        el(
          "button",
          {
            type: "button",
            class: "btn btn-primary",
            disabled: state.agentCreating,
            on: { click: saveEdit },
          },
          state.agentCreating ? "Guardando…" : "Guardar cambios"
        ),
      ]),
      knowledgeSection(agent),
    ]);
  }

  function searchSection() {
    return el("section", { class: "agent-edit-section" }, [
      el("h3", { text: "Búsqueda en sitios del fabricante" }),
      el("p", {
        class: "setting-desc",
        text:
          "Estas URLs se consultan solo para este agente. Si una URL incluye {query}, se " +
          "reemplaza por la consulta; si no, se agrega el parámetro de búsqueda indicado.",
      }),
      field(
        "URLs permitidas",
        textArea("search_urls", 4, "https://docs.fabricante.com/search?q={query}\nhttps://soporte.fabricante.com/"),
        "Una URL por línea. Se bloquean redes privadas salvo que el administrador habilite VENDOR_SEARCH_ALLOW_PRIVATE."
      ),
      el("div", { class: "agent-edit-grid" }, [
        field("Autenticación", selectInput("search_auth_type", Object.entries(AUTH_LABELS)), null),
        field("Parámetro de consulta", textInput("search_query_param", "q", "100"), null),
        field(
          "Selector CSS de resultados",
          textInput("search_result_selector", ".search-results, main article", "300"),
          "Opcional. Si se define, se extrae solo ese contenido; si falla, se usa la página completa."
        ),
        field("URL de login", textInput("search_login_url", "https://fabricante.com/login", "500"), null),
        field("Usuario", textInput("search_username", "usuario", "255"), null),
        field(
          "Contraseña",
          el("input", {
            type: "password",
            value: "",
            maxlength: "500",
            autocomplete: "new-password",
            placeholder: state.agents.find((item) => item.key === editingKey)?.search_password_configured
              ? "definida (dejar vacío para conservar)"
              : "sin definir",
            on: { input: (event) => { draft.search_password = event.target.value; } },
          }),
          "Se guarda en el backend y nunca se devuelve al navegador."
        ),
        state.agents.find((item) => item.key === editingKey)?.search_password_configured
          ? el("label", { class: "tool-choice" }, [
              el("input", {
                type: "checkbox",
                class: "setting-check",
                checked: draft.clear_search_password,
                on: { change: (event) => { draft.clear_search_password = event.target.checked; } },
              }),
              el("span", { class: "tool-choice-body" }, [
                el("span", { class: "tool-choice-name", text: "Borrar contraseña guardada" }),
                el("span", {
                  class: "tool-choice-desc",
                  text: "Se elimina al guardar; el resto de la configuración se conserva.",
                }),
              ]),
            ])
          : null,
        field("Campo usuario", textInput("search_username_field", "username", "100"), null),
        field("Campo contraseña", textInput("search_password_field", "password", "100"), null),
      ]),
    ]);
  }

  function knowledgeSection(agent) {
    const fileInput = el("input", {
      type: "file",
      id: "agent-knowledge-files",
      multiple: true,
      accept: ".md,.txt,.html,.htm,.json,.csv,.xml,.pdf",
    });
    const docType = el("select", { id: "agent-knowledge-doc-type" }, [
      el("option", { value: "official", text: "Documentación oficial" }),
      el("option", { value: "internal", text: "Procedimiento interno", selected: true }),
      el("option", { value: "technical_reference", text: "Referencia técnica" }),
    ]);
    const approval = el("select", { id: "agent-knowledge-approval" }, [
      el("option", { value: "approved", text: "Aprobado e indexar", selected: true }),
      el("option", { value: "draft", text: "Borrador (no indexar)" }),
    ]);
    const version = el("input", { id: "agent-knowledge-version", type: "text", maxlength: "80", placeholder: "8.5" });
    const category = el("input", { id: "agent-knowledge-category", type: "text", maxlength: "120", placeholder: "troubleshooting" });
    const upload = el(
      "button",
      { type: "button", class: "btn btn-primary", on: { click: () => uploadKnowledge(agent.key) } },
      "Subir documentación"
    );
    const docs = knowledge.length
      ? el("div", { class: "knowledge-list" }, knowledge.map(knowledgeRow))
      : emptyNote("Este agente todavía no tiene documentación cargada.");
    return el("section", { class: "agent-edit-section" }, [
      el("h3", { text: "Knowledge base RAG del agente" }),
      el("p", {
        class: "setting-desc",
        text:
          "Los documentos aprobados se indexan en Qdrant con filtro por agente. " +
          "PDF, Markdown, texto, HTML, JSON, CSV y XML. Los borradores no se indexan.",
      }),
      knowledgeStatusNode(),
      el("div", { class: "agent-edit-grid" }, [
        field("Archivos", fileInput, null),
        field("Tipo de documento", docType, null),
        field("Versión", version, null),
        field("Categoría", category, null),
        field("Aprobación", approval, null),
      ]),
      el("div", { class: "agent-edit-actions" }, [upload]),
      docs,
    ]);
  }

  function knowledgeRow(document) {
    const pending = document.status !== "indexed";
    return el("div", { class: "knowledge-row" }, [
      el("div", { class: "knowledge-main" }, [
        el("span", { class: "knowledge-name", text: document.filename }),
        el("span", {
          class: "knowledge-meta",
          text: `${document.doc_type} · ${document.status} · ${document.chunk_count} chunk(s) · ${formatTimestamp(document.created_at)}`,
        }),
        document.error ? el("span", { class: "knowledge-error", text: document.error }) : null,
      ]),
      el("div", { class: "knowledge-actions" }, [
        pending
          ? el(
              "button",
              {
                type: "button",
                class: "btn btn-quiet btn-small",
                on: { click: () => approveKnowledge(document) },
              },
              "Aprobar e indexar"
            )
          : null,
        el(
          "button",
          {
            type: "button",
            class: "btn btn-quiet btn-small",
            on: { click: () => deleteKnowledge(document) },
          },
          "Eliminar"
        ),
      ]),
    ]);
  }

  function agentCard(agent) {
    return el("div", { class: "agent-card" }, [
      el("div", { class: "agent-card-head" }, [
        el("span", { class: "agent-card-name", text: agent.label }),
        el("span", { class: "agent-card-key", text: agent.key }),
      ]),
      el("div", {
        class: "agent-card-meta",
        text:
          `${agent.vendor} · ${agent.product} · ` +
          (agent.builtin ? (agent.overridden ? "integrado personalizado" : "incluido") : `creado ${formatTimestamp(agent.created_at)}`),
      }),
      el("div", { class: "agent-card-meta", text: `Aliases: ${(agent.aliases || []).join(", ")}` }),
      el("div", {
        class: "agent-card-meta",
        text: `Herramientas: ${(agent.tools || []).join(", ") || "—"}`,
      }),
      el("div", {
        class: "agent-card-meta",
        text:
          `${agent.enabled ? "habilitado" : "deshabilitado"} · ` +
          `${(agent.search_urls || []).length} URL(s) de fabricante · ` +
          `${agent.search_password_configured ? "login configurado" : "sin login"}`,
      }),
      agent.editable || !agent.builtin
        ? el("div", { class: "agent-card-actions" }, [
            agent.editable
              ? el(
                  "button",
                  {
                    type: "button",
                    class: "btn btn-quiet",
                    on: { click: () => startEdit(agent) },
                  },
                  "Editar"
                )
              : null,
            agent.builtin && agent.overridden
              ? el(
                  "button",
                  {
                    type: "button",
                    class: "btn btn-quiet",
                    on: { click: () => resetAgent(agent) },
                  },
                  "Restablecer"
                )
              : null,
            !agent.builtin
              ? el(
                  "button",
                  {
                    type: "button",
                    class: "btn btn-quiet",
                    on: { click: () => deleteAgent(agent) },
                  },
                  "Eliminar"
                )
              : null,
          ])
        : null,
    ]);
  }

  function renderList() {
    if (!state.agents.length) {
      els.agentList.replaceChildren(emptyNote("No hay agentes disponibles."));
      return;
    }
    els.agentList.replaceChildren(...state.agents.map(agentCard));
  }

  function renderWizard() {
    const edit = editingKey ? editView() : null;
    if (edit) {
      els.agentWizard.replaceChildren(edit);
      return;
    }
    const nodes = [
      stepIndicator(),
      statusNode(),
      step === 0 ? identityStep() : step === 1 ? instructionsStep() : reviewStep(),
    ];
    els.agentWizard.replaceChildren(...nodes.filter(Boolean));
  }

  async function loadAgents() {
    els.agentList.replaceChildren(emptyNote("Cargando agentes…"));
    try {
      const [agentsResponse, toolsResponse] = await Promise.all([
        fetch("/api/v1/agents", { cache: "no-store" }),
        fetch("/api/v1/agents/tools", { cache: "no-store" }),
      ]);
      const payload = await agentsResponse.json().catch(() => null);
      if (!agentsResponse.ok) {
        setStatus(parseApiError(payload, agentsResponse.status), "bad");
        els.agentList.replaceChildren(emptyNote("No se pudieron cargar los agentes."));
        renderWizard();
        return;
      }
      if (toolsResponse.ok) {
        const catalog = await toolsResponse.json().catch(() => null);
        if (Array.isArray(catalog?.items) && catalog.items.length) tools = catalog.items;
      }
      state.agents = payload.items || [];
      renderList();
      renderWizard();
    } catch {
      setStatus("No se pudo contactar al backend.", "bad");
      els.agentList.replaceChildren(emptyNote("No se pudieron cargar los agentes."));
      renderWizard();
    }
  }

  function startEdit(agent) {
    editingKey = agent.key;
    draft = {
      ...emptyDraft(),
      key: agent.key,
      label: agent.label,
      vendor: agent.vendor,
      product: agent.product,
      aliases: (agent.aliases || []).join(", "),
      system_prompt: agent.system_prompt || "",
      tools: [...(agent.tools || [])],
      search_urls: (agent.search_urls || []).join("\n"),
      search_auth_type: agent.search_auth_type || "none",
      search_login_url: agent.search_login_url || "",
      search_username: agent.search_username || "",
      search_password: "",
      clear_search_password: false,
      search_username_field: agent.search_username_field || "username",
      search_password_field: agent.search_password_field || "password",
      search_query_param: agent.search_query_param || "q",
      search_result_selector: agent.search_result_selector || "",
      enabled: agent.enabled !== false,
    };
    setStatus("");
    setKnowledgeStatus("");
    knowledge = [];
    renderWizard();
    loadKnowledge(agent.key);
  }

  function cancelEdit() {
    editingKey = null;
    knowledge = [];
    setStatus("");
    setKnowledgeStatus("");
    step = 0;
    draft = emptyDraft();
    renderWizard();
  }

  function startCreate() {
    cancelEdit();
  }

  function editBody() {
    const body = {
      label: draft.label.trim(),
      vendor: draft.vendor.trim(),
      product: draft.product.trim(),
      aliases: parseAliases(),
      system_prompt: draft.system_prompt.trim() || null,
      tools: draft.tools,
      enabled: draft.enabled,
      search_urls: parseUrls(),
      search_auth_type: draft.search_auth_type,
      search_login_url: draft.search_login_url.trim() || null,
      search_username: draft.search_username.trim() || null,
      search_username_field: draft.search_username_field.trim() || "username",
      search_password_field: draft.search_password_field.trim() || "password",
      search_query_param: draft.search_query_param.trim() || "q",
      search_result_selector: draft.search_result_selector.trim(),
    };
    if (draft.search_password) body.search_password = draft.search_password;
    if (draft.clear_search_password) body.clear_search_password = true;
    return body;
  }

  async function saveEdit() {
    if (state.agentCreating) return;
    const error = validateIdentity(false);
    if (error) {
      setStatus(error, "bad");
      renderWizard();
      return;
    }
    state.agentCreating = true;
    setStatus("Guardando cambios y recargando el supervisor…", "warn");
    renderWizard();
    try {
      const response = await fetch(`/api/v1/agents/${encodeURIComponent(editingKey)}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(editBody()),
      });
      const payload = await response.json().catch(() => null);
      if (!response.ok) {
        setStatus(parseApiError(payload, response.status), "bad");
        return;
      }
      setStatus(`Agente ${payload.label} actualizado y disponible.`, "ok");
      draft.system_prompt = payload.system_prompt || draft.system_prompt;
      draft.label = payload.label || draft.label;
      draft.search_password = "";
      draft.clear_search_password = false;
      await loadAgents();
      await loadKnowledge(editingKey);
    } catch {
      setStatus("No se pudo contactar al backend.", "bad");
    } finally {
      state.agentCreating = false;
      renderWizard();
    }
  }

  async function createAgent() {
    if (state.agentCreating) return;
    state.agentCreating = true;
    setStatus("Creando agente y recargando el supervisor…", "warn");
    renderWizard();
    try {
      const response = await fetch("/api/v1/agents", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          key: draft.key,
          label: draft.label,
          vendor: draft.vendor,
          product: draft.product,
          aliases: parseAliases(),
          system_prompt: draft.system_prompt.trim() || null,
          tools: draft.tools,
        }),
      });
      const payload = await response.json().catch(() => null);
      if (!response.ok) {
        setStatus(parseApiError(payload, response.status), "bad");
        renderWizard();
        return;
      }
      draft = emptyDraft();
      step = 0;
      setStatus(`Agente ${payload.label} creado y disponible para el supervisor.`, "ok");
      await loadAgents();
    } catch {
      setStatus("No se pudo contactar al backend.", "bad");
    } finally {
      state.agentCreating = false;
      renderWizard();
    }
  }

  async function deleteAgent(agent) {
    if (!window.confirm(`¿Eliminar el agente ${agent.label}?`)) return;
    setStatus(`Eliminando ${agent.label}…`, "warn");
    try {
      const response = await fetch(`/api/v1/agents/${encodeURIComponent(agent.key)}`, {
        method: "DELETE",
      });
      if (!response.ok) {
        const payload = await response.json().catch(() => null);
        setStatus(parseApiError(payload, response.status), "bad");
        return;
      }
      if (editingKey === agent.key) cancelEdit();
      setStatus(`Agente ${agent.label} eliminado.`, "ok");
      await loadAgents();
    } catch {
      setStatus("No se pudo contactar al backend.", "bad");
      renderWizard();
    }
  }

  async function resetAgent(agent) {
    if (!window.confirm(`¿Restablecer ${agent.label} a su perfil original?`)) return;
    setStatus(`Restableciendo ${agent.label}…`, "warn");
    try {
      const response = await fetch(`/api/v1/agents/${encodeURIComponent(agent.key)}`, {
        method: "DELETE",
      });
      if (!response.ok) {
        const payload = await response.json().catch(() => null);
        setStatus(parseApiError(payload, response.status), "bad");
        return;
      }
      if (editingKey === agent.key) cancelEdit();
      setStatus(`${agent.label} restablecido.`, "ok");
      await loadAgents();
    } catch {
      setStatus("No se pudo contactar al backend.", "bad");
      renderWizard();
    }
  }

  async function loadKnowledge(key) {
    try {
      const response = await fetch(`/api/v1/agents/${encodeURIComponent(key)}/knowledge`, {
        cache: "no-store",
      });
      const payload = await response.json().catch(() => null);
      if (!response.ok) {
        setKnowledgeStatus(parseApiError(payload, response.status), "bad");
        return;
      }
      knowledge = payload.items || [];
      if (editingKey === key) renderWizard();
    } catch {
      setKnowledgeStatus("No se pudo cargar la documentación del agente.", "bad");
    }
  }

  async function uploadKnowledge(key) {
    const input = els.agentWizard.querySelector("#agent-knowledge-files");
    if (!input?.files?.length) {
      setKnowledgeStatus("Seleccioná al menos un archivo.", "bad");
      renderWizard();
      return;
    }
    const form = new FormData();
    for (const file of input.files) form.append("files", file);
    form.append("doc_type", els.agentWizard.querySelector("#agent-knowledge-doc-type")?.value || "internal");
    form.append("approval_status", els.agentWizard.querySelector("#agent-knowledge-approval")?.value || "approved");
    const version = els.agentWizard.querySelector("#agent-knowledge-version")?.value?.trim();
    const category = els.agentWizard.querySelector("#agent-knowledge-category")?.value?.trim();
    if (version) form.append("version", version);
    if (category) form.append("category", category);
    setKnowledgeStatus("Subiendo e indexando documentación…", "warn");
    renderWizard();
    try {
      const response = await fetch(`/api/v1/agents/${encodeURIComponent(key)}/knowledge`, {
        method: "POST",
        body: form,
      });
      const payload = await response.json().catch(() => null);
      if (!response.ok) {
        setKnowledgeStatus(parseApiError(payload, response.status), "bad");
        renderWizard();
        return;
      }
      setKnowledgeStatus("Documentación cargada.", "ok");
      await loadKnowledge(key);
    } catch {
      setKnowledgeStatus("No se pudo contactar al backend.", "bad");
      renderWizard();
    }
  }

  async function approveKnowledge(document) {
    setKnowledgeStatus(`Aprobando ${document.filename}…`, "warn");
    renderWizard();
    try {
      const response = await fetch(
        `/api/v1/agents/${encodeURIComponent(editingKey)}/knowledge/${encodeURIComponent(document.id)}/approve`,
        { method: "POST" }
      );
      const payload = await response.json().catch(() => null);
      if (!response.ok) {
        setKnowledgeStatus(parseApiError(payload, response.status), "bad");
        renderWizard();
        return;
      }
      setKnowledgeStatus(`${document.filename} aprobado e indexado.`, "ok");
      await loadKnowledge(editingKey);
    } catch {
      setKnowledgeStatus("No se pudo contactar al backend.", "bad");
      renderWizard();
    }
  }

  async function deleteKnowledge(document) {
    if (!window.confirm(`¿Eliminar ${document.filename} del knowledge base?`)) return;
    setKnowledgeStatus(`Eliminando ${document.filename}…`, "warn");
    renderWizard();
    try {
      const response = await fetch(
        `/api/v1/agents/${encodeURIComponent(editingKey)}/knowledge/${encodeURIComponent(document.id)}`,
        { method: "DELETE" }
      );
      if (!response.ok) {
        const payload = await response.json().catch(() => null);
        setKnowledgeStatus(parseApiError(payload, response.status), "bad");
        renderWizard();
        return;
      }
      setKnowledgeStatus(`${document.filename} eliminado.`, "ok");
      await loadKnowledge(editingKey);
    } catch {
      setKnowledgeStatus("No se pudo contactar al backend.", "bad");
      renderWizard();
    }
  }

  function render() {
    renderWizard();
  }

  return { loadAgents, render, startCreate };
}
