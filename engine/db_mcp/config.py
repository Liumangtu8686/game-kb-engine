"""db_mcp 配置与常量集中定义（零魔法数）。"""
from __future__ import annotations

from pathlib import Path
import re
from typing import Any, Annotated

from dotenv import load_dotenv
from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from engine.pack_loader import ProjectContext, load_required_project_context

BASE_DIR = Path(__file__).resolve().parents[2]

DEFAULT_MCP_HOST = "127.0.0.1"
DEFAULT_MCP_PORT = 8791
DEFAULT_MCP_PATH = "/mcp"
DEFAULT_SERVER_NAME = "db-mcp"
SERVICE_NAME = "db_mcp"

DEFAULT_MYSQL_HOST = "127.0.0.1"
DEFAULT_MYSQL_PORT = 3307
DEFAULT_MYSQL_USER = "root"
DEFAULT_MYSQL_PASSWORD = ""
DEFAULT_MYSQL_DATABASE = ""
DEFAULT_MYSQL_CHARSET = "utf8mb4"
DEFAULT_ALLOWED_DATABASES: tuple[str, ...] = ()

DEFAULT_MYSQL_CONNECT_TIMEOUT = 5
DEFAULT_MYSQL_READ_TIMEOUT = 5
DEFAULT_MYSQL_MAX_EXECUTION_TIME_MS = 5000

DEFAULT_MAX_ROWS = 50
DEFAULT_MAX_CELL_CHARS = 500
DEFAULT_MAX_RESULT_BYTES = 65536
DEFAULT_METADATA_LIMIT = 50
MAX_METADATA_LIMIT = 200

DEFAULT_BLOCKED_SCHEMAS: tuple[str, ...] = (
    "mysql",
    "sys",
    "performance_schema",
    "information_schema",
)

IDENTIFIER_PATTERN = r"^[A-Za-z0-9_]+$"
MAX_IDENTIFIER_LENGTH = 64
ELLIPSIS_SUFFIX = "..."
MS_PER_SECOND = 1000.0
BYTES_UTF8 = "utf-8"

HEALTH_STATUS_OK = "ok"
HEALTH_STATUS_DEGRADED = "degraded"
PRIMARY_KEY_MARKER = "PRI"
NULLABLE_YES = "YES"


class DBMCPSettings(BaseSettings):
    """db_mcp 服务配置（从 .env 与环境变量读取，严禁硬编码密钥）。"""

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding=BYTES_UTF8,
        extra="ignore",
        populate_by_name=True,
    )

    host: str = Field(default=DEFAULT_MCP_HOST, alias="DB_MCP_HOST")
    port: int = Field(default=DEFAULT_MCP_PORT, alias="DB_MCP_PORT")
    mcp_path: str = DEFAULT_MCP_PATH
    server_name: str = DEFAULT_SERVER_NAME

    mysql_host: str = Field(default=DEFAULT_MYSQL_HOST, alias="MYSQL_HOST")
    mysql_port: int = Field(default=DEFAULT_MYSQL_PORT, alias="MYSQL_PORT", ge=1, le=65535)
    mysql_user: str = Field(default=DEFAULT_MYSQL_USER, alias="MYSQL_USER")
    mysql_password: str = Field(default=DEFAULT_MYSQL_PASSWORD, alias="MYSQL_PASSWORD")
    mysql_database: str = Field(default=DEFAULT_MYSQL_DATABASE, alias="MYSQL_DATABASE")
    mysql_charset: str = DEFAULT_MYSQL_CHARSET
    allowed_databases: Annotated[tuple[str, ...], NoDecode] = Field(
        default=DEFAULT_ALLOWED_DATABASES,
        alias="ALLOWED_DATABASES",
    )

    mysql_connect_timeout: int = Field(
        default=DEFAULT_MYSQL_CONNECT_TIMEOUT,
        alias="MYSQL_CONNECT_TIMEOUT",
        ge=1,
    )
    mysql_read_timeout: int = Field(
        default=DEFAULT_MYSQL_READ_TIMEOUT,
        alias="MYSQL_READ_TIMEOUT",
        ge=1,
    )
    mysql_max_execution_time_ms: int = Field(
        default=DEFAULT_MYSQL_MAX_EXECUTION_TIME_MS,
        alias="MYSQL_MAX_EXECUTION_TIME_MS",
        ge=100,
    )

    max_rows: int = Field(default=DEFAULT_MAX_ROWS, alias="DB_MCP_MAX_ROWS", ge=1)
    max_cell_chars: int = Field(default=DEFAULT_MAX_CELL_CHARS, alias="DB_MCP_MAX_CELL_CHARS", ge=10)
    max_result_bytes: int = Field(
        default=DEFAULT_MAX_RESULT_BYTES,
        alias="DB_MCP_MAX_RESULT_BYTES",
        ge=512,
    )
    blocked_schemas: tuple[str, ...] = Field(
        default=DEFAULT_BLOCKED_SCHEMAS,
        alias="DB_MCP_BLOCKED_SCHEMAS",
    )
    project_pack: str = Field(default="", alias="PROJECT_PACK")
    project_context: ProjectContext | None = Field(default=None, exclude=True)

    @model_validator(mode="after")
    def _load_project_pack(self) -> DBMCPSettings:
        if self.project_context is None and self.project_pack.strip():
            self.project_context = load_required_project_context(self.project_pack, base_dir=BASE_DIR)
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

    @property
    def data_version(self) -> str:
        return self.project_context.manifest.data_version if self.project_context else ""

    @field_validator("allowed_databases", mode="before")
    @classmethod
    def _parse_allowed_databases(cls, value: Any) -> tuple[str, ...]:
        """兼容环境变量中的逗号分隔值与 Pydantic 原生列表值。"""
        if value is None or value == "":
            return ()
        if isinstance(value, str):
            value = value.strip()
            if not value:
                return ()
            return tuple(item.strip() for item in value.split(",") if item.strip())
        return tuple(str(item).strip() for item in value if str(item).strip())

    def validate_database_scope(self) -> None:
        """校验 db_mcp 的硬数据库边界，供服务启动时调用。"""
        primary = self.mysql_database.strip().lower()
        allowed = tuple(dict.fromkeys(item.strip().lower() for item in self.allowed_databases if item.strip()))
        blocked = {item.strip().lower() for item in self.blocked_schemas if item.strip()}
        if not primary:
            raise ValueError("MYSQL_DATABASE must be configured for db_mcp hard isolation")
        if not allowed:
            raise ValueError("ALLOWED_DATABASES must contain at least one database")
        for database in allowed:
            if not re.fullmatch(IDENTIFIER_PATTERN, database):
                raise ValueError(f"ALLOWED_DATABASES contains invalid database identifier: {database!r}")
            if database in blocked:
                raise ValueError(f"ALLOWED_DATABASES cannot include blocked schema: {database}")
        if primary not in allowed:
            raise ValueError("MYSQL_DATABASE must be included in ALLOWED_DATABASES")
        object.__setattr__(self, "allowed_databases", allowed)


def load_project_dotenv(dotenv_path: Path | None = None) -> bool:
    """将项目 .env 注入进程环境变量（保留显式环境变量优先级）。"""
    target = dotenv_path or (BASE_DIR / ".env")
    if not target.exists():
        return False
    return bool(load_dotenv(dotenv_path=target, override=False, encoding=BYTES_UTF8))
