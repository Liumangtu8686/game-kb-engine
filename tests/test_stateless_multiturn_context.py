"""多轮会话上下文管理重构验证：理解层有状态（裁剪纯问答 + 话题切换 + 独立查询）与检索/生成层完全无状态。"""
from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
import json
from typing import Any

from engine.config import (
    DB_DOC_CONFLICT_MARKER,
    MAX_HISTORY_ANSWER_CHARS,
    MAX_HISTORY_TURNS,
    ChatMode,
    LLMAppSettings,
    LLMProvider,
    QueryIntent,
    RefusalStage,
)
from engine.mcp_client.base import BaseMCPClient
from engine.mcp_client.registry import MCPRegistry
from engine.orchestration.engine import ChatOrchestrator
from engine.orchestration.history_utils import trim_pure_qa_history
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


class _RecordingMCPClient(BaseMCPClient):
    """记录工具调用并返回预设响应的 Mock MCP 客户端。"""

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
        return handler(arguments) if callable(handler) else (handler or {})


class _RecordingLLMClient:
    """记录每次 generate 与 stream_generate 完整消息栈的 Mock LLM 客户端。"""

    def __init__(self, generate_responses: list[LLMResponse], stream_texts: list[str]) -> None:
        self._gen_queue = list(generate_responses)
        self._stream_queue = list(stream_texts)
        self.generate_messages_log: list[list[LLMMessage]] = []
        self.stream_messages_log: list[list[LLMMessage]] = []

    async def generate(
        self,
        messages: list[LLMMessage],
        config: ProviderRuntimeConfig,
        tools: list[MCPToolSpec] | None = None,
    ) -> LLMResponse:
        self.generate_messages_log.append(list(messages))
        if self._gen_queue:
            return self._gen_queue.pop(0)
        return LLMResponse(text="SUFFICIENT", usage=LLMUsage(prompt_tokens=10, completion_tokens=4, total_tokens=14))

    async def stream_generate(
        self,
        messages: list[LLMMessage],
        config: ProviderRuntimeConfig,
        tools: list[MCPToolSpec] | None = None,
    ) -> AsyncIterator[LLMStreamDelta]:
        self.stream_messages_log.append(list(messages))
        text = self._stream_queue.pop(0) if self._stream_queue else ""
        yield LLMStreamDelta(
            text_delta=text,
            ttft_ms=5,
            usage=LLMUsage(prompt_tokens=20, completion_tokens=12, total_tokens=32),
            done=True,
        )


class _StubLLMFactory:
    """Mock LLMClientFactory。"""

    def __init__(self, client: _RecordingLLMClient) -> None:
        self._client = client

    def resolve_config(self, cfg: ProviderRuntimeConfig) -> ProviderRuntimeConfig:
        return cfg

    def get_client(self, provider: LLMProvider) -> _RecordingLLMClient:
        return self._client


def _doc_tools() -> list[MCPToolSpec]:
    return [
        MCPToolSpec(server_name="doc_mcp", domain="doc", name="doc.search_game_docs"),
        MCPToolSpec(server_name="doc_mcp", domain="doc", name="doc.search_golden_qa"),
    ]


def _db_tools() -> list[MCPToolSpec]:
    return [
        MCPToolSpec(server_name="db_mcp", domain="db", name="db.search_schema"),
        MCPToolSpec(server_name="db_mcp", domain="db", name="db.query_table"),
    ]


def _build_orchestrator(
    llm: _RecordingLLMClient,
    doc_handler: Any,
    db_handlers: dict[str, Any] | None = None,
) -> tuple[ChatOrchestrator, _RecordingMCPClient, _RecordingMCPClient]:
    doc_client = _RecordingMCPClient(
        "doc_mcp",
        "doc",
        _doc_tools(),
        {"doc.search_game_docs": doc_handler, "doc.search_golden_qa": {"hits": []}},
    )
    db_client = _RecordingMCPClient("db_mcp", "db", _db_tools(), db_handlers or {})
    registry = MCPRegistry(clients={"doc_mcp": doc_client, "db_mcp": db_client})
    asyncio.run(registry.connect_all())
    orch = ChatOrchestrator(registry, _StubLLMFactory(llm), LLMAppSettings(RERANK_MIN_SCORE=0.35))  # type: ignore[arg-type]
    return orch, doc_client, db_client


