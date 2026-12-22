"""retrieval_mcp Pydantic v2 强类型数据契约。"""
from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class GoldenQAStatus(str, Enum):
    """黄金错题本记录状态。"""

    ACTIVE = "active"
    STALE = "stale"
    ARCHIVED = "archived"


class DebugScores(BaseModel):
    """单条检索片段各路召回/精排分数明细。"""

    dense: float = 0.0
    bm25: float = 0.0
    rrf: float = 0.0
    rerank: float | None = None


class RetrievedChunk(BaseModel):
    """结构化检索命中片段。"""

    index: int
    doc_id: str
    doc_hash: str = ""
    parent_id: str
    heading_path: str
    score: float
    expanded_text: str
    debug_scores: DebugScores = Field(default_factory=DebugScores)


class SearchGameDocsResponse(BaseModel):
    """doc.search_game_docs 结构化输出。"""

    query: str
    expand_mode: str
    top1_score: float
    low_confidence: bool
    refusal_threshold_hint: float
    retrieval_ms: int
    chunks: list[RetrievedChunk] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class BoundDocRef(BaseModel):
    """黄金错题本绑定的源文档哈希锚点。"""

    doc_id: str
    doc_hash: str = ""


class GoldenQAHit(BaseModel):
    """doc.search_golden_qa 命中条目。"""

    qa_id: str
    question: str
    verified_answer: str
    reasoning_note: str = ""
    bound_docs: list[BoundDocRef] = Field(default_factory=list)
    similarity: float
    project_id: str = ""
    environment: str = ""
    data_version: str = ""
    release_id: str = ""


class SearchGoldenQAResponse(BaseModel):
    """doc.search_golden_qa 结构化输出。"""

    query: str
    min_score: float
    hits: list[GoldenQAHit] = Field(default_factory=list)


class GoldenQARecord(BaseModel):
    """黄金错题本持久化实体。"""

    qa_id: str
    question: str
    verified_answer: str
    reasoning_note: str = ""
    source_doc_id: str = ""
    bound_docs: list[BoundDocRef] = Field(default_factory=list)
    is_stale: bool = False
    status: GoldenQAStatus = GoldenQAStatus.ACTIVE
    stale_reason: str = ""
    source_badcase_id: str = ""
    project_id: str = ""
    environment: str = ""
    data_version: str = ""
    release_id: str = ""
    version: int = 1
    created_at: datetime
    updated_at: datetime


class GoldenQACreateRequest(BaseModel):
    """POST /admin/golden-qa 请求体。"""

    question: str = Field(min_length=1)
    verified_answer: str = Field(min_length=1)
    reasoning_note: str = ""
    bound_docs: list[BoundDocRef] = Field(default_factory=list)
    source_badcase_id: str = ""
    project_id: str = ""
    environment: str = ""
    data_version: str = ""
    release_id: str = ""


class GoldenQAPatchRequest(BaseModel):
    """PATCH /admin/golden-qa/{qa_id} 请求体（人工复核改写并重新激活）。"""

    question: str | None = None
    verified_answer: str | None = None
    reasoning_note: str | None = None
    bound_docs: list[BoundDocRef] | None = None
    status: GoldenQAStatus | None = None
    refresh_doc_hashes: bool = True


class GoldenQAListResponse(BaseModel):
    """GET /admin/golden-qa 响应。"""

    total: int
    active_count: int
    stale_count: int
    items: list[GoldenQARecord] = Field(default_factory=list)


class DocListItem(BaseModel):
    """文档目录条目。"""

    doc_id: str
    doc_hash: str
    section_count: int
    char_len: int


class ListGameDocsResponse(BaseModel):
    """doc.list_game_docs 结构化输出。"""

    keyword: str = ""
    total: int
    docs: list[DocListItem] = Field(default_factory=list)


class OutlineNode(BaseModel):
    """文档多级标题树节点。"""

    parent_id: str
    level: int
    heading_path: str
    char_len: int


class DocOutlineResponse(BaseModel):
    """doc.get_doc_outline 结构化输出。"""

    doc_id: str
    doc_hash: str
    nodes: list[OutlineNode] = Field(default_factory=list)


class ReadDocSectionResponse(BaseModel):
    """doc.read_doc_section 结构化输出。"""

    doc_id: str
    doc_hash: str
    parent_id: str
    heading_path: str
    full_doc: bool
    char_len: int
    text: str


