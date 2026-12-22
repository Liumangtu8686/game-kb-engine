/**
 * 文档清洗与切块审核工作台状态管理与交互控制器。
 */
import { api, showToast } from "./api.js";
import {
  renderChildEditModal,
  renderDraftQueuePills,
  renderLeftPane,
  renderOpsPanel,
  renderRightPane,
  renderStepperBar,
} from "./ingestion_render.js";

const POLL_MS = 2500;
const TRANSITION_STATUSES = new Set(["uploaded", "script_cleaned", "agent_reviewed", "approved"]);

const state = {
  subTab: "review",
  drafts: [],
  activeDraft: null,
  markdownText: "",
  imagePatches: [],
  docMeta: { system_module: "", version: "", status: "active" },
  chunkTree: null,
  annotationsMap: {},
  selectedHeading: "",
  rawEditorOpen: false,
  editingChild: null,
  onlineDocs: [],
  runs: [],
  docsKeyword: "",
  pollTimer: null,
  onKbUpdated: null,
};

function stopPolling() {
  if (state.pollTimer) {
    window.clearTimeout(state.pollTimer);
    state.pollTimer = null;
  }
}

function schedulePollIfNeeded() {
  stopPolling();
  const status = state.activeDraft?.status;
  if (!status || !TRANSITION_STATUSES.has(status)) return;
  state.pollTimer = window.setTimeout(async () => {
    await refreshDraftsAndDetail(state.activeDraft.draft_id, { quiet: true });
    if (state.activeDraft?.status === "indexed" && typeof state.onKbUpdated === "function") {
      state.onKbUpdated();
    }
  }, POLL_MS);
}

function buildAnnotationsPayload() {
  const parents = state.chunkTree?.parents || [];
  const items = [];
  for (const parent of parents) {
    const ann = state.annotationsMap[parent.heading_path];
    if (!ann) continue;
    items.push({
      heading_path: parent.heading_path,
      content_hash: parent.content_hash,
      aliases: ann.aliases || [],
      linked_db_tables: ann.linked_db_tables || [],
      is_ignored: Boolean(ann.is_ignored),
      custom_notes: ann.custom_notes || "",
    });
  }
  return items;
}

function syncAnnotationsFromTree(tree) {
  for (const p of tree?.parents || []) {
    if (!state.annotationsMap[p.heading_path]) {
      const a = p.annotation || {};
      state.annotationsMap[p.heading_path] = {
        aliases: [...(a.aliases || [])],
        linked_db_tables: [...(a.linked_db_tables || [])],
        is_ignored: Boolean(p.is_ignored || a.is_ignored),
        custom_notes: a.custom_notes || "",
      };
    }
  }
}

function applyDetailToState(detail) {
  state.activeDraft = detail;
  state.markdownText = detail.markdown_content || "";
  state.imagePatches = (detail.image_patches || []).map((p) => ({ ...p }));
  const fm = detail.frontmatter || detail.doc_metadata || {};
  state.docMeta = {
    system_module: fm.system_module || "",
    version: fm.version || "",
    status: fm.status || "active",
  };
  state.chunkTree = detail.chunk_tree || null;
  state.annotationsMap = {};
  syncAnnotationsFromTree(state.chunkTree);
  state.selectedHeading = state.chunkTree?.parents?.[1]?.heading_path
    || state.chunkTree?.parents?.[0]?.heading_path
    || "";
}

async function refreshDraftsAndDetail(targetDraftId = "", { quiet = false } = {}) {
  try {
    const res = await api.fetchIngestionDrafts();
    state.drafts = res.items || [];
    const pickId = targetDraftId || state.activeDraft?.draft_id || state.drafts[0]?.draft_id || "";
    if (pickId) {
      const detail = await api.fetchIngestionDraftDetail(pickId);
      applyDetailToState(detail);
    } else {
      state.activeDraft = null;
      state.chunkTree = null;
    }
    renderWorkbench();
    schedulePollIfNeeded();
  } catch (err) {
    if (!quiet) showToast(`加载草稿队列失败: ${err.message}`, "error");
  }
}

async function refreshOpsData() {
  try {
    const [docsRes, runsRes] = await Promise.all([
      api.fetchOnlineDocs(state.docsKeyword),
      api.fetchIngestionRuns(30),
    ]);
    state.onlineDocs = docsRes.items || [];
    state.runs = runsRes.items || [];
    renderWorkbench();
  } catch (err) {
    showToast(`加载线上文档状态失败: ${err.message}`, "error");
  }
}