def test_history_trimming_keeps_max_3_pure_qa_turns_and_strips_old_evidence() -> None:
    """历史裁剪：仅留最近 3 轮纯问答，长回答 <= 200 字，旧证据/图片/SQL 块全剥离。"""
    dirty_answer = (
        "每日特惠礼包限购 1 次。" + "补充细节说明" * 60
        + "\n![旧配图](images/old_pack.png)\n"
        + "```sql\nSELECT * FROM cfg_gift_pack;\n```\n"
        + "=== 【数据库只读查询结果（DB MCP）】 ===\n旧SQL证据：pack_id=999"
    )
    raw_history = [
        ChatMessage(role="user", content="第1轮旧问题：开服活动时间"),
        ChatMessage(role="assistant", content="第1轮旧回答：开服第1天"),
        ChatMessage(role="user", content="第2轮问题：VIP2特权"),
        ChatMessage(role="assistant", content="第2轮回答：VIP2每日可领体力"),
        ChatMessage(role="user", content="第3轮问题：每日特惠礼包限购几次"),
        ChatMessage(role="assistant", content=dirty_answer),
        ChatMessage(role="user", content="第4轮问题：那它的刷新间隔呢"),
        ChatMessage(role="assistant", content="每日特惠礼包刷新间隔为24小时。"),
    ]
    trimmed = trim_pure_qa_history(raw_history)

    assert len(trimmed) == MAX_HISTORY_TURNS * 2
    assert all("第1轮旧问题" not in m.content for m in trimmed)
    assistant_msgs = [m for m in trimmed if m.role == "assistant"]
    assert all(len(m.content) <= MAX_HISTORY_ANSWER_CHARS for m in assistant_msgs)
    joined = "\n".join(m.content for m in assistant_msgs)
    assert "old_pack.png" not in joined
    assert "SELECT * FROM" not in joined
    assert "数据库只读查询结果" not in joined
    assert "pack_id=999" not in joined


