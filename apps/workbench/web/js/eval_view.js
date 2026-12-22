import { api, escapeHtml, formatMs, formatPct, showToast } from "./api.js";
import { getChatLlmConfig } from "./chat_view.js";

const POLL_INTERVAL_MS = 2000;

const state = {
  runs: [],
  activeReport: null,
  delta: null,
  pollTimer: null,
  onlyFailedFilter: false,
};

function stopPolling() {
  if (state.pollTimer) {
    window.clearTimeout(state.pollTimer);
    state.pollTimer = null;
  }
}

function readTestedLlmConfig() {
  const chatCfg = getChatLlmConfig();
  const provider = document.getElementById("eval-provider").value;
  const model = document.getElementById("eval-model").value.trim();
  const apiKey = document.getElementById("eval-api-key").value.trim() || chatCfg.api_key;
  const baseUrl = document.getElementById("eval-base-url").value.trim();
  return {
    provider,
    model,
    api_key: apiKey,
    base_url: baseUrl,
    temperature: 0.1,
    max_tokens: 2048,
    timeout_sec: 60.0,
  };
}

function readJudgeLlmConfig() {
  if (!document.getElementById("eval-enable-judge").checked) return null;
  const chatCfg = getChatLlmConfig();
  return {
    provider: document.getElementById("judge-provider").value,
    model: document.getElementById("judge-model").value.trim(),
    api_key: document.getElementById("judge-api-key").value.trim() || chatCfg.api_key,
    base_url: document.getElementById("judge-base-url").value.trim(),
    temperature: 0.0,
    max_tokens: 1024,
    timeout_sec: 60.0,
  };
}

function formatDeltaPct(val, invertGood = false) {
  if (val == null || Number.isNaN(Number(val))) return "";
  const pct = (Number(val) * 100).toFixed(1);
  const sign = Number(val) >= 0 ? "+" : "";
  const isGood = invertGood ? Number(val) <= 0 : Number(val) >= 0;
  const color = isGood ? "var(--success)" : "var(--danger)";
  return `<span style="color:${color};margin-left:6px;">(${sign}${pct}%)</span>`;
}

function formatSignedMs(val) {
  if (val == null || Number.isNaN(Number(val))) return "";
  const n = Number(val);
  const sign = n >= 0 ? "+" : "-";
  return `${sign}${formatMs(Math.abs(n))}`;
}

function formatDeltaMs(val, invertGood = true) {
  if (val == null || Number.isNaN(Number(val))) return "";
  const n = Number(val);
  const isGood = invertGood ? n <= 0 : n >= 0;
  const color = isGood ? "var(--success)" : "var(--danger)";
  return `<span style="color:${color};margin-left:6px;">(${formatSignedMs(n)})</span>`;
}

function formatSignedInt(val) {
  if (val == null || Number.isNaN(Number(val))) return "";
  const n = Math.round(Number(val));
  const sign = n >= 0 ? "+" : "-";
  return `${sign}${Math.abs(n).toLocaleString()}`;
}

function formatDeltaInt(val, invertGood = true) {
  if (val == null || Number.isNaN(Number(val))) return "";
  const n = Number(val);
  const isGood = invertGood ? n <= 0 : n >= 0;
  const color = isGood ? "var(--success)" : "var(--danger)";
  return `<span style="color:${color};margin-left:6px;">(${formatSignedInt(n)})</span>`;
}

