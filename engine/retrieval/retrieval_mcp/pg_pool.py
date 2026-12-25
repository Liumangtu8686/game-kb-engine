"""retrieval_mcp 专用只读 PostgreSQL 连接池（数据库级 default_transaction_read_only=on 强约束）。"""
from __future__ import annotations

from contextlib import contextmanager
import logging
from typing import Any, Iterator
from urllib.parse import urlsplit, urlunsplit

from psycopg_pool import ConnectionPool

from engine.retrieval.retrieval_mcp.config import (
    DEFAULT_PG_CONNECT_TIMEOUT_SEC,
    DEFAULT_PG_POOL_MAX_SIZE,
    DEFAULT_PG_POOL_MIN_SIZE,
)
from engine.retrieval.retrieval_mcp.exceptions import StoreIOError

logger = logging.getLogger(__name__)
_READ_ONLY_OPTIONS = "-c default_transaction_read_only=on"


def mask_dsn(dsn: str) -> str:
    """脱敏 PostgreSQL DSN，严禁在日志或异常中泄露密码。"""
    if not dsn:
        return ""
    try:
        parts = urlsplit(dsn)
        if not parts.password:
            return dsn
        host_port = parts.hostname or ""
        if parts.port:
            host_port = f"{host_port}:{parts.port}"
        netloc = f"{parts.username}:***@{host_port}" if parts.username else host_port
        return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))
    except ValueError:
        return "***"


class ReadOnlyPGPool:
    """retrieval_mcp 只读连接池封装（物理禁止任何写入事务）。"""

    def __init__(
        self,
        dsn: str,
        min_size: int = DEFAULT_PG_POOL_MIN_SIZE,
        max_size: int = DEFAULT_PG_POOL_MAX_SIZE,
        connect_timeout: int = DEFAULT_PG_CONNECT_TIMEOUT_SEC,
    ) -> None:
        if not dsn.strip():
            raise StoreIOError("STORAGE_BACKEND=postgres 时必须配置 DATABASE_URL")
        self._masked_dsn = mask_dsn(dsn)
        self._connect_timeout = max(1, connect_timeout)
        self._pool = ConnectionPool(
            conninfo=dsn,
            min_size=max(1, min_size),
            max_size=max(min_size, max_size),
            kwargs={
                "connect_timeout": self._connect_timeout,
                "options": _READ_ONLY_OPTIONS,
            },
            open=True,
        )
        logger.info("retrieval_mcp ReadOnlyPGPool initialized dsn=%s", self._masked_dsn)

    @contextmanager
    def connection(self) -> Iterator[Any]:
        """借出一条只读事务连接（限时获取，避免 PG 不可达时长阻塞）。"""
        with self._pool.connection(timeout=float(self._connect_timeout)) as conn:
            yield conn

    def close(self) -> None:
        """优雅关闭连接池。"""
        self._pool.close()
        logger.info("retrieval_mcp ReadOnlyPGPool closed dsn=%s", self._masked_dsn)
