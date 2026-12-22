/** 实验趋势看板子面板：锚定基线、控制变量 X 轴过滤、目标 Recall 线、汇总对照表与实验历史。 */
import { escapeHtml, formatMs, showToast } from "./api.js";
import { asList, labApi } from "./eval_lab_api.js";
import { deltaBadge, renderLineChart } from "./eval_lab_charts.js";

const VARY_OPTIONS = [
  ["__all__", "全部历史运行（不限单变量）"],
  ["top_k", "top_k（仅变 Top-K）"],
  ["enable_bm25", "enable_bm25（开关 Jieba+BM25）"],
  ["enable_rrf", "enable_rrf（RRF vs 线性加权）"],
  ["rrf_k", "rrf_k（仅变 RRF k）"],
  ["bm25_weight", "bm25_weight（仅变 BM25 权重）"],
  ["bm25_k1", "bm25_k1（仅变 BM25 k1）"],
  ["use_game_dict", "use_game_dict（开关游戏词典）"],
  ["enable_rerank", "enable_rerank（开关 Rerank）"],
  ["rerank_mode", "rerank_mode（本地 vs 线上精排）"],
  ["rerank_top_n", "rerank_top_n（仅变精排候选数）"],
  ["min_score", "min_score（仅变分数门槛）"],
  ["dedup_parent", "dedup_parent（开关同父块去重）"],
  ["max_chunks_per_doc", "max_chunks_per_doc（同文档限流）"],
  ["embedding_model", "embedding_model（仅换模型）"],
  ["expand", "expand（仅变展开模式）"],
  ["budget", "budget（仅变字数预算）"],
];

const state = {
  root: null,
  runs: [],
  groupFilter: "",
  nsFilter: "",
  baselineId: "",
  targetId: "",
  varyParam: "__all__",
  targetRecall: 0.95,
  trendPoints: [],
};

const pct = (v) => (v == null ? "-" : `${(Number(v) * 100).toFixed(2)}%`);
const num4 = (v) => (v == null ? "-" : Number(v).toFixed(4));

function renderControls() {
  const groups = [...new Set(state.runs.map((r) => r.experiment_group).filter(Boolean))];
  const nss = [...new Set(state.runs.map((r) => r.index_namespace).filter(Boolean))];
  const runOpts = (sel) => state.runs.map((r) => {
    const lb = `${r.index_namespace} · ${r.tag || r.run_id.slice(0, 8)} (${(r.created_at || "").slice(5, 16)})`;
    return `<option value="${escapeHtml(r.run_id)}" ${r.run_id === sel ? "selected" : ""}>${escapeHtml(lb)}</option>`;
  }).join("");
  const grpOpts = groups.map((g) => `<option value="${escapeHtml(g)}" ${g === state.groupFilter ? "selected" : ""}>${escapeHtml(g)}</option>`).join("");
  const nsOpts = nss.map((n) => `<option value="${escapeHtml(n)}" ${n === state.nsFilter ? "selected" : ""}>${escapeHtml(n)}</option>`).join("");
  const varyOpts = VARY_OPTIONS.map(([k, lb]) => `<option value="${k}" ${k === state.varyParam ? "selected" : ""}>${escapeHtml(lb)}</option>`).join("");
  return `<div class="lab-ctrl-bar">
    <div class="lab-ctrl-group">
      <div class="lab-field"><label>1. 锚定基线 (Baseline)</label>
        <select class="input-control mono" style="width:210px;" data-tr="base"><option value="">选择基线 Run</option>${runOpts(state.baselineId)}</select></div>
      <div class="lab-field"><label>2. 控制变量 (X 轴)</label>
        <select class="input-control" style="width:205px;" data-tr="vary">${varyOpts}</select></div>
      <div class="lab-field"><label>3. 空间过滤</label>
        <select class="input-control" style="width:130px;" data-tr="ns"><option value="">全部空间</option>${nsOpts}</select></div>
      <div class="lab-field"><label>4. 实验组 (Sweep)</label>
        <select class="input-control" style="width:155px;" data-tr="group"><option value="">全部实验组</option>${grpOpts}</select></div>
      <div class="lab-field"><label>目标 Recall 线</label>
        <input type="number" step="0.01" min="0" max="1" class="input-control mono" style="width:76px;" data-tr="targetRecall" value="${escapeHtml(state.targetRecall)}"/></div>
      <button type="button" class="btn btn-primary btn-sm" data-action="refresh">🔄 刷新曲线</button>
    </div>
    <div class="lab-ctrl-group">
      <div class="lab-field"><label>对比目标 Run (Δ差值)</label>
        <select class="input-control mono" style="width:210px;" data-tr="target"><option value="">选择目标 Run</option>${runOpts(state.targetId)}</select></div>
    </div>
  </div>`;
}

