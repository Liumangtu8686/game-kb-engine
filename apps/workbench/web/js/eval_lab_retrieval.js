/** 纯检索调参子面板：沙箱管理、全量三段式参数卡片、内联扫描、历史对比与下钻。 */
import { escapeHtml, formatMs, showToast } from "./api.js";
import { asList, labApi } from "./eval_lab_api.js";
import { renderLineChart } from "./eval_lab_charts.js";
import {
  renderBadcases,
  renderByCategoryTable,
  renderByKTable,
  renderMetricCards,
  renderParamsSummary,
} from "./eval_lab_metrics.js";

const SWEEP_PARAMS = [
  ["top_k", "top_k (最终截断)", "1, 3, 5, 8, 10"],
  ["min_score", "min_score (分数门槛)", "0.0, 0.03, 0.05, 0.1, 0.2"],
  ["rrf_k", "rrf_k (RRF 常数)", "20, 40, 60, 100"],
  ["dense_top_n", "dense_top_n (Dense 召回)", "15, 30, 50"],
  ["bm25_top_n", "bm25_top_n (BM25 召回)", "15, 20, 40"],
  ["bm25_k1", "bm25_k1 (词频饱和)", "1.2, 1.5, 2.0"],
  ["dense_weight", "dense_weight (Dense 权重)", "0.5, 1.0, 1.5"],
  ["bm25_weight", "bm25_weight (BM25 权重)", "0.5, 1.0, 1.5"],
  ["rerank_top_n", "rerank_top_n (精排候选)", "10, 15, 25"],
  ["max_chunks_per_doc", "max_chunks_per_doc (同文档上限)", "0, 1, 2, 3"],
  ["budget", "budget (展开字数预算)", "4000, 8000, 12000"],
  ["expand", "expand (父块展开模式)", "none, auto, section, chapter, doc"],
  ["enable_bm25", "enable_bm25 (开关 BM25)", "false, true"],
  ["enable_rerank", "enable_rerank (开关精排)", "false, true"],
  ["enable_rrf", "enable_rrf (RRF vs 线性)", "false, true"],
  ["use_game_dict", "use_game_dict (游戏词典)", "false, true"],
  ["dedup_parent", "dedup_parent (同父块去重)", "false, true"],
];

const RERANK_PROVIDERS = ["siliconflow", "jina", "cohere", "dashscope", "custom"];

const EMBEDDING_MODEL_PRESETS = [
  "BAAI/bge-m3",
  "BAAI/bge-large-zh-v1.5",
  "BAAI/bge-base-zh-v1.5",
  "BAAI/bge-small-zh-v1.5",
  "netease-youdao/bce-embedding-base_v1",
  "Qwen/Qwen3-Embedding-0.6B",
  "Qwen/Qwen3-Embedding-8B",
];

const state = {
  root: null,
  namespace: "prod",
  namespaces: [],
  jobs: [],
  cfg: {},
  runs: [],
  activeRun: null,
  baselineRun: null,
  trendSeries: [],
  showAllItems: false,
  sweepParam: "top_k",
  sweepVals: "1, 3, 5, 8, 10",
  kList: "1,3,5,10",
  concurrency: 1,
  tag: "",
  group: "",
  onlyReady: false,
  onlyRetEligible: true,
  rerankTestInfo: "",
  busy: false,
  pollId: null,
  onApplied: null,
};

function currentModel() {
  const hit = state.namespaces.find((n) => n.index_namespace === state.namespace);
  return hit?.embedding_model || state.cfg.embedding_model || "BAAI/bge-m3";
}

