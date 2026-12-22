"""retrieval_mcp 领域异常定义。"""
from __future__ import annotations


class RetrievalMCPError(Exception):
    """retrieval_mcp 基础异常。"""

    def __init__(self, message: str, code: str = "retrieval_mcp_error", status_code: int = 500) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code


class DocumentNotFoundError(RetrievalMCPError):
    """指定 doc_id 不存在。"""

    def __init__(self, doc_id: str) -> None:
        super().__init__(f"文档不存在: {doc_id}", code="document_not_found", status_code=404)


class SectionNotFoundError(RetrievalMCPError):
    """指定章节 heading_path 不存在。"""

    def __init__(self, doc_id: str, heading_path: str) -> None:
        super().__init__(
            f"章节不存在: doc_id={doc_id}, heading_path={heading_path}",
            code="section_not_found",
            status_code=404,
        )


class GoldenQANotFoundError(RetrievalMCPError):
    """指定黄金错题记录不存在。"""

    def __init__(self, qa_id: str) -> None:
        super().__init__(f"黄金错题记录不存在: {qa_id}", code="golden_qa_not_found", status_code=404)


class UnauthorizedAdminError(RetrievalMCPError):
    """本地 Admin 接口鉴权失败。"""

    def __init__(self, message: str = "X-Admin-Token 校验失败") -> None:
        super().__init__(message, code="unauthorized_admin", status_code=401)


class StoreIOError(RetrievalMCPError):
    """存储读写异常。"""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="store_io_error", status_code=500)


class ReadOnlyStoreError(RetrievalMCPError):
    """在线检索服务在只读存储模式下拒绝写入操作。"""

    def __init__(self, message: str = "retrieval_mcp 在 PostgreSQL 模式下严格只读，请通过 llm_app 执行写入") -> None:
        super().__init__(message, code="read_only_store", status_code=403)


class EmbeddingModelMismatchError(RetrievalMCPError):
    """查询配置的 Embedding 模型与目标命名空间索引构建模型不一致。"""

    def __init__(self, index_namespace: str, expected_model: str, requested_model: str) -> None:
        super().__init__(
            (
                f"命名空间 {index_namespace} 的索引模型为 {expected_model}，"
                f"与当前请求模型 {requested_model} 不一致"
            ),
            code="embedding_model_mismatch",
            status_code=400,
        )


class IndexNamespaceNotFoundError(RetrievalMCPError):
    """目标 index_namespace 在 kb_state 中未注册。"""

    def __init__(self, index_namespace: str) -> None:
        super().__init__(
            f"知识库命名空间不存在: {index_namespace}",
            code="index_namespace_not_found",
            status_code=404,
        )


class ForbiddenInternalAccessError(RetrievalMCPError):
    """内部接口拒绝非本机回环地址访问。"""

    def __init__(self, client_host: str = "") -> None:
        super().__init__(
            f"仅允许本机回环地址调用内部接口: {client_host or 'unknown'}",
            code="forbidden_internal_access",
            status_code=403,
        )
