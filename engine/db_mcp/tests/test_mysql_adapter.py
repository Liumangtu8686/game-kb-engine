"""PyMySQLReadOnlyAdapter 单元测试（Mock PyMySQL 连接与会话校验）。"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
import pytest

from engine.db_mcp.config import DBMCPSettings
from engine.db_mcp.exceptions import DBConnectionError, DBQueryExecutionError, InvalidIdentifierError
from engine.db_mcp.mysql_adapter import PyMySQLReadOnlyAdapter, quote_identifier, validate_identifier
from engine.db_mcp.tests.conftest import FakePyMySQLConnection


def test_settings_have_no_hardcoded_password_default(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in (
        "MYSQL_PASSWORD",
        "DB_MCP_PORT",
        "DB_MCP_MAX_ROWS",
        "DB_MCP_MAX_CELL_CHARS",
        "DB_MCP_MAX_RESULT_BYTES",
    ):
        monkeypatch.delenv(key, raising=False)
    cfg = DBMCPSettings(_env_file=None)
    assert cfg.mysql_password == ""
    assert cfg.port == 8791
    assert cfg.max_rows == 50
    assert cfg.max_cell_chars == 500
    assert cfg.max_result_bytes == 65536


def test_identifier_validation() -> None:
    assert validate_identifier("player_items_01", kind="table") == "player_items_01"
    assert quote_identifier("item_id", kind="column") == "`item_id`"
    for bad in ["", "bad-name", "a; DROP TABLE b", "tbl space", "a" * 65]:
        with pytest.raises(InvalidIdentifierError):
            validate_identifier(bad, kind="table")


@pytest.mark.asyncio
async def test_adapter_sets_readonly_session_and_truncates_cells_and_rows(
    test_settings: DBMCPSettings,
) -> None:
    long_text = "A" * 35
    fake_conn = FakePyMySQLConnection(
        columns=["id", "price", "created_at", "payload", "note"],
        rows=[
            {
                "id": i,
                "price": Decimal("12.50"),
                "created_at": datetime(2026, 1, 1, 12, 0, 0),
                "payload": b"ok",
                "note": long_text,
            }
            for i in range(6)
        ],
    )
    adapter = PyMySQLReadOnlyAdapter(settings=test_settings, connection_factory=lambda **_kw: fake_conn)
    res = await adapter.execute_readonly("SELECT * FROM player_items WHERE id > %s", params=(0,))

    assert fake_conn.closed is True
    assert fake_conn.executed[0][0] == "SET SESSION TRANSACTION READ ONLY"
    assert fake_conn.executed[1][0] == "SET SESSION max_execution_time = %s"
    assert fake_conn.executed[1][1] == (test_settings.mysql_max_execution_time_ms,)
    assert fake_conn.executed[2][1] == (0,)

    assert res.row_count == 5
    assert res.truncated_rows is True
    assert res.truncated_cells == 5
    assert res.rows[0]["price"] == "12.50"
    assert res.rows[0]["payload"] == "ok"
    assert res.rows[0]["note"].endswith("...")
    assert len(res.rows[0]["note"]) == test_settings.max_cell_chars


@pytest.mark.asyncio
async def test_adapter_max_execution_time_fallback_and_byte_budget() -> None:
    cfg = DBMCPSettings(
        mysql_database="game_db",
        allowed_databases=("game_db",),
        max_rows=50,
        max_cell_chars=200,
        max_result_bytes=512,
    )
    fake_conn = FakePyMySQLConnection(
        columns=["id", "text"],
        rows=[{"id": i, "text": "X" * 120} for i in range(10)],
        fail_max_exec=True,
    )
    adapter = PyMySQLReadOnlyAdapter(settings=cfg, connection_factory=lambda **_kw: fake_conn)
    res = await adapter.execute_readonly("SELECT id, text FROM logs")

    assert res.truncated_by_bytes is True
    assert res.result_bytes <= cfg.max_result_bytes
    assert res.row_count < 10


@pytest.mark.asyncio
async def test_adapter_health_check_and_error_wrapping(test_settings: DBMCPSettings) -> None:
    ok_conn = FakePyMySQLConnection(columns=["version"], rows=[{"version": "8.0.36"}])
    adapter_ok = PyMySQLReadOnlyAdapter(settings=test_settings, connection_factory=lambda **_kw: ok_conn)
    reachable, version, detail = await adapter_ok.health_check()
    assert reachable is True
    assert version == "8.0.36"
    assert detail == "ok"

    def broken_connect(**_kw):
        raise RuntimeError("connection refused")

    adapter_down = PyMySQLReadOnlyAdapter(settings=test_settings, connection_factory=broken_connect)
    reachable_down, _, detail_down = await adapter_down.health_check()
    assert reachable_down is False
    assert "connection refused" in detail_down

    with pytest.raises(DBConnectionError):
        await adapter_down.execute_readonly("SELECT 1")

    import pymysql

    err_conn = FakePyMySQLConnection(query_error=pymysql.err.ProgrammingError(1146, "missing table"))
    adapter_err = PyMySQLReadOnlyAdapter(settings=test_settings, connection_factory=lambda **_kw: err_conn)
    with pytest.raises(DBQueryExecutionError):
        await adapter_err.execute_readonly("SELECT * FROM missing")