def test_case1_followup_resolves_standalone_query_and_marks_no_topic_shift() -> None:
    """用例1（连续追问）：第1轮问每日特惠礼包限购几次，第2轮问“那它的刷新间隔呢” -> 补全主语且 is_topic_shift=false。"""
    async def _run() -> None:
        plan_json = json.dumps(
            {
                "is_topic_shift": False,
                "standalone_query": "每日特惠礼包的刷新间隔是多少",
                "route": "hybrid",
                "doc_queries": ["每日特惠礼包 刷新间隔"],
                "db_intent": "查询礼包配置表中每日特惠礼包的刷新间隔字段",
                "need_clarify": False,
                "clarify_question": "",
            },
            ensure_ascii=False,
        )
        llm = _RecordingLLMClient(
            generate_responses=[
                LLMResponse(text=plan_json),
                LLMResponse(
                    tool_calls=[
                        LLMToolCall(id="db1", name="db__query_table", arguments={"table_name": "cfg_gift_pack"})
                    ]
                ),
                LLMResponse(text="DB_READY"),
                LLMResponse(text="SUFFICIENT"),
            ],
            stream_texts=["每日特惠礼包的刷新间隔为 24 小时 [1][DB1]。"],
        )
        doc_res = {
            "top1_score": 0.90,
            "expand_mode": "section",
            "chunks": [
                {
                    "index": 1,
                    "doc_id": "gift_pack.md",
                    "parent_id": "p_refresh",
                    "heading_path": "礼包 > 每日特惠",
                    "score": 0.90,
                    "debug_scores": {"rerank": 0.90},
                    "expanded_text": "每日特惠礼包每 24 小时刷新一次。",
                }
            ],
        }
        db_handlers = {
            "db.query_table": {
                "table_name": "cfg_gift_pack",
                "row_count": 1,
                "columns": ["pack_name", "refresh_hours"],
                "rows": [{"pack_name": "每日特惠礼包", "refresh_hours": 24}],
            }
        }
        doc_client = _RecordingMCPClient(
            "doc_mcp", "doc", _doc_tools(), {"doc.search_game_docs": doc_res, "doc.search_golden_qa": {"hits": []}}
        )
        db_client = _RecordingMCPClient("db_mcp", "db", _db_tools(), db_handlers)
        registry = MCPRegistry(clients={"doc_mcp": doc_client, "db_mcp": db_client})
        await registry.connect_all()
        orch = ChatOrchestrator(registry, _StubLLMFactory(llm), LLMAppSettings(RERANK_MIN_SCORE=0.35))  # type: ignore[arg-type]

        turn1_history = [
            ChatMessage(role="user", content="每日特惠礼包限购几次"),
            ChatMessage(role="assistant", content="每日特惠礼包每日限购 1 次，旧文档参考值 999 钻。"),
        ]
        resp = await orch.run(
            ChatRequest(question="那它的刷新间隔呢", history=turn1_history, mode=ChatMode.DEEP)
        )

        # 理解层 Trace 校验
        assert resp.trace.is_topic_shift is False
        assert resp.trace.standalone_query == "每日特惠礼包的刷新间隔是多少"
        assert resp.trace.query_plan is not None
        assert resp.trace.query_plan.is_topic_shift is False
        assert resp.trace.query_plan.standalone_query == "每日特惠礼包的刷新间隔是多少"

        # 仅 QueryPlanner（第 1 次 generate）收到裁剪后的历史；DB 查库与缺口补查均无历史消息
        planner_msgs = llm.generate_messages_log[0]
        assert "每日特惠礼包限购几次" in planner_msgs[-1].content
        for downstream_msgs in llm.generate_messages_log[1:]:
            assert all("每日特惠礼包限购几次" not in m.content for m in downstream_msgs)
            assert all("旧文档参考值 999 钻" not in m.content for m in downstream_msgs)

    asyncio.run(_run())


def test_case2_topic_shift_ignores_history_and_drops_old_entities() -> None:
    """用例2（话题切换）：第3轮问“攻城战体力怎么恢复” -> is_topic_shift=true 且 standalone_query 不含“礼包”。"""
    async def _run() -> None:
        # 即使模拟 LLM 在 standalone_query 中意外残留了“礼包”，硬保护也必须忽略历史、原样输出当前问题
        plan_json = json.dumps(
            {
                "is_topic_shift": True,
                "standalone_query": "攻城战体力与每日特惠礼包怎么恢复",
                "route": "doc_only",
                "doc_queries": ["攻城战 体力恢复"],
                "db_intent": "",
                "need_clarify": False,
                "clarify_question": "",
            },
            ensure_ascii=False,
        )
        llm = _RecordingLLMClient(
            generate_responses=[LLMResponse(text=plan_json), LLMResponse(text="SUFFICIENT")],
            stream_texts=["攻城战体力每 6 分钟自然恢复 1 点 [1]。"],
        )
        doc_res = {
            "top1_score": 0.91,
            "expand_mode": "section",
            "chunks": [
                {
                    "index": 1,
                    "doc_id": "siege_war.md",
                    "parent_id": "p_stamina",
                    "heading_path": "攻城战 > 体力规则",
                    "score": 0.91,
                    "debug_scores": {"rerank": 0.91},
                    "expanded_text": "攻城战体力上限 120 点，每 6 分钟自动恢复 1 点。",
                }
            ],
        }
        doc_client = _RecordingMCPClient(
            "doc_mcp", "doc", _doc_tools(), {"doc.search_game_docs": doc_res, "doc.search_golden_qa": {"hits": []}}
        )
        db_client = _RecordingMCPClient("db_mcp", "db", _db_tools(), {})
        registry = MCPRegistry(clients={"doc_mcp": doc_client, "db_mcp": db_client})
        await registry.connect_all()
        orch = ChatOrchestrator(registry, _StubLLMFactory(llm), LLMAppSettings(RERANK_MIN_SCORE=0.35))  # type: ignore[arg-type]

        two_turn_history = [
            ChatMessage(role="user", content="每日特惠礼包限购几次"),
            ChatMessage(role="assistant", content="每日特惠礼包限购 1 次。"),
            ChatMessage(role="user", content="那它的刷新间隔呢"),
            ChatMessage(role="assistant", content="每日特惠礼包刷新间隔为 24 小时。"),
        ]
        resp = await orch.run(
            ChatRequest(question="攻城战体力怎么恢复", history=two_turn_history, mode=ChatMode.DEEP)
        )

        assert resp.trace.is_topic_shift is True
        assert resp.trace.standalone_query == "攻城战体力怎么恢复"
        assert "礼包" not in resp.trace.standalone_query
        assert resp.trace.query_plan is not None
        assert resp.trace.query_plan.is_topic_shift is True
        assert "礼包" not in resp.trace.query_plan.standalone_query
        assert resp.trace.intent == QueryIntent.DOC_ONLY

    asyncio.run(_run())


