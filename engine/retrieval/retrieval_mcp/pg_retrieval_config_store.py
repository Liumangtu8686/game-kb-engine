"""基于 PostgreSQL retrieval_configs 表的严格只读全局检索配置存储。"""
from __future__ import annotations

from datetime import datetime
import logging
import threading
from typing import Any

from engine.retrieval.retrieval_mcp.config import DEFAULT_REFUSAL_TOP1_THRESHOLD
from engine.retrieval.retrieval_mcp.exceptions import ReadOnlyStoreError, StoreIOError
from engine.retrieval.retrieval_mcp.interfaces import BaseRetrievalConfigStore
from engine.retrieval.retrieval_mcp.retrieval_config_store import default_retrieval_config_payload
from engine.retrieval.retrieval_mcp.schemas import RetrievalConfigPayload

logger = logging.getLogger(__name__)
_DEFAULT_CONFIG_KEY = "default"

_SQL_SELECT_CONFIG = """
SELECT payload_json, updated_at
FROM retrieval_configs
WHERE config_key = %s
"""


class PostgresRetrievalConfigStore(BaseRetrievalConfigStore):
    """只读读取全局检索配置（Single Writer 为 llm_app，本服务严禁写入）。"""

    def __init__(
        self,
        pg_pool: Any,
        default_refusal_threshold: float = DEFAULT_REFUSAL_TOP1_THRESHOLD,
        config_key: str = _DEFAULT_CONFIG_KEY,
    ) -> None:
        self._pool = pg_pool
        self._default_refusal_threshold = default_refusal_threshold
        self._config_key = config_key
        self._lock = threading.RLock()
        self._cached: RetrievalConfigPayload | None = None
        self._cached_updated_at: datetime | None = None

    def _fetch_locked(self) -> RetrievalConfigPayload:
        try:
            with self._pool.connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(_SQL_SELECT_CONFIG, (self._config_key,))
                    row = cur.fetchone()
        except Exception as exc:
            raise StoreIOError(f"读取 PostgreSQL retrieval_configs 失败: {exc}") from exc

        if row is None:
            fallback = default_retrieval_config_payload(self._default_refusal_threshold)
            self._cached = fallback
            self._cached_updated_at = None
            return fallback

        payload_raw, updated_at = row
        if self._cached is not None and self._cached_updated_at == updated_at:
            return self._cached

        data = dict(payload_raw) if isinstance(payload_raw, dict) else {}
        if updated_at is not None:
            data["updated_at"] = updated_at
        parsed = RetrievalConfigPayload.model_validate(data)
        self._cached = parsed
        self._cached_updated_at = updated_at
        return parsed

    def get_config(self) -> RetrievalConfigPayload:
        with self._lock:
            return self._fetch_locked()

    def update_config(self, payload: RetrievalConfigPayload) -> RetrievalConfigPayload:
        raise ReadOnlyStoreError(
            "retrieval_mcp 在 PostgreSQL 模式下严格只读，请通过 llm_app 更新全局检索配置"
        )

    def reset_config(self) -> RetrievalConfigPayload:
        raise ReadOnlyStoreError(
            "retrieval_mcp 在 PostgreSQL 模式下严格只读，请通过 llm_app 重置全局检索配置"
        )

    def reload(self) -> None:
        with self._lock:
            self._cached = None
            self._cached_updated_at = None
            self._fetch_locked()
