"""Admin HTTP 接口鉴权/CRUD 与 Streamable HTTP MCP 端到端集成测试。"""
from __future__ import annotations

import os
from pathlib import Path
import socket
import threading
import time

from fastapi.testclient import TestClient
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
import pytest
import uvicorn

from engine.retrieval.retrieval_mcp.config import RetrievalMCPSettings
from engine.retrieval.retrieval_mcp.doc_service import DocService
from engine.retrieval.retrieval_mcp.golden_qa_store import LocalGoldenQAStore
from engine.retrieval.retrieval_mcp.parent_store import LocalParentStore
from engine.retrieval.retrieval_mcp.server import create_app
from engine.retrieval.retrieval_mcp.tests.conftest import FakeEmbedModel, FakeRetriever, make_sample_parents, write_parents_file


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _build_test_app(tmp_path: Path, tmp_parents_path: Path, admin_token: str = ""):
    settings = RetrievalMCPSettings().model_copy(
        update={
            "parents_path": tmp_parents_path,
            "golden_qa_path": tmp_path / "data_store" / "golden_qa.jsonl",
            "admin_token": admin_token,
        }
    )
    embed_model = FakeEmbedModel()
    retriever = FakeRetriever(embed_model=embed_model)
    parent_store = LocalParentStore(parents_path=tmp_parents_path, registry=retriever.registry)
    qa_store = LocalGoldenQAStore(
        golden_qa_path=settings.golden_qa_path,
        parent_store=parent_store,
        embed_model=embed_model,
    )
    doc_service = DocService(parent_store=parent_store, retriever=retriever, settings=settings)
    app = create_app(
        settings=settings,
        parent_store=parent_store,
        golden_qa_store=qa_store,
        doc_service=doc_service,
        retriever=retriever,
    )
    return app, settings


def test_admin_api_auth_and_lifecycle(tmp_path: Path, tmp_parents_path: Path) -> None:
    app, _ = _build_test_app(tmp_path, tmp_parents_path, admin_token="secret-xyz")
    with TestClient(app) as client:
        health_resp = client.get("/health")
        assert health_resp.status_code == 200
        assert health_resp.json()["doc_count"] == 2

        # 未携带 Token 或错误 Token 应被拒绝
        unauth = client.get("/admin/golden-qa")
        assert unauth.status_code == 401
        assert unauth.json()["error"] == "unauthorized_admin"

        wrong = client.get("/admin/golden-qa", headers={"X-Admin-Token": "wrong-token"})
        assert wrong.status_code == 401

        headers = {"X-Admin-Token": "secret-xyz"}
        created = client.post(
            "/admin/golden-qa",
            headers=headers,
            json={
                "question": "体力恢复间隔？",
                "verified_answer": "每6分钟恢复1点。",
                "bound_docs": [{"doc_id": "planet_dev.md", "doc_hash": "hash_a_v1"}],
            },
        )
        assert created.status_code == 201
        qa_id = created.json()["qa_id"]

        # 变更 parents.json 哈希后触发 reload -> stale_count == 1
        mtime = os.path.getmtime(tmp_parents_path)
        write_parents_file(
            tmp_parents_path,
            make_sample_parents(hash_a="hash_a_v2", hash_b="hash_b_v1"),
            bump_mtime=mtime + 5.0,
        )
        reloaded = client.post("/admin/reload", headers=headers)
        assert reloaded.status_code == 200
        assert reloaded.json()["golden_qa_stale"] == 1

        patched = client.patch(
            f"/admin/golden-qa/{qa_id}",
            headers=headers,
            json={"verified_answer": "更新后的标准口径", "refresh_doc_hashes": True},
        )
        assert patched.status_code == 200
        assert patched.json()["status"] == "active"
        assert patched.json()["bound_docs"][0]["doc_hash"] == "hash_a_v2"

        deleted = client.delete(f"/admin/golden-qa/{qa_id}", headers=headers)
        assert deleted.status_code == 200
        assert deleted.json()["deleted"] is True

        missing_del = client.delete(f"/admin/golden-qa/{qa_id}", headers=headers)
        assert missing_del.status_code == 404