function renderCompareBox() {
  const b = state.runs.find((r) => r.run_id === state.baselineId);
  const t = state.runs.find((r) => r.run_id === state.targetId);
  if (!b || !t) return "";
  const bs = b.summary || {};
  const ts = t.summary || {};
  return `<div class="lab-card"><div class="lab-card-title">基线 Δ 对比 (${escapeHtml(t.tag || t.run_id.slice(0, 8))} vs ${escapeHtml(b.tag || b.run_id.slice(0, 8))})</div>
    <div class="lab-metric-grid-4">
      <div class="lab-metric"><div class="lab-metric-head"><span class="lab-metric-title">Recall</span>${deltaBadge(ts.recall, bs.recall)}</div><div class="lab-metric-value">${pct(ts.recall)}</div></div>
      <div class="lab-metric"><div class="lab-metric-head"><span class="lab-metric-title">MRR</span>${deltaBadge(ts.mrr, bs.mrr, { digits: 4 })}</div><div class="lab-metric-value">${num4(ts.mrr)}</div></div>
      <div class="lab-metric"><div class="lab-metric-head"><span class="lab-metric-title">HeadingHit</span>${deltaBadge(ts.heading_hit, bs.heading_hit)}</div><div class="lab-metric-value">${pct(ts.heading_hit)}</div></div>
      <div class="lab-metric"><div class="lab-metric-head"><span class="lab-metric-title">平均耗时</span>${deltaBadge(ts.avg_latency_ms, bs.avg_latency_ms, { digits: 1, higherBetter: false, unit: "ms" })}</div><div class="lab-metric-value">${formatMs(ts.avg_latency_ms)}</div></div>
    </div></div>`;
}

function renderCurveAndSummary() {
  const pts = state.trendPoints;
  const labelOf = (p, i) => {
    if (p.vary_value != null && p.vary_value !== "") return `${state.varyParam}=${p.vary_value}`;
    return String(p.tag || p.created_at || `#${i + 1}`).slice(0, 18);
  };
  const series = [
    { name: "Recall", points: pts.map((p, i) => ({ x: labelOf(p, i), y: Number(p.recall ?? 0) })) },
    { name: "HeadingHit", points: pts.map((p, i) => ({ x: labelOf(p, i), y: Number(p.heading_hit ?? 0) })) },
    { name: "MRR", points: pts.map((p, i) => ({ x: labelOf(p, i), y: Number(p.mrr ?? 0) })) },
    { name: "Hit Rate", points: pts.map((p, i) => ({ x: labelOf(p, i), y: Number(p.hit_rate ?? 0) })) },
  ];
  const rows = pts.map((p) => {
    const pass = Number(p.recall ?? 0) >= state.targetRecall;
    const xVal = p.vary_value != null && p.vary_value !== "" ? String(p.vary_value) : (p.tag || p.run_id.slice(0, 8));
    return `<tr>
      <td class="mono"><b>${escapeHtml(xVal)}</b></td>
      <td class="mono">${pct(p.recall)}</td><td class="mono">${num4(p.mrr)}</td>
      <td class="mono">${pct(p.hit_rate)}</td><td class="mono">${pct(p.heading_hit)}</td>
      <td class="mono">${formatMs(p.p95_latency_ms)}</td>
      <td><span class="lab-delta ${pass ? "up" : "down"}">${pass ? "达标" : "未达标"}</span></td>
    </tr>`;
  }).join("");
  return `<div class="lab-bottom-grid">
    <div class="lab-card"><div class="lab-card-title">控制变量 / 实验趋势曲线 (${pts.length} 点)</div>
      ${renderLineChart(series, { targetLine: state.targetRecall })}</div>
    <div class="lab-card"><div class="lab-card-title">调参对照表 (目标 Recall ≥ ${(state.targetRecall * 100).toFixed(0)}%)</div>
      ${pts.length ? `<table class="data-table"><thead><tr><th>${escapeHtml(state.varyParam === "__all__" ? "实验点" : state.varyParam)}</th>
        <th>Recall</th><th>MRR</th><th>HitRate</th><th>HeadHit</th><th>P95耗时</th><th>状态</th></tr></thead><tbody>${rows}</tbody></table>` : `<div class="lab-empty">暂无匹配的控制变量实验点</div>`}
    </div>
  </div>`;
}

