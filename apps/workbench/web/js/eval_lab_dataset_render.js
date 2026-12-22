/** 评测集编辑 3 栏工作台纯渲染模块。 */
import { escapeHtml } from "./api.js";

function renderOptionList(items, selected, emptyLabel) {
  const opts = items.map((v) => (
    `<option value="${escapeHtml(v)}" ${selected === v ? "selected" : ""}>${escapeHtml(v)}</option>`
  )).join("");
  return `${emptyLabel ? `<option value="">${escapeHtml(emptyLabel)}</option>` : ""}${opts}`;
}

export function renderTopBar(items, validation) {
  const total = items.length;
  const replaceCount = items.filter((it) => it.slot_status === "user_replace").length;
  const readyCount = total - replaceCount;
  const valBox = validation ? renderValidationBox(validation) : "";
  return `
    <div class="lab-topbar">
      <div class="lab-topbar-group">
        <span class="badge">总计 ${total} 条</span>
        <span class="badge badge-stale">待替换 ${replaceCount} 条</span>
        <span class="badge badge-ok">已就绪 ${readyCount} 条</span>
      </div>
      <div class="lab-topbar-group">
        <button type="button" class="btn btn-sm" data-ds-action="validate">✓ 校验全集</button>
        <button type="button" class="btn btn-sm" data-ds-action="add">+ 新增一条</button>
        <a class="btn btn-sm" href="/api/eval/datasets/export" download="eval_dataset.jsonl">⬇ 导出 JSONL</a>
      </div>
    </div>
    ${valBox}`;
}

function renderValidationBox(v) {
  const cls = v.valid ? "ok" : "err";
  const errs = (v.errors || []).slice(0, 12).map((e) => `<li class="lab-err-txt">${escapeHtml(e)}</li>`).join("");
  const warns = (v.warnings || []).slice(0, 8).map((w) => `<li class="lab-warn-txt">${escapeHtml(w)}</li>`).join("");
  return `<div class="lab-val-box ${cls}" style="margin-bottom:10px;">
    <div><b>${v.valid ? "全集校验通过" : "校验发现错误"}</b> · 共 ${v.total ?? 0} 题 (ready ${v.ready_count ?? 0}) · 文档覆盖 ${v.covered_docs ?? 0}/${v.total_docs ?? 0}</div>
    ${errs ? `<ul>${errs}</ul>` : ""}${warns ? `<ul>${warns}</ul>` : ""}
  </div>`;
}

export function renderLeftPane(filtered, allItems, filters, docList, selectedId) {
  const cats = [...new Set(allItems.map((x) => x.category).filter(Boolean))].sort();
  const roles = [...new Set(allItems.map((x) => x.role).filter(Boolean))].sort();
  const listHtml = filtered.map((it) => {
    const active = it.id === selectedId ? "active" : "";
    const statusBadge = it.slot_status === "user_replace"
      ? `<span class="badge badge-stale">待改</span>`
      : `<span class="badge badge-ok">就绪</span>`;
    return `
      <button type="button" class="ds-list-item ${active}" data-ds-select="${escapeHtml(it.id)}">
        <div class="ds-list-item-top">
          <span class="mono small">${escapeHtml(it.id)}</span>
          <span><span class="badge">${escapeHtml(it.category || "-")}</span> ${statusBadge}</span>
        </div>
        <div class="ds-list-q">${escapeHtml(it.question || "(空问题)")}</div>
      </button>`;
  }).join("");

  return `
    <div class="ds-pane">
      <div class="ds-pane-head">
        <input class="input-control" data-ds-filter="search" placeholder="搜索 ID / 问题 / 事实 / 文档..." value="${escapeHtml(filters.search)}" />
        <div class="form-row-2">
          <select class="input-control" data-ds-filter="slot_status">
            <option value="">状态: 全部</option>
            <option value="ready" ${filters.slot_status === "ready" ? "selected" : ""}>ready</option>
            <option value="user_replace" ${filters.slot_status === "user_replace" ? "selected" : ""}>user_replace</option>
          </select>
          <select class="input-control" data-ds-filter="category">${renderOptionList(cats, filters.category, "类别: 全部")}</select>
        </div>
        <div class="form-row-2">
          <select class="input-control" data-ds-filter="role">${renderOptionList(roles, filters.role, "角色: 全部")}</select>
          <select class="input-control" data-ds-filter="doc">${renderOptionList(docList, filters.doc, "文档: 全部")}</select>
        </div>
        <div class="small muted">显示 ${filtered.length} / ${allItems.length} 条</div>
      </div>
      <div class="ds-pane-scroll">${listHtml || `<div class="lab-empty">无匹配条目</div>`}</div>
    </div>`;
}

