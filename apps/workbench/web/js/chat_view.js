import { api, escapeHtml, formatMs, showToast, streamChat } from "./api.js";

const PROVIDER_DEFAULTS = {
  deepseek: { model: "deepseek-chat", baseUrl: "https://api.deepseek.com/v1" },
  openai: { model: "gpt-4o-mini", baseUrl: "https://api.openai.com/v1" },
  gemini: { model: "gemini-2.5-flash", baseUrl: "" },
};

const KEY_STORAGE_PREFIX = "rag_runtime_api_key_";
const MAX_HISTORY_TURNS = 3;
const MAX_HISTORY_ANSWER_CHARS = 200;
const MAX_LAST_ASSISTANT_TRANSFORM_CHARS = 4000;

function sanitizeHistoryText(text, maxChars = 0) {
  const cleaned = (text || "")
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/!\[[^\]]*\]\([^)]*\)/g, "")
    .replace(/^>\s*⚠️\s*数值核对提示：.*$/gm, "")
    .replace(/\s+/g, " ")
    .trim();
  if (!maxChars || cleaned.length <= maxChars) return cleaned;
  return `${cleaned.slice(0, maxChars - 1).trimEnd()}…`;
}

function buildPureQaHistory(messages) {
  const completed = messages
    .filter((m) => !m.streaming && (m.role === "user" || m.role === "assistant"))
    .slice(-(MAX_HISTORY_TURNS * 2));
  let lastAssistantIdx = -1;
  for (let i = completed.length - 1; i >= 0; i -= 1) {
    if (completed[i].role === "assistant") {
      lastAssistantIdx = i;
      break;
    }
  }
  return completed
    .map((m, idx) => ({
      role: m.role,
      content: m.role === "user"
        ? sanitizeHistoryText(m.content)
        : sanitizeHistoryText(
            m.answer,
            idx === lastAssistantIdx ? MAX_LAST_ASSISTANT_TRANSFORM_CHARS : MAX_HISTORY_ANSWER_CHARS,
          ),
    }))
    .filter((m) => m.content);
}

const state = {
  messages: [],
  abortController: null,
  streaming: false,
  activeBadcaseMsgIndex: -1,
  envConfig: null,
};

function getSessionKey(provider) {
  try {
    return sessionStorage.getItem(`${KEY_STORAGE_PREFIX}${provider}`) || "";
  } catch {
    return "";
  }
}

function setSessionKey(provider, key) {
  try {
    const storageKey = `${KEY_STORAGE_PREFIX}${provider}`;
    if (key) sessionStorage.setItem(storageKey, key);
    else sessionStorage.removeItem(storageKey);
  } catch {
    /* ignore storage disabled */
  }
}

export function getChatLlmConfig() {
  const provider = document.getElementById("chat-provider").value;
  const model = document.getElementById("chat-model").value.trim();
  const apiKey = document.getElementById("chat-api-key").value.trim();
  const baseUrl = document.getElementById("chat-base-url").value.trim();
  const temperature = Number(document.getElementById("chat-temp").value || 0.1);
  return {
    provider,
    model: model || PROVIDER_DEFAULTS[provider]?.model || "",
    api_key: apiKey,
    base_url: baseUrl,
    temperature: Number.isFinite(temperature) ? temperature : 0.1,
    max_tokens: 2048,
    timeout_sec: 60.0,
  };
}

function docStemFromId(docId) {
  const clean = (docId || "").trim().replace(/^.*[\\/]/, "");
  return clean.replace(/\.[^.]+$/, "");
}

function resolveImageUrl(rawUrl, fallbackDocId = "") {
  const url = (rawUrl || "").trim();
  if (!url) return "";
  if (/^(https?:\/\/|\/\/|\/|data:image\/)/i.test(url)) return url;
  const cleanRel = url.replace(/^\.?\//, "");
  const baseUrl = (state.envConfig?.doc_assets_base_url || "").trim().replace(/\/+$/, "");
  if (baseUrl) {
    const stem = docStemFromId(fallbackDocId);
    const encodedPath = cleanRel.split("/").map(encodeURIComponent).join("/");
    return stem ? `${baseUrl}/${encodeURIComponent(stem)}/${encodedPath}` : `${baseUrl}/${encodedPath}`;
  }
  return `/api/doc-assets?doc_id=${encodeURIComponent(fallbackDocId)}&path=${encodeURIComponent(cleanRel)}`;
}

function extractMarkdownImages(text, docId = "") {
  const regex = /!\[([^\]]*)\]\(([^)\s]+)\)/g;
  const seen = new Set();
  const items = [];
  let match;
  while ((match = regex.exec(text || "")) !== null) {
    const src = resolveImageUrl(match[2], docId);
    if (!src || seen.has(src)) continue;
    seen.add(src);
    items.push({ alt: match[1] || "文档配图", src });
  }
  return items;
}