function readParams(root) {
  const num = (k, d) => {
    const v = root.querySelector(`[data-param="${k}"]`)?.value;
    return v === "" || v == null || Number.isNaN(Number(v)) ? d : Number(v);
  };
  const chk = (k) => Boolean(root.querySelector(`[data-param="${k}"]`)?.checked);
  const str = (k, d) => root.querySelector(`[data-param="${k}"]`)?.value?.trim() ?? d;
  return {
    enable_dense: chk("enable_dense"),
    dense_top_n: num("dense_top_n", 30),
    enable_bm25: chk("enable_bm25"),
    bm25_top_n: num("bm25_top_n", 20),
    bm25_k1: num("bm25_k1", 1.5),
    bm25_b: num("bm25_b", 0.75),
    use_game_dict: chk("use_game_dict"),
    enable_rrf: chk("enable_rrf"),
    rrf_k: num("rrf_k", 60),
    dense_weight: num("dense_weight", 1.0),
    bm25_weight: num("bm25_weight", 1.0),
    enable_rerank: chk("enable_rerank"),
    rerank_mode: str("rerank_mode", "api") || "api",
    rerank_api_provider: str("rerank_api_provider", "siliconflow") || "siliconflow",
    rerank_api_url: str("rerank_api_url", ""),
    rerank_model: str("rerank_model", "BAAI/bge-reranker-v2-m3") || "BAAI/bge-reranker-v2-m3",
    rerank_top_n: num("rerank_top_n", 15),
    rerank_api_timeout: num("rerank_api_timeout", 30.0),
    min_score: num("min_score", 0.03),
    dedup_parent: chk("dedup_parent"),
    max_chunks_per_doc: num("max_chunks_per_doc", 2),
    top_k: num("top_k", 5),
    expand: str("expand", "auto") || "auto",
    budget: num("budget", 8000),
    refusal_top1_threshold: num("refusal_top1_threshold", 0.3),
  };
}

function renderTopBar() {
  const exps = state.namespaces.filter((n) => n.index_namespace !== "prod");
  const isProd = state.namespace === "prod";
  const opts = exps.map((n) => {
    const sel = n.index_namespace === state.namespace ? "selected" : "";
    return `<option value="${escapeHtml(n.index_namespace)}" ${sel}>实验沙箱 ${escapeHtml(n.index_namespace)}</option>`;
  });
  return `<div class="lab-topbar">
    <div class="lab-topbar-group">
      <div class="lab-ns-toggle">
        <button type="button" class="lab-ns-btn ${isProd ? "active" : ""}" data-action="ns-prod">只读线上 prod</button>
        <select class="lab-ns-select ${!isProd ? "active" : ""}" data-action="ns-exp">
          <option value="">${exps.length ? "选择实验沙箱..." : "暂无沙箱 exp_*"}</option>${opts.join("")}
        </select>
      </div>
      ${!isProd ? `<button type="button" class="btn btn-danger btn-sm" data-action="del-sb">删除沙箱</button>` : ""}
      <button type="button" class="btn btn-sm" data-action="new-sb">+ 新建沙箱</button>
      <span class="lab-model-badge">⚙ 模型: <b class="mono">${escapeHtml(currentModel())}</b> · pgvector</span>
    </div>
    <div class="lab-topbar-group">
      <button type="button" class="btn btn-sm lab-btn-apply" data-action="open-apply" ${!state.activeRun ? "disabled" : ""}>⚡ 一键应用至线上全局配置</button>
    </div>
  </div>`;
}

function renderJobsBannerHtml() {
  const active = state.jobs.filter((j) => j.status === "queued" || j.status === "running" || j.status === "failed").slice(0, 3);
  if (!active.length) return "";
  const items = active.map((j) => {
    const p = j.progress || {};
    const pct = p.total ? Math.round(((p.done || 0) / p.total) * 100) : 0;
    const err = j.error_message ? ` · ${escapeHtml(j.error_message)}` : "";
    return `<div class="lab-job-row"><span class="mono">${escapeHtml(j.index_namespace)}</span>
      <span class="badge">${escapeHtml(j.status)}</span>
      <span class="small muted">${escapeHtml(p.stage || "")} ${p.done ?? 0}/${p.total ?? "?"} (${pct}%)${err}</span></div>`;
  });
  return `<div class="lab-jobs-banner">${items.join("")}</div>`;
}

function swRow(key, label, checked, rightHtml = "") {
  return `<div class="lab-param-row">
    <label class="lab-switch"><input type="checkbox" data-param="${key}" ${checked ? "checked" : ""}/>
      <span class="lab-slider"></span><span>${escapeHtml(label)}</span></label>${rightHtml}</div>`;
}

function numField(key, label, val, step = "1") {
  return `<div class="lab-inline-field"><span class="small muted">${escapeHtml(label)}</span>
    <input type="number" step="${step}" class="input-control mono" data-param="${key}" value="${escapeHtml(val ?? "")}"/></div>`;
}

