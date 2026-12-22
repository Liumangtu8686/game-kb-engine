import { api, escapeHtml, showToast } from "./api.js";

const MEMORY_SECTIONS = ["业务黑话与表映射", "字段与数值坑点", "全局口径约定"];
const TRIGGER_LABELS = {
  thumbs_down: "👎 人工点踩",
  low_retrieval_score: "📉 检索低分无召回",
  ungrounded_numbers: "⚠️ 数值核对告警",
  db_query_failed: "🗄️ 查库失败",
};

const evoState = {
  memory: null,
  examples: [],
  gaps: [],
  openGapCount: 0,
  gapFilter: "open",
};

function renderShell() {
  const root = document.getElementById("evolution-root");
  if (!root || root.dataset.ready === "1") return;
  root.dataset.ready = "1";
  root.innerHTML = `
    <div class="panel-card">
      <div class="panel-header">
        <div>
          <h3 style="margin:0;">🧠 团队共享记忆（TEAM_MEMORY.md）</h3>
          <div class="small muted">热读取机制：保存后无需重启服务，立即对所有 Deep 规划与查库会话生效</div>
        </div>
        <div style="display:flex;gap:8px;align-items:center;">
          <span id="evo-memory-counter" class="mono small muted">0 / 4000 chars</span>
          <button id="evo-memory-refresh-btn" type="button" class="btn btn-sm">刷新</button>
          <button id="evo-memory-save-btn" type="button" class="btn btn-primary btn-sm">保存共享记忆</button>
        </div>
      </div>
      <div id="evo-memory-warn" class="warning-box hidden" style="margin-bottom:10px;"></div>
      <textarea id="evo-memory-editor" class="input-control mono" style="min-height:200px;line-height:1.6;"></textarea>
    </div>

    <div class="panel-card">
      <div class="panel-header">
        <h3>⭐ 查库范例本（SQL_EXAMPLES.yaml） <span id="evo-sqlex-count" class="small muted mono"></span></h3>
        <button id="evo-sqlex-refresh-btn" type="button" class="btn btn-sm">刷新</button>
      </div>
      <table class="data-table">
        <thead><tr><th>问题 / 备注</th><th>关联表</th><th>只读 SQL 范例</th><th>操作</th></tr></thead>
        <tbody id="evo-sqlex-tbody"></tbody>
      </table>
    </div>

    <div class="panel-card">
      <div class="panel-header">
        <h3>🕳️ 知识盲区与异常清单（knowledge_gaps.jsonl） <span id="evo-gap-counts" class="small muted mono"></span></h3>
        <div style="display:flex;gap:8px;align-items:center;">
          <select id="evo-gap-filter" class="input-control" style="width:150px;">
            <option value="open" selected>open (未解决)</option>
            <option value="resolved">resolved (已解决)</option>
            <option value="">全部</option>
          </select>
          <button id="evo-gap-refresh-btn" type="button" class="btn btn-sm">刷新</button>
        </div>
      </div>
      <table class="data-table">
        <thead><tr><th>触发来源 / 状态</th><th>问题与原因</th><th>操作</th></tr></thead>
        <tbody id="evo-gaps-tbody"></tbody>
      </table>
    </div>
  `;
  bindEvents();
}

function updateMemoryCounter(text, warnChars = 4000, serverWarn = "") {
  const count = (text || "").length;
  const counterEl = document.getElementById("evo-memory-counter");
  const warnEl = document.getElementById("evo-memory-warn");
  if (counterEl) {
    counterEl.textContent = `${count} / ${warnChars} chars`;
    counterEl.style.color = count > warnChars ? "var(--warning)" : "";
  }
  if (warnEl) {
    const over = count > warnChars;
    warnEl.classList.toggle("hidden", !over);
    warnEl.textContent = over
      ? (serverWarn || `⚠️ 当前共有 ${count} 字符，超过建议上限 ${warnChars} 字符，建议定期精简条目以免塞爆上下文。`)
      : "";
  }
}