const CONFLICT_COMPARISON_MARKERS = [
  "⚠️ 存在跨文档口径冲突",
  "存在跨文档口径冲突",
  "跨文档口径冲突",
  "存在口径冲突",
  "⚠️ 文档口径与线上配置不一致",
  "文档口径与线上配置不一致",
];

const STRONG_REFUSAL_PHRASES = [
  "现有策划文档中未找到",
  "未找到与该问题直接相关的依据",
  "现有策划文档未明确说明",
  "现有文档未明确说明",
  "策划文档未明确说明",
  "文档未明确说明",
  "当前标注为待定",
  "标注为待定",
  "暂未定案",
  "无法据此给出可靠结论",
  "不在现有策划文档",
  "文档中未明确记载",
  "文档未提及该内容",
  "无法从参考文档中得知",
  "没有相关策划文档",
  "未明确列出",
  "数据均缺失",
  "预留位置，案子暂时不包含",
];

function isSemanticRefusalAnswer(answer) {
  const text = (answer || "").trim();
  if (!text) return false;
  if (CONFLICT_COMPARISON_MARKERS.some((marker) => text.includes(marker))) return false;
  if (/\|[\s:-]*-{3,}[\s:-]*\|/.test(text) && text.length > 240) return false;
  return STRONG_REFUSAL_PHRASES.some((phrase) => text.includes(phrase));
}

function extractCitedIndicesFromAnswer(answer, trace) {
  const invalidSet = new Set(trace?.invalid_citations || []);
  const cited = new Set();
  const regex = /`\[(\d+)\]`|\[(\d+)\](?!\()/g;
  let match;
  while ((match = regex.exec(answer || "")) !== null) {
    const idx = Number(match[1] || match[2]);
    if (Number.isFinite(idx) && !invalidSet.has(idx)) cited.add(idx);
  }
  return cited;
}

function renderChunkGalleryHtml(msg) {
  if (!msg || msg.streaming) return "";
  const trace = msg.trace;
  const seen = new Set();
  const cards = [];
  if (Array.isArray(trace?.cited_images)) {
    for (const img of trace.cited_images) {
      const src = resolveImageUrl(img.raw_url || "", img.doc_id || "");
      if (!src || seen.has(src)) continue;
      seen.add(src);
      cards.push(`
        <div class="msg-image-card">
          <img src="${escapeHtml(src)}" alt="${escapeHtml(img.alt || "文档配图")}" loading="lazy" data-zoom-img="${escapeHtml(src)}" />
          <div class="msg-image-cap">[${img.chunk_index}] ${escapeHtml(img.alt || "文档配图")}</div>
        </div>`);
    }
  } else {
    const citedSet = extractCitedIndicesFromAnswer(msg.answer, trace);
    for (const c of trace?.chunks || []) {
      if (!citedSet.has(Number(c.index))) continue;
      for (const img of extractMarkdownImages(c.expanded_text || "", c.doc_id || "")) {
        if (seen.has(img.src)) continue;
        seen.add(img.src);
        cards.push(`
          <div class="msg-image-card">
            <img src="${escapeHtml(img.src)}" alt="${escapeHtml(img.alt)}" loading="lazy" data-zoom-img="${escapeHtml(img.src)}" />
            <div class="msg-image-cap">[${c.index}] ${escapeHtml(img.alt)}</div>
          </div>`);
      }
    }
  }
  if (cards.length === 0) return "";
  return `<div class="msg-image-gallery">${cards.join("")}</div>`;
}

function renderAnswerWithCitations(text, trace) {
  const fallbackDocId = trace?.chunks?.[0]?.doc_id || "";
  const imgTokens = [];
  const withPlaceholders = (text || "").replace(/!\[([^\]]*)\]\(([^)\s]+)\)/g, (_, alt, url) => {
    const src = resolveImageUrl(url, fallbackDocId);
    if (!src) return "";
    const token = `@@IMG_${imgTokens.length}@@`;
    imgTokens.push(
      `<figure class="msg-image"><img src="${escapeHtml(src)}" alt="${escapeHtml(alt || "文档配图")}" loading="lazy" data-zoom-img="${escapeHtml(src)}" /><figcaption>${escapeHtml(alt || "文档配图")}</figcaption></figure>`,
    );
    return token;
  });

  let safe = escapeHtml(withPlaceholders);
  const invalidSet = new Set(trace?.invalid_citations || []);
  safe = safe.replace(/`\[(\d+)\]`|\[(\d+)\]/g, (_, backtickNum, bareNum) => {
    const idx = Number(backtickNum || bareNum);
    const cls = invalidSet.has(idx) ? "citation-chip invalid" : "citation-chip";
    return `<button type="button" class="${cls}" data-cite-idx="${idx}">[${idx}]</button>`;
  });
  safe = safe.replace(/`\[G(\d+)\]`|\[G(\d+)\]/g, (_, backtickNum, bareNum) => {
    const idx = Number(backtickNum || bareNum);
    return `<button type="button" class="citation-chip" data-golden-idx="${idx}">[G${idx}]</button>`;
  });
  safe = safe.replace(/`\[DB(\d+)\]`|\[DB(\d+)\]/g, (_, backtickNum, bareNum) => {
    const idx = Number(backtickNum || bareNum);
    return `<button type="button" class="citation-chip" data-open-drawer-db="${idx}">[DB${idx}]</button>`;
  });
  return safe.replace(/@@IMG_(\d+)@@/g, (_, idx) => imgTokens[Number(idx)] || "");
}

