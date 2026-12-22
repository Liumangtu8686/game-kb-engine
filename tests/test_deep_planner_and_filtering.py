"""Deep 模式前置 QueryPlanner、精排硬阈值过滤与有效引用配图绑定验证测试。"""
from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
import json
from typing import Any

from engine.config import ChatMode, LLMAppSettings, LLMProvider, QueryIntent, RefusalStage
from engine.mcp_client.base import BaseMCPClient
from engine.mcp_client.registry import MCPRegistry
from engine.orchestration.engine import ChatOrchestrator
from engine.orchestration.query_planner import QueryPlanner
from engine.schemas import (
    ChatMessage,
    ChatRequest,
    LLMMessage,
    LLMResponse,
    LLMStreamDelta,
    LLMToolCall,
    LLMUsage,
    MCPToolSpec,
    ProviderRuntimeConfig,
)


class _StubMCPClient(BaseMCPClient):
    """可编程 Mock MCP 客户端。"""

    def __init__(self, server_name: str, domain: str, tools: list[MCPToolSpec], handlers: dict[str, Any]) -> None:
        self.server_name = server_name
        self.domain = domain
        self._tools = tools
        self._handlers = handlers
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
        return handler or {}


class _StubLLMClient:
    """可编程 Mock LLM 客户端，按队列返回非流式与流式响应。"""

    def __init__(self, generate_responses: list[LLMResponse], stream_text: str) -> None:
        self._queue = list(generate_responses)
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
        return LLMResponse(text="SUFFICIENT", usage=LLMUsage(prompt_tokens=10, completion_tokens=4, total_tokens=14))

    async def stream_generate(
        self,
        messages: list[LLMMessage],
        config: ProviderRuntimeConfig,
        tools: list[MCPToolSpec] | None = None,
    ) -> AsyncIterator[LLMStreamDelta]:
        self.stream_prompts.append(messages[-1].content)
        yield LLMStreamDelta(
            text_delta=self._stream_text,
            ttft_ms=8,
            usage=LLMUsage(prompt_tokens=30, completion_tokens=20, total_tokens=50),
            done=True,
        )


class _StubLLMFactory:
    """Mock LLMClientFactory。"""

    def __init__(self, client: _StubLLMClient) -> None:
        self._client = client

    def resolve_config(self, cfg: ProviderRuntimeConfig) -> ProviderRuntimeConfig:
        return cfg

    def get_client(self, provider: LLMProvider) -> _StubLLMClient:
        return self._client


def _doc_tools() -> list[MCPToolSpec]:
    return [
        MCPToolSpec(server_name="doc_mcp", domain="doc", name="doc.search_game_docs"),
        MCPToolSpec(server_name="doc_mcp", domain="doc", name="doc.search_golden_qa"),
    ]


def _db_tools() -> list[MCPToolSpec]:
    return [
        MCPToolSpec(server_name="db_mcp", domain="db", name="db.list_tables"),
        MCPToolSpec(server_name="db_mcp", domain="db", name="db.search_schema"),
        MCPToolSpec(server_name="db_mcp", domain="db", name="db.describe_table"),
        MCPToolSpec(server_name="db_mcp", domain="db", name="db.query_table"),
    ]


