"""llm_app 全局配置、常量与枚举集中定义（零魔法数）。"""
from __future__ import annotations

from enum import Enum
from pathlib import Path

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from engine.pack_loader import ProjectContext, load_required_project_context

BASE_DIR = Path(__file__).resolve().parent.parent
WORKBENCH_DIR = BASE_DIR / "apps" / "workbench"
LLM_APP_DIR = WORKBENCH_DIR

DEFAULT_MCP_SERVERS_YAML = LLM_APP_DIR / "mcp_servers.yaml"
DEFAULT_EVAL_DATASET_PATH = BASE_DIR / "eval_dataset.jsonl"
DEFAULT_EVAL_DATASET_BACKUP_PATH = BASE_DIR / "eval_dataset.jsonl.bak"
DEFAULT_EVAL_E2E_RUNS_DIR = LLM_APP_DIR / "eval_e2e_runs"
DEFAULT_DATA_STORE_DIR = BASE_DIR / "data_store"
DEFAULT_BADCASES_PATH = DEFAULT_DATA_STORE_DIR / "badcases.jsonl"
DEFAULT_WORKBENCH_STATE_PATH = DEFAULT_DATA_STORE_DIR / "workbench_state.json"
DEFAULT_EVAL_EXPERIMENTS_PATH = DEFAULT_DATA_STORE_DIR / "eval_experiments.jsonl"
DEFAULT_SANDBOX_JOBS_PATH = DEFAULT_DATA_STORE_DIR / "sandbox_build_jobs.jsonl"
DEFAULT_TEAM_MEMORY_PATH = DEFAULT_DATA_STORE_DIR / "TEAM_MEMORY.md"
DEFAULT_SQL_EXAMPLES_PATH = DEFAULT_DATA_STORE_DIR / "SQL_EXAMPLES.yaml"
DEFAULT_KNOWLEDGE_GAPS_PATH = DEFAULT_DATA_STORE_DIR / "knowledge_gaps.jsonl"
TEAM_MEMORY_WARN_CHARS = 4000
DEFAULT_SQL_EXAMPLE_TOP_K = 3
DEFAULT_SQL_EXAMPLE_MIN_SCORE = 0.20
DEFAULT_LOCAL_RERANK_URL = "http://127.0.0.1:8795/v1/rerank"
DEFAULT_LOCAL_RERANK_MODEL = "BAAI/bge-reranker-v2-m3"
DEFAULT_LOCAL_RERANK_TIMEOUT_SEC = 5.0
SANDBOX_NAMESPACE_PREFIX = "exp_"
DEFAULT_EVAL_K_LIST = (1, 3, 5, 10)
DEFAULT_EVAL_LAB_CONCURRENCY = 1
MAX_EVAL_LAB_CONCURRENCY = 16
DEFAULT_EVAL_SEARCH_TIMEOUT_SEC = 60.0
DEFAULT_EVAL_EXPERIMENTS_LIMIT = 50
DEFAULT_SANDBOX_JOBS_LIMIT = 30
EVAL_RUN_ID_PREFIX = "ret_"
SANDBOX_JOB_ID_PREFIX = "job_"
DEFAULT_INGESTION_DATA_DIR = BASE_DIR / "data"
DEFAULT_WEB_DIR = LLM_APP_DIR / "web"

STAGING_DIR_NAME = ".staging"
ARCHIVE_DIR_NAME = ".archive"
TRIGGER_SCAN_FILENAME = ".trigger_scan"
DEFAULT_INDEX_NAMESPACE = "prod"
DEFAULT_EMBEDDING_MODEL = "BAAI/bge-m3"
DEFAULT_VECTOR_BACKEND = "pgvector"
UNCAPTIONED_MARKER = "待看图补充"
DEFAULT_PREVIEW_TARGET_CHARS = 500
DEFAULT_PREVIEW_MAX_CHARS = 800
DEFAULT_PREVIEW_MIN_CHARS = 250
DEFAULT_PREVIEW_TAIL_MERGE_CHARS = 120
DEFAULT_HASH_HEX_LEN = 16
MAX_UPLOAD_BYTES = 50 * 1024 * 1024
DEFAULT_RUNS_LIMIT = 30
DRAFT_ID_PREFIX = "draft_"
DRAFT_ID_HEX_LEN = 12
ANNOTATION_ID_PREFIX = "ann_"
CHUNK_DIRECTIVE_IGNORE = "<!-- chunk:ignore -->"
CHUNK_DIRECTIVE_MERGE_NEXT = "<!-- chunk:merge-next -->"
CHUNK_DIRECTIVE_SPLIT = "<!-- chunk:split -->"
ALLOWED_UPLOAD_EXTENSIONS = frozenset({".docx", ".md", ".zip"})
ALLOWED_IMAGE_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"})