function renderToolCallsHtml(toolCalls) {
  if (!toolCalls || toolCalls.length === 0) return "";
  const items = toolCalls.map((tc) => {
    const status = tc.ok ? "OK" : `ERR: ${escapeHtml(tc.error)}`;
    const args = escapeHtml(JSON.stringify(tc.arguments || {}));
    const summary = escapeHtml(tc.result_summary || "");
    return `
      <div class="tool-call-item">
        <div><strong>#${tc.step || 1} ${escapeHtml(tc.tool_name)}</strong> · ${tc.latency_ms || 0}ms · ${status}</div>
        <div class="muted">args: ${args}</div>
        ${summary ? `<div class="muted">out: ${summary}</div>` : ""}
      </div>`;
  }).join("");
  return `
    <details class="collapsible-box">
      <summary><span>🔧 MCP 工具调用轨迹 (${toolCalls.length})</span><span class="small muted">展开</span></summary>
      <div class="collapsible-body">${items}</div>
    </details>`;
}

function renderReasoningHtml(reasoning) {
  if (!reasoning) return "";
  return `
    <details class="collapsible-box">
      <summary><span>🧠 思考过程 (Reasoning)</span><span class="small muted">${reasoning.length} chars</span></summary>
      <div class="collapsible-body">${escapeHtml(reasoning)}</div>
    </details>`;
}

function renderBadgesHtml(msg) {
  const trace = msg.trace;
  if (!trace) return "";
  const parts = [`<span class="badge">${escapeHtml(trace.mode || "fast")}</span>`];
  if (trace.intent && trace.intent !== "doc_only") {
    parts.push(`<span class="badge badge-golden">路由: ${escapeHtml(trace.intent)}</span>`);
  }
  if (trace.db_evidence?.length) {
    parts.push(`<span class="badge">DB证据 ${trace.db_evidence.length}</span>`);
  }
  if (trace.filtered_low_score_chunks > 0) {
    parts.push(`<span class="badge">已过滤低分 ${trace.filtered_low_score_chunks}</span>`);
  }
  if (trace.fast_path === "golden_qa_direct") {
    parts.push(`<span class="badge badge-golden">⚡ Golden QA 直出</span>`);
  }
  if (trace.golden_hits?.length) {
    parts.push(`<span class="badge badge-golden">★ 命中错题本 ${trace.golden_hits.length}</span>`);
  }
  if (trace.refusal_stage && trace.refusal_stage !== "none") {
    parts.push(`<span class="badge badge-refusal">拒答: ${escapeHtml(trace.refusal_stage)}</span>`);
  }
  if (trace.top1_score) {
    parts.push(`<span class="badge">top1=${Number(trace.top1_score).toFixed(3)}</span>`);
  }
  if (trace.warnings?.length) {
    parts.push(`<span class="badge badge-refusal">⚠️ 检索已降级</span>`);
  }
  return parts.join("");
}

