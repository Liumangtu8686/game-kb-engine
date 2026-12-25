"""草稿 5 态流转与线上文档归档删除处理器（uploaded -> script_cleaned -> agent_reviewed -> pending_review/approved -> indexed）。"""
from __future__ import annotations

from contextlib import contextmanager
import logging
from pathlib import Path
import shutil
from typing import Any, Iterator, Sequence
import uuid

import httpx
from psycopg.types.json import Jsonb

from engine.ingestion import pgvector_sql
from engine.ingestion.chunker import compute_content_hash
from engine.ingestion.config import (
    DOCX_EXTENSION,
    DRAFT_ID_PREFIX,
    RUN_ID_HEX_LEN,
    STAGING_DIR_NAME,
    IngestionSettings,
)
from engine.ingestion.docx_converter import convert_docx_to_markdown
from engine.ingestion.draft_helpers import (
    archive_doc_files,
    build_chunk_preview_summary,
    collect_section_hashes,
    compute_draft_risk,
    notify_retrieval_reload,
    promote_staging_to_data,
    row_to_draft_record,
)
from engine.ingestion.exceptions import DraftProcessingError
from engine.ingestion.interfaces import BaseDocChunker, BaseDocumentReviewAgent, BaseQAChecker
from engine.ingestion.pgvector_writer import PgVectorIndexWriter, inherit_annotations_in_tx
from engine.ingestion.qa_checker import MarkdownIngestionQAChecker
from engine.ingestion.schemas import (
    DraftRiskLevel,
    DraftStatus,
    IngestionDraftRecord,
    IngestionQAReport,
    SourceDocument,
)

logger = logging.getLogger(__name__)


def _new_draft_id() -> str:
    return f"{DRAFT_ID_PREFIX}{uuid.uuid4().hex[:RUN_ID_HEX_LEN]}"


