"""增量文档同步服务（Diff -> QA Gate[单篇隔离] -> 咨询锁 -> PG 事务 + 向量写入 + 失败补偿回滚）。"""
from __future__ import annotations

from contextlib import nullcontext
from datetime import datetime, timezone
import logging
from pathlib import Path
import time
from typing import Any, Sequence
import uuid

from engine.ingestion.config import RUN_ID_HEX_LEN, RUN_ID_PREFIX, IngestionSettings
from engine.ingestion.exceptions import (
    CompensationFailedError,
    IngestionConfigError,
    VectorIndexWriteError,
)
from engine.ingestion.interfaces import (
    BaseDocChunker,
    BaseIngestionStore,
    BaseQAChecker,
    BaseVectorIndexWriter,
    NoopVectorIndexWriter,
)
from engine.ingestion.schemas import (
    ChildChunkRecord,
    DocumentDiff,
    ExistingDocState,
    IngestionQAReport,
    IngestionRunRecord,
    IngestionRunStatus,
    ParsedDocumentBundle,
    SourceDocument,
    SyncSummary,
    TransactionSnapshot,
)
from engine.ingestion.sync_helpers import (
    is_bundle_modified,
    load_source_documents,
    partition_qa_results,
)

logger = logging.getLogger(__name__)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _new_run_id() -> str:
    return f"{RUN_ID_PREFIX}{uuid.uuid4().hex[:RUN_ID_HEX_LEN]}"