function renderKpiCards(summary, delta) {
  const container = document.getElementById("eval-kpi-grid");
  if (!summary) {
    container.innerHTML = "";
    return;
  }
  const totalTok = (summary.total_prompt_tokens || 0) + (summary.total_completion_tokens || 0);
  const cards = [
    {
      label: "双层拒答准确率",
      val: `${formatPct(summary.overall_refusal_accuracy)}${formatDeltaPct(delta?.overall_refusal_accuracy_delta)}`,
      sub: `硬拒 ${formatPct(summary.hard_refusal_accuracy)} · 语义 ${formatPct(summary.semantic_refusal_accuracy)}`,
    },
    {
      label: "可答题误拒率",
      val: `${formatPct(summary.false_refusal_rate)}${formatDeltaPct(delta?.false_refusal_rate_delta, true)}`,
      sub: `异常数 ${summary.error_count || 0}`,
    },
    {
      label: "溯源合规率",
      val: `${formatPct(summary.citation_compliance_rate)}${formatDeltaPct(delta?.citation_compliance_rate_delta)}`,
      sub: `完成 ${summary.completed_items}/${summary.total_items}`,
    },
    {
      label: "越界幻觉率",
      val: `${formatPct(summary.citation_hallucination_rate)}${formatDeltaPct(delta?.citation_hallucination_rate_delta, true)}`,
      sub: "引用超出检索编号比例",
    },
    {
      label: "平均耗时 / TTFT",
      val: `${formatMs(summary.avg_total_ms)}${formatDeltaMs(delta?.avg_total_ms_delta)}`,
      sub: delta
        ? `TTFT ${formatMs(summary.avg_ttft_ms)} (${formatSignedMs(delta.avg_ttft_ms_delta)}) · 检索 ${formatMs(summary.avg_retrieval_ms)} (${formatSignedMs(delta.avg_retrieval_ms_delta)})`
        : `TTFT ${formatMs(summary.avg_ttft_ms)} · 检索 ${formatMs(summary.avg_retrieval_ms)}`,
    },
    {
      label: "Token 消耗",
      val: `${totalTok.toLocaleString()}${formatDeltaInt(delta?.total_tokens_delta)}`,
      sub: delta
        ? `Prompt ${summary.total_prompt_tokens} (${formatSignedInt(delta.total_prompt_tokens_delta)}) / Comp ${summary.total_completion_tokens} (${formatSignedInt(delta.total_completion_tokens_delta)})`
        : `Prompt ${summary.total_prompt_tokens} / Comp ${summary.total_completion_tokens}`,
    },
  ];
  if (summary.avg_faithfulness != null || summary.avg_coverage != null) {
    cards.push({
      label: "Judge 忠实度 / 覆盖率",
      val: `${formatPct(summary.avg_faithfulness)} / ${formatPct(summary.avg_coverage)}`,
      sub: `Δ 忠实 ${formatDeltaPct(delta?.avg_faithfulness_delta)}`,
    });
  }
  container.innerHTML = cards.map((c) => `
    <div class="kpi-card">
      <div class="kpi-label">${escapeHtml(c.label)}</div>
      <div class="kpi-value">${c.val}</div>
      <div class="kpi-sub">${escapeHtml(c.sub)}</div>
    </div>`).join("");
}

function renderBuckets(buckets) {
  const el = document.getElementById("eval-buckets");
  if (!buckets || buckets.length === 0) {
    el.innerHTML = `<div class="muted small">暂无分桶指标</div>`;
    return;
  }
  const rows = buckets.map((b) => `
    <tr>
      <td class="mono">${escapeHtml(b.bucket)}</td>
      <td class="mono">${b.count}</td>
      <td class="mono">${formatPct(b.refusal_accuracy)}</td>
      <td class="mono">${formatPct(b.citation_compliance_rate)}</td>
      <td class="mono">${b.avg_faithfulness == null ? "-" : formatPct(b.avg_faithfulness)}</td>
      <td class="mono">${b.avg_coverage == null ? "-" : formatPct(b.avg_coverage)}</td>
    </tr>`).join("");
  el.innerHTML = `
    <table class="data-table">
      <thead><tr><th>分桶 (Bucket)</th><th>题数</th><th>拒答准确</th><th>溯源合规</th><th>忠实度</th><th>覆盖率</th></tr></thead>
      <tbody>${rows}</tbody>
    </table>`;
}