function renderParamCards() {
  const c = state.cfg;
  const rMode = c.rerank_mode || "api";
  const expandOpts = ["auto", "none", "section", "chapter", "doc"]
    .map((m) => `<option value="${m}" ${(c.expand || "auto") === m ? "selected" : ""}>${m}</option>`).join("");
  const provOpts = RERANK_PROVIDERS
    .map((p) => `<option value="${p}" ${(c.rerank_api_provider || "siliconflow") === p ? "selected" : ""}>${p}</option>`).join("");
  return `<div class="lab-cards-3">
    <div class="lab-card">
      <div class="lab-card-title"><span class="lab-step">1.</span> 召回与多路融合</div>
      ${swRow("enable_dense", "Dense 向量", c.enable_dense ?? true, numField("dense_top_n", "top_n", c.dense_top_n ?? 30))}
      ${swRow("enable_bm25", "Jieba + BM25", c.enable_bm25 ?? true, numField("bm25_top_n", "top_n", c.bm25_top_n ?? 20))}
      <div class="lab-row-2">${numField("bm25_k1", "bm25_k1", c.bm25_k1 ?? 1.5, "0.1")}
        ${numField("bm25_b", "bm25_b", c.bm25_b ?? 0.75, "0.05")}</div>
      ${swRow("use_game_dict", "游戏专有词典 (use_game_dict)", c.use_game_dict ?? false)}
      ${swRow("enable_rrf", "RRF 融合 (关则线性加权)", c.enable_rrf ?? true, numField("rrf_k", "rrf_k", c.rrf_k ?? 60))}
      <div class="lab-row-2">${numField("dense_weight", "Dense 权重", c.dense_weight ?? 1.0, "0.1")}
        ${numField("bm25_weight", "BM25 权重", c.bm25_weight ?? 1.0, "0.1")}</div>
    </div>
    <div class="lab-card">
      <div class="lab-card-title"><span class="lab-step">2.</span> 精排 Rerank (Local / API)</div>
      ${swRow("enable_rerank", "Cross-Encoder 精排", c.enable_rerank ?? true,
        `<button type="button" class="btn btn-sm" data-action="test-rerank" title="2条样例测试精排连通性">🔌 测试精排</button>`)}
      <div class="lab-param-row"><span class="small muted">调度模式 (rerank_mode)</span>
        <select class="input-control mono" data-param="rerank_mode">
          <option value="local" ${rMode === "local" ? "selected" : ""}>local (本地模型)</option>
          <option value="api" ${rMode === "api" ? "selected" : ""}>api (线上服务)</option>
        </select></div>
      <div class="lab-param-row"><span class="small muted">精排模型 (rerank_model)</span>
        <input type="text" class="input-control mono" style="width:185px;" data-param="rerank_model" value="${escapeHtml(c.rerank_model ?? "BAAI/bge-reranker-v2-m3")}"/></div>
      <div class="lab-api-group ${rMode === "api" ? "" : "hidden"}" data-rr-api>
        <div class="lab-row-2">
          <div class="lab-inline-field"><span class="small muted">服务商</span><select class="input-control mono" data-param="rerank_api_provider">${provOpts}</select></div>
          ${numField("rerank_api_timeout", "超时(s)", c.rerank_api_timeout ?? 30, "1")}
        </div>
        <div class="lab-param-row"><span class="small muted">API URL</span>
          <input type="text" class="input-control mono" style="width:185px;" data-param="rerank_api_url" placeholder="留空走服务商默认" value="${escapeHtml(c.rerank_api_url ?? "")}"/></div>
        <div class="lab-param-row"><span class="small muted">API Key (仅测试)</span>
          <input type="password" class="input-control mono" style="width:185px;" data-rr-key placeholder="留空读环境变量" autocomplete="off"/></div>
      </div>
      <div class="lab-param-row"><span class="small muted">送排候选数 (rerank_top_n)</span>
        <input type="number" class="input-control mono" data-param="rerank_top_n" value="${escapeHtml(c.rerank_top_n ?? 15)}"/></div>
      ${state.rerankTestInfo ? `<div class="small muted mono">${escapeHtml(state.rerankTestInfo)}</div>` : ""}
    </div>
    <div class="lab-card">
      <div class="lab-card-title"><span class="lab-step">3.</span> 后处理、限流与父块展开</div>
      <div class="lab-param-row"><span class="small muted">1. 分数门槛 (min_score)</span>
        <input type="number" step="0.01" class="input-control mono" data-param="min_score" value="${escapeHtml(c.min_score ?? 0.03)}"/></div>
      ${swRow("dedup_parent", "2. 同父块去重 (dedup_parent)", c.dedup_parent ?? true)}
      <div class="lab-param-row"><span class="small muted">3. 同文档限流 (0=不限)</span>
        <input type="number" class="input-control mono" data-param="max_chunks_per_doc" value="${escapeHtml(c.max_chunks_per_doc ?? 2)}"/></div>
      <div class="lab-param-row"><span class="small muted">4. 最终截断 (主 Top-K)</span>
        <input type="number" min="1" max="20" class="input-control mono" data-param="top_k" value="${escapeHtml(c.top_k ?? 5)}"/></div>
      <div class="lab-param-row"><span class="small muted">5. 父块展开模式 (expand)</span>
        <select class="input-control mono" data-param="expand">${expandOpts}</select></div>
      <div class="lab-row-2">${numField("budget", "展开字数预算", c.budget ?? 8000, "500")}
        ${numField("refusal_top1_threshold", "拒答门槛", c.refusal_top1_threshold ?? 0.3, "0.02")}</div>
    </div>
  </div>`;
}

