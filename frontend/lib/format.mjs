/**
 * Pure formatting and validation helpers.
 * No DOM access: testable with `node --test`.
 */

export const STATUS_LABELS = {
  completed: "Completado",
  insufficient_information: "Información insuficiente",
  unsupported: "No soportado",
  failed: "Fallido",
  open: "Abierto",
  analyzing: "Analizando",
  analyzed: "Analizado",
  closed: "Cerrado",
  stored: "Almacenado",
  parsed: "Procesado",
  error: "Error",
};

export const STATUS_TONES = {
  completed: "ok",
  insufficient_information: "warn",
  unsupported: "idle",
  failed: "bad",
  open: "warn",
  analyzing: "warn",
  analyzed: "ok",
  closed: "idle",
  stored: "idle",
  parsed: "ok",
  error: "bad",
};

export function statusLabel(status) {
  return STATUS_LABELS[status] || "Desconocido";
}

export function statusTone(status) {
  return STATUS_TONES[status] || "idle";
}

export function formatDuration(ms) {
  const value = Number(ms);
  if (!Number.isFinite(value) || value < 0) return "—";
  if (value < 1000) return `${Math.round(value)} ms`;
  return `${(value / 1000).toFixed(1).replace(".", ",")} s`;
}

export function formatBytes(value) {
  const bytes = Number(value);
  if (!Number.isFinite(bytes) || bytes < 0) return "—";
  if (bytes < 1024) return `${Math.round(bytes)} B`;
  const units = ["KB", "MB", "GB", "TB"];
  let size = bytes / 1024;
  let index = 0;
  while (size >= 1024 && index < units.length - 1) {
    size /= 1024;
    index += 1;
  }
  return `${size.toFixed(size >= 10 ? 0 : 1).replace(".", ",")} ${units[index]}`;
}

export function formatUptime(seconds) {
  const total = Math.max(0, Math.floor(Number(seconds) || 0));
  const days = Math.floor(total / 86400);
  const hours = Math.floor((total % 86400) / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  if (days > 0) return `${days} d ${hours} h`;
  if (hours > 0) return `${hours} h ${minutes} min`;
  if (minutes > 0) return `${minutes} min`;
  return `${total} s`;
}

export function formatTimestamp(value) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  return new Intl.DateTimeFormat("es-AR", {
    dateStyle: "short",
    timeStyle: "short",
  }).format(date);
}

export function truncate(text, max = 120) {
  const value = String(text ?? "").trim();
  if (value.length <= max) return value;
  return `${value.slice(0, max - 1).trimEnd()}…`;
}

export function validateQuery(text, max = 8000) {
  const value = String(text ?? "").trim();
  if (value.length < 3) {
    return { ok: false, message: "La consulta necesita al menos 3 caracteres." };
  }
  if (value.length > max) {
    return { ok: false, message: `La consulta supera el máximo de ${max} caracteres.` };
  }
  return { ok: true, message: "" };
}

function formatTransaction(transaction) {
  if (!transaction || typeof transaction !== "object") return [];
  const ips = Array.isArray(transaction.destination_ips) ? transaction.destination_ips : [];
  const lines = [
    `  Módulo: ${transaction.module || "—"}`,
    `  Operación: ${transaction.operation || "—"}`,
    `  Método: ${transaction.method || "—"}`,
    `  URL: ${transaction.url || "—"}`,
    `  Destino: ${transaction.destination_host || "—"}:${transaction.destination_port ?? "—"}`,
    `  IP(s) de destino: ${ips.length ? ips.join(", ") : "no resueltas (DNS/conexión)"}`,
  ];
  if (transaction.status_code != null) lines.push(`  HTTP: ${transaction.status_code}`);
  if (transaction.content_type) lines.push(`  Content-Type: ${transaction.content_type}`);
  if (transaction.elapsed_ms != null) {
    lines.push(`  Duración: ${formatDuration(transaction.elapsed_ms)}`);
  }
  if (transaction.error) lines.push(`  Error: ${transaction.error}`);
  if (transaction.response_body) lines.push(`  Respuesta: ${transaction.response_body}`);
  return lines;
}

export function formatApiErrorDetail(detail) {
  const lines = [];
  if (detail?.message) lines.push(String(detail.message));
  if (detail?.error_type) lines.push(`Tipo de error: ${detail.error_type}`);
  const transactions = Array.isArray(detail?.transactions) ? detail.transactions : [];
  transactions.forEach((transaction, index) => {
    const block = formatTransaction(transaction);
    if (block.length) lines.push("", `Transacción ${index + 1}:`, ...block);
  });
  return lines.join("\n");
}

export function parseApiError(payload, status = 0) {
  if (payload && typeof payload.detail === "string") return payload.detail;
  if (payload && payload.detail && typeof payload.detail === "object" && !Array.isArray(payload.detail)) {
    const formatted = formatApiErrorDetail(payload.detail);
    if (formatted) return formatted;
  }
  if (payload && Array.isArray(payload.detail)) {
    const parts = payload.detail
      .map((item) => (item && item.msg ? String(item.msg) : ""))
      .filter(Boolean);
    if (parts.length) return parts.join(" ");
  }
  if (status === 503) return "El servicio de LLM no está disponible.";
  if (status === 502) return "El servicio de LLM devolvió una respuesta inválida.";
  if (status === 422) return "La consulta no pasó la validación.";
  if (status >= 500) return "El backend devolvió un error interno.";
  return `Error HTTP ${status || "desconocido"}.`;
}

