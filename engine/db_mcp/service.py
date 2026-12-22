"""db_mcp 只读数据库元数据与查询服务实现。"""
from __future__ import annotations

import logging
from typing import Any

from engine.db_mcp.config import (
    DEFAULT_METADATA_LIMIT,
    HEALTH_STATUS_DEGRADED,
    HEALTH_STATUS_OK,
    MAX_METADATA_LIMIT,
    NULLABLE_YES,
    PRIMARY_KEY_MARKER,
    SERVICE_NAME,
    DBMCPSettings,
)
from engine.db_mcp.exceptions import (
    BlockedSchemaError,
    DatabaseNotAllowedError,
    InvalidIdentifierError,
    SchemaNotConfiguredError,
    TableNotFoundError,
)
from engine.db_mcp.interfaces import BaseDBService, BaseMySQLAdapter, BaseSQLGuard
from engine.db_mcp.mysql_adapter import quote_identifier, validate_identifier
from engine.db_mcp.schemas import (
    ColumnDetail,
    DescribeTableResponse,
    ExecuteReadOnlySQLResponse,
    HealthResponse,
    ListTablesResponse,
    QueryTableResponse,
    SchemaSearchHit,
    SearchSchemaResponse,
    TableSummary,
)

logger = logging.getLogger(__name__)

_LIST_TABLES_BASE_SQL = """
SELECT
    TABLE_SCHEMA AS schema_name,
    TABLE_NAME AS table_name,
    COALESCE(TABLE_COMMENT, '') AS table_comment,
    COALESCE(TABLE_ROWS, 0) AS approx_rows
FROM information_schema.TABLES
WHERE TABLE_TYPE IN ('BASE TABLE', 'VIEW')
"""

_TABLE_EXISTS_SQL = """
SELECT COALESCE(TABLE_COMMENT, '') AS table_comment
FROM information_schema.TABLES
WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s
LIMIT 1
"""

_DESCRIBE_COLUMNS_SQL = """
SELECT
    COLUMN_NAME AS column_name,
    COLUMN_TYPE AS data_type,
    IS_NULLABLE AS is_nullable,
    COALESCE(COLUMN_KEY, '') AS column_key,
    COLUMN_DEFAULT AS column_default,
    COALESCE(COLUMN_COMMENT, '') AS column_comment
FROM information_schema.COLUMNS
WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s
ORDER BY ORDINAL_POSITION ASC
"""

_SEARCH_TABLES_BASE_SQL = """
SELECT
    TABLE_SCHEMA AS schema_name,
    TABLE_NAME AS table_name,
    COALESCE(TABLE_COMMENT, '') AS table_comment
FROM information_schema.TABLES
WHERE TABLE_TYPE IN ('BASE TABLE', 'VIEW')
  AND (TABLE_NAME LIKE %s ESCAPE '\\\\' OR TABLE_COMMENT LIKE %s ESCAPE '\\\\')
"""

_SEARCH_COLUMNS_BASE_SQL = """
SELECT
    TABLE_SCHEMA AS schema_name,
    TABLE_NAME AS table_name,
    COLUMN_NAME AS column_name,
    COLUMN_TYPE AS column_type,
    COALESCE(COLUMN_COMMENT, '') AS column_comment
FROM information_schema.COLUMNS
WHERE (COLUMN_NAME LIKE %s ESCAPE '\\\\' OR COLUMN_COMMENT LIKE %s ESCAPE '\\\\')
"""


def _escape_like(keyword: str) -> str:
    escaped = keyword.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


