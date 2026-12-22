"""多源意图路由、db_mcp 主动调用、熔断容灾降级与本地精排并发配置单元测试。"""
from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import pytest

from engine.config import (
    ChatMode,
    CircuitState,
    LLMAppSettings,
    LLMProvider,
    QueryIntent,
    RefusalStage,
)
from engine.exceptions import MCPConnectionError, MCPToolExecutionError
from engine.mcp_client.base import BaseMCPClient
from engine.mcp_client.circuit_breaker import MCPCircuitBreaker
from engine.mcp_client.registry import MCPRegistry
from engine.orchestration.citations import detect_generation_refusal
from engine.orchestration.engine import ChatOrchestrator
from engine.orchestration.intent_router import HybridIntentRouter
from engine.schemas import (
    ChatRequest,
    LLMMessage,
    LLMResponse,
    LLMStreamDelta,
    LLMToolCall,
    LLMUsage,
    MCPToolSpec,
    ProviderRuntimeConfig,
)


class FakeMCPClient(BaseMCPClient):
    """可编程 Mock MCP 客户端，支持模拟正常响应、业务错误与连接故障。"""

    def __init__(
        self,
        server_name: str,
        domain: str,
        tools: list[MCPToolSpec],
        handlers: dict[str, Any] | None = None,
    ) -> None:
        self.server_name = server_name
        self.domain = domain
        self._tools = tools
        self._handlers = handlers or {}
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def connect(self) -> None:
        return None

    async def close(self) -> None:
        return None

    async def health_check(self) -> bool:
        return True

    async def list_tools(self) -> list[MCPToolSpec]:
        return list(self._tools)

    async def call_tool(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((tool_name, dict(arguments)))
        handler = self._handlers.get(tool_name)
        if callable(handler):
            return handler(arguments)
        if isinstance(handler, Exception):
            raise handler
        return handler or {}


class FakeLLMClient:
    """可编程 Mock LLM 客户端，按队列返回工具调用或流式文本。"""

    def __init__(
        self,
        generate_responses: list[LLMResponse] | None = None,
        stream_text: str = "测试回答 [DB1]",
    ) -> None:
        self._queue = list(generate_responses or [])
        self._stream_text = stream_text
        self.stream_prompts: list[str] = []

    async def generate(
        self,
        messages: list[LLMMessage],
        config: ProviderRuntimeConfig,
        tools: list[MCPToolSpec] | None = None,
    ) -> LLMResponse:
        if self._queue:
            return self._queue.pop(0)
        return LLMResponse(text="DB_READY", usage=LLMUsage(prompt_tokens=10, completion_tokens=5, total_tokens=15))

    async def stream_generate(
        self,
        messages: list[LLMMessage],
        config: ProviderRuntimeConfig,
        tools: list[MCPToolSpec] | None = None,
    ) -> AsyncIterator[LLMStreamDelta]:
        self.stream_prompts.append(messages[-1].content)
        yield LLMStreamDelta(
            text_delta=self._stream_text,
            ttft_ms=10,
            usage=LLMUsage(prompt_tokens=20, completion_tokens=10, total_tokens=30),
            done=True,
        )


class FakeLLMFactory:
    """Mock LLMClientFactory。"""

    def __init__(self, client: FakeLLMClient) -> None:
        self._client = client

    def resolve_config(self, cfg: ProviderRuntimeConfig) -> ProviderRuntimeConfig:
        return cfg

    def get_client(self, provider: LLMProvider) -> FakeLLMClient:
        return self._client


def _make_doc_tools() -> list[MCPToolSpec]:
    return [
        MCPToolSpec(server_name="doc_mcp", domain="doc", name="doc.search_game_docs"),
        MCPToolSpec(server_name="doc_mcp", domain="doc", name="doc.search_golden_qa"),
    ]


def _make_db_tools() -> list[MCPToolSpec]:
    return [
        MCPToolSpec(server_name="db_mcp", domain="db", name="db.list_tables"),
        MCPToolSpec(server_name="db_mcp", domain="db", name="db.describe_table"),
        MCPToolSpec(server_name="db_mcp", domain="db", name="db.query_table"),
        MCPToolSpec(server_name="db_mcp", domain="db", name="db.execute_readonly_sql"),
    ]


def test_circuit_breaker_state_transitions() -> None:
    now = [100.0]
    cb = MCPCircuitBreaker(
        server_name="db_mcp",
        failure_threshold=2,
        recovery_sec=30.0,
        clock=lambda: now[0],
    )
    assert cb.state == CircuitState.CLOSED
    assert cb.allow_request() is True

    cb.record_failure("conn refused 1")
    assert cb.state == CircuitState.CLOSED
    cb.record_failure("conn refused 2")
    assert cb.state == CircuitState.OPEN
    assert cb.allow_request() is False

    now[0] += 31.0
    assert cb.state == CircuitState.HALF_OPEN
    assert cb.allow_request() is True

    cb.record_success()
    assert cb.state == CircuitState.CLOSED


def test_registry_circuit_breaker_distinguishes_business_vs_connection_errors() -> None:
    async def _run() -> None:
        db_client = FakeMCPClient(
            server_name="db_mcp",
            domain="db",
            tools=_make_db_tools(),
            handlers={
                "db.query_table": MCPToolExecutionError("table not found", tool_name="db.query_table"),
                "db.list_tables": MCPConnectionError("mysql unreachable", server_name="db_mcp"),
            },
        )
        registry = MCPRegistry(clients={"db_mcp": db_client}, cb_failure_threshold=2, cb_recovery_sec=60.0)
        await registry.connect_all()

        # 业务 SQL/表不存在错误不应触发熔断
        for _ in range(3):
            with pytest.raises(MCPToolExecutionError):
                await registry.call_tool("db.query_table", {"table_name": "missing"})
        assert registry.is_domain_available("db") is True

        # 连续 2 次连接失败触发熔断，第 3 次直接快速失败且不触达底层 client
        for _ in range(2):
            with pytest.raises(MCPConnectionError):
                await registry.call_tool("db.list_tables", {})
        assert registry.is_domain_available("db") is False
        calls_before = len(db_client.calls)
        with pytest.raises(MCPConnectionError, match="熔断保护中"):
            await registry.call_tool("db.list_tables", {})
        assert len(db_client.calls) == calls_before

    asyncio.run(_run())


def test_intent_router_rules_and_offline_degradation() -> None:
    async def _run() -> None:
        router = HybridIntentRouter(llm_factory=None, llm_fallback_enabled=False)

        d1, _ = await router.route("主城升级需要哪些前置条件？", db_available=True)
        assert d1.intent == QueryIntent.DOC_ONLY

        d2, _ = await router.route("查一下数据库里有哪些表？", db_available=True)
        assert d2.intent == QueryIntent.DB_ONLY

        d3, _ = await router.route("对比策划文档口径和 player_info 表结构是否一致", db_available=True)
        assert d3.intent == QueryIntent.HYBRID

        # db_mcp 离线时，DB_ONLY / HYBRID 自动降级为 DOC_ONLY 并记录 degraded_from
        d4, _ = await router.route("查一下数据库里有哪些表？", db_available=False)
        assert d4.intent == QueryIntent.DOC_ONLY
        assert d4.degraded_from == QueryIntent.DB_ONLY

    asyncio.run(_run())


def test_orchestrator_proactively_uses_db_mcp_for_db_only_intent() -> None:
    async def _run() -> None:
        doc_client = FakeMCPClient("doc_mcp", "doc", _make_doc_tools(), handlers={})
        db_client = FakeMCPClient(
            "db_mcp",
            "db",
            _make_db_tools(),
            handlers={
                "db.list_tables": {
                    "schema_name": "game_db",
                    "total": 1,
                    "tables": [{"schema_name": "game_db", "table_name": "cfg_item", "table_comment": "道具表"}],
                },
            },
        )
        registry = MCPRegistry(clients={"doc_mcp": doc_client, "db_mcp": db_client})
        await registry.connect_all()

        llm = FakeLLMClient(
            generate_responses=[
                LLMResponse(
                    tool_calls=[LLMToolCall(id="c1", name="db__list_tables", arguments={})],
                ),
                LLMResponse(text="DB_READY"),
            ],
            stream_text="当前数据库包含道具表 `cfg_item` [DB1]。",
        )
        orchestrator = ChatOrchestrator(registry, FakeLLMFactory(llm), LLMAppSettings())  # type: ignore[arg-type]
        resp = await orchestrator.run(ChatRequest(question="查一下数据库有哪些表？", mode=ChatMode.FAST))

        assert resp.trace.intent == QueryIntent.DB_ONLY
        assert resp.trace.refusal_stage == RefusalStage.NONE
        assert len(resp.trace.db_evidence) == 1
        assert resp.trace.db_evidence[0].tool_name == "db.list_tables"
        assert len(doc_client.calls) == 0
        assert detect_generation_refusal(resp.answer) is False

    asyncio.run(_run())


def test_orchestrator_degrades_db_only_to_doc_mcp_on_db_failure() -> None:
    async def _run() -> None:
        doc_client = FakeMCPClient(
            "doc_mcp",
            "doc",
            _make_doc_tools(),
            handlers={
                "doc.search_game_docs": {
                    "top1_score": 0.82,
                    "expand_mode": "section",
                    "chunks": [
                        {
                            "index": 1,
                            "doc_id": "item_spec.md",
                            "parent_id": "p1",
                            "heading_path": "道具表字段说明",
                            "score": 0.82,
                            "expanded_text": "cfg_item 包含 item_id 与 item_name 字段。",
                        }
                    ],
                },
                "doc.search_golden_qa": {"hits": []},
            },
        )
        db_client = FakeMCPClient(
            "db_mcp",
            "db",
            _make_db_tools(),
            handlers={"db.list_tables": MCPConnectionError("connection refused", server_name="db_mcp")},
        )
        registry = MCPRegistry(clients={"doc_mcp": doc_client, "db_mcp": db_client})
        await registry.connect_all()

        llm = FakeLLMClient(
            generate_responses=[
                LLMResponse(tool_calls=[LLMToolCall(id="c1", name="db__list_tables", arguments={})]),
            ],
            stream_text="根据策划文档，道具表包含 item_id 与 item_name 字段 [1]。",
        )
        orchestrator = ChatOrchestrator(registry, FakeLLMFactory(llm), LLMAppSettings())  # type: ignore[arg-type]
        resp = await orchestrator.run(ChatRequest(question="查一下数据库里 cfg_item 表结构", mode=ChatMode.FAST))

        assert resp.trace.refusal_stage == RefusalStage.NONE
        assert len(resp.trace.chunks) == 1
        assert any("降级" in w for w in resp.trace.warnings)

    asyncio.run(_run())


def test_orchestrator_hybrid_combines_doc_and_db_evidence() -> None:
    async def _run() -> None:
        doc_client = FakeMCPClient(
            "doc_mcp",
            "doc",
            _make_doc_tools(),
            handlers={
                "doc.search_game_docs": {
                    "top1_score": 0.78,
                    "expand_mode": "section",
                    "chunks": [
                        {
                            "index": 1,
                            "doc_id": "hero_design.md",
                            "parent_id": "p1",
                            "heading_path": "英雄表规则",
                            "score": 0.78,
                            "expanded_text": "策划文档规定英雄品质字段为 rarity。",
                        }
                    ],
                },
                "doc.search_golden_qa": {"hits": []},
            },
        )
        db_client = FakeMCPClient(
            "db_mcp",
            "db",
            _make_db_tools(),
            handlers={
                "db.describe_table": {
                    "schema_name": "game_db",
                    "table_name": "cfg_hero",
                    "columns": [{"name": "rarity", "data_type": "tinyint"}],
                },
            },
        )
        registry = MCPRegistry(clients={"doc_mcp": doc_client, "db_mcp": db_client})
        await registry.connect_all()

        llm = FakeLLMClient(
            generate_responses=[
                LLMResponse(
                    tool_calls=[LLMToolCall(id="c1", name="db__describe_table", arguments={"table_name": "cfg_hero"})]
                ),
                LLMResponse(text="DB_READY"),
            ],
            stream_text="策划文档规定字段为 rarity [1]，数据库中 cfg_hero.rarity 为 tinyint [DB1]，两者一致。",
        )
        orchestrator = ChatOrchestrator(registry, FakeLLMFactory(llm), LLMAppSettings())  # type: ignore[arg-type]
        resp = await orchestrator.run(
            ChatRequest(question="核对策划文档和数据库 cfg_hero 表的 rarity 字段是否一致", mode=ChatMode.FAST)
        )

        assert resp.trace.intent == QueryIntent.HYBRID
        assert len(resp.trace.chunks) == 1
        assert len(resp.trace.db_evidence) == 1
        assert "=== 【数据库只读查询结果（DB MCP）】 ===" in llm.stream_prompts[0]

    asyncio.run(_run())
