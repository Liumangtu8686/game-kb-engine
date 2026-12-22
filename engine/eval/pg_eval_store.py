"""llm_app 唯一写入方（Single Writer）：PostgreSQL 端到端评测报告存储。"""
from __future__ import annotations

from datetime import datetime, timezone
import logging
from typing import Any

from psycopg.types.json import Jsonb

from engine.eval.runner import BaseEvalStore
from engine.exceptions import EvalRunError
from engine.schemas import EvalReport

logger = logging.getLogger(__name__)

_SQL_LIST_REPORTS = """
SELECT report_json
FROM eval_reports
ORDER BY created_at DESC, run_id DESC
"""

_SQL_GET_REPORT = """
SELECT report_json
FROM eval_reports
WHERE run_id = %s
"""

_SQL_UPSERT_REPORT = """
INSERT INTO eval_reports (
    run_id, status, mode, provider, model, summary_json, report_json, created_at, updated_at
)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (run_id) DO UPDATE SET
    status = EXCLUDED.status,
    mode = EXCLUDED.mode,
    provider = EXCLUDED.provider,
    model = EXCLUDED.model,
    summary_json = EXCLUDED.summary_json,
    report_json = EXCLUDED.report_json,
    updated_at = EXCLUDED.updated_at
"""


def _sanitize_report(report: EvalReport) -> EvalReport:
    """落库前强制剥离任何可能的 API Key 字段。"""
    safe_llm_cfg = dict(report.llm_config_safe)
    safe_llm_cfg.pop("api_key", None)
    safe_judge_cfg: dict[str, Any] | None = None
    if report.judge_config_safe is not None:
        safe_judge_cfg = dict(report.judge_config_safe)
        safe_judge_cfg.pop("api_key", None)
    return report.model_copy(
        update={
            "llm_config_safe": safe_llm_cfg,
            "judge_config_safe": safe_judge_cfg,
        }
    )


class PostgresEvalReportStore(BaseEvalStore):
    """PostgreSQL 评测报告存储（事务 UPSERT 彻底消除 Windows 并发文件锁冲突）。"""

    def __init__(self, pg_pool: Any) -> None:
        self._pool = pg_pool

    def list_reports(self) -> list[EvalReport]:
        try:
            with self._pool.sync_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(_SQL_LIST_REPORTS)
                    rows = cur.fetchall()
        except Exception as exc:
            raise EvalRunError(f"查询 PostgreSQL eval_reports 失败: {exc}", status_code=500) from exc

        reports: list[EvalReport] = []
        for (raw_json,) in rows:
            try:
                reports.append(EvalReport.model_validate(raw_json))
            except ValueError as exc:
                logger.warning("跳过无法反序列化的 eval_report: %s", exc)
        return reports

    def get_report(self, run_id: str) -> EvalReport | None:
        try:
            with self._pool.sync_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(_SQL_GET_REPORT, (run_id,))
                    row = cur.fetchone()
        except Exception as exc:
            raise EvalRunError(f"读取评测报告失败 run_id={run_id}: {exc}", status_code=500) from exc
        if row is None:
            return None
        return EvalReport.model_validate(row[0])

    def save_report(self, report: EvalReport) -> None:
        sanitized = _sanitize_report(report)
        now = datetime.now(timezone.utc)
        provider = str(sanitized.llm_config_safe.get("provider", ""))
        model = str(sanitized.llm_config_safe.get("model", ""))
        params = (
            sanitized.run_id,
            sanitized.status,
            sanitized.mode.value,
            provider,
            model,
            Jsonb(sanitized.summary.model_dump(mode="json")),
            Jsonb(sanitized.model_dump(mode="json")),
            sanitized.created_at,
            now,
        )
        try:
            with self._pool.sync_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(_SQL_UPSERT_REPORT, params)
                conn.commit()
        except Exception as exc:
            raise EvalRunError(f"保存评测报告失败 run_id={sanitized.run_id}: {exc}", status_code=500) from exc
