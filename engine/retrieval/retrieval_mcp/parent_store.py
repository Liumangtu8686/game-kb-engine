"""基于 parents.json 的本地父块与文档目录只读存储（支持 mtime 热刷新）。"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path
import threading
from typing import Any

from engine.retrieval.retrieval_mcp.config import DEFAULT_PARENTS_PATH, DOC_PARENT_SUFFIX
from engine.retrieval.retrieval_mcp.exceptions import StoreIOError
from engine.retrieval.retrieval_mcp.interfaces import BaseParentStore

logger = logging.getLogger(__name__)


class LocalParentStore(BaseParentStore):
    """读取并缓存 parents.json，在文件 mtime 变化时自动热重载。"""

    def __init__(
        self,
        parents_path: Path = DEFAULT_PARENTS_PATH,
        registry: Any | None = None,
    ) -> None:
        self._parents_path = Path(parents_path)
        self._registry = registry
        self._lock = threading.RLock()
        self._parents: dict[str, dict[str, Any]] | None = None
        self._cached_mtime: float | None = None

    def _read_mtime(self) -> float:
        try:
            return os.path.getmtime(self._parents_path)
        except OSError as exc:
            raise StoreIOError(f"无法读取父块文件状态: {self._parents_path} ({exc})") from exc

    def _load_locked(self, mtime: float) -> None:
        try:
            raw_text = self._parents_path.read_text(encoding="utf-8")
            parsed = json.loads(raw_text)
        except (OSError, json.JSONDecodeError) as exc:
            raise StoreIOError(f"加载父块文件失败: {self._parents_path} ({exc})") from exc
        if not isinstance(parsed, dict):
            raise StoreIOError(f"父块文件格式错误，期望 JSON 对象: {self._parents_path}")
        self._parents = parsed
        self._cached_mtime = mtime
        if self._registry is not None and hasattr(self._registry, "invalidate_cache"):
            self._registry.invalidate_cache()
        logger.info("已加载 parents.json: count=%d, path=%s", len(parsed), self._parents_path)

    def _ensure_fresh_locked(self) -> dict[str, dict[str, Any]]:
        current_mtime = self._read_mtime()
        if self._parents is None or self._cached_mtime != current_mtime:
            self._load_locked(current_mtime)
        assert self._parents is not None
        return self._parents

    def get_all_parents(self) -> dict[str, dict[str, Any]]:
        """返回全量父节点映射（检测文件 mtime 变化自动刷新）。"""
        with self._lock:
            return dict(self._ensure_fresh_locked())

    def get_doc_hash(self, doc_id: str) -> str | None:
        """获取指定文档整篇节点的 content_hash（若文档不存在返回 None）。"""
        with self._lock:
            parents = self._ensure_fresh_locked()
            doc_entry = parents.get(f"{doc_id}{DOC_PARENT_SUFFIX}")
            if doc_entry is None:
                return None
            return str(doc_entry.get("content_hash", ""))

    def reload(self) -> None:
        """强制重新读取 parents.json 并同步失效关联检索注册表缓存。"""
        with self._lock:
            mtime = self._read_mtime()
            self._load_locked(mtime)