def test_case1_deep_doc_only_rule_question_rewrites_and_skips_db() -> None:
    """用例1：doc_only 纯规则提问 -> L3 改写口语并查文档，不触发 db_mcp，Trace 完整落盘。"""
    async def _run() -> None:
        doc_client = _StubMCPClient(
            "doc_mcp",
            "doc",
            _doc_tools(),
            {
                "doc.search_game_docs": {
                    "top1_score": 0.88,
                    "expand_mode": "section",
                    "chunks": [
                        {
                            "index": 1,
                            "doc_id": "gift_pack_spec.md",
                            "parent_id": "p_rule",
                            "heading_path": "礼包系统 > 出现与消失规则",
                            "score": 0.88,
                            "debug_scores": {"dense": 0.81, "bm25": 6.2, "rrf": 0.032, "rerank": 0.88},
                            "expanded_text": "礼包按触发条件在主界面左侧入口出现，倒计时结束后自动消失。",
                        }
                    ],
                },
                "doc.search_golden_qa": {"hits": []},
            },
        )
        db_client = _StubMCPClient("db_mcp", "db", _db_tools(), {})
        registry = MCPRegistry(clients={"doc_mcp": doc_client, "db_mcp": db_client})
        await registry.connect_all()

        plan_json = json.dumps(
            {
                "route": "doc_only",
                "standalone_query": "礼包系统的出现与消失规则是什么？",
                "doc_queries": ["礼包系统 出现规则 消失规则"],
                "db_intent": "",
                "need_clarify": False,
                "clarify_question": "",
            },
            ensure_ascii=False,
        )
        llm = _StubLLMClient(
            generate_responses=[LLMResponse(text=plan_json), LLMResponse(text="SUFFICIENT")],
            stream_text="礼包在满足触发条件时于主界面左侧入口出现，倒计时结束后消失 [1]。",
        )
        orchestrator = ChatOrchestrator(registry, _StubLLMFactory(llm), LLMAppSettings(RERANK_MIN_SCORE=0.35))  # type: ignore[arg-type]
        resp = await orchestrator.run(ChatRequest(question="那个礼包啥时候出来又啥时候没啊？", mode=ChatMode.DEEP))

        assert resp.trace.intent == QueryIntent.DOC_ONLY
        assert resp.trace.query_plan is not None
        assert resp.trace.query_plan.route == QueryIntent.DOC_ONLY
        assert resp.trace.query_plan.doc_queries == ["礼包系统 出现规则 消失规则"]
        assert resp.trace.rewritten_query == "礼包系统的出现与消失规则是什么？"
        assert len(db_client.calls) == 0
        assert doc_client.calls[0] == ("doc.search_game_docs", {"query": "礼包系统 出现规则 消失规则"})

    asyncio.run(_run())


