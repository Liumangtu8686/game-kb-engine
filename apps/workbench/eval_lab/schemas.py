"""离线评测实验室 Pydantic v2 数据契约。"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from engine.config import (
    DEFAULT_EMBEDDING_MODEL,
    DEFAULT_EVAL_K_LIST,
    DEFAULT_EVAL_LAB_CONCURRENCY,
    DEFAULT_INDEX_NAMESPACE,
    DEFAULT_PREVIEW_MAX_CHARS,
    DEFAULT_PREVIEW_MIN_CHARS,
    DEFAULT_PREVIEW_TAIL_MERGE_CHARS,
    DEFAULT_PREVIEW_TARGET_CHARS,
    EvalExperimentType,
    MAX_EVAL_LAB_CONCURRENCY,
    SandboxJobStatus,
    SandboxJobType,
)
from engine.schemas import EvalDatasetItem, RetrievalConfigProxyPayload


class EvalDatasetListResponse(BaseModel):
    """评测集列表响应。"""

    items: list[EvalDatasetItem] = Field(default_factory=list)
    total: int = 0
    categories: list[str] = Field(default_factory=list)


class DatasetDeleteResponse(BaseModel):
    """删除评测集条目响应。"""

    deleted: bool = True
    id: str


class DatasetValidateResponse(BaseModel):
    """评测集全集校验结果。"""

    valid: bool
    total: int = 0
    ready_count: int = 0
    user_replace_count: int = 0
    covered_docs: int = 0
    total_docs: int = 0
    uncovered_docs: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class NamespaceInfo(BaseModel):
    """retrieval_mcp 返回的命名空间状态。"""

    index_namespace: str
    embedding_model: str = DEFAULT_EMBEDDING_MODEL
    revision: int = 0
    chunk_count: int = 0
    doc_count: int = 0


class DocIndexResponse(BaseModel):
    """retrieval_mcp 返回的文档与章节路径索引。"""

    index_namespace: str = DEFAULT_INDEX_NAMESPACE
    docs: list[str] = Field(default_factory=list)
    heading_paths_by_doc: dict[str, list[str]] = Field(default_factory=dict)


class EvalChildChunkPreview(BaseModel):
    """评测集编辑页右侧子切片预览条目。"""

    chunk_id: str = ""
    parent_id: str = ""
    chunk_index: int = 0
    heading_path: str = ""
    char_len: int = 0
    content: str = ""


class EvalParentChunkPreview(BaseModel):
    """评测集编辑页右侧父级章节预览条目。"""

    parent_id: str = ""
    level: int = 1
    heading_path: str = ""
    char_len: int = 0
    content: str = ""
    children: list[EvalChildChunkPreview] = Field(default_factory=list)


class EvalDocPreviewResponse(BaseModel):
    """GET /api/eval/doc-preview 响应。"""

    doc_id: str
    index_namespace: str = DEFAULT_INDEX_NAMESPACE
    parents: list[EvalParentChunkPreview] = Field(default_factory=list)


class EvalSingleSearchRequest(BaseModel):
    """POST /api/eval/search 单题试跑检索请求体。"""

    query: str = Field(min_length=1)
    index_namespace: str = DEFAULT_INDEX_NAMESPACE
    top_k: int = Field(default=6, ge=1, le=20)


class RetrievalEvalSearchHit(BaseModel):
    """retrieval_mcp /admin/eval/search 单条命中。"""

    chunk_id: str = ""
    doc_id: str = ""
    parent_id: str = ""
    heading_path: str = ""
    section_ids: list[str] = Field(default_factory=list)
    score: float = 0.0
    text: str = ""
    meta: dict[str, Any] = Field(default_factory=dict)


class RetrievalEvalEvidence(BaseModel):
    """retrieval_mcp /admin/eval/search 展开后的父块证据。"""

    parent_id: str = ""
    doc_id: str = ""
    heading_path: str = ""
    char_len: int = 0


class RetrievalEvalSearchResponse(BaseModel):
    """retrieval_mcp /admin/eval/search 响应体。"""

    hits: list[RetrievalEvalSearchHit] = Field(default_factory=list)
    expanded_heading_paths: list[str] = Field(default_factory=list)
    evidence: list[RetrievalEvalEvidence] = Field(default_factory=list)
    stage_ms: dict[str, int] = Field(default_factory=dict)
    elapsed_ms: int = 0
    embedding_model: str = DEFAULT_EMBEDDING_MODEL
    index_namespace: str = DEFAULT_INDEX_NAMESPACE
    revision: int = 0
    expand_mode: str = "auto"


class RetrievalEvalRunRequest(BaseModel):
    """单次纯检索评测请求体。"""

    index_namespace: str = DEFAULT_INDEX_NAMESPACE
    config_override: dict[str, Any] = Field(default_factory=dict)
    k_list: list[int] = Field(default_factory=lambda: list(DEFAULT_EVAL_K_LIST))
    tag: str = ""
    experiment_group: str = ""
    only_ready: bool = False
    only_retrieval_eligible: bool = True
    concurrency: int = Field(
        default=DEFAULT_EVAL_LAB_CONCURRENCY,
        ge=1,
        le=MAX_EVAL_LAB_CONCURRENCY,
    )
    limit: int | None = Field(default=None, ge=1)


class RetrievalEvalSweepRequest(BaseModel):
    """控制变量参数扫描请求体。"""

    index_namespace: str = DEFAULT_INDEX_NAMESPACE
    base_config: dict[str, Any] = Field(default_factory=dict)
    vary_param: str
    values: list[Any] = Field(min_length=1)
    k_list: list[int] = Field(default_factory=lambda: list(DEFAULT_EVAL_K_LIST))
    experiment_group: str = ""
    only_ready: bool = False
    only_retrieval_eligible: bool = True
    concurrency: int = Field(
        default=DEFAULT_EVAL_LAB_CONCURRENCY,
        ge=1,
        le=MAX_EVAL_LAB_CONCURRENCY,
    )
    limit: int | None = Field(default=None, ge=1)


class RetrievalEvalSummary(BaseModel):
    """主 K 值汇总指标与延迟统计。"""

    count: int = 0
    doc_eval_count: int = 0
    heading_eval_count: int = 0
    multi_doc_count: int = 0
    recall: float = 0.0
    precision: float = 0.0
    hit_rate: float = 0.0
    mrr: float = 0.0
    heading_hit: float = 0.0
    heading_recall: float = 0.0
    multi_doc_all_hit: float | None = None
    expand_heading_hit: float | None = None
    expand_heading_recall: float | None = None
    badcase_count: int = 0
    skipped_llm_only: int = 0
    avg_latency_ms: float = 0.0
    p50_latency_ms: float = 0.0
    p95_latency_ms: float = 0.0
    expand_distribution: dict[str, int] = Field(default_factory=dict)


class ScoreSeparationMetrics(BaseModel):
    """可答题与库外拒答题 Top-1 相似度分离度。"""

    answerable_count: int = 0
    answerable_top1_mean: float = 0.0
    answerable_top1_p10: float = 0.0
    refuse_count: int = 0
    refuse_top1_mean: float = 0.0
    refuse_top1_p90: float = 0.0
    gap_mean: float | None = None


class RetrievalEvalReport(BaseModel):
    """完整纯检索评测实验报告。"""

    run_id: str
    eval_type: EvalExperimentType = EvalExperimentType.RETRIEVAL
    tag: str = ""
    experiment_group: str = ""
    index_namespace: str = DEFAULT_INDEX_NAMESPACE
    embedding_model: str = DEFAULT_EMBEDDING_MODEL
    revision: int = 0
    retrieval_params: dict[str, Any] = Field(default_factory=dict)
    summary: RetrievalEvalSummary = Field(default_factory=RetrievalEvalSummary)
    by_k: dict[str, dict[str, Any]] = Field(default_factory=dict)
    by_category: dict[str, dict[str, Any]] = Field(default_factory=dict)
    by_role: dict[str, dict[str, Any]] = Field(default_factory=dict)
    score_separation: ScoreSeparationMetrics = Field(default_factory=ScoreSeparationMetrics)
    badcases: list[dict[str, Any]] = Field(default_factory=list)
    items: list[dict[str, Any]] = Field(default_factory=list)
    created_at: datetime


class RetrievalEvalSweepResponse(BaseModel):
    """控制变量扫描响应。"""

    experiment_group: str
    vary_param: str
    runs: list[RetrievalEvalReport] = Field(default_factory=list)


class ChunkParamsPayload(BaseModel):
    """沙箱切块参数配置。"""

    target_chars: int = Field(default=DEFAULT_PREVIEW_TARGET_CHARS, ge=100, le=4000)
    max_chars: int = Field(default=DEFAULT_PREVIEW_MAX_CHARS, ge=200, le=8000)
    min_chars: int = Field(default=DEFAULT_PREVIEW_MIN_CHARS, ge=50, le=2000)
    tail_merge_chars: int = Field(default=DEFAULT_PREVIEW_TAIL_MERGE_CHARS, ge=0, le=1000)


class SandboxBuildRequest(BaseModel):
    """新建沙箱对比索引请求。"""

    slug: str
    embedding_model: str = DEFAULT_EMBEDDING_MODEL
    chunk_params: ChunkParamsPayload = Field(default_factory=ChunkParamsPayload)


class SandboxJobItem(BaseModel):
    """沙箱构建/删除任务记录。"""

    job_id: str
    slug: str
    index_namespace: str
    embedding_model: str = ""
    chunk_params: dict[str, Any] = Field(default_factory=dict)
    job_type: SandboxJobType = SandboxJobType.BUILD
    status: SandboxJobStatus = SandboxJobStatus.QUEUED
    progress: dict[str, Any] = Field(default_factory=dict)
    error_message: str = ""
    created_at: datetime
    updated_at: datetime


class SandboxOverviewResponse(BaseModel):
    """沙箱命名空间与任务列表响应。"""

    namespaces: list[NamespaceInfo] = Field(default_factory=list)
    jobs: list[SandboxJobItem] = Field(default_factory=list)


class ExperimentSummaryItem(BaseModel):
    """实验历史列表摘要条目。"""

    run_id: str
    eval_type: str
    experiment_group: str = ""
    tag: str = ""
    index_namespace: str = DEFAULT_INDEX_NAMESPACE
    embedding_model: str = DEFAULT_EMBEDDING_MODEL
    retrieval_params: dict[str, Any] = Field(default_factory=dict)
    summary: dict[str, Any] = Field(default_factory=dict)
    score_separation: dict[str, Any] = Field(default_factory=dict)
    badcase_count: int = 0
    created_at: datetime


class ExperimentListResponse(BaseModel):
    """实验历史列表响应。"""

    runs: list[ExperimentSummaryItem] = Field(default_factory=list)


class TrendPoint(BaseModel):
    """实验趋势图单点数据。"""

    run_id: str
    tag: str = ""
    experiment_group: str = ""
    index_namespace: str = DEFAULT_INDEX_NAMESPACE
    embedding_model: str = DEFAULT_EMBEDDING_MODEL
    vary_value: Any = None
    recall: float = 0.0
    mrr: float = 0.0
    hit_rate: float = 0.0
    heading_hit: float = 0.0
    heading_recall: float = 0.0
    expand_heading_recall: float | None = None
    multi_doc_all_hit: float | None = None
    badcase_count: int = 0
    avg_latency_ms: float = 0.0
    p95_latency_ms: float = 0.0
    retrieval_params: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class ExperimentTrendResponse(BaseModel):
    """实验趋势曲线响应。"""

    group: str = ""
    namespace: str = ""
    baseline_id: str = ""
    vary_param: str = ""
    points: list[TrendPoint] = Field(default_factory=list)


class DeleteExperimentResponse(BaseModel):
    """删除实验记录响应。"""

    deleted: bool = True
    run_id: str


class RerankTestRequest(BaseModel):
    """精排连通性测试请求体（密钥仅在内存转发，不落盘）。"""

    rerank_mode: str = "api"
    rerank_api_provider: str = "siliconflow"
    rerank_api_url: str = ""
    rerank_model: str = "BAAI/bge-reranker-v2-m3"
    rerank_api_timeout: float = Field(default=30.0, ge=3.0, le=120.0)
    rerank_api_key: str = ""


class RerankTestResponse(BaseModel):
    """精排连通性测试响应体。"""

    ok: bool = True
    mode: str = "api"
    model: str = ""
    scores: list[float] = Field(default_factory=list)
    elapsed_ms: int = 0


class ApplyProdResponse(BaseModel):
    """一键应用实验参数至线上全局配置响应。"""

    applied: bool = True
    run_id: str
    config: RetrievalConfigProxyPayload
    reloaded: bool = False
