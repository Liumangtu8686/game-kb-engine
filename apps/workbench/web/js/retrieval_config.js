import { api, showToast } from "./api.js";

let latestConfig = null;

function fillRetrievalForm(cfg) {
  latestConfig = cfg;
  document.getElementById("rc-embedding-model").value = cfg.embedding_model ?? "BAAI/bge-m3";
  document.getElementById("rc-top-k").value = cfg.top_k ?? 5;
  document.getElementById("rc-min-score").value = cfg.min_score ?? 0.03;
  document.getElementById("rc-refusal-threshold").value = cfg.refusal_top1_threshold ?? 0.3;
  document.getElementById("rc-enable-dense").checked = Boolean(cfg.enable_dense);
  document.getElementById("rc-dense-top-n").value = cfg.dense_top_n ?? 15;
  document.getElementById("rc-enable-bm25").checked = Boolean(cfg.enable_bm25);
  document.getElementById("rc-bm25-top-n").value = cfg.bm25_top_n ?? 20;
  document.getElementById("rc-enable-rrf").checked = Boolean(cfg.enable_rrf);
  document.getElementById("rc-rrf-k").value = cfg.rrf_k ?? 60;
  document.getElementById("rc-enable-rerank").checked = Boolean(cfg.enable_rerank);
  document.getElementById("rc-rerank-top-n").value = cfg.rerank_top_n ?? 15;
  document.getElementById("rc-rerank-mode").value = cfg.rerank_mode ?? "api";
  document.getElementById("rc-rerank-provider").value = cfg.rerank_api_provider ?? "siliconflow";
  document.getElementById("rc-rerank-model").value = cfg.rerank_model ?? "BAAI/bge-reranker-v2-m3";
  document.getElementById("rc-expand").value = cfg.expand ?? "auto";
  document.getElementById("rc-budget").value = cfg.budget ?? 8000;
  document.getElementById("rc-max-chunks").value = cfg.max_chunks_per_doc ?? 2;
  document.getElementById("rc-dedup-parent").checked = Boolean(cfg.dedup_parent);
}

function readRetrievalForm() {
  const base = latestConfig ? { ...latestConfig } : {};
  delete base.updated_at;
  return {
    ...base,
    embedding_model: document.getElementById("rc-embedding-model").value.trim(),
    top_k: Number(document.getElementById("rc-top-k").value || 5),
    min_score: Number(document.getElementById("rc-min-score").value || 0),
    refusal_top1_threshold: Number(document.getElementById("rc-refusal-threshold").value || 0.3),
    enable_dense: document.getElementById("rc-enable-dense").checked,
    dense_top_n: Number(document.getElementById("rc-dense-top-n").value || 15),
    enable_bm25: document.getElementById("rc-enable-bm25").checked,
    bm25_top_n: Number(document.getElementById("rc-bm25-top-n").value || 20),
    enable_rrf: document.getElementById("rc-enable-rrf").checked,
    rrf_k: Number(document.getElementById("rc-rrf-k").value || 60),
    enable_rerank: document.getElementById("rc-enable-rerank").checked,
    rerank_top_n: Number(document.getElementById("rc-rerank-top-n").value || 15),
    rerank_mode: document.getElementById("rc-rerank-mode").value,
    rerank_api_provider: document.getElementById("rc-rerank-provider").value.trim(),
    rerank_model: document.getElementById("rc-rerank-model").value.trim(),
    expand: document.getElementById("rc-expand").value,
    budget: Number(document.getElementById("rc-budget").value || 8000),
    max_chunks_per_doc: Number(document.getElementById("rc-max-chunks").value || 0),
    dedup_parent: document.getElementById("rc-dedup-parent").checked,
  };
}

async function openRetrievalModal() {
  try {
    const cfg = await api.fetchRetrievalConfig();
    fillRetrievalForm(cfg);
    document.getElementById("retrieval-cfg-modal").classList.add("open");
  } catch (err) {
    showToast(`加载检索配置失败：${err.message}`, true);
  }
}

function closeRetrievalModal() {
  document.getElementById("retrieval-cfg-modal").classList.remove("open");
}

async function saveRetrievalConfig() {
  try {
    const updated = await api.updateRetrievalConfig(readRetrievalForm());
    fillRetrievalForm(updated);
    closeRetrievalModal();
    showToast("全局检索配置已保存并固定（Codex / LLM 共用）", false);
  } catch (err) {
    showToast(`保存失败：${err.message}`, true);
  }
}

async function resetRetrievalConfig() {
  try {
    const reset = await api.resetRetrievalConfig();
    fillRetrievalForm(reset);
    showToast("已恢复生产级默认检索配置", false);
  } catch (err) {
    showToast(`重置失败：${err.message}`, true);
  }
}

export function initRetrievalConfigModal() {
  document.getElementById("open-retrieval-cfg-btn").addEventListener("click", openRetrievalModal);
  document.getElementById("rc-cancel-btn").addEventListener("click", closeRetrievalModal);
  document.getElementById("rc-save-btn").addEventListener("click", saveRetrievalConfig);
  document.getElementById("rc-reset-btn").addEventListener("click", resetRetrievalConfig);
}
