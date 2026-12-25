import { api } from "./api.js";
import { initChatView } from "./chat_view.js";
import { initEvalView } from "./eval_view.js";
import { initEvalLabView, loadActiveLabSubTab } from "./eval_lab_view.js";
import { initEvolutionView, loadEvolutionView } from "./evolution_view.js";
import { initFeedbackView, refreshBadcases, refreshGoldenQA } from "./feedback_view.js";
import { initIngestionView, loadIngestionWorkbench } from "./ingestion_view.js";
import { initReleasesModal } from "./releases_modal.js";
import { initRetrievalConfigModal } from "./retrieval_config.js";

export async function checkHealth() {
  const pill = document.getElementById("health-pill");
  const packPill = document.getElementById("pack-identity-pill");
  try {
    const [data, rel] = await Promise.all([
      api.fetchHealth(),
      api.fetchChatRelease().catch(() => null),
    ]);
    const backend = data?.vector_backend || "pgvector";
    const rev = data?.loaded_revision != null ? `rev #${data.loaded_revision}` : "";
    const parts = ["ONLINE", backend, rev].filter(Boolean);
    pill.textContent = parts.join(" · ");
    pill.className = "health-pill ok";

    if (packPill) {
      const pid = rel?.project_id || data?.project_id || "default";
      const ver = rel?.pack_version || data?.pack_version || "unpacked";
      const activeId = rel?.active_release?.active_release_id || data?.active_release_id || "draft";
      packPill.textContent = `${pid} · v${ver} · release:${activeId}`;
    }
  } catch {
    pill.textContent = "OFFLINE";
    pill.className = "health-pill err";
    if (packPill) packPill.textContent = "PACK: offline";
  }
}

function applyChatOnlyModeIfNeeded() {
  const path = (window.location.pathname || "").replace(/\/+$/, "");
  if (path !== "/chat") return false;
  document.querySelectorAll(".nav-tab[data-tab]").forEach((btn) => {
    if (btn.dataset.tab !== "chat") btn.style.display = "none";
  });
  const relBtn = document.getElementById("open-releases-btn");
  if (relBtn) relBtn.style.display = "none";
  const cfgBtn = document.getElementById("open-retrieval-cfg-btn");
  if (cfgBtn) cfgBtn.style.display = "none";
  const saveEnvBtn = document.getElementById("chat-save-env-btn");
  if (saveEnvBtn) saveEnvBtn.style.display = "none";
  return true;
}

function switchTab(tabName) {
  document.querySelectorAll(".nav-tab[data-tab]").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.tab === tabName);
  });
  document.querySelectorAll(".tab-panel").forEach((panel) => {
    panel.classList.toggle("active", panel.id === `tab-${tabName}`);
  });

  if (tabName !== "chat") {
    document.getElementById("evidence-drawer")?.classList.remove("open");
  }

  if (tabName === "ingestion") {
    loadIngestionWorkbench();
  } else if (tabName === "eval") {
    loadActiveLabSubTab();
  } else if (tabName === "feedback") {
    refreshBadcases();
    refreshGoldenQA();
  } else if (tabName === "evolution") {
    loadEvolutionView();
  }
}

function initTabs() {
  document.querySelectorAll(".nav-tab[data-tab]").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });
}

document.addEventListener("DOMContentLoaded", () => {
  const isChatOnly = applyChatOnlyModeIfNeeded();
  initTabs();
  initChatView();
  if (!isChatOnly) {
    initIngestionView({ onKbUpdated: checkHealth });
    initEvalView();
    initEvalLabView({ onApplied: checkHealth });
    initFeedbackView();
    initEvolutionView();
    initReleasesModal({ onUpdated: checkHealth });
    initRetrievalConfigModal();
  }
  checkHealth();
});
