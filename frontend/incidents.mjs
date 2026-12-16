/**
 * Incident workspace: create incidents, upload logs/ZIP, analyze and render.
 * All DOM nodes are built with the shared `el` helper so user data is never
 * inserted as HTML.
 */

export function createIncidentsController({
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
}) {
  function setNotice(message, tone = "") {
    state.incidentNotice = message ? { message, tone } : null;
  }

  function noticeNode() {
    if (!state.incidentNotice) return null;
    return el("p", {
      class: "settings-status",
      dataset: { tone: state.incidentNotice.tone },
      text: state.incidentNotice.message,
    });
  }

  function summaryChip(label, value) {
    return el("div", { class: "incident-chip" }, [
      el("span", { class: "incident-chip-label", text: label }),
      el("span", { class: "incident-chip-value", text: value || "—" }),
    ]);
  }

  function incidentSummary(detail) {
    return el("div", { class: "incident-summary" }, [
      summaryChip("Cliente", detail.client_name),
      summaryChip("Estado", statusLabel(detail.status)),
      summaryChip("Archivos", String(detail.files_count)),
      summaryChip("Eventos", String(detail.events_count)),
      summaryChip("Creado", formatTimestamp(detail.created_at)),
    ]);
  }

  function incidentEmpty() {
    return el("div", { class: "empty-state" }, [
      el("div", { class: "empty-glyph", text: "SIN EXPEDIENTE" }),
      el("h2", { text: "Seleccioná un incidente" }),
      el("p", {
        text:
          "Creá uno nuevo con cliente y título, o elegí uno de la lista. Después podés subir logs o un ZIP y analizarlos.",
      }),
    ]);
  }

  function renderIncidentList() {
    if (!state.incidents.length) {
      els.incidentList.replaceChildren(emptyNote("Todavía no hay incidentes."));
      return;
    }
    els.incidentList.replaceChildren(
      ...state.incidents.map((incident) =>
        el(
          "button",
          {
            type: "button",
            class: `incident-item${incident.id === state.selectedIncidentId ? " is-active" : ""}`,
            on: { click: () => selectIncident(incident.id) },
          },
          [
            el("span", { class: "incident-item-title", text: incident.title }),
            el("span", {
              class: "incident-item-meta",
              text: `${incident.client_name} · ${incident.files_count} archivo(s) · ${incident.events_count} evento(s) · ${statusLabel(incident.status)}`,
            }),
          ]
        )
      )
    );
  }

  function uploadPanel(detail) {
    const input = el("input", {
      type: "file",
      id: "incident-file-input",
      class: "incident-file-input",
      multiple: true,
      accept: ".log,.txt,.csv,.json,.jsonl,.xml,.zip",
    });
    const selected = el("p", { class: "hint", text: "Ningún archivo seleccionado." });
    const status = el("p", { class: "settings-status", role: "status" });
    const button = el(
      "button",
      { type: "button", class: "btn btn-primary", id: "incident-upload-btn", disabled: true },
      "Subir y procesar"
    );

    input.addEventListener("change", () => {
      const files = [...input.files];
      button.disabled = files.length === 0;
      selected.textContent = files.length
        ? files.map((file) => `${file.name} (${formatBytes(file.size)})`).join(" · ")
        : "Ningún archivo seleccionado.";
    });
    button.addEventListener("click", () => uploadFiles(detail, input, status, button));

    return el("section", { class: "panel" }, [
      el("h2", { text: "Cargar logs" }),
      el("p", {
        class: "setting-desc",
        text: "Acepta varios archivos. Los ZIP se inspeccionan antes de procesar: rutas inseguras, symlinks y bombas se rechazan.",
      }),
      el("label", { class: "file-drop", for: "incident-file-input" }, [
        el("span", { class: "file-drop-title", text: "Elegir archivos" }),
        el("span", { class: "file-drop-hint", text: "LOG, TXT, CSV, JSON, JSONL, XML o ZIP" }),
      ]),
      input,
      selected,
      el("div", { class: "actions" }, [button]),
      status,
    ]);
  }

  function filesPanel(detail) {
    if (!detail.files.length) {
      return el("section", { class: "panel" }, [
        el("h2", { text: "Archivos del incidente" }),
        emptyNote("Todavía no se cargó ningún archivo."),
      ]);
    }
    return el("section", { class: "panel" }, [
      el("h2", { text: "Archivos del incidente" }),
      el(
        "div",
        { class: "incident-files" },
        detail.files.map((file) =>
          el("div", { class: "incident-file" }, [
            el("div", { class: "incident-file-main" }, [
              el("span", { class: "incident-file-name", text: file.original_filename }),
              el("span", {
                class: "incident-file-meta",
                text: `${formatBytes(file.size_bytes)} · ${file.detected_format || "formato ?"} · ${file.technology || "tecnología ?"} · ${file.event_count} evento(s)`,
              }),
            ]),
            statusBadge(file.status),
            file.error ? el("p", { class: "hint hint-error", text: file.error }) : null,
          ])
        )
      ),
    ]);
  }

  function analysisStat(label, value) {
    return el("div", { class: "analysis-stat" }, [
      el("span", { class: "analysis-stat-label", text: label }),
      el("span", { class: "analysis-stat-value", text: value || "—" }),
    ]);
  }

  function analysisSection(title, body) {
    return el("section", { class: "panel analysis-section" }, [el("h2", { text: title }), body]);
  }

  function openLogAt(detail, event) {
    const source = event.source;
    const line = Number(event.line);
    if (!source || !Number.isInteger(line) || line < 1) {
      return;
    }
    const file =
      detail.files.find((item) => item.id === event.file_id) ||
      detail.files.find(
        (item) => source === item.original_filename || source.startsWith(`${item.original_filename}!`)
      );
    if (!file) {
      return;
    }
    els.logModalTitle.textContent = source;
    els.logModalMeta.textContent = `${file.original_filename} · línea ${line}`;
    els.logModalStatus.textContent = "Cargando contenido del archivo…";
    els.logModalStatus.dataset.tone = "warn";
    els.logView.replaceChildren();
    if (!els.logModal.open) els.logModal.showModal();

    const params = new URLSearchParams({ source, line: String(line), radius: "80" });
    fetch(`/api/v1/incidents/${detail.id}/files/${file.id}/content?${params}`, {
      cache: "no-store",
    })
      .then(async (response) => {
        const payload = await response.json().catch(() => null);
        if (!response.ok) {
          throw new Error(parseApiError(payload, response.status));
        }
        els.logModalStatus.textContent =
          `${payload.total_lines} línea(s) en el archivo. ` +
          `${payload.truncated_before ? "Hay contenido anterior. " : ""}` +
          `${payload.truncated_after ? "Hay contenido posterior." : ""}`;
        els.logModalStatus.dataset.tone = "ok";
        els.logView.replaceChildren(
          ...payload.lines.map((item) =>
            el(
              "div",
              {
                class: `log-line${item.highlighted ? " is-highlighted" : ""}`,
                dataset: { line: String(item.number) },
              },
              [
                el("span", { class: "log-line-no", text: String(item.number) }),
                el("span", { class: "log-line-text", text: item.text }),
              ]
            )
          )
        );
        const target = els.logView.querySelector(".is-highlighted");
        if (target) {
          requestAnimationFrame(() => target.scrollIntoView({ block: "center" }));
        }
      })
      .catch((error) => {
        els.logModalStatus.textContent = error.message || "No se pudo leer el archivo.";
        els.logModalStatus.dataset.tone = "bad";
      });
  }

  function findingButton(detail, event, className, children) {
    return el(
      "button",
      {
        type: "button",
        class: className,
        title: "Abrir el archivo original en esta línea",
        on: { click: () => openLogAt(detail, event) },
      },
      children
    );
  }

  function renderAnalysis(payload, detail) {
    const summary = payload.summary || {};
    const range = summary.time_range || {};
    const severity = Object.entries(summary.by_severity || {});
    const parts = [];

    parts.push(
      el("div", { class: "analysis-stats" }, [
        analysisStat("Archivos", String(summary.files ?? 0)),
        analysisStat("Eventos", String(summary.events ?? 0)),
        analysisStat("Tecnologías", (summary.technologies || []).join(", ")),
        analysisStat(
          "Rango",
          range.start
            ? `${formatTimestamp(range.start)} → ${formatTimestamp(range.end)}`
            : "sin timestamps"
        ),
      ])
    );

    if (severity.length) {
      parts.push(
        el(
          "div",
          { class: "severity-chips" },
          severity.map(([name, count]) =>
            el("span", {
              class: "severity-chip",
              dataset: { severity: name },
              text: `${name}: ${count}`,
            })
          )
        )
      );
    }

    if (payload.facts?.length) {
      parts.push(
        el("div", { class: "facts" }, [
          el("p", { class: "facts-title", text: "Hechos comprobados" }),
          bulletList(payload.facts),
        ])
      );
    }

    if (payload.warnings?.length) {
      parts.push(
        el("div", { class: "warnings" }, [
          el("p", { class: "warnings-title", text: "Avisos del análisis" }),
          bulletList(payload.warnings),
        ])
      );
    }

    if (payload.not_available?.length) {
      parts.push(analysisSection("Información no disponible", bulletList(payload.not_available)));
    }

    if (payload.evidence?.length) {
      parts.push(
        analysisSection(
          "Evidencias",
          el(
            "div",
            { class: "evidence" },
            payload.evidence.map((event) =>
              findingButton(detail, event, "evidence-row finding-row", [
                el("span", { class: "evidence-file", text: event.source }),
                el("span", { class: "evidence-line", text: `L${event.line}` }),
                el("span", { class: "evidence-msg", text: event.message }),
                el("span", {
                  class: "evidence-ts",
                  text: `${formatTimestamp(event.timestamp)} · ${event.severity || "sin severidad"} · ${event.component || "sin componente"}`,
                }),
              ])
            )
          )
        )
      );
    }

    if (payload.timeline?.length) {
      parts.push(
        analysisSection(
          "Cronología",
          el(
            "ol",
            { class: "timeline" },
            payload.timeline.slice(0, 100).map((entry) =>
              el("li", {}, [
                findingButton(detail, entry, "timeline-entry", [
                  el("time", { text: formatTimestamp(entry.timestamp) }),
                  el("span", { class: "event", text: entry.message }),
                  el("span", { class: "where", text: `${entry.source}:${entry.line}` }),
                ]),
              ])
            )
          )
        )
      );
    }

    if (payload.correlations?.length) {
      parts.push(
        analysisSection(
          "Correlaciones",
          el(
            "div",
            { class: "correlations" },
            payload.correlations.map((group) =>
              el("div", { class: "correlation" }, [
                el("p", { class: "correlation-reason", text: `${group.kind}: ${group.reason}` }),
                el(
                  "ul",
                  { class: "correlation-events" },
                  group.events.map((event) =>
                    el("li", {}, [
                      findingButton(detail, event, "correlation-link", [
                        `${event.source}:${event.line} — ${truncate(event.message, 160)}`,
                      ]),
                    ])
                  )
                ),
              ])
            )
          )
        )
      );
    }

    if (payload.documentation?.length) {
      parts.push(
        analysisSection(
          "Documentación relacionada",
          el(
            "div",
            {},
            payload.documentation.map((chunk) =>
              el("div", { class: "doc" }, [
                el("div", { class: "doc-title", text: truncate(chunk.text, 240) }),
                el("div", {
                  class: "doc-meta",
                  text: `${chunk.metadata?.source || chunk.collection || "sin fuente"} · score ${chunk.score}`,
                }),
              ])
            )
          )
        )
      );
    }

    const hypotheses = payload.diagnosis?.hypotheses || [];
    if (hypotheses.length) {
      parts.push(
        analysisSection(
          "Hipótesis",
          el(
            "div",
            { class: "hypotheses" },
            hypotheses.map((item) =>
              el("div", { class: "hypothesis", dataset: { prob: item.probability || "baja" } }, [
                el("div", { class: "hypothesis-head" }, [
                  el("p", { class: "hypothesis-statement", text: item.statement }),
                  el("span", { class: "prob", text: item.probability || "—" }),
                ]),
                el("p", {}, [
                  el("span", { class: "label", text: "Fundamento: " }),
                  item.reasoning || "—",
                ]),
                el("p", {}, [
                  el("span", { class: "label", text: "Validación: " }),
                  item.validation || "—",
                ]),
              ])
            )
          )
        )
      );
    }

    if (payload.next_steps?.length) {
      parts.push(analysisSection("Próximos pasos", bulletList(payload.next_steps)));
    }

    return el("div", { class: "analysis-output" }, parts);
  }

  function chatMessage(message) {
    return el("div", { class: "chat-message", dataset: { role: message.role } }, [
      el("span", {
        class: "chat-role",
        text: message.role === "user" ? "Analista" : "Especialista",
      }),
      el("div", { class: "chat-body", text: message.content }),
    ]);
  }

  function chatPanel(detail) {
    const messages = state.incidentChat || [];
    const status = state.incidentChatStatus;
    const input = el("textarea", {
      id: "incident-chat-input",
      rows: "3",
      maxlength: "4000",
      placeholder: "Preguntá sobre una evidencia, una secuencia o una hipótesis…",
      "aria-label": "Mensaje para el especialista",
    });
    const statusNode = el("p", {
      class: "settings-status",
      role: "status",
      dataset: status?.tone ? { tone: status.tone } : {},
      text: status?.message || "",
    });
    const button = el(
      "button",
      { type: "button", class: "btn btn-primary", id: "incident-chat-send-btn" },
      "Enviar"
    );
    button.addEventListener("click", () => sendChat(detail, input, statusNode, button));
    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
        event.preventDefault();
        sendChat(detail, input, statusNode, button);
      }
    });
    const meta = state.incidentChatMeta;
    return el("section", { class: "panel chat-panel", id: "incident-chat" }, [
      el("div", { class: "chat-head" }, [
        el("h2", { text: "Chat con el agente del caso" }),
        el("span", { class: "chat-badge", text: "Seguimiento" }),
      ]),
      el("p", {
        class: "setting-desc",
        text:
          "Conversá con el especialista que analizó este incidente. Recibe un resumen " +
          "calculado sobre todos los eventos normalizados, el análisis previo y el historial. " +
          "Si el contexto supera el límite configurado, se indica cuántos eventos quedaron " +
          "fuera de la transcripción.",
      }),
      meta
        ? el("p", {
            class: "chat-meta",
            text:
              `${meta.events_included}/${meta.events_total} evento(s) en contexto · ` +
              `${meta.specialist || "sin especialista"} · ${meta.model}` +
              `${meta.context_truncated ? " · contexto truncado" : ""}`,
          })
        : null,
      messages.length
        ? el("div", { class: "chat-messages" }, messages.map(chatMessage))
        : emptyNote("Todavía no hay conversación. Hacé una pregunta sobre los logs."),
      el("div", { class: "chat-composer" }, [
        input,
        el("div", { class: "actions" }, [button]),
      ]),
      statusNode,
    ]);
  }

  async function sendChat(detail, input, statusNode, button) {
    const message = input.value.trim();
    if (!message) {
      statusNode.textContent = "Escribí una pregunta.";
      statusNode.dataset.tone = "bad";
      return;
    }
    button.disabled = true;
    statusNode.textContent = "Consultando al especialista con el contexto de todos los logs…";
    statusNode.dataset.tone = "warn";
    try {
      const response = await fetch(`/api/v1/incidents/${detail.id}/chat`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message }),
      });
      const payload = await response.json().catch(() => null);
      if (!response.ok) {
        statusNode.textContent = parseApiError(payload, response.status);
        statusNode.dataset.tone = "bad";
        return;
      }
      state.incidentChat = payload.messages || [];
      state.incidentChatMeta = payload.meta || null;
      state.incidentChatStatus = {
        message: payload.meta?.context_truncated
          ? "Respuesta recibida. El contexto se truncó; revisá el detalle de eventos incluidos."
          : "Respuesta recibida.",
        tone: payload.meta?.context_truncated ? "warn" : "ok",
      };
      renderDetail();
    } catch {
      statusNode.textContent = "No se pudo contactar al backend.";
      statusNode.dataset.tone = "bad";
    } finally {
      button.disabled = false;
    }
  }

  function analysisPanel(detail) {
    const includeAgent = el("input", {
      type: "checkbox",
      id: "incident-include-agent",
      class: "setting-check",
    });
    const version = el("input", {
      type: "text",
      id: "incident-version",
      class: "setting-input",
      maxlength: "60",
      placeholder: "8.5 (opcional)",
      autocomplete: "off",
    });
    const status = el("p", { class: "settings-status", role: "status" });
    const button = el(
      "button",
      { type: "button", class: "btn btn-primary", id: "incident-analyze-btn" },
      "Analizar incidente"
    );
    button.addEventListener("click", () =>
      analyze(detail, includeAgent.checked, version.value.trim(), status, button)
    );

    const report = state.incidentAnalysis
      ? el("a", {
          class: "btn btn-quiet",
          href: `/api/v1/incidents/${detail.id}/report`,
          download: `informe-${shortId(detail.id)}.md`,
          text: "Descargar informe",
        })
      : null;
    const chatButton = el(
      "button",
      {
        type: "button",
        class: "btn btn-quiet",
        on: {
          click: () => {
            document.getElementById("incident-chat")?.scrollIntoView({
              behavior: "smooth",
              block: "start",
            });
            document.getElementById("incident-chat-input")?.focus();
          },
        },
      },
      "Chatear con el agente"
    );

    return el("section", { class: "panel" }, [
      el("h2", { text: "Análisis" }),
      el("p", {
        class: "setting-desc",
        text: "El análisis determinista siempre corre. El especialista es opcional y requiere Ollama con el modelo configurado. Después podés seguir el caso en el chat.",
      }),
      el("div", { class: "analysis-controls" }, [
        el("label", { class: "check-label" }, [includeAgent, "Ejecutar especialista (Ollama)"]),
        el("label", { class: "version-label" }, ["Versión", version]),
        button,
        chatButton,
        report,
      ]),
      status,
      state.incidentAnalysis
        ? renderAnalysis(state.incidentAnalysis, detail)
        : emptyNote("Sin análisis todavía. Subí logs y ejecutá el análisis."),
    ]);
  }

  function renderDetail() {
    const detail = state.incidentDetail;
    if (!detail) {
      els.incidentDetail.replaceChildren(incidentEmpty());
      return;
    }
    const report = state.incidentAnalysis
      ? el("a", {
          class: "btn btn-ghost",
          href: `/api/v1/incidents/${detail.id}/report`,
          download: `informe-${shortId(detail.id)}.md`,
          text: "Descargar informe",
        })
      : null;

    els.incidentDetail.replaceChildren(
      ...[
        el("div", { class: "incident-head" }, [
          el("div", {}, [
            el("p", { class: "eyebrow", text: "Incidente" }),
            el("h2", { class: "incident-title", text: detail.title }),
          ]),
          el("div", { class: "view-actions" }, [report].filter(Boolean)),
        ]),
        incidentSummary(detail),
        noticeNode(),
        uploadPanel(detail),
        filesPanel(detail),
        analysisPanel(detail),
        chatPanel(detail),
      ].filter(Boolean)
    );
  }

  async function loadIncidents({ selectId = null } = {}) {
    els.incidentList.replaceChildren(emptyNote("Cargando incidentes…"));
    try {
      const response = await fetch("/api/v1/incidents?limit=100", { cache: "no-store" });
      const payload = await response.json().catch(() => null);
      if (!response.ok) {
        setNotice(parseApiError(payload, response.status), "bad");
        els.incidentList.replaceChildren(emptyNote("No se pudieron cargar los incidentes."));
        return;
      }
      state.incidents = payload.items || [];
      renderIncidentList();
      const target = selectId || state.selectedIncidentId || state.incidents[0]?.id || null;
      if (target) {
        await selectIncident(target);
      } else {
        state.selectedIncidentId = null;
        state.incidentDetail = null;
        state.incidentAnalysis = null;
        state.incidentChat = [];
        state.incidentChatMeta = null;
        state.incidentChatStatus = null;
        renderDetail();
      }
    } catch {
      setNotice("No se pudo contactar al backend.", "bad");
      els.incidentList.replaceChildren(emptyNote("No se pudieron cargar los incidentes."));
    }
  }

  async function selectIncident(incidentId) {
    state.selectedIncidentId = incidentId;
    state.incidentAnalysis = null;
    state.incidentChat = [];
    state.incidentChatMeta = null;
    state.incidentChatStatus = null;
    setNotice("");
    renderIncidentList();
    els.incidentDetail.replaceChildren(emptyNote("Cargando incidente…"));
    try {
      const detailResponse = await fetch(`/api/v1/incidents/${incidentId}`, {
        cache: "no-store",
      });
      const detail = await detailResponse.json().catch(() => null);
      if (!detailResponse.ok) {
        setNotice(parseApiError(detail, detailResponse.status), "bad");
        renderDetail();
        return;
      }
      state.incidentDetail = detail;
      const analysisResponse = await fetch(`/api/v1/incidents/${incidentId}/analysis`, {
        cache: "no-store",
      });
      if (analysisResponse.ok) {
        const snapshot = await analysisResponse.json().catch(() => null);
        state.incidentAnalysis = snapshot?.payload || null;
      }
      const chatResponse = await fetch(`/api/v1/incidents/${incidentId}/chat`, {
        cache: "no-store",
      });
      if (chatResponse.ok) {
        const chat = await chatResponse.json().catch(() => null);
        state.incidentChat = chat?.items || [];
      }
      renderDetail();
    } catch {
      setNotice("No se pudo contactar al backend.", "bad");
      renderDetail();
    }
  }

  async function createIncident(event) {
    event.preventDefault();
    const client = els.incidentClient.value.trim();
    const title = els.incidentTitle.value.trim();
    els.incidentFormError.hidden = true;
    if (!client) {
      els.incidentFormError.textContent = "Indicá el cliente.";
      els.incidentFormError.hidden = false;
      return;
    }
    if (title.length < 3) {
      els.incidentFormError.textContent = "El título necesita al menos 3 caracteres.";
      els.incidentFormError.hidden = false;
      return;
    }
    els.incidentCreate.disabled = true;
    try {
      const response = await fetch("/api/v1/incidents", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ client_name: client, title }),
      });
      const payload = await response.json().catch(() => null);
      if (!response.ok) {
        els.incidentFormError.textContent = parseApiError(payload, response.status);
        els.incidentFormError.hidden = false;
        return;
      }
      els.incidentTitle.value = "";
      await loadIncidents({ selectId: payload.id });
    } catch {
      els.incidentFormError.textContent = "No se pudo contactar al backend.";
      els.incidentFormError.hidden = false;
    } finally {
      els.incidentCreate.disabled = false;
    }
  }

  async function uploadFiles(detail, input, statusNode, button) {
    const files = [...input.files];
    if (!files.length) {
      statusNode.textContent = "Elegí al menos un archivo.";
      statusNode.dataset.tone = "bad";
      return;
    }
    const form = new FormData();
    files.forEach((file) => form.append("files", file));
    button.disabled = true;
    statusNode.textContent = `Subiendo ${files.length} archivo(s)…`;
    statusNode.dataset.tone = "warn";
    try {
      const response = await fetch(`/api/v1/incidents/${detail.id}/upload`, {
        method: "POST",
        body: form,
      });
      const payload = await response.json().catch(() => null);
      if (!response.ok) {
        statusNode.textContent = parseApiError(payload, response.status);
        statusNode.dataset.tone = "bad";
        return;
      }
      input.value = "";
      await loadIncidents({ selectId: detail.id });
      setNotice(
        `Se procesaron ${payload.total_events} evento(s) de ${payload.files.length} archivo(s).`,
        "ok"
      );
      renderDetail();
    } catch {
      statusNode.textContent = "No se pudo contactar al backend.";
      statusNode.dataset.tone = "bad";
    } finally {
      button.disabled = false;
    }
  }

  async function analyze(detail, includeAgent, version, statusNode, button) {
    button.disabled = true;
    statusNode.textContent = includeAgent
      ? "Analizando con el especialista. Puede tardar varios minutos…"
      : "Analizando…";
    statusNode.dataset.tone = "warn";
    try {
      const response = await fetch(`/api/v1/incidents/${detail.id}/analyze`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ include_agent: includeAgent, version: version || null }),
      });
      const payload = await response.json().catch(() => null);
      if (!response.ok) {
        statusNode.textContent = parseApiError(payload, response.status);
        statusNode.dataset.tone = "bad";
        return;
      }
      state.incidentAnalysis = payload;
      await loadIncidents({ selectId: detail.id });
      setNotice(
        payload.status === "completed"
          ? "Análisis completado."
          : "Análisis parcial: falta información para completar el diagnóstico.",
        payload.status === "completed" ? "ok" : "warn"
      );
      renderDetail();
    } catch {
      statusNode.textContent = "No se pudo contactar al backend.";
      statusNode.dataset.tone = "bad";
    } finally {
      button.disabled = false;
    }
  }

  return { loadIncidents, createIncident };
}