DEFAULT_APP_HOST = "127.0.0.1"
DEFAULT_APP_PORT = 8800
DEFAULT_RETRIEVAL_MCP_URL = "http://127.0.0.1:8790"
ADMIN_TOKEN_HEADER = "X-Admin-Token"
GATEWAY_USER_HEADER = "X-Auth-User"
GATEWAY_ROLE_HEADER = "X-Auth-Role"
ADMIN_ALLOWED_ROLES = frozenset({"admin", "maintainer"})

DEFAULT_REFUSAL_TOP1_THRESHOLD = 0.30
DEFAULT_RERANK_MIN_SCORE = 0.35
DEFAULT_GOLDEN_QA_MIN_SCORE = 0.85
DEFAULT_GOLDEN_QA_DIRECT_RETURN_THRESHOLD = 0.95
DEFAULT_GOLDEN_QA_DIRECT_RETURN_ENABLED = True
DEFAULT_SEARCH_TOP_K = 5
DEFAULT_GOLDEN_TOP_K = 2
DEFAULT_AGENT_MAX_STEPS = 3
DEFAULT_DEEP_MAX_SUPPLEMENT_STEPS = 2
MAX_HISTORY_TURNS = 3
MAX_HISTORY_ANSWER_CHARS = 200
DEFAULT_HISTORY_REWRITE_TURNS = MAX_HISTORY_TURNS
DEFAULT_PLANNER_HISTORY_TURNS = MAX_HISTORY_TURNS
DEFAULT_PLANNER_MAX_TOKENS = 512
DEFAULT_PLANNER_TEMPERATURE = 0.0
DEFAULT_PLANNER_MAX_DOC_QUERIES = 3

FAST_PATH_GOLDEN_QA_DIRECT = "golden_qa_direct"
FAST_PATH_TRANSFORM_PREVIOUS = "transform_previous"
GOLDEN_QA_STATUS_ACTIVE = "active"
DB_DOC_CONFLICT_MARKER = "⚠️ 文档口径与线上配置不一致"

DEEP_STOP_REASON_HARD_REFUSAL = "retrieval_hard_refusal"
DEEP_STOP_REASON_NO_GAP = "no_gap_detected"
DEEP_STOP_REASON_NO_NEW_EVIDENCE = "no_new_valid_evidence"
DEEP_STOP_REASON_MAX_STEPS = "max_supplement_steps_reached"
DEEP_STOP_REASON_COMPLETE = "supplement_complete"
DEEP_STOP_REASON_CLARIFY = "need_clarify"
DEEP_STOP_REASON_TRANSFORM_PREVIOUS = "transform_previous"

DEFAULT_LLM_TEMPERATURE = 0.1
DEFAULT_LLM_MAX_TOKENS = 2048
DEFAULT_LLM_TIMEOUT_SEC = 60.0
DEFAULT_MCP_TIMEOUT_SEC = 30.0
DEFAULT_MCP_CB_FAILURE_THRESHOLD = 3
DEFAULT_MCP_CB_RECOVERY_SEC = 30.0
DEFAULT_HTTP_TIMEOUT_SEC = 30.0
DEFAULT_RETRY_MAX_ATTEMPTS = 3
DEFAULT_RETRY_BASE_DELAY_SEC = 0.8
RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})

DEFAULT_EVAL_CONCURRENCY = 4
MIN_EVAL_CONCURRENCY = 1
MAX_EVAL_CONCURRENCY = 16
SCORE_ROUND_DECIMALS = 4
PCT_SCALE = 100.0
MS_PER_SECOND = 1000.0

