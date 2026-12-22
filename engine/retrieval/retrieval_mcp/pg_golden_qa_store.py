"""基于 PostgreSQL golden_qa 表的严格只读黄金错题本检索存储。"""
from __future__ import annotations

import logging
import threading
from typing import Any, Callable

import numpy as np

from engine.retrieval.retrieval_mcp.config import MAX_GOLDEN_TOP_K, MIN_VALID_NORM, SIMILARITY_DECIMALS
from engine.retrieval.retrieval_mcp.exceptions import ReadOnlyStoreError, StoreIOError
from engine.retrieval.retrieval_mcp.interfaces import BaseGoldenQAStore, BaseParentStore
from engine.retrieval.retrieval_mcp.schemas import (
    BoundDocRef,
    GoldenQACreateRequest,
    GoldenQAHit,
    GoldenQAListResponse,
    GoldenQAPatchRequest,
    GoldenQARecord,
    GoldenQAStatus,
    SearchGoldenQAResponse,
)

from engine.retrieval.retrieval_mcp.embed_executor import encode_on_embed_thread, load_model_on_embed_thread

logger = logging.getLogger(__name__)

_SQL_FINGERPRINT = """
SELECT COUNT(*), MAX(updated_at), COALESCE(SUM(version), 0)
FROM golden_qa
"""

_SQL_SELECT_GOLDEN_QA = """
SELECT qa_id, question, verified_answer, reasoning_note, source_doc_id,
       is_stale, status, stale_reason, source_badcase_id, version, created_at, updated_at
FROM golden_qa
ORDER BY updated_at DESC, qa_id
"""

_SQL_SELECT_DOC_LINKS = """
SELECT qa_id, doc_id, bound_doc_hash
FROM golden_qa_doc_links
ORDER BY qa_id, doc_id
"""


def _normalize_vector(raw: Any) -> np.ndarray | None:
    vec = np.asarray(raw, dtype=np.float32).reshape(-1)
    norm = float(np.linalg.norm(vec))
    if norm < MIN_VALID_NORM:
        return None
    return vec / norm


def _clamp_top_k(top_k: int) -> int:
    return max(1, min(int(top_k), MAX_GOLDEN_TOP_K))


