/** 评测集编辑 3 栏工作台状态管理与交互控制器。 */
import { showToast } from "./api.js";
import { labApi } from "./eval_lab_api.js";
import { renderDatasetWorkbench } from "./eval_lab_dataset_render.js";

const state = {
  root: null,
  items: [],
  filters: { search: "", category: "", slot_status: "", role: "", doc: "" },
  selectedId: "",
  draft: null,
  isNew: false,
  dirty: false,
  validation: null,
  docIndex: { docs: [], heading_paths_by_doc: {} },
  previewDocId: "",
  previewKeyword: "",
  docPreview: null,
  previewLoading: false,
  expandedParents: {},
  rightTab: "docs",
  searchResult: null,
  searching: false,
  onCountChanged: null,
};

function cloneItem(it) {
  return {
    ...it,
    expected_docs: [...(it.expected_docs || [])],
    expected_heading_paths: [...(it.expected_heading_paths || [])],
    must_include_facts: [...(it.must_include_facts || [])],
  };
}

function getFilteredItems() {
  const { search, category, slot_status, role, doc } = state.filters;
  const q = (search || "").trim().toLowerCase();
  return state.items.filter((it) => {
    if (category && it.category !== category) return false;
    if (slot_status && it.slot_status !== slot_status) return false;
    if (role && it.role !== role) return false;
    if (doc && !(it.expected_docs || []).includes(doc)) return false;
    if (!q) return true;
    const hay = [it.id, it.question, it.reference_answer, ...(it.expected_docs || []), ...(it.must_include_facts || [])]
      .join(" ")
      .toLowerCase();
    return hay.includes(q);
  });
}

function render() {
  if (!state.root) return;
  const filtered = getFilteredItems();
  state.root.innerHTML = renderDatasetWorkbench(state, filtered);
}

async function loadDocPreview(docId) {
  if (!docId) {
    state.previewDocId = "";
    state.docPreview = null;
    return render();
  }
  state.previewDocId = docId;
  state.previewLoading = true;
  state.expandedParents = {};
  render();
  try {
    state.docPreview = await labApi.getDocPreview(docId);
  } catch (err) {
    state.docPreview = null;
    showToast(`加载文档切片失败: ${err.message}`, "error");
  } finally {
    state.previewLoading = false;
    render();
  }
}

function selectItemById(id) {
  const found = state.items.find((it) => it.id === id);
  if (!found) return;
  state.selectedId = found.id;
  state.draft = cloneItem(found);
  state.isNew = false;
  state.dirty = false;
  state.searchResult = null;
  const targetDoc = found.expected_docs?.[0] || state.previewDocId || state.docIndex.docs?.[0] || "";
  if (targetDoc && targetDoc !== state.previewDocId) {
    loadDocPreview(targetDoc);
  } else {
    render();
  }
}

function startNewItem() {
  const nextNum = state.items.length + 1;
  state.selectedId = "";
  state.isNew = true;
  state.dirty = true;
  state.draft = {
    id: `eval_${String(nextNum).padStart(3, "0")}`,
    slot_status: "ready",
    role: "designer",
    category: "spec_exact",
    difficulty: "medium",
    question: "",
    expected_behavior: "answer",
    expected_docs: state.previewDocId ? [state.previewDocId] : [],
    expected_heading_paths: [],
    must_include_facts: [],
    reference_answer: "",
    eval_retrieval: true,
    eval_llm: true,
    is_unanswerable: false,
  };
  render();
}

async function saveDraft(markReady = false) {
  const d = state.draft;
  if (!d) return;
  if (!String(d.id || "").trim() || !String(d.question || "").trim()) {
    return showToast("ID 和问题不能为空", "error");
  }
  const payload = cloneItem(d);
  payload.id = payload.id.trim();
  payload.question = payload.question.trim();
  payload.must_include_facts = payload.must_include_facts.map((s) => s.trim()).filter(Boolean);
  if (markReady) payload.slot_status = "ready";

  try {
    const saved = state.isNew
      ? await labApi.createDatasetItem(payload)
      : await labApi.updateDatasetItem(payload.id, payload);
    state.isNew = false;
    state.dirty = false;
    state.selectedId = saved.id;
    state.draft = cloneItem(saved);
    await refreshDatasets({ keepSelection: true });
    showToast(markReady ? "已保存并标为 ready" : "已保存修改", "success");
  } catch (err) {
    showToast(`保存失败: ${err.message}`, "error");
  }
}