function renderRunAndSweepBar() {
  const sweepOpts = SWEEP_PARAMS.map(([k, lb]) => `<option value="${k}" ${k === state.sweepParam ? "selected" : ""}>${escapeHtml(lb)}</option>`).join("");
  const runOpts = state.runs.map((r) => {
    const recall = r.summary?.recall != null ? `R=${(Number(r.summary.recall) * 100).toFixed(1)}%` : "";
    const lb = `${(r.created_at || "").slice(5, 16).replace("T", " ")} | ${r.index_namespace} | ${r.tag || r.run_id.slice(0, 8)} ${recall}`;
    return `<option value="${escapeHtml(r.run_id)}" ${r.run_id === state.activeRun?.run_id ? "selected" : ""}>${escapeHtml(lb)}</option>`;
  }).join("");
  const baseOpts = state.runs.map((r) => {
    const lb = `${r.index_namespace} | ${r.tag || r.run_id.slice(0, 8)}`;
    return `<option value="${escapeHtml(r.run_id)}" ${r.run_id === state.baselineRun?.run_id ? "selected" : ""}>${escapeHtml(lb)}</option>`;
  }).join("");
  return `<div class="lab-ctrl-bar">
    <div class="lab-ctrl-group">
      <div class="lab-field"><label>多 K 列表</label><input class="input-control mono" style="width:95px;" data-ctrl="kList" value="${escapeHtml(state.kList)}"/></div>
      <div class="lab-field"><label title="本地精排建议保持 1，避免 GPU 显存竞争或超时">并发数</label><input type="number" min="1" max="16" class="input-control mono" style="width:64px;" data-ctrl="concurrency" value="${escapeHtml(state.concurrency)}"/></div>
      <div class="lab-field"><label>实验标签 (tag)</label><input class="input-control" style="width:130px;" data-ctrl="tag" placeholder="留空自动生成" value="${escapeHtml(state.tag)}"/></div>
      <div class="lab-field"><label>实验组 (group)</label><input class="input-control mono" style="width:125px;" data-ctrl="group" placeholder="如 sweep_topk" value="${escapeHtml(state.group)}"/></div>
      <label class="lab-chk-inline"><input type="checkbox" data-ctrl="onlyReady" ${state.onlyReady ? "checked" : ""}/><span>仅 ready</span></label>
      <label class="lab-chk-inline"><input type="checkbox" data-ctrl="onlyRetEligible" ${state.onlyRetEligible ? "checked" : ""}/><span>跳过仅LLM拒答题</span></label>
      <button type="button" class="btn btn-primary btn-sm" data-action="run-eval" ${state.busy ? "disabled" : ""}>🚀 一键跑纯检索评测</button>
    </div>
    <div class="lab-ctrl-sep"></div>
    <div class="lab-ctrl-group">
      <div class="lab-field"><label>一键扫描单变量</label><select class="input-control mono" style="width:175px;" data-sw="param">${sweepOpts}</select></div>
      <div class="lab-field"><label>扫描取值 (逗号分隔)</label><input class="input-control mono" style="width:165px;" data-sw="values" value="${escapeHtml(state.sweepVals)}"/></div>
      <button type="button" class="btn btn-sm lab-btn-sweep" data-action="submit-sweep" ${state.busy ? "disabled" : ""}>🔁 跑控制变量扫描</button>
    </div>
  </div>
  <div class="lab-ctrl-bar lab-ctrl-bar-slim">
    <div class="lab-field" style="flex:1;min-width:220px;"><label>当前查看报告</label>
      <select class="input-control mono" data-ctrl="activeRun"><option value="">(暂无历史记录)</option>${runOpts}</select></div>
    <div class="lab-field" style="flex:1;min-width:220px;"><label>对比基线 (Δ差值)</label>
      <select class="input-control mono" data-ctrl="baseRun"><option value="">不对比</option>${baseOpts}</select></div>
    <button type="button" class="btn btn-sm" data-action="load-cfg" ${!state.activeRun ? "disabled" : ""}>📋 回填该报告参数</button>
    <button type="button" class="btn btn-danger btn-sm" data-action="del-run" ${!state.activeRun ? "disabled" : ""}>🗑 删除该记录</button>
  </div>`;
}

