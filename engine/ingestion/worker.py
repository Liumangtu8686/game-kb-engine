"""独立后台入库守护进程（轮询 ingestion_drafts + data/ 目录增量巡检 + /admin/reload 通知）。"""
from __future__ import annotations

import os

os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")

import argparse
import logging
import signal
import threading
import time
from typing import Any, Sequence

import httpx

from engine.ingestion.chunker import MarkdownDocChunker
from engine.ingestion.config import (
    DEFAULT_INDEX_NAMESPACE,
    EXIT_OK,
    STAGING_DIR_NAME,
    IngestionSettings,
    load_project_dotenv,
)
from engine.ingestion.draft_helpers import notify_retrieval_reload
from engine.ingestion.draft_processor import DraftProcessor
from engine.ingestion.pg_store import PostgresIngestionStore
from engine.ingestion.pgvector_writer import PgVectorIndexWriter, RemoteOrLocalEmbeddingProvider
from engine.ingestion.qa_checker import MarkdownIngestionQAChecker
from engine.ingestion.review_agent import RestrictedDocumentReviewAgent
from engine.ingestion.sandbox_builder import SandboxBuilder
from engine.ingestion.schemas import DraftStatus, IngestionRunStatus, SyncSummary
from engine.ingestion.sync_service import IncrementalSyncService

logger = logging.getLogger(__name__)


class IngestionWorker:
    """独立后台入库 Worker（双节奏调度：2s 轮询草稿队列 + 30s 巡检 data/ 目录）。"""

    def __init__(
        self,
        settings: IngestionSettings,
        draft_processor: DraftProcessor,
        sync_service: IncrementalSyncService,
        http_client: httpx.Client | None = None,
        sandbox_builder: SandboxBuilder | None = None,
    ) -> None:
        self._settings = settings
        self._draft_processor = draft_processor
        self._sync_service = sync_service
        self._http_client = http_client
        self._sandbox_builder = sandbox_builder
        self._last_dir_scan_at = 0.0

    def poll_drafts_once(self) -> dict[str, int]:
        """轮询并处理 uploaded / approved / pending_delete 状态草稿。"""
        counts = {"uploaded": 0, "approved": 0, "deleted": 0}
        handlers = {
            DraftStatus.UPLOADED: ("uploaded", self._draft_processor.process_uploaded_draft),
            DraftStatus.APPROVED: ("approved", self._draft_processor.process_approved_draft),
            DraftStatus.PENDING_DELETE: ("deleted", self._draft_processor.process_pending_delete_draft),
        }
        drafts = self._draft_processor.list_drafts_by_status(list(handlers.keys()))
        for draft in drafts:
            entry = handlers.get(draft.status)
            if entry is not None:
                key, fn = entry
                fn(draft)
                counts[key] += 1
        return counts

    def poll_data_once(self) -> SyncSummary | None:
        """执行一次 data/ 目录增量巡检（跳过 .staging/.archive 与静默窗内文件，单篇 QA 隔离）。"""
        if not self._settings.watch_enabled:
            return None
        summary = self._sync_service.sync(
            source_dir=self._settings.source_dir,
            quiet_sec=float(self._settings.file_quiet_sec),
            per_doc_isolate=True,
        )
        has_changes = bool(
            summary.diff.added or summary.diff.modified or summary.diff.deleted
        )
        if (
            summary.status == IngestionRunStatus.COMPLETED
            and has_changes
            and self._settings.index_namespace == DEFAULT_INDEX_NAMESPACE
        ):
            notify_retrieval_reload(
                self._settings.retrieval_mcp_url,
                admin_token=self._settings.admin_token,
                http_client=self._http_client,
            )
        return summary

    def _consume_trigger_marker(self) -> bool:
        """检查并消费工作台 /api/ingestion/trigger 写入的 .staging/.trigger_scan 立即巡检标记。"""
        marker = self._settings.source_dir / STAGING_DIR_NAME / ".trigger_scan"
        if not marker.exists():
            return False
        try:
            marker.unlink(missing_ok=True)
        except OSError as exc:
            logger.warning("Failed to remove trigger marker %s: %s", marker, exc)
        return True

    def tick(self, force_dir_scan: bool = False) -> dict[str, Any]:
        """执行单次 Worker 调度周期。"""
        draft_counts = self.poll_drafts_once()
        sandbox_job = self._sandbox_builder.poll_once() if self._sandbox_builder is not None else None
        triggered = self._consume_trigger_marker()
        now_mono = time.monotonic()
        sync_summary: SyncSummary | None = None
        if force_dir_scan or triggered or (now_mono - self._last_dir_scan_at) >= self._settings.poll_interval_sec:
            self._last_dir_scan_at = now_mono
            sync_summary = self.poll_data_once()
        return {"drafts": draft_counts, "sandbox": sandbox_job, "sync": sync_summary}

    def run_forever(
        self,
        stop_event: threading.Event | None = None,
        max_ticks: int | None = None,
    ) -> None:
        """守护主循环（支持 stop_event 优雅退出与 max_ticks 测试收敛）。"""
        stopper = stop_event or threading.Event()
        ticks = 0
        logger.info(
            "IngestionWorker started queue_poll=%ds dir_poll=%ds quiet=%ds ns=%s",
            self._settings.queue_poll_sec,
            self._settings.poll_interval_sec,
            self._settings.file_quiet_sec,
            self._settings.index_namespace,
        )
        while not stopper.is_set():
            try:
                self.tick()
            except Exception as exc:
                logger.exception("IngestionWorker tick failed: %s", exc)
            ticks += 1
            if max_ticks is not None and ticks >= max_ticks:
                break
            stopper.wait(self._settings.queue_poll_sec)


