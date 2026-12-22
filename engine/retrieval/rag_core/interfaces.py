"""核心组件抽象接口，支撑依赖注入与单测 Mock。"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class BaseSparseRetriever(ABC):
    """稀疏关键词检索器抽象基类。"""

    @abstractmethod
    def invalidate_cache(self) -> None:
        """清空内存语料与索引缓存。"""

    @abstractmethod
    def search(
        self,
        query: str,
        top_n: int,
        k1: float,
        b: float,
        use_game_dict: bool,
    ) -> list[dict[str, Any]]:
        """执行稀疏检索并返回按分数降序排列的候选子块。"""


class BaseReranker(ABC):
    """精排器抽象基类（统一本地 CrossEncoder 与线上 Rerank API）。"""

    @abstractmethod
    def score(self, query: str, documents: list[str]) -> list[float]:
        """返回与 documents 一一对应的相关性分数。"""