DEFAULT_PG_POOL_MIN_SIZE = 1
DEFAULT_PG_POOL_MAX_SIZE = 10
DEFAULT_PG_CONNECT_TIMEOUT_SEC = 5

DEFAULT_DEEPSEEK_BASE_URL = "https://api.deepseek.com/v1"
DEFAULT_DEEPSEEK_MODEL = "deepseek-chat"
DEFAULT_OPENAI_BASE_URL = "https://api.openai.com/v1"
DEFAULT_OPENAI_MODEL = "gpt-4o-mini"
DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"

MCP_DOMAIN_DOC = "doc"
MCP_DOMAIN_DB = "db"
DEFAULT_DB_MAX_STEPS = 3
DEFAULT_DB_EVIDENCE_MAX_ROWS_PREVIEW = 20
DEFAULT_INTENT_LLM_FALLBACK_ENABLED = True

TOOL_SEARCH_GAME_DOCS = "doc.search_game_docs"
TOOL_SEARCH_GOLDEN_QA = "doc.search_golden_qa"
TOOL_LIST_GAME_DOCS = "doc.list_game_docs"
TOOL_GET_DOC_OUTLINE = "doc.get_doc_outline"
TOOL_READ_DOC_SECTION = "doc.read_doc_section"

TOOL_DB_LIST_TABLES = "db.list_tables"
TOOL_DB_DESCRIBE_TABLE = "db.describe_table"
TOOL_DB_SEARCH_SCHEMA = "db.search_schema"
TOOL_DB_QUERY_TABLE = "db.query_table"
TOOL_DB_EXECUTE_SQL = "db.execute_readonly_sql"
DB_TOOL_NAMES = frozenset({
    TOOL_DB_LIST_TABLES,
    TOOL_DB_DESCRIBE_TABLE,
    TOOL_DB_SEARCH_SCHEMA,
    TOOL_DB_QUERY_TABLE,
    TOOL_DB_EXECUTE_SQL,
})

STANDARD_RETRIEVAL_REFUSAL_TEXT = (
    "现有策划文档中未找到与该问题直接相关的依据（检索置信度不足），"
    "无法据此给出可靠结论。建议核对关键词或补充相关策划文档后再试。"
)


class StorageBackend(str, Enum):
    """持久化存储后端枚举。"""

    LOCAL = "local"
    POSTGRES = "postgres"


class LLMProvider(str, Enum):
    """支持的原生 LLM Provider 枚举。"""

    DEEPSEEK = "deepseek"
    OPENAI = "openai"
    GEMINI = "gemini"


class ChatMode(str, Enum):
    """问答编排车道模式。"""

    FAST = "fast"
    DEEP = "deep"


class QueryIntent(str, Enum):
    """知识库多源意图路由分类。"""

    DOC_ONLY = "doc_only"
    DB_ONLY = "db_only"
    HYBRID = "hybrid"
    CLARIFY = "clarify"
    TRANSFORM_PREVIOUS = "transform_previous"


class CircuitState(str, Enum):
    """MCP 服务端点熔断器状态。"""

    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class RefusalStage(str, Enum):
    """拒答发生层级标记。"""

    NONE = "none"
    RETRIEVAL = "retrieval"
    GENERATION = "generation"


class ExpectedBehavior(str, Enum):
    """评测集期望行为分类。"""

    ANSWER = "answer"
    POINT_OUT_CONFLICT = "point_out_conflict"
    STATE_TBD_OR_RESERVED = "state_tbd_or_reserved"
    REFUSE = "refuse"


class BadcaseStatus(str, Enum):
    """Badcase 分诊生命周期状态。"""

    PENDING = "pending"
    GRADUATED_EVAL = "graduated_eval"
    GRADUATED_GOLDEN_QA = "graduated_golden_qa"
    DOC_ISSUE_LOGGED = "doc_issue_logged"
    IGNORED = "ignored"


