/**
 * 统一 API 封装、SSE 流式解析器与基础 UI 工具函数。
 */

export function escapeHtml(value) {
  const str = value == null ? "" : String(value);
  return str
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

export function showToast(message, type = "info", durationMs = 3600) {
  const container = document.getElementById("toast-container");
  if (!container) return;
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = message;
  container.appendChild(el);
  window.setTimeout(() => {
    el.remove();
  }, durationMs);
}

export function formatPct(val) {
  if (val == null || Number.isNaN(Number(val))) return "-";
  return `${(Number(val) * 100).toFixed(1)}%`;
}

export function formatMs(val) {
  if (val == null || Number.isNaN(Number(val))) return "-";
  const num = Number(val);
  return num >= 1000 ? `${(num / 1000).toFixed(2)}s` : `${Math.round(num)}ms`;
}

function extractErrorMessage(body, fallback) {
  if (!body) return fallback;
  if (typeof body === "string") return body;
  if (typeof body.detail === "string") return body.detail;
  if (Array.isArray(body.detail) && body.detail.length > 0) {
    return body.detail.map((d) => d.msg || JSON.stringify(d)).join("; ");
  }
  return body.message || body.error || fallback;
}

export function getAdminToken() {
  try {
    return window.sessionStorage?.getItem("workbench_admin_token") || "";
  } catch {
    return "";
  }
}

export async function requestJson(url, options = {}) {
  const adminToken = getAdminToken();
  const authHeaders = adminToken ? { "X-Admin-Token": adminToken } : {};
  const headers = { "Content-Type": "application/json", ...authHeaders, ...(options.headers || {}) };
  const resp = await fetch(url, { ...options, headers });
  const text = await resp.text();
  let parsed = null;
  if (text) {
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = text;
    }
  }
  if (!resp.ok) {
    const msg = extractErrorMessage(parsed, `HTTP ${resp.status}`);
    const err = new Error(msg);
    err.status = resp.status;
    err.code = parsed && typeof parsed === "object" ? (parsed.code || "") : "";
    err.body = parsed;
    throw err;
  }
  return parsed;
}

function parseSseBlock(rawBlock) {
  const lines = rawBlock.split(/\r?\n/);
  let eventName = "message";
  const dataLines = [];
  for (const line of lines) {
    if (!line || line.startsWith(":")) continue;
    if (line.startsWith("event:")) {
      eventName = line.slice(6).trim();
    } else if (line.startsWith("data:")) {
      dataLines.push(line.slice(5).trimStart());
    }
  }
  if (dataLines.length === 0) return null;
  const rawData = dataLines.join("\n");
  try {
    return { event: eventName, data: JSON.parse(rawData) };
  } catch {
    return { event: eventName, data: rawData };
  }
}

async function consumeSseStream(reader, onEvent) {
  const decoder = new TextDecoder("utf-8");
  let buffer = "";
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split(/\r?\n\r?\n/);
    buffer = parts.pop() || "";
    for (const block of parts) {
      const parsed = parseSseBlock(block);
      if (parsed) onEvent(parsed.event, parsed.data);
    }
  }
  if (buffer.trim()) {
    const tail = parseSseBlock(buffer);
    if (tail) onEvent(tail.event, tail.data);
  }
}

export async function streamChat(payload, { signal, onEvent }) {
  const resp = await fetch("/api/chat/stream", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    signal,
  });
  if (!resp.ok) {
    const text = await resp.text();
    let parsed = text;
    try { parsed = JSON.parse(text); } catch { /* plain text */ }
    throw new Error(extractErrorMessage(parsed, `流式请求失败 (${resp.status})`));
  }
  if (!resp.body) throw new Error("服务端未返回可读流");
  const reader = resp.body.getReader();
  try {
    await consumeSseStream(reader, onEvent);
  } finally {
    reader.releaseLock();
  }
}

