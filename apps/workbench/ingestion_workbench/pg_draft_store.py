"""基于 PostgreSQL 的文档清洗与切块审核工作台存储（异步非阻塞封装）。"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import logging
from typing import Any
import uuid

from psycopg.types.json import Jsonb

from engine.config import (
    ANNOTATION_ID_PREFIX,
    DEFAULT_EMBEDDING_MODEL,
    DEFAULT_INDEX_NAMESPACE,
    DEFAULT_RUNS_LIMIT,
    DEFAULT_VECTOR_BACKEND,
    AnnotationStatus,
    DraftStatus,
    RiskLevel,
)
from engine.exceptions import DraftNotFoundError, LLMAppError
from apps.workbench.ingestion_workbench.local_draft_store import (
    BaseDraftWorkbenchStore,
    LocalDraftWorkbenchStore,
    resolve_annotation_inheritance,
)
from apps.workbench.ingestion_workbench.pg_sql import (
    SQL_INSERT_DRAFT,
    SQL_SELECT_ANNOTATIONS_BY_DOC,
    SQL_SELECT_DRAFT_BY_ID,
    SQL_SELECT_DRAFTS,
    SQL_SELECT_KB_STATE,
    SQL_SELECT_ONLINE_DOC_BY_ID,
    SQL_SELECT_ONLINE_DOCS,
    SQL_SELECT_RUNS,
    SQL_UPDATE_DRAFT,
    SQL_UPSERT_ANNOTATION,
)
from apps.workbench.ingestion_workbench.schemas import (
    ChunkAnnotationInput,
    ChunkAnnotationRecord,
    DraftSummary,
    ImagePatchItem,
    IngestionRunItem,
    KBStateSummary,
    OnlineDocSummary,
)

logger = logging.getLogger(__name__)


def _row_to_draft(row: tuple[Any, ...]) -> DraftSummary:
    (
        draft_id,
        doc_id,
        source_filename,
        staging_dir,
        status_raw,
        risk_raw,
        qa_report,
        agent_audit_report,
        image_patches,
        chunk_preview_summary,
        doc_metadata,
        error_message,
        created_at,
        updated_at,
    ) = row
    patches = [ImagePatchItem.model_validate(item) for item in (image_patches or [])]
    return DraftSummary(
        draft_id=str(draft_id),
        doc_id=str(doc_id),
        source_filename=str(source_filename),
        staging_dir=str(staging_dir),
        status=DraftStatus(str(status_raw)),
        risk_level=RiskLevel(str(risk_raw or RiskLevel.MEDIUM.value)),
        qa_report=dict(qa_report or {}),
        agent_audit_report=dict(agent_audit_report or {}),
        image_patches=patches,
        chunk_preview_summary=dict(chunk_preview_summary or {}),
        doc_metadata=dict(doc_metadata or {}),
        error_message=str(error_message or ""),
        created_at=created_at,
        updated_at=updated_at,
    )


def _row_to_annotation(row: tuple[Any, ...]) -> ChunkAnnotationRecord:
    (
        annotation_id,
        doc_id,
        heading_path,
        content_hash,
        aliases,
        linked_db_tables,
        is_ignored,
        custom_notes,
        status_raw,
        updated_at,
    ) = row
    return ChunkAnnotationRecord(
        annotation_id=str(annotation_id),
        doc_id=str(doc_id),
        heading_path=str(heading_path),
        content_hash=str(content_hash),
        aliases=[str(a) for a in (aliases or [])],
        linked_db_tables=[str(t) for t in (linked_db_tables or [])],
        is_ignored=bool(is_ignored),
        custom_notes=str(custom_notes or ""),
        status=AnnotationStatus(str(status_raw or AnnotationStatus.ACTIVE.value)),
        updated_at=updated_at,
        inheritance_state="inherited_active",
    )


def _row_to_online_doc(row: tuple[Any, ...]) -> OnlineDocSummary:
    (
        doc_id,
        rel_path,
        doc_hash,
        status,
        version,
        system_module,
        frontmatter,
        updated_at,
        parent_count,
        child_count,
    ) = row
    fm = dict(frontmatter or {})
    try:
        uncaptioned = int(fm.get("uncaptioned_image_count") or 0)
    except (TypeError, ValueError):
        uncaptioned = 0
    return OnlineDocSummary(
        doc_id=str(doc_id),
        rel_path=str(rel_path or ""),
        doc_hash=str(doc_hash or ""),
        status=str(status or "active"),
        version=str(version or ""),
        system_module=str(system_module or ""),
        parent_count=int(parent_count or 0),
        child_count=int(child_count or 0),
        uncaptioned_image_count=uncaptioned,
        updated_at=updated_at,
    )


def _row_to_run(row: tuple[Any, ...]) -> IngestionRunItem:
    (
        run_id,
        status,
        docs_added,
        docs_updated,
        docs_deleted,
        qa_report_json,
        error_message,
        started_at,
        finished_at,
    ) = row
    return IngestionRunItem(
        run_id=str(run_id),
        status=str(status),
        docs_added=int(docs_added or 0),
        docs_updated=int(docs_updated or 0),
        docs_deleted=int(docs_deleted or 0),
        qa_report_json=dict(qa_report_json or {}),
        error_message=str(error_message or ""),
        started_at=started_at,
        finished_at=finished_at,
    )


class PostgresDraftWorkbenchStore(BaseDraftWorkbenchStore):
    """基于 PGPoolManager 的审核工作台持久化存储。"""

    def __init__(self, pg_pool: Any) -> None:
        self._pool = pg_pool

    def _query_rows_sync(self, sql: str, params: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
        try:
            with self._pool.sync_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(sql, params)
                    return list(cur.fetchall())
        except Exception as exc:
            raise LLMAppError(f"查询 PostgreSQL 工作台数据失败: {exc}", code="pg_io_error") from exc

    def _create_draft_sync(self, draft: DraftSummary) -> DraftSummary:
        params = (
            draft.draft_id,
            draft.doc_id,
            draft.source_filename,
            draft.staging_dir,
            draft.status.value,
            draft.risk_level.value,
            Jsonb(draft.qa_report),
            Jsonb(draft.agent_audit_report),
            Jsonb([p.model_dump(mode="json") for p in draft.image_patches]),
            Jsonb(draft.chunk_preview_summary),
            Jsonb(draft.doc_metadata),
            draft.error_message,
            draft.created_at,
            draft.updated_at,
        )
        try:
            with self._pool.sync_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(SQL_INSERT_DRAFT, params)
                conn.commit()
        except Exception as exc:
            raise LLMAppError(f"写入草稿失败: {exc}", code="pg_io_error") from exc
        return draft

    def _update_draft_sync(self, draft: DraftSummary) -> DraftSummary:
        params = (
            draft.doc_id,
            draft.source_filename,
            draft.staging_dir,
            draft.status.value,
            draft.risk_level.value,
            Jsonb(draft.qa_report),
            Jsonb(draft.agent_audit_report),
            Jsonb([p.model_dump(mode="json") for p in draft.image_patches]),
            Jsonb(draft.chunk_preview_summary),
            Jsonb(draft.doc_metadata),
            draft.error_message,
            draft.updated_at,
            draft.draft_id,
        )
        try:
            with self._pool.sync_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(SQL_UPDATE_DRAFT, params)
                    updated = cur.rowcount
                conn.commit()
        except Exception as exc:
            raise LLMAppError(f"更新草稿失败 id={draft.draft_id}: {exc}", code="pg_io_error") from exc
        if updated == 0:
            raise DraftNotFoundError(draft.draft_id)
        return draft

    def _save_annotations_sync(
        self,
        doc_id: str,
        items: list[ChunkAnnotationInput],
    ) -> list[ChunkAnnotationRecord]:
        now = datetime.now(timezone.utc)
        saved: list[ChunkAnnotationRecord] = []
        try:
            with self._pool.sync_connection() as conn:
                saved = self._upsert_annotations_conn(conn, doc_id, items, now)
                conn.commit()
        except Exception as exc:
            raise LLMAppError(f"保存切块标注失败 doc_id={doc_id}: {exc}", code="pg_io_error") from exc
        return saved

    def _upsert_annotations_conn(
        self,
        conn: Any,
        doc_id: str,
        items: list[ChunkAnnotationInput],
        now: datetime,
    ) -> list[ChunkAnnotationRecord]:
        saved: list[ChunkAnnotationRecord] = []
        with conn.cursor() as cur:
            for item in items:
                ann_id = f"{ANNOTATION_ID_PREFIX}{uuid.uuid4().hex[:12]}"
                cur.execute(
                    SQL_UPSERT_ANNOTATION,
                    (
                        ann_id,
                        doc_id,
                        item.heading_path,
                        item.content_hash,
                        list(item.aliases),
                        list(item.linked_db_tables),
                        item.is_ignored,
                        item.custom_notes,
                        AnnotationStatus.ACTIVE.value,
                        now,
                    ),
                )
                saved.append(
                    ChunkAnnotationRecord(
                        annotation_id=ann_id,
                        doc_id=doc_id,
                        heading_path=item.heading_path,
                        content_hash=item.content_hash,
                        aliases=list(item.aliases),
                        linked_db_tables=list(item.linked_db_tables),
                        is_ignored=item.is_ignored,
                        custom_notes=item.custom_notes,
                        status=AnnotationStatus.ACTIVE,
                        updated_at=now,
                        inheritance_state="inherited_active",
                    )
                )
        return saved

    async def create_draft(self, draft: DraftSummary) -> DraftSummary:
        return await asyncio.to_thread(self._create_draft_sync, draft)

    async def get_draft(self, draft_id: str) -> DraftSummary | None:
        rows = await asyncio.to_thread(self._query_rows_sync, SQL_SELECT_DRAFT_BY_ID, (draft_id,))
        return _row_to_draft(rows[0]) if rows else None

    async def list_drafts(self, status: DraftStatus | None = None) -> list[DraftSummary]:
        rows = await asyncio.to_thread(self._query_rows_sync, SQL_SELECT_DRAFTS, ())
        items = [_row_to_draft(r) for r in rows]
        if status is not None:
            items = [d for d in items if d.status == status]
        return items

    async def update_draft(self, draft: DraftSummary) -> DraftSummary:
        return await asyncio.to_thread(self._update_draft_sync, draft)

    async def lookup_annotations_for_doc(self, doc_id: str) -> list[ChunkAnnotationRecord]:
        rows = await asyncio.to_thread(self._query_rows_sync, SQL_SELECT_ANNOTATIONS_BY_DOC, (doc_id,))
        return [_row_to_annotation(r) for r in rows]

    async def save_annotations(
        self,
        doc_id: str,
        items: list[ChunkAnnotationInput],
    ) -> list[ChunkAnnotationRecord]:
        if not items:
            return []
        return await asyncio.to_thread(self._save_annotations_sync, doc_id, items)

    async def list_online_docs(
        self,
        keyword: str = "",
        index_namespace: str = DEFAULT_INDEX_NAMESPACE,
    ) -> list[OnlineDocSummary]:
        rows = await asyncio.to_thread(self._query_rows_sync, SQL_SELECT_ONLINE_DOCS, (index_namespace,))
        docs = [_row_to_online_doc(r) for r in rows]
        kw = keyword.strip().lower()
        if kw:
            docs = [d for d in docs if kw in d.doc_id.lower() or kw in d.system_module.lower()]
        return docs

    async def get_online_doc(
        self,
        doc_id: str,
        index_namespace: str = DEFAULT_INDEX_NAMESPACE,
    ) -> OnlineDocSummary | None:
        rows = await asyncio.to_thread(
            self._query_rows_sync,
            SQL_SELECT_ONLINE_DOC_BY_ID,
            (index_namespace, doc_id),
        )
        return _row_to_online_doc(rows[0]) if rows else None

    async def list_ingestion_runs(self, limit: int = DEFAULT_RUNS_LIMIT) -> list[IngestionRunItem]:
        rows = await asyncio.to_thread(self._query_rows_sync, SQL_SELECT_RUNS, (limit,))
        return [_row_to_run(r) for r in rows]

    async def get_kb_state(self, index_namespace: str = DEFAULT_INDEX_NAMESPACE) -> KBStateSummary:
        rows = await asyncio.to_thread(self._query_rows_sync, SQL_SELECT_KB_STATE, (index_namespace,))
        if not rows:
            return KBStateSummary(
                vector_backend=DEFAULT_VECTOR_BACKEND,
                index_namespace=index_namespace,
                revision=0,
                embedding_model=DEFAULT_EMBEDDING_MODEL,
            )
        ns, revision, embedding_model = rows[0]
        return KBStateSummary(
            vector_backend=DEFAULT_VECTOR_BACKEND,
            index_namespace=str(ns),
            revision=int(revision or 0),
            embedding_model=str(embedding_model or DEFAULT_EMBEDDING_MODEL),
        )


__all__ = [
    "BaseDraftWorkbenchStore",
    "LocalDraftWorkbenchStore",
    "PostgresDraftWorkbenchStore",
    "resolve_annotation_inheritance",
]