function renderTagPills(items, field, clickableDoc = false) {
  return (items || []).map((val, idx) => `
    <span class="ds-tag-pill">
      ${clickableDoc
        ? `<span style="cursor:pointer;color:var(--accent);" title="点击在右侧对照该文档" data-ds-focus-doc="${escapeHtml(val)}">${escapeHtml(val)}</span>`
        : `<span>${escapeHtml(val)}</span>`}
      <button type="button" data-ds-rm-tag="${field}" data-idx="${idx}" title="移除">×</button>
    </span>`).join("");
}

function renderMiddlePane(draft, docIndex, dirty, isNew) {
  if (!draft) {
    return `<div class="ds-pane"><div class="lab-empty">请在左侧选择一条评测题，或点击「+ 新增一条」</div></div>`;
  }
  const allDocs = docIndex?.docs || [];
  const availableDocs = allDocs.filter((d) => !(draft.expected_docs || []).includes(d));
  const selectedPathSet = new Set(draft.expected_heading_paths || []);
  const candidatePaths = [...new Set(
    (draft.expected_docs?.length ? draft.expected_docs : allDocs)
      .flatMap((d) => docIndex?.heading_paths_by_doc?.[d] || [])
  )].filter((p) => !selectedPathSet.has(p));
  const factsHtml = (draft.must_include_facts || []).map((f, idx) => `
    <div class="ds-fact-row">
      <input class="input-control" data-ds-fact="${idx}" value="${escapeHtml(f)}" />
      <button type="button" class="btn btn-sm btn-danger" data-ds-rm-fact="${idx}">删</button>
    </div>`).join("");

  return `
    <div class="ds-pane">
      <div class="ds-pane-scroll">
        <div class="form-row-2">
          <div class="form-group"><label>ID</label><input class="input-control mono" data-ds-field="id" value="${escapeHtml(draft.id)}" ${isNew ? "" : "readonly"} /></div>
          <div class="form-group"><label>槽位状态 (slot_status)</label>
            <select class="input-control" data-ds-field="slot_status">
              <option value="ready" ${draft.slot_status === "ready" ? "selected" : ""}>ready (已就绪)</option>
              <option value="user_replace" ${draft.slot_status === "user_replace" ? "selected" : ""}>user_replace (待替换)</option>
            </select>
          </div>
        </div>
        <div class="form-row-2">
          <div class="form-group"><label>提问角色 (role)</label><input class="input-control mono" data-ds-field="role" value="${escapeHtml(draft.role || "")}" /></div>
          <div class="form-group"><label>难度 (difficulty)</label>
            <select class="input-control" data-ds-field="difficulty">
              <option value="easy" ${draft.difficulty === "easy" ? "selected" : ""}>easy</option>
              <option value="medium" ${draft.difficulty === "medium" ? "selected" : ""}>medium</option>
              <option value="hard" ${draft.difficulty === "hard" ? "selected" : ""}>hard</option>
            </select>
          </div>
        </div>
        <div class="form-row-2">
          <div class="form-group"><label>评测类别 (category)</label><input class="input-control mono" data-ds-field="category" value="${escapeHtml(draft.category || "")}" /></div>
          <div class="form-group"><label>预期行为 (expected_behavior)</label>
            <select class="input-control" data-ds-field="expected_behavior">
              <option value="answer" ${draft.expected_behavior === "answer" ? "selected" : ""}>answer (正常作答)</option>
              <option value="refuse" ${draft.expected_behavior === "refuse" ? "selected" : ""}>refuse (应拒答)</option>
            </select>
          </div>
        </div>
        <div style="display:flex;gap:16px;flex-wrap:wrap;">
          <label class="checkbox-inline"><input type="checkbox" data-ds-bool="is_unanswerable" ${draft.is_unanswerable ? "checked" : ""}/> 不可回答/未定稿</label>
          <label class="checkbox-inline"><input type="checkbox" data-ds-bool="eval_retrieval" ${draft.eval_retrieval !== false ? "checked" : ""}/> eval_retrieval</label>
          <label class="checkbox-inline"><input type="checkbox" data-ds-bool="eval_llm" ${draft.eval_llm !== false ? "checked" : ""}/> eval_llm</label>
        </div>
        <div class="form-group"><label>问题 (question)</label><textarea class="input-control" rows="2" data-ds-field="question">${escapeHtml(draft.question || "")}</textarea></div>
        <div class="form-group">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:4px;">
            <label style="margin:0;">期望命中文档 (expected_docs)</label>
            <button type="button" class="btn btn-sm" data-ds-action="clear-docs">清空文档</button>
          </div>
          <div class="ds-tag-list">${renderTagPills(draft.expected_docs, "expected_docs", true) || `<span class="small muted">未选择期望文档</span>`}</div>
          <select class="input-control" data-ds-add-select="expected_docs">${renderOptionList(availableDocs, "", "+ 选择并添加期望文档...")}</select>
        </div>
        <div class="form-group">
          <label>期望命中章节路径 (expected_heading_paths)</label>
          <div class="ds-tag-list">${renderTagPills(draft.expected_heading_paths, "expected_heading_paths") || `<span class="small muted">未选择章节路径（可在右侧文档对照中一键添加）</span>`}</div>
          <select class="input-control" data-ds-add-select="expected_heading_paths">${renderOptionList(candidatePaths, "", "+ 从已选文档的章节路径中添加...")}</select>
        </div>
        <div class="form-group">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:4px;">
            <label style="margin:0;">必含关键事实 (must_include_facts)</label>
            <button type="button" class="btn btn-sm" data-ds-action="add-fact">+ 添加事实</button>
          </div>
          ${factsHtml || `<div class="small muted">暂无必含事实</div>`}
        </div>
        <div class="form-group"><label>标准参考答案 (reference_answer)</label><textarea class="input-control" rows="3" data-ds-field="reference_answer">${escapeHtml(draft.reference_answer || "")}</textarea></div>
      </div>
      <div class="ds-pane-head" style="border-top:1px solid var(--border);border-bottom:none;">
        <div class="ds-form-actions">
          <div style="display:flex;gap:6px;align-items:center;">
            <button type="button" class="btn btn-sm" data-ds-action="prev">← 上一条</button>
            <button type="button" class="btn btn-sm" data-ds-action="next">下一条 →</button>
            ${dirty ? `<span class="small" style="color:var(--warning);">● 未保存</span>` : ""}
          </div>
          <div style="display:flex;gap:6px;flex-wrap:wrap;">
            <button type="button" class="btn btn-sm" data-ds-action="test-search">🔎 试跑检索</button>
            ${isNew ? "" : `<button type="button" class="btn btn-sm btn-danger" data-ds-action="delete">删除</button>`}
            <button type="button" class="btn btn-sm" data-ds-action="save">保存修改</button>
            <button type="button" class="btn btn-sm btn-primary" data-ds-action="save-ready">✓ 保存并标为 ready</button>
          </div>
        </div>
      </div>
    </div>`;
}