function renderAssistantCard(msg, idx) {
  const trace = msg.trace;
  const usage = trace?.usage;
  const isHardRefusal = trace?.refusal_stage === "retrieval";
  const isSemanticRefusal =
    trace?.refusal_stage === "generation" || isSemanticRefusalAnswer(msg.answer);
  const hideGallery = isHardRefusal || isSemanticRefusal;
  const stats = trace
    ? `检索 ${formatMs(trace.retrieval_ms)} · 首字 ${formatMs(trace.ttft_ms)} · 总计 ${formatMs(trace.total_ms)}${usage?.total_tokens ? ` · ${usage.total_tokens} tok` : ""}`
    : "生成中...";
  const answerHtml = msg.answer
    ? renderAnswerWithCitations(msg.answer, trace)
    : `<span class="muted">正在等待响应...</span>`;

  const hasDbResult = Boolean(
    trace?.db_evidence?.length
    || (trace?.tool_calls || []).some((tc) => tc.ok && String(tc.tool_name || "").startsWith("db."))
  );
  const saveSqlBtn = hasDbResult
    ? `<button type="button" class="btn btn-sm" data-save-sql-example="${idx}" ${msg.streaming ? "disabled" : ""}>⭐ 收藏为查库范例</button>`
    : "";

  return `
    <div class="msg-card assistant" data-msg-idx="${idx}">
      <div class="msg-header">
        <div class="msg-badges"><span>🤖 Assistant</span>${renderBadgesHtml(msg)}</div>
        <span class="mono small muted">${escapeHtml(stats)}</span>
      </div>
      ${renderReasoningHtml(msg.reasoning)}
      ${trace?.warnings?.length ? `<div class="warning-box">${trace.warnings.map((item) => `⚠️ ${escapeHtml(item)}`).join("<br/>")}</div>` : ""}
      ${renderToolCallsHtml(msg.toolCalls || trace?.tool_calls)}
      <div class="msg-body">${answerHtml}</div>
      ${hideGallery ? "" : renderChunkGalleryHtml(msg)}
      <div class="msg-footer">
        <div class="msg-badges">
          ${!isHardRefusal && (trace?.chunks?.length || trace?.golden_hits?.length || trace?.db_evidence?.length) ? `<button type="button" class="btn btn-sm" data-open-drawer="${idx}">查看引用片段 (${(trace.chunks?.length || 0) + (trace.golden_hits?.length || 0) + (trace.db_evidence?.length || 0)})</button>` : ""}
          ${saveSqlBtn}
        </div>
        <div class="msg-badges">
          <button type="button" class="btn btn-sm" data-thumb-up="${idx}" ${msg.streaming ? "disabled" : ""}>👍 满意</button>
          <button type="button" class="btn btn-sm" data-thumb-down="${idx}" ${msg.streaming ? "disabled" : ""}>👎 报错</button>
        </div>
      </div>
    </div>`;
}

function renderMessages() {
  const thread = document.getElementById("chat-thread");
  if (state.messages.length === 0) {
    thread.innerHTML = `
      <div class="empty-state">
        <h3>💬 游戏策划文档智能问答</h3>
        <p class="muted">支持 DeepSeek / OpenAI / Gemini 与 Fast / Deep 双车道编排。点击回答中的 [n] 角标可查看原文与四路召回评分。</p>
      </div>`;
    return;
  }
  thread.innerHTML = state.messages.map((msg, idx) => {
    if (msg.role === "user") {
      return `<div class="msg-card user"><div class="msg-header"><span>👤 User</span></div><div class="msg-body">${escapeHtml(msg.content)}</div></div>`;
    }
    return renderAssistantCard(msg, idx);
  }).join("");
  thread.scrollTop = thread.scrollHeight;
}

function renderChunkScores(ds) {
  if (!ds) return "";
  const rerank = ds.rerank == null ? "-" : Number(ds.rerank).toFixed(4);
  return `
    <div class="score-row">
      <span class="badge">dense: ${Number(ds.dense || 0).toFixed(4)}</span>
      <span class="badge">bm25: ${Number(ds.bm25 || 0).toFixed(4)}</span>
      <span class="badge">rrf: ${Number(ds.rrf || 0).toFixed(4)}</span>
      <span class="badge">rerank: ${rerank}</span>
    </div>`;
}

