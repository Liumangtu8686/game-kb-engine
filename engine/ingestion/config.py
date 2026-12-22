"""ingestion 配置与常量集中定义（零魔法数）。"""
from __future__ import annotations

from pathlib import Path

from dotenv import load_dotenv
from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from engine.pack_loader import ProjectContext, load_required_project_context

BASE_DIR = Path(__file__).resolve().parents[2]
DEFAULT_SOURCE_DIR = BASE_DIR / "data"

MARKDOWN_EXTENSION = ".md"
DOCX_EXTENSION = ".docx"
DEFAULT_HASH_HEX_LEN = 16
RUN_ID_PREFIX = "ing_"
RUN_ID_HEX_LEN = 12
DRAFT_ID_PREFIX = "drf_"
ANNOTATION_ID_PREFIX = "ann_"

DEFAULT_CHUNK_TARGET_CHARS = 500
DEFAULT_CHUNK_MAX_CHARS = 800
DEFAULT_CHUNK_MIN_CHARS = 250
DEFAULT_TAIL_MERGE_CHARS = 120
DEFAULT_MAX_CHILD_HARD_LIMIT = 1600
DEFAULT_MIN_TABLE_LINES = 3
DEFAULT_TABLE_HEADER_LINES = 2
DEFAULT_MIN_PARENT_LINES = 2

DOC_PARENT_SUFFIX = "#DOC"
CHAPTER_PARENT_PREFIX = "#C"
SECTION_PARENT_PREFIX = "S"
CHILD_ID_SEP = "#"
HEADING_PATH_SEP = " > "
BLOCK_SEP = "\n\n"

MAX_HEADING_LEVEL_PARSE = 3
MAX_HEADING_LEVEL_QA = 6
MIN_FENCE_LEN = 3

REPLACEMENT_CHAR = "\ufffd"
NULL_BYTE = "\x00"
ASCII_DEL = 0x7F
ASCII_SPACE = 0x20
ALLOWED_CONTROL_CHARS = frozenset({"\t", "\n", "\r"})

DEFAULT_PG_POOL_MIN_SIZE = 1
DEFAULT_PG_POOL_MAX_SIZE = 4
DEFAULT_PG_CONNECT_TIMEOUT_SEC = 5
DEFAULT_STALE_REASON = "source_doc_changed"

DEFAULT_COLLECTION_NAME = "docs"
DEFAULT_EMBEDDING_MODEL = "BAAI/bge-m3"
LEGACY_EMBEDDING_MODEL = "BAAI/bge-small-zh-v1.5"
DEFAULT_CHROMA_BATCH_SIZE = 1000
VECTOR_BACKEND_CHROMA = "chroma"
VECTOR_BACKEND_PGVECTOR = "pgvector"
VECTOR_BACKEND_NOOP = "noop"
DEFAULT_CHROMA_LEGACY_DIR = BASE_DIR / "chroma_db"
DEFAULT_CHROMA_INDICES_ROOT = BASE_DIR / "chroma_indices"

DEFAULT_INDEX_NAMESPACE = "prod"
VECTOR_DIM_BGE_M3 = 1024
INGESTION_WATCH_ENABLED = True
INGESTION_POLL_INTERVAL_SEC = 30
INGESTION_QUEUE_POLL_SEC = 2
INGESTION_FILE_QUIET_SEC = 3
INGESTION_ADVISORY_LOCK_ID = 38003801
RETRIEVAL_MCP_URL = "http://127.0.0.1:8790"
INGESTION_EMBED_REMOTE_ENABLED = True
STAGING_DIR_NAME = ".staging"
ARCHIVE_DIR_NAME = ".archive"
UNCAPTIONED_MARKER = "待看图补充"
AUTO_APPROVE_LOW_RISK = False

ADMIN_TOKEN_HEADER = "X-Admin-Token"
DEFAULT_EMBED_HTTP_TIMEOUT_SEC = 120.0
DEFAULT_RELOAD_HTTP_TIMEOUT_SEC = 10.0
DEFAULT_VISION_TIMEOUT_SEC = 60.0
DEFAULT_EMBED_BATCH_SIZE = 32
UI_SCREENSHOT_EXAMPLE_NOTICE = "图中数值为示例"

CHUNK_DIRECTIVE_IGNORE = "<!-- chunk:ignore -->"
CHUNK_DIRECTIVE_MERGE_NEXT = "<!-- chunk:merge-next -->"
CHUNK_DIRECTIVE_SPLIT = "<!-- chunk:split -->"

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_QA_FAILED = 2