function renderDocPreviewTab(state, allDocs) {
  const kw = (state.previewKeyword || "").trim().toLowerCase();
  const parents = (state.docPreview?.parents || []).filter((p) => {
    if (!kw) return true;
    const childHit = (p.children || []).some((c) => (c.content || "").toLowerCase().includes(kw));
    return p.heading_path.toLowerCase().includes(kw) || (p.content || "").toLowerCase().includes(kw) || childHit;
  });

  const cardsHtml = parents.map((p) => {
    const expanded = Boolean(state.expandedParents[p.parent_id]);
    const children = p.children || [];
    const childrenHtml = expanded ? `
      <div class="ds-child-list">
        ${children.length ? children.map((c, idx) => `
          <div class="ds-child-box">
            <div class="small muted mono" style="margin-bottom:3px;">Child #${idx + 1} (${c.char_len}字) · ${escapeHtml(c.chunk_id)}</div>
            <div>${escapeHtml(c.content)}</div>
          </div>`).join("") : `<div class="small muted">无子切片记录</div>`}
      </div>` : "";
    return `
      <div class="ds-parent-card">
        <div class="ds-parent-head">
          <div class="mono small" style="color:var(--accent);word-break:break-all;">${escapeHtml(p.heading_path)} <span class="muted">(${p.char_len}字)</span></div>
          <button type="button" class="btn btn-sm" data-ds-set-path="${escapeHtml(p.heading_path)}" data-ds-set-doc="${escapeHtml(state.previewDocId)}">+ 设为期望路径</button>
        </div>
        <div class="ds-parent-content">${escapeHtml(p.content)}</div>
        <button type="button" class="ds-child-toggle" data-ds-toggle-children="${escapeHtml(p.parent_id)}">
          ${expanded ? "▾ 收起子切片" : `▸ 展开查看子切片 (${children.length} 个)`}
        </button>
        ${childrenHtml}
      </div>`;
  }).join("");

  return `
    <div class="ds-pane-head">
      <select class="input-control" data-ds-preview-doc>${renderOptionList(allDocs, state.previewDocId, "选择文档预览章节与子块...")}</select>
      <input class="input-control" data-ds-preview-kw placeholder="在当前文档中搜索关键词..." value="${escapeHtml(state.previewKeyword)}" />
      <div class="small muted">${state.previewLoading ? "正在加载文档父子切片..." : `共 ${parents.length} 个父级章节（可展开子切片，点击右侧可直接设为期望路径）`}</div>
    </div>
    <div class="ds-pane-scroll">${cardsHtml || `<div class="lab-empty">请选择文档或更换搜索词</div>`}</div>`;
}