function openEvidenceDrawer(trace, highlightIdx = null, highlightGoldenIdx = null) {
  const drawer = document.getElementById("evidence-drawer");
  const body = document.getElementById("drawer-body");
  const chunks = trace?.chunks || [];
  const goldenHtml = (trace?.golden_hits || []).map((g, idx) => {
    const gIdx = idx + 1;
    const isHit = highlightGoldenIdx != null && gIdx === Number(highlightGoldenIdx);
    return `
    <div class="chunk-card ${isHit ? "highlighted" : ""}" id="drawer-golden-${gIdx}">
      <div class="msg-header"><span class="badge badge-golden">[G${gIdx}] ★ Golden QA · sim=${Number(g.similarity || 0).toFixed(3)}</span><span class="mono small">${escapeHtml(g.qa_id)}</span></div>
      <div><strong>Q:</strong> ${escapeHtml(g.question)}</div>
      <div class="chunk-text" style="margin-top:6px;">${escapeHtml(g.verified_answer)}</div>
    </div>`;
  }).join("");

  const chunksHtml = chunks.map((c) => {
    const isHit = highlightIdx != null && Number(c.index) === Number(highlightIdx);
    const imgs = extractMarkdownImages(c.expanded_text || "", c.doc_id || "");
    const imgsHtml = imgs.length
      ? `<div class="chunk-images">${imgs.map((img) => `<img src="${escapeHtml(img.src)}" alt="${escapeHtml(img.alt)}" loading="lazy" data-zoom-img="${escapeHtml(img.src)}" />`).join("")}</div>`
      : "";
    return `
      <div class="chunk-card ${isHit ? "highlighted" : ""}" id="drawer-chunk-${c.index}">
        <div class="msg-header">
          <span class="badge">[${c.index}] score=${Number(c.score || 0).toFixed(4)}</span>
          <span class="mono small muted">${escapeHtml((c.doc_hash || "").slice(0, 10))}</span>
        </div>
        <div class="small"><strong>${escapeHtml(c.doc_id)}</strong></div>
        <div class="small muted">${escapeHtml(c.heading_path || "(root)")}</div>
        ${renderChunkScores(c.debug_scores)}
        <div class="chunk-text">${escapeHtml(c.expanded_text || "")}</div>
        ${imgsHtml}
      </div>`;
  }).join("");

  const planHtml = trace?.query_plan
    ? `<div class="chunk-card">
        <div class="msg-header"><span class="badge badge-golden">QueryPlanner · ${escapeHtml(trace.query_plan.planner_layer || "")}</span><span class="badge">${escapeHtml(trace.query_plan.route || "")}</span>${trace.query_plan.is_topic_shift ? `<span class="badge badge-refusal">话题切换</span>` : ""}</div>
        <div class="small"><strong>独立问题:</strong> ${escapeHtml(trace.query_plan.standalone_query || "")}</div>
        ${trace.query_plan.doc_queries?.length ? `<div class="small muted">文档改写: ${escapeHtml(trace.query_plan.doc_queries.join(" | "))}</div>` : ""}
        ${trace.query_plan.db_intent ? `<div class="small muted">查库意图: ${escapeHtml(trace.query_plan.db_intent)}</div>` : ""}
      </div>`
    : "";
  const sqlFewShotHtml = (trace?.recalled_sql_examples || []).length
    ? `<div class="chunk-card">
        <div class="msg-header"><span class="badge badge-golden">Dynamic Few-shot 查库范例 (${trace.recalled_sql_examples.length})</span></div>
        ${trace.recalled_sql_examples.map((ex) => `<div class="small" style="margin-top:4px;"><strong>${escapeHtml(ex.question)}</strong> (score=${Number(ex.score || 0).toFixed(3)})<div class="mono muted">${escapeHtml(ex.sql)}</div></div>`).join("")}
      </div>`
    : "";
  const dbHtml = (trace?.db_evidence || []).map((d) => `
    <div class="chunk-card" id="drawer-db-${d.index}">
      <div class="msg-header"><span class="badge badge-golden">[DB${d.index}] ${escapeHtml(d.tool_name || "")}</span><span class="mono small muted">${escapeHtml(d.table_name || d.schema_name || "")}</span></div>
      ${d.sql ? `<div class="small mono">${escapeHtml(d.sql)}</div>` : ""}
      <div class="chunk-text">${escapeHtml(d.raw_preview || d.summary || "")}</div>
    </div>`).join("");

  body.innerHTML = (planHtml + sqlFewShotHtml + dbHtml + goldenHtml + chunksHtml) || `<div class="muted">暂无检索命中片段。</div>`;
  drawer.classList.add("open");
  if (highlightIdx != null) {
    const target = document.getElementById(`drawer-chunk-${highlightIdx}`);
    if (target) target.scrollIntoView({ behavior: "smooth", block: "center" });
  } else if (highlightGoldenIdx != null) {
    const target = document.getElementById(`drawer-golden-${highlightGoldenIdx}`);
    if (target) target.scrollIntoView({ behavior: "smooth", block: "center" });
  }
}