from engine.retrieval.retrieval_mcp.config import (
    DEFAULT_EMBEDDING_MODEL,
    DEFAULT_INDEX_NAMESPACE,
    EMBED_MAX_TEXTS_PER_BATCH,
    VectorBackend,
)


class HealthResponse(BaseModel):
    """GET /health 响应。"""

    status: Literal["ok"] = "ok"
    service: str = "retrieval_mcp"
    project_id: str = ""
    pack_version: str = ""
    pack_hash: str = ""
    environment: str = ""
    vector_backend: str = VectorBackend.CHROMA.value
    embedding_model: str = DEFAULT_EMBEDDING_MODEL
    loaded_revision: int = 0
    doc_count: int = 0
    chunk_count: int = 0
    golden_qa_total: int = 0
    golden_qa_active: int = 0


class ReloadResponse(BaseModel):
    """POST /admin/reload 响应。"""

    reloaded: bool = True
    doc_count: int
    golden_qa_total: int
    golden_qa_stale: int
    loaded_revision: int = 0


class InternalEmbedRequest(BaseModel):
    """POST /internal/embed 请求体。"""

    texts: list[str] = Field(default_factory=list, max_length=EMBED_MAX_TEXTS_PER_BATCH)
    model: str | None = None


class InternalEmbedResponse(BaseModel):
    """POST /internal/embed 响应体。"""

    vectors: list[list[float]] = Field(default_factory=list)
    model: str
    dim: int = 0


class RetrievalConfigPayload(BaseModel):
    """可持久化的全局检索层配置（不含任何 API Key）。"""

    embedding_model: str = "BAAI/bge-m3"
    enable_dense: bool = True
    dense_top_n: int = Field(default=15, ge=1, le=100)
    enable_bm25: bool = True
    bm25_top_n: int = Field(default=20, ge=1, le=100)
    bm25_k1: float = Field(default=1.5, ge=0.1, le=5.0)
    bm25_b: float = Field(default=0.75, ge=0.0, le=1.0)
    use_game_dict: bool = False
    enable_rrf: bool = True
    rrf_k: int = Field(default=60, ge=1, le=500)
    dense_weight: float = Field(default=1.0, ge=0.0, le=10.0)
    bm25_weight: float = Field(default=1.0, ge=0.0, le=10.0)
    enable_rerank: bool = True
    rerank_mode: Literal["local", "api"] = "api"
    rerank_api_provider: str = "siliconflow"
    rerank_api_url: str = ""
    rerank_model: str = "BAAI/bge-reranker-v2-m3"
    rerank_top_n: int = Field(default=15, ge=1, le=100)
    rerank_api_timeout: float = Field(default=30.0, ge=3.0, le=120.0)
    top_k: int = Field(default=5, ge=1, le=20)
    min_score: float = Field(default=0.03, ge=0.0, le=1.0)
    dedup_parent: bool = True
    max_chunks_per_doc: int = Field(default=2, ge=0, le=20)
    expand: Literal["auto", "none", "section", "chapter", "doc"] = "auto"
    budget: int = Field(default=8000, ge=500, le=64000)
    only_ready: bool = False
    only_retrieval_eligible: bool = True
    refusal_top1_threshold: float = Field(default=0.30, ge=0.0, le=1.0)
    updated_at: datetime | None = None


class NamespaceInfo(BaseModel):
    """单个索引命名空间元信息。"""

    index_namespace: str
    embedding_model: str
    revision: int = 0
    chunk_count: int = 0
    doc_count: int = 0


class EvalNamespacesResponse(BaseModel):
    """GET /admin/eval/namespaces 响应。"""

    namespaces: list[NamespaceInfo] = Field(default_factory=list)


class EvalDocIndexResponse(BaseModel):
    """GET /admin/eval/doc-index 响应。"""

    index_namespace: str
    docs: list[str] = Field(default_factory=list)
    heading_paths_by_doc: dict[str, list[str]] = Field(default_factory=dict)


