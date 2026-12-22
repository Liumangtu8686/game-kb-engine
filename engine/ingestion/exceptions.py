"""ingestion 领域异常定义。"""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from engine.ingestion.schemas import IngestionQAReport


class IngestionError(Exception):
    """ingestion 管道基础异常。"""

    def __init__(self, message: str, code: str = "ingestion_error") -> None:
        super().__init__(message)
        self.message = message
        self.code = code


class IngestionConfigError(IngestionError):
    """配置缺失或非法。"""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="ingestion_config_error")


class IngestionParseError(IngestionError):
    """源文档扫描或切分异常。"""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="ingestion_parse_error")


class IngestionQAFailedError(IngestionError):
    """入库质检阻断异常。"""

    def __init__(self, message: str, report: IngestionQAReport | None = None) -> None:
        super().__init__(message, code="ingestion_qa_failed")
        self.report = report


class IngestionStoreError(IngestionError):
    """PostgreSQL 存储读写或事务异常。"""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="ingestion_store_error")


class VectorIndexWriteError(IngestionError):
    """向量索引写入失败异常。"""

    def __init__(self, message: str, run_id: str = "", rolled_back: bool = False) -> None:
        super().__init__(message, code="vector_index_write_error")
        self.run_id = run_id
        self.rolled_back = rolled_back


class CompensationFailedError(IngestionError):
    """失败补偿或回滚失败异常。"""

    def __init__(self, message: str, run_id: str = "") -> None:
        super().__init__(message, code="compensation_failed")
        self.run_id = run_id


class ReviewAgentError(IngestionError):
    """受限文档审核 Agent 异常。"""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="review_agent_error")


class DraftProcessingError(IngestionError):
    """草稿状态机处理或原子落盘异常。"""

    def __init__(self, message: str, draft_id: str = "") -> None:
        super().__init__(message, code="draft_processing_error")
        self.draft_id = draft_id
