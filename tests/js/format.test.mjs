import test from "node:test";
import assert from "node:assert/strict";

import {
  buildMarkdown,
  formatBytes,
  formatDuration,
  formatUptime,
  parseApiError,
  statusLabel,
  statusTone,
  truncate,
  validateQuery,
} from "../../frontend/lib/format.mjs";

const completedEntry = {
  query: "Cortex XDR: Agent disconnected",
  createdAt: "2026-12-11T19:00:00Z",
  response: {
    conversation_id: "abc123def456",
    status: "completed",
    technology: "cortex_xdr",
    technology_label: "Palo Alto Networks Cortex XDR",
    specialist: "cortex_xdr",
    message: "El agente no reporta.",
    report: {
      summary: "El agente no reporta al servidor.",
      environment: ["Cortex XDR 8.5"],
      evidence: [
        { message: "Agent disconnected", file: "agent.log", line: 12, timestamp: "10:00" },
      ],
      timeline: [{ timestamp: "10:00", event: "Desconexión", file: "agent.log", line: 12 }],
      technical_analysis: "Análisis basado en la evidencia.",
      hypotheses: [
        {
          statement: "Pérdida de conectividad",
          probability: "media",
          reasoning: "El log muestra desconexión.",
          validation: "Revisar firewall perimetral.",
        },
      ],
      related_documentation: [],
      validation_procedures: ["Verificar conectividad"],
      next_steps: ["Solicitar logs"],
      additional_information_needed: ["Logs del agente"],
      facts: ["El agente se desconectó"],
      not_available: ["Versión del agente"],
    },
    warnings: ["Se descartó evidencia no verificable."],
    meta: { model: "llama3.1:8b", latency_ms: 1200, classification_source: "rules" },
  },
};

test("buildMarkdown includes every section and the evidence", () => {
  const md = buildMarkdown(completedEntry);

  assert.match(md, /^# Diagnóstico — Palo Alto Networks Cortex XDR/m);
  for (const title of [
    "## 1. Resumen",
    "## 2. Entorno",
    "## 3. Evidencias",
    "## 4. Cronología",
    "## 5. Análisis técnico",
    "## 6. Hipótesis",
    "## 7. Documentación relacionada",
    "## 8. Procedimientos de validación",
    "## 9. Próximos pasos",
    "## 10. Información faltante",
  ]) {
    assert.ok(md.includes(title), `missing ${title}`);
  }
  assert.match(md, /Agent disconnected/);
  assert.match(md, /Hechos comprobados/);
  assert.match(md, /Avisos/);
  assert.match(md, /Sin control de acceso/);
});

test("buildMarkdown escapes pipes inside table cells", () => {
  const entry = structuredClone(completedEntry);
  entry.response.report.evidence[0].message = "a | b";

  const md = buildMarkdown(entry);

  assert.match(md, /a \\\| b/);
});

test("buildMarkdown renders an unsupported response without a report", () => {
  const entry = {
    query: "FortiGate no pasa tráfico",
    createdAt: "2026-12-11T19:00:00Z",
    response: {
      conversation_id: "ffff0000",
      status: "unsupported",
      technology: "fortinet_fortigate",
      technology_label: "Fortinet FortiGate",
      specialist: null,
      message: "No hay especialista para este producto.",
      report: null,
      warnings: [],
      meta: { model: "llama3.1:8b", latency_ms: 5, classification_source: "rules" },
    },
  };

  const md = buildMarkdown(entry);

  assert.match(md, /## Resultado/);
  assert.match(md, /No hay especialista para este producto/);
  assert.match(md, /\*\*Estado:\*\* No soportado/);
});

test("validateQuery enforces length bounds", () => {
  assert.equal(validateQuery("ab").ok, false);
  assert.equal(validateQuery("   ").ok, false);
  assert.equal(validateQuery("Cortex XDR falla").ok, true);
  assert.equal(validateQuery("x".repeat(11), 10).ok, false);
});

test("parseApiError understands FastAPI payloads", () => {
  assert.equal(parseApiError({ detail: "sin servicio" }, 503), "sin servicio");
  const detailed = parseApiError(
    {
      detail: {
        message: "El servicio de LLM devolvió una respuesta inválida.",
        error_type: "llm_response_invalid",
        transactions: [
          {
            module: "ollama",
            operation: "chat",
            method: "POST",
            url: "http://10.106.4.200:11434/api/chat",
            destination_host: "10.106.4.200",
            destination_port: 11434,
            destination_ips: ["10.106.4.200"],
            status_code: 200,
            elapsed_ms: 1200,
            response_body: '{"message":{"content":""}}',
          },
        ],
      },
    },
    502
  );
  assert.match(detailed, /Tipo de error: llm_response_invalid/);
  assert.match(detailed, /Módulo: ollama/);
  assert.match(detailed, /Destino: 10\.106\.4\.200:11434/);
  assert.match(detailed, /IP\(s\) de destino: 10\.106\.4\.200/);
  assert.match(detailed, /HTTP: 200/);
  assert.match(detailed, /Respuesta: \{"message":\{"content":""\}\}/);
  assert.equal(
    parseApiError({ detail: [{ msg: "campo inválido" }, { msg: "otro error" }] }, 422),
    "campo inválido otro error"
  );
  assert.equal(parseApiError(null, 503), "El servicio de LLM no está disponible.");
  assert.equal(parseApiError(null, 0), "Error HTTP desconocido.");
});

test("status helpers map every backend status", () => {
  assert.equal(statusLabel("completed"), "Completado");
  assert.equal(statusLabel("insufficient_information"), "Información insuficiente");
  assert.equal(statusLabel("unsupported"), "No soportado");
  assert.equal(statusLabel("failed"), "Fallido");
  assert.equal(statusTone("completed"), "ok");
  assert.equal(statusTone("insufficient_information"), "warn");
  assert.equal(statusTone("failed"), "bad");
  assert.equal(statusTone("otro"), "idle");
});

test("formatBytes scales units", () => {
  assert.equal(formatBytes(0), "0 B");
  assert.equal(formatBytes(2048), "2,0 KB");
  assert.equal(formatBytes(5 * 1024 * 1024), "5,0 MB");
  assert.equal(formatBytes(undefined), "—");
});

test("formatDuration uses milliseconds and seconds", () => {
  assert.equal(formatDuration(850), "850 ms");
  assert.equal(formatDuration(1200), "1,2 s");
  assert.equal(formatDuration(undefined), "—");
});

test("formatUptime and truncate behave", () => {
  assert.equal(formatUptime(45), "45 s");
  assert.equal(formatUptime(3900), "1 h 5 min");
  assert.equal(truncate("x".repeat(20), 10).length, 10);
});
