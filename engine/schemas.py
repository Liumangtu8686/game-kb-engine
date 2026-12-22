"""llm_app Pydantic v2 跨模块强类型契约（严禁裸 dict 跨层传递）。"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from engine.config import (
    DEFAULT_HTTP_TIMEOUT_SEC,
    DEFAULT_LLM_MAX_TOKENS,
    DEFAULT_LLM_TEMPERATURE,
    DEFAULT_LLM_TIMEOUT_SEC,
    DEFAULT_SEARCH_TOP_K,
    BadcaseReason,
    BadcaseStatus,
    ChatMode,
    ExpectedBehavior,
    LLMProvider,
    QueryIntent,
    RefusalStage,
)


class ProviderRuntimeConfig(BaseModel):
    """单次请求或评测可覆盖的 LLM Provider 运行时配置。"""

    provider: LLMProvider = LLMProvider.DEEPSEEK
    model: str = ""
    api_key: str = ""
    base_url: str = ""
    temperature: float = DEFAULT_LLM_TEMPERATURE
    max_tokens: int = DEFAULT_LLM_MAX_TOKENS
    timeout_sec: float = DEFAULT_LLM_TIMEOUT_SEC

    def to_safe_dict(self) -> dict[str, Any]:
        """导出可持久化配置，强制剥离 API Key。"""
        data = self.model_dump(mode="json")
        data["api_key"] = ""
        return data


class MCPServerConfig(BaseModel):
    """mcp_servers.yaml 中的单个 MCP Server 声明。"""

    name: str
    domain: str
    transport: Literal["streamable_http", "stdio"] = "streamable_http"
    url: str = ""
    command: str = ""
    args: list[str] = Field(default_factory=list)
    enabled: bool = True
    timeout_sec: float = DEFAULT_HTTP_TIMEOUT_SEC
    description: str = ""


class MCPServersFileConfig(BaseModel):
    """mcp_servers.yaml 根结构。"""

    servers: list[MCPServerConfig] = Field(default_factory=list)


class MCPToolSpec(BaseModel):
    """已发现的 MCP 工具元数据及 JSON Schema。"""

    server_name: str
    domain: str
    name: str
    description: str = ""
    input_schema: dict[str, Any] = Field(default_factory=dict)


class MCPToolCallRecord(BaseModel):
    """单次 MCP 工具调用轨迹（用于前端折叠展示与 Badcase Trace）。"""

    step: int = 1
    tool_name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    latency_ms: int = 0
    ok: bool = True
    result_summary: str = ""
    error: str = ""


class LLMToolCall(BaseModel):
    """LLM 返回的工具调用请求。"""

    id: str
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class LLMMessage(BaseModel):
    """统一多轮对话消息。"""

    role: Literal["system", "user", "assistant", "tool"]
    content: str = ""
    name: str = ""
    tool_call_id: str = ""
    tool_calls: list[LLMToolCall] = Field(default_factory=list)


class LLMUsage(BaseModel):
    """Token 消耗统计。"""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


class LLMResponse(BaseModel):
    """统一非流式 LLM 响应。"""

    text: str = ""
    reasoning: str = ""
    tool_calls: list[LLMToolCall] = Field(default_factory=list)
    usage: LLMUsage = Field(default_factory=LLMUsage)
    ttft_ms: int = 0
    total_ms: int = 0
    finish_reason: str = ""


class LLMStreamDelta(BaseModel):
    """统一流式增量片段。"""

    text_delta: str = ""
    reasoning_delta: str = ""
    tool_calls: list[LLMToolCall] = Field(default_factory=list)
    usage: LLMUsage | None = None
    done: bool = False
    ttft_ms: int | None = None
    total_ms: int | None = None


class DebugScoresRef(BaseModel):
    """检索分数字段（与 retrieval_mcp 协议对齐，零跨包导入）。"""

    dense: float = 0.0
    bm25: float = 0.0
    rrf: float = 0.0
    rerank: float | None = None


class RetrievedChunkRef(BaseModel):
    """问答与评测持有的检索命中片段。"""

    index: int
    doc_id: str
    doc_hash: str = ""
    parent_id: str = ""
    heading_path: str = ""
    score: float = 0.0
    expanded_text: str = ""
    debug_scores: DebugScoresRef = Field(default_factory=DebugScoresRef)


class BoundDocRef(BaseModel):
    """绑定源文档的哈希锚点。"""

    doc_id: str
    doc_hash: str = ""


class GoldenQAHitRef(BaseModel):
    """命中的黄金错题范例。"""

    qa_id: str
    question: str
    verified_answer: str
    reasoning_note: str = ""
    bound_docs: list[BoundDocRef] = Field(default_factory=list)
    similarity: float = 0.0
    status: str = "active"
    is_stale: bool = False
    project_id: str = ""
    environment: str = ""
    data_version: str = ""


class CitationItem(BaseModel):
    """解析并校验后的有效溯源角标映射。"""

    index: int
    doc_id: str
    doc_hash: str = ""
    parent_id: str = ""
    heading_path: str = ""
    score: float = 0.0


class DBEvidenceItem(BaseModel):
    """db_mcp 结构化数据库只读查询证据（以 [DB1]..[DBN] 编号入上下文）。"""

    index: int
    tool_name: str
    summary: str = ""
    schema_name: str = ""
    table_name: str = ""
    sql: str = ""
    columns: list[str] = Field(default_factory=list)
    rows: list[dict[str, Any]] = Field(default_factory=list)
    row_count: int = 0
    truncated: bool = False
    raw_preview: str = ""


class SQLExampleHitRef(BaseModel):
    """运行时从 SQL_EXAMPLES.yaml 召回的 Dynamic Few-shot 查库范例。"""

    id: str
    question: str
    tables: list[str] = Field(default_factory=list)
    sql: str
    note: str = ""
    score: float = 0.0
    retriever_mode: str = "rerank"


class CitedImageRef(BaseModel):
    """最终回答实际引用 [n] 且通过精排阈值的有效配图。"""

    chunk_index: int
    doc_id: str
    alt: str = "文档配图"
    raw_url: str


class QueryPlan(BaseModel):
    """Deep/Fast 统一查询规划输出（L1 规则 + L3 结构化 JSON）。"""

    route: QueryIntent = QueryIntent.DOC_ONLY
    is_topic_shift: bool = False
    standalone_query: str = ""
    doc_queries: list[str] = Field(default_factory=list)
    db_intent: str = ""
    need_clarify: bool = False
    clarify_question: str = ""
    planner_layer: Literal["L1_rule", "L3_llm", "fallback"] = "fallback"
    reason: str = ""
    degraded_from: QueryIntent | None = None
    matched_tables: list[str] = Field(default_factory=list)
    matched_signals: list[str] = Field(default_factory=list)
    db_unavailable_reason: str = ""


class IntentDecision(BaseModel):
    """多源意图路由判定结果。"""

    intent: QueryIntent = QueryIntent.DOC_ONLY
    confidence: float = 1.0
    reason: str = ""
    used_llm: bool = False
    db_available: bool = False
    degraded_from: QueryIntent | None = None


class DeepTraceSummary(BaseModel):
    """Deep 增强车道首轮检索、定向补查、止损与收口可观测摘要。"""

    initial_chunk_count: int = 0
    initial_top1_score: float = 0.0
    initial_golden_count: int = 0
    supplement_triggered: bool = False
    supplement_steps: int = 0
    supplement_reasons: list[str] = Field(default_factory=list)
    supplement_added_chunks: int = 0
    stop_reason: str = ""
    final_refusal_stage: RefusalStage = RefusalStage.NONE
    citation_count: int = 0
    invalid_citation_count: int = 0


class ChatTrace(BaseModel):
    """单次问答完整可观测轨迹。"""

    request_id: str
    mode: ChatMode = ChatMode.FAST
    intent: QueryIntent = QueryIntent.DOC_ONLY
    intent_reason: str = ""
    original_query: str
    is_topic_shift: bool = False
    standalone_query: str = ""
    rewritten_query: str = ""
    expand_mode: str = "none"
    fast_path: str = ""
    top1_score: float = 0.0
    refusal_stage: RefusalStage = RefusalStage.NONE
    retrieval_ms: int = 0
    ttft_ms: int = 0
    total_ms: int = 0
    usage: LLMUsage = Field(default_factory=LLMUsage)
    chunks: list[RetrievedChunkRef] = Field(default_factory=list)
    filtered_low_score_chunks: int = 0
    cited_images: list[CitedImageRef] = Field(default_factory=list)
    db_evidence: list[DBEvidenceItem] = Field(default_factory=list)
    recalled_sql_examples: list[SQLExampleHitRef] = Field(default_factory=list)
    team_memory_loaded: bool = False
    team_memory_chars: int = 0
    query_plan: QueryPlan | None = None
    golden_hits: list[GoldenQAHitRef] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    tool_calls: list[MCPToolCallRecord] = Field(default_factory=list)
    citations: list[CitationItem] = Field(default_factory=list)
    invalid_citations: list[int] = Field(default_factory=list)
    out_of_range_citations: int = 0
    ungrounded_numbers: list[str] = Field(default_factory=list)
    doc_db_conflicts: list[str] = Field(default_factory=list)
    deep_trace: DeepTraceSummary | None = None
    model_config_safe: dict[str, Any] = Field(default_factory=dict)
    project_id: str = ""
    pack_hash: str = ""
    schema_fingerprint: str = ""
    db_degraded_reason: str = ""


class ChatMessage(BaseModel):
    """前端传入的多轮历史消息。"""

    role: Literal["user", "assistant"]
    content: str


class ChatRequest(BaseModel):
    """POST /api/chat 与 /api/chat/stream 请求体。"""

    question: str = Field(min_length=1)
    history: list[ChatMessage] = Field(default_factory=list)
    mode: ChatMode = ChatMode.FAST
    top_k: int | None = None
    llm: ProviderRuntimeConfig = Field(default_factory=ProviderRuntimeConfig)


class ChatResponse(BaseModel):
    """非流式问答响应。"""

    answer: str
    reasoning: str = ""
    trace: ChatTrace


class EvalDatasetItem(BaseModel):
    """根目录 eval_dataset.jsonl 单条结构。"""

    id: str
    slot_status: str = "ready"
    replace_guide: str = ""
    role: str = ""
    category: str = ""
    difficulty: str = ""
    question: str
    is_unanswerable: bool = False
    expected_behavior: ExpectedBehavior = ExpectedBehavior.ANSWER
    expected_docs: list[str] = Field(default_factory=list)
    expected_heading_paths: list[str] = Field(default_factory=list)
    must_include_facts: list[str] = Field(default_factory=list)
    reference_answer: str = ""
    eval_retrieval: bool = True
    eval_llm: bool = True


class EvalRunRequest(BaseModel):
    """启动端到端评测任务请求体。"""

    llm: ProviderRuntimeConfig = Field(default_factory=ProviderRuntimeConfig)
    judge_llm: ProviderRuntimeConfig | None = None
    enable_judge: bool = False
    mode: ChatMode = ChatMode.FAST
    categories: list[str] = Field(default_factory=list)
    include_ids: list[str] = Field(default_factory=list)
    only_conflict_and_refusal: bool = False
    limit: int | None = None
    concurrency: int = 4
    resume_run_id: str = ""


class EvalItemResult(BaseModel):
    """单题端到端评测明细。"""

    id: str
    category: str = ""
    difficulty: str = ""
    question: str
    is_unanswerable: bool = False
    expected_behavior: ExpectedBehavior
    answer: str = ""
    refusal_stage: RefusalStage = RefusalStage.NONE
    predicted_refused: bool = False
    refusal_correct: bool = True
    citation_valid_rate: float = 1.0
    invalid_citations: list[int] = Field(default_factory=list)
    has_citations: bool = False
    top1_score: float = 0.0
    retrieval_ms: int = 0
    ttft_ms: int = 0
    total_ms: int = 0
    usage: LLMUsage = Field(default_factory=LLMUsage)
    judge_faithfulness: float | None = None
    judge_coverage: float | None = None
    judge_reason: str = ""
    error: str = ""
    chunks: list[RetrievedChunkRef] = Field(default_factory=list)
    golden_hits: list[GoldenQAHitRef] = Field(default_factory=list)


class EvalBucketMetrics(BaseModel):
    """分桶统计指标（如 cross_doc_conflict / tbd_and_unanswerable）。"""

    bucket: str
    count: int = 0
    refusal_accuracy: float = 0.0
    citation_compliance_rate: float = 0.0
    avg_faithfulness: float | None = None
    avg_coverage: float | None = None


class EvalSummaryMetrics(BaseModel):
    """端到端评测汇总 KPI。"""

    total_items: int = 0
    completed_items: int = 0
    error_count: int = 0
    hard_refusal_accuracy: float = 0.0
    semantic_refusal_accuracy: float = 0.0
    overall_refusal_accuracy: float = 0.0
    false_refusal_rate: float = 0.0
    citation_compliance_rate: float = 0.0
    citation_hallucination_rate: float = 0.0
    avg_faithfulness: float | None = None
    avg_coverage: float | None = None
    avg_retrieval_ms: float = 0.0
    avg_ttft_ms: float = 0.0
    avg_total_ms: float = 0.0
    total_prompt_tokens: int = 0
    total_completion_tokens: int = 0
    buckets: list[EvalBucketMetrics] = Field(default_factory=list)


class EvalReport(BaseModel):
    """完整端到端评测报告（落盘于 eval_e2e_runs/，不含任何 API Key）。"""

    run_id: str
    status: Literal["running", "completed", "failed"] = "running"
    created_at: datetime
    updated_at: datetime
    mode: ChatMode = ChatMode.FAST
    llm_config_safe: dict[str, Any] = Field(default_factory=dict)
    judge_config_safe: dict[str, Any] | None = None
    summary: EvalSummaryMetrics = Field(default_factory=EvalSummaryMetrics)
    items: list[EvalItemResult] = Field(default_factory=list)
    project_id: str = ""
    pack_hash: str = ""
    schema_fingerprint: str = ""


class EvalDeltaMetrics(BaseModel):
    """两次评测报告之间的 KPI 差值（target - baseline）。"""

    baseline_run_id: str
    target_run_id: str
    overall_refusal_accuracy_delta: float = 0.0
    false_refusal_rate_delta: float = 0.0
    citation_compliance_rate_delta: float = 0.0
    citation_hallucination_rate_delta: float = 0.0
    avg_retrieval_ms_delta: float = 0.0
    avg_ttft_ms_delta: float = 0.0
    avg_total_ms_delta: float = 0.0
    total_tokens_delta: int = 0
    total_prompt_tokens_delta: int = 0
    total_completion_tokens_delta: int = 0
    avg_faithfulness_delta: float | None = None
    avg_coverage_delta: float | None = None


class BadcaseCreateRequest(BaseModel):
    """用户点踩提交 Badcase 请求体（绝不自动进错题本）。"""

    reason: BadcaseReason = BadcaseReason.OTHER
    note: str = ""
    answer: str
    trace: ChatTrace


class BadcaseRecord(BaseModel):
    """data_store/badcases.jsonl 持久化实体。"""

    badcase_id: str
    status: BadcaseStatus = BadcaseStatus.PENDING
    reason: BadcaseReason = BadcaseReason.OTHER
    note: str = ""
    answer: str
    trace: ChatTrace
    graduated_eval_id: str = ""
    graduated_golden_qa_id: str = ""
    created_at: datetime
    updated_at: datetime


class BadcaseListResponse(BaseModel):
    """GET /api/feedback/badcases 响应。"""

    total: int
    pending_count: int
    items: list[BadcaseRecord] = Field(default_factory=list)


class BadcaseGraduateEvalRequest(BaseModel):
    """将 Badcase 沉淀到 eval_dataset.jsonl 的人工审核请求。"""

    role: str = "designer"
    category: str = "badcase_regression"
    difficulty: str = "medium"
    question: str = ""
    is_unanswerable: bool = False
    expected_behavior: ExpectedBehavior = ExpectedBehavior.ANSWER
    expected_docs: list[str] = Field(default_factory=list)
    expected_heading_paths: list[str] = Field(default_factory=list)
    must_include_facts: list[str] = Field(default_factory=list)
    reference_answer: str = ""


class BadcaseGraduateGoldenRequest(BaseModel):
    """将 Badcase 审核加入黄金错题本的请求。"""

    question: str = ""
    verified_answer: str = Field(min_length=1)
    reasoning_note: str = ""
    bound_docs: list[BoundDocRef] = Field(default_factory=list)


class BadcaseStatusUpdateRequest(BaseModel):
    """更新 Badcase 状态（如 doc_issue_logged / ignored）。"""

    status: Literal[BadcaseStatus.DOC_ISSUE_LOGGED, BadcaseStatus.IGNORED]
    note: str = ""


class GoldenQAProxyCreateRequest(BaseModel):
    """前端直接新增黄金错题代理请求。"""

    question: str = Field(min_length=1)
    verified_answer: str = Field(min_length=1)
    reasoning_note: str = ""
    bound_docs: list[BoundDocRef] = Field(default_factory=list)


class GoldenQAProxyPatchRequest(BaseModel):
    """前端复核更新/重新激活黄金错题代理请求。"""

    question: str | None = None
    verified_answer: str | None = None
    reasoning_note: str | None = None
    bound_docs: list[BoundDocRef] | None = None
    status: Literal["active", "stale", "archived"] | None = None
    refresh_doc_hashes: bool = True
    expected_version: int | None = Field(default=None, ge=1)


class RetrievalConfigProxyPayload(BaseModel):
    """全局固定检索层配置代理契约（与 retrieval_mcp 对齐，零跨包导入）。"""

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