class IngestionSettings(BaseSettings):
    """增量入库管道配置（支持环境变量与 .env 注入）。"""

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    source_dir: Path = Field(default=DEFAULT_SOURCE_DIR, alias="INGESTION_SOURCE_DIR")
    database_url: str = Field(default="", alias="DATABASE_URL")
    pg_pool_min_size: int = Field(default=DEFAULT_PG_POOL_MIN_SIZE, alias="PG_POOL_MIN_SIZE")
    pg_pool_max_size: int = Field(default=DEFAULT_PG_POOL_MAX_SIZE, alias="PG_POOL_MAX_SIZE")
    pg_connect_timeout_sec: int = Field(
        default=DEFAULT_PG_CONNECT_TIMEOUT_SEC,
        alias="PG_CONNECT_TIMEOUT_SEC",
    )

    chunk_target_chars: int = Field(
        default=DEFAULT_CHUNK_TARGET_CHARS,
        alias="INGESTION_CHUNK_TARGET_CHARS",
    )
    chunk_max_chars: int = Field(
        default=DEFAULT_CHUNK_MAX_CHARS,
        alias="INGESTION_CHUNK_MAX_CHARS",
    )
    chunk_min_chars: int = Field(
        default=DEFAULT_CHUNK_MIN_CHARS,
        alias="INGESTION_CHUNK_MIN_CHARS",
    )
    tail_merge_chars: int = Field(
        default=DEFAULT_TAIL_MERGE_CHARS,
        alias="INGESTION_TAIL_MERGE_CHARS",
    )
    max_child_hard_limit: int = Field(
        default=DEFAULT_MAX_CHILD_HARD_LIMIT,
        alias="INGESTION_MAX_CHILD_HARD_LIMIT",
    )
    vector_backend: str = Field(
        default=VECTOR_BACKEND_PGVECTOR,
        alias="INGESTION_VECTOR_BACKEND",
    )
    index_namespace: str = Field(
        default=DEFAULT_INDEX_NAMESPACE,
        alias="INGESTION_INDEX_NAMESPACE",
    )
    prod_namespace: str = Field(
        default=DEFAULT_INDEX_NAMESPACE,
        alias="INGESTION_PROD_NAMESPACE",
    )
    project_pack: str = Field(default="", alias="PROJECT_PACK")
    project_context: ProjectContext | None = Field(default=None, exclude=True)
    vector_dim: int = Field(
        default=VECTOR_DIM_BGE_M3,
        alias="INGESTION_VECTOR_DIM",
        ge=1,
    )
    embedding_model: str = Field(
        default=DEFAULT_EMBEDDING_MODEL,
        alias="INGESTION_EMBEDDING_MODEL",
    )
    chroma_dir: Path | None = Field(
        default=None,
        alias="INGESTION_CHROMA_DIR",
    )
    chroma_collection_name: str = Field(
        default=DEFAULT_COLLECTION_NAME,
        alias="INGESTION_CHROMA_COLLECTION",
    )
    chroma_batch_size: int = Field(
        default=DEFAULT_CHROMA_BATCH_SIZE,
        alias="INGESTION_CHROMA_BATCH_SIZE",
        ge=1,
    )

    watch_enabled: bool = Field(
        default=INGESTION_WATCH_ENABLED,
        alias="INGESTION_WATCH_ENABLED",
    )
    poll_interval_sec: int = Field(
        default=INGESTION_POLL_INTERVAL_SEC,
        alias="INGESTION_POLL_INTERVAL_SEC",
        ge=1,
    )
    queue_poll_sec: int = Field(
        default=INGESTION_QUEUE_POLL_SEC,
        alias="INGESTION_QUEUE_POLL_SEC",
        ge=1,
    )
    file_quiet_sec: int = Field(
        default=INGESTION_FILE_QUIET_SEC,
        alias="INGESTION_FILE_QUIET_SEC",
        ge=0,
    )
    advisory_lock_id: int = Field(
        default=INGESTION_ADVISORY_LOCK_ID,
        alias="INGESTION_ADVISORY_LOCK_ID",
    )
    retrieval_mcp_url: str = Field(
        default=RETRIEVAL_MCP_URL,
        alias="RETRIEVAL_MCP_URL",
    )
    admin_token: str = Field(
        default="",
        alias="RETRIEVAL_MCP_ADMIN_TOKEN",
    )
    embed_remote_enabled: bool = Field(
        default=INGESTION_EMBED_REMOTE_ENABLED,
        alias="INGESTION_EMBED_REMOTE_ENABLED",
    )
    auto_approve_low_risk: bool = Field(
        default=AUTO_APPROVE_LOW_RISK,
        alias="AUTO_APPROVE_LOW_RISK",
    )
    per_doc_isolate: bool = Field(
        default=True,
        alias="INGESTION_PER_DOC_ISOLATE",
    )

    vision_provider: str = Field(default="", alias="INGESTION_VISION_PROVIDER")
    vision_model: str = Field(default="", alias="INGESTION_VISION_MODEL")
    vision_api_key: str = Field(default="", alias="INGESTION_VISION_API_KEY")
    vision_base_url: str = Field(default="", alias="INGESTION_VISION_BASE_URL")

    @model_validator(mode="after")
    def _apply_project_pack(self) -> IngestionSettings:
        ctx = self.project_context
        if ctx is None and self.project_pack.strip():
            ctx = load_required_project_context(self.project_pack, base_dir=BASE_DIR)
            self.project_context = ctx
        if ctx is None:
            return self
        overrides: dict[str, object] = {
            "source_dir": ctx.resolve_doc_source_dir(),
            "embedding_model": ctx.retrieval.embedding_model,
            "vector_dim": ctx.retrieval.embedding_dim,
            "prod_namespace": ctx.retrieval.prod_namespace,
            "index_namespace": ctx.retrieval.prod_namespace,
            "advisory_lock_id": ctx.advisory_lock_id,
        }
        for fname, val in overrides.items():
            if fname not in self.model_fields_set:
                setattr(self, fname, val)
        return self


def load_project_dotenv(dotenv_path: Path | None = None) -> bool:
    """将项目 .env 注入进程环境变量（override=False）。"""
    target = dotenv_path or (BASE_DIR / ".env")
    if not target.exists():
        return False
    return bool(load_dotenv(dotenv_path=target, override=False, encoding="utf-8"))