function renderResults() {
  const r = state.activeRun;
  const meta = r ? `评测完成: ${(r.created_at || "").slice(0, 19).replace("T", " ")} · 均耗时 ${formatMs(r.summary?.avg_latency_ms)}` : "等待运行纯检索评测";
  const allCount = r?.items?.length ?? 0;
  const badCount = r?.badcases?.length ?? 0;
  return `${renderParamsSummary(r)}
  <div class="lab-card">
    <div class="lab-card-head"><div><div class="lab-card-title">当前评测指标</div><div class="small muted">${escapeHtml(meta)}</div></div></div>
    ${renderMetricCards(r, state.baselineRun)}
  </div>
  <div class="lab-tables-2">
    <div class="lab-card"><div class="lab-card-title">多 K 值趋势对照表</div>${renderByKTable(r)}</div>
    <div class="lab-card"><div class="lab-card-title">按题型类别分析</div>${renderByCategoryTable(r)}</div>
  </div>
  <div class="lab-card">
    <div class="lab-card-head"><div class="lab-card-title">实验趋势对比 (prod vs ${escapeHtml(state.namespace)})</div></div>
    ${renderLineChart(state.trendSeries, { targetLine: 0.95 })}
  </div>
  <div class="lab-card">
    <div class="lab-card-head">
      <div class="lab-card-title">逐题明细与 Badcase 下钻 (${state.showAllItems ? `全部 ${allCount}` : `Badcase ${badCount}`})</div>
      <label class="lab-chk-inline"><input type="checkbox" data-ctrl="showAllItems" ${state.showAllItems ? "checked" : ""}/><span>显示全部逐题明细</span></label>
    </div>
    ${renderBadcases(r, { showAll: state.showAllItems })}
  </div>`;
}

function renderModals() {
  return `<div class="modal-backdrop" data-modal="sb"><div class="modal-dialog">
    <h3>新建实验沙箱 (exp_*)</h3>
    <div class="form-group"><label>沙箱标识 Slug</label><input class="input-control mono" data-sb="slug" placeholder="bge_small"/></div>
    <div class="form-group"><label>Embedding 模型</label>
      <select class="input-control mono" data-sb="model-select">
        ${EMBEDDING_MODEL_PRESETS.map((m) => `<option value="${escapeHtml(m)}">${escapeHtml(m)}</option>`).join("")}
        <option value="__custom__">自定义输入模型 ID...</option>
      </select>
      <input class="input-control mono hidden" style="margin-top:6px;" data-sb="model-custom" placeholder="输入自定义模型 ID，如 BAAI/bge-m3"/>
    </div>
    <div class="form-row-2">
      <div class="form-group"><label>target_chars</label><input type="number" class="input-control mono" data-sb="target" value="500"/></div>
      <div class="form-group"><label>max_chars</label><input type="number" class="input-control mono" data-sb="max" value="800"/></div>
      <div class="form-group"><label>min_chars</label><input type="number" class="input-control mono" data-sb="min" value="100"/></div>
      <div class="form-group"><label>tail_merge_chars</label><input type="number" class="input-control mono" data-sb="tail" value="150"/></div>
    </div>
    <div class="modal-actions"><button type="button" class="btn" data-close="sb">取消</button>
      <button type="button" class="btn btn-primary" data-action="submit-sb">创建并构建索引</button></div>
  </div></div>
  <div class="modal-backdrop" data-modal="apply"><div class="modal-dialog">
    <h3>确认应用至线上全局配置</h3>
    <p class="small muted">将 Run <span class="mono" data-apply-id></span> 的检索参数写入全局配置并热重载 :8790。若沙箱与线上 Embedding 模型不一致将返回 409 拦截。</p>
    <div class="lab-inline-err hidden" data-apply-err></div>
    <div class="modal-actions"><button type="button" class="btn" data-close="apply">取消</button>
      <button type="button" class="btn btn-primary" data-action="submit-apply">确认应用</button></div>
  </div></div>`;
}