function renderSqlExamples() {
  const tbody = document.getElementById("evo-sqlex-tbody");
  const countEl = document.getElementById("evo-sqlex-count");
  if (countEl) countEl.textContent = `(${evoState.examples.length})`;
  if (!tbody) return;
  if (!evoState.examples.length) {
    tbody.innerHTML = `<tr><td colspan="4" class="muted">暂无收藏范例。可在问答页点击「⭐ 收藏为查库范例」加入。</td></tr>`;
    return;
  }
  tbody.innerHTML = evoState.examples.map((ex) => `
    <tr>
      <td>
        <div><strong>${escapeHtml(ex.question)}</strong></div>
        ${ex.note ? `<div class="small muted">${escapeHtml(ex.note)}</div>` : ""}
        <div class="small mono muted">${escapeHtml(ex.id)}</div>
      </td>
      <td class="mono small">${escapeHtml((ex.tables || []).join(", ") || "-")}</td>
      <td><pre class="mono small" style="margin:0;white-space:pre-wrap;">${escapeHtml(ex.sql)}</pre></td>
      <td><button type="button" class="btn btn-sm btn-danger" data-del-sqlex="${escapeHtml(ex.id)}">删除</button></td>
    </tr>
  `).join("");
}

function renderGaps() {
  const tbody = document.getElementById("evo-gaps-tbody");
  const countEl = document.getElementById("evo-gap-counts");
  if (countEl) countEl.textContent = `(未解决 ${evoState.openGapCount} / 共 ${evoState.gaps.length})`;
  if (!tbody) return;
  if (!evoState.gaps.length) {
    tbody.innerHTML = `<tr><td colspan="3" class="muted">当前筛选下暂无盲区记录。</td></tr>`;
    return;
  }
  tbody.innerHTML = evoState.gaps.map((gap) => {
    const triggerLabel = TRIGGER_LABELS[gap.trigger] || gap.trigger;
    const statusBadge = gap.status === "open"
      ? `<span class="badge badge-refusal">open</span>`
      : `<span class="badge">resolved</span>`;
    const actions = gap.status === "open"
      ? `
        <div style="display:flex;gap:6px;flex-wrap:wrap;">
          <button type="button" class="btn btn-sm btn-success" data-resolve-gap="${escapeHtml(gap.gap_id)}">✅ 标记已解决</button>
          <button type="button" class="btn btn-sm" data-append-gap="${escapeHtml(gap.gap_id)}">➕ 补充到团队记忆</button>
        </div>`
      : `<span class="small muted">${escapeHtml(gap.resolved_note || "已处理")}</span>`;
    return `
      <tr>
        <td>
          <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;">${statusBadge}<span class="badge">${escapeHtml(triggerLabel)}</span></div>
          <div class="small mono muted" style="margin-top:4px;">${escapeHtml(gap.gap_id)}</div>
        </td>
        <td>
          <div><strong>${escapeHtml(gap.question)}</strong></div>
          ${gap.reason ? `<div class="small muted">${escapeHtml(gap.reason)}</div>` : ""}
          ${gap.answer_preview ? `<div class="small muted" style="margin-top:4px;">原回答: ${escapeHtml(gap.answer_preview)}</div>` : ""}
        </td>
        <td>${actions}</td>
      </tr>
    `;
  }).join("");
}

async function refreshMemory() {
  const data = await api.fetchTeamMemory();
  evoState.memory = data;
  const editor = document.getElementById("evo-memory-editor");
  if (editor) editor.value = data.content || "";
  updateMemoryCounter(data.content || "", data.warn_chars || 4000, data.warn_message || "");
}

async function refreshSqlExamples() {
  const data = await api.fetchSqlExamples();
  evoState.examples = data.items || [];
  renderSqlExamples();
}

async function refreshGaps() {
  const data = await api.fetchKnowledgeGaps(evoState.gapFilter);
  evoState.gaps = data.items || [];
  evoState.openGapCount = data.open_count || 0;
  renderGaps();
}

