/** 纯检索调参：参数摘要条、8 项 KPI 卡、多 K 对照、按题型分析与逐题/Badcase 下钻。 */
import { escapeHtml, formatMs } from "./api.js";
import { deltaBadge, pickMetric } from "./eval_lab_charts.js";

const fmtPct = (v) => (v == null || Number.isNaN(Number(v)) ? "-" : `${(Number(v) * 100).toFixed(2)}%`);
const fmt4 = (v) => (v == null || Number.isNaN(Number(v)) ? "-" : Number(v).toFixed(4));

export function primaryKOf(run) {
  return Number(run?.retrieval_params?.top_k) || 5;
}

export function metricsOf(run) {
  const k = primaryKOf(run);
  const bk = run?.by_k?.[String(k)] || run?.by_k?.[k] || {};
  const m = run?.summary || run?.metrics || run || {};
  return {
    k,
    recall: pickMetric(bk, "recall") ?? pickMetric(m, "recall"),
    precision: pickMetric(bk, "precision") ?? pickMetric(m, "precision"),
    hit: pickMetric(bk, "hit_rate") ?? pickMetric(m, "hit_rate"),
    mrr: pickMetric(bk, "mrr") ?? pickMetric(m, "mrr"),
    headingHit: pickMetric(bk, "heading_hit") ?? pickMetric(m, "heading_hit"),
    headingRecall: pickMetric(bk, "heading_recall") ?? pickMetric(m, "heading_recall"),
    expandHit: pickMetric(m, "expand_heading_hit") ?? pickMetric(bk, "expand_heading_hit"),
    expandRecall: pickMetric(m, "expand_heading_recall") ?? pickMetric(bk, "expand_heading_recall"),
    multiDocAll: pickMetric(bk, "multi_doc_all_hit") ?? pickMetric(m, "multi_doc_all_hit"),
    multiDocCount: pickMetric(m, "multi_doc_count") ?? 0,
    latency: pickMetric(m, "avg_latency_ms", "latency_avg_ms", "avg_ms"),
    p50: pickMetric(m, "p50_latency_ms"),
    p95: pickMetric(m, "p95_latency_ms"),
  };
}

export function renderParamsSummary(run) {
  if (!run) return "";
  const p = run.retrieval_params || {};
  const s = run.summary || {};
  const rerankTxt = p.enable_rerank === false ? "关" : `开(${p.rerank_mode || "api"}:${p.rerank_model || "-"})`;
  const pills = [
    ["标签", run.tag || run.run_id?.slice(0, 10), "blue"],
    ["空间", run.index_namespace || "prod", ""],
    ["模型", run.embedding_model || "-", ""],
    ["管线", `Dense:${p.enable_dense === false ? "关" : "开"} | BM25:${p.enable_bm25 === false ? "关" : "开"} | RRF:${p.enable_rrf === false ? "线性" : `k=${p.rrf_k ?? 60}`} | Rerank:${rerankTxt}`, ""],
    ["后处理", `Top-${p.top_k ?? 5} | min=${p.min_score ?? 0.03} | dedup=${p.dedup_parent === false ? "关" : "开"} | docCap=${p.max_chunks_per_doc ?? 2} | expand=${p.expand || "auto"} | budget=${p.budget ?? 8000}`, ""],
    ["跳过仅LLM拒答题", `${s.skipped_llm_only ?? 0} 条`, ""],
    ["Badcase", `${s.badcase_count ?? (run.badcases || []).length} 条`, (s.badcase_count ?? 0) > 0 ? "warn" : "ok"],
  ];
  return `<div class="lab-summary-strip">${pills.map(([k, v, cls]) => `<span class="lab-pill ${cls}"><b>${escapeHtml(k)}:</b> ${escapeHtml(String(v))}</span>`).join("")}</div>`;
}

