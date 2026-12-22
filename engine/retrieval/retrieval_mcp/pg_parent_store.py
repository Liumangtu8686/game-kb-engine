"""基于 PostgreSQL parent_chunks 表的严格只读父块存储实现。"""
from __future__ import annotations

import logging
import threading
from typing import Any

from engine.retrieval.retrieval_mcp.config import DOC_PARENT_SUFFIX
from engine.retrieval.retrieval_mcp.exceptions import StoreIOError
from engine.retrieval.retrieval_mcp.interfaces import BaseParentStore

logger = logging.getLogger(__name__)

_SQL_SELECT_ALL_PARENTS = """
SELECT parent_id, doc_id, level, heading_path, content, char_len, content_hash, extra_meta
FROM parent_chunks
ORDER BY doc_id, level, parent_id
"""

_SQL_SELECT_PARENT_BY_ID = """
SELECT parent_id, doc_id, level, heading_path, content, char_len, content_hash, extra_meta
FROM parent_chunks
WHERE parent_id = %s
"""

_SQL_SELECT_DOC_HASH = """
SELECT doc_hash FROM documents WHERE doc_id = %s
"""


def _row_to_parent_dict(row: tuple[Any, ...]) -> tuple[str, dict[str, Any]]:
    parent_id, doc_id, level, heading_path, content, char_len, content_hash, extra_meta = row
    node: dict[str, Any] = dict(extra_meta) if isinstance(extra_meta, dict) else {}
    node.update(
        {
            "parent_id": str(parent_id),
            "doc_id": str(doc_id),
            "level": int(level),
            "heading_path": str(heading_path),
            "text": str(content),
            "char_len": int(char_len),
            "content_hash": str(content_hash),
        }
    )
    return str(parent_id), node


class PostgresParentStore(BaseParentStore):
    """只读读取 PostgreSQL parent_chunks / documents，带内存快照与热重载。"""

    def __init__(self, pg_pool: Any, registry: Any | None = None) -> None:
        self._pool = pg_pool
        self._registry = registry
        self._lock = threading.RLock()
        self._parents: dict[str, dict[str, Any]] | None = None

    def _load_locked(self) -> dict[str, dict[str, Any]]:
        try:
            with self._pool.connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(_SQL_SELECT_ALL_PARENTS)
                    rows = cur.fetchall()
        except Exception as exc:
            raise StoreIOError(f"从 PostgreSQL 加载 parent_chunks 失败: {exc}") from exc

        loaded = dict(_row_to_parent_dict(row) for row in rows)
        self._parents = loaded
        if self._registry is not None and hasattr(self._registry, "invalidate_cache"):
            self._registry.invalidate_cache()
        logger.info("PostgresParentStore loaded count=%d", len(loaded))
        return loaded

    def get_all_parents(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            if self._parents is None:
                self._load_locked()
            assert self._parents is not None
            return dict(self._parents)

    def get_parent_by_id(self, parent_id: str) -> dict[str, Any] | None:
        """优先从内存缓存读取父块，未命中时回源 PostgreSQL 单条查询并回填缓存。"""
        with self._lock:
            if self._parents is None:
                self._load_locked()
            assert self._parents is not None
            cached = self._parents.get(parent_id)
            if cached is not None:
                return dict(cached)

        try:
            with self._pool.connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(_SQL_SELECT_PARENT_BY_ID, (parent_id,))
                    row = cur.fetchone()
        except Exception as exc:
            raise StoreIOError(f"回源查询 parent_chunks 失败 parent_id={parent_id}: {exc}") from exc

        if row is None:
            return None
        pid, node = _row_to_parent_dict(row)
        with self._lock:
            if self._parents is not None:
                self._parents[pid] = node
        return dict(node)

    def get_doc_hash(self, doc_id: str) -> str | None:
        with self._lock:
            if self._parents is None:
                self._load_locked()
            assert self._parents is not None
            doc_entry = self._parents.get(f"{doc_id}{DOC_PARENT_SUFFIX}")
            if doc_entry is not None:
                return str(doc_entry.get("content_hash", ""))
        try:
            with self._pool.connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(_SQL_SELECT_DOC_HASH, (doc_id,))
                    row = cur.fetchone()
                    return str(row[0]) if row is not None else None
        except Exception as exc:
            raise StoreIOError(f"查询文档哈希失败 doc_id={doc_id}: {exc}") from exc

    def reload(self) -> None:
        with self._lock:
            self._load_locked()