def test_case3_stateless_generation_excludes_all_history_and_old_chunks_in_deep_and_fast() -> None:
    """用例3（无状态生成校验）：断言最终生成 LLM 的 Prompt 不包含前两轮对话历史与旧召回片段（覆盖 Deep 与 Fast）。"""
    async def _run() -> None:
        two_turn_history = [
            ChatMessage(role="user", content="每日特惠礼包限购几次"),
            ChatMessage(role="assistant", content="每日特惠礼包限购 1 次，【旧召回片段：OLD_CHUNK_GIFT_LIMIT_777】。"),
            ChatMessage(role="user", content="那它的刷新间隔呢"),
            ChatMessage(role="assistant", content="每日特惠礼包每 24 小时刷新一次，【旧召回片段：OLD_CHUNK_REFRESH_888】。"),
        ]
        siege_doc_res = {
            "top1_score": 0.92,
            "expand_mode": "section",
            "chunks": [
                {
                    "index": 1,
                    "doc_id": "siege_war.md",
                    "parent_id": "p_stamina",
                    "heading_path": "攻城战 > 体力规则",
                    "score": 0.92,
                    "debug_scores": {"rerank": 0.92},
                    "expanded_text": "攻城战体力上限 120 点，每 6 分钟自然恢复 1 点。",
                }
            ],
        }

        # 1) Deep 模式无状态生成校验
        deep_plan = json.dumps(
            {
                "is_topic_shift": True,
                "standalone_query": "攻城战体力怎么恢复",
                "route": "doc_only",
                "doc_queries": ["攻城战 体力恢复"],
                "db_intent": "",
                "need_clarify": False,
                "clarify_question": "",
            },
            ensure_ascii=False,
        )
        deep_llm = _RecordingLLMClient(
            generate_responses=[LLMResponse(text=deep_plan), LLMResponse(text="SUFFICIENT")],
            stream_texts=["攻城战体力每 6 分钟自然恢复 1 点 [1]。"],
        )
        doc_client = _RecordingMCPClient(
            "doc_mcp", "doc", _doc_tools(), {"doc.search_game_docs": siege_doc_res, "doc.search_golden_qa": {"hits": []}}
        )
        registry = MCPRegistry(clients={"doc_mcp": doc_client})
        await registry.connect_all()
        deep_orch = ChatOrchestrator(registry, _StubLLMFactory(deep_llm), LLMAppSettings(RERANK_MIN_SCORE=0.35))  # type: ignore[arg-type]

        await deep_orch.run(
            ChatRequest(question="攻城战体力怎么恢复", history=two_turn_history, mode=ChatMode.DEEP)
        )
        assert len(deep_llm.stream_messages_log) == 1
        final_deep_msgs = deep_llm.stream_messages_log[0]
        assert [m.role for m in final_deep_msgs] == ["system", "user"]
        deep_user_prompt = final_deep_msgs[1].content
        assert "每日特惠礼包" not in deep_user_prompt
        assert "刷新间隔" not in deep_user_prompt
        assert "OLD_CHUNK_GIFT_LIMIT_777" not in deep_user_prompt
        assert "OLD_CHUNK_REFRESH_888" not in deep_user_prompt
        assert "攻城战体力怎么恢复" in deep_user_prompt
        assert "每 6 分钟自然恢复 1 点" in deep_user_prompt

        # 2) Fast 模式轻量化极简改写 + 无状态生成校验
        fast_rewrite = json.dumps(
            {"is_topic_shift": True, "standalone_query": "攻城战体力怎么恢复"},
            ensure_ascii=False,
        )
        fast_llm = _RecordingLLMClient(
            generate_responses=[LLMResponse(text=fast_rewrite)],
            stream_texts=["攻城战体力每 6 分钟自然恢复 1 点 [1]。"],
        )
        fast_orch = ChatOrchestrator(registry, _StubLLMFactory(fast_llm), LLMAppSettings(RERANK_MIN_SCORE=0.35))  # type: ignore[arg-type]
        fast_resp = await fast_orch.run(
            ChatRequest(question="攻城战体力怎么恢复", history=two_turn_history, mode=ChatMode.FAST)
        )
        assert fast_resp.trace.is_topic_shift is True
        assert fast_resp.trace.standalone_query == "攻城战体力怎么恢复"
        assert fast_resp.trace.query_plan is None  # 保持 Fast 轻量化特性
        assert len(fast_llm.stream_messages_log) == 1
        final_fast_msgs = fast_llm.stream_messages_log[0]
        assert [m.role for m in final_fast_msgs] == ["system", "user"]
        fast_prompt_all = "\n".join(m.content for m in final_fast_msgs)
        assert "每日特惠礼包" not in fast_prompt_all
        assert "OLD_CHUNK_GIFT_LIMIT_777" not in fast_prompt_all
        assert "OLD_CHUNK_REFRESH_888" not in fast_prompt_all

    asyncio.run(_run())