class BadcaseReason(str, Enum):
    """Badcase 人工点踩归因标签。"""

    HALLUCINATION = "hallucination"
    RETRIEVAL_MISS = "retrieval_miss"
    BAD_CITATION = "bad_citation"
    CONFLICT_MISSED = "conflict_missed"
    OVER_REFUSAL = "over_refusal"
    SHOULD_REFUSE = "should_refuse"
    INCOMPLETE = "incomplete"
    OTHER = "other"


class DraftStatus(str, Enum):
    """文档入库草稿审核工作流状态。"""

    UPLOADED = "uploaded"
    SCRIPT_CLEANED = "script_cleaned"
    AGENT_REVIEWED = "agent_reviewed"
    PENDING_REVIEW = "pending_review"
    APPROVED = "approved"
    INDEXED = "indexed"
    REJECTED = "rejected"
    PENDING_DELETE = "pending_delete"


class RiskLevel(str, Enum):
    """草稿质检与审查风险级别。"""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class AnnotationStatus(str, Enum):
    """切块业务标注哈希锚定状态。"""

    ACTIVE = "active"
    NEEDS_RECONFIRM = "needs_reconfirm"


class EvalExperimentType(str, Enum):
    """离线评测实验类型。"""

    RETRIEVAL = "retrieval"
    SWEEP = "sweep"
    E2E = "e2e"


class SandboxJobStatus(str, Enum):
    """沙箱索引构建/清理任务状态。"""

    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class SandboxJobType(str, Enum):
    """沙箱任务类型。"""

    BUILD = "build"
    DROP = "drop"