function render() {
  if (!state.root) return;
  state.root.innerHTML = `${renderTopBar()}<div data-jobs-slot>${renderJobsBannerHtml()}</div>${renderParamCards()}${renderRunAndSweepBar()}${renderResults()}${renderModals()}`;
}

function toggleModal(name, open) {
  state.root?.querySelector(`[data-modal="${name}"]`)?.classList.toggle("open", open);
}

function mapPoints(raw) {
  return asList(raw, "points").map((p, i) => ({
    x: String(p.tag || p.created_at || `#${i + 1}`).slice(0, 16),
    y: Number(p.recall ?? p.y ?? 0),
  }));
}

function parseKList(raw) {
  const arr = String(raw || "").split(/[,，\s]+/).map((s) => parseInt(s.trim(), 10)).filter((n) => n > 0);
  return arr.length ? arr : [1, 3, 5, 10];
}

function parseSweepValues(param, raw) {
  const tokens = String(raw || "").split(/[,，\s]+/).map((s) => s.trim()).filter(Boolean);
  if (param === "expand") return tokens;
  if (param.startsWith("enable_") || param === "use_game_dict" || param === "dedup_parent") {
    return tokens.map((t) => ["1", "true", "yes", "on"].includes(t.toLowerCase()));
  }
  const nums = tokens.map(Number);
  if (!nums.length || nums.some(Number.isNaN)) return null;
  return nums;
}

async function selectRun(runId) {
  if (!runId) { state.activeRun = null; return render(); }
  try {
    state.activeRun = await labApi.getExperiment(runId);
    render();
  } catch (err) {
    showToast(`加载报告失败: ${err.message}`, "error");
  }
}

async function refreshData({ preserveCfg = false } = {}) {
  try {
    const isProd = state.namespace === "prod";
    const [cfg, sb, prodTrend, expTrend, exps] = await Promise.all([
      preserveCfg ? Promise.resolve(null) : labApi.fetchRetrievalConfig().catch(() => state.cfg),
      labApi.listSandboxes().catch(() => ({})),
      labApi.fetchTrend({ namespace: "prod" }).catch(() => ({})),
      isProd ? Promise.resolve(null) : labApi.fetchTrend({ namespace: state.namespace }).catch(() => ({})),
      labApi.listExperiments({ limit: 50 }).catch(() => []),
    ]);
    if (cfg && Object.keys(cfg).length) state.cfg = cfg;
    state.namespaces = asList(sb, "namespaces");
    state.jobs = asList(sb, "jobs");
    state.runs = asList(exps, "runs", "experiments");
    if (!state.activeRun && state.runs.length) {
      state.activeRun = await labApi.getExperiment(state.runs[0].run_id).catch(() => state.runs[0]);
    }
    if (!state.baselineRun) {
      const prodFirst = state.runs.find((r) => r.index_namespace === "prod");
      if (prodFirst) state.baselineRun = prodFirst;
    }
    const series = [];
    const prodPts = mapPoints(prodTrend);
    if (prodPts.length) series.push({ name: "prod (基线)", points: prodPts });
    if (expTrend) {
      const expPts = mapPoints(expTrend);
      if (expPts.length) series.push({ name: `${state.namespace} (实验)`, points: expPts });
    }
    state.trendSeries = series;
    scheduleJobPoll();
    render();
  } catch (err) {
    showToast(`加载检索调参面板失败: ${err.message}`, "error");
  }
}

function scheduleJobPoll() {
  const hasActive = state.jobs.some((j) => j.status === "queued" || j.status === "running");
  if (hasActive && !state.pollId) {
    state.pollId = window.setInterval(async () => {
      const sb = await labApi.listSandboxes().catch(() => null);
      if (!sb) return;
      state.namespaces = asList(sb, "namespaces");
      state.jobs = asList(sb, "jobs");
      const slot = state.root?.querySelector("[data-jobs-slot]");
      if (slot) slot.innerHTML = renderJobsBannerHtml();
      if (!state.jobs.some((j) => j.status === "queued" || j.status === "running")) {
        window.clearInterval(state.pollId);
        state.pollId = null;
        refreshData({ preserveCfg: true });
      }
    }, 3000);
  }
}

