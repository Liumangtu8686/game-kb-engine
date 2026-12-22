"""检索内核领域异常定义。"""
from __future__ import annotations


class RAGCoreError(RuntimeError):
    """检索内核基础异常。"""


class InvalidConfigError(ValueError):
    """检索配置非法异常。"""


class IndexNotBuiltError(RAGCoreError):
    """目标 Embedding 模型尚未构建向量索引。"""


class RerankAPIError(RAGCoreError):
    """线上精排 API 调用或协议解析失败。"""