def test_case4_transform_previous_skips_retrieval_and_degrades_when_no_prev_answer() -> None:
    """用例4：追问“把刚才的内容整理成表格” -> 命中 transform_previous 跳过检索与查库；无上轮回答时自动降级。"""
    async def _run() -> None:
        # 1) 有上一轮回答时：跳过 doc_mcp 与 db_mcp，仅将上一轮最终回答传给生成层整理
        transform_plan = json.dumps(
            {
                "is_topic_shift": False,
                "standalone_query": "把刚才的内容整理成表格",
                "route": "transform_previous",
                "doc_queries": [],
                "db_intent": "",
                "need_clarify": False,
                "clarify_question": "",
            },
            ensure_ascii=False,
        )
        markdown_table = (
            "| 礼包名称 | 价格 | 限购次数 |\n"
            "| --- | --- | --- |\n"
            "| 每日特惠礼包 | 6元 | 3次 |\n"
            "| 周末超值礼包 | 30元 | 1次 |"
        )
        llm = _RecordingLLMClient(
            generate_responses=[LLMResponse(text=transform_plan)],
            stream_texts=[markdown_table],
        )
        doc_client = _RecordingMCPClient("doc_mcp", "doc", _doc_tools(), {})
        db_client = _RecordingMCPClient("db_mcp", "db", _db_tools(), {})
        registry = MCPRegistry(clients={"doc_mcp": doc_client, "db_mcp": db_client})
        await registry.connect_all()
        orch = ChatOrchestrator(registry, _StubLLMFactory(llm), LLMAppSettings())  # type: ignore[arg-type]

        history = [
            ChatMessage(role="user", content="攻城战体力怎么恢复"),
            ChatMessage(role="assistant", content="旧轮内容：攻城战体力每6分钟恢复1点。"),
            ChatMessage(role="user", content="每日特惠礼包和周末超值礼包配置"),
            ChatMessage(
                role="assistant",
                content="每日特惠礼包售价6元、限购3次 [DB1]；周末超值礼包售价30元、限购1次 [DB1]。",
            ),
        ]
        resp = await orch.run(
            ChatRequest(question="把刚才的内容整理成表格", history=history, mode=ChatMode.DEEP)
        )

        assert resp.trace.intent == QueryIntent.TRANSFORM_PREVIOUS
        assert resp.trace.query_plan is not None
        assert resp.trace.query_plan.route == QueryIntent.TRANSFORM_PREVIOUS
        assert len(doc_client.calls) == 0
        assert len(db_client.calls) == 0
        assert "| 每日特惠礼包 | 6元 | 3次 |" in resp.answer
        assert resp.trace.invalid_citations == []

        # 仅传入上一轮最终回答，不含更早轮次的无关话题
        assert len(llm.stream_messages_log) == 1
        gen_msgs = llm.stream_messages_log[0]
        assert [m.role for m in gen_msgs] == ["system", "user"]
        assert "每日特惠礼包售价6元" in gen_msgs[1].content
        assert "旧轮内容：攻城战体力" not in gen_msgs[1].content

        # 2) 会话尚无上一轮回答却误判为 transform_previous -> 自动降级回正常查询路由
        fallback_doc_res = {
            "top1_score": 0.85,
            "expand_mode": "section",
            "chunks": [
                {
                    "index": 1,
                    "doc_id": "gift_pack.md",
                    "parent_id": "p_1",
                    "heading_path": "礼包总览",
                    "score": 0.85,
                    "debug_scores": {"rerank": 0.85},
                    "expanded_text": "礼包总览包含每日特惠礼包与周末礼包。",
                }
            ],
        }
        doc_client2 = _RecordingMCPClient(
            "doc_mcp",
            "doc",
            _doc_tools(),
            {"doc.search_game_docs": fallback_doc_res, "doc.search_golden_qa": {"hits": []}},
        )
        registry2 = MCPRegistry(clients={"doc_mcp": doc_client2, "db_mcp": db_client})
        await registry2.connect_all()
        llm2 = _RecordingLLMClient(
            generate_responses=[LLMResponse(text=transform_plan), LLMResponse(text="SUFFICIENT")],
            stream_texts=["礼包总览包含每日特惠礼包与周末礼包 [1]。"],
        )
        orch2 = ChatOrchestrator(registry2, _StubLLMFactory(llm2), LLMAppSettings())  # type: ignore[arg-type]
        degraded_resp = await orch2.run(
            ChatRequest(question="把刚才的内容整理成表格", history=[], mode=ChatMode.DEEP)
        )
        assert degraded_resp.trace.intent == QueryIntent.DOC_ONLY
        assert degraded_resp.trace.query_plan is not None
        assert degraded_resp.trace.query_plan.degraded_from == QueryIntent.TRANSFORM_PREVIOUS
        assert len(doc_client2.calls) >= 1

    asyncio.run(_run())