async def _verify_mcp_session_calls(session: ClientSession) -> None:
    tools_resp = await session.list_tools()
    assert {t.name for t in tools_resp.tools} == {
        "doc.search_game_docs",
        "doc.search_golden_qa",
        "doc.list_game_docs",
        "doc.get_doc_outline",
        "doc.read_doc_section",
    }

    docs_res = await session.call_tool("doc.list_game_docs", {"keyword": "planet"})
    assert docs_res.is_error is False
    assert docs_res.structured_content["total"] == 1

    outline_res = await session.call_tool("doc.get_doc_outline", {"doc_id": "planet_dev.md"})
    assert outline_res.is_error is False
    assert len(outline_res.structured_content["nodes"]) == 4

    section_res = await session.call_tool(
        "doc.read_doc_section",
        {"doc_id": "planet_dev.md", "heading_path": "星球开发系统 > 体力"},
    )
    assert section_res.is_error is False
    assert "每6分钟恢复1点" in section_res.structured_content["text"]

    search_res = await session.call_tool("doc.search_game_docs", {"query": "体力恢复", "top_k": 3})
    assert search_res.is_error is False
    assert search_res.structured_content["top1_score"] == pytest.approx(0.88)

    golden_res = await session.call_tool(
        "doc.search_golden_qa",
        {"query": "自然体力上限是多少？", "top_k": 2, "min_score": 0.90},
    )
    assert golden_res.is_error is False
    assert len(golden_res.structured_content["hits"]) == 1

    err_res = await session.call_tool("doc.get_doc_outline", {"doc_id": "not_found.md"})
    assert err_res.is_error is True


@pytest.mark.asyncio
async def test_streamable_http_mcp_tools_end_to_end(
    tmp_path: Path,
    tmp_parents_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    app, _ = _build_test_app(tmp_path, tmp_parents_path)
    port = _find_free_port()

    with TestClient(app) as client:
        resp = client.post(
            "/admin/golden-qa",
            json={
                "question": "自然体力上限是多少？",
                "verified_answer": "自然恢复上限为100体力。",
                "bound_docs": [{"doc_id": "planet_dev.md", "doc_hash": "hash_a_v1"}],
            },
        )
        assert resp.status_code == 201

    app_live, _ = _build_test_app(tmp_path, tmp_parents_path)
    server = uvicorn.Server(uvicorn.Config(app_live, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.05)

    try:
        async with streamable_http_client(f"http://127.0.0.1:{port}/mcp") as streams:
            async with ClientSession(streams[0], streams[1]) as session:
                await session.initialize()
                await _verify_mcp_session_calls(session)
    finally:
        server.should_exit = True
        thread.join(timeout=3)


@pytest.mark.asyncio
async def test_mcp_tool_schemas_and_cli_args(tmp_path: Path, tmp_parents_path: Path) -> None:
    from engine.retrieval.retrieval_mcp.server import _parse_args, create_mcp_server

    args = _parse_args(["--transport", "stdio", "--host", "0.0.0.0", "--port", "9000"])
    assert args.transport == "stdio"
    assert args.host == "0.0.0.0"
    assert args.port == 9000

    app, settings = _build_test_app(tmp_path, tmp_parents_path)
    mcp = app.state.mcp_server
    tools = await mcp.list_tools()
    by_name = {t.name: t for t in tools}
    assert set(by_name) == {
        "doc.search_game_docs",
        "doc.search_golden_qa",
        "doc.list_game_docs",
        "doc.get_doc_outline",
        "doc.read_doc_section",
    }
    assert "query" in by_name["doc.search_game_docs"].input_schema["properties"]
    assert "min_score" in by_name["doc.search_golden_qa"].input_schema["properties"]
    assert "doc_id" in by_name["doc.read_doc_section"].input_schema["properties"]
    assert callable(create_mcp_server)
    assert settings.mcp_path == "/mcp"
