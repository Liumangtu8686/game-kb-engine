"""llm_app 主写入方：PostgreSQL 黄金错题本存储（带乐观锁 version 防并发覆盖）。"""
from __future__ import annotations

from abc import ABC, abstractmethod
import asyncio
from datetime import datetime, timezone
import logging
from typing import Any
import uuid

from engine.exceptions import (
    GoldenQANotFoundError,
    LLMAppError,
    OptimisticLockConflictError,
)
from engine.schemas import BoundDocRef, GoldenQAProxyPatchRequest

logger = logging.getLogger(__name__)
_QA_ID_PREFIX = "gqa_"
_QA_ID_HEX_LEN = 12

_SQL_LIST_QA = """
SELECT qa_id, question, verified_answer, reasoning_note, source_doc_id,
       is_stale, status, stale_reason, source_badcase_id, version, created_at, updated_at
FROM golden_qa
ORDER BY updated_at DESC, qa_id
"""

_SQL_LIST_LINKS = """
SELECT qa_id, doc_id, bound_doc_hash
FROM golden_qa_doc_links
ORDER BY qa_id, doc_id
"""

_SQL_GET_QA = """
SELECT qa_id, question, verified_answer, reasoning_note, source_doc_id,
       is_stale, status, stale_reason, source_badcase_id, version, created_at, updated_at
FROM golden_qa
WHERE qa_id = %s
"""

_SQL_GET_LINKS_BY_QA = """
SELECT doc_id, bound_doc_hash
FROM golden_qa_doc_links
WHERE qa_id = %s
ORDER BY doc_id
"""

_SQL_GET_DOC_HASH = "SELECT doc_hash FROM documents WHERE doc_id = %s"

_SQL_INSERT_QA = """
INSERT INTO golden_qa (
    qa_id, question, verified_answer, reasoning_note, source_doc_id,
    is_stale, status, stale_reason, source_badcase_id, version, created_at, updated_at
)
VALUES (%s, %s, %s, %s, %s, FALSE, 'active', '', %s, 1, %s, %s)
"""

_SQL_INSERT_LINK = """
INSERT INTO golden_qa_doc_links (qa_id, doc_id, bound_doc_hash)
VALUES (%s, %s, %s)
ON CONFLICT (qa_id, doc_id) DO UPDATE SET bound_doc_hash = EXCLUDED.bound_doc_hash
"""

_SQL_UPDATE_QA_OPTIMISTIC = """
UPDATE golden_qa
SET question = %s,
    verified_answer = %s,
    reasoning_note = %s,
    source_doc_id = %s,
    is_stale = %s,
    status = %s,
    stale_reason = %s,
    version = version + 1,
    updated_at = %s
WHERE qa_id = %s AND version = %s
RETURNING qa_id, question, verified_answer, reasoning_note, source_doc_id,
          is_stale, status, stale_reason, source_badcase_id, version, created_at, updated_at
"""

_SQL_DELETE_LINKS = "DELETE FROM golden_qa_doc_links WHERE qa_id = %s"
_SQL_DELETE_QA = "DELETE FROM golden_qa WHERE qa_id = %s"


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _format_qa_dict(row: tuple[Any, ...], links: list[dict[str, str]]) -> dict[str, Any]:
    (
        qa_id,
        question,
        verified_answer,
        reasoning_note,
        source_doc_id,
        is_stale,
        status_val,
        stale_reason,
        source_badcase_id,
        version,
        created_at,
        updated_at,
    ) = row
    return {
        "qa_id": str(qa_id),
        "question": str(question),
        "verified_answer": str(verified_answer),
        "reasoning_note": str(reasoning_note or ""),
        "source_doc_id": str(source_doc_id or ""),
        "bound_docs": links,
        "is_stale": bool(is_stale),
        "status": str(status_val),
        "stale_reason": str(stale_reason or ""),
        "source_badcase_id": str(source_badcase_id or ""),
        "version": int(version),
        "created_at": created_at.isoformat() if isinstance(created_at, datetime) else str(created_at),
        "updated_at": updated_at.isoformat() if isinstance(updated_at, datetime) else str(updated_at),
    }


def _dedup_bound_docs(bound_docs: list[BoundDocRef]) -> list[BoundDocRef]:
    seen: set[str] = set()
    result: list[BoundDocRef] = []
    for doc in bound_docs:
        doc_id = doc.doc_id.strip()
        if not doc_id or doc_id in seen:
            continue
        seen.add(doc_id)
        result.append(BoundDocRef(doc_id=doc_id, doc_hash=doc.doc_hash.strip()))
    return result


