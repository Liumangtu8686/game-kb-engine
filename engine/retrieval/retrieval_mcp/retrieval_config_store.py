"""全局检索层配置本地持久化存储（支持 mtime 自动热重载与原子写入）。"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import threading

from engine.retrieval.rag_core import RetrievalConfig
from engine.retrieval.retrieval_mcp.config import DEFAULT_RETRIEVAL_CONFIG_PATH, DEFAULT_REFUSAL_TOP1_THRESHOLD
from engine.retrieval.retrieval_mcp.exceptions import StoreIOError
from engine.retrieval.retrieval_mcp.interfaces import BaseRetrievalConfigStore
from engine.retrieval.retrieval_mcp.schemas import RetrievalConfigPayload

logger = logging.getLogger(__name__)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def default_retrieval_config_payload(
    refusal_threshold: float = DEFAULT_REFUSAL_TOP1_THRESHOLD,
) -> RetrievalConfigPayload:
    """从冻结的 production_default 构造可配置初始模板。"""
    base = RetrievalConfig.production_default().to_safe_dict()
    base["refusal_top1_threshold"] = refusal_threshold
    base["updated_at"] = _utc_now()
    return RetrievalConfigPayload.model_validate(base)


class LocalRetrievalConfigStore(BaseRetrievalConfigStore):
    """基于 data_store/retrieval_config.json 的全局检索配置存储。"""

    def __init__(
        self,
        config_path: Path = DEFAULT_RETRIEVAL_CONFIG_PATH,
        default_refusal_threshold: float = DEFAULT_REFUSAL_TOP1_THRESHOLD,
    ) -> None:
        self._path = Path(config_path)
        self._default_refusal_threshold = default_refusal_threshold
        self._lock = threading.RLock()
        self._cached: RetrievalConfigPayload | None = None
        self._cached_mtime: float | None = None

    def _load_or_init_locked(self) -> RetrievalConfigPayload:
        if not self._path.exists():
            default_cfg = default_retrieval_config_payload(self._default_refusal_threshold)
            self._write_atomic_locked(default_cfg)
            return default_cfg
        try:
            mtime = os.path.getmtime(self._path)
            if self._cached is not None and self._cached_mtime == mtime:
                return self._cached
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            parsed = RetrievalConfigPayload.model_validate(raw)
            self._cached = parsed
            self._cached_mtime = mtime
            return parsed
        except Exception as exc:
            raise StoreIOError(f"读取检索配置失败: {exc}") from exc

    def _write_atomic_locked(self, payload: RetrievalConfigPayload) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = self._path.with_suffix(".tmp")
            content = json.dumps(payload.model_dump(mode="json"), ensure_ascii=False, indent=2)
            tmp_path.write_text(content, encoding="utf-8")
            os.replace(tmp_path, self._path)
            self._cached = payload
            self._cached_mtime = os.path.getmtime(self._path)
        except Exception as exc:
            raise StoreIOError(f"写入检索配置失败: {exc}") from exc

    def get_config(self) -> RetrievalConfigPayload:
        with self._lock:
            return self._load_or_init_locked()

    def update_config(self, payload: RetrievalConfigPayload) -> RetrievalConfigPayload:
        with self._lock:
            updated = payload.model_copy(update={"updated_at": _utc_now()})
            self._write_atomic_locked(updated)
            logger.info(
                "retrieval_config updated: model=%s rerank=%s top_k=%d min_score=%.3f",
                updated.embedding_model,
                updated.enable_rerank,
                updated.top_k,
                updated.min_score,
            )
            return updated

    def reset_config(self) -> RetrievalConfigPayload:
        with self._lock:
            default_cfg = default_retrieval_config_payload(self._default_refusal_threshold)
            self._write_atomic_locked(default_cfg)
            return default_cfg

    def reload(self) -> None:
        with self._lock:
            self._cached = None
            self._cached_mtime = None
            if self._path.exists():
                self._load_or_init_locked()