function cell(value) {
  return String(value ?? "—").replace(/\|/g, "\\|").replace(/\s+/g, " ").trim() || "—";
}

export function buildMarkdown(entry) {
  const response = entry?.response ?? {};
  const report = response.report ?? null;
  const lines = [];
  const title = response.technology_label || response.technology || "Consulta sin clasificar";

  lines.push(`# Diagnóstico — ${title}`, "");
  lines.push(`- **Estado:** ${statusLabel(response.status)}`);
  lines.push(`- **Especialista:** ${response.specialist || "—"}`);
  lines.push(`- **Modelo:** ${response.meta?.model || "—"}`);
  lines.push(`- **Latencia:** ${formatDuration(response.meta?.latency_ms)}`);
  lines.push(`- **Fecha:** ${formatTimestamp(entry?.createdAt)}`);
  lines.push(`- **Conversación:** ${response.conversation_id || "—"}`, "");

  lines.push("## Consulta", "", `> ${String(entry?.query ?? "").replace(/\n/g, "\n> ")}`, "");

  if (response.message && !report) {
    lines.push("## Resultado", "", response.message, "");
  }

  if (report) {
    lines.push("## 1. Resumen", "", report.summary || "—", "");

    if (Array.isArray(report.facts) && report.facts.length) {
      lines.push("## Hechos comprobados", "");
      report.facts.forEach((fact) => lines.push(`- ${fact}`));
      lines.push("");
    }

    lines.push("## 2. Entorno", "");
    if (report.environment?.length) report.environment.forEach((item) => lines.push(`- ${item}`));
    else lines.push("No informado.");
    lines.push("");

    lines.push("## 3. Evidencias", "");
    if (report.evidence?.length) {
      lines.push("| Archivo | Línea | Timestamp | Mensaje |", "|---|---|---|---|");
      report.evidence.forEach((item) => {
        lines.push(
          `| ${cell(item.file)} | ${cell(item.line)} | ${cell(item.timestamp)} | ${cell(item.message)} |`
        );
      });
    } else {
      lines.push("No se aportaron evidencias verificables.");
    }
    lines.push("");

    lines.push("## 4. Cronología", "");
    if (report.timeline?.length) {
      report.timeline.forEach((item) => {
        const where = item.file ? ` (${item.file}${item.line ? `:${item.line}` : ""})` : "";
        lines.push(`- \`${item.timestamp || "sin timestamp"}\` — ${item.event}${where}`);
      });
    } else {
      lines.push("Sin eventos ordenados.");
    }
    lines.push("");

    lines.push("## 5. Análisis técnico", "", report.technical_analysis || "—", "");

    lines.push("## 6. Hipótesis", "");
    if (report.hypotheses?.length) {
      report.hypotheses.forEach((item, index) => {
        lines.push(`### ${index + 1}. ${item.statement}`, "");
        lines.push(`- **Probabilidad:** ${item.probability}`);
        lines.push(`- **Fundamento:** ${item.reasoning}`);
        lines.push(`- **Validación:** ${item.validation}`, "");
      });
    } else {
      lines.push("No se formularon hipótesis.", "");
    }

    lines.push("## 7. Documentación relacionada", "");
    if (report.related_documentation?.length) {
      report.related_documentation.forEach((item) => {
        const meta = [item.source, item.version].filter(Boolean).join(", ");
        lines.push(`- ${item.title}${meta ? ` (${meta})` : ""}${item.note ? ` — ${item.note}` : ""}`);
      });
    } else {
      lines.push("No hay documentación indexada disponible.");
    }
    lines.push("");

    lines.push("## 8. Procedimientos de validación", "");
    if (report.validation_procedures?.length) {
      report.validation_procedures.forEach((item, index) => lines.push(`${index + 1}. ${item}`));
    } else {
      lines.push("No informado.");
    }
    lines.push("");

    lines.push("## 9. Próximos pasos", "");
    if (report.next_steps?.length) {
      report.next_steps.forEach((item, index) => lines.push(`${index + 1}. ${item}`));
    } else {
      lines.push("No informado.");
    }
    lines.push("");

    lines.push("## 10. Información faltante", "");
    const needed = report.additional_information_needed || [];
    const missing = report.not_available || [];
    if (needed.length) {
      lines.push("### Solicitada", "");
      needed.forEach((item) => lines.push(`- ${item}`));
      lines.push("");
    }
    if (missing.length) {
      lines.push("### No disponible", "");
      missing.forEach((item) => lines.push(`- ${item}`));
      lines.push("");
    }
    if (!needed.length && !missing.length) lines.push("No se identificó información faltante.", "");
  }

  if (Array.isArray(response.warnings) && response.warnings.length) {
    lines.push("## Avisos", "");
    response.warnings.forEach((warning) => lines.push(`- ${warning}`));
    lines.push("");
  }

  lines.push("---", "");
  lines.push(
    "Generado por Technical Support AI Agent (Fase 2). Sin control de acceso: uso interno. " +
      "Verificá la evidencia antes de actuar."
  );
  return lines.join("\n");
}