export const api = {
  fetchHealth: () => requestJson("/health"),
  fetchChatRelease: () => requestJson("/api/chat/release"),
  submitFeedbackEvent: (payload) => requestJson("/api/feedback/events", {
    method: "POST",
    body: JSON.stringify(payload),
  }),
  fetchAdminFeedbackEvents: (status = "", source = "") => {
    const qs = new URLSearchParams();
    if (status) qs.set("status", status);
    if (source) qs.set("source", source);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return requestJson(`/api/admin/feedback/events${suffix}`);
  },
  fetchReleaseDraft: () => requestJson("/api/admin/releases/draft"),
  updateReleaseDraft: (payload) => requestJson("/api/admin/releases/draft", {
    method: "PUT",
    body: JSON.stringify(payload),
  }),
  fetchReleases: () => requestJson("/api/admin/releases"),
  publishRelease: (payload) => requestJson("/api/admin/releases/publish", {
    method: "POST",
    body: JSON.stringify(payload),
  }),
  activateRelease: (releaseId) => requestJson(
    `/api/admin/releases/${encodeURIComponent(releaseId)}/activate`,
    { method: "POST" },
  ),
  fetchEvalRuns: () => requestJson("/api/eval/runs"),
  fetchEvalRun: (runId) => requestJson(`/api/eval/runs/${encodeURIComponent(runId)}`),
  startEvalRun: (payload) => requestJson("/api/eval/runs", {
    method: "POST",
    body: JSON.stringify(payload),
  }),
  compareEvalRuns: (baselineRunId, targetRunId) => {
    const qs = new URLSearchParams({
      baseline_run_id: baselineRunId,
      target_run_id: targetRunId,
    });
    return requestJson(`/api/eval/compare?${qs.toString()}`);
  },
  fetchBadcases: (status = "") => {
    const qs = status ? `?status=${encodeURIComponent(status)}` : "";
    return requestJson(`/api/feedback/badcases${qs}`);
  },
  createBadcase: (payload) => requestJson("/api/feedback/badcases", {
    method: "POST",
    body: JSON.stringify(payload),
  }),
  graduateBadcaseEval: (id, payload) => requestJson(
    `/api/feedback/badcases/${encodeURIComponent(id)}/graduate-eval`,
    { method: "POST", body: JSON.stringify(payload) },
  ),
  graduateBadcaseGolden: (id, payload) => requestJson(
    `/api/feedback/badcases/${encodeURIComponent(id)}/graduate-golden`,
    { method: "POST", body: JSON.stringify(payload) },
  ),
  updateBadcaseStatus: (id, payload) => requestJson(
    `/api/feedback/badcases/${encodeURIComponent(id)}/status`,
    { method: "PATCH", body: JSON.stringify(payload) },
  ),
  fetchGoldenQA: () => requestJson("/api/feedback/golden-qa"),
  createGoldenQA: (payload) => requestJson("/api/feedback/golden-qa", {
    method: "POST",
    body: JSON.stringify(payload),
  }),
  patchGoldenQA: (qaId, payload) => requestJson(
    `/api/feedback/golden-qa/${encodeURIComponent(qaId)}`,
    { method: "PATCH", body: JSON.stringify(payload) },
  ),
  deleteGoldenQA: (qaId) => requestJson(
    `/api/feedback/golden-qa/${encodeURIComponent(qaId)}`,
    { method: "DELETE" },
  ),
  fetchRetrievalConfig: () => requestJson("/api/config/retrieval"),
  updateRetrievalConfig: (payload) => requestJson("/api/config/retrieval", {
    method: "PUT",
    body: JSON.stringify(payload),
  }),
  resetRetrievalConfig: () => requestJson("/api/config/retrieval/reset", { method: "POST" }),
  fetchEnvConfig: () => requestJson("/api/config/env"),
  updateEnvConfig: (payload) => requestJson("/api/config/env", {
    method: "PUT",
    body: JSON.stringify(payload),
  }),
  uploadIngestionDraft: async (file) => {
    const form = new FormData();
    form.append("file", file);
    const adminToken = getAdminToken();
    const headers = adminToken ? { "X-Admin-Token": adminToken } : {};
    const resp = await fetch("/api/ingestion/drafts/upload", { method: "POST", headers, body: form });
    const text = await resp.text();
    let parsed = null;
    try { parsed = text ? JSON.parse(text) : null; } catch { parsed = text; }
    if (!resp.ok) throw new Error(extractErrorMessage(parsed, `上传失败 (${resp.status})`));
    return parsed;
  },
  fetchIngestionDrafts: (status = "") => {
    const qs = status ? `?status=${encodeURIComponent(status)}` : "";
    return requestJson(`/api/ingestion/drafts${qs}`);
  },
  fetchIngestionDraftDetail: (draftId) => requestJson(`/api/ingestion/drafts/${encodeURIComponent(draftId)}`),
  previewIngestionChunks: (draftId, payload) => requestJson(
    `/api/ingestion/drafts/${encodeURIComponent(draftId)}/preview-chunks`,
    { method: "POST", body: JSON.stringify(payload) },
  ),
  approveIngestionDraft: (draftId, payload) => requestJson(
    `/api/ingestion/drafts/${encodeURIComponent(draftId)}/approve`,
    { method: "POST", body: JSON.stringify(payload) },
  ),
  rejectIngestionDraft: (draftId, reason = "") => requestJson(
    `/api/ingestion/drafts/${encodeURIComponent(draftId)}/reject`,
    { method: "POST", body: JSON.stringify({ reason }) },
  ),
  fetchOnlineDocs: (keyword = "") => {
    const qs = keyword ? `?keyword=${encodeURIComponent(keyword)}` : "";
    return requestJson(`/api/ingestion/docs${qs}`);
  },
  deleteOnlineDoc: (docId) => requestJson(
    `/api/ingestion/docs/${encodeURIComponent(docId)}`,
    { method: "DELETE" },
  ),
  triggerIngestionScan: () => requestJson("/api/ingestion/trigger", { method: "POST" }),
  fetchIngestionRuns: (limit = 30) => requestJson(`/api/ingestion/runs?limit=${encodeURIComponent(limit)}`),
  fetchKbState: () => requestJson("/api/ingestion/kb-state"),
  fetchTeamMemory: () => requestJson("/api/evolution/team-memory"),
  updateTeamMemory: (content) => requestJson("/api/evolution/team-memory", {
    method: "PUT",
    body: JSON.stringify({ content }),
  }),
  appendTeamMemory: (payload) => requestJson("/api/evolution/team-memory/append", {
    method: "POST",
    body: JSON.stringify(payload),
  }),
  fetchSqlExamples: () => requestJson("/api/evolution/sql-examples"),
  createSqlExample: (payload) => requestJson("/api/evolution/sql-examples", {
    method: "POST",
    body: JSON.stringify(payload),
  }),
  deleteSqlExample: (id) => requestJson(
    `/api/evolution/sql-examples/${encodeURIComponent(id)}`,
    { method: "DELETE" },
  ),
  fetchKnowledgeGaps: (status = "") => {
    const qs = status ? `?status=${encodeURIComponent(status)}` : "";
    return requestJson(`/api/evolution/gaps${qs}`);
  },
  resolveKnowledgeGap: (gapId, resolvedNote = "") => requestJson(
    `/api/evolution/gaps/${encodeURIComponent(gapId)}/resolve`,
    { method: "PATCH", body: JSON.stringify({ resolved_note: resolvedNote }) },
  ),
  submitEvolutionFeedback: (payload) => requestJson("/api/evolution/feedback", {
    method: "POST",
    body: JSON.stringify(payload),
  }),
};
