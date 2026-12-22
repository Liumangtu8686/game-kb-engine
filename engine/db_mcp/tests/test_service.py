"""DBReadOnlyService 单元测试（元数据检索、结构化表查询与 SQL 守卫联动）。"""
from __future__ import annotations

import pytest

from engine.db_mcp.config import DBMCPSettings
from engine.db_mcp.exceptions import (
    BlockedSchemaError,
    InvalidIdentifierError,
    SchemaNotConfiguredError,
    SQLGuardViolationError,
    TableNotFoundError,
)
from engine.db_mcp.service import DBReadOnlyService
from engine.db_mcp.sql_guard import SQLReadOnlyGuard
from engine.db_mcp.tests.conftest import MockMySQLAdapter


@pytest.fixture
def service(mock_adapter: MockMySQLAdapter, test_settings: DBMCPSettings) -> DBReadOnlyService:
    guard = SQLReadOnlyGuard(
        max_rows=test_settings.max_rows,
        blocked_schemas=test_settings.blocked_schemas,
        allowed_databases=test_settings.allowed_databases,
        default_database=test_settings.mysql_database,
    )
    return DBReadOnlyService(adapter=mock_adapter, sql_guard=guard, settings=test_settings)


@pytest.mark.asyncio
async def test_list_tables_and_blocked_schema(service: DBReadOnlyService) -> None:
    res = await service.list_tables(keyword="player_items")
    assert res.schema_name == "game_db"
    assert res.total == 1
    assert res.tables[0].table_name == "player_items"
    assert res.tables[0].table_comment == "玩家背包道具表"

    with pytest.raises(BlockedSchemaError):
        await service.list_tables(schema="mysql")


@pytest.mark.asyncio
async def test_describe_table_and_errors(
    service: DBReadOnlyService,
    mock_adapter: MockMySQLAdapter,
) -> None:
    desc = await service.describe_table("player_items")
    assert desc.schema_name == "game_db"
    assert desc.primary_keys == ["id"]
    assert len(desc.columns) == 3
    assert desc.columns[2].nullable is True

    with pytest.raises(TableNotFoundError):
        await service.describe_table("non_existent_table")

    no_db_settings = DBMCPSettings(mysql_database="", max_rows=5)
    no_db_service = DBReadOnlyService(
        adapter=mock_adapter,
        sql_guard=SQLReadOnlyGuard(max_rows=5),
        settings=no_db_settings,
    )
    with pytest.raises(SchemaNotConfiguredError):
        await no_db_service.describe_table("player_items")


@pytest.mark.asyncio
async def test_search_schema(service: DBReadOnlyService) -> None:
    res = await service.search_schema(keyword="道具")
    assert res.total >= 2
    assert any(h.match_type == "table" and h.table_name == "item_configs" for h in res.hits)
    assert any(h.match_type == "column" and h.column_name == "item_name" for h in res.hits)

    empty_res = await service.search_schema(keyword="   ")
    assert empty_res.total == 0
    assert empty_res.hits == []


@pytest.mark.asyncio
async def test_query_table_parameterized_filters_and_projection(
    service: DBReadOnlyService,
    mock_adapter: MockMySQLAdapter,
) -> None:
    res = await service.query_table(
        table_name="player_items",
        filters={"player_id": 1001, "item_name": None},
        columns=["id", "item_name"],
        limit=100,
    )
    assert res.applied_limit == 5
    assert res.primary_keys == ["id"]
    assert res.row_count == 1

    sql, params, max_rows = mock_adapter.readonly_calls[-1]
    assert "SELECT `id`, `item_name` FROM `game_db`.`player_items`" in sql
    assert "`player_id` = %s AND `item_name` IS NULL" in sql
    assert params == (1001, 6)
    assert max_rows == 5

    with pytest.raises(InvalidIdentifierError):
        await service.query_table("player_items", columns=["unknown_col"])

    with pytest.raises(InvalidIdentifierError):
        await service.query_table("player_items", filters={"bad_col": 1})

    with pytest.raises(InvalidIdentifierError):
        await service.query_table("player_items", filters={"player_id": ["nested"]})


@pytest.mark.asyncio
async def test_execute_readonly_sql_and_health(
    service: DBReadOnlyService,
    mock_adapter: MockMySQLAdapter,
) -> None:
    res = await service.execute_readonly_sql("SELECT id, item_name FROM player_items LIMIT 99")
    assert res.limit_capped is True
    assert res.applied_limit == 5
    assert "LIMIT 5" in res.guarded_sql.upper()
    assert len(mock_adapter.readonly_calls) == 1

    with pytest.raises(SQLGuardViolationError):
        await service.execute_readonly_sql("DELETE FROM player_items")
    assert len(mock_adapter.readonly_calls) == 1

    health_ok = await service.health_check()
    assert health_ok.status == "ok"
    assert health_ok.mysql_reachable is True

    mock_adapter.health_result = (False, "", "timeout")
    health_bad = await service.health_check()
    assert health_bad.status == "degraded"
    assert health_bad.mysql_reachable is False