function renderItemRow(item) {
  const isBad = !item.refusal_correct || (item.invalid_citations?.length > 0) || Boolean(item.error);
  const statusBadge = item.error
    ? `<span class="badge badge-stale">ERR</span>`
    : (isBad ? `<span class="badge badge-pending">FAIL</span>` : `<span class="badge badge-active">PASS</span>`);
  const invalidStr = item.invalid_citations?.length ? `[${item.invalid_citations.join(",")}]` : "-";
  return `
    <tr>
      <td class="mono">${escapeHtml(item.id)}</td>
      <td>${statusBadge}</td>
      <td class="mono small">${escapeHtml(item.category)}</td>
      <td>
        <div>${escapeHtml(item.question)}</div>
        <details class="collapsible-box" style="margin-top:6px;">
          <summary><span>展开回答与明细</span><span class="mono small">${formatMs(item.total_ms)} · top1=${Number(item.top1_score || 0).toFixed(3)}</span></summary>
          <div class="collapsible-body">
            <div><strong>预期行为:</strong> ${escapeHtml(item.expected_behavior)} | <strong>拒答阶段:</strong> ${escapeHtml(item.refusal_stage)}</div>
            ${item.error ? `<div style="color:var(--danger)"><strong>Error:</strong> ${escapeHtml(item.error)}</div>` : ""}
            ${item.judge_reason ? `<div><strong>Judge:</strong> ${escapeHtml(item.judge_reason)}</div>` : ""}
            <div style="margin-top:6px;"><strong>模型回答:</strong>\n${escapeHtml(item.answer || "(空)")}</div>
          </div>
        </details>
      </td>
      <td class="mono small">${escapeHtml(item.expected_behavior)} / ${item.predicted_refused ? "refused" : "answered"}</td>
      <td class="mono small">${formatPct(item.citation_valid_rate)} (${escapeHtml(invalidStr)})</td>
    </tr>`;
}

function renderReport(report) {
  state.activeReport = report;
  const barEl = document.getElementById("eval-progress-fill");
  const statusEl = document.getElementById("eval-run-status");
  if (!report) {
    barEl.style.width = "0%";
    statusEl.textContent = "尚未选择评测任务";
    renderKpiCards(null, null);
    renderBuckets([]);
    document.getElementById("eval-items-tbody").innerHTML = "";
    return;
  }
  const total = report.summary?.total_items || 0;
  const done = report.summary?.completed_items || 0;
  const pct = total > 0 ? Math.min(100, Math.round((done / total) * 100)) : 0;
  barEl.style.width = `${pct}%`;
  statusEl.textContent = `Run ${report.run_id} · ${report.status} · ${done}/${total} (${pct}%) · mode=${report.mode}`;

  renderKpiCards(report.summary, state.delta);
  renderBuckets(report.summary?.buckets || []);

  const items = (report.items || []).filter((it) => {
    if (!state.onlyFailedFilter) return true;
    return !it.refusal_correct || (it.invalid_citations?.length > 0) || Boolean(it.error);
  });
  document.getElementById("eval-items-tbody").innerHTML = items.map(renderItemRow).join("")
    || `<tr><td colspan="6" class="muted">暂无题目明细</td></tr>`;
}

async function pollRun(runId) {
  stopPolling();
  try {
    const report = await api.fetchEvalRun(runId);
    renderReport(report);
    if (report.status === "running") {
      state.pollTimer = window.setTimeout(() => pollRun(runId), POLL_INTERVAL_MS);
    } else {
      await loadRunList(runId);
      showToast(`评测 ${runId} 状态: ${report.status}`, report.status === "completed" ? "success" : "error");
    }
  } catch (err) {
    showToast(`轮询评测状态失败: ${err.message}`, "error");
  }
}

