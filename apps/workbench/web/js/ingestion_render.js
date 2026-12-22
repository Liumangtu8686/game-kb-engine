/**
 * 文档清洗与切块审核工作台纯渲染函数（与状态控制分离）。
 */
import { escapeHtml } from "./api.js";

const PIPELINE_STEPS = [
  { key: "uploaded", label: "上传" },
  { key: "script_cleaned", label: "清洗与QA" },
  { key: "agent_reviewed", label: "Agent补图注" },
  { key: "pending_review", label: "切块审核" },
  { key: "indexed", label: "pgvector入库" },
];

const STATUS_BADGE_MAP = {
  uploaded: { label: "已上传", cls: "badge-pending" },
  script_cleaned: { label: "已清洗", cls: "badge-pending" },
  agent_reviewed: { label: "Agent已审", cls: "badge-pending" },
  pending_review: { label: "待人工审核", cls: "badge-stale" },
  approved: { label: "入库队列中", cls: "badge-golden" },
  indexed: { label: "已入库生效", cls: "badge-active" },
  rejected: { label: "已驳回", cls: "badge-refusal" },
  pending_delete: { label: "待下线删除", cls: "badge-refusal" },
};

export function renderStatusBadge(status) {
  const info = STATUS_BADGE_MAP[status] || { label: status || "unknown", cls: "" };
  return `<span class="badge ${info.cls}">${escapeHtml(info.label)}</span>`;
}

export function renderStepperBar(draft) {
  if (!draft) return "";
  const idxMap = { uploaded: 0, script_cleaned: 1, agent_reviewed: 2, pending_review: 3, approved: 4, indexed: 5 };
  const activeIdx = idxMap[draft.status] ?? 0;
  const stepsHtml = PIPELINE_STEPS.map((step, idx) => {
    const stateCls = idx < activeIdx ? "done" : (idx === activeIdx ? "current" : "");
    const arrow = idx < PIPELINE_STEPS.length - 1 ? `<span class="ing-step-arrow">→</span>` : "";
    return `<span class="ing-step ${stateCls}"><span class="ing-step-dot"></span><span>${escapeHtml(step.label)}</span></span>${arrow}`;
  }).join("");

  const canAct = !["rejected", "pending_delete", "indexed"].includes(draft.status);
  return `
    <div class="ing-stepper-card">
      <div class="ing-doc-title-group">
        <span class="mono">📄 ${escapeHtml(draft.source_filename || draft.doc_id)}</span>
        ${renderStatusBadge(draft.status)}
      </div>
      <div class="ing-stepper">${stepsHtml}</div>
      <div style="display:flex;gap:8px;flex-wrap:wrap;">
        <button id="ing-preview-btn" type="button" class="btn btn-sm" ${canAct ? "" : "disabled"}>🔄 实时重切预览</button>
        <button id="ing-approve-btn" type="button" class="btn btn-sm btn-success" ${canAct ? "" : "disabled"}>✓ 确认并入库 (零重启生效)</button>
        <button id="ing-reject-btn" type="button" class="btn btn-sm btn-danger" ${canAct ? "" : "disabled"}>驳回</button>
      </div>
    </div>`;
}

export function renderDraftQueuePills(drafts, activeDraftId) {
  if (!drafts || drafts.length === 0) {
    return `<span class="small muted">暂无草稿，请拖拽或点击上传 .docx / .md / .zip</span>`;
  }
  return drafts.slice(0, 12).map((d) => {
    const activeCls = d.draft_id === activeDraftId ? "active" : "";
    return `
      <button type="button" class="ing-draft-pill ${activeCls}" data-select-draft="${escapeHtml(d.draft_id)}">
        <span>${escapeHtml(d.source_filename || d.doc_id)}</span>
        ${renderStatusBadge(d.status)}
      </button>`;
  }).join("");
}

