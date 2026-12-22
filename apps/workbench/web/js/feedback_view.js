import { api, escapeHtml, showToast } from "./api.js";

const state = {
  badcases: [],
  goldenItems: [],
  evalModalBadcaseId: "",
  goldenModalMode: "create",
  goldenTargetId: "",
};

function parseLines(text) {
  return (text || "")
    .split(/\r?\n|,/)
    .map((s) => s.trim())
    .filter(Boolean);
}

function formatBoundDocsText(boundDocs) {
  return (boundDocs || [])
    .map((d) => (d.doc_hash ? `${d.doc_id}|${d.doc_hash}` : d.doc_id))
    .join("\n");
}

function parseBoundDocsText(text) {
  const seen = new Set();
  const docs = [];
  for (const raw of (text || "").split(/\r?\n/)) {
    const line = raw.trim();
    if (!line) continue;
    const [docId, docHash = ""] = line.split("|").map((s) => s.trim());
    if (!docId || seen.has(docId)) continue;
    seen.add(docId);
    docs.push({ doc_id: docId, doc_hash: docHash });
  }
  return docs;
}

function extractUniqueDocsFromTrace(trace) {
  const seen = new Set();
  const docs = [];
  for (const c of trace?.chunks || []) {
    if (!c.doc_id || seen.has(c.doc_id)) continue;
    seen.add(c.doc_id);
    docs.push({ doc_id: c.doc_id, doc_hash: c.doc_hash || "" });
  }
  return docs;
}

function statusBadgeHtml(status) {
  const clsMap = {
    pending: "badge-pending",
    active: "badge-active",
    stale: "badge-stale",
    graduated_eval: "badge-active",
    graduated_golden_qa: "badge-golden",
  };
  const cls = clsMap[status] || "";
  return `<span class="badge ${cls}">${escapeHtml(status)}</span>`;
}

function renderBadcaseRow(bc) {
  const trace = bc.trace || {};
  const chunksSummary = (trace.chunks || [])
    .map((c) => `[${c.index}] ${c.doc_id} (${c.heading_path || "root"}) score=${Number(c.score || 0).toFixed(3)}`)
    .join("\n");
  return `
    <tr>
      <td class="mono small">${escapeHtml(bc.badcase_id)}<br>${statusBadgeHtml(bc.status)}</td>
      <td class="mono small">${escapeHtml(bc.reason)}</td>
      <td>
        <div><strong>Q:</strong> ${escapeHtml(trace.original_query || "")}</div>
        ${bc.note ? `<div class="small muted">备注: ${escapeHtml(bc.note)}</div>` : ""}
        <details class="collapsible-box" style="margin-top:6px;">
          <summary><span>查看 Trace 与原回答</span><span class="mono small">top1=${Number(trace.top1_score || 0).toFixed(3)}</span></summary>
          <div class="collapsible-body">
            <div><strong>改写问句:</strong> ${escapeHtml(trace.rewritten_query || "(未改写)")} | <strong>拒答:</strong> ${escapeHtml(trace.refusal_stage || "none")}</div>
            <div style="margin-top:4px;"><strong>原回答:</strong>\n${escapeHtml(bc.answer || "")}</div>
            ${chunksSummary ? `<div style="margin-top:4px;"><strong>命中片段:</strong>\n${escapeHtml(chunksSummary)}</div>` : ""}
          </div>
        </details>
      </td>
      <td>
        <div style="display:flex;flex-wrap:wrap;gap:6px;">
          <button type="button" class="btn btn-sm btn-primary" data-grad-eval="${escapeHtml(bc.badcase_id)}">沉淀评测集</button>
          <button type="button" class="btn btn-sm btn-success" data-grad-golden="${escapeHtml(bc.badcase_id)}">入错题本</button>
          <button type="button" class="btn btn-sm" data-bc-status="doc_issue_logged" data-bc-id="${escapeHtml(bc.badcase_id)}">标文档问题</button>
          <button type="button" class="btn btn-sm" data-bc-status="ignored" data-bc-id="${escapeHtml(bc.badcase_id)}">忽略</button>
        </div>
      </td>
    </tr>`;
}

