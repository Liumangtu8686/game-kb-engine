"""retrieval_mcp 存储层与服务层抽象接口（为三期迁移 PostgreSQL 预留零重构插槽）。"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from engine.retrieval.retrieval_mcp.config import DEFAULT_INDEX_NAMESPACE
from engine.retrieval.retrieval_mcp.schemas import (
    DocOutlineResponse,
    GoldenQACreateRequest,
    GoldenQAListResponse,
    GoldenQAPatchRequest,
    GoldenQARecord,
    GoldenQAStatus,
    ListGameDocsResponse,
    ReadDocSectionResponse,
    RetrievalConfigPayload,
    SearchGameDocsResponse,
    SearchGoldenQAResponse,
)


class BaseParentStore(ABC):
    """父块与文档目录只读存储抽象（二期 LocalParentStore，三期可无缝替换 PostgresParentStore）。"""

    @abstractmethod
    def get_all_parents(self) -> dict[str, dict[str, Any]]:
        """返回全量父节点映射（parent_id -> metadata/text dict）。"""

    def get_parent_by_id(self, parent_id: str) -> dict[str, Any] | None:
        """按 parent_id 获取单个父块（默认从全量缓存查找，子类可覆写以支持直接回源查询）。"""
        return self.get_all_parents().get(parent_id)

    @abstractmethod
    def get_doc_hash(self, doc_id: str) -> str | None:
        """获取指定文档当前最新的整篇 content_hash（若文档不存在返回 None）。"""

    @abstractmethod
    def reload(self) -> None:
        """强制刷新底层缓存。"""


class BaseDenseRetriever(ABC):
    """稠密向量检索抽象基类（支持 pgvector 与 Chroma 等后端实现）。"""

    @abstractmethod
    def dense_search(
        self,
        query: str,
        cfg: Any,
        final_k: int,
        index_namespace: str = DEFAULT_INDEX_NAMESPACE,
    ) -> list[dict[str, Any]]:
        """按指定命名空间执行稠密向量检索并返回候选列表。"""


class BaseGoldenQAStore(ABC):
    """黄金错题本读写与向量检索存储抽象（二期 LocalGoldenQAStore，三期可替换 PostgresGoldenQAStore）。"""

    @abstractmethod
    def list_records(
        self,
        status: GoldenQAStatus | None = None,
        refresh_staleness: bool = True,
    ) -> GoldenQAListResponse:
        """列出黄金错题本条目（并可选触发哈希防过期校验）。"""

    @abstractmethod
    def create_record(self, payload: GoldenQACreateRequest) -> GoldenQARecord:
        """创建新黄金错题条目并刷新向量缓存。"""

    @abstractmethod
    def patch_record(self, qa_id: str, payload: GoldenQAPatchRequest) -> GoldenQARecord:
        """人工复核更新或重新激活错题条目。"""

    @abstractmethod
    def delete_record(self, qa_id: str) -> bool:
        """删除指定黄金错题条目。"""

    @abstractmethod
    def search(self, query: str, top_k: int, min_score: float) -> SearchGoldenQAResponse:
        """按语义相似度检索 active 且未过期的黄金错题条目。"""

    @abstractmethod
    def reload(self) -> None:
        """重新从存储加载并重建内存向量缓存。"""


class BaseDocService(ABC):
    """只读文档检索与目录阅读服务抽象。"""

    @abstractmethod
    async def search_game_docs(
        self,
        query: str,
        top_k: int | None = None,
        index_namespace: str | None = None,
    ) -> SearchGameDocsResponse:
        """混合检索游戏策划文档并返回结构化证据。"""

    @abstractmethod
    async def list_game_docs(self, keyword: str = "") -> ListGameDocsResponse:
        """列出文档目录清单。"""

    @abstractmethod
    async def get_doc_outline(self, doc_id: str) -> DocOutlineResponse:
        """获取文档多级标题树。"""

    @abstractmethod
    async def read_doc_section(
        self,
        doc_id: str,
        heading_path: str = "",
        full_doc: bool = False,
    ) -> ReadDocSectionResponse:
        """读取指定章节父块或整篇文档原文。"""


class BaseRetrievalConfigStore(ABC):
    """全局检索层配置存储抽象（二期本地 JSON，三期可无缝迁移 PG）。"""

    @abstractmethod
    def get_config(self) -> RetrievalConfigPayload:
        """获取当前生效的全局检索配置。"""

    @abstractmethod
    def update_config(self, payload: RetrievalConfigPayload) -> RetrievalConfigPayload:
        """持久化并立即生效新的全局检索配置。"""

    @abstractmethod
    def reset_config(self) -> RetrievalConfigPayload:
        """重置为生产级默认配置。"""

    @abstractmethod
    def reload(self) -> None:
        """从存储重新加载配置。"""