function buildConfigOverride() {
  const params = readParams(state.root);
  state.cfg = { ...state.cfg, ...params };
  return params;
}

async function handleRunEval() {
  const configOverride = buildConfigOverride();
  state.busy = true;
  render();
  try {
    const res = await labApi.runRetrieval({
      index_namespace: state.namespace,
      config_override: configOverride,
      k_list: parseKList(state.kList),
      tag: state.tag,
      experiment_group: state.group,
      only_ready: state.onlyReady,
      only_retrieval_eligible: state.onlyRetEligible,
      concurrency: Math.max(1, Math.min(16, Number(state.concurrency) || 1)),
    });
    state.activeRun = res;
    if (state.namespace === "prod" && !state.baselineRun) state.baselineRun = res;
    showToast("纯检索评测完成", "success");
    await refreshData({ preserveCfg: true });
  } catch (err) {
    showToast(`运行评测失败: ${err.message}`, "error");
  } finally {
    state.busy = false;
    render();
  }
}

async function handleSubmitSweep() {
  const values = parseSweepValues(state.sweepParam, state.sweepVals);
  if (!values || !values.length) return showToast("请输入有效的扫描候选值列表", "error");
  const baseConfig = buildConfigOverride();
  state.busy = true;
  render();
  try {
    const res = await labApi.sweepRetrieval({
      index_namespace: state.namespace,
      vary_param: state.sweepParam,
      values,
      base_config: baseConfig,
      k_list: parseKList(state.kList),
      experiment_group: state.group,
      only_ready: state.onlyReady,
      only_retrieval_eligible: state.onlyRetEligible,
      concurrency: Math.max(1, Math.min(16, Number(state.concurrency) || 1)),
    });
    const runs = asList(res, "runs");
    if (runs.length) state.activeRun = runs[runs.length - 1];
    showToast(`控制变量扫描完成 (${runs.length} 组)`, "success");
    await refreshData({ preserveCfg: true });
  } catch (err) {
    showToast(`扫描失败: ${err.message}`, "error");
  } finally {
    state.busy = false;
    render();
  }
}

async function handleTestRerank() {
  state.cfg = { ...state.cfg, ...readParams(state.root) };
  const apiKey = state.root.querySelector("[data-rr-key]")?.value?.trim() || "";
  try {
    const res = await labApi.testRerank({
      rerank_mode: state.cfg.rerank_mode || "api",
      rerank_api_provider: state.cfg.rerank_api_provider || "siliconflow",
      rerank_api_url: state.cfg.rerank_api_url || "",
      rerank_model: state.cfg.rerank_model || "BAAI/bge-reranker-v2-m3",
      rerank_api_timeout: state.cfg.rerank_api_timeout || 30,
      rerank_api_key: apiKey,
    });
    state.rerankTestInfo = `✅ 连通 (${res.mode}) · 耗时 ${res.elapsed_ms}ms · scores=${JSON.stringify(res.scores)}`;
    showToast("精排连通性测试成功", "success");
    render();
  } catch (err) {
    state.rerankTestInfo = `❌ 失败: ${err.message}`;
    showToast(`精排测试失败: ${err.message}`, "error");
    render();
  }
}

async function handleSubmitSandbox() {
  const q = (k) => state.root.querySelector(`[data-sb="${k}"]`)?.value?.trim();
  const slug = q("slug");
  if (!slug) return showToast("请输入沙箱 Slug", "error");
  const selectedModel = q("model-select");
  const embeddingModel = selectedModel === "__custom__" ? q("model-custom") : selectedModel;
  if (!embeddingModel) return showToast("请选择或输入 Embedding 模型", "error");
  try {
    await labApi.buildSandbox({
      slug,
      embedding_model: embeddingModel,
      chunk_params: { target_chars: Number(q("target")), max_chars: Number(q("max")), min_chars: Number(q("min")), tail_merge_chars: Number(q("tail")) },
    });
    toggleModal("sb", false);
    showToast(`沙箱 exp_${slug} 已加入构建队列`, "success");
    await refreshData({ preserveCfg: true });
  } catch (err) {
    showToast(`创建沙箱失败: ${err.message}`, "error");
  }
}