def test_case5_doc_vs_db_conflict_prioritizes_db_truth_and_outputs_conflict_notice() -> None:
    """用例5：文档数值与 DB 数值冲突 -> 生成层以 DB 为最终真理，并显式输出冲突提示（含后置兜底校验）。"""
    async def _run() -> None:
        hybrid_plan = json.dumps(
            {
                "is_topic_shift": False,
                "standalone_query": "每日特惠礼包的限购次数和刷新间隔是多少？",
                "route": "hybrid",
                "doc_queries": ["每日特惠礼包 限购次数 刷新间隔"],
                "db_intent": "查询 cfg_gift_pack 中每日特惠礼包的 buy_limit 与 refresh_hours",
                "need_clarify": False,
                "clarify_question": "",
            },
            ensure_ascii=False,
        )
        conflict_doc_res = {
            "top1_score": 0.91,
            "expand_mode": "section",
            "chunks": [
                {
                    "index": 1,
                    "doc_id": "gift_pack_spec.md",
                    "parent_id": "p_daily",
                    "heading_path": "礼包系统 > 每日特惠",
                    "score": 0.91,
                    "debug_scores": {"rerank": 0.91},
                    "expanded_text": "每日特惠礼包按周期刷新，策划文档规定每日限购 1 次，刷新间隔 24 小时。",
                }
            ],
        }
        conflict_db_handlers = {
            "db.query_table": {
                "schema_name": "game_db",
                "table_name": "cfg_gift_pack",
                "row_count": 1,
                "columns": ["pack_name", "buy_limit", "refresh_hours"],
                "rows": [{"pack_name": "每日特惠礼包", "buy_limit": 3, "refresh_hours": 12}],
            }
        }
        doc_client = _RecordingMCPClient(
            "doc_mcp",
            "doc",
            _doc_tools(),
            {"doc.search_game_docs": conflict_doc_res, "doc.search_golden_qa": {"hits": []}},
        )
        db_client = _RecordingMCPClient("db_mcp", "db", _db_tools(), conflict_db_handlers)
        registry = MCPRegistry(clients={"doc_mcp": doc_client, "db_mcp": db_client})
        await registry.connect_all()

        # 场景 A：LLM 遵守 System Prompt 以 DB 为准，但遗漏显式冲突提示 -> 后置核对自动补齐冲突警示且不误报 DB 数值未命中
        llm = _RecordingLLMClient(
            generate_responses=[
                LLMResponse(text=hybrid_plan),
                LLMResponse(
                    tool_calls=[
                        LLMToolCall(id="db1", name="db__query_table", arguments={"table_name": "cfg_gift_pack"})
                    ]
                ),
                LLMResponse(text="DB_READY"),
                LLMResponse(text="SUFFICIENT"),
            ],
            stream_texts=["每日特惠礼包按周期刷新 [1]，当前线上数据库配置为每日限购 3 次、刷新间隔 12 小时 [DB1]。"],
        )
        orch = ChatOrchestrator(registry, _StubLLMFactory(llm), LLMAppSettings(RERANK_MIN_SCORE=0.35))  # type: ignore[arg-type]
        resp = await orch.run(
            ChatRequest(question="每日特惠礼包限购几次，刷新间隔多少？", mode=ChatMode.DEEP)
        )

        # 1) 验证生成 Prompt 已明确注入 DB 真理优先级与冲突裁决硬规则
        final_msgs = llm.stream_messages_log[0]
        assert "最终真理" in final_msgs[0].content
        assert DB_DOC_CONFLICT_MARKER in final_msgs[0].content

        # 2) 验证回答采用 DB 真值（3次、12小时），且未对 DB 真值产生误报
        assert "3 次" in resp.answer
        assert "12 小时" in resp.answer
        assert resp.trace.ungrounded_numbers == []
        assert resp.trace.refusal_stage == RefusalStage.NONE

        # 3) 验证后置冲突核对显式输出文档 vs 数据库差异并声明以线上数据库为准
        assert DB_DOC_CONFLICT_MARKER in resp.answer
        assert "以下以线上数据库为准" in resp.answer
        assert "1次" in resp.answer and "3次" in resp.answer
        assert "24小时" in resp.answer and "12小时" in resp.answer
        assert len(resp.trace.doc_db_conflicts) == 2

    asyncio.run(_run())
