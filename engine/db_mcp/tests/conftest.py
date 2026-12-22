"""db_mcp 共享测试夹具与 Mock 组件（绝不连接或写入真实 MySQL 数据库）。"""
from __future__ import annotations

from typing import Any

import pytest

from engine.db_mcp.config import DBMCPSettings
from engine.db_mcp.interfaces import BaseMySQLAdapter
from engine.db_mcp.schemas import RawQueryResult


class FakeCursor:
    """模拟 PyMySQL DictCursor。"""

    def __init__(self, conn: "FakePyMySQLConnection") -> None:
        self._conn = conn
        self.description: tuple[tuple[str, ...], ...] | None = None
        self._rows: list[dict[str, Any]] = []

    def __enter__(self) -> "FakeCursor":
        return self

    def __exit__(self, *_args: Any) -> None:
        return None

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> int:
        self._conn.executed.append((sql, params))
        if self._conn.fail_max_exec and "max_execution_time" in sql:
            import pymysql

            raise pymysql.err.OperationalError(1193, "Unknown system variable 'max_execution_time'")
        if self._conn.query_error is not None and not sql.startswith("SET SESSION"):
            raise self._conn.query_error
        self.description = tuple((col,) for col in self._conn.columns)
        self._rows = list(self._conn.rows)
        return len(self._rows)

    def fetchmany(self, size: int) -> list[dict[str, Any]]:
        return self._rows[:size]

    def fetchall(self) -> list[dict[str, Any]]:
        return list(self._rows)

    def fetchone(self) -> dict[str, Any] | None:
        return self._rows[0] if self._rows else None


class FakePyMySQLConnection:
    """模拟 PyMySQL Connection。"""

    def __init__(
        self,
        columns: list[str] | None = None,
        rows: list[dict[str, Any]] | None = None,
        fail_max_exec: bool = False,
        query_error: Exception | None = None,
    ) -> None:
        self.columns = columns or []
        self.rows = rows or []
        self.fail_max_exec = fail_max_exec
        self.query_error = query_error
        self.executed: list[tuple[str, tuple[Any, ...]]] = []
        self.closed = False

    def cursor(self) -> FakeCursor:
        return FakeCursor(self)

    def close(self) -> None:
        self.closed = True


def _default_tables_meta() -> list[dict[str, Any]]:
    return [
        {
            "schema_name": "game_db",
            "table_name": "player_items",
            "table_comment": "玩家背包道具表",
            "approx_rows": 1200,
        },
        {
            "schema_name": "game_db",
            "table_name": "item_configs",
            "table_comment": "道具配置表",
            "approx_rows": 350,
        },
    ]


def _default_columns_meta() -> dict[str, list[dict[str, Any]]]:
    return {
        "player_items": [
            {
                "column_name": "id",
                "data_type": "bigint",
                "is_nullable": "NO",
                "column_key": "PRI",
                "column_default": None,
                "column_comment": "主键ID",
            },
            {
                "column_name": "player_id",
                "data_type": "bigint",
                "is_nullable": "NO",
                "column_key": "MUL",
                "column_default": None,
                "column_comment": "玩家ID",
            },
            {
                "column_name": "item_name",
                "data_type": "varchar(128)",
                "is_nullable": "YES",
                "column_key": "",
                "column_default": "",
                "column_comment": "道具名称",
            },
        ],
        "item_configs": [
            {
                "column_name": "item_id",
                "data_type": "int",
                "is_nullable": "NO",
                "column_key": "PRI",
                "column_default": None,
                "column_comment": "道具配置ID",
            },
            {
                "column_name": "rarity",
                "data_type": "varchar(32)",
                "is_nullable": "NO",
                "column_key": "",
                "column_default": "common",
                "column_comment": "稀有度",
            },
        ],
    }


class MockMySQLAdapter(BaseMySQLAdapter):
    """内存态 Mock MySQL 适配器，记录所有只读与元数据 SQL 调用。"""

    def __init__(self) -> None:
        self.metadata_calls: list[tuple[str, tuple[Any, ...]]] = []
        self.readonly_calls: list[tuple[str, tuple[Any, ...], int | None]] = []
        self.health_result: tuple[bool, str, str] = (True, "8.0.36", "ok")
        self.tables_meta = _default_tables_meta()
        self.columns_meta = _default_columns_meta()
        self.next_raw_result = RawQueryResult(
            columns=["id", "player_id", "item_name"],
            rows=[{"id": 1, "player_id": 1001, "item_name": "星辰碎片"}],
            row_count=1,
            truncated_rows=False,
            truncated_cells=0,
            truncated_by_bytes=False,
            result_bytes=48,
            elapsed_ms=2,
        )

    async def execute_readonly(
        self,
        sql: str,
        params: tuple[Any, ...] = (),
        max_rows: int | None = None,
    ) -> RawQueryResult:
        self.readonly_calls.append((sql, params, max_rows))
        return self.next_raw_result

    async def execute_metadata_query(
        self,
        sql: str,
        params: tuple[Any, ...] = (),
    ) -> list[dict[str, Any]]:
        self.metadata_calls.append((sql, params))
        if "FROM information_schema.TABLES" in sql and "TABLE_SCHEMA = %s AND TABLE_NAME = %s" in sql:
            schema, table = str(params[0]), str(params[1])
            for tbl in self.tables_meta:
                if tbl["schema_name"] == schema and tbl["table_name"] == table:
                    return [{"table_comment": tbl["table_comment"]}]
            return []

        if "FROM information_schema.COLUMNS" in sql and "TABLE_SCHEMA = %s AND TABLE_NAME = %s" in sql:
            table = str(params[1])
            return list(self.columns_meta.get(table, []))

        if "FROM information_schema.TABLES" in sql:
            return self._filter_tables(params)

        if "FROM information_schema.COLUMNS" in sql:
            return self._filter_columns(params)

        return []

    async def health_check(self) -> tuple[bool, str, str]:
        return self.health_result

    def close(self) -> None:
        return None

    def _filter_tables(self, params: tuple[Any, ...]) -> list[dict[str, Any]]:
        kw = _extract_like_term(params)
        results: list[dict[str, Any]] = []
        for tbl in self.tables_meta:
            if not kw or kw in tbl["table_name"].lower() or kw in tbl["table_comment"].lower():
                results.append(dict(tbl))
        return results

    def _filter_columns(self, params: tuple[Any, ...]) -> list[dict[str, Any]]:
        kw = _extract_like_term(params)
        results: list[dict[str, Any]] = []
        for table_name, cols in self.columns_meta.items():
            for col in cols:
                name_low = col["column_name"].lower()
                cmt_low = col["column_comment"].lower()
                if not kw or kw in name_low or kw in cmt_low:
                    results.append(
                        {
                            "schema_name": "game_db",
                            "table_name": table_name,
                            "column_name": col["column_name"],
                            "column_type": col["data_type"],
                            "column_comment": col["column_comment"],
                        }
                    )
        return results


def _extract_like_term(params: tuple[Any, ...]) -> str:
    for item in params:
        text = str(item)
        if text.startswith("%") and text.endswith("%"):
            return text.strip("%").replace("\\_", "_").replace("\\%", "%").lower()
    return ""


@pytest.fixture
def test_settings() -> DBMCPSettings:
    """构建无密钥测试配置。"""
    return DBMCPSettings(
        mysql_database="game_db",
        allowed_databases=("game_db",),
        max_rows=5,
        max_cell_chars=20,
        max_result_bytes=1024,
    )


@pytest.fixture
def mock_adapter() -> MockMySQLAdapter:
    return MockMySQLAdapter()