async function handleApplyProd() {
  const errEl = state.root.querySelector("[data-apply-err]");
  const runId = state.activeRun?.run_id;
  if (!runId) return;
  try {
    await labApi.applyProd(runId);
    toggleModal("apply", false);
    showToast("已一键应用至线上全局配置并热重载", "success");
    state.onApplied?.();
  } catch (err) {
    errEl.textContent = err.message;
    errEl.classList.remove("hidden");
  }
}

async function handleDeleteRun() {
  const runId = state.activeRun?.run_id;
  if (!runId || !window.confirm(`确认删除实验记录 ${runId}？`)) return;
  try {
    await labApi.deleteExperiment(runId);
    state.activeRun = null;
    showToast("实验记录已删除", "success");
    await refreshData({ preserveCfg: true });
  } catch (err) {
    showToast(`删除失败: ${err.message}`, "error");
  }
}

function bindEvents(root) {
  root.addEventListener("click", async (e) => {
    const act = e.target.closest("[data-action]")?.dataset.action;
    const close = e.target.closest("[data-close]")?.dataset.close;
    if (close) return toggleModal(close, false);
    if (!act) return;
    if (act === "ns-prod") { state.namespace = "prod"; await refreshData({ preserveCfg: true }); }
    if (act === "del-sb" && state.namespace !== "prod") {
      await labApi.deleteSandbox(state.namespace).then(() => { state.namespace = "prod"; showToast("已发起删除沙箱", "success"); refreshData({ preserveCfg: true }); }).catch((err) => showToast(err.message, "error"));
    }
    if (act === "new-sb") toggleModal("sb", true);
    if (act === "open-apply") {
      toggleModal("apply", true);
      root.querySelector("[data-apply-id]").textContent = state.activeRun?.run_id || "-";
      root.querySelector("[data-apply-err]").classList.add("hidden");
    }
    if (act === "run-eval") handleRunEval();
    if (act === "submit-sb") handleSubmitSandbox();
    if (act === "submit-sweep") handleSubmitSweep();
    if (act === "submit-apply") handleApplyProd();
    if (act === "test-rerank") handleTestRerank();
    if (act === "del-run") handleDeleteRun();
    if (act === "load-cfg" && state.activeRun?.retrieval_params) {
      state.cfg = { ...state.cfg, ...state.activeRun.retrieval_params };
      showToast("已回填该报告参数到调参面板", "success");
      render();
    }
  });
  root.addEventListener("change", (e) => {
    const t = e.target;
    if (t.dataset.action === "ns-exp" && t.value) { state.namespace = t.value; refreshData({ preserveCfg: true }); }
    if (t.dataset.sb === "model-select") {
      const customEl = root.querySelector('[data-sb="model-custom"]');
      if (customEl) {
        const isCustom = t.value === "__custom__";
        customEl.classList.toggle("hidden", !isCustom);
        if (isCustom) customEl.focus();
      }
    }
    if (t.dataset.param === "rerank_mode") { root.querySelector("[data-rr-api]")?.classList.toggle("hidden", t.value !== "api"); }
    if (t.dataset.sw === "param") {
      state.sweepParam = t.value;
      const found = SWEEP_PARAMS.find(([k]) => k === t.value);
      if (found) { state.sweepVals = found[2]; root.querySelector('[data-sw="values"]').value = found[2]; }
    }
    if (t.dataset.sw === "values") state.sweepVals = t.value;
    if (t.dataset.ctrl === "kList") state.kList = t.value;
    if (t.dataset.ctrl === "concurrency") state.concurrency = Math.max(1, Math.min(16, Number(t.value) || 1));
    if (t.dataset.ctrl === "tag") state.tag = t.value;
    if (t.dataset.ctrl === "group") state.group = t.value;
    if (t.dataset.ctrl === "onlyReady") state.onlyReady = t.checked;
    if (t.dataset.ctrl === "onlyRetEligible") state.onlyRetEligible = t.checked;
    if (t.dataset.ctrl === "showAllItems") { state.showAllItems = t.checked; render(); }
    if (t.dataset.ctrl === "activeRun") selectRun(t.value);
    if (t.dataset.ctrl === "baseRun") { state.baselineRun = state.runs.find((r) => r.run_id === t.value) || null; render(); }
  });
}

export function initRetrievalLab(root, { onApplied } = {}) {
  state.root = root;
  state.onApplied = onApplied;
  bindEvents(root);
  render();
}

export function loadRetrievalLab() {
  refreshData();
}
