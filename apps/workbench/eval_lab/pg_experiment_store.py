"""PostgreSQL 离线评测实验与沙箱构建任务存储实现。"""
from __future__ import annotations

import asyncio
import logging
from typing import Any

from psycopg.types.json import Jsonb

from engine.config import (
    DEFAULT_EVAL_EXPERIMENTS_LIMIT,
    DEFAULT_SANDBOX_JOBS_LIMIT,
    EvalExperimentType,
)
from apps.workbench.eval_lab.interfaces import BaseExperimentStore
from apps.workbench.eval_lab.schemas import (
    ExperimentSummaryItem,
    RetrievalEvalReport,
    RetrievalEvalSummary,
    SandboxJobItem,
    ScoreSeparationMetrics,
)
from engine.exceptions import EvalRunError, LLMAppError

logger = logging.getLogger(__name__)

_SQL_INSERT_EXPERIMENT = """
INSERT INTO eval_experiment_runs (
    run_id, eval_type, experiment_group, tag, index_namespace,
    embedding_model, retrieval_params, metrics, badcases, created_at
) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (run_id) DO UPDATE SET
    metrics = EXCLUDED.metrics,
    badcases = EXCLUDED.badcases
"""

_SQL_GET_EXPERIMENT = """
SELECT run_id, eval_type, experiment_group, tag, index_namespace,
       embedding_model, retrieval_params, metrics, badcases, created_at
FROM eval_experiment_runs
WHERE run_id = %s
"""

_SQL_DELETE_EXPERIMENT = """
DELETE FROM eval_experiment_runs
WHERE run_id = %s
"""

_SQL_LIST_EXPERIMENTS = """
SELECT run_id, eval_type, experiment_group, tag, index_namespace,
       embedding_model, retrieval_params, metrics, badcases, created_at
FROM eval_experiment_runs
WHERE (%s = '' OR eval_type = %s)
  AND (%s = '' OR index_namespace = %s)
  AND (%s = '' OR experiment_group = %s)
ORDER BY created_at DESC
LIMIT %s
"""

_SQL_INSERT_SANDBOX_JOB = """
INSERT INTO sandbox_build_jobs (
    job_id, slug, index_namespace, embedding_model, chunk_params,
    status, progress, error_message, job_type, created_at, updated_at
) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
"""

_SQL_LIST_SANDBOX_JOBS = """
SELECT job_id, slug, index_namespace, embedding_model, chunk_params,
       status, progress, error_message, job_type, created_at, updated_at
FROM sandbox_build_jobs
ORDER BY created_at DESC
LIMIT %s
"""


def _row_to_summary(row: tuple[Any, ...]) -> ExperimentSummaryItem:
    metrics = dict(row[7]) if isinstance(row[7], dict) else {}
    summary = dict(metrics.get("summary") or {})
    sep = dict(metrics.get("score_separation") or {})
    badcases = list(row[8]) if isinstance(row[8], list) else []
    bad_count = int(summary.get("badcase_count", len(badcases)))
    return ExperimentSummaryItem(
        run_id=row[0],
        eval_type=row[1],
        experiment_group=row[2],
        tag=row[3],
        index_namespace=row[4],
        embedding_model=row[5],
        retrieval_params=dict(row[6]) if isinstance(row[6], dict) else {},
        summary=summary,
        score_separation=sep,
        badcase_count=bad_count,
        created_at=row[9],
    )


def _row_to_report(row: tuple[Any, ...]) -> RetrievalEvalReport:
    metrics = dict(row[7]) if isinstance(row[7], dict) else {}
    return RetrievalEvalReport(
        run_id=row[0],
        eval_type=EvalExperimentType(row[1]),
        experiment_group=row[2],
        tag=row[3],
        index_namespace=row[4],
        embedding_model=row[5],
        revision=int(metrics.get("revision", 0)),
        retrieval_params=dict(row[6]) if isinstance(row[6], dict) else {},
        summary=RetrievalEvalSummary.model_validate(metrics.get("summary") or {}),
        by_k=dict(metrics.get("by_k") or {}),
        by_category=dict(metrics.get("by_category") or {}),
        by_role=dict(metrics.get("by_role") or {}),
        score_separation=ScoreSeparationMetrics.model_validate(metrics.get("score_separation") or {}),
        badcases=list(row[8]) if isinstance(row[8], list) else [],
        items=list(metrics.get("items") or []),
        created_at=row[9],
    )


def _row_to_sandbox_job(row: tuple[Any, ...]) -> SandboxJobItem:
    return SandboxJobItem.model_validate(
        {
            "job_id": row[0],
            "slug": row[1],
            "index_namespace": row[2],
            "embedding_model": row[3],
            "chunk_params": dict(row[4]) if isinstance(row[4], dict) else {},
            "status": row[5],
            "progress": dict(row[6]) if isinstance(row[6], dict) else {},
            "error_message": row[7] or "",
            "job_type": row[8] or "build",
            "created_at": row[9],
            "updated_at": row[10],
        }
    )


