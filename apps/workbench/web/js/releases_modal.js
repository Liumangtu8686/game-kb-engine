/**
 * 工作台固化发布快照、409 reindex_required 拦截提示与一键回滚弹窗模块。
 */
import { api, escapeHtml, showToast } from "./api.js";

const DEFAULT_DRAFT_PARAMS = Object.freeze({
  kb_revision: 0,
  top_k: 5,
  refusal_top1_threshold: 0.3,
  chunk_target_chars: 500,
});

let _onUpdated = null;
let _latestDraft = null;

function setBanner(text, kind = "info") {
  const el = document.getElementById("rel-error-banner");
  if (!el) return;
  if (!text) {
    el.classList.add("hidden");
    el.textContent = "";
    return;
  }
  el.textContent = text;
  el.className = `status-line ${kind === "error" ? "err" : ""}`.trim();
  el.classList.remove("hidden");
}

function renderDraftForm(draft) {
  _latestDraft = draft;
  const qp = draft.query_params || {};
  const ip = draft.ingestion_params || {};
  document.getElementById("rel-kb-revision").value = String(draft.kb_revision ?? DEFAULT_DRAFT_PARAMS.kb_revision);
  document.getElementById("rel-top-k").value = String(qp.top_k ?? DEFAULT_DRAFT_PARAMS.top_k);
  document.getElementById("rel-refusal-th").value = String(qp.refusal_top1_threshold ?? DEFAULT_DRAFT_PARAMS.refusal_top1_threshold);
  document.getElementById("rel-embed-model").value = ip.embedding_model || "";
  document.getElementById("rel-chunk-target").value = String(ip.chunk_target_chars ?? DEFAULT_DRAFT_PARAMS.chunk_target_chars);
  document.getElementById("rel-notes").value = draft.notes || "";
  const badge = document.getElementById("rel-reindex-badge");
  if (badge) {
    badge.textContent = draft.requires_reindex ? "入库参数已变 · 需重建索引" : "查询期可热发布";
    badge.className = draft.requires_reindex ? "badge err" : "badge";
  }
}

function renderReleaseList(listResp) {
  const tbody = document.getElementById("rel-history-tbody");
  const activeId = listResp.active_release_id || "";
  const activeEl = document.getElementById("rel-active-label");
  if (activeEl) activeEl.textContent = activeId || "draft (尚未发布)";
  const items = listResp.items || [];
  if (!items.length) {
    tbody.innerHTML = '<tr><td colspan="4" class="muted">暂无历史发布快照</td></tr>';
    return;
  }
  tbody.innerHTML = items.map((snap) => {
    const isActive = snap.release_id === activeId;
    const statusTag = isActive ? '<span class="badge">ACTIVE</span>' : '<span class="muted">历史快照</span>';
    const actionBtn = isActive
      ? '<span class="small muted">当前生效</span>'
      : `<button type="button" class="btn btn-sm" data-activate-release="${escapeHtml(snap.release_id)}">激活 / 回滚</button>`;
    return `<tr>
      <td class="mono">${escapeHtml(snap.release_id)}</td>
      <td class="mono">rev #${escapeHtml(snap.kb_revision)}</td>
      <td>${statusTag} <span class="small muted">${escapeHtml(snap.notes || "")}</span></td>
      <td>${actionBtn}</td>
    </tr>`;
  }).join("");
}

async function refreshReleasesModal() {
  setBanner("");
  const [draft, listResp] = await Promise.all([api.fetchReleaseDraft(), api.fetchReleases()]);
  renderDraftForm(draft);
  renderReleaseList(listResp);
}

function collectDraftPayload() {
  const baseQp = _latestDraft?.query_params || {};
  const baseIp = _latestDraft?.ingestion_params || {};
  return {
    kb_revision: Number(document.getElementById("rel-kb-revision").value || DEFAULT_DRAFT_PARAMS.kb_revision),
    notes: document.getElementById("rel-notes").value.trim(),
    query_params: {
      ...baseQp,
      top_k: Number(document.getElementById("rel-top-k").value || DEFAULT_DRAFT_PARAMS.top_k),
      refusal_top1_threshold: Number(document.getElementById("rel-refusal-th").value || DEFAULT_DRAFT_PARAMS.refusal_top1_threshold),
    },
    ingestion_params: {
      ...baseIp,
      embedding_model: document.getElementById("rel-embed-model").value.trim() || baseIp.embedding_model,
      chunk_target_chars: Number(document.getElementById("rel-chunk-target").value || DEFAULT_DRAFT_PARAMS.chunk_target_chars),
    },
  };
}

async function handleSaveDraft() {
  setBanner("");
  try {
    const saved = await api.updateReleaseDraft(collectDraftPayload());
    renderDraftForm(saved);
    showToast("草稿配置已保存", "success");
  } catch (err) {
    setBanner(`保存草稿失败: ${err.message}`, "error");
  }
}

async function handlePublishRelease() {
  setBanner("");
  const releaseId = document.getElementById("rel-new-id").value.trim();
  const kbRevision = Number(document.getElementById("rel-kb-revision").value || DEFAULT_DRAFT_PARAMS.kb_revision);
  const notes = document.getElementById("rel-notes").value.trim();
  try {
    const snap = await api.publishRelease({
      release_id: releaseId,
      kb_revision: kbRevision,
      notes,
      activate: true,
    });
    document.getElementById("rel-new-id").value = "";
    showToast(`已发布并激活快照 ${snap.release_id}`, "success");
    await refreshReleasesModal();
    if (_onUpdated) await _onUpdated();
  } catch (err) {
    const prefix = err.status === 409 && err.code ? `[409 ${err.code}] ` : "";
    setBanner(`${prefix}${err.message}`, "error");
    showToast(`${prefix}${err.message}`, "error");
  }
}

async function handleActivateRelease(releaseId) {
  setBanner("");
  try {
    const ptr = await api.activateRelease(releaseId);
    showToast(`已切换生效快照至 ${ptr.active_release_id}`, "success");
    await refreshReleasesModal();
    if (_onUpdated) await _onUpdated();
  } catch (err) {
    setBanner(`切换失败: ${err.message}`, "error");
    showToast(`切换失败: ${err.message}`, "error");
  }
}

export function initReleasesModal({ onUpdated } = {}) {
  _onUpdated = onUpdated || null;
  const modal = document.getElementById("releases-modal");
  if (!modal) return;
  document.getElementById("open-releases-btn")?.addEventListener("click", async () => {
    modal.classList.add("open");
    try {
      await refreshReleasesModal();
    } catch (err) {
      setBanner(`加载发布信息失败: ${err.message}`, "error");
    }
  });
  document.getElementById("rel-close-btn")?.addEventListener("click", () => modal.classList.remove("open"));
  document.getElementById("rel-save-draft-btn")?.addEventListener("click", handleSaveDraft);
  document.getElementById("rel-publish-btn")?.addEventListener("click", handlePublishRelease);
  document.getElementById("rel-history-tbody")?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-activate-release]");
    if (btn) handleActivateRelease(btn.dataset.activateRelease);
  });
}