class EvalConfigOverride(BaseModel):
    """POST /admin/eval/search 临时参数覆写（不持久化）。"""

    model_config = ConfigDict(extra="forbid")

    enable_dense: bool | None = None
    dense_top_n: int | None = Field(default=None, ge=1, le=100)
    enable_bm25: bool | None = None
    bm25_top_n: int | None = Field(default=None, ge=1, le=100)
    bm25_k1: float | None = Field(default=None, ge=0.1, le=5.0)
    bm25_b: float | None = Field(default=None, ge=0.0, le=1.0)
    use_game_dict: bool | None = None
    enable_rrf: bool | None = None
    rrf_k: int | None = Field(default=None, ge=1, le=500)
    dense_weight: float | None = Field(default=None, ge=0.0, le=10.0)
    bm25_weight: float | None = Field(default=None, ge=0.0, le=10.0)
    enable_rerank: bool | None = None
    rerank_mode: Literal["local", "api"] | None = None
    rerank_api_provider: str | None = None
    rerank_api_url: str | None = None
    rerank_model: str | None = None
    rerank_top_n: int | None = Field(default=None, ge=1, le=100)
    rerank_api_timeout: float | None = Field(default=None, ge=3.0, le=120.0)
    top_k: int | None = Field(default=None, ge=1, le=20)
    min_score: float | None = Field(default=None, ge=0.0, le=1.0)
    dedup_parent: bool | None = None
    max_chunks_per_doc: int | None = Field(default=None, ge=0, le=20)
    expand: Literal["auto", "none", "section", "chapter", "doc"] | None = None
    budget: int | None = Field(default=None, ge=500, le=64000)
    only_ready: bool | None = None
    only_retrieval_eligible: bool | None = None
    refusal_top1_threshold: float | None = Field(default=None, ge=0.0, le=1.0)


class EvalSearchRequest(BaseModel):
    """POST /admin/eval/search 请求体。"""

    query: str = Field(min_length=1)
    index_namespace: str = DEFAULT_INDEX_NAMESPACE
    config_override: EvalConfigOverride = Field(default_factory=EvalConfigOverride)
    top_k: int | None = Field(default=None, ge=1, le=20)


class EvalSearchHit(BaseModel):
    """评测检索命中子块条目。"""

    chunk_id: str
    doc_id: str
    parent_id: str
    heading_path: str
    section_ids: list[str] = Field(default_factory=list)
    score: float
    text: str
    meta: dict[str, Any] = Field(default_factory=dict)


class EvalEvidenceItem(BaseModel):
    """评测展开后的父块证据条目。"""

    parent_id: str
    doc_id: str
    heading_path: str
    char_len: int


class EvalStageMs(BaseModel):
    """检索流水线各阶段耗时（ms）。"""

    dense: int = 0
    bm25: int = 0
    fuse: int = 0
    rerank: int = 0
    expand: int = 0


class EvalSearchResponse(BaseModel):
    """POST /admin/eval/search 响应体。"""

    hits: list[EvalSearchHit] = Field(default_factory=list)
    expanded_heading_paths: list[str] = Field(default_factory=list)
    evidence: list[EvalEvidenceItem] = Field(default_factory=list)
    stage_ms: EvalStageMs = Field(default_factory=EvalStageMs)
    elapsed_ms: int = 0
    embedding_model: str
    index_namespace: str
    revision: int = 0
    expand_mode: str = "none"


class EvalRerankTestRequest(BaseModel):
    """POST /admin/eval/rerank-test 精排连通性测试请求体（密钥仅在内存使用，不落盘不打印）。"""

    rerank_mode: Literal["local", "api"] = "api"
    rerank_api_provider: str = "siliconflow"
    rerank_api_url: str = ""
    rerank_model: str = "BAAI/bge-reranker-v2-m3"
    rerank_api_timeout: float = Field(default=30.0, ge=3.0, le=120.0)
    rerank_api_key: str = ""


class EvalRerankTestResponse(BaseModel):
    """POST /admin/eval/rerank-test 精排连通性测试响应体。"""

    ok: bool = True
    mode: str = "api"
    model: str = ""
    scores: list[float] = Field(default_factory=list)
    elapsed_ms: int = 0


class EvalChildChunkItem(BaseModel):
    """GET /admin/eval/doc-preview 子切片条目。"""

    chunk_id: str
    parent_id: str = ""
    chunk_index: int = 0
    heading_path: str = ""
    char_len: int = 0
    content: str = ""


class EvalParentChunkItem(BaseModel):
    """GET /admin/eval/doc-preview 父级章节条目（含子切片）。"""

    parent_id: str
    level: int = 1
    heading_path: str
    char_len: int = 0
    content: str = ""
    children: list[EvalChildChunkItem] = Field(default_factory=list)


class EvalDocPreviewResponse(BaseModel):
    """GET /admin/eval/doc-preview 文档父子块全局预览响应。"""

    doc_id: str
    index_namespace: str
    parents: list[EvalParentChunkItem] = Field(default_factory=list)