class DraftProcessor:
    """管理 ingestion_drafts 5 态生命周期、标注继承、原子落盘与线上归档删除。"""

    def __init__(
        self,
        chunker: BaseDocChunker,
        qa_checker: BaseQAChecker,
        review_agent: BaseDocumentReviewAgent,
        pgvector_writer: PgVectorIndexWriter,
        settings: IngestionSettings | None = None,
        pg_pool: Any | None = None,
        http_client: httpx.Client | None = None,
    ) -> None:
        self._chunker = chunker
        self._qa_checker = qa_checker
        self._review_agent = review_agent
        self._pgvector_writer = pgvector_writer
        self._settings = settings or IngestionSettings()
        self._pool = pg_pool if pg_pool is not None else pgvector_writer._pool
        self._http_client = http_client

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

    def list_drafts_by_status(self, statuses: Sequence[DraftStatus]) -> list[IngestionDraftRecord]:
        """按状态枚举读取待处理草稿队列。"""
        status_vals = [s.value for s in statuses]
        with self._ro_cursor() as cur:
            cur.execute(pgvector_sql.SQL_SELECT_DRAFTS_BY_STATUS, (status_vals,))
            rows = cur.fetchall()
        return [row_to_draft_record(row) for row in rows]

    def get_draft(self, draft_id: str) -> IngestionDraftRecord | None:
        with self._ro_cursor() as cur:
            cur.execute(pgvector_sql.SQL_SELECT_DRAFT_BY_ID, (draft_id,))
            row = cur.fetchone()
        return row_to_draft_record(row) if row is not None else None

    def create_uploaded_draft(
        self,
        source_file: Path,
        doc_id: str | None = None,
        doc_metadata: dict[str, Any] | None = None,
    ) -> IngestionDraftRecord:
        """将上传源文件拷贝至 .staging/<draft_id>/ 并写入 uploaded 状态草稿。"""
        draft_id = _new_draft_id()
        target_doc_id = doc_id or f"{source_file.stem}.md"
        staging_dir = self._settings.source_dir / STAGING_DIR_NAME / draft_id
        staging_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source_file, staging_dir / source_file.name)
        draft = IngestionDraftRecord(
            draft_id=draft_id,
            doc_id=target_doc_id,
            source_filename=source_file.name,
            staging_dir=str(staging_dir),
            status=DraftStatus.UPLOADED,
            doc_metadata=dict(doc_metadata or {}),
        )
        with self._tx_cursor() as cur:
            cur.execute(
                pgvector_sql.SQL_UPSERT_DRAFT,
                (
                    draft.draft_id, draft.doc_id, draft.source_filename, draft.staging_dir,
                    draft.status.value, draft.risk_level.value, Jsonb(draft.qa_report),
                    Jsonb(draft.agent_audit_report), Jsonb(draft.image_patches),
                    Jsonb(draft.chunk_preview_summary), Jsonb(draft.doc_metadata),
                    draft.error_message,
                ),
            )
        return self.get_draft(draft_id) or draft

    def process_uploaded_draft(self, draft: IngestionDraftRecord) -> IngestionDraftRecord:
        """执行 uploaded -> script_cleaned -> agent_reviewed -> pending_review/approved 流转。"""
        staging_dir = Path(draft.staging_dir)
        try:
            md_text, clean_stats = self._clean_to_markdown(draft, staging_dir)
            qa_report, bundle = self._run_single_doc_qa(draft.doc_id, md_text, staging_dir)
            if not qa_report.passed:
                err = self._format_qa_error(qa_report)
                return self._save_draft_state(
                    draft, DraftStatus.REJECTED, DraftRiskLevel.HIGH,
                    qa_report=qa_report.model_dump(mode="json"), error_message=err,
                )
            draft = self._save_draft_state(
                draft, DraftStatus.SCRIPT_CLEANED, draft.risk_level,
                qa_report=qa_report.model_dump(mode="json"),
            )
            return self._run_agent_and_preview(draft, staging_dir, md_text, clean_stats, bundle, qa_report)
        except Exception as exc:
            logger.exception("draft clean/review failed draft_id=%s", draft.draft_id)
            return self._save_draft_state(
                draft, DraftStatus.REJECTED, DraftRiskLevel.HIGH, error_message=str(exc)
            )

    def _run_agent_and_preview(
        self,
        draft: IngestionDraftRecord,
        staging_dir: Path,
        md_text: str,
        clean_stats: dict[str, Any],
        bundle: Any,
        qa_report: IngestionQAReport,
    ) -> IngestionDraftRecord:
        review_res = self._review_agent.review(
            draft.doc_id, md_text, staging_dir, clean_stats=clean_stats, bundle=bundle
        )
        (staging_dir / draft.doc_id).write_text(review_res.patched_markdown, encoding="utf-8")
        final_bundle = self._chunker.parse(draft.doc_id, draft.doc_id, review_res.patched_markdown)
        with self._tx_cursor() as cur:
            inheritance = inherit_annotations_in_tx(
                cur, draft.doc_id, collect_section_hashes(final_bundle)
            )
        preview = build_chunk_preview_summary(
            final_bundle, inheritance, review_res.uncaptioned_image_count
        )
        risk = compute_draft_risk(qa_report, review_res, clean_stats)
        patches_json = [p.model_dump(mode="json") for p in review_res.image_patches]
        audit_json = review_res.audit_report.model_dump(mode="json")
        draft = self._save_draft_state(
            draft, DraftStatus.AGENT_REVIEWED, risk,
            qa_report=qa_report.model_dump(mode="json"),
            agent_audit_report=audit_json,
            image_patches=patches_json,
            chunk_preview_summary=preview,
        )
        next_status = (
            DraftStatus.APPROVED
            if (self._settings.auto_approve_low_risk and risk == DraftRiskLevel.LOW)
            else DraftStatus.PENDING_REVIEW
        )
        return self._save_draft_state(
            draft, next_status, risk,
            qa_report=draft.qa_report, agent_audit_report=audit_json,
            image_patches=patches_json, chunk_preview_summary=preview,
        )

    def process_approved_draft(self, draft: IngestionDraftRecord) -> IngestionDraftRecord:
        """执行 approved -> 原子 os.replace 落盘至 data/ -> pgvector 单事务入库 -> indexed。"""
        staging_dir = Path(draft.staging_dir)
        md_file = staging_dir / draft.doc_id
        if not md_file.exists():
            err = f"暂存目录缺少待入库 Markdown 文件: {md_file}"
            return self._save_draft_state(draft, DraftStatus.REJECTED, DraftRiskLevel.HIGH, error_message=err)
        db_committed = False
        try:
            raw_md = md_file.read_text(encoding="utf-8")
            rel_path = draft.doc_id if "/" in draft.doc_id else f"{Path(draft.doc_id).stem}/{draft.doc_id}"
            bundle = self._chunker.parse(draft.doc_id, rel_path, raw_md)
            self._pgvector_writer.upsert_bundle_acid(bundle, doc_metadata=draft.doc_metadata)
            db_committed = True
            promote_staging_to_data(staging_dir, self._settings.source_dir, draft.doc_id)
            updated = self._save_draft_state(
                draft, DraftStatus.INDEXED, draft.risk_level,
                qa_report=draft.qa_report, agent_audit_report=draft.agent_audit_report,
                image_patches=draft.image_patches, chunk_preview_summary=draft.chunk_preview_summary,
            )
            notify_retrieval_reload(
                self._settings.retrieval_mcp_url,
                admin_token=self._settings.admin_token,
                http_client=self._http_client,
            )
            return updated
        except Exception as exc:
            logger.exception("draft index failed draft_id=%s", draft.draft_id)
            if db_committed:
                try:
                    self._pgvector_writer.delete_doc_acid(draft.doc_id)
                except Exception:
                    logger.warning("Failed to compensate PG commit after promote error doc_id=%s", draft.doc_id)
            return self._save_draft_state(
                draft, DraftStatus.REJECTED, DraftRiskLevel.HIGH, error_message=str(exc)
            )

    def process_pending_delete_draft(self, draft: IngestionDraftRecord) -> IngestionDraftRecord:
        """处理线上删除/归档草稿请求（pending_delete -> archived）。"""
        try:
            self.archive_and_delete_doc(draft.doc_id)
            return self._save_draft_state(draft, DraftStatus.ARCHIVED, draft.risk_level)
        except Exception as exc:
            logger.exception("draft delete failed draft_id=%s", draft.draft_id)
            return self._save_draft_state(
                draft, DraftStatus.REJECTED, DraftRiskLevel.HIGH, error_message=str(exc)
            )

    def archive_and_delete_doc(self, doc_id: str) -> int:
        """将 data/<doc_id> 归档至 data/.archive/，单事务删库并递增 revision、通知 8790。"""
        archive_doc_files(self._settings.source_dir, doc_id)
        stale_count = self._pgvector_writer.delete_doc_acid(doc_id)
        notify_retrieval_reload(
            self._settings.retrieval_mcp_url,
            admin_token=self._settings.admin_token,
            http_client=self._http_client,
        )
        return stale_count

    def _clean_to_markdown(
        self, draft: IngestionDraftRecord, staging_dir: Path
    ) -> tuple[str, dict[str, Any]]:
        src_path = staging_dir / draft.source_filename
        if not src_path.exists():
            raise DraftProcessingError(f"暂存源文件不存在: {src_path}", draft_id=draft.draft_id)
        if src_path.suffix.lower() == DOCX_EXTENSION:
            _md_path, md_text, report = convert_docx_to_markdown(
                src_path, staging_dir, md_filename=draft.doc_id
            )
            return md_text, report
        md_text = src_path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
        if src_path.name != draft.doc_id:
            (staging_dir / draft.doc_id).write_text(md_text, encoding="utf-8")
        return md_text, {"heading_fixes": [], "images_extracted": 0}

    def _run_single_doc_qa(
        self, doc_id: str, md_text: str, staging_dir: Path
    ) -> tuple[IngestionQAReport, Any]:
        normalized = md_text.replace("\r\n", "\n").replace("\r", "\n")
        src_doc = SourceDocument(
            doc_id=doc_id,
            rel_path=doc_id,
            raw_text=normalized,
            doc_hash=compute_content_hash(normalized),
        )
        bundle = self._chunker.parse(doc_id, doc_id, normalized)
        checker = (
            MarkdownIngestionQAChecker(
                source_dir=staging_dir,
                max_child_hard_limit=self._settings.max_child_hard_limit,
            )
            if isinstance(self._qa_checker, MarkdownIngestionQAChecker)
            else self._qa_checker
        )
        report = checker.check([src_doc], [bundle])
        return report, bundle

    def _format_qa_error(self, report: IngestionQAReport) -> str:
        parts = [f"L{i.line} [{i.rule.value}] {i.detail}" for i in report.issues[:5]]
        return "; ".join(parts) or "入库质检未通过"

    def _save_draft_state(
        self,
        draft: IngestionDraftRecord,
        status: DraftStatus,
        risk_level: DraftRiskLevel,
        qa_report: dict[str, Any] | None = None,
        agent_audit_report: dict[str, Any] | None = None,
        image_patches: list[dict[str, Any]] | None = None,
        chunk_preview_summary: dict[str, Any] | None = None,
        error_message: str = "",
    ) -> IngestionDraftRecord:
        qa_val = qa_report if qa_report is not None else draft.qa_report
        audit_val = agent_audit_report if agent_audit_report is not None else draft.agent_audit_report
        patches_val = image_patches if image_patches is not None else draft.image_patches
        preview_val = chunk_preview_summary if chunk_preview_summary is not None else draft.chunk_preview_summary
        with self._tx_cursor() as cur:
            cur.execute(
                pgvector_sql.SQL_UPDATE_DRAFT_STATE,
                (
                    status.value, risk_level.value, Jsonb(qa_val), Jsonb(audit_val),
                    Jsonb(patches_val), Jsonb(preview_val), Jsonb(draft.doc_metadata),
                    error_message, draft.draft_id,
                ),
            )
        return draft.model_copy(
            update={
                "status": status,
                "risk_level": risk_level,
                "qa_report": qa_val,
                "agent_audit_report": audit_val,
                "image_patches": patches_val,
                "chunk_preview_summary": preview_val,
                "error_message": error_message,
            }
        )
