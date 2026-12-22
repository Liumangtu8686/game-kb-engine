"""db_mcp Pydantic v2 强类型数据契约。"""
from __future__ import annotations

from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field


class SQLStatementKind(str, Enum):
    """SQL 只读守卫允许的顶层语句类别。"""

    SELECT = "select"
    SHOW = "show"
    DESCRIBE = "describe"
    EXPLAIN = "explain"


class GuardedSQL(BaseModel):
    """SQLReadOnlyGuard 校验与改写后的结构化结果。"""

    original_sql: str
    guarded_sql: str
    statement_kind: SQLStatementKind
    applied_limit: int | None = None
    limit_capped: bool = False
    referenced_schemas: list[str] = Field(default_factory=list)


class RawQueryResult(BaseModel):
    """MySQL 适配器底层执行结果（含裁剪与字节预算标记）。"""

    columns: list[str] = Field(default_factory=list)
    rows: list[dict[str, Any]] = Field(default_factory=list)
    row_count: int = 0
    truncated_rows: bool = False
    truncated_cells: int = 0
    truncated_by_bytes: bool = False
    result_bytes: int = 0
    elapsed_ms: int = 0


class TableSummary(BaseModel):
    """表清单条目。"""

    schema_name: str
    table_name: str
    table_comment: str = ""
    approx_rows: int = 0


class ListTablesResponse(BaseModel):
    """db.list_tables 结构化响应。"""

    schema_name: str = ""
    keyword: str = ""
    total: int
    tables: list[TableSummary] = Field(default_factory=list)


class ColumnDetail(BaseModel):
    """单列元数据详情。"""

    name: str
    data_type: str
    nullable: bool
    key: str = ""
    primary_key: bool = False
    default: str | None = None
    comment: str = ""


class DescribeTableResponse(BaseModel):
    """db.describe_table 结构化响应。"""

    schema_name: str
    table_name: str
    table_comment: str = ""
    primary_keys: list[str] = Field(default_factory=list)
    columns: list[ColumnDetail] = Field(default_factory=list)


class SchemaSearchHit(BaseModel):
    """表名/表注释/列名/列注释搜索命中条目。"""

    match_type: Literal["table", "column"]
    schema_name: str
    table_name: str
    table_comment: str = ""
    column_name: str = ""
    column_type: str = ""
    column_comment: str = ""


class SearchSchemaResponse(BaseModel):
    """db.search_schema 结构化响应。"""

    keyword: str
    schema_name: str = ""
    total: int
    hits: list[SchemaSearchHit] = Field(default_factory=list)


class QueryTableResponse(BaseModel):
    """db.query_table 结构化响应。"""

    schema_name: str
    table_name: str
    table_comment: str = ""
    primary_keys: list[str] = Field(default_factory=list)
    columns: list[str] = Field(default_factory=list)
    rows: list[dict[str, Any]] = Field(default_factory=list)
    row_count: int = 0
    applied_limit: int
    truncated_rows: bool = False
    truncated_cells: int = 0
    truncated_by_bytes: bool = False
    result_bytes: int = 0
    elapsed_ms: int = 0
    source_type: Literal["db"] = "db"
    read_only: bool = True
    dialect: str = "mysql"
    project_id: str = ""
    environment: str = ""
    data_version: str = ""


class ExecuteReadOnlySQLResponse(BaseModel):
    """db.execute_readonly_sql 结构化响应。"""

    sql: str
    guarded_sql: str
    statement_kind: SQLStatementKind
    columns: list[str] = Field(default_factory=list)
    rows: list[dict[str, Any]] = Field(default_factory=list)
    row_count: int = 0
    applied_limit: int | None = None
    limit_capped: bool = False
    truncated_rows: bool = False
    truncated_cells: int = 0
    truncated_by_bytes: bool = False
    result_bytes: int = 0
    elapsed_ms: int = 0
    source_type: Literal["db"] = "db"
    read_only: bool = True
    dialect: str = "mysql"
    project_id: str = ""
    environment: str = ""
    data_version: str = ""


class HealthResponse(BaseModel):
    """GET /health 响应。"""

    status: Literal["ok", "degraded"] = "ok"
    service: str = "db_mcp"
    service_role: Literal["db_readonly"] = "db_readonly"
    read_only: bool = True
    dialect: str = "mysql"
    project_id: str = ""
    pack_version: str = ""
    pack_hash: str = ""
    environment: str = ""
    data_version: str = ""
    schema_fingerprint: str = ""
    mysql_reachable: bool = False
    mysql_version: str = ""
    default_schema: str = ""
    detail: str = ""
    unavailable_reason: str = ""