function setStreamingUi(isStreaming, statusText = "") {
  state.streaming = isStreaming;
  document.getElementById("chat-send-btn").classList.toggle("hidden", isStreaming);
  document.getElementById("chat-stop-btn").classList.toggle("hidden", !isStreaming);
  const statusEl = document.getElementById("chat-status-line");
  statusEl.textContent = statusText;
  statusEl.classList.toggle("hidden", !statusText);
}

function handleSseEvent(event, data, assistantMsg) {
  if (event === "status") {
    const msg = typeof data === "string" ? data : (data?.message || data?.stage || "");
    if (msg) setStreamingUi(true, `状态: ${msg}`);
    return;
  }
  if (event === "trace_init") {
    assistantMsg.trace = data;
  } else if (event === "reasoning_delta") {
    const delta = typeof data === "string" ? data : (data?.delta ?? data?.reasoning_delta ?? "");
    assistantMsg.reasoning += delta;
  } else if (event === "text_delta") {
    const delta = typeof data === "string" ? data : (data?.delta ?? data?.text_delta ?? "");
    assistantMsg.answer += delta;
  } else if (event === "tool_call") {
    assistantMsg.toolCalls.push(data);
  } else if (event === "done") {
    if (typeof data?.answer === "string" && data.answer) assistantMsg.answer = data.answer;
    if (typeof data?.reasoning === "string" && data.reasoning) assistantMsg.reasoning = data.reasoning;
    assistantMsg.trace = data?.trace || (data?.request_id ? data : assistantMsg.trace);
  } else if (event === "error") {
    const errMsg = typeof data === "string" ? data : (data?.message || data?.detail || "流式生成出错");
    throw new Error(errMsg);
  }
  renderMessages();
}

async function sendChatMessage() {
  if (state.streaming) return;
  const input = document.getElementById("chat-input");
  const question = input.value.trim();
  if (!question) return;

  const history = buildPureQaHistory(state.messages);

  input.value = "";
  state.messages.push({ role: "user", content: question });
  const assistantMsg = { role: "assistant", answer: "", reasoning: "", toolCalls: [], trace: null, streaming: true };
  state.messages.push(assistantMsg);
  renderMessages();

  const controller = new AbortController();
  state.abortController = controller;
  setStreamingUi(true, "正在连接服务端并检索文档...");

  const rawTopK = document.getElementById("chat-top-k").value.trim();
  const payload = {
    question,
    history,
    mode: document.getElementById("chat-mode").value,
    top_k: rawTopK ? Number(rawTopK) : null,
    llm: getChatLlmConfig(),
  };

  try {
    await streamChat(payload, {
      signal: controller.signal,
      onEvent: (ev, data) => handleSseEvent(ev, data, assistantMsg),
    });
  } catch (err) {
    if (err.name === "AbortError") {
      assistantMsg.answer += assistantMsg.answer ? "\n\n[已手动停止生成]" : "[已手动停止生成]";
      showToast("已停止生成", "info");
    } else {
      assistantMsg.answer += `\n\n[错误] ${err.message}`;
      showToast(err.message, "error");
    }
  } finally {
    assistantMsg.streaming = false;
    state.abortController = null;
    setStreamingUi(false, "");
    renderMessages();
  }
}

function openBadcaseModal(msgIdx) {
  const msg = state.messages[msgIdx];
  if (!msg || !msg.trace) {
    showToast("该条回答缺少 Trace，无法提交 Badcase", "error");
    return;
  }
  state.activeBadcaseMsgIndex = msgIdx;
  document.getElementById("badcase-note").value = "";
  document.getElementById("badcase-reason").value = "hallucination";
  document.getElementById("badcase-modal").classList.add("open");
}