def build_worker(settings: IngestionSettings) -> tuple[IngestionWorker, PostgresIngestionStore, PgVectorIndexWriter]:
    """装配生产级 IngestionWorker 依赖图。"""
    store = PostgresIngestionStore(
        dsn=settings.database_url,
        min_size=settings.pg_pool_min_size,
        max_size=settings.pg_pool_max_size,
        connect_timeout=settings.pg_connect_timeout_sec,
    )
    embedder = RemoteOrLocalEmbeddingProvider(
        model_name=settings.embedding_model,
        retrieval_mcp_url=settings.retrieval_mcp_url,
        embed_remote_enabled=settings.embed_remote_enabled,
    )
    pgvector_writer = PgVectorIndexWriter(
        dsn=settings.database_url,
        embedding_provider=embedder,
        index_namespace=settings.index_namespace,
        embedding_model=settings.embedding_model,
        pg_pool=store._pool,
        prod_namespace=settings.prod_namespace,
        vector_dim=settings.vector_dim,
    )
    chunker = MarkdownDocChunker(
        target_chars=settings.chunk_target_chars,
        max_chars=settings.chunk_max_chars,
        min_chars=settings.chunk_min_chars,
        tail_merge_chars=settings.tail_merge_chars,
    )
    qa_checker = MarkdownIngestionQAChecker(
        source_dir=settings.source_dir,
        max_child_hard_limit=settings.max_child_hard_limit,
    )
    review_agent = RestrictedDocumentReviewAgent(settings=settings)
    draft_processor = DraftProcessor(
        chunker=chunker,
        qa_checker=qa_checker,
        review_agent=review_agent,
        pgvector_writer=pgvector_writer,
        settings=settings,
        pg_pool=store._pool,
    )
    sync_service = IncrementalSyncService(
        chunker=chunker,
        qa_checker=qa_checker,
        store=store,
        vector_writer=pgvector_writer,
        settings=settings,
    )
    sandbox_builder = SandboxBuilder(pg_pool=store._pool, settings=settings)
    return (
        IngestionWorker(settings, draft_processor, sync_service, sandbox_builder=sandbox_builder),
        store,
        pgvector_writer,
    )


def main(argv: Sequence[str] | None = None) -> int:
    """后台守护进程命令行入口。"""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    load_project_dotenv()
    parser = argparse.ArgumentParser(prog="python -m engine.ingestion.worker")
    parser.add_argument("--once", action="store_true", help="仅执行一次 tick 后退出")
    args = parser.parse_args(argv)

    settings = IngestionSettings()
    worker, store, _writer = build_worker(settings)
    stop_event = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: stop_event.set())
    signal.signal(signal.SIGTERM, lambda *_: stop_event.set())
    try:
        if args.once:
            worker.tick(force_dir_scan=True)
        else:
            worker.run_forever(stop_event=stop_event)
    finally:
        store.close()
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