class LLMAppSettings(BaseSettings):
    """llm_app 运行时配置（集中管理端口、路径、阈值与默认密钥回退）。"""

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    project_pack: str = Field(default="", alias="PROJECT_PACK")
    project_context: ProjectContext | None = Field(default=None, exclude=True)

    host: str = Field(default=DEFAULT_APP_HOST, alias="LLM_APP_HOST")
    port: int = Field(default=DEFAULT_APP_PORT, alias="LLM_APP_PORT")
    retrieval_mcp_admin_url: str = Field(default=DEFAULT_RETRIEVAL_MCP_URL, alias="RETRIEVAL_MCP_URL")
    retrieval_mcp_admin_token: str = Field(default="", alias="RETRIEVAL_MCP_ADMIN_TOKEN")
    workbench_admin_token: str = Field(default="", alias="WORKBENCH_ADMIN_TOKEN")
    workbench_trust_gateway_headers: bool = Field(default=False, alias="WORKBENCH_TRUST_GATEWAY_HEADERS")
    workbench_allow_insecure_local_dev: bool = Field(
        default=False,
        alias="WORKBENCH_ALLOW_INSECURE_LOCAL_DEV",
    )

    mcp_servers_yaml: Path = Field(default=DEFAULT_MCP_SERVERS_YAML, alias="MCP_SERVERS_YAML")
    eval_dataset_path: Path = Field(default=DEFAULT_EVAL_DATASET_PATH, alias="EVAL_DATASET_PATH")
    eval_dataset_backup_path: Path = Field(
        default=DEFAULT_EVAL_DATASET_BACKUP_PATH,
        alias="EVAL_DATASET_BACKUP_PATH",
    )
    eval_e2e_runs_dir: Path = Field(default=DEFAULT_EVAL_E2E_RUNS_DIR, alias="EVAL_E2E_RUNS_DIR")
    badcases_path: Path = Field(default=DEFAULT_BADCASES_PATH, alias="BADCASES_PATH")
    workbench_state_path: Path = Field(default=DEFAULT_WORKBENCH_STATE_PATH, alias="WORKBENCH_STATE_PATH")
    eval_experiments_path: Path = Field(default=DEFAULT_EVAL_EXPERIMENTS_PATH, alias="EVAL_EXPERIMENTS_PATH")
    sandbox_jobs_path: Path = Field(default=DEFAULT_SANDBOX_JOBS_PATH, alias="SANDBOX_JOBS_PATH")
    team_memory_path: Path = Field(default=DEFAULT_TEAM_MEMORY_PATH, alias="TEAM_MEMORY_PATH")
    sql_examples_path: Path = Field(default=DEFAULT_SQL_EXAMPLES_PATH, alias="SQL_EXAMPLES_PATH")
    knowledge_gaps_path: Path = Field(default=DEFAULT_KNOWLEDGE_GAPS_PATH, alias="KNOWLEDGE_GAPS_PATH")
    team_memory_warn_chars: int = Field(default=TEAM_MEMORY_WARN_CHARS, alias="TEAM_MEMORY_WARN_CHARS")
    sql_example_top_k: int = Field(default=DEFAULT_SQL_EXAMPLE_TOP_K, alias="SQL_EXAMPLE_TOP_K")
    sql_example_min_score: float = Field(default=DEFAULT_SQL_EXAMPLE_MIN_SCORE, alias="SQL_EXAMPLE_MIN_SCORE")
    local_rerank_url: str = Field(default=DEFAULT_LOCAL_RERANK_URL, alias="LOCAL_RERANK_URL")
    local_rerank_model: str = Field(default=DEFAULT_LOCAL_RERANK_MODEL, alias="LOCAL_RERANK_MODEL")
    local_rerank_timeout_sec: float = Field(
        default=DEFAULT_LOCAL_RERANK_TIMEOUT_SEC, alias="LOCAL_RERANK_TIMEOUT_SEC"
    )
    ingestion_data_dir: Path = Field(default=DEFAULT_INGESTION_DATA_DIR, alias="INGESTION_SOURCE_DIR")
    default_index_namespace: str = Field(default=DEFAULT_INDEX_NAMESPACE, alias="INGESTION_INDEX_NAMESPACE")
    web_dir: Path = DEFAULT_WEB_DIR

    refusal_top1_threshold: float = Field(
        default=DEFAULT_REFUSAL_TOP1_THRESHOLD,
        alias="REFUSAL_TOP1_THRESHOLD",
    )
    rerank_min_score: float = Field(
        default=DEFAULT_RERANK_MIN_SCORE,
        alias="RERANK_MIN_SCORE",
    )
    golden_qa_min_score: float = Field(
        default=DEFAULT_GOLDEN_QA_MIN_SCORE,
        alias="GOLDEN_QA_MIN_SCORE",
    )
    golden_qa_direct_return_enabled: bool = Field(
        default=DEFAULT_GOLDEN_QA_DIRECT_RETURN_ENABLED,
        alias="GOLDEN_QA_DIRECT_RETURN_ENABLED",
    )
    golden_qa_direct_return_threshold: float = Field(
        default=DEFAULT_GOLDEN_QA_DIRECT_RETURN_THRESHOLD,
        alias="GOLDEN_QA_DIRECT_RETURN_THRESHOLD",
    )
    agent_max_steps: int = Field(default=DEFAULT_AGENT_MAX_STEPS, alias="AGENT_MAX_STEPS")
    deep_max_supplement_steps: int = Field(
        default=DEFAULT_DEEP_MAX_SUPPLEMENT_STEPS,
        alias="DEEP_MAX_SUPPLEMENT_STEPS",
    )
    max_history_turns: int = Field(
        default=MAX_HISTORY_TURNS,
        alias="MAX_HISTORY_TURNS",
    )
    max_history_answer_chars: int = Field(
        default=MAX_HISTORY_ANSWER_CHARS,
        alias="MAX_HISTORY_ANSWER_CHARS",
    )
    db_max_steps: int = Field(default=DEFAULT_DB_MAX_STEPS, alias="DB_MAX_STEPS")
    intent_llm_fallback_enabled: bool = Field(
        default=DEFAULT_INTENT_LLM_FALLBACK_ENABLED,
        alias="INTENT_LLM_FALLBACK_ENABLED",
    )
    mcp_cb_failure_threshold: int = Field(
        default=DEFAULT_MCP_CB_FAILURE_THRESHOLD,
        alias="MCP_CB_FAILURE_THRESHOLD",
    )
    mcp_cb_recovery_sec: float = Field(
        default=DEFAULT_MCP_CB_RECOVERY_SEC,
        alias="MCP_CB_RECOVERY_SEC",
    )
    eval_concurrency: int = Field(default=DEFAULT_EVAL_CONCURRENCY, alias="EVAL_CONCURRENCY")
    default_llm_provider: str = Field(default="", alias="DEFAULT_LLM_PROVIDER")
    doc_assets_base_url: str = Field(default="", alias="DOC_ASSETS_BASE_URL")
    doc_assets_dirs: str = Field(default="data,docs", alias="DOC_ASSETS_DIRS")

    deepseek_api_key: str = Field(default="", alias="DEEPSEEK_API_KEY")
    deepseek_base_url: str = Field(default=DEFAULT_DEEPSEEK_BASE_URL, alias="DEEPSEEK_BASE_URL")
    deepseek_default_model: str = Field(default=DEFAULT_DEEPSEEK_MODEL, alias="DEEPSEEK_DEFAULT_MODEL")

    openai_api_key: str = Field(default="", alias="OPENAI_API_KEY")
    openai_base_url: str = Field(default=DEFAULT_OPENAI_BASE_URL, alias="OPENAI_BASE_URL")
    openai_default_model: str = Field(default=DEFAULT_OPENAI_MODEL, alias="OPENAI_DEFAULT_MODEL")

    gemini_api_key: str = Field(default="", alias="GEMINI_API_KEY")
    gemini_default_model: str = Field(default=DEFAULT_GEMINI_MODEL, alias="GEMINI_DEFAULT_MODEL")

    storage_backend: StorageBackend = Field(
        default=StorageBackend.LOCAL,
        alias="STORAGE_BACKEND",
    )
    database_url: str = Field(default="", alias="DATABASE_URL")
    pg_pool_min_size: int = Field(default=DEFAULT_PG_POOL_MIN_SIZE, alias="PG_POOL_MIN_SIZE")
    pg_pool_max_size: int = Field(default=DEFAULT_PG_POOL_MAX_SIZE, alias="PG_POOL_MAX_SIZE")
    pg_connect_timeout_sec: int = Field(
        default=DEFAULT_PG_CONNECT_TIMEOUT_SEC,
        alias="PG_CONNECT_TIMEOUT_SEC",
    )

    @model_validator(mode="after")
    def _apply_project_pack(self) -> LLMAppSettings:
        ctx = self.project_context
        if ctx is None and self.project_pack.strip():
            ctx = load_required_project_context(self.project_pack, base_dir=BASE_DIR)
            self.project_context = ctx
        if ctx is None:
            return self
        rp = ctx.runtime_paths
        overrides: dict[str, object] = {
            "eval_e2e_runs_dir": rp.eval_e2e_runs,
            "badcases_path": rp.badcases_path,
            "workbench_state_path": rp.workbench_state_path,
            "eval_experiments_path": rp.eval_experiments_path,
            "sandbox_jobs_path": rp.sandbox_jobs_path,
            "team_memory_path": rp.team_memory_path,
            "sql_examples_path": rp.sql_examples_path,
            "knowledge_gaps_path": rp.knowledge_gaps_path,
            "ingestion_data_dir": ctx.resolve_doc_source_dir(),
            "default_index_namespace": ctx.retrieval.prod_namespace,
            "refusal_top1_threshold": ctx.retrieval.refusal_top1_threshold,
            "rerank_min_score": ctx.retrieval.rerank_min_score,
            "golden_qa_min_score": ctx.retrieval.golden_qa_min_score,
            "golden_qa_direct_return_threshold": ctx.retrieval.golden_qa_direct_return_threshold,
        }
        eval_ds = ctx.resolve_eval_dataset_path()
        if eval_ds is not None:
            overrides["eval_dataset_path"] = eval_ds
        for field_name, val in overrides.items():
            if field_name not in self.model_fields_set:
                setattr(self, field_name, val)
        return self

    @property
    def project_id(self) -> str:
        return self.project_context.project_id if self.project_context else ""

    @property
    def pack_version(self) -> str:
        return self.project_context.manifest.pack_version if self.project_context else ""

    @property
    def pack_hash(self) -> str:
        return self.project_context.pack_hash if self.project_context else ""

    @property
    def environment(self) -> str:
        return self.project_context.manifest.environment if self.project_context else ""