async function submitBadcaseModal() {
  const msg = state.messages[state.activeBadcaseMsgIndex];
  if (!msg || !msg.trace) return;
  const reason = document.getElementById("badcase-reason").value;
  const note = document.getElementById("badcase-note").value.trim();
  const gapReason = note ? `[${reason}] ${note}` : `[${reason}] 用户点踩反馈`;
  try {
    await api.submitEvolutionFeedback({
      vote: "down",
      question: msg.trace.standalone_query || msg.trace.original_query || "未记录问题",
      answer: msg.answer,
      reason: gapReason,
      request_id: msg.trace.request_id || "",
      mode: msg.trace.mode || "",
      intent: msg.trace.intent || "",
      top1_score: Number(msg.trace.top1_score || 0),
    });
    const res = await api.createBadcase({ reason, note, answer: msg.answer, trace: msg.trace });
    document.getElementById("badcase-modal").classList.remove("open");
    showToast(`已记录盲区与 Badcase (${res.badcase_id})`, "success");
  } catch (err) {
    showToast(`提交失败: ${err.message}`, "error");
  }
}

function openSqlExampleModal(msgIdx) {
  const msg = state.messages[msgIdx];
  const trace = msg?.trace;
  if (!trace) return;
  const dbEvidence = trace.db_evidence || [];
  const tables = [...new Set(dbEvidence.map((d) => d.table_name).filter(Boolean))];
  const sqlList = dbEvidence.map((d) => d.sql).filter(Boolean);
  const fallbackSql = tables.length ? `SELECT * FROM ${tables[0]} LIMIT 20` : "";
  document.getElementById("sqlex-question").value = trace.standalone_query || trace.original_query || "";
  document.getElementById("sqlex-tables").value = tables.join(", ");
  document.getElementById("sqlex-sql").value = sqlList[sqlList.length - 1] || fallbackSql;
  document.getElementById("sqlex-note").value = "";
  document.getElementById("sql-example-modal").classList.add("open");
}

async function submitSqlExampleModal() {
  const question = document.getElementById("sqlex-question").value.trim();
  const tablesRaw = document.getElementById("sqlex-tables").value;
  const sql = document.getElementById("sqlex-sql").value.trim();
  const note = document.getElementById("sqlex-note").value.trim();
  if (!question || !sql) {
    showToast("请填写标准问题与只读 SQL", "error");
    return;
  }
  const tables = tablesRaw.split(/[,，\s]+/).map((t) => t.trim()).filter(Boolean);
  try {
    const rec = await api.createSqlExample({ question, tables, sql, note });
    document.getElementById("sql-example-modal").classList.remove("open");
    showToast(`已收藏为查库范例 (${rec.id})`, "success");
  } catch (err) {
    showToast(`收藏失败: ${err.message}`, "error");
  }
}

function syncProviderForm(provider) {
  const modelEl = document.getElementById("chat-model");
  const baseEl = document.getElementById("chat-base-url");
  const keyEl = document.getElementById("chat-api-key");
  const def = PROVIDER_DEFAULTS[provider] || PROVIDER_DEFAULTS.deepseek;
  const envP = state.envConfig?.providers?.[provider];

  modelEl.value = envP?.model || def.model;
  baseEl.value = envP?.base_url || "";
  baseEl.placeholder = def.baseUrl || "可选覆盖 Base URL";
  keyEl.value = getSessionKey(provider);
  keyEl.placeholder = envP?.has_api_key
    ? `已配置 .env (${envP.api_key_masked})，留空即使用`
    : "留空则使用服务端 .env 默认";
}

async function loadEnvProviderConfig() {
  try {
    const cfg = await api.fetchEnvConfig();
    state.envConfig = cfg;
    const providerEl = document.getElementById("chat-provider");
    if (cfg?.default_provider) providerEl.value = cfg.default_provider;
    syncProviderForm(providerEl.value);
  } catch (err) {
    showToast(`读取 .env 配置失败: ${err.message}`, "error");
  }
}

async function saveProviderToEnv() {
  const provider = document.getElementById("chat-provider").value;
  const model = document.getElementById("chat-model").value.trim();
  const baseUrl = document.getElementById("chat-base-url").value.trim();
  const apiKey = document.getElementById("chat-api-key").value.trim();
  try {
    const updated = await api.updateEnvConfig({
      provider,
      model,
      base_url: baseUrl,
      api_key: apiKey,
    });
    state.envConfig = updated;
    if (apiKey) {
      setSessionKey(provider, "");
      document.getElementById("chat-api-key").value = "";
    }
    syncProviderForm(provider);
    showToast("已保存到 .env 并立即生效", "success");
  } catch (err) {
    showToast(`保存 .env 失败: ${err.message}`, "error");
  }
}