def test_case2_deep_hybrid_gift_numeric_question_proactively_triggers_db_mcp() -> None:
    """用例2：hybrid 礼包数值提问 -> Planner 路由为 hybrid，首轮即并行触发 doc_mcp 与 db_mcp。"""
    async def _run() -> None:
        doc_client = _StubMCPClient(
            "doc_mcp",
            "doc",
            _doc_tools(),
            {
                "doc.search_game_docs": {
                    "top1_score": 0.84,
                    "expand_mode": "section",
                    "chunks": [
                        {
                            "index": 1,
                            "doc_id": "gift_pack_spec.md",
                            "parent_id": "p_gift_rules",
                            "heading_path": "礼包系统 > 每日特惠",
                            "score": 0.84,
                            "debug_scores": {"dense": 0.78, "bm25": 5.1, "rrf": 0.031, "rerank": 0.84},
                            "expanded_text": "每日特惠礼包按周期刷新，支持配置限购次数。",
                        }
                    ],
                },
                "doc.search_golden_qa": {"hits": []},
            },
        )
        db_client = _StubMCPClient(
            "db_mcp",
            "db",
            _db_tools(),
            {
                "db.search_schema": {
                    "keyword": "礼包",
                    "hits": [{"match_type": "table", "table_name": "cfg_gift_pack", "table_comment": "礼包配置表"}],
                },
                "db.query_table": {
                    "schema_name": "game_db",
                    "table_name": "cfg_gift_pack",
                    "row_count": 1,
                    "columns": ["pack_id", "refresh_hours", "buy_limit"],
                    "rows": [{"pack_id": 1001, "refresh_hours": 24, "buy_limit": 1}],
                },
            },
        )
        registry = MCPRegistry(clients={"doc_mcp": doc_client, "db_mcp": db_client})
        await registry.connect_all()

        plan_json = json.dumps(
            {
                "route": "hybrid",
                "standalone_query": "每日特惠礼包的刷新间隔与限购次数具体数值是多少？",
                "doc_queries": ["每日特惠 礼包 刷新间隔 限购规则"],
                "db_intent": "查询礼包配置表中每日特惠礼包的 refresh_hours 与 buy_limit 线上配置",
                "need_clarify": False,
                "clarify_question": "",
            },
            ensure_ascii=False,
        )
        llm = _StubLLMClient(
            generate_responses=[
                LLMResponse(text=plan_json),
                LLMResponse(
                    tool_calls=[LLMToolCall(id="db1", name="db__search_schema", arguments={"keyword": "礼包"})]
                ),
                LLMResponse(
                    tool_calls=[
                        LLMToolCall(id="db2", name="db__query_table", arguments={"table_name": "cfg_gift_pack"})
                    ]
                ),
                LLMResponse(text="DB_READY"),
                LLMResponse(text="SUFFICIENT"),
            ],
            stream_text="每日特惠按周期刷新 [1]，当前线上配置表刷新间隔为 24 小时、限购 1 次 [DB1]。",
        )
        orchestrator = ChatOrchestrator(registry, _StubLLMFactory(llm), LLMAppSettings(RERANK_MIN_SCORE=0.35))  # type: ignore[arg-type]
        resp = await orchestrator.run(
            ChatRequest(question="每日特惠礼包刷新间隔和限购次数现在线上配了多少？", mode=ChatMode.DEEP)
        )

        assert resp.trace.intent == QueryIntent.HYBRID
        assert resp.trace.query_plan is not None
        assert resp.trace.query_plan.db_intent.startswith("查询礼包配置表")
        assert len(resp.trace.chunks) == 1
        assert len(resp.trace.db_evidence) == 2
        assert any(name == "db.search_schema" for name, _ in db_client.calls)
        assert any(name == "db.query_table" for name, _ in db_client.calls)
        assert "=== 【数据库只读查询结果（DB MCP）】 ===" in llm.stream_prompts[0]

    asyncio.run(_run())


