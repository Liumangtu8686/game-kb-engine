"""llm_app 唯一写入方（Single Writer）：PostgreSQL 全局检索配置存储。"""
from __future__ import annotations

from abc import ABC, abstractmethod
import asyncio
from datetime import datetime, timezone
import logging
from typing import Any

from psycopg.types.json import Jsonb

from engine.config import DEFAULT_REFUSAL_TOP1_THRESHOLD
from engine.exceptions import LLMAppError
from engine.schemas import RetrievalConfigProxyPayload

logger = logging.getLogger(__name__)
_DEFAULT_CONFIG_KEY = "default"

_SQL_SELECT = """
SELECT payload_json, updated_at
FROM retrieval_configs
WHERE config_key = %s
"""

_SQL_UPSERT = """
INSERT INTO retrieval_configs (config_key, payload_json, updated_at)
VALUES (%s, %s, %s)
ON CONFLICT (config_key) DO UPDATE SET
    payload_json = EXCLUDED.payload_json,
    updated_at = EXCLUDED.updated_at
"""


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _default_payload(refusal_threshold: float) -> RetrievalConfigProxyPayload:
    return RetrievalConfigProxyPayload(
        refusal_top1_threshold=refusal_threshold,
        updated_at=_utc_now(),
    )


class BaseRetrievalConfigWriter(ABC):
    """llm_app 侧全局检索配置 Single Writer 抽象。"""

    @abstractmethod
    async def get_config(self) -> RetrievalConfigProxyPayload:
        """获取当前全局检索配置。"""

    @abstractmethod
    async def update_config(self, payload: RetrievalConfigProxyPayload) -> RetrievalConfigProxyPayload:
        """写入并持久化全局检索配置。"""

    @abstractmethod
    async def reset_config(self) -> RetrievalConfigProxyPayload:
        """重置为生产级默认检索配置。"""


class PostgresRetrievalConfigWriter(BaseRetrievalConfigWriter):
    """PostgreSQL 全局检索配置唯一写入实现。"""

    def __init__(
        self,
        pg_pool: Any,
        default_refusal_threshold: float = DEFAULT_REFUSAL_TOP1_THRESHOLD,
        config_key: str = _DEFAULT_CONFIG_KEY,
    ) -> None:
        self._pool = pg_pool
        self._default_refusal_threshold = default_refusal_threshold
        self._config_key = config_key

    def _get_sync(self) -> RetrievalConfigProxyPayload | None:
        try:
            with self._pool.sync_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(_SQL_SELECT, (self._config_key,))
                    row = cur.fetchone()
        except Exception as exc:
            raise LLMAppError(f"读取 PostgreSQL retrieval_configs 失败: {exc}", code="pg_io_error") from exc
        if row is None:
            return None
        payload_raw, updated_at = row
        data = dict(payload_raw) if isinstance(payload_raw, dict) else {}
        if updated_at is not None:
            data["updated_at"] = updated_at
        return RetrievalConfigProxyPayload.model_validate(data)

    def _upsert_sync(self, payload: RetrievalConfigProxyPayload) -> RetrievalConfigProxyPayload:
        now = _utc_now()
        updated = payload.model_copy(update={"updated_at": now})
        try:
            with self._pool.sync_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        _SQL_UPSERT,
                        (self._config_key, Jsonb(updated.model_dump(mode="json")), now),
                    )
                conn.commit()
        except Exception as exc:
            raise LLMAppError(f"写入 PostgreSQL retrieval_configs 失败: {exc}", code="pg_io_error") from exc
        logger.info("PG retrieval_config updated model=%s top_k=%d", updated.embedding_model, updated.top_k)
        return updated

    async def get_config(self) -> RetrievalConfigProxyPayload:
        existing = await asyncio.to_thread(self._get_sync)
        if existing is None:
            return await self.reset_config()
        return existing

    async def update_config(self, payload: RetrievalConfigProxyPayload) -> RetrievalConfigProxyPayload:
        return await asyncio.to_thread(self._upsert_sync, payload)

    async def reset_config(self) -> RetrievalConfigProxyPayload:
        return await self.update_config(_default_payload(self._default_refusal_threshold))