function renderGoldenRow(qa) {
  const effectiveStatus = qa.is_stale ? "stale" : qa.status;
  const boundHtml = (qa.bound_docs || []).map((d) => (
    `<div class="mono small">${escapeHtml(d.doc_id)} <span class="muted">${escapeHtml((d.doc_hash || "").slice(0, 8))}</span></div>`
  )).join("") || `<span class="muted small">无绑定</span>`;

  return `
    <tr>
      <td class="mono small">
        ${escapeHtml(qa.qa_id)}<br>${statusBadgeHtml(effectiveStatus)}
        ${qa.stale_reason ? `<div class="small" style="color:var(--danger);margin-top:3px;">${escapeHtml(qa.stale_reason)}</div>` : ""}
      </td>
      <td>
        <div><strong>Q:</strong> ${escapeHtml(qa.question)}</div>
        <div class="small muted" style="margin-top:4px;white-space:pre-wrap;">${escapeHtml(qa.verified_answer)}</div>
        ${qa.reasoning_note ? `<div class="small muted" style="margin-top:3px;">备注: ${escapeHtml(qa.reasoning_note)}</div>` : ""}
      </td>
      <td>${boundHtml}</td>
      <td>
        <div style="display:flex;flex-wrap:wrap;gap:6px;">
          <button type="button" class="btn btn-sm btn-success" data-qa-reactivate="${escapeHtml(qa.qa_id)}">复核激活</button>
          <button type="button" class="btn btn-sm" data-qa-edit="${escapeHtml(qa.qa_id)}">编辑</button>
          <button type="button" class="btn btn-sm btn-danger" data-qa-del="${escapeHtml(qa.qa_id)}">删除</button>
        </div>
      </td>
    </tr>`;
}

export async function refreshBadcases() {
  const statusFilter = document.getElementById("badcase-status-filter").value;
  try {
    const res = await api.fetchBadcases(statusFilter);
    state.badcases = res.items || [];
    document.getElementById("badcase-counts").textContent = `总计 ${res.total || 0} · 待审核 ${res.pending_count || 0}`;
    document.getElementById("badcases-tbody").innerHTML = state.badcases.map(renderBadcaseRow).join("")
      || `<tr><td colspan="4" class="muted">暂无 Badcase 记录</td></tr>`;
  } catch (err) {
    showToast(`加载 Badcase 失败: ${err.message}`, "error");
  }
}

export async function refreshGoldenQA() {
  try {
    const res = await api.fetchGoldenQA();
    state.goldenItems = res.items || [];
    document.getElementById("golden-counts").textContent =
      `总计 ${res.total || 0} · Active ${res.active_count || 0} · Stale ${res.stale_count || 0}`;
    document.getElementById("golden-tbody").innerHTML = state.goldenItems.map(renderGoldenRow).join("")
      || `<tr><td colspan="4" class="muted">暂无黄金错题</td></tr>`;
  } catch (err) {
    showToast(`加载黄金错题本失败: ${err.message}`, "error");
  }
}

function openGraduateEvalModal(badcaseId) {
  const bc = state.badcases.find((item) => item.badcase_id === badcaseId);
  if (!bc) return;
  const trace = bc.trace || {};
  state.evalModalBadcaseId = badcaseId;
  document.getElementById("grad-eval-question").value = trace.original_query || "";
  document.getElementById("grad-eval-role").value = "designer";
  document.getElementById("grad-eval-category").value = "badcase_regression";
  document.getElementById("grad-eval-difficulty").value = "medium";
  document.getElementById("grad-eval-behavior").value = "answer";
  document.getElementById("grad-eval-unanswerable").checked = false;
  document.getElementById("grad-eval-docs").value = extractUniqueDocsFromTrace(trace).map((d) => d.doc_id).join("\n");
  document.getElementById("grad-eval-facts").value = "";
  document.getElementById("grad-eval-ref-answer").value = bc.answer || "";
  document.getElementById("graduate-eval-modal").classList.add("open");
}

