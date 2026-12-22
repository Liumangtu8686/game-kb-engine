"""沙箱命名空间（exp_*）离线构建与清理调度器（严格隔离 prod）。"""
from __future__ import annotations

from dataclasses import dataclass
import logging
from typing import Any, Callable

from psycopg.types.json import Jsonb

from engine.ingestion.chunker import MarkdownDocChunker
from engine.ingestion.config import DEFAULT_INDEX_NAMESPACE, IngestionSettings
from engine.ingestion.exceptions import IngestionConfigError
from engine.ingestion.interfaces import BaseEmbeddingProvider
from engine.ingestion.pgvector_writer import PgVectorIndexWriter, RemoteOrLocalEmbeddingProvider
from engine.ingestion.sync_helpers import load_source_documents

logger = logging.getLogger(__name__)

SANDBOX_NAMESPACE_PREFIX = "exp_"
JOB_TYPE_BUILD = "build"
JOB_TYPE_DROP = "drop"
JOB_STATUS_QUEUED = "queued"
JOB_STATUS_RUNNING = "running"
JOB_STATUS_COMPLETED = "completed"
JOB_STATUS_FAILED = "failed"

_SQL_CLAIM_NEXT_JOB = """
UPDATE sandbox_build_jobs
SET status = 'running',
    updated_at = NOW()
WHERE job_id = (
    SELECT job_id
    FROM sandbox_build_jobs
    WHERE status = 'queued'
    ORDER BY created_at ASC
    FOR UPDATE SKIP LOCKED
    LIMIT 1
)
RETURNING job_id, slug, index_namespace, embedding_model, chunk_params, job_type
"""

_SQL_UPDATE_JOB_PROGRESS = """
UPDATE sandbox_build_jobs
SET progress = %s,
    updated_at = NOW()
WHERE job_id = %s
"""

_SQL_FINISH_JOB = """
UPDATE sandbox_build_jobs
SET status = %s,
    progress = %s,
    error_message = %s,
    updated_at = NOW()
WHERE job_id = %s
"""

_SQL_CLEAR_NS_CHUNKS = "DELETE FROM child_chunks WHERE index_namespace = %s"
_SQL_DELETE_KB_STATE_NS = "DELETE FROM kb_state WHERE index_namespace = %s"
_SQL_UPSERT_SANDBOX_KB_STATE = """
INSERT INTO kb_state (index_namespace, revision, embedding_model, updated_at)
VALUES (%s, 0, %s, NOW())
ON CONFLICT (index_namespace) DO UPDATE SET
    embedding_model = EXCLUDED.embedding_model,
    updated_at = NOW()
"""


@dataclass(frozen=True)
class SandboxJob:
    """sandbox_build_jobs 队列任务实体。"""

    job_id: str
    slug: str
    index_namespace: str
    embedding_model: str
    chunk_params: dict[str, Any]
    job_type: str = JOB_TYPE_BUILD


def validate_sandbox_namespace(index_namespace: str) -> str:
    """沙箱命名空间安全守卫：仅允许 exp_*，严禁操作 prod 或其他命名空间。"""
    ns = (index_namespace or "").strip()
    if not ns.startswith(SANDBOX_NAMESPACE_PREFIX) or ns == DEFAULT_INDEX_NAMESPACE:
        raise IngestionConfigError(
            f"非法沙箱命名空间 {index_namespace!r}：仅允许以 {SANDBOX_NAMESPACE_PREFIX!r} 开头"
        )
    return ns


def drop_namespace(pg_pool: Any, index_namespace: str) -> None:
    """删除指定 exp_* 沙箱命名空间的切片与 kb_state 元数据（绝不触碰 prod）。"""
    ns = validate_sandbox_namespace(index_namespace)
    with pg_pool.connection() as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute(_SQL_CLEAR_NS_CHUNKS, (ns,))
                cur.execute(_SQL_DELETE_KB_STATE_NS, (ns,))
    logger.info("Sandbox namespace dropped: ns=%s", ns)