function bindProviderInputs() {
  const providerEl = document.getElementById("chat-provider");
  const keyEl = document.getElementById("chat-api-key");
  syncProviderForm(providerEl.value);
  providerEl.addEventListener("change", () => syncProviderForm(providerEl.value));
  keyEl.addEventListener("input", () => setSessionKey(providerEl.value, keyEl.value.trim()));
  document.getElementById("chat-save-env-btn")?.addEventListener("click", saveProviderToEnv);
  loadEnvProviderConfig();
}

function bindThreadEvents() {
  const thread = document.getElementById("chat-thread");
  const handleZoom = (e) => {
    const img = e.target.closest("[data-zoom-img]");
    if (img) window.open(img.dataset.zoomImg, "_blank", "noopener");
  };
  document.getElementById("drawer-body")?.addEventListener("click", handleZoom);
  thread.addEventListener("click", (e) => {
    const zoomImg = e.target.closest("[data-zoom-img]");
    if (zoomImg) {
      window.open(zoomImg.dataset.zoomImg, "_blank", "noopener");
      return;
    }
    const citeBtn = e.target.closest("[data-cite-idx]");
    if (citeBtn) {
      const card = citeBtn.closest("[data-msg-idx]");
      const msg = state.messages[Number(card.dataset.msgIdx)];
      if (msg?.trace) openEvidenceDrawer(msg.trace, Number(citeBtn.dataset.citeIdx), null);
      return;
    }
    const goldenBtn = e.target.closest("[data-golden-idx]");
    if (goldenBtn) {
      const card = goldenBtn.closest("[data-msg-idx]");
      const msg = state.messages[Number(card.dataset.msgIdx)];
      if (msg?.trace) openEvidenceDrawer(msg.trace, null, Number(goldenBtn.dataset.goldenIdx));
      return;
    }
    const dbBtn = e.target.closest("[data-open-drawer-db]");
    if (dbBtn) {
      const card = dbBtn.closest("[data-msg-idx]");
      const msg = state.messages[Number(card.dataset.msgIdx)];
      if (msg?.trace) {
        openEvidenceDrawer(msg.trace, null, null);
        document.getElementById(`drawer-db-${Number(dbBtn.dataset.openDrawerDb)}`)?.scrollIntoView({ behavior: "smooth", block: "center" });
      }
      return;
    }
    const drawerBtn = e.target.closest("[data-open-drawer]");
    if (drawerBtn) {
      const msg = state.messages[Number(drawerBtn.dataset.openDrawer)];
      if (msg?.trace) openEvidenceDrawer(msg.trace, null);
      return;
    }
    const saveSqlBtn = e.target.closest("[data-save-sql-example]");
    if (saveSqlBtn) {
      openSqlExampleModal(Number(saveSqlBtn.dataset.saveSqlExample));
      return;
    }
    const upBtn = e.target.closest("[data-thumb-up]");
    if (upBtn) {
      const msg = state.messages[Number(upBtn.dataset.thumbUp)];
      if (msg?.trace) {
        api.submitEvolutionFeedback({
          vote: "up",
          question: msg.trace.standalone_query || msg.trace.original_query || "满意反馈",
          request_id: msg.trace.request_id || "",
        }).catch(() => {});
      }
      showToast("感谢反馈！回答已标记为满意", "success");
      return;
    }
    const downBtn = e.target.closest("[data-thumb-down]");
    if (downBtn) openBadcaseModal(Number(downBtn.dataset.thumbDown));
  });
}

export function initChatView() {
  bindProviderInputs();
  bindThreadEvents();

  document.getElementById("chat-send-btn").addEventListener("click", sendChatMessage);
  document.getElementById("chat-stop-btn").addEventListener("click", () => state.abortController?.abort());
  document.getElementById("chat-clear-btn").addEventListener("click", () => {
    if (state.streaming) state.abortController?.abort();
    state.messages = [];
    renderMessages();
  });
  document.getElementById("chat-input").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendChatMessage();
    }
  });
  document.getElementById("drawer-close-btn").addEventListener("click", () => {
    document.getElementById("evidence-drawer").classList.remove("open");
  });
  document.getElementById("badcase-cancel-btn").addEventListener("click", () => {
    document.getElementById("badcase-modal").classList.remove("open");
  });
  document.getElementById("badcase-submit-btn").addEventListener("click", submitBadcaseModal);
  document.getElementById("sqlex-cancel-btn")?.addEventListener("click", () => {
    document.getElementById("sql-example-modal").classList.remove("open");
  });
  document.getElementById("sqlex-submit-btn")?.addEventListener("click", submitSqlExampleModal);
  renderMessages();
}
