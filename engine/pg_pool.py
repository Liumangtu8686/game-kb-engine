"""llm_app 专用 PostgreSQL 连接池管理（统一同步池 + asyncio.to_thread，原生兼容 Windows ProactorEventLoop）。"""
from __future__ import annotations

from contextlib import contextmanager
import logging
import re
from typing import Any, Iterator
from urllib.parse import urlsplit, urlunsplit

from psycopg_pool import ConnectionPool

from engine.config import (
    DEFAULT_PG_CONNECT_TIMEOUT_SEC,
    DEFAULT_PG_POOL_MAX_SIZE,
    DEFAULT_PG_POOL_MIN_SIZE,
)
from engine.exceptions import LLMAppError

logger = logging.getLogger(__name__)


_KV_SECRET_RE = re.compile(r"(?i)\b(password|passfile)\s*=\s*(?:'(?:\\.|[^'])*'|\"(?:\\.|[^\"])*\"|\S+)")
_PG_URI_PREFIXES = ("postgresql://", "postgres://")


def mask_dsn(dsn: str) -> str:
    """脱敏 PostgreSQL DSN（支持 URI 密码、查询参数与 libpq 键值串），严禁泄露凭据。"""
    if not dsn:
        return ""
    stripped = dsn.strip()
    if stripped.lower().startswith(_PG_URI_PREFIXES):
        try:
            parts = urlsplit(stripped)
            host_port = parts.hostname or ""
            if parts.port:
                host_port = f"{host_port}:{parts.port}"
            netloc = f"{parts.username}:***@{host_port}" if parts.username else host_port
            return urlunsplit((parts.scheme, netloc, parts.path, "", ""))
        except ValueError:
            return "***"
    return _KV_SECRET_RE.sub(r"\1=***", dsn)


class PGPoolManager:
    """管理 llm_app 统一读写连接池（供同步与 asyncio.to_thread 异步 Store 复用）。"""

    def __init__(
        self,
        dsn: str,
        min_size: int = DEFAULT_PG_POOL_MIN_SIZE,
        max_size: int = DEFAULT_PG_POOL_MAX_SIZE,
        connect_timeout: int = DEFAULT_PG_CONNECT_TIMEOUT_SEC,
    ) -> None:
        if not dsn.strip():
            raise LLMAppError(
                "STORAGE_BACKEND=postgres 时必须配置 DATABASE_URL",
                code="pg_config_error",
                status_code=500,
            )
        self._dsn = dsn
        self._masked_dsn = mask_dsn(dsn)
        self._min_size = max(1, min_size)
        self._max_size = max(self._min_size, max_size)
        self._timeout = max(1, connect_timeout)
        self._pool: ConnectionPool | None = None

    def _ensure_pool(self) -> ConnectionPool:
        if self._pool is None:
            self._pool = ConnectionPool(
                conninfo=self._dsn,
                min_size=self._min_size,
                max_size=self._max_size,
                kwargs={"connect_timeout": self._timeout},
                open=True,
            )
            logger.info("llm_app PG pool opened dsn=%s", self._masked_dsn)
        return self._pool

    async def open_async(self) -> None:
        """在 FastAPI lifespan 启动阶段预热连接池。"""
        self._ensure_pool()

    @contextmanager
    def sync_connection(self) -> Iterator[Any]:
        """借出一条读写连接。"""
        pool = self._ensure_pool()
        with pool.connection() as conn:
            yield conn

    async def close_all(self) -> None:
        """优雅关闭连接池。"""
        if self._pool is not None:
            self._pool.close()
            self._pool = None
        logger.info("llm_app PG pool closed dsn=%s", self._masked_dsn)