class IncrementalSyncService:
    """文档增量同步编排器。"""

    def __init__(
        self,
        chunker: BaseDocChunker,
        qa_checker: BaseQAChecker,
        store: BaseIngestionStore | None = None,
        vector_writer: BaseVectorIndexWriter | None = None,
        settings: IngestionSettings | None = None,
    ) -> None:
        self._chunker = chunker
        self._qa_checker = qa_checker
        self._store = store
        self._vector_writer = vector_writer or NoopVectorIndexWriter()
        self._settings = settings or IngestionSettings()

    def sync(
        self,
        source_dir: Path | None = None,
        qa_only: bool = False,
        dry_run: bool = False,
        quiet_sec: float = 0.0,
        per_doc_isolate: bool | None = None,
    ) -> SyncSummary:
        started_monotonic = time.perf_counter()
        started_at = _utc_now()
        run_id = _new_run_id()
        isolate = self._settings.per_doc_isolate if per_doc_isolate is None else per_doc_isolate
        source_docs, quiet_skipped = load_source_documents(
            source_dir or self._settings.source_dir, quiet_sec=quiet_sec
        )
        bundles = [self._chunker.parse(d.doc_id, d.rel_path, d.raw_text) for d in source_docs]
        qa_report = self._qa_checker.check(source_docs, bundles)

        if qa_only:
            status = IngestionRunStatus.COMPLETED if qa_report.passed else IngestionRunStatus.QA_FAILED
            diff = DocumentDiff(unchanged=[d.doc_id for d in source_docs])
            return self._build_summary(
                run_id, status, False, True, diff, qa_report, bundles, 0, started_monotonic
            )

        lock_ctx = self._advisory_lock_ctx(dry_run)
        with lock_ctx as acquired:
            if not acquired:
                logger.warning("ingestion skipped due to busy advisory_lock run_id=%s", run_id)
                return self._build_summary(
                    run_id, IngestionRunStatus.SKIPPED, dry_run, False,
                    DocumentDiff(), qa_report, bundles, 0, started_monotonic,
                    error_message="advisory_lock_busy",
                )
            return self._execute_locked_sync(
                run_id, dry_run, isolate, source_docs, bundles, qa_report,
                quiet_skipped, started_at, started_monotonic,
            )

    def _advisory_lock_ctx(self, dry_run: bool) -> Any:
        if dry_run or self._store is None or not hasattr(self._store, "advisory_lock"):
            return nullcontext(True)
        return self._store.advisory_lock(self._settings.advisory_lock_id)

    def _execute_locked_sync(
        self,
        run_id: str,
        dry_run: bool,
        isolate: bool,
        source_docs: list[SourceDocument],
        bundles: list[ParsedDocumentBundle],
        qa_report: IngestionQAReport,
        quiet_skipped: set[str],
        started_at: datetime,
        started_monotonic: float,
    ) -> SyncSummary:
        existing = (
            self._require_store().list_active_documents()
            if (self._store is not None or not dry_run)
            else {}
        )
        source_docs, bundles, qa_report, quiet_skipped = self._align_ids_with_existing(
            source_docs, bundles, qa_report, quiet_skipped, existing
        )
        if not qa_report.passed and not isolate:
            diff = self._compute_diff(source_docs, bundles, existing, quiet_skipped)
            return self._handle_qa_failure(
                run_id, dry_run, diff, qa_report, bundles, started_at, started_monotonic
            )

        valid_docs, valid_bundles, skipped_docs = partition_qa_results(source_docs, bundles, qa_report)
        protected_ids = quiet_skipped | {item["doc_id"] for item in skipped_docs}
        diff = self._compute_diff(valid_docs, valid_bundles, existing, protected_ids)

        if not qa_report.passed and not valid_docs and not diff.deleted:
            return self._handle_qa_failure(
                run_id, dry_run, diff, qa_report, bundles, started_at, started_monotonic, skipped_docs
            )
        if dry_run:
            return self._build_summary(
                run_id, IngestionRunStatus.DRY_RUN, True, False, diff, qa_report,
                valid_bundles, 0, started_monotonic, skipped_docs=skipped_docs,
            )
        return self._apply_live_sync(
            run_id, diff, qa_report, valid_bundles, skipped_docs, started_at, started_monotonic
        )

    def _align_ids_with_existing(
        self,
        source_docs: list[SourceDocument],
        bundles: list[ParsedDocumentBundle],
        qa_report: IngestionQAReport,
        quiet_skipped: set[str],
        existing: dict[str, ExistingDocState],
    ) -> tuple[list[SourceDocument], list[ParsedDocumentBundle], IngestionQAReport, set[str]]:
        """对齐工作台审批落盘文档（同步映射 docs/bundles/qa_report/quiet_skipped），避免误删与 QA 脱钩。"""
        if not existing:
            return source_docs, bundles, qa_report, quiet_skipped
        rel_to_id = {st.rel_path: did for did, st in existing.items() if st.rel_path}
        if not rel_to_id:
            return source_docs, bundles, qa_report, quiet_skipped
        aligned_docs: list[SourceDocument] = []
        aligned_bundles: list[ParsedDocumentBundle] = []
        id_remap: dict[str, str] = {}
        for doc, bundle in zip(source_docs, bundles):
            mapped_id = rel_to_id.get(doc.rel_path)
            if mapped_id and doc.doc_id not in existing and mapped_id != doc.doc_id:
                id_remap[doc.doc_id] = mapped_id
                aligned_docs.append(doc.model_copy(update={"doc_id": mapped_id}))
                aligned_bundles.append(self._chunker.parse(mapped_id, doc.rel_path, doc.raw_text))
            else:
                aligned_docs.append(doc)
                aligned_bundles.append(bundle)
        mapped_quiet = {rel_to_id.get(qid, qid) for qid in quiet_skipped}
        if id_remap and qa_report.issues:
            remapped_issues = [
                issue.model_copy(update={"doc_id": id_remap.get(issue.doc_id, issue.doc_id)})
                for issue in qa_report.issues
            ]
            qa_report = qa_report.model_copy(update={"issues": remapped_issues})
        return aligned_docs, aligned_bundles, qa_report, mapped_quiet

    def _require_store(self) -> BaseIngestionStore:
        if self._store is None:
            raise IngestionConfigError("执行非 qa-only 同步需要配置有效的 BaseIngestionStore")
        return self._store

    def _compute_diff(
        self,
        source_docs: Sequence[SourceDocument],
        bundles: Sequence[ParsedDocumentBundle],
        existing: dict[str, ExistingDocState],
        protected_ids: set[str] | None = None,
    ) -> DocumentDiff:
        bundle_map = {b.document.doc_id: b for b in bundles}
        protected = protected_ids or set()
        added: list[str] = []
        modified: list[str] = []
        unchanged: list[str] = []

        for doc in source_docs:
            prev = existing.get(doc.doc_id)
            if prev is None:
                added.append(doc.doc_id)
            elif is_bundle_modified(doc, bundle_map[doc.doc_id], prev):
                modified.append(doc.doc_id)
            else:
                unchanged.append(doc.doc_id)

        current_ids = {d.doc_id for d in source_docs}
        deleted = sorted(
            doc_id for doc_id in existing if doc_id not in current_ids and doc_id not in protected
        )
        return DocumentDiff(added=added, modified=modified, deleted=deleted, unchanged=unchanged)

    def _handle_qa_failure(
        self,
        run_id: str,
        dry_run: bool,
        diff: DocumentDiff,
        qa_report: IngestionQAReport,
        bundles: Sequence[ParsedDocumentBundle],
        started_at: datetime,
        started_monotonic: float,
        skipped_docs: list[dict[str, Any]] | None = None,
    ) -> SyncSummary:
        err_msg = f"入库质检未通过: errors={qa_report.error_count}, warnings={qa_report.warning_count}"
        logger.warning("ingestion qa_failed run_id=%s errors=%d", run_id, qa_report.error_count)
        if not dry_run and self._store is not None:
            self._store.record_run(
                IngestionRunRecord(
                    run_id=run_id,
                    status=IngestionRunStatus.QA_FAILED,
                    docs_added=len(diff.added),
                    docs_updated=len(diff.modified),
                    docs_deleted=len(diff.deleted),
                    qa_report=qa_report,
                    skipped_docs=list(skipped_docs or []),
                    error_message=err_msg,
                    started_at=started_at,
                    finished_at=_utc_now(),
                )
            )
        return self._build_summary(
            run_id=run_id,
            status=IngestionRunStatus.QA_FAILED,
            dry_run=dry_run,
            qa_only=False,
            diff=diff,
            qa_report=qa_report,
            bundles=bundles,
            stale_qa_marked=0,
            started_monotonic=started_monotonic,
            error_message=err_msg,
            skipped_docs=skipped_docs,
        )

    def _apply_live_sync(
        self,
        run_id: str,
        diff: DocumentDiff,
        qa_report: IngestionQAReport,
        bundles: Sequence[ParsedDocumentBundle],
        skipped_docs: list[dict[str, Any]],
        started_at: datetime,
        started_monotonic: float,
    ) -> SyncSummary:
        store = self._require_store()
        bundle_map = {b.document.doc_id: b for b in bundles}
        upserts = [bundle_map[doc_id] for doc_id in (diff.added + diff.modified)]
        run_record = IngestionRunRecord(
            run_id=run_id,
            status=IngestionRunStatus.RUNNING,
            docs_added=len(diff.added),
            docs_updated=len(diff.modified),
            docs_deleted=len(diff.deleted),
            qa_report=qa_report,
            skipped_docs=skipped_docs,
            started_at=started_at,
        )

        if not upserts and not diff.deleted:
            run_record.status = IngestionRunStatus.COMPLETED
            run_record.finished_at = _utc_now()
            store.record_run(run_record)
            return self._build_summary(
                run_id, IngestionRunStatus.COMPLETED, False, False, diff, qa_report,
                bundles, 0, started_monotonic, skipped_docs=skipped_docs,
            )

        snapshot = store.apply_sync(
            run=run_record,
            upserts=upserts,
            deleted_doc_ids=diff.deleted,
            changed_doc_ids=diff.modified + diff.deleted,
        )
        self._apply_vectors_with_rollback(run_id, store, snapshot, upserts, diff)
        store.mark_run_status(run_id, IngestionRunStatus.COMPLETED, finished_at=_utc_now())

        summary = self._build_summary(
            run_id, IngestionRunStatus.COMPLETED, False, False, diff, qa_report,
            bundles, snapshot.stale_qa_count, started_monotonic, skipped_docs=skipped_docs,
        )
        logger.info(
            "ingestion completed run_id=%s added=%d updated=%d deleted=%d skipped=%d stale_qa=%d duration_ms=%d",
            run_id, len(diff.added), len(diff.modified), len(diff.deleted),
            len(skipped_docs), snapshot.stale_qa_count, summary.duration_ms,
        )
        return summary

    def _apply_vectors_with_rollback(
        self,
        run_id: str,
        store: BaseIngestionStore,
        snapshot: TransactionSnapshot,
        upserts: Sequence[ParsedDocumentBundle],
        diff: DocumentDiff,
    ) -> None:
        written_upserts: list[str] = []
        written_deletes: list[str] = []
        try:
            for doc_id in diff.deleted:
                self._vector_writer.delete_doc_chunks(doc_id)
                written_deletes.append(doc_id)
            for bundle in upserts:
                self._vector_writer.upsert_chunks(bundle.document.doc_id, bundle.children)
                written_upserts.append(bundle.document.doc_id)
        except Exception as exc:
            err_msg = f"向量索引写入失败: {exc}"
            logger.error("ingestion vector_write_failed run_id=%s err=%s", run_id, err_msg)
            self._compensate_vectors(snapshot, written_upserts, written_deletes, set(diff.added))
            try:
                store.rollback_sync(
                    run_id=run_id,
                    snapshot=snapshot,
                    added_doc_ids=diff.added,
                    error_message=err_msg,
                )
            except Exception as rb_exc:
                raise CompensationFailedError(
                    f"向量写入失败且 PG 回滚失败: {rb_exc}",
                    run_id=run_id,
                ) from rb_exc
            raise VectorIndexWriteError(err_msg, run_id=run_id, rolled_back=True) from exc

    def _compensate_vectors(
        self,
        snapshot: TransactionSnapshot,
        written_upserts: list[str],
        written_deletes: list[str],
        added_ids: set[str],
    ) -> None:
        prev_map = {b.document.doc_id: b for b in snapshot.previous_bundles}
        for doc_id in written_upserts:
            self._compensate_one_upsert(doc_id, added_ids, prev_map)
        for doc_id in written_deletes:
            self._restore_deleted_vector(doc_id, prev_map)

    def _compensate_one_upsert(
        self,
        doc_id: str,
        added_ids: set[str],
        prev_map: dict[str, ParsedDocumentBundle],
    ) -> None:
        try:
            if doc_id in added_ids:
                self._vector_writer.delete_doc_chunks(doc_id)
            elif doc_id in prev_map:
                children = self._rebuild_prev_children(prev_map[doc_id])
                self._vector_writer.upsert_chunks(doc_id, children)
        except Exception as comp_exc:
            logger.warning("vector compensation skipped doc_id=%s err=%s", doc_id, comp_exc)

    def _restore_deleted_vector(
        self,
        doc_id: str,
        prev_map: dict[str, ParsedDocumentBundle],
    ) -> None:
        if doc_id not in prev_map:
            return
        try:
            children = self._rebuild_prev_children(prev_map[doc_id])
            self._vector_writer.upsert_chunks(doc_id, children)
        except Exception as comp_exc:
            logger.warning("vector restore skipped doc_id=%s err=%s", doc_id, comp_exc)

    def _rebuild_prev_children(self, prev_bundle: ParsedDocumentBundle) -> list[ChildChunkRecord]:
        if prev_bundle.children:
            return list(prev_bundle.children)
        root_parents = [p for p in prev_bundle.parents if p.level == 0]
        if not root_parents:
            return []
        rebuilt = self._chunker.parse(
            prev_bundle.document.doc_id,
            prev_bundle.document.rel_path,
            root_parents[0].content,
        )
        return rebuilt.children

    def _build_summary(
        self,
        run_id: str,
        status: IngestionRunStatus,
        dry_run: bool,
        qa_only: bool,
        diff: DocumentDiff,
        qa_report: IngestionQAReport,
        bundles: Sequence[ParsedDocumentBundle],
        stale_qa_marked: int,
        started_monotonic: float,
        error_message: str = "",
        skipped_docs: list[dict[str, Any]] | None = None,
    ) -> SyncSummary:
        duration_ms = int((time.perf_counter() - started_monotonic) * 1000)
        return SyncSummary(
            run_id=run_id,
            status=status,
            index_namespace=self._settings.index_namespace,
            dry_run=dry_run,
            qa_only=qa_only,
            diff=diff,
            qa_report=qa_report,
            total_docs=len(bundles),
            total_parents=sum(len(b.parents) for b in bundles),
            total_children=sum(len(b.children) for b in bundles),
            stale_qa_marked=stale_qa_marked,
            skipped_docs=list(skipped_docs or []),
            duration_ms=duration_ms,
            error_message=error_message,
        )