export async function loadRunList(selectRunId = "") {
  try {
    const raw = await api.fetchEvalRuns();
    const runs = Array.isArray(raw) ? raw : (raw?.items || raw?.runs || []);
    state.runs = runs;
    const runSel = document.getElementById("eval-run-select");
    const baseSel = document.getElementById("eval-baseline-select");
    const options = runs.map((r) => {
      const id = r.run_id || r.id;
      const model = r.llm_config_safe?.model || "";
      return `<option value="${escapeHtml(id)}">${escapeHtml(id)} (${escapeHtml(r.status || "")} ${escapeHtml(model)})</option>`;
    }).join("");
    runSel.innerHTML = `<option value="">-- 选择历史评测 --</option>${options}`;
    baseSel.innerHTML = `<option value="">-- 选择基线 Run --</option>${options}`;
    const targetId = selectRunId || runs[0]?.run_id || "";
    if (targetId) {
      runSel.value = targetId;
      const report = await api.fetchEvalRun(targetId);
      renderReport(report);
      if (report.status === "running") pollRun(targetId);
    }
  } catch (err) {
    showToast(`加载评测列表失败: ${err.message}`, "error");
  }
}

async function handleStartEval() {
  const limitRaw = document.getElementById("eval-limit").value.trim();
  const payload = {
    llm: readTestedLlmConfig(),
    judge_llm: readJudgeLlmConfig(),
    enable_judge: document.getElementById("eval-enable-judge").checked,
    mode: document.getElementById("eval-mode").value,
    only_conflict_and_refusal: document.getElementById("eval-only-subset").checked,
    limit: limitRaw ? Number(limitRaw) : null,
    concurrency: Number(document.getElementById("eval-concurrency").value || 4),
    resume_run_id: document.getElementById("eval-resume-id").value.trim(),
  };
  try {
    state.delta = null;
    const report = await api.startEvalRun(payload);
    showToast(`已启动评测任务 ${report.run_id}`, "success");
    renderReport(report);
    pollRun(report.run_id);
  } catch (err) {
    showToast(`启动评测失败: ${err.message}`, "error");
  }
}

async function handleCompareBaseline() {
  const baselineId = document.getElementById("eval-baseline-select").value;
  const targetId = state.activeReport?.run_id || document.getElementById("eval-run-select").value;
  if (!baselineId || !targetId) {
    showToast("请先选择基线 Run 与当前目标 Run", "error");
    return;
  }
  try {
    state.delta = await api.compareEvalRuns(baselineId, targetId);
    renderReport(state.activeReport);
    showToast("已完成基线 Δ 对比", "success");
  } catch (err) {
    showToast(`基线对比失败: ${err.message}`, "error");
  }
}

function syncFromChatConfig() {
  const cfg = getChatLlmConfig();
  document.getElementById("eval-provider").value = cfg.provider;
  document.getElementById("eval-model").value = cfg.model;
  document.getElementById("eval-api-key").value = cfg.api_key;
  document.getElementById("eval-base-url").value = cfg.base_url;
  showToast("已同步问答栏 LLM 配置", "info");
}

export function initEvalView() {
  syncFromChatConfig();
  document.getElementById("eval-sync-chat-btn").addEventListener("click", syncFromChatConfig);
  document.getElementById("eval-start-btn").addEventListener("click", handleStartEval);
  document.getElementById("eval-refresh-btn").addEventListener("click", () => loadRunList(state.activeReport?.run_id || ""));
  document.getElementById("eval-compare-btn").addEventListener("click", handleCompareBaseline);
  document.getElementById("eval-enable-judge").addEventListener("change", (e) => {
    document.getElementById("judge-config-box").classList.toggle("hidden", !e.target.checked);
  });
  document.getElementById("eval-only-failed").addEventListener("change", (e) => {
    state.onlyFailedFilter = e.target.checked;
    renderReport(state.activeReport);
  });
  document.getElementById("eval-run-select").addEventListener("change", (e) => {
    state.delta = null;
    if (e.target.value) pollRun(e.target.value);
  });
}