async function saveTeamMemory() {
  const editor = document.getElementById("evo-memory-editor");
  if (!editor) return;
  try {
    const updated = await api.updateTeamMemory(editor.value);
    evoState.memory = updated;
    updateMemoryCounter(updated.content, updated.warn_chars, updated.warn_message);
    showToast(updated.over_limit ? "已保存 TEAM_MEMORY.md（注意：字符数已超 4000 建议精简）" : "已保存 TEAM_MEMORY.md，立即生效", updated.over_limit ? "info" : "success");
  } catch (err) {
    showToast(`保存失败: ${err.message}`, "error");
  }
}

async function handleAppendGapToMemory(gapId) {
  const gap = evoState.gaps.find((g) => g.gap_id === gapId);
  if (!gap) return;
  const sectionIdx = window.prompt(
    `选择追加分区序号：\n1. ${MEMORY_SECTIONS[0]}\n2. ${MEMORY_SECTIONS[1]}\n3. ${MEMORY_SECTIONS[2]}`,
    "2",
  );
  if (sectionIdx == null) return;
  const section = MEMORY_SECTIONS[Math.max(0, Math.min(2, Number(sectionIdx) - 1))] || MEMORY_SECTIONS[1];
  const defaultEntry = `${gap.question} -> ${gap.reason || "请补充具体表/字段/口径说明"}`;
  const entry = window.prompt(`补充到「${section}」的记忆条目：`, defaultEntry);
  if (!entry || !entry.trim()) return;
  try {
    await api.appendTeamMemory({ section, entry: entry.trim(), resolve_gap_id: gapId });
    showToast(`已补充到「${section}」并标记盲区已解决`, "success");
    await Promise.all([refreshMemory(), refreshGaps()]);
  } catch (err) {
    showToast(`操作失败: ${err.message}`, "error");
  }
}

function bindEvents() {
  const editor = document.getElementById("evo-memory-editor");
  editor?.addEventListener("input", () => {
    updateMemoryCounter(editor.value, evoState.memory?.warn_chars || 4000);
  });
  document.getElementById("evo-memory-refresh-btn")?.addEventListener("click", refreshMemory);
  document.getElementById("evo-memory-save-btn")?.addEventListener("click", saveTeamMemory);
  document.getElementById("evo-sqlex-refresh-btn")?.addEventListener("click", refreshSqlExamples);
  document.getElementById("evo-gap-refresh-btn")?.addEventListener("click", refreshGaps);
  document.getElementById("evo-gap-filter")?.addEventListener("change", (e) => {
    evoState.gapFilter = e.target.value;
    refreshGaps();
  });

  document.getElementById("evo-sqlex-tbody")?.addEventListener("click", async (e) => {
    const btn = e.target.closest("[data-del-sqlex]");
    if (!btn) return;
    try {
      await api.deleteSqlExample(btn.dataset.delSqlex);
      showToast("已删除查库范例", "info");
      await refreshSqlExamples();
    } catch (err) {
      showToast(`删除失败: ${err.message}`, "error");
    }
  });

  document.getElementById("evo-gaps-tbody")?.addEventListener("click", async (e) => {
    const resolveBtn = e.target.closest("[data-resolve-gap]");
    if (resolveBtn) {
      try {
        await api.resolveKnowledgeGap(resolveBtn.dataset.resolveGap, "工作台一键标记已解决");
        showToast("已标记为已解决", "success");
        await refreshGaps();
      } catch (err) {
        showToast(`标记失败: ${err.message}`, "error");
      }
      return;
    }
    const appendBtn = e.target.closest("[data-append-gap]");
    if (appendBtn) await handleAppendGapToMemory(appendBtn.dataset.appendGap);
  });
}

export async function loadEvolutionView() {
  renderShell();
  try {
    await Promise.all([refreshMemory(), refreshSqlExamples(), refreshGaps()]);
  } catch (err) {
    showToast(`加载团队记忆与盲区失败: ${err.message}`, "error");
  }
}

export function initEvolutionView() {
  renderShell();
}