function stripFrontmatter(mdText) {
  const lines = (mdText || "").replace(/\r\n/g, "\n").split("\n");
  if (lines[0]?.trim() !== "---") return mdText || "";
  for (let i = 1; i < lines.length; i += 1) {
    if (lines[i].trim() === "---" || lines[i].trim() === "...") {
      return lines.slice(i + 1).join("\n");
    }
  }
  return mdText || "";
}

function resolveDraftAssetUrl(draftId, rawUrl) {
  const url = (rawUrl || "").trim();
  if (!url) return "";
  if (/^(https?:\/\/|\/|data:image\/)/i.test(url)) return url;
  const cleanRel = url.replace(/^\.?\//, "");
  return `/api/ingestion/drafts/${encodeURIComponent(draftId)}/assets/${cleanRel.split("/").map(encodeURIComponent).join("/")}`;
}

export function renderMarkdownBodyHtml(draftId, markdownContent) {
  const body = stripFrontmatter(markdownContent);
  if (!body.trim()) return `<div class="muted small">暂存目录尚无 Markdown 内容（若为 .docx 请等待清洗完成）</div>`;
  const lines = body.split("\n");
  const out = [];
  let inFence = false;
  let fenceBuf = [];

  for (const line of lines) {
    if (line.trim().startsWith("```")) {
      if (inFence) {
        out.push(`<pre>${escapeHtml(fenceBuf.join("\n"))}</pre>`);
        fenceBuf = [];
        inFence = false;
      } else {
        inFence = true;
      }
      continue;
    }
    if (inFence) {
      fenceBuf.push(line);
      continue;
    }
    const imgMatch = line.match(/!\[([^\]]*)\]\(([^)\s]+)\)/);
    if (imgMatch) {
      const src = resolveDraftAssetUrl(draftId, imgMatch[2]);
      out.push(`<figure class="ing-md-figure"><img src="${escapeHtml(src)}" alt="${escapeHtml(imgMatch[1])}" loading="lazy" /></figure>`);
      continue;
    }
    if (line.startsWith("### ")) out.push(`<h3>${escapeHtml(line.slice(4))}</h3>`);
    else if (line.startsWith("## ")) out.push(`<h2>${escapeHtml(line.slice(3))}</h2>`);
    else if (line.startsWith("# ")) out.push(`<h1>${escapeHtml(line.slice(2))}</h1>`);
    else if (line.trim().startsWith("<!-- chunk:")) out.push(`<div class="badge small">${escapeHtml(line.trim())}</div>`);
    else if (line.trim()) out.push(`<p>${escapeHtml(line)}</p>`);
  }
  return out.join("");
}

function renderImagePatchesHtml(draftId, patches) {
  if (!patches || patches.length === 0) return "";
  return patches.map((patch, idx) => {
    const imgSrc = patch.asset_url || resolveDraftAssetUrl(draftId, patch.image);
    const badge = patch.uncaptioned
      ? `<span class="badge badge-stale">待看图补充</span>`
      : `<span class="badge badge-active">已标注</span>`;
    return `
      <div class="ing-caption-card" data-patch-idx="${idx}">
        <div class="ing-caption-head">
          <span class="ing-caption-pill">✎ Agent 自动图注 (可编辑)</span>
          <div style="display:flex;align-items:center;gap:6px;">
            <span class="mono small muted">${escapeHtml(patch.image)}</span>
            ${badge}
          </div>
        </div>
        ${imgSrc ? `<img src="${escapeHtml(imgSrc)}" alt="${escapeHtml(patch.alt)}" style="max-height:110px;object-fit:contain;border-radius:4px;background:#0b0f14;" />` : ""}
        <div class="form-row-2">
          <input type="text" class="input-control" data-patch-alt="${idx}" value="${escapeHtml(patch.alt || "")}" placeholder="图片 Alt 描述" />
          <input type="text" class="input-control" data-patch-caption="${idx}" value="${escapeHtml(patch.caption || "")}" placeholder="图注说明（UI截图需含：图中数值为示例）" />
        </div>
      </div>`;
  }).join("");
}

