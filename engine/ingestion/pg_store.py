"""基于 psycopg_pool 的 PostgreSQL 增量入库存储实现（同步事务 + Windows 安全）。"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import logging
import re
from typing import Any, Iterator, Sequence
from urllib.parse import urlsplit, urlunsplit

from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from engine.ingestion import pg_sql
from engine.ingestion.config import (
    DEFAULT_PG_CONNECT_TIMEOUT_SEC,
    DEFAULT_PG_POOL_MAX_SIZE,
    DEFAULT_PG_POOL_MIN_SIZE,
    DEFAULT_STALE_REASON,
)
from engine.ingestion.exceptions import IngestionConfigError, IngestionStoreError
from engine.ingestion.interfaces import BaseIngestionStore
from engine.ingestion.schemas import (
    ChunkMappingRecord,
    DocumentRecord,
    DocumentStatus,
    ExistingDocState,
    GoldenQAStaleSnapshot,
    IngestionRunRecord,
    IngestionRunStatus,
    ParentChunkRecord,
    ParsedDocumentBundle,
    TransactionSnapshot,
)

logger = logging.getLogger(__name__)


_KV_SECRET_RE = re.compile(r"(?i)\b(password|passfile)\s*=\s*(?:'(?:\\.|[^'])*'|\"(?:\\.|[^\"])*\"|\S+)")
_PG_URI_PREFIXES = ("postgresql://", "postgres://")


def mask_dsn(dsn: str) -> str:
    """脱敏 PostgreSQL DSN（支持 URI 密码、查询参数与 libpq 键值串），严禁泄露凭据。"""
    if not dsn:
        return ""
    stripped = dsn.strip()
    if stripped.lower().startswith(_PG_URI_PREFIXES):
        try:
            parts = urlsplit(stripped)
            host_port = parts.hostname or ""
            if parts.port:
                host_port = f"{host_port}:{parts.port}"
            netloc = f"{parts.username}:***@{host_port}" if parts.username else host_port
            return urlunsplit((parts.scheme, netloc, parts.path, "", ""))
        except ValueError:
            return "***"
    return _KV_SECRET_RE.sub(r"\1=***", dsn)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _group_parents_by_doc(rows: Sequence[tuple[Any, ...]]) -> dict[str, list[ParentChunkRecord]]:
    grouped: dict[str, list[ParentChunkRecord]] = {}
    for pid, did, level, hp, content, clen, chash, meta in rows:
        grouped.setdefault(str(did), []).append(
            ParentChunkRecord(
                parent_id=str(pid),
                doc_id=str(did),
                level=int(level),
                heading_path=str(hp),
                content=str(content),
                char_len=int(clen),
                content_hash=str(chash),
                extra_meta=dict(meta) if isinstance(meta, dict) else {},
            )
        )
    return grouped


def _group_mappings_by_doc(rows: Sequence[tuple[Any, ...]]) -> dict[str, list[ChunkMappingRecord]]:
    grouped: dict[str, list[ChunkMappingRecord]] = {}
    for cid, pid, did, idx, chash, ver, meta in rows:
        grouped.setdefault(str(did), []).append(
            ChunkMappingRecord(
                child_id=str(cid),
                parent_id=str(pid),
                doc_id=str(did),
                chunk_index=int(idx),
                content_hash=str(chash),
                version=str(ver or ""),
                extra_meta=dict(meta) if isinstance(meta, dict) else {},
            )
        )
    return grouped


def _build_existing_states(
    doc_rows: Sequence[tuple[Any, ...]],
    parent_rows: Sequence[tuple[Any, ...]],
    mapping_rows: Sequence[tuple[Any, ...]],
) -> dict[str, ExistingDocState]:
    states: dict[str, ExistingDocState] = {}
    for doc_id, rel_path, doc_hash, status_raw, version in doc_rows:
        states[str(doc_id)] = ExistingDocState(
            doc_id=str(doc_id),
            rel_path=str(rel_path or ""),
            doc_hash=str(doc_hash),
            status=DocumentStatus(str(status_raw or DocumentStatus.ACTIVE.value)),
            version=str(version or ""),
        )
    for doc_id, parent_id, c_hash in parent_rows:
        if str(doc_id) in states:
            states[str(doc_id)].parent_hashes[str(parent_id)] = str(c_hash)
    for doc_id, child_id, c_hash in mapping_rows:
        if str(doc_id) in states:
            states[str(doc_id)].child_hashes[str(child_id)] = str(c_hash)
    return states


class PostgresIngestionStore(BaseIngestionStore):
    """PostgreSQL 增量入库事务存储（psycopg_pool 同步连接池）。"""

    def __init__(
        self,
        dsn: str = "",
        min_size: int = DEFAULT_PG_POOL_MIN_SIZE,
        max_size: int = DEFAULT_PG_POOL_MAX_SIZE,
        connect_timeout: int = DEFAULT_PG_CONNECT_TIMEOUT_SEC,
        pg_pool: Any | None = None,
        stale_reason: str = DEFAULT_STALE_REASON,
    ) -> None:
        self._stale_reason = stale_reason
        self._owns_pool = pg_pool is None
        if pg_pool is not None:
            self._pool = pg_pool
            self._masked_dsn = "<injected-pool>"
            return
        if not dsn.strip():
            raise IngestionConfigError("PostgreSQL 入库存储必须配置 DATABASE_URL")
        self._masked_dsn = mask_dsn(dsn)
        self._pool = ConnectionPool(
            conninfo=dsn,
            min_size=max(1, min_size),
            max_size=max(min_size, max_size),
            kwargs={"connect_timeout": max(1, connect_timeout)},
            open=True,
        )
        logger.info("PostgresIngestionStore initialized dsn=%s", self._masked_dsn)

    @contextmanager
    def _ro_cursor(self) -> Iterator[Any]:
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                yield cur

    @contextmanager
    def _tx_cursor(self) -> Iterator[Any]:
        with self._pool.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    yield cur

    @contextmanager
    def advisory_lock(self, lock_id: int) -> Iterator[bool]:
        """在单一连接会话上获取并释放 PostgreSQL 咨询锁。"""
        with self._pool.connection() as conn:
            acquired = self._try_acquire_advisory(conn, lock_id)
            try:
                yield acquired
            finally:
                if acquired:
                    self._release_advisory(conn, lock_id)

    def _try_acquire_advisory(self, conn: Any, lock_id: int) -> bool:
        with conn.cursor() as cur:
            cur.execute(pg_sql.SQL_TRY_ADVISORY_LOCK, (lock_id,))
            row = cur.fetchone()
            return bool(row and row[0])

    def _release_advisory(self, conn: Any, lock_id: int) -> None:
        with conn.cursor() as cur:
            cur.execute(pg_sql.SQL_ADVISORY_UNLOCK, (lock_id,))

    def close(self) -> None:
        """关闭自建连接池。"""
        if self._owns_pool and self._pool is not None:
            self._pool.close()
            logger.info("PostgresIngestionStore closed dsn=%s", self._masked_dsn)

    def list_active_documents(self) -> dict[str, ExistingDocState]:
        try:
            with self._ro_cursor() as cur:
                cur.execute(pg_sql.SQL_LIST_DOCS)
                doc_rows = cur.fetchall()
                cur.execute(pg_sql.SQL_LIST_PARENT_HASHES)
                parent_rows = cur.fetchall()
                cur.execute(pg_sql.SQL_LIST_MAPPING_HASHES)
                mapping_rows = cur.fetchall()
        except Exception as exc:
            raise IngestionStoreError(f"查询库内文档状态失败: {exc}") from exc
        return _build_existing_states(doc_rows, parent_rows, mapping_rows)

    def apply_sync(
        self,
        run: IngestionRunRecord,
        upserts: Sequence[ParsedDocumentBundle],
        deleted_doc_ids: Sequence[str],
        changed_doc_ids: Sequence[str],
    ) -> TransactionSnapshot:
        try:
            with self._tx_cursor() as cur:
                return self._apply_sync_in_tx(
                    cur, run, upserts, deleted_doc_ids, changed_doc_ids
                )
        except IngestionStoreError:
            raise
        except Exception as exc:
            raise IngestionStoreError(f"执行增量同步 PG 事务失败 run_id={run.run_id}: {exc}") from exc

    def _apply_sync_in_tx(
        self,
        cur: Any,
        run: IngestionRunRecord,
        upserts: Sequence[ParsedDocumentBundle],
        deleted_doc_ids: Sequence[str],
        changed_doc_ids: Sequence[str],
    ) -> TransactionSnapshot:
        affected_ids = [b.document.doc_id for b in upserts] + list(deleted_doc_ids)
        self._insert_run_row(cur, run)
        prev_bundles = self._snapshot_bundles(cur, affected_ids)
        prev_qa = self._snapshot_golden_qa(cur, list(changed_doc_ids))
        if deleted_doc_ids:
            cur.execute(pg_sql.SQL_DELETE_DOCS, (list(deleted_doc_ids),))
        for bundle in upserts:
            self._upsert_bundle(cur, bundle)
        stale_count = self._mark_golden_qa_stale(cur, list(changed_doc_ids))
        return TransactionSnapshot(
            run_id=run.run_id,
            stale_qa_count=stale_count,
            previous_bundles=prev_bundles,
            previous_golden_qa=prev_qa,
        )

    def mark_run_status(
        self,
        run_id: str,
        status: IngestionRunStatus,
        error_message: str = "",
        finished_at: datetime | None = None,
    ) -> None:
        try:
            with self._tx_cursor() as cur:
                cur.execute(
                    pg_sql.SQL_UPDATE_RUN_STATUS,
                    (status.value, error_message, finished_at or _utc_now(), run_id),
                )
        except Exception as exc:
            raise IngestionStoreError(f"更新同步运行状态失败 run_id={run_id}: {exc}") from exc

    def rollback_sync(
        self,
        run_id: str,
        snapshot: TransactionSnapshot,
        added_doc_ids: Sequence[str],
        error_message: str,
    ) -> None:
        try:
            with self._tx_cursor() as cur:
                self._rollback_sync_in_tx(cur, run_id, snapshot, added_doc_ids, error_message)
        except Exception as exc:
            raise IngestionStoreError(f"回滚同步事务失败 run_id={run_id}: {exc}") from exc

    def _rollback_sync_in_tx(
        self,
        cur: Any,
        run_id: str,
        snapshot: TransactionSnapshot,
        added_doc_ids: Sequence[str],
        error_message: str,
    ) -> None:
        if added_doc_ids:
            cur.execute(pg_sql.SQL_DELETE_DOCS, (list(added_doc_ids),))
        for bundle in snapshot.previous_bundles:
            self._upsert_bundle(cur, bundle)
        for qa in snapshot.previous_golden_qa:
            cur.execute(
                pg_sql.SQL_RESTORE_GOLDEN_QA,
                (qa.is_stale, qa.status, qa.stale_reason, qa.version, qa.qa_id),
            )
        cur.execute(
            pg_sql.SQL_UPDATE_RUN_STATUS,
            (IngestionRunStatus.ROLLED_BACK.value, error_message, _utc_now(), run_id),
        )

    def record_run(self, run: IngestionRunRecord) -> None:
        try:
            with self._tx_cursor() as cur:
                self._insert_run_row(cur, run)
        except Exception as exc:
            raise IngestionStoreError(f"记录同步审计日志失败 run_id={run.run_id}: {exc}") from exc

    def _insert_run_row(self, cur: Any, run: IngestionRunRecord) -> None:
        qa_payload = run.qa_report.model_dump(mode="json")
        if run.skipped_docs:
            qa_payload["skipped_docs"] = list(run.skipped_docs)
        cur.execute(
            pg_sql.SQL_UPSERT_RUN,
            (
                run.run_id,
                run.status.value,
                run.docs_added,
                run.docs_updated,
                run.docs_deleted,
                Jsonb(qa_payload),
                run.error_message,
                run.started_at,
                run.finished_at,
            ),
        )

    def _upsert_bundle(self, cur: Any, bundle: ParsedDocumentBundle) -> None:
        doc = bundle.document
        cur.execute(
            pg_sql.SQL_UPSERT_DOC,
            (
                doc.doc_id,
                doc.rel_path,
                doc.doc_hash,
                doc.status.value,
                doc.version,
                doc.system_module,
                Jsonb(doc.frontmatter),
            ),
        )
        cur.execute(pg_sql.SQL_DELETE_MAPPINGS_DOC, (doc.doc_id,))
        cur.execute(pg_sql.SQL_DELETE_PARENTS_DOC, (doc.doc_id,))
        if bundle.parents:
            parent_params = [
                (
                    p.parent_id,
                    p.doc_id,
                    p.level,
                    p.heading_path,
                    p.content,
                    p.char_len,
                    p.content_hash,
                    Jsonb(p.extra_meta),
                )
                for p in bundle.parents
            ]
            cur.executemany(pg_sql.SQL_INSERT_PARENT, parent_params)
        if bundle.mappings:
            mapping_params = [
                (
                    m.child_id,
                    m.parent_id,
                    m.doc_id,
                    m.chunk_index,
                    m.content_hash,
                    m.version,
                    Jsonb(m.extra_meta),
                )
                for m in bundle.mappings
            ]
            cur.executemany(pg_sql.SQL_INSERT_MAPPING, mapping_params)

    def _snapshot_bundles(self, cur: Any, doc_ids: list[str]) -> list[ParsedDocumentBundle]:
        if not doc_ids:
            return []
        cur.execute(pg_sql.SQL_SELECT_DOCS_BY_IDS, (doc_ids,))
        doc_rows = cur.fetchall()
        if not doc_rows:
            return []
        cur.execute(pg_sql.SQL_SELECT_PARENTS_BY_DOC_IDS, (doc_ids,))
        parents_by_doc = _group_parents_by_doc(cur.fetchall())
        cur.execute(pg_sql.SQL_SELECT_MAPPINGS_BY_DOC_IDS, (doc_ids,))
        mappings_by_doc = _group_mappings_by_doc(cur.fetchall())

        bundles: list[ParsedDocumentBundle] = []
        for did, rel_path, dhash, status_raw, ver, sys_mod, fm, updated_at in doc_rows:
            doc_rec = DocumentRecord(
                doc_id=str(did),
                rel_path=str(rel_path or ""),
                doc_hash=str(dhash),
                status=DocumentStatus(str(status_raw or DocumentStatus.ACTIVE.value)),
                version=str(ver or ""),
                system_module=str(sys_mod or ""),
                frontmatter=dict(fm) if isinstance(fm, dict) else {},
                updated_at=updated_at,
            )
            bundles.append(
                ParsedDocumentBundle(
                    document=doc_rec,
                    parents=parents_by_doc.get(str(did), []),
                    mappings=mappings_by_doc.get(str(did), []),
                )
            )
        return bundles

    def _snapshot_golden_qa(self, cur: Any, changed_doc_ids: list[str]) -> list[GoldenQAStaleSnapshot]:
        if not changed_doc_ids:
            return []
        cur.execute(pg_sql.SQL_SELECT_GOLDEN_QA_FOR_STALE, (changed_doc_ids, changed_doc_ids))
        rows = cur.fetchall()
        return [
            GoldenQAStaleSnapshot(
                qa_id=str(qa_id),
                is_stale=bool(is_stale),
                status=str(status_val),
                stale_reason=str(stale_reason or ""),
                version=int(version),
            )
            for qa_id, is_stale, status_val, stale_reason, version in rows
        ]

    def _mark_golden_qa_stale(self, cur: Any, changed_doc_ids: list[str]) -> int:
        if not changed_doc_ids:
            return 0
        cur.execute(
            pg_sql.SQL_MARK_GOLDEN_QA_STALE,
            (self._stale_reason, changed_doc_ids, changed_doc_ids),
        )
        return len(cur.fetchall())
