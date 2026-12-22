"""db_mcp FastAPI /health 与 Streamable HTTP MCP 端到端集成测试。"""
from __future__ import annotations

import socket
import threading
import time

from fastapi.testclient import TestClient
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
import pytest
import uvicorn

from engine.db_mcp.config import DBMCPSettings
from engine.db_mcp.server import _parse_args, create_app, create_mcp_server
from engine.db_mcp.tests.conftest import MockMySQLAdapter


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def test_health_endpoint_ok_and_degraded(
    test_settings: DBMCPSettings,
    mock_adapter: MockMySQLAdapter,
) -> None:
    app = create_app(settings=test_settings, adapter=mock_adapter)
    with TestClient(app) as client:
        resp_ok = client.get("/health")
        assert resp_ok.status_code == 200
        body_ok = resp_ok.json()
        assert body_ok["status"] == "ok"
        assert body_ok["service"] == "db_mcp"
        assert body_ok["mysql_reachable"] is True
        assert body_ok["mysql_version"] == "8.0.36"

        mock_adapter.health_result = (False, "", "dial failed")
        resp_deg = client.get("/health")
        assert resp_deg.status_code == 200
        assert resp_deg.json()["status"] == "degraded"
        assert resp_deg.json()["mysql_reachable"] is False


async def _verify_mcp_calls(session: ClientSession) -> None:
    tools_resp = await session.list_tools()
    assert {t.name for t in tools_resp.tools} == {
        "db.list_tables",
        "db.describe_table",
        "db.search_schema",
        "db.query_table",
        "db.execute_readonly_sql",
    }

    listed = await session.call_tool("db.list_tables", {"keyword": "player"})
    assert listed.is_error is False
    assert listed.structured_content["total"] == 1

    described = await session.call_tool("db.describe_table", {"table_name": "player_items"})
    assert described.is_error is False
    assert described.structured_content["primary_keys"] == ["id"]

    searched = await session.call_tool("db.search_schema", {"keyword": "道具"})
    assert searched.is_error is False
    assert searched.structured_content["total"] >= 2

    queried = await session.call_tool(
        "db.query_table",
        {"table_name": "player_items", "filters": {"player_id": 1001}, "limit": 2},
    )
    assert queried.is_error is False
    assert queried.structured_content["row_count"] == 1

    sql_res = await session.call_tool(
        "db.execute_readonly_sql",
        {"sql": "SELECT id, item_name FROM player_items"},
    )
    assert sql_res.is_error is False
    assert sql_res.structured_content["applied_limit"] == 5

    bad_sql_res = await session.call_tool(
        "db.execute_readonly_sql",
        {"sql": "DROP TABLE player_items"},
    )
    assert bad_sql_res.is_error is True


@pytest.mark.asyncio
async def test_streamable_http_mcp_tools_end_to_end(
    test_settings: DBMCPSettings,
    mock_adapter: MockMySQLAdapter,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    app = create_app(settings=test_settings, adapter=mock_adapter)
    port = _find_free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.05)

    try:
        async with streamable_http_client(f"http://127.0.0.1:{port}/mcp") as streams:
            async with ClientSession(streams[0], streams[1]) as session:
                await session.initialize()
                await _verify_mcp_calls(session)
    finally:
        server.should_exit = True
        thread.join(timeout=3)


@pytest.mark.asyncio
async def test_mcp_tool_schemas_and_cli_args(
    test_settings: DBMCPSettings,
    mock_adapter: MockMySQLAdapter,
) -> None:
    args = _parse_args(["--transport", "stdio", "--host", "0.0.0.0", "--port", "8791"])
    assert args.transport == "stdio"
    assert args.host == "0.0.0.0"
    assert args.port == 8791

    app = create_app(settings=test_settings, adapter=mock_adapter)
    mcp = app.state.mcp_server
    tools = await mcp.list_tools()
    by_name = {t.name: t for t in tools}
    assert "table_name" in by_name["db.describe_table"].input_schema["properties"]
    assert "keyword" in by_name["db.search_schema"].input_schema["properties"]
    assert "sql" in by_name["db.execute_readonly_sql"].input_schema["properties"]
    assert callable(create_mcp_server)
    assert test_settings.mcp_path == "/mcp"
    assert test_settings.server_name == "db-mcp"
