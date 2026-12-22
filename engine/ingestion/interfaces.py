"""ingestion 抽象接口定义（ABC）。"""
from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime
from pathlib import Path
from typing import Any, Sequence

from engine.ingestion.schemas import (
    ChildChunkRecord,
    ExistingDocState,
    IngestionQAReport,
    IngestionRunRecord,
    IngestionRunStatus,
    ParsedDocumentBundle,
    ReviewAgentResult,
    SourceDocument,
    TransactionSnapshot,
)


class BaseDocChunker(ABC):
    """Markdown 文档解析与确定性父子切分抽象基类。"""

    @abstractmethod
    def parse(self, doc_id: str, rel_path: str, raw_text: str) -> ParsedDocumentBundle:
        """将单篇 Markdown 文本切分为文档元信息、父块、子块与映射记录。"""


class BaseQAChecker(ABC):
    """入库质检门禁抽象基类。"""

    @abstractmethod
    def check(
        self,
        docs: Sequence[SourceDocument],
        bundles: Sequence[ParsedDocumentBundle] | None = None,
    ) -> IngestionQAReport:
        """执行质检并返回可定位问题报告。"""


class BaseIngestionStore(ABC):
    """PostgreSQL 增量同步持久化存储抽象基类。"""

    @abstractmethod
    def list_active_documents(self) -> dict[str, ExistingDocState]:
        """读取当前库内已同步文档及指纹。"""

    @abstractmethod
    def apply_sync(
        self,
        run: IngestionRunRecord,
        upserts: Sequence[ParsedDocumentBundle],
        deleted_doc_ids: Sequence[str],
        changed_doc_ids: Sequence[str],
    ) -> TransactionSnapshot:
        """在单事务中完成文档/父块/映射增删改、golden_qa 窄字段标旧与运行记录落库。"""

    @abstractmethod
    def mark_run_status(
        self,
        run_id: str,
        status: IngestionRunStatus,
        error_message: str = "",
        finished_at: datetime | None = None,
    ) -> None:
        """更新 ingestion_runs 状态与完成时间。"""

    @abstractmethod
    def rollback_sync(
        self,
        run_id: str,
        snapshot: TransactionSnapshot,
        added_doc_ids: Sequence[str],
        error_message: str,
    ) -> None:
        """当下游向量写入失败时，按快照回滚 PG 变更并记录 rolled_back 状态。"""

    @abstractmethod
    def record_run(self, run: IngestionRunRecord) -> None:
        """单独落盘一条同步运行审计记录（如 QA 阻断或空变更跳过）。"""


class BaseEmbeddingProvider(ABC):
    """子块文本向量编码抽象基类（支持测试注入确定性 Mock）。"""

    @abstractmethod
    def encode(self, texts: Sequence[str]) -> list[list[float]]:
        """将文本序列编码为归一化向量列表。"""


class BaseVectorIndexWriter(ABC):
    """向量索引写入抽象基类（支持按 doc_id 增量更新与清理）。"""

    @abstractmethod
    def upsert_chunks(self, doc_id: str, children: Sequence[ChildChunkRecord]) -> None:
        """写入或替换指定文档的全部子块向量。"""

    @abstractmethod
    def delete_doc_chunks(self, doc_id: str) -> None:
        """删除指定文档在向量库中的全部子块。"""


class BaseDocumentReviewAgent(ABC):
    """受限文档清洗审核 Agent 抽象基类（禁止改写正文）。"""

    @abstractmethod
    def review(
        self,
        doc_id: str,
        markdown_text: str,
        staging_dir: Path,
        clean_stats: dict[str, Any] | None = None,
        bundle: ParsedDocumentBundle | None = None,
    ) -> ReviewAgentResult:
        """执行视觉图注补丁与只读语义审查，绝不重写正文。"""


class NoopVectorIndexWriter(BaseVectorIndexWriter):
    """空操作向量写入器（用于仅 PG 同步或 dry-run 场景）。"""

    def upsert_chunks(self, doc_id: str, children: Sequence[ChildChunkRecord]) -> None:
        return None

    def delete_doc_chunks(self, doc_id: str) -> None:
        return None