function card(title, value, badge, sub = "") {
  return `<div class="lab-metric"><div class="lab-metric-head"><span class="lab-metric-title">${escapeHtml(title)}</span>${badge}</div>
    <div class="lab-metric-value">${value}</div>${sub ? `<div class="small muted mono">${escapeHtml(sub)}</div>` : ""}</div>`;
}

export function renderMetricCards(run, baseline) {
  if (!run) return `<div class="lab-empty">尚无评测结果，点击「运行纯检索评测」或从历史下拉选择</div>`;
  const cur = metricsOf(run);
  const base = baseline ? metricsOf(baseline) : {};
  const sep = run.score_separation || {};
  const sepVal = sep.answerable_count
    ? `${fmt4(sep.answerable_top1_mean)} vs ${sep.refuse_count ? fmt4(sep.refuse_top1_mean) : "-"}`
    : "-";
  const sepSub = sep.answerable_count
    ? `可答 P10=${fmt4(sep.answerable_top1_p10)} | 拒答 P90=${sep.refuse_count ? fmt4(sep.refuse_top1_p90) : "-"} | Gap=${sep.gap_mean != null ? fmt4(sep.gap_mean) : "-"}`
    : "当前样本无拒答对照";
  return `<div class="lab-metric-grid-4">
    ${card(`Recall@${cur.k} (文档召回率)`, fmtPct(cur.recall), deltaBadge(cur.recall, base.recall), `Precision@${cur.k}: ${fmtPct(cur.precision)}`)}
    ${card(`Hit Rate@${cur.k} (文档命中率)`, fmtPct(cur.hit), deltaBadge(cur.hit, base.hit), `Top-${cur.k} 至少命中 1 篇期望文档`)}
    ${card(`MRR@${cur.k} (平均倒数排名)`, fmt4(cur.mrr), deltaBadge(cur.mrr, base.mrr, { digits: 4 }), "越接近 1 表示首个命中越靠前")}
    ${card(`HeadingHit@${cur.k} (章节命中率)`, fmtPct(cur.headingHit), deltaBadge(cur.headingHit, base.headingHit), `HeadingRecall@${cur.k}: ${fmtPct(cur.headingRecall)}`)}
    ${card("ExpandHeadingRecall (展开覆盖)", fmtPct(cur.expandRecall), deltaBadge(cur.expandRecall, base.expandRecall), `ExpandHeadingHit: ${fmtPct(cur.expandHit)}`)}
    ${card(`MultiDocAllHit@${cur.k} (多文档全齐)`, fmtPct(cur.multiDocAll), deltaBadge(cur.multiDocAll, base.multiDocAll), `${cur.multiDocCount} 条多文档题全齐率`)}
    ${card("Top-1 得分分离度 (可答 vs 拒答)", sepVal, `<span class="lab-delta flat">Gap ${sep.gap_mean != null ? fmt4(sep.gap_mean) : "-"}</span>`, sepSub)}
    ${card("单条检索耗时", cur.latency == null ? "-" : formatMs(cur.latency), deltaBadge(cur.latency, base.latency, { digits: 1, higherBetter: false, unit: "ms" }), `P50: ${formatMs(cur.p50)} · P95: ${formatMs(cur.p95)}`)}
  </div>`;
}

export function renderByKTable(run) {
  const byK = run?.by_k || {};
  const keys = Object.keys(byK).sort((a, b) => Number(a) - Number(b));
  if (!keys.length) return `<div class="lab-empty">暂无多 K 统计</div>`;
  const pk = String(primaryKOf(run));
  const rows = keys.map((k) => {
    const r = byK[k] || {};
    return `<tr class="${k === pk ? "lab-row-highlight" : ""}">
      <td class="mono"><b>@${escapeHtml(k)}</b></td><td class="mono">${fmtPct(r.recall)}</td>
      <td class="mono">${fmtPct(r.precision)}</td><td class="mono">${fmtPct(r.hit_rate)}</td>
      <td class="mono">${fmt4(r.mrr)}</td><td class="mono">${fmtPct(r.heading_hit)}</td>
      <td class="mono">${fmtPct(r.multi_doc_all_hit)}</td></tr>`;
  }).join("");
  return `<table class="data-table"><thead><tr><th>K</th><th>Recall@K</th><th>Precision@K</th><th>HitRate@K</th><th>MRR@K</th><th>HeadingHit@K</th><th>多文档全齐</th></tr></thead><tbody>${rows}</tbody></table>`;
}

