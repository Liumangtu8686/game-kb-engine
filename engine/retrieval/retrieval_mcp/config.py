"""retrieval_mcp 配置与常量集中定义（零魔法数）。"""
from __future__ import annotations

from enum import Enum
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from engine.pack_loader import ProjectContext, load_required_project_context

BASE_DIR = Path(__file__).resolve().parents[3]
DEFAULT_PARENTS_PATH = BASE_DIR / "parents.json"
DEFAULT_DATA_STORE_DIR = BASE_DIR / "data_store"
DEFAULT_GOLDEN_QA_PATH = DEFAULT_DATA_STORE_DIR / "golden_qa.jsonl"
DEFAULT_RETRIEVAL_CONFIG_PATH = DEFAULT_DATA_STORE_DIR / "retrieval_config.json"

DEFAULT_MCP_HOST = "127.0.0.1"
DEFAULT_MCP_PORT = 8790
DEFAULT_MCP_PATH = "/mcp"
DEFAULT_SERVER_NAME = "doc-mcp"
ADMIN_TOKEN_HEADER = "X-Admin-Token"

DEFAULT_SEARCH_TOP_K = 5
MAX_SEARCH_TOP_K = 20
DEFAULT_GOLDEN_TOP_K = 2
MAX_GOLDEN_TOP_K = 10
DEFAULT_GOLDEN_MIN_SCORE = 0.85
DEFAULT_REFUSAL_TOP1_THRESHOLD = 0.30
DEFAULT_EMBEDDING_MODEL = "BAAI/bge-m3"
DOC_PARENT_SUFFIX = "#DOC"
SIMILARITY_DECIMALS = 4
MIN_VALID_NORM = 1e-12

DEFAULT_PG_POOL_MIN_SIZE = 1
DEFAULT_PG_POOL_MAX_SIZE = 8
DEFAULT_PG_CONNECT_TIMEOUT_SEC = 5

DEFAULT_INDEX_NAMESPACE = "prod"
EMBED_MAX_TEXTS_PER_BATCH = 64
UNLOADED_REVISION = -1
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1"})


class StorageBackend(str, Enum):
    """持久化存储后端枚举。"""

    LOCAL = "local"
    POSTGRES = "postgres"


class VectorBackend(str, Enum):
    """向量检索后端枚举。"""

    PGVECTOR = "pgvector"
    CHROMA = "chroma"


class RetrievalMCPSettings(BaseSettings):
    """retrieval_mcp 服务配置（支持环境变量与 .env 注入）。"""

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    project_pack: str = Field(default="", alias="PROJECT_PACK")
    project_context: ProjectContext | None = Field(default=None, exclude=True)

    host: str = Field(default=DEFAULT_MCP_HOST, alias="RETRIEVAL_MCP_HOST")
    port: int = Field(default=DEFAULT_MCP_PORT, alias="RETRIEVAL_MCP_PORT")
    mcp_path: str = DEFAULT_MCP_PATH
    server_name: str = DEFAULT_SERVER_NAME

    parents_path: Path = Field(default=DEFAULT_PARENTS_PATH, alias="PARENTS_PATH")
    golden_qa_path: Path = Field(default=DEFAULT_GOLDEN_QA_PATH, alias="GOLDEN_QA_PATH")
    retrieval_config_path: Path = Field(
        default=DEFAULT_RETRIEVAL_CONFIG_PATH,
        alias="RETRIEVAL_CONFIG_PATH",
    )
    admin_token: str = Field(default="", alias="RETRIEVAL_MCP_ADMIN_TOKEN")

    embedding_model: str = Field(default=DEFAULT_EMBEDDING_MODEL, alias="EMBEDDING_MODEL")
    default_top_k: int = DEFAULT_SEARCH_TOP_K
    default_golden_top_k: int = DEFAULT_GOLDEN_TOP_K
    golden_qa_min_score: float = Field(default=DEFAULT_GOLDEN_MIN_SCORE, alias="GOLDEN_QA_MIN_SCORE")
    refusal_top1_threshold: float = Field(
        default=DEFAULT_REFUSAL_TOP1_THRESHOLD,
        alias="REFUSAL_TOP1_THRESHOLD",
    )

    storage_backend: StorageBackend = Field(
        default=StorageBackend.LOCAL,
        alias="STORAGE_BACKEND",
    )
    vector_backend: VectorBackend | None = Field(
        default=None,
        alias="VECTOR_BACKEND",
    )
    index_namespace: str = Field(
        default=DEFAULT_INDEX_NAMESPACE,
        alias="INDEX_NAMESPACE",
    )
    database_url: str = Field(default="", alias="DATABASE_URL")
    pg_pool_min_size: int = Field(default=DEFAULT_PG_POOL_MIN_SIZE, alias="PG_POOL_MIN_SIZE")
    pg_pool_max_size: int = Field(default=DEFAULT_PG_POOL_MAX_SIZE, alias="PG_POOL_MAX_SIZE")
    pg_connect_timeout_sec: int = Field(
        default=DEFAULT_PG_CONNECT_TIMEOUT_SEC,
        alias="PG_CONNECT_TIMEOUT_SEC",
    )

    @field_validator("vector_backend", mode="before")
    @classmethod
    def _empty_vector_backend_to_none(cls, value: Any) -> Any:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @model_validator(mode="after")
    def _resolve_vector_backend(self) -> RetrievalMCPSettings:
        ctx = self.project_context
        if ctx is None and self.project_pack.strip():
            ctx = load_required_project_context(self.project_pack, base_dir=BASE_DIR)
            self.project_context = ctx
        if ctx is not None:
            rp = ctx.runtime_paths
            overrides: dict[str, Any] = {
                "parents_path": rp.parents_path,
                "golden_qa_path": rp.golden_qa_path,
                "retrieval_config_path": rp.retrieval_config_path,
                "embedding_model": ctx.retrieval.embedding_model,
                "default_top_k": ctx.retrieval.top_k,
                "golden_qa_min_score": ctx.retrieval.golden_qa_min_score,
                "refusal_top1_threshold": ctx.retrieval.refusal_top1_threshold,
                "index_namespace": ctx.retrieval.prod_namespace,
            }
            for fname, val in overrides.items():
                if fname not in self.model_fields_set:
                    setattr(self, fname, val)
        if self.vector_backend is None:
            self.vector_backend = (
                VectorBackend.PGVECTOR
                if self.storage_backend == StorageBackend.POSTGRES
                else VectorBackend.CHROMA
            )
        if not self.index_namespace.strip():
            self.index_namespace = DEFAULT_INDEX_NAMESPACE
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


def load_project_dotenv(dotenv_path: Path | None = None) -> bool:
    """将项目 .env 注入进程环境变量（override=False，保留显式环境变量优先级）。"""
    target = dotenv_path or (BASE_DIR / ".env")
    if not target.exists():
        return False
    return bool(load_dotenv(dotenv_path=target, override=False, encoding="utf-8"))
