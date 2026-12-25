"""ingestion 命令行入口（支持 --source-dir / --qa-only / --dry-run / --namespace / --per-doc-isolate）。"""
from __future__ import annotations

import os

os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")

import argparse
import logging
from pathlib import Path
import sys
from typing import Sequence

from engine.ingestion.chunker import MarkdownDocChunker
from engine.ingestion.config import (
    DEFAULT_INDEX_NAMESPACE,
    EXIT_ERROR,
    EXIT_OK,
    EXIT_QA_FAILED,
    VECTOR_BACKEND_CHROMA,
    VECTOR_BACKEND_NOOP,
    VECTOR_BACKEND_PGVECTOR,
    IngestionSettings,
    load_project_dotenv,
)
from engine.ingestion.exceptions import IngestionConfigError, IngestionError
from engine.ingestion.interfaces import BaseIngestionStore, BaseVectorIndexWriter, NoopVectorIndexWriter
from engine.ingestion.pg_store import PostgresIngestionStore
from engine.ingestion.pgvector_writer import PgVectorIndexWriter, RemoteOrLocalEmbeddingProvider
from engine.ingestion.qa_checker import MarkdownIngestionQAChecker
from engine.ingestion.schemas import ExistingDocState, IngestionRunStatus, SyncSummary
from engine.ingestion.sync_service import IncrementalSyncService
from engine.ingestion.vector_writer import (
    ChromaVectorIndexWriter,
    SentenceTransformerEmbeddingProvider,
    resolve_chroma_dir,
)

logger = logging.getLogger(__name__)


class _EmptyReadOnlyBaselineStore(BaseIngestionStore):
    """无 DATABASE_URL 时用于 --dry-run 的只读空基线存储。"""

    def list_active_documents(self) -> dict[str, ExistingDocState]:
        return {}

    def apply_sync(self, run, upserts, deleted_doc_ids, changed_doc_ids):  # type: ignore[no-untyped-def]
        raise NotImplementedError("dry-run 模式不允许写入")

    def mark_run_status(self, run_id, status, error_message="", finished_at=None) -> None:  # type: ignore[no-untyped-def]
        raise NotImplementedError("dry-run 模式不允许写入")

    def rollback_sync(self, run_id, snapshot, added_doc_ids, error_message) -> None:  # type: ignore[no-untyped-def]
        raise NotImplementedError("dry-run 模式不允许写入")

    def record_run(self, run) -> None:  # type: ignore[no-untyped-def]
        raise NotImplementedError("dry-run 模式不允许写入")


def build_parser() -> argparse.ArgumentParser:
    """构建 CLI 参数解析器。"""
    parser = argparse.ArgumentParser(
        prog="python -m engine.ingestion.cli",
        description="Markdown 文档增量入库质检与 PostgreSQL/pgvector 同步工具",
    )
    parser.add_argument(
        "--source-dir",
        type=Path,
        default=None,
        help="源 Markdown 文档目录（默认读取 INGESTION_SOURCE_DIR 或 ./data）",
    )
    parser.add_argument(
        "--qa-only",
        action="store_true",
        help="仅执行扫描、切分与自动化入库质检，不连接或写入数据库",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="执行 Diff 与质检预演，不执行任何写入提交",
    )
    parser.add_argument(
        "--vector-backend",
        choices=[VECTOR_BACKEND_PGVECTOR, VECTOR_BACKEND_CHROMA, VECTOR_BACKEND_NOOP],
        default=None,
        help="向量写入后端（默认读取 INGESTION_VECTOR_BACKEND=pgvector）",
    )
    parser.add_argument(
        "--embedding-model",
        default=None,
        help="向量编码模型（默认读取 INGESTION_EMBEDDING_MODEL=BAAI/bge-m3）",
    )
    parser.add_argument(
        "--namespace",
        default=None,
        help=f"向量索引命名空间（默认读取 INGESTION_INDEX_NAMESPACE={DEFAULT_INDEX_NAMESPACE}）",
    )
    parser.add_argument(
        "--per-doc-isolate",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="启用单篇文档 QA 隔离（失败文档跳过并记录，合法文档照常入库）",
    )
    return parser


def _configure_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )


def _create_store(
    settings: IngestionSettings,
    qa_only: bool,
    dry_run: bool,
    vector_backend: str | None = None,
) -> BaseIngestionStore | None:
    if qa_only:
        return None
    storage_backend = os.environ.get("STORAGE_BACKEND", "").strip().lower()
    if dry_run and (storage_backend == "local" or not settings.database_url.strip()):
        logger.warning("STORAGE_BACKEND=local 或 DATABASE_URL 未配置，--dry-run 将基于空基线估算新增文档")
        return _EmptyReadOnlyBaselineStore()
    if settings.database_url.strip():
        return PostgresIngestionStore(
            dsn=settings.database_url,
            min_size=settings.pg_pool_min_size,
            max_size=settings.pg_pool_max_size,
            connect_timeout=settings.pg_connect_timeout_sec,
        )
    effective_backend = (vector_backend or settings.vector_backend).strip().lower()
    if effective_backend == VECTOR_BACKEND_PGVECTOR:
        raise IngestionConfigError("pgvector 入库模式必须配置 DATABASE_URL（当前为空）")
    return None


def _create_vector_writer(
    settings: IngestionSettings,
    qa_only: bool,
    dry_run: bool,
    vector_backend: str | None,
    embedding_model: str | None,
    namespace: str | None = None,
    store: BaseIngestionStore | None = None,
) -> BaseVectorIndexWriter:
    if qa_only or dry_run:
        return NoopVectorIndexWriter()
    backend = (vector_backend or settings.vector_backend).strip().lower()
    if backend == VECTOR_BACKEND_NOOP:
        return NoopVectorIndexWriter()
    model_name = (embedding_model or settings.embedding_model).strip()
    if backend == VECTOR_BACKEND_PGVECTOR:
        pg_pool = store._pool if isinstance(store, PostgresIngestionStore) else None
        return PgVectorIndexWriter(
            dsn=settings.database_url,
            embedding_provider=RemoteOrLocalEmbeddingProvider(
                model_name=model_name,
                retrieval_mcp_url=settings.retrieval_mcp_url,
                embed_remote_enabled=settings.embed_remote_enabled,
            ),
            index_namespace=(namespace or settings.index_namespace).strip(),
            embedding_model=model_name,
            pg_pool=pg_pool,
            prod_namespace=settings.prod_namespace,
            vector_dim=settings.vector_dim,
        )
    if backend != VECTOR_BACKEND_CHROMA:
        raise IngestionConfigError(f"不支持的向量写入后端: {backend}")
    persist_dir = resolve_chroma_dir(model_name, explicit_dir=settings.chroma_dir)
    return ChromaVectorIndexWriter(
        persist_dir=persist_dir,
        embedding_provider=SentenceTransformerEmbeddingProvider(model_name),
        collection_name=settings.chroma_collection_name,
        batch_size=settings.chroma_batch_size,
    )


def _close_store(store: BaseIngestionStore | None) -> None:
    if isinstance(store, PostgresIngestionStore):
        store.close()


def main(argv: Sequence[str] | None = None) -> int:
    """CLI 主入口，返回进程退出码。"""
    _configure_logging()
    load_project_dotenv()
    args = build_parser().parse_args(argv)
    settings = IngestionSettings()
    if args.namespace:
        settings = settings.model_copy(update={"index_namespace": args.namespace})
    source_dir = args.source_dir or settings.source_dir

    store: BaseIngestionStore | None = None
    try:
        store = _create_store(
            settings,
            qa_only=args.qa_only,
            dry_run=args.dry_run,
            vector_backend=args.vector_backend,
        )
        chunker = MarkdownDocChunker(
            target_chars=settings.chunk_target_chars,
            max_chars=settings.chunk_max_chars,
            min_chars=settings.chunk_min_chars,
            tail_merge_chars=settings.tail_merge_chars,
        )
        qa_checker = MarkdownIngestionQAChecker(
            source_dir=source_dir,
            max_child_hard_limit=settings.max_child_hard_limit,
        )
        vector_writer = _create_vector_writer(
            settings,
            qa_only=args.qa_only,
            dry_run=args.dry_run,
            vector_backend=args.vector_backend,
            embedding_model=args.embedding_model,
            namespace=args.namespace,
            store=store,
        )
        service = IncrementalSyncService(
            chunker=chunker,
            qa_checker=qa_checker,
            store=store,
            vector_writer=vector_writer,
            settings=settings,
        )
        summary: SyncSummary = service.sync(
            source_dir=source_dir,
            qa_only=args.qa_only,
            dry_run=args.dry_run,
            per_doc_isolate=args.per_doc_isolate,
        )
    except IngestionError as exc:
        logger.error("ingestion failed code=%s message=%s", exc.code, exc.message)
        return EXIT_ERROR
    finally:
        _close_store(store)

    sys.stdout.write(summary.model_dump_json(indent=2) + "\n")
    if summary.status == IngestionRunStatus.QA_FAILED:
        return EXIT_QA_FAILED
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