function renderAuditCalloutHtml(draft) {
  const items = [];
  const audit = draft.agent_audit_report || {};
  const qa = draft.qa_report || {};
  if (Array.isArray(audit.findings)) {
    for (const f of audit.findings) items.push(typeof f === "string" ? f : (f.detail || JSON.stringify(f)));
  }
  if (Array.isArray(audit.notes)) {
    for (const n of audit.notes) items.push(String(n));
  }
  if (Array.isArray(qa.issues)) {
    for (const issue of qa.issues) {
      items.push(`[${issue.severity || "warn"}] L${issue.line || "?"} ${issue.rule || ""}: ${issue.detail || ""}`);
    }
  }
  if (items.length === 0) {
    items.push("已开启只读语义与 QA 门禁校验：当前文档结构完整，暂无高风险告警。");
  }
  return `
    <div class="ing-audit-box">
      <div class="ing-audit-title">⚠ Agent 只读语义审查</div>
      <ul class="ing-audit-list">${items.map((txt) => `<li>${escapeHtml(txt)}</li>`).join("")}</ul>
    </div>`;
}

export function renderLeftPane(draft, state) {
  const fm = state.docMeta || {};
  const toggleLabel = state.rawEditorOpen ? "切换富文本预览" : "编辑 Markdown 原文";
  const bodyBlock = state.rawEditorOpen
    ? `<textarea id="ing-raw-md-editor" class="input-control ing-raw-editor">${escapeHtml(state.markdownText)}</textarea>`
    : `<div class="ing-md-preview">${renderMarkdownBodyHtml(draft.draft_id, state.markdownText)}</div>`;

  return `
    <div class="ing-pane">
      <div class="ing-pane-header">
        <strong>📄 清洗后原文与视觉图注核对</strong>
        <button id="ing-toggle-raw-btn" type="button" class="btn btn-sm">${toggleLabel}</button>
      </div>
      <div class="ing-meta-row">
        <div class="form-group">
          <label>system_module</label>
          <input id="ing-meta-module" class="input-control mono" type="text" value="${escapeHtml(fm.system_module || "")}" placeholder="如 核心玩法/商城系统" />
        </div>
        <div class="form-group">
          <label>version</label>
          <input id="ing-meta-version" class="input-control mono" type="text" value="${escapeHtml(fm.version || "")}" placeholder="如 v0.0.2" />
        </div>
        <div class="form-group">
          <label>doc_status</label>
          <select id="ing-meta-status" class="input-control">
            <option value="active" ${fm.status !== "draft" && fm.status !== "deprecated" ? "selected" : ""}>active</option>
            <option value="draft" ${fm.status === "draft" ? "selected" : ""}>draft</option>
            <option value="deprecated" ${fm.status === "deprecated" ? "selected" : ""}>deprecated</option>
          </select>
        </div>
      </div>
      ${bodyBlock}
      ${renderImagePatchesHtml(draft.draft_id, state.imagePatches)}
      ${renderAuditCalloutHtml(draft)}
    </div>`;
}

function renderInheritanceBadge(ann) {
  if (!ann) return "";
  if (ann.inheritance_state === "inherited_active") {
    return `<span class="badge badge-active">✓ 历史标注已按哈希继承</span>`;
  }
  if (ann.inheritance_state === "needs_reconfirm") {
    return `<span class="badge badge-stale">⚠ 原文已变·待复核标注</span>`;
  }
  return "";
}

function renderChipsRow(headingPath, field, label, values) {
  const chips = (values || []).map((val, idx) => `
    <span class="ing-chip">
      <span>${escapeHtml(val)}</span>
      <button type="button" class="ing-chip-del" data-del-chip="${field}" data-heading="${escapeHtml(headingPath)}" data-idx="${idx}" title="移除">×</button>
    </span>`).join("");
  return `
    <div class="ing-chip-row">
      <span class="ing-chip-label">${escapeHtml(label)}:</span>
      ${chips}
      <button type="button" class="ing-chip-add" data-add-chip="${field}" data-heading="${escapeHtml(headingPath)}">增加+</button>
    </div>`;
}