async function deleteSelected() {
  if (!state.draft || state.isNew) return;
  const id = state.draft.id;
  if (!window.confirm(`确认删除评测题 ${id}？`)) return;
  try {
    await labApi.deleteDatasetItem(id);
    showToast(`已删除 ${id}`, "info");
    state.selectedId = "";
    state.draft = null;
    await refreshDatasets({ keepSelection: false });
  } catch (err) {
    showToast(`删除失败: ${err.message}`, "error");
  }
}

async function runSingleSearch() {
  const q = String(state.draft?.question || "").trim();
  if (!q) return showToast("请先填写问题再试跑检索", "error");
  state.rightTab = "search";
  state.searching = true;
  render();
  try {
    state.searchResult = await labApi.searchPreview({ query: q, index_namespace: "prod", top_k: 6 });
  } catch (err) {
    state.searchResult = null;
    showToast(`试跑检索失败: ${err.message}`, "error");
  } finally {
    state.searching = false;
    render();
  }
}

async function runValidate() {
  try {
    state.validation = await labApi.validateDatasets("prod");
    render();
    showToast(state.validation.valid ? "全集校验通过" : "发现校验错误，请查看详情", state.validation.valid ? "success" : "error");
  } catch (err) {
    showToast(`校验失败: ${err.message}`, "error");
  }
}

function stepItem(delta) {
  const list = getFilteredItems();
  if (!list.length) return;
  const idx = list.findIndex((it) => it.id === state.selectedId);
  const nextIdx = Math.max(0, Math.min(list.length - 1, (idx < 0 ? 0 : idx) + delta));
  selectItemById(list[nextIdx].id);
}

function addExpectedPath(docId, headingPath) {
  if (!state.draft) return;
  if (docId && !state.draft.expected_docs.includes(docId)) {
    state.draft.expected_docs.push(docId);
  }
  if (headingPath && !state.draft.expected_heading_paths.includes(headingPath)) {
    state.draft.expected_heading_paths.push(headingPath);
  }
  state.dirty = true;
  render();
  showToast("已添加到期望路径", "info");
}

async function refreshDatasets({ keepSelection = true } = {}) {
  try {
    const res = await labApi.listDatasets({});
    state.items = res.items || [];
    if (typeof state.onCountChanged === "function") state.onCountChanged(state.items.length);
    if (keepSelection && state.selectedId && state.items.some((x) => x.id === state.selectedId)) {
      selectItemById(state.selectedId);
    } else if (state.items.length) {
      selectItemById(state.items[0].id);
    } else {
      state.draft = null;
      render();
    }
  } catch (err) {
    showToast(`加载评测集失败: ${err.message}`, "error");
  }
}

