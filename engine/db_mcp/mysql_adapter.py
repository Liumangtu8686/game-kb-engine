"""PyMySQL 只读数据库适配器（asyncio.to_thread 异步封装 + 裁剪与字节预算）。"""
from __future__ import annotations

import asyncio
from datetime import date, datetime, time, timedelta
from decimal import Decimal
import json
import logging
import re
import time as time_mod
from typing import Any, Callable

import pymysql
from pymysql.cursors import DictCursor

from engine.db_mcp.config import (
    BYTES_UTF8,
    ELLIPSIS_SUFFIX,
    IDENTIFIER_PATTERN,
    MAX_IDENTIFIER_LENGTH,
    MS_PER_SECOND,
    DBMCPSettings,
)
from engine.db_mcp.exceptions import DBConnectionError, DBQueryExecutionError, InvalidIdentifierError
from engine.db_mcp.interfaces import BaseMySQLAdapter
from engine.db_mcp.schemas import RawQueryResult

logger = logging.getLogger(__name__)

_IDENTIFIER_RE = re.compile(IDENTIFIER_PATTERN)
_SET_SESSION_READ_ONLY_SQL = "SET SESSION TRANSACTION READ ONLY"
_SET_MAX_EXECUTION_TIME_SQL = "SET SESSION max_execution_time = %s"
_HEALTH_PROBE_SQL = "SELECT VERSION() AS version"
_JSON_SEPARATORS = (",", ":")
_ARRAY_OVERHEAD_BYTES = 2
_COMMA_BYTES = 1


def validate_identifier(value: str, kind: str = "identifier") -> str:
    """校验 MySQL 标识符仅包含字母、数字、下划线且长度合法。"""
    cleaned = (value or "").strip()
    if not cleaned or len(cleaned) > MAX_IDENTIFIER_LENGTH or not _IDENTIFIER_RE.match(cleaned):
        raise InvalidIdentifierError(kind, value)
    return cleaned


def quote_identifier(value: str, kind: str = "identifier") -> str:
    """对已通过白名单校验的标识符加反引号。"""
    safe_name = validate_identifier(value, kind=kind)
    return f"`{safe_name}`"


def _normalize_cell_value(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, timedelta):
        return str(value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value).decode(BYTES_UTF8, errors="replace")
    return str(value)


def _truncate_cell_text(text: str, max_chars: int) -> tuple[str, bool]:
    if len(text) <= max_chars:
        return text, False
    suffix_len = len(ELLIPSIS_SUFFIX)
    if max_chars <= suffix_len:
        return text[:max_chars], True
    return text[: max_chars - suffix_len] + ELLIPSIS_SUFFIX, True


def _serialize_row_bytes(row: dict[str, Any]) -> int:
    encoded = json.dumps(row, ensure_ascii=False, separators=_JSON_SEPARATORS, default=str)
    return len(encoded.encode(BYTES_UTF8))