class SandboxBuilder:
    """轮询 sandbox_build_jobs 并隔离构建/清理 exp_* 沙箱索引。"""

    def __init__(
        self,
        pg_pool: Any,
        settings: IngestionSettings,
        embedding_provider_factory: Callable[[str], BaseEmbeddingProvider] | None = None,
    ) -> None:
        self._pool = pg_pool
        self._settings = settings
        self._embed_factory = embedding_provider_factory

    def _default_embed_factory(self, model_name: str) -> BaseEmbeddingProvider:
        return RemoteOrLocalEmbeddingProvider(
            model_name=model_name,
            retrieval_mcp_url=self._settings.retrieval_mcp_url,
            embed_remote_enabled=self._settings.embed_remote_enabled,
        )

    def _claim_next_job(self) -> SandboxJob | None:
        with self._pool.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(_SQL_CLAIM_NEXT_JOB)
                    row = cur.fetchone()
        if row is None:
            return None
        job_id, slug, ns, model, chunk_params, job_type = row
        return SandboxJob(
            job_id=str(job_id),
            slug=str(slug),
            index_namespace=str(ns),
            embedding_model=str(model),
            chunk_params=dict(chunk_params) if isinstance(chunk_params, dict) else {},
            job_type=str(job_type or JOB_TYPE_BUILD),
        )

    def _update_progress(self, job_id: str, progress: dict[str, Any]) -> None:
        with self._pool.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(_SQL_UPDATE_JOB_PROGRESS, (Jsonb(progress), job_id))

    def _finish_job(
        self,
        job_id: str,
        status: str,
        progress: dict[str, Any],
        error_message: str = "",
    ) -> None:
        with self._pool.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(_SQL_FINISH_JOB, (status, Jsonb(progress), error_message, job_id))

    def _prepare_namespace(self, ns: str, embedding_model: str) -> None:
        with self._pool.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(_SQL_CLEAR_NS_CHUNKS, (ns,))
                    cur.execute(_SQL_UPSERT_SANDBOX_KB_STATE, (ns, embedding_model))

    def _build_chunker(self, params: dict[str, Any]) -> MarkdownDocChunker:
        return MarkdownDocChunker(
            target_chars=int(params.get("target_chars") or self._settings.chunk_target_chars),
            max_chars=int(params.get("max_chars") or self._settings.chunk_max_chars),
            min_chars=int(params.get("min_chars") or self._settings.chunk_min_chars),
            tail_merge_chars=int(params.get("tail_merge_chars") or self._settings.tail_merge_chars),
        )

    def _execute_build(self, job: SandboxJob) -> dict[str, Any]:
        ns = validate_sandbox_namespace(job.index_namespace)
        docs, _ = load_source_documents(self._settings.source_dir, quiet_sec=0.0)
        chunker = self._build_chunker(job.chunk_params)
        factory = self._embed_factory or self._default_embed_factory
        embedder = factory(job.embedding_model)
        writer = PgVectorIndexWriter(
            pg_pool=self._pool,
            embedding_provider=embedder,
            index_namespace=ns,
            embedding_model=job.embedding_model,
        )
        self._prepare_namespace(ns, job.embedding_model)
        total = len(docs)
        for idx, doc in enumerate(docs, start=1):
            bundle = chunker.parse(doc.doc_id, doc.rel_path, doc.raw_text)
            writer.upsert_bundle_acid(bundle)
            self._update_progress(
                job.job_id,
                {"done": idx, "total": total, "stage": "indexing", "current_doc": doc.doc_id},
            )
        return {"done": total, "total": total, "stage": "completed", "current_doc": ""}

    def poll_once(self) -> dict[str, Any] | None:
        """认领并执行一条 queued 沙箱任务（build 或 drop），绝不触碰 prod。"""
        job = self._claim_next_job()
        if job is None:
            return None
        try:
            validate_sandbox_namespace(job.index_namespace)
            if job.job_type == JOB_TYPE_DROP:
                drop_namespace(self._pool, job.index_namespace)
                progress = {"done": 1, "total": 1, "stage": "dropped", "current_doc": ""}
            else:
                progress = self._execute_build(job)
            self._finish_job(job.job_id, JOB_STATUS_COMPLETED, progress)
            logger.info("Sandbox job completed job_id=%s ns=%s type=%s", job.job_id, job.index_namespace, job.job_type)
            return {"job_id": job.job_id, "index_namespace": job.index_namespace, "status": JOB_STATUS_COMPLETED}
        except Exception as exc:
            logger.exception("Sandbox job failed job_id=%s ns=%s: %s", job.job_id, job.index_namespace, exc)
            self._finish_job(job.job_id, JOB_STATUS_FAILED, {"stage": "failed"}, str(exc))
            return {"job_id": job.job_id, "index_namespace": job.index_namespace, "status": JOB_STATUS_FAILED, "error": str(exc)}