function renderSearchResultTab(searchRes, searching) {
  if (searching) return `<div class="lab-empty">正在检索召回中...</div>`;
  if (!searchRes) return `<div class="lab-empty">点击中间表单底部的「🔎 试跑检索」，查看当前问题的召回结果。</div>`;
  const hits = searchRes.hits || [];
  const rows = hits.map((h, idx) => `
    <div class="ds-parent-card">
      <div class="ds-parent-head">
        <div class="small mono">#${idx + 1} · score=${Number(h.score || 0).toFixed(4)} · ${escapeHtml(h.doc_id)}</div>
        <button type="button" class="btn btn-sm" data-ds-set-path="${escapeHtml(h.heading_path)}" data-ds-set-doc="${escapeHtml(h.doc_id)}">+ 设为期望路径</button>
      </div>
      <div class="small mono" style="color:var(--accent);">${escapeHtml(h.heading_path)}</div>
      <div class="ds-parent-content">${escapeHtml(h.text)}</div>
    </div>`).join("");
  return `
    <div class="ds-pane-head">
      <div class="small muted mono">耗时 ${searchRes.elapsed_ms ?? 0}ms · rev #${searchRes.revision ?? 0} · expand=${escapeHtml(searchRes.expand_mode || "auto")} · 命中 ${hits.length} 条</div>
    </div>
    <div class="ds-pane-scroll">${rows || `<div class="lab-empty">未命中任何片段</div>`}</div>`;
}

function renderRightPane(state) {
  const allDocs = state.docIndex?.docs || [];
  return `
    <div class="ds-pane">
      <div class="ds-pane-head" style="flex-direction:row;gap:8px;padding:8px 12px;">
        <button type="button" class="btn btn-sm ${state.rightTab === "docs" ? "btn-primary" : ""}" data-ds-right-tab="docs">📄 文档章节与子块对照</button>
        <button type="button" class="btn btn-sm ${state.rightTab === "search" ? "btn-primary" : ""}" data-ds-right-tab="search">🔎 检索试跑结果</button>
      </div>
      ${state.rightTab === "docs" ? renderDocPreviewTab(state, allDocs) : renderSearchResultTab(state.searchResult, state.searching)}
    </div>`;
}

export function renderDatasetWorkbench(state, filtered) {
  const allDocs = state.docIndex?.docs || [];
  return `
    ${renderTopBar(state.items, state.validation)}
    <div class="ds-workbench-grid">
      ${renderLeftPane(filtered, state.items, state.filters, allDocs, state.selectedId)}
      ${renderMiddlePane(state.draft, state.docIndex, state.dirty, state.isNew)}
      ${renderRightPane(state)}
    </div>`;
}
