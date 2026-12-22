/**
 * 离线评测实验室：全部网络调用集中于此（契约见 docs/SPEC_PHASE3_STAGE_B_UNIFIED.md §7.2）。
 */
import { requestJson } from "./api.js";

const BASE = "/api/eval";

function post(url, body) {
  return requestJson(url, { method: "POST", body: JSON.stringify(body ?? {}) });
}

function qs(params) {
  const sp = new URLSearchParams();
  Object.entries(params || {}).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== "") sp.set(k, v);
  });
  const s = sp.toString();
  return s ? `?${s}` : "";
}

/** 兼容 `[...]` 与 `{items:[...]}` / `{xxx:[...]}` 两类列表响应。 */
export function asList(data, ...keys) {
  if (Array.isArray(data)) return data;
  for (const k of [...keys, "items", "data", "runs", "results"]) {
    if (data && Array.isArray(data[k])) return data[k];
  }
  return [];
}

export const labApi = {
  fetchRetrievalConfig: () => requestJson("/api/config/retrieval"),
  listDatasets: (params) => requestJson(`${BASE}/datasets${qs(params)}`),
  createDatasetItem: (item) => post(`${BASE}/datasets`, item),
  updateDatasetItem: (id, item) =>
    requestJson(`${BASE}/datasets/${encodeURIComponent(id)}`, { method: "PUT", body: JSON.stringify(item) }),
  deleteDatasetItem: (id) =>
    requestJson(`${BASE}/datasets/${encodeURIComponent(id)}`, { method: "DELETE" }),
  validateDatasets: (ns = "prod") => post(`${BASE}/datasets/validate${qs({ index_namespace: ns })}`, {}),
  exportDatasetsUrl: () => `${BASE}/datasets/export`,
  getDocIndex: (ns = "prod") => requestJson(`${BASE}/doc-index${qs({ index_namespace: ns })}`),
  getDocPreview: (docId, ns = "prod") => requestJson(`${BASE}/doc-preview${qs({ doc_id: docId, index_namespace: ns })}`),
  searchPreview: (payload) => post(`${BASE}/search`, payload),
  runRetrieval: (payload) => post(`${BASE}/retrieval/run`, payload),
  sweepRetrieval: (payload) => post(`${BASE}/retrieval/sweep`, payload),
  listSandboxes: () => requestJson(`${BASE}/sandbox`),
  buildSandbox: (payload) => post(`${BASE}/sandbox/build`, payload),
  deleteSandbox: (ns) => requestJson(`${BASE}/sandbox/${encodeURIComponent(ns)}`, { method: "DELETE" }),
  listExperiments: (params) => requestJson(`${BASE}/experiments${qs(params)}`),
  getExperiment: (runId) => requestJson(`${BASE}/experiments/${encodeURIComponent(runId)}`),
  deleteExperiment: (runId) =>
    requestJson(`${BASE}/experiments/${encodeURIComponent(runId)}`, { method: "DELETE" }),
  fetchTrend: (params) => requestJson(`${BASE}/experiments/trend${qs(params)}`),
  testRerank: (payload) => post(`${BASE}/rerank/test`, payload),
  applyProd: (runId) => post(`${BASE}/runs/${encodeURIComponent(runId)}/apply-prod`, {}),
};
