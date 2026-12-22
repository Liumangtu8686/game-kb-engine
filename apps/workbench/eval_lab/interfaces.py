"""离线评测实验室抽象接口（面向接口编程，便于单测注入 Mock）。"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from engine.config import DEFAULT_EVAL_EXPERIMENTS_LIMIT, DEFAULT_INDEX_NAMESPACE, DEFAULT_SANDBOX_JOBS_LIMIT
from apps.workbench.eval_lab.schemas import (
    DocIndexResponse,
    EvalDocPreviewResponse,
    ExperimentSummaryItem,
    NamespaceInfo,
    RerankTestResponse,
    RetrievalEvalReport,
    RetrievalEvalSearchResponse,
    SandboxJobItem,
)
from engine.schemas import EvalDatasetItem


class RetrievalEvalClient(ABC):
    """与 retrieval_mcp (:8790) 离线评测只读端点通信的抽象客户端。"""

    @abstractmethod
    async def get_namespaces(self) -> list[NamespaceInfo]:
        """获取全部索引命名空间状态。"""

    @abstractmethod
    async def get_doc_index(self, index_namespace: str = DEFAULT_INDEX_NAMESPACE) -> DocIndexResponse:
        """获取指定命名空间下的文档与章节路径索引。"""

    @abstractmethod
    async def search_eval(
        self,
        query: str,
        index_namespace: str = DEFAULT_INDEX_NAMESPACE,
        config_override: dict[str, Any] | None = None,
        top_k: int | None = None,
    ) -> RetrievalEvalSearchResponse:
        """执行单题纯检索评测查询（不修改线上持久化配置）。"""

    @abstractmethod
    async def reload_admin(self) -> bool:
        """通知 retrieval_mcp 刷新线上配置与缓存，成功返回 True。"""

    async def test_rerank(self, payload: dict[str, Any]) -> RerankTestResponse:
        """测试当前精排配置连通性与打分耗时。"""
        raise NotImplementedError("当前客户端未实现 test_rerank")

    async def get_doc_preview(
        self,
        doc_id: str,
        index_namespace: str = DEFAULT_INDEX_NAMESPACE,
    ) -> EvalDocPreviewResponse:
        """获取指定文档的父级章节与子切片预览树。"""
        raise NotImplementedError("当前客户端未实现 get_doc_preview")


class BaseExperimentStore(ABC):
    """离线评测实验报告与沙箱构建任务存储抽象。"""

    @abstractmethod
    async def save_experiment(self, report: RetrievalEvalReport) -> RetrievalEvalReport:
        """持久化单次离线评测实验报告。"""

    @abstractmethod
    async def list_experiments(
        self,
        eval_type: str = "",
        index_namespace: str = "",
        experiment_group: str = "",
        limit: int = DEFAULT_EVAL_EXPERIMENTS_LIMIT,
    ) -> list[ExperimentSummaryItem]:
        """按条件查询历史实验摘要列表。"""

    @abstractmethod
    async def get_experiment(self, run_id: str) -> RetrievalEvalReport:
        """按 run_id 获取完整实验报告。"""

    async def delete_experiment(self, run_id: str) -> bool:
        """按 run_id 删除实验报告（存在并删除返回 True，不存在返回 False）。"""
        return False

    @abstractmethod
    async def create_sandbox_job(self, job: SandboxJobItem) -> SandboxJobItem:
        """创建一条沙箱构建或清理任务记录。"""

    @abstractmethod
    async def list_sandbox_jobs(self, limit: int = DEFAULT_SANDBOX_JOBS_LIMIT) -> list[SandboxJobItem]:
        """列出最近的沙箱构建与清理任务。"""


class BaseDatasetRepository(ABC):
    """离线评测集持久化仓库抽象。"""

    @abstractmethod
    def load_all(self) -> list[EvalDatasetItem]:
        """读取全量评测集条目。"""

    @abstractmethod
    def save_all(self, items: list[EvalDatasetItem]) -> None:
        """原子写回全量评测集（含 .bak 备份）。"""

    @abstractmethod
    def export_jsonl(self) -> str:
        """导出标准 JSONL 文本。"""
