"""本地 JSONL 实验报告与沙箱任务存储实现（STORAGE_BACKEND=local 回退）。"""
from __future__ import annotations

import json
import logging
from pathlib import Path

from engine.config import DEFAULT_EVAL_EXPERIMENTS_LIMIT, DEFAULT_SANDBOX_JOBS_LIMIT
from apps.workbench.eval_lab.interfaces import BaseExperimentStore
from apps.workbench.eval_lab.schemas import (
    ExperimentSummaryItem,
    RetrievalEvalReport,
    SandboxJobItem,
)
from engine.exceptions import EvalRunError

logger = logging.getLogger(__name__)


def _read_jsonl_lines(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows: list[dict] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError as exc:
            logger.warning("跳过损坏的 JSONL 行 path=%s err=%s", path, exc)
    return rows


def _append_jsonl_line(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(payload, ensure_ascii=False)
    with path.open("a", encoding="utf-8") as fp:
        fp.write(line + "\n")


class LocalExperimentStore(BaseExperimentStore):
    """基于 data_store/ JSONL 的离线实验与沙箱任务存储。"""

    def __init__(self, experiments_path: Path, sandbox_jobs_path: Path) -> None:
        self._experiments_path = experiments_path
        self._sandbox_jobs_path = sandbox_jobs_path

    async def save_experiment(self, report: RetrievalEvalReport) -> RetrievalEvalReport:
        _append_jsonl_line(self._experiments_path, report.model_dump(mode="json"))
        return report

    async def list_experiments(
        self,
        eval_type: str = "",
        index_namespace: str = "",
        experiment_group: str = "",
        limit: int = DEFAULT_EVAL_EXPERIMENTS_LIMIT,
    ) -> list[ExperimentSummaryItem]:
        rows = _read_jsonl_lines(self._experiments_path)
        summaries: list[ExperimentSummaryItem] = []
        for raw in reversed(rows):
            report = RetrievalEvalReport.model_validate(raw)
            if eval_type and report.eval_type.value != eval_type:
                continue
            if index_namespace and report.index_namespace != index_namespace:
                continue
            if experiment_group and report.experiment_group != experiment_group:
                continue
            summaries.append(
                ExperimentSummaryItem(
                    run_id=report.run_id,
                    eval_type=report.eval_type.value,
                    experiment_group=report.experiment_group,
                    tag=report.tag,
                    index_namespace=report.index_namespace,
                    embedding_model=report.embedding_model,
                    retrieval_params=report.retrieval_params,
                    summary=report.summary.model_dump(mode="json"),
                    score_separation=report.score_separation.model_dump(mode="json"),
                    badcase_count=report.summary.badcase_count,
                    created_at=report.created_at,
                )
            )
            if len(summaries) >= limit:
                break
        return summaries

    async def get_experiment(self, run_id: str) -> RetrievalEvalReport:
        rows = _read_jsonl_lines(self._experiments_path)
        for raw in reversed(rows):
            if raw.get("run_id") == run_id:
                return RetrievalEvalReport.model_validate(raw)
        raise EvalRunError(f"离线评测实验不存在: {run_id}", status_code=404)

    async def delete_experiment(self, run_id: str) -> bool:
        rows = _read_jsonl_lines(self._experiments_path)
        kept = [r for r in rows if r.get("run_id") != run_id]
        if len(kept) == len(rows):
            raise EvalRunError(f"离线评测实验不存在: {run_id}", status_code=404)
        text = "\n".join(json.dumps(r, ensure_ascii=False) for r in kept)
        self._experiments_path.write_text((text + "\n") if text else "", encoding="utf-8")
        return True

    async def create_sandbox_job(self, job: SandboxJobItem) -> SandboxJobItem:
        _append_jsonl_line(self._sandbox_jobs_path, job.model_dump(mode="json"))
        return job

    async def list_sandbox_jobs(self, limit: int = DEFAULT_SANDBOX_JOBS_LIMIT) -> list[SandboxJobItem]:
        rows = _read_jsonl_lines(self._sandbox_jobs_path)
        jobs = [SandboxJobItem.model_validate(raw) for raw in reversed(rows)]
        return jobs[:limit]