export async function loadIngestionWorkbench() {
  if (state.subTab === "review") {
    await refreshDraftsAndDetail(state.activeDraft?.draft_id || "");
  } else {
    await refreshOpsData();
  }
}

async function handleUploadFiles(files) {
  const file = files?.[0];
  if (!file) return;
  try {
    const res = await api.uploadIngestionDraft(file);
    showToast(`已上传至暂存区: ${res.draft.source_filename}`, "success");
    state.subTab = "review";
    await refreshDraftsAndDetail(res.draft.draft_id);
  } catch (err) {
    showToast(`上传失败: ${err.message}`, "error");
  }
}

async function runPreviewChunks(directivesByHeading = {}, { updateMarkdown = false } = {}) {
  if (!state.activeDraft) return;
  try {
    const tree = await api.previewIngestionChunks(state.activeDraft.draft_id, {
      markdown_content: state.markdownText,
      image_patches: state.imagePatches,
      doc_metadata: state.docMeta,
      annotations: buildAnnotationsPayload(),
      directives_by_heading: directivesByHeading,
    });
    if (updateMarkdown && tree.effective_markdown) {
      state.markdownText = tree.effective_markdown;
    }
    state.chunkTree = tree;
    syncAnnotationsFromTree(tree);
    renderWorkbench();
    showToast("已完成实时内存切块预览", "info");
  } catch (err) {
    showToast(`重切预览失败: ${err.message}`, "error");
  }
}

async function handleApproveDraft() {
  if (!state.activeDraft) return;
  try {
    const detail = await api.approveIngestionDraft(state.activeDraft.draft_id, {
      markdown_content: state.markdownText,
      image_patches: state.imagePatches,
      system_module: state.docMeta.system_module,
      version: state.docMeta.version,
      doc_status: state.docMeta.status,
      doc_metadata: state.docMeta,
      annotations: buildAnnotationsPayload(),
    });
    applyDetailToState(detail);
    renderWorkbench();
    schedulePollIfNeeded();
    showToast("已批准入库！Worker 将写入 pgvector 并零重启重载检索", "success");
  } catch (err) {
    showToast(`批准失败: ${err.message}`, "error");
  }
}

async function handleRejectDraft() {
  if (!state.activeDraft) return;
  const reason = window.prompt("请输入驳回原因（可选）：", "") ?? "";
  try {
    await api.rejectIngestionDraft(state.activeDraft.draft_id, reason);
    showToast("已驳回草稿并清理暂存目录", "info");
    await refreshDraftsAndDetail("");
  } catch (err) {
    showToast(`驳回失败: ${err.message}`, "error");
  }
}

function renderWorkbench() {
  const root = document.getElementById("ingestion-workbench-root");
  if (!root) return;
  const reviewBody = state.activeDraft
    ? `
      ${renderStepperBar(state.activeDraft)}
      <div class="ing-split-grid">
        ${renderLeftPane(state.activeDraft, state)}
        ${renderRightPane(state.chunkTree, state.annotationsMap, state.selectedHeading)}
      </div>`
    : `<div class="panel-card muted">请上传 .docx / .md / .zip 文档开始清洗与切块审核。</div>`;

  root.innerHTML = `
    <div class="ing-toolbar">
      <div class="ing-subtabs">
        <button type="button" class="ing-subtab ${state.subTab === "review" ? "active" : ""}" data-ing-subtab="review">📄 待审核草稿与切块工作台</button>
        <button type="button" class="ing-subtab ${state.subTab === "ops" ? "active" : ""}" data-ing-subtab="ops">📚 线上文档与同步记录</button>
      </div>
      <div style="display:flex;gap:8px;align-items:center;">
        <button id="ing-refresh-queue-btn" type="button" class="btn btn-sm">刷新队列</button>
      </div>
    </div>
    <div id="ing-upload-dropzone" class="ing-upload-bar">
      <input id="ing-file-input" type="file" accept=".docx,.md,.zip" class="hidden" />
      <button id="ing-upload-btn" type="button" class="btn btn-primary btn-sm">+ 上传策划文档 (.docx / .md / .zip)</button>
      <div class="ing-queue-strip">${renderDraftQueuePills(state.drafts, state.activeDraft?.draft_id)}</div>
    </div>
    ${state.subTab === "review" ? reviewBody : renderOpsPanel(state.onlineDocs, state.runs, state.docsKeyword)}
    ${renderChildEditModal(state.editingChild)}`;
}

