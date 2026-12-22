/** 离线评测实验室主协调器：管理 4 个二级子标签页与懒加载。 */
import { loadRunList } from "./eval_view.js";
import { initDatasetLab, loadDatasetLab } from "./eval_lab_dataset.js";
import { initRetrievalLab, loadRetrievalLab } from "./eval_lab_retrieval.js";
import { initTrendsLab, loadTrendsLab } from "./eval_lab_trends.js";

let activeSub = "retrieval";

function switchSubTab(name) {
  activeSub = name;
  document.querySelectorAll(".lab-subtab[data-lab-tab]").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.labTab === name);
  });
  document.querySelectorAll(".lab-subpanel[data-lab-panel]").forEach((panel) => {
    panel.classList.toggle("active", panel.dataset.labPanel === name);
  });
  loadActiveLabSubTab();
}

export function loadActiveLabSubTab() {
  if (activeSub === "retrieval") loadRetrievalLab();
  else if (activeSub === "dataset") loadDatasetLab();
  else if (activeSub === "e2e") loadRunList();
  else if (activeSub === "trends") loadTrendsLab();
}

export function initEvalLabView({ onApplied } = {}) {
  const retRoot = document.getElementById("lab-retrieval-root");
  const dsRoot = document.getElementById("lab-dataset-root");
  const trRoot = document.getElementById("lab-trends-root");
  const dsBadge = document.getElementById("lab-ds-count-badge");

  if (retRoot) initRetrievalLab(retRoot, { onApplied });
  if (dsRoot) {
    initDatasetLab(dsRoot, {
      onCountChanged: (n) => {
        if (dsBadge) dsBadge.textContent = ` (${n}题)`;
      },
    });
  }
  if (trRoot) initTrendsLab(trRoot);

  document.querySelectorAll(".lab-subtab[data-lab-tab]").forEach((btn) => {
    btn.addEventListener("click", () => switchSubTab(btn.dataset.labTab));
  });
}
