"""基于 PostgreSQL badcases 表的异步持久化实现（Single Writer: llm_app）。"""
from __future__ import annotations

import asyncio
import logging
from typing import Any

from psycopg.types.json import Jsonb

from engine.config import BadcaseReason, BadcaseStatus
from engine.exceptions import LLMAppError
from apps.workbench.feedback.badcase_store import BaseBadcaseStore, _sanitize_badcase
from engine.schemas import BadcaseListResponse, BadcaseRecord, ChatTrace

logger = logging.getLogger(__name__)

_SQL_SELECT_ALL = """
SELECT badcase_id, status, reason_tag, user_note, answer, trace_json,
       graduated_eval_id, graduated_golden_qa_id, created_at, updated_at
FROM badcases
ORDER BY created_at DESC, badcase_id
"""

_SQL_SELECT_BY_ID = """
SELECT badcase_id, status, reason_tag, user_note, answer, trace_json,
       graduated_eval_id, graduated_golden_qa_id, created_at, updated_at
FROM badcases
WHERE badcase_id = %s
"""

_SQL_INSERT = """
INSERT INTO badcases (
    badcase_id, status, reason_tag, user_note, question, answer,
    trace_json, graduated_eval_id, graduated_golden_qa_id, created_at, updated_at
)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
"""

_SQL_UPSERT = """
INSERT INTO badcases (
    badcase_id, status, reason_tag, user_note, question, answer,
    trace_json, graduated_eval_id, graduated_golden_qa_id, created_at, updated_at, reviewed_at
)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (badcase_id) DO UPDATE SET
    status = EXCLUDED.status,
    reason_tag = EXCLUDED.reason_tag,
    user_note = EXCLUDED.user_note,
    question = EXCLUDED.question,
    answer = EXCLUDED.answer,
    trace_json = EXCLUDED.trace_json,
    graduated_eval_id = EXCLUDED.graduated_eval_id,
    graduated_golden_qa_id = EXCLUDED.graduated_golden_qa_id,
    updated_at = EXCLUDED.updated_at,
    reviewed_at = EXCLUDED.reviewed_at
"""


def _row_to_badcase(row: tuple[Any, ...]) -> BadcaseRecord:
    (
        badcase_id,
        status_raw,
        reason_raw,
        user_note,
        answer,
        trace_raw,
        grad_eval_id,
        grad_qa_id,
        created_at,
        updated_at,
    ) = row
    trace = ChatTrace.model_validate(trace_raw)
    return BadcaseRecord(
        badcase_id=str(badcase_id),
        status=BadcaseStatus(str(status_raw)),
        reason=BadcaseReason(str(reason_raw)),
        note=str(user_note or ""),
        answer=str(answer or ""),
        trace=trace,
        graduated_eval_id=str(grad_eval_id or ""),
        graduated_golden_qa_id=str(grad_qa_id or ""),
        created_at=created_at,
        updated_at=updated_at,
    )


class PostgresBadcaseStore(BaseBadcaseStore):
    """PostgreSQL Badcase 存储（通过 asyncio.to_thread 非阻塞访问连接池）。"""

    def __init__(self, pg_pool: Any) -> None:
        self._pool = pg_pool

    def _list_sync(self, status: BadcaseStatus | None) -> BadcaseListResponse:
        try:
            with self._pool.sync_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(_SQL_SELECT_ALL)
                    rows = cur.fetchall()
        except Exception as exc:
            raise LLMAppError(f"查询 PostgreSQL badcases 失败: {exc}", code="pg_io_error") from exc

        records = [_row_to_badcase(row) for row in rows]
        pending_count = sum(1 for item in records if item.status == BadcaseStatus.PENDING)
        filtered = [item for item in records if status is None or item.status == status]
        return BadcaseListResponse(total=len(filtered), pending_count=pending_count, items=filtered)

    def _get_sync(self, badcase_id: str) -> BadcaseRecord | None:
        try:
            with self._pool.sync_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(_SQL_SELECT_BY_ID, (badcase_id,))
                    row = cur.fetchone()
        except Exception as exc:
            raise LLMAppError(f"查询 Badcase 失败 id={badcase_id}: {exc}", code="pg_io_error") from exc
        return _row_to_badcase(row) if row is not None else None

    def _create_sync(self, record: BadcaseRecord) -> BadcaseRecord:
        enforced = _sanitize_badcase(record.model_copy(update={"status": BadcaseStatus.PENDING}))
        params = (
            enforced.badcase_id,
            enforced.status.value,
            enforced.reason.value,
            enforced.note,
            enforced.trace.original_query,
            enforced.answer,
            Jsonb(enforced.trace.model_dump(mode="json")),
            enforced.graduated_eval_id,
            enforced.graduated_golden_qa_id,
            enforced.created_at,
            enforced.updated_at,
        )
        try:
            with self._pool.sync_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(_SQL_INSERT, params)
                conn.commit()
        except Exception as exc:
            raise LLMAppError(f"写入 Badcase 失败: {exc}", code="pg_io_error") from exc
        return enforced

    def _update_sync(self, record: BadcaseRecord) -> BadcaseRecord:
        sanitized = _sanitize_badcase(record)
        reviewed_at = sanitized.updated_at if sanitized.status != BadcaseStatus.PENDING else None
        params = (
            sanitized.badcase_id,
            sanitized.status.value,
            sanitized.reason.value,
            sanitized.note,
            sanitized.trace.original_query,
            sanitized.answer,
            Jsonb(sanitized.trace.model_dump(mode="json")),
            sanitized.graduated_eval_id,
            sanitized.graduated_golden_qa_id,
            sanitized.created_at,
            sanitized.updated_at,
            reviewed_at,
        )
        try:
            with self._pool.sync_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(_SQL_UPSERT, params)
                conn.commit()
        except Exception as exc:
            raise LLMAppError(f"更新 Badcase 失败 id={sanitized.badcase_id}: {exc}", code="pg_io_error") from exc
        return sanitized

    async def list_badcases(self, status: BadcaseStatus | None = None) -> BadcaseListResponse:
        return await asyncio.to_thread(self._list_sync, status)

    async def get_badcase(self, badcase_id: str) -> BadcaseRecord | None:
        return await asyncio.to_thread(self._get_sync, badcase_id)

    async def create_badcase(self, record: BadcaseRecord) -> BadcaseRecord:
        return await asyncio.to_thread(self._create_sync, record)

    async def update_badcase(self, record: BadcaseRecord) -> BadcaseRecord:
        return await asyncio.to_thread(self._update_sync, record)