function handleChipAction(target) {
  const addBtn = target.closest("[data-add-chip]");
  if (addBtn) {
    const heading = addBtn.dataset.heading;
    const field = addBtn.dataset.addChip;
    const promptLabel = field === "aliases" ? "输入口语别名：" : "输入关联 MySQL 表名：";
    const val = (window.prompt(promptLabel, "") || "").trim();
    if (!val) return true;
    const ann = state.annotationsMap[heading] || { aliases: [], linked_db_tables: [], is_ignored: false, custom_notes: "" };
    if (!ann[field].includes(val)) ann[field].push(val);
    state.annotationsMap[heading] = ann;
    state.selectedHeading = heading;
    renderWorkbench();
    return true;
  }
  const delBtn = target.closest("[data-del-chip]");
  if (delBtn) {
    const heading = delBtn.dataset.heading;
    const field = delBtn.dataset.delChip;
    const idx = Number(delBtn.dataset.idx);
    const ann = state.annotationsMap[heading];
    if (ann && Array.isArray(ann[field])) ann[field].splice(idx, 1);
    renderWorkbench();
    return true;
  }
  return false;
}

async function handleOpsClick(target) {
  if (target.id === "ing-docs-refresh-btn") {
    await refreshOpsData();
    return true;
  }
  if (target.id === "ing-trigger-scan-btn") {
    try {
      const res = await api.triggerIngestionScan();
      showToast(res.message || "已触发目录巡检", "success");
    } catch (err) {
      showToast(`触发失败: ${err.message}`, "error");
    }
    return true;
  }
  const delDocBtn = target.closest("[data-del-online-doc]");
  if (delDocBtn && window.confirm(`确认归档并下线删除文档 ${delDocBtn.dataset.delOnlineDoc}？`)) {
    try {
      const res = await api.deleteOnlineDoc(delDocBtn.dataset.delOnlineDoc);
      showToast(res.message || "已入队删除", "success");
      await refreshOpsData();
    } catch (err) {
      showToast(`下线删除失败: ${err.message}`, "error");
    }
    return true;
  }
  return false;
}

async function handleRootClick(e) {
  const target = e.target;
  const subBtn = target.closest("[data-ing-subtab]");
  if (subBtn) {
    state.subTab = subBtn.dataset.ingSubtab;
    return loadIngestionWorkbench();
  }
  if (target.id === "ing-upload-btn") {
    document.getElementById("ing-file-input")?.click();
    return;
  }
  if (target.id === "ing-refresh-queue-btn") return loadIngestionWorkbench();
  const selectPill = target.closest("[data-select-draft]");
  if (selectPill) return refreshDraftsAndDetail(selectPill.dataset.selectDraft);
  if (target.id === "ing-toggle-raw-btn") {
    state.rawEditorOpen = !state.rawEditorOpen;
    return renderWorkbench();
  }
  if (target.id === "ing-preview-btn") return runPreviewChunks();
  if (target.id === "ing-approve-btn") return handleApproveDraft();
  if (target.id === "ing-reject-btn") return handleRejectDraft();
  if (handleChipAction(target)) return;

  const mergeBtn = target.closest("[data-merge-prev]");
  if (mergeBtn) {
    const prevIdx = Number(mergeBtn.dataset.mergePrev) - 1;
    const prevHeading = state.chunkTree?.parents?.[prevIdx]?.heading_path;
    if (prevHeading) return runPreviewChunks({ [prevHeading]: ["merge-next"] }, { updateMarkdown: true });
  }
  const splitBtn = target.closest("[data-split-parent]");
  if (splitBtn) return runPreviewChunks({ [splitBtn.dataset.splitParent]: ["split"] }, { updateMarkdown: true });
  const openChildBtn = target.closest("[data-open-child]");
  if (openChildBtn) return openChildModal(openChildBtn.dataset.openChild, openChildBtn.dataset.parentHeading);
  if (target.id === "ing-child-modal-close" || target.id === "ing-child-modal-cancel" || target.id === "ing-child-modal-backdrop") {
    state.editingChild = null;
    return renderWorkbench();
  }
  if (target.id === "ing-child-modal-save") return saveChildEdit();
  await handleOpsClick(target);
}