class PyMySQLReadOnlyAdapter(BaseMySQLAdapter):
    """基于 PyMySQL 的只读 MySQL 执行适配器。"""

    def __init__(
        self,
        settings: DBMCPSettings,
        connection_factory: Callable[..., Any] | None = None,
    ) -> None:
        self._settings = settings
        self._connection_factory = connection_factory or pymysql.connect

    async def execute_readonly(
        self,
        sql: str,
        params: tuple[Any, ...] = (),
        max_rows: int | None = None,
    ) -> RawQueryResult:
        """在只读会话中执行查询并应用行数/单元格/字节预算裁剪。"""
        row_cap = max(1, max_rows if max_rows is not None else self._settings.max_rows)
        return await asyncio.to_thread(self._execute_readonly_sync, sql, params, row_cap)

    async def execute_metadata_query(
        self,
        sql: str,
        params: tuple[Any, ...] = (),
    ) -> list[dict[str, Any]]:
        """内部执行参数化 information_schema 元数据查询。"""
        return await asyncio.to_thread(self._execute_metadata_sync, sql, params)

    async def health_check(self) -> tuple[bool, str, str]:
        """探测 MySQL 只读连接与版本信息（绝不抛出未捕获异常）。"""
        return await asyncio.to_thread(self._health_check_sync)

    def close(self) -> None:
        """每次查询按短连接安全关闭，无常驻连接池需释放。"""

    def _open_connection(self) -> Any:
        connect_kwargs: dict[str, Any] = {
            "host": self._settings.mysql_host,
            "port": self._settings.mysql_port,
            "user": self._settings.mysql_user,
            "password": self._settings.mysql_password,
            "charset": self._settings.mysql_charset,
            "connect_timeout": self._settings.mysql_connect_timeout,
            "read_timeout": self._settings.mysql_read_timeout,
            "cursorclass": DictCursor,
            "autocommit": True,
        }
        if self._settings.mysql_database:
            connect_kwargs["database"] = validate_identifier(
                self._settings.mysql_database,
                kind="database",
            )
        try:
            return self._connection_factory(**connect_kwargs)
        except InvalidIdentifierError:
            raise
        except Exception as exc:
            raise DBConnectionError(f"连接 MySQL 失败: {exc}") from exc

    def _configure_readonly_session(self, cursor: Any) -> None:
        cursor.execute(_SET_SESSION_READ_ONLY_SQL)
        try:
            cursor.execute(
                _SET_MAX_EXECUTION_TIME_SQL,
                (self._settings.mysql_max_execution_time_ms,),
            )
        except pymysql.MySQLError as exc:
            logger.warning("SET SESSION max_execution_time 不受支持，已降级仅依赖 read_timeout: %s", exc)

    def _execute_readonly_sync(
        self,
        sql: str,
        params: tuple[Any, ...],
        row_cap: int,
    ) -> RawQueryResult:
        t0 = time_mod.perf_counter()
        conn = self._open_connection()
        try:
            with conn.cursor() as cursor:
                self._configure_readonly_session(cursor)
                cursor.execute(sql, params)
                columns = [str(col[0]) for col in (cursor.description or ())]
                fetched = list(cursor.fetchmany(row_cap + 1))
        except pymysql.MySQLError as exc:
            raise DBQueryExecutionError(f"MySQL 只读查询执行失败: {exc}") from exc
        finally:
            self._safe_close(conn)

        elapsed_ms = int(round((time_mod.perf_counter() - t0) * MS_PER_SECOND))
        return self._shape_result(columns, fetched, row_cap, elapsed_ms)

    def _execute_metadata_sync(self, sql: str, params: tuple[Any, ...]) -> list[dict[str, Any]]:
        conn = self._open_connection()
        try:
            with conn.cursor() as cursor:
                self._configure_readonly_session(cursor)
                cursor.execute(sql, params)
                rows = list(cursor.fetchall() or ())
        except pymysql.MySQLError as exc:
            raise DBQueryExecutionError(f"MySQL 元数据查询执行失败: {exc}") from exc
        finally:
            self._safe_close(conn)

        return [
            {str(k): _normalize_cell_value(v) for k, v in row.items()}
            for row in rows
        ]

    def _health_check_sync(self) -> tuple[bool, str, str]:
        conn = None
        try:
            conn = self._open_connection()
            with conn.cursor() as cursor:
                self._configure_readonly_session(cursor)
                cursor.execute(_HEALTH_PROBE_SQL)
                row = cursor.fetchone() or {}
            version = str(row.get("version") or "")
            return True, version, "ok"
        except Exception as exc:
            logger.warning("MySQL health_check 探测失败: %s", exc)
            return False, "", str(exc)
        finally:
            if conn is not None:
                self._safe_close(conn)

    def _shape_result(
        self,
        columns: list[str],
        fetched: list[dict[str, Any]],
        row_cap: int,
        elapsed_ms: int,
    ) -> RawQueryResult:
        truncated_rows = len(fetched) > row_cap
        candidate_rows = fetched[:row_cap]
        shaped_rows: list[dict[str, Any]] = []
        truncated_cells = 0
        truncated_by_bytes = False
        used_bytes = _ARRAY_OVERHEAD_BYTES

        for raw_row in candidate_rows:
            clean_row, cell_cuts = self._truncate_row(raw_row)
            row_bytes = _serialize_row_bytes(clean_row)
            sep_bytes = _COMMA_BYTES if shaped_rows else 0
            if used_bytes + sep_bytes + row_bytes > self._settings.max_result_bytes:
                truncated_by_bytes = True
                break
            shaped_rows.append(clean_row)
            truncated_cells += cell_cuts
            used_bytes += sep_bytes + row_bytes

        return RawQueryResult(
            columns=columns,
            rows=shaped_rows,
            row_count=len(shaped_rows),
            truncated_rows=truncated_rows,
            truncated_cells=truncated_cells,
            truncated_by_bytes=truncated_by_bytes,
            result_bytes=used_bytes,
            elapsed_ms=elapsed_ms,
        )

    def _truncate_row(self, raw_row: dict[str, Any]) -> tuple[dict[str, Any], int]:
        clean_row: dict[str, Any] = {}
        cell_cuts = 0
        for key, val in raw_row.items():
            norm_val = _normalize_cell_value(val)
            if isinstance(norm_val, str):
                norm_val, was_cut = _truncate_cell_text(norm_val, self._settings.max_cell_chars)
                if was_cut:
                    cell_cuts += 1
            clean_row[str(key)] = norm_val
        return clean_row, cell_cuts

    def _safe_close(self, conn: Any) -> None:
        try:
            conn.close()
        except Exception as exc:
            logger.warning("关闭 MySQL 连接时出现异常: %s", exc)
