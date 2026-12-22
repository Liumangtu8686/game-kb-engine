"""基于 jsonl 与 bge-m3 内存向量缓存的本地黄金错题本存储实现。"""
from __future__ import annotations

from datetime import datetime, timezone
import logging
import os
from pathlib import Path
import tempfile
import threading
from typing import Any, Callable
import uuid

import numpy as np

from engine.retrieval.retrieval_mcp.config import (
    DEFAULT_GOLDEN_QA_PATH,
    MAX_GOLDEN_TOP_K,
    MIN_VALID_NORM,
    SIMILARITY_DECIMALS,
)
from engine.retrieval.retrieval_mcp.exceptions import GoldenQANotFoundError, StoreIOError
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

logger = logging.getLogger(__name__)
_QA_ID_PREFIX = "gqa_"
_QA_ID_HEX_LEN = 12


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _normalize_vector(raw: Any) -> np.ndarray | None:
    vec = np.asarray(raw, dtype=np.float32).reshape(-1)
    norm = float(np.linalg.norm(vec))
    if norm < MIN_VALID_NORM:
        return None
    return vec / norm


def _clamp_golden_top_k(top_k: int) -> int:
    return max(1, min(int(top_k), MAX_GOLDEN_TOP_K))


class LocalGoldenQAStore(BaseGoldenQAStore):
    """本地 JSONL 持久化黄金错题本（带文档哈希防过期校验与向量缓存）。"""

    def __init__(
        self,
        golden_qa_path: Path = DEFAULT_GOLDEN_QA_PATH,
        parent_store: BaseParentStore | None = None,
        embed_model: Any | None = None,
        embed_model_loader: Callable[[], Any] | None = None,
    ) -> None:
        if parent_store is None:
            raise ValueError("parent_store 不能为空（需通过依赖注入传入 BaseParentStore）")
        if embed_model is None and embed_model_loader is None:
            raise ValueError("必须提供 embed_model 或 embed_model_loader")
        self._path = Path(golden_qa_path)
        self._parent_store = parent_store
        self._embed_model = embed_model
        self._embed_model_loader = embed_model_loader
        self._lock = threading.RLock()
        self._records: list[GoldenQARecord] = []
        self._vectors: dict[str, np.ndarray] = {}
        self.reload()

    def _get_embed_model(self) -> Any:
        if self._embed_model is None:
            assert self._embed_model_loader is not None
            self._embed_model = self._embed_model_loader()
        return self._embed_model

    def _encode_texts(self, texts: list[str]) -> list[np.ndarray | None]:
        if not texts:
            return []
        model = self._get_embed_model()
        raw = model.encode(texts, normalize_embeddings=True)
        arr = np.asarray(raw, dtype=np.float32)
        if arr.ndim == 1:
            arr = arr.reshape(1, -1)
        return [_normalize_vector(arr[idx]) for idx in range(len(texts))]

    def _read_records_from_disk(self) -> list[GoldenQARecord]:
        if not self._path.exists():
            return []
        records: list[GoldenQARecord] = []
        try:
            lines = self._path.read_text(encoding="utf-8").splitlines()
        except OSError as exc:
            raise StoreIOError(f"读取黄金错题本失败: {self._path} ({exc})") from exc
        for idx, line in enumerate(lines, start=1):
            stripped = line.strip()
            if not stripped:
                continue
            try:
                records.append(GoldenQARecord.model_validate_json(stripped))
            except Exception as exc:
                raise StoreIOError(f"黄金错题本第 {idx} 行解析失败: {exc}") from exc
        return records

    def _write_records_atomic(self, records: list[GoldenQARecord]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        payload = "".join(f"{rec.model_dump_json()}\n" for rec in records)
        tmp_path: str | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self._path.parent,
                prefix=".golden_qa_",
                suffix=".tmp",
                delete=False,
            ) as tmp_file:
                tmp_path = tmp_file.name
                tmp_file.write(payload)
                tmp_file.flush()
                os.fsync(tmp_file.fileno())
            os.replace(tmp_path, self._path)
        except OSError as exc:
            if tmp_path and os.path.exists(tmp_path):
                os.unlink(tmp_path)
            raise StoreIOError(f"原子写入黄金错题本失败: {self._path} ({exc})") from exc

    def _check_record_staleness(self, record: GoldenQARecord) -> str:
        for ref in record.bound_docs:
            latest_hash = self._parent_store.get_doc_hash(ref.doc_id)
            if latest_hash is None:
                return f"绑定文档不存在或已移除: {ref.doc_id}"
            if ref.doc_hash != latest_hash:
                return f"绑定文档已更新: {ref.doc_id} ({ref.doc_hash} -> {latest_hash})"
        return ""

    def _refresh_staleness_locked(self) -> bool:
        changed = False
        now = _utc_now()
        for idx, rec in enumerate(self._records):
            if rec.status != GoldenQAStatus.ACTIVE:
                continue
            reason = self._check_record_staleness(rec)
            if not reason:
                continue
            self._records[idx] = rec.model_copy(
                update={
                    "status": GoldenQAStatus.STALE,
                    "stale_reason": reason,
                    "updated_at": now,
                }
            )
            self._vectors.pop(rec.qa_id, None)
            changed = True
            logger.info("黄金错题自动标为 stale: qa_id=%s reason=%s", rec.qa_id, reason)
        if changed:
            self._write_records_atomic(self._records)
        return changed

    def _ensure_active_vectors_locked(self, active_records: list[GoldenQARecord]) -> None:
        missing = [rec for rec in active_records if rec.qa_id not in self._vectors]
        if not missing:
            return
        vecs = self._encode_texts([rec.question for rec in missing])
        for rec, vec in zip(missing, vecs):
            if vec is not None:
                self._vectors[rec.qa_id] = vec

    def _resolve_bound_docs(self, refs: list[BoundDocRef]) -> list[BoundDocRef]:
        resolved: list[BoundDocRef] = []
        for ref in refs:
            doc_hash = ref.doc_hash
            if not doc_hash:
                doc_hash = self._parent_store.get_doc_hash(ref.doc_id) or ""
            resolved.append(BoundDocRef(doc_id=ref.doc_id, doc_hash=doc_hash))
        return resolved

    def reload(self) -> None:
        """从磁盘重新加载记录并清理向量缓存。"""
        with self._lock:
            self._records = self._read_records_from_disk()
            self._vectors.clear()
            self._refresh_staleness_locked()

    def list_records(
        self,
        status: GoldenQAStatus | None = None,
        refresh_staleness: bool = True,
    ) -> GoldenQAListResponse:
        """列出黄金错题记录，默认触发哈希防过期校验。"""
        with self._lock:
            if refresh_staleness:
                self._refresh_staleness_locked()
            active_count = sum(1 for r in self._records if r.status == GoldenQAStatus.ACTIVE)
            stale_count = sum(1 for r in self._records if r.status == GoldenQAStatus.STALE)
            items = [r for r in self._records if status is None or r.status == status]
            return GoldenQAListResponse(
                total=len(items),
                active_count=active_count,
                stale_count=stale_count,
                items=items,
            )

    def create_record(self, payload: GoldenQACreateRequest) -> GoldenQARecord:
        """新增黄金错题记录并同步刷新内存向量缓存。"""
        with self._lock:
            now = _utc_now()
            resolved_docs = self._resolve_bound_docs(payload.bound_docs)
            record = GoldenQARecord(
                qa_id=f"{_QA_ID_PREFIX}{uuid.uuid4().hex[:_QA_ID_HEX_LEN]}",
                question=payload.question.strip(),
                verified_answer=payload.verified_answer.strip(),
                reasoning_note=payload.reasoning_note.strip(),
                bound_docs=resolved_docs,
                status=GoldenQAStatus.ACTIVE,
                stale_reason="",
                source_badcase_id=payload.source_badcase_id,
                project_id=payload.project_id,
                environment=payload.environment,
                data_version=payload.data_version,
                release_id=payload.release_id,
                created_at=now,
                updated_at=now,
            )
            stale_reason = self._check_record_staleness(record)
            if stale_reason:
                record = record.model_copy(update={"status": GoldenQAStatus.STALE, "stale_reason": stale_reason})

            next_records = [*self._records, record]
            self._write_records_atomic(next_records)
            self._records = next_records
            if record.status == GoldenQAStatus.ACTIVE:
                self._ensure_active_vectors_locked([record])
            return record

    def patch_record(self, qa_id: str, payload: GoldenQAPatchRequest) -> GoldenQARecord:
        """人工复核更新错题内容或刷新绑定文档哈希并重新激活。"""
        with self._lock:
            idx = next((i for i, r in enumerate(self._records) if r.qa_id == qa_id), None)
            if idx is None:
                raise GoldenQANotFoundError(qa_id)
            rec = self._records[idx]
            updates = self._build_patch_updates(rec, payload)
            updated = rec.model_copy(update=updates)
            if updated.status == GoldenQAStatus.ACTIVE:
                stale_reason = self._check_record_staleness(updated)
                if stale_reason:
                    updated = updated.model_copy(
                        update={"status": GoldenQAStatus.STALE, "stale_reason": stale_reason}
                    )
            next_records = list(self._records)
            next_records[idx] = updated
            self._write_records_atomic(next_records)
            self._records = next_records
            self._vectors.pop(qa_id, None)
            if updated.status == GoldenQAStatus.ACTIVE:
                self._ensure_active_vectors_locked([updated])
            return updated

    def _build_patch_updates(self, rec: GoldenQARecord, payload: GoldenQAPatchRequest) -> dict[str, Any]:
        updates: dict[str, Any] = {"updated_at": _utc_now()}
        if payload.question is not None:
            updates["question"] = payload.question.strip()
        if payload.verified_answer is not None:
            updates["verified_answer"] = payload.verified_answer.strip()
        if payload.reasoning_note is not None:
            updates["reasoning_note"] = payload.reasoning_note.strip()

        docs = payload.bound_docs if payload.bound_docs is not None else rec.bound_docs
        if payload.refresh_doc_hashes:
            docs = [
                BoundDocRef(doc_id=d.doc_id, doc_hash=self._parent_store.get_doc_hash(d.doc_id) or d.doc_hash)
                for d in docs
            ]
        updates["bound_docs"] = docs

        target_status = payload.status
        if target_status is None and payload.refresh_doc_hashes:
            target_status = GoldenQAStatus.ACTIVE
        if target_status is not None:
            updates["status"] = target_status
            if target_status == GoldenQAStatus.ACTIVE:
                updates["stale_reason"] = ""
        return updates

    def delete_record(self, qa_id: str) -> bool:
        """删除指定黄金错题条目。"""
        with self._lock:
            next_records = [r for r in self._records if r.qa_id != qa_id]
            if len(next_records) == len(self._records):
                return False
            self._write_records_atomic(next_records)
            self._records = next_records
            self._vectors.pop(qa_id, None)
            return True

    def search(self, query: str, top_k: int, min_score: float) -> SearchGoldenQAResponse:
        """按 bge-m3 余弦相似度检索 active 且未过期的黄金错题条目。"""
        with self._lock:
            self._refresh_staleness_locked()
            active_records = [r for r in self._records if r.status == GoldenQAStatus.ACTIVE]
            if not active_records or not query.strip():
                return SearchGoldenQAResponse(query=query, min_score=min_score, hits=[])

            self._ensure_active_vectors_locked(active_records)
            q_vecs = self._encode_texts([query])
            q_vec = q_vecs[0] if q_vecs else None
            if q_vec is None:
                return SearchGoldenQAResponse(query=query, min_score=min_score, hits=[])

            scored: list[GoldenQAHit] = []
            for rec in active_records:
                r_vec = self._vectors.get(rec.qa_id)
                if r_vec is None:
                    continue
                sim = round(float(np.dot(q_vec, r_vec)), SIMILARITY_DECIMALS)
                if sim >= min_score:
                    scored.append(
                        GoldenQAHit(
                            qa_id=rec.qa_id,
                            question=rec.question,
                            verified_answer=rec.verified_answer,
                            reasoning_note=rec.reasoning_note,
                            bound_docs=rec.bound_docs,
                            similarity=sim,
                            project_id=rec.project_id,
                            environment=rec.environment,
                            data_version=rec.data_version,
                            release_id=rec.release_id,
                        )
                    )
            scored.sort(key=lambda item: item.similarity, reverse=True)
            return SearchGoldenQAResponse(
                query=query,
                min_score=min_score,
                hits=scored[: _clamp_golden_top_k(top_k)],
            )