function openChildModal(childId, parentHeading) {
  const parents = state.chunkTree?.parents || [];
  for (let pIdx = 0; pIdx < parents.length; pIdx += 1) {
    const p = parents[pIdx];
    if (parentHeading && p.heading_path !== parentHeading) continue;
    const cIdx = (p.children || []).findIndex((c) => c.child_id === childId);
    if (cIdx >= 0) {
      const ch = p.children[cIdx];
      state.editingChild = {
        child_id: ch.child_id,
        heading_path: ch.heading_path,
        label: `Child #${pIdx + 1}-${cIdx + 1}`,
        originalContent: ch.content || "",
        draftContent: ch.content || "",
      };
      return renderWorkbench();
    }
  }
  showToast("未找到对应的子切片内容", "error");
}

function replaceChildInMarkdown(markdown, original, updated) {
  if (!original) return null;
  const idx = markdown.indexOf(original);
  if (idx >= 0) {
    return markdown.slice(0, idx) + updated + markdown.slice(idx + original.length);
  }
  const normMd = markdown.replace(/\r\n/g, "\n");
  const normOrig = original.replace(/\r\n/g, "\n");
  const normIdx = normMd.indexOf(normOrig);
  if (normIdx >= 0) {
    return normMd.slice(0, normIdx) + updated + normMd.slice(normIdx + normOrig.length);
  }
  return null;
}

async function saveChildEdit() {
  const ed = state.editingChild;
  if (!ed) return;
  if (ed.draftContent === ed.originalContent) {
    state.editingChild = null;
    return renderWorkbench();
  }
  const nextMd = replaceChildInMarkdown(state.markdownText, ed.originalContent, ed.draftContent);
  if (nextMd === null) {
    showToast("未能在左侧 Markdown 原文中精确定位该子切片，请直接在左侧编辑原文", "error");
    return;
  }
  state.markdownText = nextMd;
  state.editingChild = null;
  await runPreviewChunks();
}

function handleRootInput(e) {
  const t = e.target;
  if (t.id === "ing-raw-md-editor") state.markdownText = t.value;
  else if (t.id === "ing-child-edit-textarea" && state.editingChild) {
    state.editingChild.draftContent = t.value;
    const cnt = document.getElementById("ing-child-char-count");
    if (cnt) cnt.textContent = String(t.value.length);
  } else if (t.id === "ing-meta-module") state.docMeta.system_module = t.value;
  else if (t.id === "ing-meta-version") state.docMeta.version = t.value;
  else if (t.id === "ing-meta-status") state.docMeta.status = t.value;
  else if (t.id === "ing-docs-search") state.docsKeyword = t.value;
  else if (t.dataset.patchAlt !== undefined) {
    const idx = Number(t.dataset.patchAlt);
    if (state.imagePatches[idx]) state.imagePatches[idx].alt = t.value;
  } else if (t.dataset.patchCaption !== undefined) {
    const idx = Number(t.dataset.patchCaption);
    if (state.imagePatches[idx]) {
      state.imagePatches[idx].caption = t.value;
      state.imagePatches[idx].uncaptioned = !t.value.trim();
    }
  }
}

function handleRootChange(e) {
  const t = e.target;
  if (t.id === "ing-file-input") {
    handleUploadFiles(t.files);
    return;
  }
  if (t.dataset.toggleIgnore !== undefined) {
    const heading = t.dataset.toggleIgnore;
    const ann = state.annotationsMap[heading] || { aliases: [], linked_db_tables: [], is_ignored: false, custom_notes: "" };
    ann.is_ignored = Boolean(t.checked);
    state.annotationsMap[heading] = ann;
    runPreviewChunks({ [heading]: ann.is_ignored ? ["ignore"] : [] }, { updateMarkdown: true });
  }
}

export function initIngestionView({ onKbUpdated } = {}) {
  state.onKbUpdated = onKbUpdated || null;
  const root = document.getElementById("ingestion-workbench-root");
  if (!root) return;
  root.addEventListener("click", handleRootClick);
  root.addEventListener("input", handleRootInput);
  root.addEventListener("change", handleRootChange);
  root.addEventListener("dragover", (e) => {
    const zone = e.target.closest("#ing-upload-dropzone");
    if (zone) { e.preventDefault(); zone.classList.add("dragover"); }
  });
  root.addEventListener("dragleave", (e) => {
    const zone = e.target.closest("#ing-upload-dropzone");
    if (zone) zone.classList.remove("dragover");
  });
  root.addEventListener("drop", (e) => {
    const zone = e.target.closest("#ing-upload-dropzone");
    if (!zone) return;
    e.preventDefault();
    zone.classList.remove("dragover");
    handleUploadFiles(e.dataTransfer?.files);
  });
  renderWorkbench();
}
