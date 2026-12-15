/**
 * Agent wizard: create config-driven specialists without executing generated code.
 * The backend persists the profile and rebuilds the supervisor at runtime.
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
];

export function createAgentsController({
  els,
  state,
  el,
  emptyNote,
  parseApiError,
  formatTimestamp,
}) {
  const draft = {
    key: "",
    label: "",
    vendor: "",
    product: "",
    aliases: "",
    system_prompt: "",
    tools: ["get_incident_context", "search_documentation"],
  };
  let step = 0;
  let tools = FALLBACK_TOOLS;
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

  function setStatus(message, tone = "") {
    state.agentStatus = message ? { message, tone } : null;
  }

  function field(label, input, hint = null) {
    return el("div", { class: "field" }, [
      el("label", { text: label }),
      input,
      hint ? el("p", { class: "hint", text: hint }) : null,
    ]);
  }

  function textInput(key, placeholder, maxlength = "160") {
    return el("input", {
      type: "text",
      value: draft[key],
      maxlength,
      placeholder,
      autocomplete: "off",
      on: { input: (event) => { draft[key] = event.target.value; } },
    });
  }

  function parseAliases() {
    return draft.aliases
      .split(/[\n,]/)
      .map((value) => value.trim())
      .filter(Boolean);
  }

  function validateIdentity() {
    if (!/^[a-z][a-z0-9_]{2,39}$/.test(draft.key.trim().toLowerCase())) {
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

  function renderWizard() {
    const nodes = [
      stepIndicator(),
      statusNode(),
      step === 0 ? identityStep() : step === 1 ? instructionsStep() : reviewStep(),
    ];
    els.agentWizard.replaceChildren(...nodes.filter(Boolean));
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
          (agent.builtin ? "incluido" : `creado ${formatTimestamp(agent.created_at)}`),
      }),
      el("div", { class: "agent-card-meta", text: `Aliases: ${(agent.aliases || []).join(", ")}` }),
      el("div", {
        class: "agent-card-meta",
        text: `Herramientas: ${(agent.tools || []).join(", ") || "—"}`,
      }),
      agent.builtin
        ? null
        : el("div", { class: "agent-card-actions" }, [
            el("button", {
              type: "button",
              class: "btn btn-quiet",
              on: { click: () => deleteAgent(agent) },
              text: "Eliminar",
            }),
          ]),
    ]);
  }

  function renderList() {
    if (!state.agents.length) {
      els.agentList.replaceChildren(emptyNote("No hay agentes disponibles."));
      return;
    }
    els.agentList.replaceChildren(...state.agents.map(agentCard));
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
      Object.assign(draft, {
        key: "",
        label: "",
        vendor: "",
        product: "",
        aliases: "",
        system_prompt: "",
        tools: ["get_incident_context", "search_documentation"],
      });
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
      setStatus(`Agente ${agent.label} eliminado.`, "ok");
      await loadAgents();
      renderWizard();
    } catch {
      setStatus("No se pudo contactar al backend.", "bad");
      renderWizard();
    }
  }

  function render() {
    renderWizard();
  }

  return { loadAgents, render };
}
