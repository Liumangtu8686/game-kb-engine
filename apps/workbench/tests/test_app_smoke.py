"""llm_app 完整 FastAPI 应用冒烟测试（健康检查、静态托管、问答流与异常边界）。"""
from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
import httpx

from engine.config import LLMAppSettings, LLMProvider, StorageBackend
from engine.llm.base import BaseLLMClient
from engine.llm.factory import LLMClientFactory
from apps.workbench.main import _is_loopback_url, create_app
from engine.mcp_client.base import BaseMCPClient
from engine.mcp_client.registry import MCPRegistry
from engine.schemas import LLMMessage, LLMResponse, LLMStreamDelta, LLMUsage, MCPToolSpec, ProviderRuntimeConfig


class _SmokeMCPClient(BaseMCPClient):
    server_name = "doc_mcp"
    domain = "doc"

    async def connect(self) -> None:
        return None

    async def close(self) -> None:
        return None

    async def health_check(self) -> bool:
        return True

    async def list_tools(self) -> list[MCPToolSpec]:
        return [
            MCPToolSpec(server_name="doc_mcp", domain="doc", name="doc.search_game_docs"),
            MCPToolSpec(server_name="doc_mcp", domain="doc", name="doc.search_golden_qa"),
        ]

    async def call_tool(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if tool_name == "doc.search_game_docs":
            return {
                "query": arguments.get("query", ""),
                "expand_mode": "auto",
                "top1_score": 0.91,
                "chunks": [
                    {
                        "index": 1,
                        "doc_id": "a/SF_A04.md",
                        "doc_hash": "h1",
                        "parent_id": "p1",
                        "heading_path": "月卡 > 价格",
                        "score": 0.91,
                        "expanded_text": "基础月卡30元/30天，最多累计365天。",
                    }
                ],
            }
        return {"hits": []}


class _SmokeLLMClient(BaseLLMClient):
    provider = LLMProvider.DEEPSEEK

    async def generate(
        self,
        messages: list[LLMMessage],
        config: ProviderRuntimeConfig,
        tools: list[MCPToolSpec] | None = None,
    ) -> LLMResponse:
        return LLMResponse(text="基础月卡最多累计365天 [1]。")

    async def stream_generate(
        self,
        messages: list[LLMMessage],
        config: ProviderRuntimeConfig,
        tools: list[MCPToolSpec] | None = None,
    ) -> AsyncIterator[LLMStreamDelta]:
        yield LLMStreamDelta(reasoning_delta="核对文档中", ttft_ms=5)
        yield LLMStreamDelta(text_delta="基础月卡最多累计365天 [1]。", ttft_ms=5)
        yield LLMStreamDelta(
            usage=LLMUsage(prompt_tokens=10, completion_tokens=8, total_tokens=18),
            done=True,
            ttft_ms=5,
            total_ms=12,
        )


def test_app_health_static_and_chat_stream_smoke(tmp_path: Path) -> None:
    settings = LLMAppSettings(
        STORAGE_BACKEND=StorageBackend.LOCAL,
        DEEPSEEK_API_KEY="sk-smoke",
        eval_e2e_runs_dir=tmp_path / "runs",
        badcases_path=tmp_path / "badcases.jsonl",
    )
    registry = MCPRegistry(clients={"doc_mcp": _SmokeMCPClient()})
    factory = LLMClientFactory(
        settings=settings,
        clients={LLMProvider.DEEPSEEK: _SmokeLLMClient()},
    )
    mock_http = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _r: httpx.Response(200, json={"items": [], "total": 0}))
    )

    app = create_app(
        settings=settings,
        mcp_registry=registry,
        llm_factory=factory,
        http_client=mock_http,
    )
    with TestClient(app) as client:
        health_resp = client.get("/health")
        assert health_resp.status_code == 200
        health_json = health_resp.json()
        assert health_json["status"] == "ok"
        assert health_json["tool_count"] == 2

        index_resp = client.get("/")
        assert index_resp.status_code == 200
        assert "doc-rag-workbench" in index_resp.text

        css_resp = client.get("/css/app.css")
        assert css_resp.status_code == 200
        js_resp = client.get("/js/main.js")
        assert js_resp.status_code == 200

        cfg_resp = client.get("/api/config/providers")
        assert cfg_resp.status_code == 200
        assert len(cfg_resp.json()["providers"]) == 3

        stream_resp = client.post("/api/chat/stream", json={"question": "月卡最多累计几天？"})
        assert stream_resp.status_code == 200
        assert "event: trace_init" in stream_resp.text
        assert "event: text_delta" in stream_resp.text
        assert "event: done" in stream_resp.text

        missing_run = client.get("/api/eval/runs/not_exists")
        assert missing_run.status_code == 404
        assert missing_run.json()["code"] == "eval_run_error"


def test_loopback_admin_url_bypasses_system_proxy(tmp_path: Path) -> None:
    assert _is_loopback_url("http://127.0.0.1:8790") is True
    assert _is_loopback_url("http://localhost:8790") is True
    assert _is_loopback_url("https://api.example.com") is False

    settings = LLMAppSettings(
        RETRIEVAL_MCP_URL="http://127.0.0.1:8790",
        eval_e2e_runs_dir=tmp_path / "runs",
        badcases_path=tmp_path / "badcases.jsonl",
    )
    app = create_app(settings=settings)
    assert app.state.feedback_service._http._trust_env is False