async function submitGraduateEval() {
  const id = state.evalModalBadcaseId;
  if (!id) return;
  const payload = {
    role: document.getElementById("grad-eval-role").value.trim() || "designer",
    category: document.getElementById("grad-eval-category").value.trim() || "badcase_regression",
    difficulty: document.getElementById("grad-eval-difficulty").value,
    question: document.getElementById("grad-eval-question").value.trim(),
    is_unanswerable: document.getElementById("grad-eval-unanswerable").checked,
    expected_behavior: document.getElementById("grad-eval-behavior").value,
    expected_docs: parseLines(document.getElementById("grad-eval-docs").value),
    expected_heading_paths: [],
    must_include_facts: parseLines(document.getElementById("grad-eval-facts").value),
    reference_answer: document.getElementById("grad-eval-ref-answer").value.trim(),
  };
  try {
    await api.graduateBadcaseEval(id, payload);
    document.getElementById("graduate-eval-modal").classList.remove("open");
    showToast("已沉淀进 eval_dataset.jsonl", "success");
    await refreshBadcases();
  } catch (err) {
    showToast(`沉淀失败: ${err.message}`, "error");
  }
}

function openGoldenModal(mode, targetId = "", prefill = {}) {
  state.goldenModalMode = mode;
  state.goldenTargetId = targetId;
  state.goldenTargetVersion = typeof prefill.version === "number" ? prefill.version : null;
  const titleMap = {
    graduate: "审核加入黄金错题本",
    create: "新增黄金错题",
    edit: `复核编辑黄金错题 (${targetId})`,
  };
  document.getElementById("golden-modal-title").textContent = titleMap[mode] || "黄金错题";
  document.getElementById("golden-question").value = prefill.question || "";
  document.getElementById("golden-answer").value = prefill.verified_answer || "";
  document.getElementById("golden-note").value = prefill.reasoning_note || "";
  document.getElementById("golden-bound-docs").value = formatBoundDocsText(prefill.bound_docs);
  document.getElementById("golden-refresh-row").classList.toggle("hidden", mode !== "edit");
  document.getElementById("golden-refresh-hashes").checked = true;
  document.getElementById("golden-qa-modal").classList.add("open");
}

async function submitGoldenModal() {
  const question = document.getElementById("golden-question").value.trim();
  const verifiedAnswer = document.getElementById("golden-answer").value.trim();
  const reasoningNote = document.getElementById("golden-note").value.trim();
  const boundDocs = parseBoundDocsText(document.getElementById("golden-bound-docs").value);
  if (!verifiedAnswer) {
    showToast("标准答案不能为空", "error");
    return;
  }
  try {
    if (state.goldenModalMode === "graduate") {
      await api.graduateBadcaseGolden(state.goldenTargetId, {
        question,
        verified_answer: verifiedAnswer,
        reasoning_note: reasoningNote,
        bound_docs: boundDocs,
      });
      showToast("已审核加入黄金错题本", "success");
    } else if (state.goldenModalMode === "create") {
      await api.createGoldenQA({ question, verified_answer: verifiedAnswer, reasoning_note: reasoningNote, bound_docs: boundDocs });
      showToast("已新增黄金错题", "success");
    } else {
      const patchBody = {
        question,
        verified_answer: verifiedAnswer,
        reasoning_note: reasoningNote,
        bound_docs: boundDocs,
        status: "active",
        refresh_doc_hashes: document.getElementById("golden-refresh-hashes").checked,
      };
      if (state.goldenTargetVersion !== null) {
        patchBody.expected_version = state.goldenTargetVersion;
      }
      await api.patchGoldenQA(state.goldenTargetId, patchBody);
      showToast("已更新并激活黄金错题", "success");
    }
    document.getElementById("golden-qa-modal").classList.remove("open");
    await Promise.all([refreshBadcases(), refreshGoldenQA()]);
  } catch (err) {
    showToast(`保存失败: ${err.message}`, "error");
  }
}