class PostgresGoldenQAStore(BaseGoldenQAStore):
    """严格只读的 PostgreSQL 黄金错题本存储（写入归属 llm_app，本服务零写事务）。"""

    def __init__(
        self,
        pg_pool: Any,
        parent_store: BaseParentStore,
        embed_model: Any | None = None,
        embed_model_loader: Callable[[], Any] | None = None,
    ) -> None:
        if embed_model is None and embed_model_loader is None:
            raise ValueError("必须提供 embed_model 或 embed_model_loader")
        self._pool = pg_pool
        self._parent_store = parent_store
        self._embed_model = embed_model
        self._embed_model_loader = embed_model_loader
        self._lock = threading.RLock()
        self._fingerprint: tuple[Any, ...] | None = None
        self._records: list[GoldenQARecord] = []
        self._vectors: dict[str, np.ndarray] = {}

    def _get_embed_model(self) -> Any:
        if self._embed_model is None:
            assert self._embed_model_loader is not None
            self._embed_model = load_model_on_embed_thread(self._embed_model_loader)
        return self._embed_model

    def _encode_texts(self, texts: list[str]) -> list[np.ndarray | None]:
        if not texts:
            return []
        raw = encode_on_embed_thread(self._get_embed_model(), texts, normalize_embeddings=True)
        arr = np.asarray(raw, dtype=np.float32)
        if arr.ndim == 1:
            arr = arr.reshape(1, -1)
        return [_normalize_vector(arr[idx]) for idx in range(len(texts))]

    def _query_fingerprint(self) -> tuple[Any, ...]:
        try:
            with self._pool.connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(_SQL_FINGERPRINT)
                    row = cur.fetchone()
                    return tuple(row) if row is not None else (0, None, 0)
        except Exception as exc:
            raise StoreIOError(f"查询 golden_qa 版本指纹失败: {exc}") from exc

    def _load_records_locked(self, fingerprint: tuple[Any, ...] | None = None) -> None:
        try:
            with self._pool.connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(_SQL_SELECT_GOLDEN_QA)
                    qa_rows = cur.fetchall()
                    cur.execute(_SQL_SELECT_DOC_LINKS)
                    link_rows = cur.fetchall()
        except Exception as exc:
            raise StoreIOError(f"读取 PostgreSQL golden_qa 失败: {exc}") from exc

        links_by_qa: dict[str, list[BoundDocRef]] = {}
        for qa_id, doc_id, bound_hash in link_rows:
            links_by_qa.setdefault(str(qa_id), []).append(
                BoundDocRef(doc_id=str(doc_id), doc_hash=str(bound_hash or ""))
            )

        records: list[GoldenQARecord] = []
        for row in qa_rows:
            (
                qa_id,
                question,
                verified_answer,
                reasoning_note,
                source_doc_id,
                is_stale,
                status_raw,
                stale_reason,
                source_badcase_id,
                version,
                created_at,
                updated_at,
            ) = row
            status_val = GoldenQAStatus(str(status_raw))
            if bool(is_stale) and status_val == GoldenQAStatus.ACTIVE:
                status_val = GoldenQAStatus.STALE
            records.append(
                GoldenQARecord(
                    qa_id=str(qa_id),
                    question=str(question),
                    verified_answer=str(verified_answer),
                    reasoning_note=str(reasoning_note or ""),
                    source_doc_id=str(source_doc_id or ""),
                    bound_docs=links_by_qa.get(str(qa_id), []),
                    is_stale=bool(is_stale) or status_val == GoldenQAStatus.STALE,
                    status=status_val,
                    stale_reason=str(stale_reason or ""),
                    source_badcase_id=str(source_badcase_id or ""),
                    version=int(version),
                    created_at=created_at,
                    updated_at=updated_at,
                )
            )

        self._records = records
        self._vectors = {}
        self._fingerprint = fingerprint if fingerprint is not None else self._query_fingerprint()

    def _ensure_fresh_locked(self) -> None:
        fp = self._query_fingerprint()
        if self._fingerprint != fp:
            self._load_records_locked(fingerprint=fp)

    def _effective_record(self, rec: GoldenQARecord) -> GoldenQARecord:
        """只读态内存中实时校验文档哈希（绝不反写数据库）。"""
        if rec.status != GoldenQAStatus.ACTIVE or rec.is_stale:
            return rec
        for ref in rec.bound_docs:
            current_hash = self._parent_store.get_doc_hash(ref.doc_id)
            if current_hash is None:
                return rec.model_copy(
                    update={
                        "is_stale": True,
                        "status": GoldenQAStatus.STALE,
                        "stale_reason": f"绑定文档已删除: {ref.doc_id}",
                    }
                )
            if ref.doc_hash and current_hash != ref.doc_hash:
                return rec.model_copy(
                    update={
                        "is_stale": True,
                        "status": GoldenQAStatus.STALE,
                        "stale_reason": f"绑定文档哈希已变更: {ref.doc_id}",
                    }
                )
        return rec

    def _ensure_vectors_locked(self, active_records: list[GoldenQARecord]) -> None:
        missing = [r for r in active_records if r.qa_id not in self._vectors]
        if not missing:
            return
        vecs = self._encode_texts([r.question for r in missing])
        for rec, vec in zip(missing, vecs):
            if vec is not None:
                self._vectors[rec.qa_id] = vec

    def list_records(
        self,
        status: GoldenQAStatus | None = None,
        refresh_staleness: bool = True,
    ) -> GoldenQAListResponse:
        with self._lock:
            self._ensure_fresh_locked()
            evaluated = [
                self._effective_record(r) if refresh_staleness else r
                for r in self._records
            ]
            active_count = sum(1 for r in evaluated if r.status == GoldenQAStatus.ACTIVE)
            stale_count = sum(1 for r in evaluated if r.status == GoldenQAStatus.STALE)
            filtered = [r for r in evaluated if status is None or r.status == status]
            return GoldenQAListResponse(
                total=len(filtered),
                active_count=active_count,
                stale_count=stale_count,
                items=filtered,
            )

    def search(self, query: str, top_k: int, min_score: float) -> SearchGoldenQAResponse:
        cleaned = query.strip()
        if not cleaned:
            return SearchGoldenQAResponse(query=query, min_score=min_score, hits=[])
        with self._lock:
            self._ensure_fresh_locked()
            active = [
                eff
                for r in self._records
                if (eff := self._effective_record(r)).status == GoldenQAStatus.ACTIVE
            ]
            if not active:
                return SearchGoldenQAResponse(query=query, min_score=min_score, hits=[])
            self._ensure_vectors_locked(active)
            q_vec = self._encode_texts([cleaned])[0]
            if q_vec is None:
                return SearchGoldenQAResponse(query=query, min_score=min_score, hits=[])

            scored: list[tuple[float, GoldenQARecord]] = []
            for rec in active:
                vec = self._vectors.get(rec.qa_id)
                if vec is None:
                    continue
                sim = float(np.dot(q_vec, vec))
                if sim >= min_score:
                    scored.append((sim, rec))
            scored.sort(key=lambda item: item[0], reverse=True)
            hits = [
                GoldenQAHit(
                    qa_id=rec.qa_id,
                    question=rec.question,
                    verified_answer=rec.verified_answer,
                    reasoning_note=rec.reasoning_note,
                    bound_docs=rec.bound_docs,
                    similarity=round(sim, SIMILARITY_DECIMALS),
                )
                for sim, rec in scored[: _clamp_top_k(top_k)]
            ]
            return SearchGoldenQAResponse(query=query, min_score=min_score, hits=hits)

    def create_record(self, payload: GoldenQACreateRequest) -> GoldenQARecord:
        raise ReadOnlyStoreError("retrieval_mcp 在 PostgreSQL 模式下严格只读，请通过 llm_app 新增黄金错题")

    def patch_record(self, qa_id: str, payload: GoldenQAPatchRequest) -> GoldenQARecord:
        raise ReadOnlyStoreError("retrieval_mcp 在 PostgreSQL 模式下严格只读，请通过 llm_app 更新黄金错题")

    def delete_record(self, qa_id: str) -> bool:
        raise ReadOnlyStoreError("retrieval_mcp 在 PostgreSQL 模式下严格只读，请通过 llm_app 删除黄金错题")

    def reload(self) -> None:
        with self._lock:
            self._load_records_locked()