export function renderRightPane(tree, annotationsMap, selectedHeading) {
  const parents = tree?.parents || [];
  const totalParents = tree?.parent_count || parents.length;
  const totalChildren = tree?.child_count || 0;

  const cardsHtml = parents.map((parent, idx) => {
    const ann = annotationsMap[parent.heading_path] || parent.annotation || { aliases: [], linked_db_tables: [], is_ignored: false };
    const isIgnored = Boolean(parent.is_ignored || ann.is_ignored);
    const activeCls = parent.heading_path === selectedHeading ? "active-card" : "";
    const ignoredCls = isIgnored ? "ignored" : "";
    const shortTitle = parent.heading_path.split(" > ").pop() || parent.heading_path;
    const snippet = (parent.content || "").replace(/^#+\s+.*\n?/, "").slice(0, 120);
    const childrenHtml = (parent.children || []).map((ch, cIdx) => (
      `<button type="button" class="ing-child-pill" data-open-child="${escapeHtml(ch.child_id)}" data-parent-heading="${escapeHtml(parent.heading_path)}" title="点击预览与编辑子切片">${escapeHtml(`Child #${idx + 1}-${cIdx + 1} (${ch.char_len}字)`)}</button>`
    )).join("");

    return `
      <div class="ing-parent-card ${activeCls} ${ignoredCls}" data-parent-heading="${escapeHtml(parent.heading_path)}">
        <div class="ing-parent-head">
          <div class="ing-parent-title">Parent #${idx + 1} · ${escapeHtml(shortTitle)} (${parent.char_len}字 · ${parent.children?.length || 0}个子切片)</div>
          <div class="ing-parent-actions">
            ${renderInheritanceBadge(parent.annotation)}
            ${idx > 0 ? `<button type="button" class="btn btn-sm" data-merge-prev="${idx}">⧉ 合并上块</button>` : ""}
            <button type="button" class="btn btn-sm" data-split-parent="${escapeHtml(parent.heading_path)}">⇄ 拆分</button>
            <label class="ing-switch">
              <span>${isIgnored ? "已忽略·不入检索" : "参与检索"}</span>
              <input type="checkbox" data-toggle-ignore="${escapeHtml(parent.heading_path)}" ${isIgnored ? "checked" : ""} />
            </label>
          </div>
        </div>
        ${isIgnored ? `<div class="small muted" style="text-decoration:line-through;">${escapeHtml(snippet)}...</div>` : `
          ${renderChipsRow(parent.heading_path, "aliases", "口语别名", ann.aliases)}
          ${renderChipsRow(parent.heading_path, "linked_db_tables", "关联配置表", ann.linked_db_tables)}
          ${snippet ? `<div class="small muted">${escapeHtml(snippet)}${parent.content.length > 120 ? "..." : ""}</div>` : ""}
          <div class="ing-child-pills">${childrenHtml || `<span class="small muted">无子切片</span>`}</div>
        `}
      </div>`;
  }).join("");

  return `
    <div class="ing-pane">
      <div class="ing-pane-header">
        <strong>🧩 父子切块预览与业务标注</strong>
        <span class="badge">共 ${totalParents} 个父切块 / ${totalChildren} 个子切片</span>
      </div>
      ${cardsHtml || `<div class="muted small">暂无可预览切块，请先上传 Markdown 或等待清洗完成。</div>`}
    </div>`;
}

export function renderOpsPanel(onlineDocs, runs, keyword) {
  const docRows = (onlineDocs || []).map((doc) => `
    <tr>
      <td class="mono">${escapeHtml(doc.doc_id)}</td>
      <td class="mono small">${escapeHtml(doc.system_module || "-")} / ${escapeHtml(doc.version || "-")}</td>
      <td>${renderStatusBadge(doc.status)}</td>
      <td class="mono small">${doc.parent_count} 父 / ${doc.child_count} 子</td>
      <td class="mono small">${doc.uncaptioned_image_count > 0 ? `<span class="badge badge-stale">${doc.uncaptioned_image_count} 待补充</span>` : "0"}</td>
      <td><button type="button" class="btn btn-sm btn-danger" data-del-online-doc="${escapeHtml(doc.doc_id)}">下线/归档删除</button></td>
    </tr>`).join("");

  const runRows = (runs || []).map((r) => `
    <tr>
      <td class="mono small">${escapeHtml(r.run_id)}</td>
      <td>${renderStatusBadge(r.status)}</td>
      <td class="mono small">+${r.docs_added} / ~${r.docs_updated} / -${r.docs_deleted}</td>
      <td class="mono small">${escapeHtml(r.started_at || "-")}</td>
      <td class="small muted">${escapeHtml(r.error_message || "-")}</td>
    </tr>`).join("");

  return `
    <div class="panel-card">
      <div class="panel-header">
        <h3>📚 线上已入库文档</h3>
        <div style="display:flex;gap:8px;align-items:center;">
          <input id="ing-docs-search" class="input-control" style="width:220px;" type="text" value="${escapeHtml(keyword)}" placeholder="按 doc_id / 模块筛选..." />
          <button id="ing-docs-refresh-btn" type="button" class="btn btn-sm">刷新</button>
          <button id="ing-trigger-scan-btn" type="button" class="btn btn-sm btn-primary">🔄 手动触发目录巡检</button>
        </div>
      </div>
      <table class="data-table">
        <thead><tr><th>Doc ID</th><th>模块 / 版本</th><th>状态</th><th>切块规模</th><th>未补图注</th><th>运维操作</th></tr></thead>
        <tbody>${docRows || `<tr><td colspan="6" class="muted">暂无线上面向检索的文档记录</td></tr>`}</tbody>
      </table>
    </div>
    <div class="panel-card">
      <div class="panel-header"><h3>🕒 增量入库同步批次记录 (ingestion_runs)</h3></div>
      <table class="data-table">
        <thead><tr><th>Run ID</th><th>状态</th><th>变更统计</th><th>开始时间</th><th>错误信息</th></tr></thead>
        <tbody>${runRows || `<tr><td colspan="5" class="muted">暂无同步批次记录</td></tr>`}</tbody>
      </table>
    </div>`;
}

export function renderChildEditModal(editingChild) {
  if (!editingChild) return "";
  const charLen = (editingChild.draftContent || "").length;
  return `
    <div id="ing-child-modal-backdrop" class="modal-backdrop open">
      <div class="modal-dialog" style="max-width:740px;">
        <div class="panel-header" style="margin-bottom:10px;">
          <h3>🧩 子切片预览与编辑 · ${escapeHtml(editingChild.label || editingChild.child_id)}</h3>
          <button id="ing-child-modal-close" type="button" class="btn btn-sm">✕ 关闭</button>
        </div>
        <div class="small muted mono" style="margin-bottom:8px;">
          章节路径: ${escapeHtml(editingChild.heading_path)} · ID: ${escapeHtml(editingChild.child_id)} ·
          <span id="ing-child-char-count">${charLen}</span> 字
        </div>
        <div class="form-group">
          <label>子切片正文（保存后将回写左侧 Markdown 原文并自动重切预览）</label>
          <textarea id="ing-child-edit-textarea" class="input-control ing-raw-editor" rows="14">${escapeHtml(editingChild.draftContent || "")}</textarea>
        </div>
        <div class="modal-actions">
          <button id="ing-child-modal-cancel" type="button" class="btn btn-sm">取消</button>
          <button id="ing-child-modal-save" type="button" class="btn btn-sm btn-primary">💾 保存并重切预览</button>
        </div>
      </div>
    </div>`;
}