function handleClick(e) {
  const t = e.target;
  const selBtn = t.closest("[data-ds-select]");
  if (selBtn) return selectItemById(selBtn.dataset.dsSelect);
  const rightTabBtn = t.closest("[data-ds-right-tab]");
  if (rightTabBtn) {
    state.rightTab = rightTabBtn.dataset.dsRightTab;
    return render();
  }
  const toggleBtn = t.closest("[data-ds-toggle-children]");
  if (toggleBtn) {
    const pid = toggleBtn.dataset.dsToggleChildren;
    state.expandedParents[pid] = !state.expandedParents[pid];
    return render();
  }
  const setPathBtn = t.closest("[data-ds-set-path]");
  if (setPathBtn) return addExpectedPath(setPathBtn.dataset.dsSetDoc, setPathBtn.dataset.dsSetPath);
  const focusDocBtn = t.closest("[data-ds-focus-doc]");
  if (focusDocBtn) {
    state.rightTab = "docs";
    return loadDocPreview(focusDocBtn.dataset.dsFocusDoc);
  }
  const rmTagBtn = t.closest("[data-ds-rm-tag]");
  if (rmTagBtn && state.draft) {
    state.draft[rmTagBtn.dataset.dsRmTag].splice(Number(rmTagBtn.dataset.idx), 1);
    state.dirty = true;
    return render();
  }
  const rmFactBtn = t.closest("[data-ds-rm-fact]");
  if (rmFactBtn && state.draft) {
    state.draft.must_include_facts.splice(Number(rmFactBtn.dataset.dsRmFact), 1);
    state.dirty = true;
    return render();
  }
  const action = t.closest("[data-ds-action]")?.dataset.dsAction;
  if (action === "validate") return runValidate();
  if (action === "add") return startNewItem();
  if (action === "clear-docs" && state.draft) { state.draft.expected_docs = []; state.dirty = true; return render(); }
  if (action === "add-fact" && state.draft) { state.draft.must_include_facts.push(""); state.dirty = true; return render(); }
  if (action === "prev") return stepItem(-1);
  if (action === "next") return stepItem(1);
  if (action === "test-search") return runSingleSearch();
  if (action === "delete") return deleteSelected();
  if (action === "save") return saveDraft(false);
  if (action === "save-ready") return saveDraft(true);
}

function handleInput(e) {
  const t = e.target;
  if (t.dataset.dsFilter === "search") { state.filters.search = t.value; return render(); }
  if (t.dataset.dsPreviewKw !== undefined) { state.previewKeyword = t.value; return render(); }
  if (!state.draft) return;
  if (t.dataset.dsField) { state.draft[t.dataset.dsField] = t.value; state.dirty = true; }
  else if (t.dataset.dsFact !== undefined) { state.draft.must_include_facts[Number(t.dataset.dsFact)] = t.value; state.dirty = true; }
}

function handleChange(e) {
  const t = e.target;
  if (t.dataset.dsFilter && t.dataset.dsFilter !== "search") {
    state.filters[t.dataset.dsFilter] = t.value;
    return render();
  }
  if (t.dataset.dsPreviewDoc !== undefined) return loadDocPreview(t.value);
  if (!state.draft) return;
  if (t.dataset.dsBool) { state.draft[t.dataset.dsBool] = Boolean(t.checked); state.dirty = true; }
  else if (t.dataset.dsField) { state.draft[t.dataset.dsField] = t.value; state.dirty = true; }
  else if (t.dataset.dsAddSelect) {
    const field = t.dataset.dsAddSelect;
    const val = t.value;
    if (val && !state.draft[field].includes(val)) {
      state.draft[field].push(val);
      state.dirty = true;
      if (field === "expected_docs") {
        state.rightTab = "docs";
        return loadDocPreview(val);
      }
      render();
    }
  }
}

async function ensureDocIndexLoaded() {
  try {
    state.docIndex = await labApi.getDocIndex("prod");
  } catch (err) {
    showToast(`加载文档索引失败: ${err.message}`, "error");
  }
}

export async function initDatasetLab(root, { onCountChanged } = {}) {
  state.root = root;
  state.onCountChanged = onCountChanged || null;
  if (!root) return;
  root.addEventListener("click", handleClick);
  root.addEventListener("input", handleInput);
  root.addEventListener("change", handleChange);
  await ensureDocIndexLoaded();
  await refreshDatasets({ keepSelection: false });
}

export async function loadDatasetLab() {
  await ensureDocIndexLoaded();
  await refreshDatasets({ keepSelection: true });
  const targetDoc = state.previewDocId || state.draft?.expected_docs?.[0] || state.docIndex.docs?.[0] || "";
  if (targetDoc && !state.docPreview) {
    await loadDocPreview(targetDoc);
  }
}