function renderRunsTable() {
  if (!state.runs.length) return `<div class="lab-empty">暂无实验记录</div>`;
  const rows = state.runs.map((r) => {
    const s = r.summary || {};
    return `<tr>
      <td class="mono">${escapeHtml(r.run_id.slice(0, 12))}</td>
      <td><span class="badge">${escapeHtml(r.index_namespace)}</span></td>
      <td class="mono small">${escapeHtml(r.embedding_model || "-")}</td>
      <td class="small">${escapeHtml(r.experiment_group || r.tag || "-")}</td>
      <td class="mono">${pct(s.recall)}</td><td class="mono">${num4(s.mrr)}</td>
      <td class="mono">${pct(s.hit_rate)}</td><td class="mono">${pct(s.heading_hit)}</td>
      <td class="mono">${formatMs(s.avg_latency_ms)}</td>
      <td class="mono">${escapeHtml(r.badcase_count ?? s.badcase_count ?? 0)}</td>
      <td class="small muted">${escapeHtml((r.created_at || "").slice(0, 19).replace("T", " "))}</td>
      <td><button type="button" class="btn btn-danger btn-sm" data-del-run="${escapeHtml(r.run_id)}">删除</button></td>
    </tr>`;
  }).join("");
  return `<div class="lab-card"><div class="lab-card-title">离线实验历史 (${state.runs.length})</div>
    <table class="data-table"><thead><tr><th>Run ID</th><th>空间</th><th>模型</th><th>实验组 / 标签</th>
    <th>Recall</th><th>MRR</th><th>Hit Rate</th><th>HeadHit</th><th>均耗时</th><th>Badcase</th><th>时间</th><th>操作</th></tr></thead>
    <tbody>${rows}</tbody></table></div>`;
}

function render() {
  if (!state.root) return;
  state.root.innerHTML = `${renderControls()}${renderCompareBox()}${renderCurveAndSummary()}${renderRunsTable()}`;
}

async function refresh() {
  try {
    const exps = await labApi.listExperiments({ index_namespace: state.nsFilter, experiment_group: state.groupFilter, limit: 50 });
    state.runs = asList(exps, "runs", "experiments");
    if (!state.baselineId && state.runs.length > 1) state.baselineId = state.runs[state.runs.length - 1].run_id;
    if (!state.targetId && state.runs.length) state.targetId = state.runs[0].run_id;
    const trend = await labApi.fetchTrend({
      group: state.groupFilter,
      namespace: state.nsFilter,
      baseline_id: state.baselineId,
      vary_param: state.varyParam,
    }).catch(() => ({}));
    state.trendPoints = asList(trend, "points");
    render();
  } catch (err) {
    showToast(`加载实验看板失败: ${err.message}`, "error");
  }
}

function bindEvents(root) {
  root.addEventListener("click", async (e) => {
    if (e.target.closest('[data-action="refresh"]')) return refresh();
    const delId = e.target.closest("[data-del-run]")?.dataset.delRun;
    if (delId && window.confirm(`确认删除实验记录 ${delId}？`)) {
      await labApi.deleteExperiment(delId).then(() => { showToast("已删除记录", "success"); refresh(); }).catch((err) => showToast(err.message, "error"));
    }
  });
  root.addEventListener("change", (e) => {
    const k = e.target.dataset.tr;
    if (!k) return;
    if (k === "ns") { state.nsFilter = e.target.value; refresh(); }
    if (k === "group") { state.groupFilter = e.target.value; refresh(); }
    if (k === "vary") { state.varyParam = e.target.value; refresh(); }
    if (k === "base") { state.baselineId = e.target.value; refresh(); }
    if (k === "target") { state.targetId = e.target.value; render(); }
    if (k === "targetRecall") {
      const v = Number(e.target.value);
      if (Number.isFinite(v) && v >= 0 && v <= 1) { state.targetRecall = v; render(); }
    }
  });
}

export function initTrendsLab(root) {
  state.root = root;
  bindEvents(root);
  render();
}

export function loadTrendsLab() {
  refresh();
}