async function handleBadcasesClick(e) {
  const evalBtn = e.target.closest("[data-grad-eval]");
  if (evalBtn) return openGraduateEvalModal(evalBtn.dataset.gradEval);

  const goldenBtn = e.target.closest("[data-grad-golden]");
  if (goldenBtn) {
    const bc = state.badcases.find((item) => item.badcase_id === goldenBtn.dataset.gradGolden);
    if (!bc) return;
    return openGoldenModal("graduate", bc.badcase_id, {
      question: bc.trace?.original_query || "",
      verified_answer: bc.answer || "",
      reasoning_note: bc.note || "",
      bound_docs: extractUniqueDocsFromTrace(bc.trace),
    });
  }

  const statusBtn = e.target.closest("[data-bc-status]");
  if (statusBtn) {
    try {
      await api.updateBadcaseStatus(statusBtn.dataset.bcId, { status: statusBtn.dataset.bcStatus, note: "" });
      showToast("已更新 Badcase 状态", "success");
      await refreshBadcases();
    } catch (err) {
      showToast(`状态更新失败: ${err.message}`, "error");
    }
  }
}

async function handleGoldenClick(e) {
  const reactivateBtn = e.target.closest("[data-qa-reactivate]");
  if (reactivateBtn) {
    try {
      const qa = state.goldenItems.find((g) => g.qa_id === reactivateBtn.dataset.qaReactivate);
      const patchBody = { status: "active", refresh_doc_hashes: true };
      if (qa && typeof qa.version === "number") {
        patchBody.expected_version = qa.version;
      }
      await api.patchGoldenQA(reactivateBtn.dataset.qaReactivate, patchBody);
      showToast("已刷新文档哈希并重新激活", "success");
      await refreshGoldenQA();
    } catch (err) {
      showToast(`激活失败: ${err.message}`, "error");
    }
    return;
  }

  const editBtn = e.target.closest("[data-qa-edit]");
  if (editBtn) {
    const qa = state.goldenItems.find((g) => g.qa_id === editBtn.dataset.qaEdit);
    if (qa) openGoldenModal("edit", qa.qa_id, qa);
    return;
  }

  const delBtn = e.target.closest("[data-qa-del]");
  if (delBtn && window.confirm(`确认删除黄金错题 ${delBtn.dataset.qaDel}？`)) {
    try {
      await api.deleteGoldenQA(delBtn.dataset.qaDel);
      showToast("已删除黄金错题", "success");
      await refreshGoldenQA();
    } catch (err) {
      showToast(`删除失败: ${err.message}`, "error");
    }
  }
}

export function initFeedbackView() {
  document.getElementById("badcase-status-filter").addEventListener("change", refreshBadcases);
  document.getElementById("badcase-refresh-btn").addEventListener("click", refreshBadcases);
  document.getElementById("golden-refresh-btn").addEventListener("click", refreshGoldenQA);
  document.getElementById("golden-create-btn").addEventListener("click", () => openGoldenModal("create", "", {}));

  document.getElementById("badcases-tbody").addEventListener("click", handleBadcasesClick);
  document.getElementById("golden-tbody").addEventListener("click", handleGoldenClick);

  document.getElementById("grad-eval-cancel-btn").addEventListener("click", () => {
    document.getElementById("graduate-eval-modal").classList.remove("open");
  });
  document.getElementById("grad-eval-submit-btn").addEventListener("click", submitGraduateEval);

  document.getElementById("golden-cancel-btn").addEventListener("click", () => {
    document.getElementById("golden-qa-modal").classList.remove("open");
  });
  document.getElementById("golden-submit-btn").addEventListener("click", submitGoldenModal);
}