class PostgresExperimentStore(BaseExperimentStore):
    """基于 PostgreSQL eval_experiment_runs 与 sandbox_build_jobs 的存储实现。"""

    def __init__(self, pg_pool: Any) -> None:
        self._pool = pg_pool

    def _save_experiment_sync(self, report: RetrievalEvalReport) -> RetrievalEvalReport:
        metrics_payload = {
            "summary": report.summary.model_dump(mode="json"),
            "by_k": report.by_k,
            "by_category": report.by_category,
            "by_role": report.by_role,
            "score_separation": report.score_separation.model_dump(mode="json"),
            "revision": report.revision,
            "items": report.items,
        }
        try:
            with self._pool.sync_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        _SQL_INSERT_EXPERIMENT,
                        (
                            report.run_id,
                            report.eval_type.value,
                            report.experiment_group,
                            report.tag,
                            report.index_namespace,
                            report.embedding_model,
                            Jsonb(report.retrieval_params),
                            Jsonb(metrics_payload),
                            Jsonb(report.badcases),
                            report.created_at,
                        ),
                    )
                conn.commit()
        except Exception as exc:
            raise LLMAppError(f"写入 eval_experiment_runs 失败: {exc}", code="pg_io_error") from exc
        return report

    def _list_experiments_sync(
        self,
        eval_type: str,
        index_namespace: str,
        experiment_group: str,
        limit: int,
    ) -> list[ExperimentSummaryItem]:
        try:
            with self._pool.sync_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        _SQL_LIST_EXPERIMENTS,
                        (
                            eval_type,
                            eval_type,
                            index_namespace,
                            index_namespace,
                            experiment_group,
                            experiment_group,
                            limit,
                        ),
                    )
                    rows = cur.fetchall()
        except Exception as exc:
            raise LLMAppError(f"查询 eval_experiment_runs 失败: {exc}", code="pg_io_error") from exc
        return [_row_to_summary(row) for row in rows]

    def _get_experiment_sync(self, run_id: str) -> RetrievalEvalReport:
        try:
            with self._pool.sync_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(_SQL_GET_EXPERIMENT, (run_id,))
                    row = cur.fetchone()
        except Exception as exc:
            raise LLMAppError(f"读取 eval_experiment_runs 失败: {exc}", code="pg_io_error") from exc
        if row is None:
            raise EvalRunError(f"离线评测实验不存在: {run_id}", status_code=404)
        return _row_to_report(row)

    def _create_sandbox_job_sync(self, job: SandboxJobItem) -> SandboxJobItem:
        try:
            with self._pool.sync_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        _SQL_INSERT_SANDBOX_JOB,
                        (
                            job.job_id,
                            job.slug,
                            job.index_namespace,
                            job.embedding_model,
                            Jsonb(job.chunk_params),
                            job.status.value,
                            Jsonb(job.progress),
                            job.error_message,
                            job.job_type.value,
                            job.created_at,
                            job.updated_at,
                        ),
                    )
                conn.commit()
        except Exception as exc:
            raise LLMAppError(f"写入 sandbox_build_jobs 失败: {exc}", code="pg_io_error") from exc
        return job

    def _list_sandbox_jobs_sync(self, limit: int) -> list[SandboxJobItem]:
        try:
            with self._pool.sync_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(_SQL_LIST_SANDBOX_JOBS, (limit,))
                    rows = cur.fetchall()
        except Exception as exc:
            raise LLMAppError(f"查询 sandbox_build_jobs 失败: {exc}", code="pg_io_error") from exc
        return [_row_to_sandbox_job(row) for row in rows]

    async def save_experiment(self, report: RetrievalEvalReport) -> RetrievalEvalReport:
        return await asyncio.to_thread(self._save_experiment_sync, report)

    async def list_experiments(
        self,
        eval_type: str = "",
        index_namespace: str = "",
        experiment_group: str = "",
        limit: int = DEFAULT_EVAL_EXPERIMENTS_LIMIT,
    ) -> list[ExperimentSummaryItem]:
        return await asyncio.to_thread(
            self._list_experiments_sync,
            eval_type,
            index_namespace,
            experiment_group,
            limit,
        )

    async def get_experiment(self, run_id: str) -> RetrievalEvalReport:
        return await asyncio.to_thread(self._get_experiment_sync, run_id)

    def _delete_experiment_sync(self, run_id: str) -> bool:
        try:
            with self._pool.sync_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(_SQL_DELETE_EXPERIMENT, (run_id,))
                    deleted = cur.rowcount > 0
                conn.commit()
        except Exception as exc:
            raise LLMAppError(f"删除 eval_experiment_runs 失败: {exc}", code="pg_io_error") from exc
        if not deleted:
            raise EvalRunError(f"离线评测实验不存在: {run_id}", status_code=404)
        return True

    async def delete_experiment(self, run_id: str) -> bool:
        return await asyncio.to_thread(self._delete_experiment_sync, run_id)

    async def create_sandbox_job(self, job: SandboxJobItem) -> SandboxJobItem:
        return await asyncio.to_thread(self._create_sandbox_job_sync, job)

    async def list_sandbox_jobs(self, limit: int = DEFAULT_SANDBOX_JOBS_LIMIT) -> list[SandboxJobItem]:
        return await asyncio.to_thread(self._list_sandbox_jobs_sync, limit)