export function renderByCategoryTable(run) {
  const cats = run?.by_category || {};
  const entries = Object.entries(cats);
  if (!entries.length) return `<div class="lab-empty">暂无题型分类统计</div>`;
  const rows = entries.map(([cat, r]) => `<tr>
    <td>${escapeHtml(cat)}</td><td class="mono">${r.count ?? 0}</td>
    <td class="mono">${fmtPct(r.recall)}</td><td class="mono">${fmtPct(r.hit_rate)}</td>
    <td class="mono">${fmt4(r.mrr)}</td><td class="mono">${fmtPct(r.heading_hit)}</td>
    <td class="mono">${fmtPct(r.expand_heading_recall)}</td></tr>`).join("");
  return `<table class="data-table"><thead><tr><th>类别</th><th>题数</th><th>Recall</th><th>HitRate</th><th>MRR</th><th>HeadingHit</th><th>展开覆盖</th></tr></thead><tbody>${rows}</tbody></table>`;
}

function listCell(v) {
  const arr = Array.isArray(v) ? v : v ? [v] : [];
  return arr.length ? arr.map((x) => `<div class="mono small">${escapeHtml(x)}</div>`).join("") : "-";
}

function itemHitsCell(item) {
  const hits = item.top_hits || item.retrieved_hits || [];
  if (Array.isArray(hits) && hits.length) {
    return hits.slice(0, 5).map((h, idx) => {
      const sc = h.score != null ? `score=${Number(h.score).toFixed(4)}` : "";
      return `<div class="mono small">[${idx + 1}] ${escapeHtml(sc)} ${escapeHtml(h.doc_id || "")} :: ${escapeHtml(h.heading_path || "")}</div>`;
    }).join("");
  }
  return listCell(item.retrieved_docs || item.hit_docs || item.retrieved || []);
}

export function renderBadcases(run, { showAll = false } = {}) {
  if (!run) return "";
  const all = run.items || [];
  const bad = run.badcases || run.failures || [];
  const list = showAll && all.length ? all : bad;
  if (!list.length) return `<div class="lab-empty">${showAll ? "暂无逐题明细" : "无 Badcase 🎉"}</div>`;
  const pk = String(primaryKOf(run));
  const rows = list.map((b) => {
    const pkM = b.per_k?.[pk] || {};
    const recallVal = pkM.recall != null ? fmtPct(pkM.recall) : "-";
    const headVal = pkM.heading_hit != null ? fmtPct(pkM.heading_hit) : "-";
    const detail = escapeHtml(JSON.stringify(b, null, 2));
    return `<tr class="${b.is_badcase ? "lab-row-bad" : ""}">
      <td class="mono">${escapeHtml(b.id || b.question_id)}</td>
      <td><div>${escapeHtml(b.question)}</div><div class="small muted">期望: ${escapeHtml((b.expected_docs || []).join(", ") || "(拒答/无)")}</div>
        <details><summary class="small muted">JSON 下钻</summary><pre class="lab-pre">${detail}</pre></details></td>
      <td>${escapeHtml(b.category || "-")}</td>
      <td class="mono">${recallVal}</td><td class="mono">${headVal}</td>
      <td>${itemHitsCell(b)}</td></tr>`;
  }).join("");
  return `<table class="data-table"><thead><tr><th>ID</th><th>问题 & 期望文档</th><th>分类</th><th>Recall@${pk}</th><th>HeadHit</th><th>实际命中明细</th></tr></thead><tbody>${rows}</tbody></table>`;
}