class BaseGoldenQAWriter(ABC):
    """llm_app 侧黄金错题本主写入抽象（PG 模式直写，Local 模式留空回退 HTTP 代理）。"""

    @abstractmethod
    async def list_records(self) -> dict[str, Any]:
        """列出全部黄金错题记录。"""

    @abstractmethod
    async def create_record(
        self,
        question: str,
        verified_answer: str,
        reasoning_note: str,
        bound_docs: list[BoundDocRef],
        source_badcase_id: str = "",
        project_id: str = "",
        environment: str = "",
        data_version: str = "",
        release_id: str = "",
    ) -> dict[str, Any]:
        """新增一条黄金错题（version=1）。"""

    @abstractmethod
    async def patch_record(self, qa_id: str, req: GoldenQAProxyPatchRequest) -> dict[str, Any]:
        """带乐观锁校验更新黄金错题（WHERE qa_id = $1 AND version = $2）。"""

    @abstractmethod
    async def delete_record(self, qa_id: str) -> dict[str, Any]:
        """删除指定黄金错题。"""


class PostgresGoldenQAWriter(BaseGoldenQAWriter):
    """PostgreSQL 黄金错题本主写入实现（乐观锁防后台标过期与人工编辑静默覆盖）。"""

    def __init__(self, pg_pool: Any) -> None:
        self._pool = pg_pool

    def _resolve_doc_hashes_sync(self, cur: Any, docs: list[BoundDocRef], refresh: bool) -> list[BoundDocRef]:
        resolved: list[BoundDocRef] = []
        for doc in _dedup_bound_docs(docs):
            doc_hash = doc.doc_hash
            if refresh or not doc_hash:
                cur.execute(_SQL_GET_DOC_HASH, (doc.doc_id,))
                row = cur.fetchone()
                if row is not None and row[0]:
                    doc_hash = str(row[0])
            resolved.append(BoundDocRef(doc_id=doc.doc_id, doc_hash=doc_hash))
        return resolved

    def _list_sync(self) -> dict[str, Any]:
        try:
            with self._pool.sync_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(_SQL_LIST_QA)
                    qa_rows = cur.fetchall()
                    cur.execute(_SQL_LIST_LINKS)
                    link_rows = cur.fetchall()
        except Exception as exc:
            raise LLMAppError(f"读取 PostgreSQL golden_qa 失败: {exc}", code="pg_io_error") from exc

        links_map: dict[str, list[dict[str, str]]] = {}
        for qa_id, doc_id, bound_hash in link_rows:
            links_map.setdefault(str(qa_id), []).append(
                {"doc_id": str(doc_id), "doc_hash": str(bound_hash or "")}
            )
        items = [_format_qa_dict(row, links_map.get(str(row[0]), [])) for row in qa_rows]
        active_count = sum(1 for i in items if i["status"] == "active" and not i["is_stale"])
        stale_count = sum(1 for i in items if i["status"] == "stale" or i["is_stale"])
        return {
            "total": len(items),
            "active_count": active_count,
            "stale_count": stale_count,
            "items": items,
        }

    def _create_sync(
        self,
        question: str,
        verified_answer: str,
        reasoning_note: str,
        bound_docs: list[BoundDocRef],
        source_badcase_id: str,
        project_id: str = "",
        environment: str = "",
        data_version: str = "",
        release_id: str = "",
    ) -> dict[str, Any]:
        qa_id = f"{_QA_ID_PREFIX}{uuid.uuid4().hex[:_QA_ID_HEX_LEN]}"
        now = _utc_now()
        try:
            with self._pool.sync_connection() as conn:
                with conn.cursor() as cur:
                    resolved_docs = self._resolve_doc_hashes_sync(cur, bound_docs, refresh=False)
                    source_doc_id = resolved_docs[0].doc_id if resolved_docs else ""
                    cur.execute(
                        _SQL_INSERT_QA,
                        (
                            qa_id,
                            question.strip(),
                            verified_answer.strip(),
                            reasoning_note.strip(),
                            source_doc_id,
                            source_badcase_id.strip(),
                            now,
                            now,
                        ),
                    )
                    for ref in resolved_docs:
                        cur.execute(_SQL_INSERT_LINK, (qa_id, ref.doc_id, ref.doc_hash))
                conn.commit()
        except Exception as exc:
            raise LLMAppError(f"新增黄金错题失败: {exc}", code="pg_io_error") from exc

        return {
            "qa_id": qa_id,
            "question": question.strip(),
            "verified_answer": verified_answer.strip(),
            "reasoning_note": reasoning_note.strip(),
            "source_doc_id": source_doc_id,
            "bound_docs": [d.model_dump(mode="json") for d in resolved_docs],
            "is_stale": False,
            "status": "active",
            "stale_reason": "",
            "source_badcase_id": source_badcase_id.strip(),
            "project_id": project_id,
            "environment": environment,
            "data_version": data_version,
            "release_id": release_id,
            "version": 1,
            "created_at": now.isoformat(),
            "updated_at": now.isoformat(),
        }

    def _patch_sync(self, qa_id: str, req: GoldenQAProxyPatchRequest) -> dict[str, Any]:
        now = _utc_now()
        try:
            with self._pool.sync_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(_SQL_GET_QA, (qa_id,))
                    current = cur.fetchone()
                    if current is None:
                        raise GoldenQANotFoundError(qa_id)

                    current_version = int(current[9])
                    target_version = req.expected_version if req.expected_version is not None else current_version
                    if req.expected_version is not None and req.expected_version != current_version:
                        raise OptimisticLockConflictError(qa_id, req.expected_version)

                    cur.execute(_SQL_GET_LINKS_BY_QA, (qa_id,))
                    existing_links = [
                        BoundDocRef(doc_id=str(r[0]), doc_hash=str(r[1] or ""))
                        for r in cur.fetchall()
                    ]
                    next_docs_raw = req.bound_docs if req.bound_docs is not None else existing_links
                    resolved_docs = self._resolve_doc_hashes_sync(
                        cur,
                        next_docs_raw,
                        refresh=req.refresh_doc_hashes,
                    )

                    next_question = req.question.strip() if req.question is not None else str(current[1])
                    next_answer = req.verified_answer.strip() if req.verified_answer is not None else str(current[2])
                    next_note = req.reasoning_note.strip() if req.reasoning_note is not None else str(current[3] or "")
                    next_source_doc = resolved_docs[0].doc_id if resolved_docs else str(current[4] or "")
                    next_status = req.status if req.status is not None else str(current[6])
                    next_is_stale = next_status == "stale"
                    next_stale_reason = "" if next_status == "active" else str(current[7] or "")

                    cur.execute(
                        _SQL_UPDATE_QA_OPTIMISTIC,
                        (
                            next_question,
                            next_answer,
                            next_note,
                            next_source_doc,
                            next_is_stale,
                            next_status,
                            next_stale_reason,
                            now,
                            qa_id,
                            target_version,
                        ),
                    )
                    updated_row = cur.fetchone()
                    if updated_row is None:
                        raise OptimisticLockConflictError(qa_id, target_version)

                    cur.execute(_SQL_DELETE_LINKS, (qa_id,))
                    for ref in resolved_docs:
                        cur.execute(_SQL_INSERT_LINK, (qa_id, ref.doc_id, ref.doc_hash))
                conn.commit()
        except (GoldenQANotFoundError, OptimisticLockConflictError):
            raise
        except Exception as exc:
            raise LLMAppError(f"更新黄金错题失败 qa_id={qa_id}: {exc}", code="pg_io_error") from exc

        return _format_qa_dict(
            updated_row,
            [{"doc_id": d.doc_id, "doc_hash": d.doc_hash} for d in resolved_docs],
        )

    def _delete_sync(self, qa_id: str) -> dict[str, Any]:
        try:
            with self._pool.sync_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(_SQL_DELETE_QA, (qa_id,))
                    deleted_count = cur.rowcount
                conn.commit()
        except Exception as exc:
            raise LLMAppError(f"删除黄金错题失败 qa_id={qa_id}: {exc}", code="pg_io_error") from exc
        if deleted_count == 0:
            raise GoldenQANotFoundError(qa_id)
        return {"deleted": True, "qa_id": qa_id}

    async def list_records(self) -> dict[str, Any]:
        return await asyncio.to_thread(self._list_sync)

    async def create_record(
        self,
        question: str,
        verified_answer: str,
        reasoning_note: str,
        bound_docs: list[BoundDocRef],
        source_badcase_id: str = "",
        project_id: str = "",
        environment: str = "",
        data_version: str = "",
        release_id: str = "",
    ) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._create_sync,
            question,
            verified_answer,
            reasoning_note,
            bound_docs,
            source_badcase_id,
            project_id,
            environment,
            data_version,
            release_id,
        )

    async def patch_record(self, qa_id: str, req: GoldenQAProxyPatchRequest) -> dict[str, Any]:
        return await asyncio.to_thread(self._patch_sync, qa_id, req)

    async def delete_record(self, qa_id: str) -> dict[str, Any]:
        return await asyncio.to_thread(self._delete_sync, qa_id)