class DBReadOnlyService(BaseDBService):
    """基于 BaseMySQLAdapter 与 BaseSQLGuard 的只读数据库服务。"""

    def __init__(
        self,
        adapter: BaseMySQLAdapter,
        sql_guard: BaseSQLGuard,
        settings: DBMCPSettings,
    ) -> None:
        self._adapter = adapter
        self._sql_guard = sql_guard
        self._settings = settings
        self._blocked_schemas = frozenset(
            s.strip().lower() for s in settings.blocked_schemas if s.strip()
        )
        self._allowed_databases = frozenset(
            s.strip().lower() for s in settings.allowed_databases if s.strip()
        )

    async def list_tables(
        self,
        schema: str = "",
        keyword: str = "",
        limit: int | None = None,
    ) -> ListTablesResponse:
        """列出指定或全部业务 schema 下的表摘要。"""
        resolved_schema = self._resolve_schema(schema, required=False)
        effective_limit = self._clamp_metadata_limit(limit)
        clean_kw = (keyword or "").strip()

        clauses: list[str] = []
        params: list[Any] = []
        self._append_schema_filter(resolved_schema, clauses, params)
        if clean_kw:
            like_pat = _escape_like(clean_kw)
            clauses.append("(TABLE_NAME LIKE %s ESCAPE '\\\\' OR TABLE_COMMENT LIKE %s ESCAPE '\\\\')")
            params.extend([like_pat, like_pat])

        sql = _LIST_TABLES_BASE_SQL
        if clauses:
            sql += " AND " + " AND ".join(clauses)
        sql += " ORDER BY TABLE_SCHEMA ASC, TABLE_NAME ASC LIMIT %s"
        params.append(effective_limit)

        rows = await self._adapter.execute_metadata_query(sql, tuple(params))
        tables = [
            TableSummary(
                schema_name=str(r.get("schema_name") or ""),
                table_name=str(r.get("table_name") or ""),
                table_comment=str(r.get("table_comment") or ""),
                approx_rows=int(r.get("approx_rows") or 0),
            )
            for r in rows
        ]
        return ListTablesResponse(
            schema_name=resolved_schema,
            keyword=clean_kw,
            total=len(tables),
            tables=tables,
        )

    async def describe_table(self, table_name: str, schema: str = "") -> DescribeTableResponse:
        """获取表注释、列定义与主键信息。"""
        resolved_schema = self._resolve_schema(schema, required=True)
        safe_table = validate_identifier(table_name, kind="table")

        table_rows = await self._adapter.execute_metadata_query(
            _TABLE_EXISTS_SQL,
            (resolved_schema, safe_table),
        )
        if not table_rows:
            raise TableNotFoundError(resolved_schema, safe_table)
        table_comment = str(table_rows[0].get("table_comment") or "")

        col_rows = await self._adapter.execute_metadata_query(
            _DESCRIBE_COLUMNS_SQL,
            (resolved_schema, safe_table),
        )
        columns = [self._to_column_detail(row) for row in col_rows]
        primary_keys = [col.name for col in columns if col.primary_key]
        return DescribeTableResponse(
            schema_name=resolved_schema,
            table_name=safe_table,
            table_comment=table_comment,
            primary_keys=primary_keys,
            columns=columns,
        )

    async def search_schema(
        self,
        keyword: str,
        schema: str = "",
        limit: int | None = None,
    ) -> SearchSchemaResponse:
        """按关键词跨表名、表注释、列名、列注释检索元数据。"""
        clean_kw = (keyword or "").strip()
        resolved_schema = self._resolve_schema(schema, required=False)
        if not clean_kw:
            return SearchSchemaResponse(keyword="", schema_name=resolved_schema, total=0, hits=[])

        effective_limit = self._clamp_metadata_limit(limit)
        like_pat = _escape_like(clean_kw)

        table_hits = await self._search_table_hits(like_pat, resolved_schema, effective_limit)
        remaining = effective_limit - len(table_hits)
        col_hits = (
            await self._search_column_hits(like_pat, resolved_schema, remaining)
            if remaining > 0
            else []
        )
        hits = table_hits + col_hits
        return SearchSchemaResponse(
            keyword=clean_kw,
            schema_name=resolved_schema,
            total=len(hits),
            hits=hits,
        )

    async def query_table(
        self,
        table_name: str,
        filters: dict[str, Any] | None = None,
        columns: list[str] | None = None,
        limit: int | None = None,
        schema: str = "",
    ) -> QueryTableResponse:
        """参数化等值过滤与投影查询单表数据。"""
        meta = await self.describe_table(table_name=table_name, schema=schema)
        valid_cols = {col.name for col in meta.columns}
        selected_cols = self._resolve_selected_columns(columns, meta.columns, valid_cols)
        where_sql, params = self._build_where_clause(filters, valid_cols)
        applied_limit = self._clamp_row_limit(limit)

        proj_sql = ", ".join(quote_identifier(col, kind="column") for col in selected_cols)
        table_ref = f"{quote_identifier(meta.schema_name, kind='schema')}.{quote_identifier(meta.table_name, kind='table')}"
        sql = f"SELECT {proj_sql} FROM {table_ref}{where_sql} LIMIT %s"
        raw = await self._adapter.execute_readonly(
            sql,
            params=tuple(params) + (applied_limit + 1,),
            max_rows=applied_limit,
        )
        return QueryTableResponse(
            schema_name=meta.schema_name,
            table_name=meta.table_name,
            table_comment=meta.table_comment,
            primary_keys=meta.primary_keys,
            columns=raw.columns or selected_cols,
            rows=raw.rows,
            row_count=raw.row_count,
            applied_limit=applied_limit,
            truncated_rows=raw.truncated_rows,
            truncated_cells=raw.truncated_cells,
            truncated_by_bytes=raw.truncated_by_bytes,
            result_bytes=raw.result_bytes,
            elapsed_ms=raw.elapsed_ms,
            project_id=self._settings.project_id,
            environment=self._settings.environment,
            data_version=self._settings.data_version,
        )

    async def execute_readonly_sql(self, sql: str) -> ExecuteReadOnlySQLResponse:
        """先经 SQLReadOnlyGuard AST 校验改写，再通过只读适配器执行。"""
        guarded = self._sql_guard.validate_and_rewrite(sql)
        raw = await self._adapter.execute_readonly(
            guarded.guarded_sql,
            max_rows=self._settings.max_rows,
        )
        return ExecuteReadOnlySQLResponse(
            sql=guarded.original_sql,
            guarded_sql=guarded.guarded_sql,
            statement_kind=guarded.statement_kind,
            columns=raw.columns,
            rows=raw.rows,
            row_count=raw.row_count,
            applied_limit=guarded.applied_limit,
            limit_capped=guarded.limit_capped,
            truncated_rows=raw.truncated_rows,
            truncated_cells=raw.truncated_cells,
            truncated_by_bytes=raw.truncated_by_bytes,
            result_bytes=raw.result_bytes,
            elapsed_ms=raw.elapsed_ms,
            project_id=self._settings.project_id,
            environment=self._settings.environment,
            data_version=self._settings.data_version,
        )

    async def health_check(self) -> HealthResponse:
        """探测 MySQL 连通性并返回服务健康状态与标准 MCP 契约身份字段。"""
        reachable, version, detail = await self._adapter.health_check()
        schema_fp = (
            self._settings.project_context.schema_fingerprint
            if self._settings.project_context is not None
            else ""
        )
        return HealthResponse(
            status=HEALTH_STATUS_OK if reachable else HEALTH_STATUS_DEGRADED,
            service=SERVICE_NAME,
            project_id=self._settings.project_id,
            pack_version=self._settings.pack_version,
            pack_hash=self._settings.pack_hash,
            environment=self._settings.environment,
            data_version=self._settings.data_version,
            schema_fingerprint=schema_fp,
            mysql_reachable=reachable,
            mysql_version=version,
            default_schema=self._settings.mysql_database,
            detail=detail,
            unavailable_reason="" if reachable else (detail or "database_unreachable"),
        )

    def _resolve_schema(self, schema: str, required: bool) -> str:
        target = (schema or self._settings.mysql_database or "").strip()
        if not target:
            if required:
                raise SchemaNotConfiguredError()
            return ""
        safe_schema = validate_identifier(target, kind="schema")
        if safe_schema.lower() in self._blocked_schemas:
            raise BlockedSchemaError(safe_schema)
        if self._allowed_databases and safe_schema.lower() not in self._allowed_databases:
            raise DatabaseNotAllowedError(safe_schema)
        return safe_schema

    def _append_schema_filter(
        self,
        resolved_schema: str,
        clauses: list[str],
        params: list[Any],
    ) -> None:
        if resolved_schema:
            clauses.append("TABLE_SCHEMA = %s")
            params.append(resolved_schema)
            return
        primary = self._resolve_schema("", required=True)
        clauses.append("TABLE_SCHEMA = %s")
        params.append(primary)

    def _clamp_metadata_limit(self, limit: int | None) -> int:
        if limit is None:
            return DEFAULT_METADATA_LIMIT
        return max(1, min(int(limit), MAX_METADATA_LIMIT))

    def _clamp_row_limit(self, limit: int | None) -> int:
        if limit is None:
            return self._settings.max_rows
        return max(1, min(int(limit), self._settings.max_rows))

    def _to_column_detail(self, row: dict[str, Any]) -> ColumnDetail:
        col_key = str(row.get("column_key") or "")
        is_nullable = str(row.get("is_nullable") or "").upper()
        default_val = row.get("column_default")
        return ColumnDetail(
            name=str(row.get("column_name") or ""),
            data_type=str(row.get("data_type") or ""),
            nullable=(is_nullable == NULLABLE_YES),
            key=col_key,
            primary_key=(col_key == PRIMARY_KEY_MARKER),
            default=None if default_val is None else str(default_val),
            comment=str(row.get("column_comment") or ""),
        )

    async def _search_table_hits(
        self,
        like_pat: str,
        resolved_schema: str,
        limit: int,
    ) -> list[SchemaSearchHit]:
        clauses: list[str] = []
        params: list[Any] = [like_pat, like_pat]
        self._append_schema_filter(resolved_schema, clauses, params)
        sql = _SEARCH_TABLES_BASE_SQL
        if clauses:
            sql += " AND " + " AND ".join(clauses)
        sql += " ORDER BY TABLE_SCHEMA ASC, TABLE_NAME ASC LIMIT %s"
        params.append(limit)
        rows = await self._adapter.execute_metadata_query(sql, tuple(params))
        return [
            SchemaSearchHit(
                match_type="table",
                schema_name=str(r.get("schema_name") or ""),
                table_name=str(r.get("table_name") or ""),
                table_comment=str(r.get("table_comment") or ""),
            )
            for r in rows
        ]

    async def _search_column_hits(
        self,
        like_pat: str,
        resolved_schema: str,
        limit: int,
    ) -> list[SchemaSearchHit]:
        clauses: list[str] = []
        params: list[Any] = [like_pat, like_pat]
        self._append_schema_filter(resolved_schema, clauses, params)
        sql = _SEARCH_COLUMNS_BASE_SQL
        if clauses:
            sql += " AND " + " AND ".join(clauses)
        sql += " ORDER BY TABLE_SCHEMA ASC, TABLE_NAME ASC, ORDINAL_POSITION ASC LIMIT %s"
        params.append(limit)
        rows = await self._adapter.execute_metadata_query(sql, tuple(params))
        return [
            SchemaSearchHit(
                match_type="column",
                schema_name=str(r.get("schema_name") or ""),
                table_name=str(r.get("table_name") or ""),
                column_name=str(r.get("column_name") or ""),
                column_type=str(r.get("column_type") or ""),
                column_comment=str(r.get("column_comment") or ""),
            )
            for r in rows
        ]

    def _resolve_selected_columns(
        self,
        requested: list[str] | None,
        all_columns: list[ColumnDetail],
        valid_cols: set[str],
    ) -> list[str]:
        if not requested:
            return [col.name for col in all_columns]
        selected: list[str] = []
        for col_name in requested:
            safe_col = validate_identifier(col_name, kind="column")
            if safe_col not in valid_cols:
                raise InvalidIdentifierError("column", col_name)
            selected.append(safe_col)
        return selected

    def _build_where_clause(
        self,
        filters: dict[str, Any] | None,
        valid_cols: set[str],
    ) -> tuple[str, list[Any]]:
        if not filters:
            return "", []
        clauses: list[str] = []
        params: list[Any] = []
        for col_name, value in filters.items():
            safe_col = validate_identifier(col_name, kind="column")
            if safe_col not in valid_cols:
                raise InvalidIdentifierError("column", col_name)
            quoted = quote_identifier(safe_col, kind="column")
            if value is None:
                clauses.append(f"{quoted} IS NULL")
                continue
            if not isinstance(value, (str, int, float, bool)):
                raise InvalidIdentifierError("filter_value", type(value).__name__)
            clauses.append(f"{quoted} = %s")
            params.append(value)
        return " WHERE " + " AND ".join(clauses), params