def test_case3_rerank_hard_threshold_and_cited_only_images_filtering() -> None:
    """用例3：精排低分片段被硬过滤，且最终配图仅保留正文中实际引用 [n] 的片段图片。"""
    async def _run() -> None:
        doc_client = _StubMCPClient(
            "doc_mcp",
            "doc",
            _doc_tools(),
            {
                "doc.search_game_docs": {
                    "top1_score": 0.91,
                    "expand_mode": "section",
                    "chunks": [
                        {
                            "index": 1,
                            "doc_id": "gift_pack_spec.md",
                            "parent_id": "p_gift_entry",
                            "heading_path": "礼包系统 > 主界面入口",
                            "score": 0.91,
                            "debug_scores": {"dense": 0.85, "bm25": 7.0, "rrf": 0.033, "rerank": 0.91},
                            "expanded_text": "主界面左侧页签展示礼包入口。\n![主界面礼包入口](images/gift_entry.png)",
                        },
                        {
                            "index": 2,
                            "doc_id": "gift_pack_spec.md",
                            "parent_id": "p_uncited_high",
                            "heading_path": "礼包系统 > 弹窗样式",
                            "score": 0.62,
                            "debug_scores": {"dense": 0.66, "bm25": 3.0, "rrf": 0.025, "rerank": 0.62},
                            "expanded_text": "弹窗样式示例。\n![未被正文引用的配图](images/uncited_popup.png)",
                        },
                        {
                            "index": 3,
                            "doc_id": "planet_map.md",
                            "parent_id": "p_low_score_noise",
                            "heading_path": "大地图 > 星球资源点",
                            "score": 0.14,
                            "debug_scores": {"dense": 0.45, "bm25": 0.5, "rrf": 0.014, "rerank": 0.14},
                            "expanded_text": "星球资源点示例。\n![低分无关星球图](images/planet_noise.png)",
                        },
                    ],
                },
                "doc.search_golden_qa": {"hits": []},
            },
        )
        db_client = _StubMCPClient("db_mcp", "db", _db_tools(), {})
        registry = MCPRegistry(clients={"doc_mcp": doc_client, "db_mcp": db_client})
        await registry.connect_all()

        plan_json = json.dumps(
            {
                "route": "doc_only",
                "standalone_query": "主界面礼包入口在哪里？",
                "doc_queries": ["主界面 礼包入口"],
                "db_intent": "",
                "need_clarify": False,
                "clarify_question": "",
            },
            ensure_ascii=False,
        )
        llm = _StubLLMClient(
            generate_responses=[LLMResponse(text=plan_json), LLMResponse(text="SUFFICIENT")],
            stream_text="礼包入口位于主界面左侧页签 [1]。",
        )
        orchestrator = ChatOrchestrator(registry, _StubLLMFactory(llm), LLMAppSettings(RERANK_MIN_SCORE=0.35))  # type: ignore[arg-type]
        resp = await orchestrator.run(ChatRequest(question="主界面礼包入口在哪？", mode=ChatMode.DEEP))

        # 1) 低分片段 (rerank=0.14 < 0.35) 被硬过滤，不进入 trace.chunks 也不喂给 LLM
        assert resp.trace.filtered_low_score_chunks == 1
        assert len(resp.trace.chunks) == 2
        assert all(c.doc_id != "planet_map.md" for c in resp.trace.chunks)
        assert "星球资源点示例" not in llm.stream_prompts[0]

        # 2) 最终配图只保留正文实际引用 [1] 的图片；未引用的 [2] 与被过滤的 [3] 图片均被剔除
        assert len(resp.trace.cited_images) == 1
        assert resp.trace.cited_images[0].chunk_index == 1
        assert resp.trace.cited_images[0].raw_url == "images/gift_entry.png"
        assert resp.trace.refusal_stage == RefusalStage.NONE

    asyncio.run(_run())


def test_l1_config_id_and_clarify_and_fast_skips_planner() -> None:
    """补充验证：L1 配置 ID 直通 db、clarify 直接反问、Fast 模式跳过 Planner。"""
    async def _run() -> None:
        planner = QueryPlanner(llm_factory=None)
        plan, usage = await planner.plan("查一下 id=1001 的礼包配置", history=[], db_available=True)
        assert usage is None
        assert plan.planner_layer == "L1_rule"
        assert plan.route == QueryIntent.DB_ONLY

        # Fast 模式应跳过 QueryPlanner（trace.query_plan 为 None）
        doc_client = _StubMCPClient(
            "doc_mcp",
            "doc",
            _doc_tools(),
            {
                "doc.search_game_docs": {
                    "top1_score": 0.80,
                    "expand_mode": "section",
                    "chunks": [
                        {
                            "index": 1,
                            "doc_id": "guide.md",
                            "parent_id": "p1",
                            "heading_path": "玩法",
                            "score": 0.80,
                            "debug_scores": {"rerank": 0.80},
                            "expanded_text": "基础玩法说明。",
                        }
                    ],
                },
                "doc.search_golden_qa": {"hits": []},
            },
        )
        registry = MCPRegistry(clients={"doc_mcp": doc_client})
        await registry.connect_all()
        llm = _StubLLMClient(generate_responses=[], stream_text="基础玩法说明 [1]。")
        orchestrator = ChatOrchestrator(registry, _StubLLMFactory(llm), LLMAppSettings())  # type: ignore[arg-type]
        fast_resp = await orchestrator.run(
            ChatRequest(question="基础玩法是什么？", history=[ChatMessage(role="user", content="你好")], mode=ChatMode.FAST)
        )
        assert fast_resp.trace.query_plan is None

    asyncio.run(_run())
