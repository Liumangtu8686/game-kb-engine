"""双车道编排器（多轮改写、快/深模式、双层拒答、越界角标拦截）单测。"""
from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import pytest

from engine.config import (
    DEEP_STOP_REASON_HARD_REFUSAL,
    DEEP_STOP_REASON_MAX_STEPS,
    DEEP_STOP_REASON_NO_GAP,
    DEEP_STOP_REASON_NO_NEW_EVIDENCE,
    ChatMode,
    LLMAppSettings,
    LLMProvider,
    RefusalStage,
)
from engine.llm.base import BaseLLMClient
from engine.llm.factory import LLMClientFactory
from engine.mcp_client.base import BaseMCPClient
from engine.mcp_client.registry import MCPRegistry
from engine.orchestration.citations import detect_generation_refusal, validate_and_extract_citations
from engine.orchestration.engine import ChatOrchestrator
from engine.orchestration.rewriter import QueryRewriter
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
    RetrievedChunkRef,
)


class _ScriptedMCPClient(BaseMCPClient):
    """按工具名返回预设结果的 Mock MCP 客户端。"""

    def __init__(self, handlers: dict[str, Any]) -> None:
        self.server_name = "doc_mcp"
        self.domain = "doc"
        self._handlers = handlers
        self.calls: list[tuple[str, dict[str, Any]]] = []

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
            MCPToolSpec(server_name="doc_mcp", domain="doc", name="doc.read_doc_section"),
        ]

    async def call_tool(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((tool_name, arguments))
        handler = self._handlers[tool_name]
        return handler(arguments) if callable(handler) else handler


class _ScriptedLLMClient(BaseLLMClient):
    """按队列依次返回非流式/流式响应的 Mock LLM 客户端。"""

    def __init__(
        self,
        provider: LLMProvider = LLMProvider.DEEPSEEK,
        generate_responses: list[LLMResponse] | None = None,
        stream_texts: list[str] | None = None,
    ) -> None:
        self.provider = provider
        self._gen_queue = list(generate_responses or [])
        self._stream_queue = list(stream_texts or [])
        self.generate_calls = 0
        self.stream_calls = 0

    async def generate(
        self,
        messages: list[LLMMessage],
        config: ProviderRuntimeConfig,
        tools: list[MCPToolSpec] | None = None,
    ) -> LLMResponse:
        self.generate_calls += 1
        return self._gen_queue.pop(0)

    async def stream_generate(
        self,
        messages: list[LLMMessage],
        config: ProviderRuntimeConfig,
        tools: list[MCPToolSpec] | None = None,
    ) -> AsyncIterator[LLMStreamDelta]:
        self.stream_calls += 1
        text = self._stream_queue.pop(0) if self._stream_queue else ""
        if text:
            yield LLMStreamDelta(text_delta=text, ttft_ms=10)
        yield LLMStreamDelta(
            usage=LLMUsage(prompt_tokens=15, completion_tokens=8, total_tokens=23),
            done=True,
            ttft_ms=10,
            total_ms=20,
        )


def test_citation_validation_intercepts_out_of_bounds() -> None:
    chunks = [
        RetrievedChunkRef(
            index=1,
            doc_id="SF_A04.md",
            doc_hash="h1",
            score=0.9,
            expanded_text="基础月卡最多累计365天，售价30元。",
        )
    ]
    res = validate_and_extract_citations(
        "结论如下 `[1]`，上限365天 [1]，另外编造规则 [99] 与 `[88]`，折扣50%且送100点 [1]。",
        chunks,
    )
    assert res.invalid_citations == [99, 88]
    assert res.out_of_range_citations == 2
    assert [c.index for c in res.citations] == [1]
    assert "[99]" not in res.cleaned_text
    assert "`[88]`" not in res.cleaned_text
    assert "`[1]`" in res.cleaned_text
    assert res.ungrounded_numbers == ["50%", "100点"]
    assert detect_generation_refusal("现有策划文档未明确说明该字段（当前标注为待定）。") is True
    assert detect_generation_refusal("基础月卡上限为365天 [1]。") is False


@pytest.mark.asyncio
async def test_query_rewriter_skips_first_turn_and_rewrites_multi_turn() -> None:
    llm = _ScriptedLLMClient(
        generate_responses=[
            LLMResponse(
                text="基础月卡最多能累计多少天？",
                usage=LLMUsage(prompt_tokens=10, completion_tokens=6, total_tokens=16),
            )
        ]
    )
    settings = LLMAppSettings(DEEPSEEK_API_KEY="sk-test")
    factory = LLMClientFactory(settings=settings, clients={LLMProvider.DEEPSEEK: llm})
    rewriter = QueryRewriter(factory)
    cfg = factory.resolve_config(ProviderRuntimeConfig(provider=LLMProvider.DEEPSEEK))

    q1, u1 = await rewriter.rewrite("基础月卡多少钱？", [], cfg)
    assert q1 == "基础月卡多少钱？"
    assert u1.total_tokens == 0
    assert llm.generate_calls == 0

    q2, u2 = await rewriter.rewrite(
        "那它最多能累计多少天？",
        [ChatMessage(role="user", content="基础月卡多少钱？"), ChatMessage(role="assistant", content="30元")],
        cfg,
    )
    assert q2 == "基础月卡最多能累计多少天？"
    assert u2.total_tokens == 16
    assert llm.generate_calls == 1


@pytest.mark.asyncio
async def test_fast_mode_hard_refusal_zero_llm_cost_and_generation_refusal() -> None:
    low_conf_mcp = _ScriptedMCPClient(
        {
            "doc.search_game_docs": {
                "query": "跨服交易行",
                "expand_mode": "none",
                "top1_score": 0.12,
                "chunks": [{"index": 1, "doc_id": "SF_A02.md", "score": 0.12, "expanded_text": "无关"}],
            },
            "doc.search_golden_qa": {"hits": []},
        }
    )
    registry = MCPRegistry(clients={"doc_mcp": low_conf_mcp})
    await registry.connect_all(strict=True)

    llm = _ScriptedLLMClient(stream_texts=["现有策划文档未明确说明该数值，当前标注为待定。"])
    settings = LLMAppSettings(DEEPSEEK_API_KEY="sk-test", REFUSAL_TOP1_THRESHOLD=0.30)
    factory = LLMClientFactory(settings=settings, clients={LLMProvider.DEEPSEEK: llm})
    orch = ChatOrchestrator(mcp_registry=registry, llm_factory=factory, settings=settings)

    hard_resp = await orch.run(
        ChatRequest(question="跨服交易行手续费是多少？", mode=ChatMode.FAST),
        request_id="req_hard",
    )
    assert hard_resp.trace.refusal_stage == RefusalStage.RETRIEVAL
    assert llm.stream_calls == 0

    # Now mock a high-confidence retrieval where doc lacks the specific value -> generation refusal
    high_conf_mcp = _ScriptedMCPClient(
        {
            "doc.search_game_docs": {
                "query": "超频算法",
                "expand_mode": "auto",
                "top1_score": 0.88,
                "chunks": [{"index": 1, "doc_id": "SF_B02.md", "score": 0.88, "expanded_text": "超频算法"}],
            },
            "doc.search_golden_qa": {"hits": []},
        }
    )
    registry2 = MCPRegistry(clients={"doc_mcp": high_conf_mcp})
    await registry2.connect_all(strict=True)
    orch2 = ChatOrchestrator(mcp_registry=registry2, llm_factory=factory, settings=settings)

    gen_resp = await orch2.run(
        ChatRequest(question="超频算法每级减多少研究时间？", mode=ChatMode.FAST),
        request_id="req_gen",
    )
    assert gen_resp.trace.refusal_stage == RefusalStage.GENERATION
    assert llm.stream_calls == 1


@pytest.mark.asyncio
async def test_deep_mode_normal_answerable_no_supplement_no_false_refusal() -> None:
    mcp_client = _ScriptedMCPClient(
        {
            "doc.search_game_docs": {
                "expand_mode": "auto",
                "top1_score": 0.92,
                "chunks": [
                    {
                        "index": 1,
                        "doc_id": "SF_A01.md",
                        "doc_hash": "h1",
                        "parent_id": "p_gacha",
                        "heading_path": "抽卡记录",
                        "score": 0.92,
                        "expanded_text": "个人抽卡记录保存最近100次，全服播报保留24小时内。",
                    }
                ],
            },
            "doc.search_golden_qa": {"hits": []},
        }
    )
    registry = MCPRegistry(clients={"doc_mcp": mcp_client})
    await registry.connect_all(strict=True)

    llm = _ScriptedLLMClient(
        generate_responses=[
            LLMResponse(
                text='{"route":"doc_only","standalone_query":"抽卡记录保留多久？","doc_queries":["抽卡记录保留多久"],"db_intent":"","need_clarify":false,"clarify_question":""}',
                usage=LLMUsage(prompt_tokens=10, completion_tokens=5, total_tokens=15),
            ),
            LLMResponse(
                text="SUFFICIENT",
                usage=LLMUsage(prompt_tokens=20, completion_tokens=5, total_tokens=25),
            ),
        ],
        stream_texts=["个人抽卡记录保存最近100次，全服金色播报保留24小时内 [1]。"],
    )
    settings = LLMAppSettings(DEEPSEEK_API_KEY="sk-test", DEEP_MAX_SUPPLEMENT_STEPS=2)
    factory = LLMClientFactory(settings=settings, clients={LLMProvider.DEEPSEEK: llm})
    orch = ChatOrchestrator(mcp_registry=registry, llm_factory=factory, settings=settings)

    resp = await orch.run(
        ChatRequest(question="抽卡记录保留多久？", mode=ChatMode.DEEP),
        request_id="req_deep_ok",
    )
    assert resp.trace.refusal_stage == RefusalStage.NONE
    assert llm.generate_calls == 2  # 1 QueryPlanner + 1 gap-check
    assert llm.stream_calls == 1
    assert resp.trace.deep_trace is not None
    assert resp.trace.deep_trace.supplement_triggered is False
    assert resp.trace.deep_trace.stop_reason == DEEP_STOP_REASON_NO_GAP
    assert [c.index for c in resp.trace.citations] == [1]


@pytest.mark.asyncio
async def test_deep_mode_hard_refusal_skips_llm_and_supplement() -> None:
    low_conf_mcp = _ScriptedMCPClient(
        {
            "doc.search_game_docs": {
                "expand_mode": "none",
                "top1_score": 0.12,
                "chunks": [],
            },
            "doc.search_golden_qa": {"hits": []},
        }
    )
    registry = MCPRegistry(clients={"doc_mcp": low_conf_mcp})
    await registry.connect_all(strict=True)

    llm = _ScriptedLLMClient(
        generate_responses=[
            LLMResponse(
                text='{"route":"doc_only","standalone_query":"aio地图视野同步机制是什么？","doc_queries":["aio地图视野同步机制"],"db_intent":"","need_clarify":false,"clarify_question":""}',
                usage=LLMUsage(prompt_tokens=10, completion_tokens=5, total_tokens=15),
            )
        ],
        stream_texts=["不应被调用"],
    )
    settings = LLMAppSettings(DEEPSEEK_API_KEY="sk-test", REFUSAL_TOP1_THRESHOLD=0.30)
    factory = LLMClientFactory(settings=settings, clients={LLMProvider.DEEPSEEK: llm})
    orch = ChatOrchestrator(mcp_registry=registry, llm_factory=factory, settings=settings)

    resp = await orch.run(
        ChatRequest(question="aio地图视野同步机制是什么？", mode=ChatMode.DEEP),
        request_id="req_deep_hard",
    )
    assert resp.trace.refusal_stage == RefusalStage.RETRIEVAL
    assert llm.generate_calls == 1  # only QueryPlanner; gap-check & final stream skipped
    assert llm.stream_calls == 0
    assert resp.trace.deep_trace is not None
    assert resp.trace.deep_trace.stop_reason == DEEP_STOP_REASON_HARD_REFUSAL


@pytest.mark.asyncio
async def test_deep_mode_bounded_supplement_and_citation_whitelist() -> None:
    mcp_client = _ScriptedMCPClient(
        {
            "doc.search_game_docs": lambda args: {
                "expand_mode": "auto",
                "top1_score": 0.85,
                "chunks": [
                    {
                        "index": 1,
                        "doc_id": "SF_A04.md",
                        "doc_hash": "h1",
                        "parent_id": f"p_{args.get('query', '')}",
                        "heading_path": "月卡 > 价格",
                        "score": 0.85,
                        "expanded_text": f"片段内容({args.get('query', '')})：基础月卡30元/30天，最多累计365天。",
                    }
                ],
            },
            "doc.search_golden_qa": {"hits": []},
        }
    )
    registry = MCPRegistry(clients={"doc_mcp": mcp_client})
    await registry.connect_all(strict=True)

    looping_tool_responses = [
        LLMResponse(
            text='{"route":"doc_only","standalone_query":"月卡累计规则是什么？","doc_queries":["月卡累计规则"],"db_intent":"","need_clarify":false,"clarify_question":""}',
            usage=LLMUsage(prompt_tokens=10, completion_tokens=5, total_tokens=15),
        ),
        *[
            LLMResponse(
                text=f"缺少关联子系统规则{i}",
                reasoning=f"步骤{i}检索",
                tool_calls=[
                    LLMToolCall(
                        id=f"tc_{i}",
                        name="doc__search_game_docs",
                        arguments={"query": f"q{i}"},
                    )
                ],
                usage=LLMUsage(prompt_tokens=10, completion_tokens=5, total_tokens=15),
            )
            for i in range(1, 3)
        ],
    ]
    llm = _ScriptedLLMClient(
        generate_responses=looping_tool_responses,
        stream_texts=["收敛答案：最多累计365天 [1][2][3]，忽略越界 [77]。"],
    )
    settings = LLMAppSettings(DEEPSEEK_API_KEY="sk-test", DEEP_MAX_SUPPLEMENT_STEPS=2)
    factory = LLMClientFactory(settings=settings, clients={LLMProvider.DEEPSEEK: llm})
    orch = ChatOrchestrator(mcp_registry=registry, llm_factory=factory, settings=settings)

    resp = await orch.run(
        ChatRequest(question="月卡累计规则是什么？", mode=ChatMode.DEEP),
        request_id="req_deep",
    )
    assert llm.generate_calls == 3  # 1 QueryPlanner + 2 supplement rounds
    assert llm.stream_calls == 1
    assert len(resp.trace.chunks) == 3
    assert len(resp.trace.tool_calls) == 4  # 2 initial + 2 supplemental
    assert resp.trace.deep_trace is not None
    assert resp.trace.deep_trace.supplement_triggered is True
    assert resp.trace.deep_trace.supplement_steps == 2
    assert resp.trace.deep_trace.supplement_added_chunks == 2
    assert resp.trace.deep_trace.stop_reason == DEEP_STOP_REASON_MAX_STEPS
    assert resp.trace.invalid_citations == [77]
    assert resp.trace.out_of_range_citations == 1
    assert "[77]" not in resp.answer
    assert [c.index for c in resp.trace.citations] == [1, 2, 3]
    assert "收敛答案" in resp.answer


@pytest.mark.asyncio
async def test_deep_mode_stoploss_when_no_new_valid_chunks() -> None:
    mcp_client = _ScriptedMCPClient(
        {
            "doc.search_game_docs": lambda args: {
                "expand_mode": "auto",
                "top1_score": 0.88 if "主文档" in args.get("query", "") else 0.15,
                "chunks": [
                    {
                        "index": 1,
                        "doc_id": "SF_A04.md",
                        "doc_hash": "h1",
                        "parent_id": "p_same",
                        "heading_path": "月卡",
                        "score": 0.88 if "主文档" in args.get("query", "") else 0.15,
                        "expanded_text": "基础月卡30元/30天。",
                    }
                ],
            },
            "doc.search_golden_qa": {"hits": []},
        }
    )
    registry = MCPRegistry(clients={"doc_mcp": mcp_client})
    await registry.connect_all(strict=True)

    llm = _ScriptedLLMClient(
        generate_responses=[
            LLMResponse(
                text='{"route":"doc_only","standalone_query":"主文档月卡价格","doc_queries":["主文档月卡价格"],"db_intent":"","need_clarify":false,"clarify_question":""}',
                usage=LLMUsage(prompt_tokens=10, completion_tokens=5, total_tokens=15),
            ),
            LLMResponse(
                text="尝试补查关联文档",
                tool_calls=[
                    LLMToolCall(
                        id="tc_1",
                        name="doc__search_game_docs",
                        arguments={"query": "关联子系统"},
                    )
                ],
            ),
            LLMResponse(text="不应执行第二轮补查"),
        ],
        stream_texts=["基础月卡30元/30天 [1]。"],
    )
    settings = LLMAppSettings(DEEPSEEK_API_KEY="sk-test", DEEP_MAX_SUPPLEMENT_STEPS=2)
    factory = LLMClientFactory(settings=settings, clients={LLMProvider.DEEPSEEK: llm})
    orch = ChatOrchestrator(mcp_registry=registry, llm_factory=factory, settings=settings)

    resp = await orch.run(
        ChatRequest(question="主文档月卡价格", mode=ChatMode.DEEP),
        request_id="req_stoploss",
    )
    assert llm.generate_calls == 2  # 1 QueryPlanner + 1 supplement stoploss
    assert llm.stream_calls == 1
    assert resp.trace.deep_trace is not None
    assert resp.trace.deep_trace.supplement_steps == 1
    assert resp.trace.deep_trace.supplement_added_chunks == 0
    assert resp.trace.deep_trace.stop_reason == DEEP_STOP_REASON_NO_NEW_EVIDENCE


@pytest.mark.asyncio
async def test_ungrounded_numbers_triggers_metadata_and_notice() -> None:
    mcp_client = _ScriptedMCPClient(
        {
            "doc.search_game_docs": {
                "expand_mode": "auto",
                "top1_score": 0.9,
                "chunks": [
                    {
                        "index": 1,
                        "doc_id": "SF_A04.md",
                        "doc_hash": "h1",
                        "parent_id": "p1",
                        "heading_path": "月卡",
                        "score": 0.9,
                        "expanded_text": "基础月卡最多累计365天。",
                    }
                ],
            },
            "doc.search_golden_qa": {"hits": []},
        }
    )
    registry = MCPRegistry(clients={"doc_mcp": mcp_client})
    await registry.connect_all(strict=True)
    llm = _ScriptedLLMClient(stream_texts=["基础月卡最多累计365天，且返利20% [1]。"])
    settings = LLMAppSettings(DEEPSEEK_API_KEY="sk-test")
    factory = LLMClientFactory(settings=settings, clients={LLMProvider.DEEPSEEK: llm})
    orch = ChatOrchestrator(mcp_registry=registry, llm_factory=factory, settings=settings)

    resp = await orch.run(ChatRequest(question="月卡返利多少？", mode=ChatMode.FAST), request_id="req_num")
    assert resp.trace.ungrounded_numbers == ["20%"]
    assert "数值核对提示" in resp.answer
    assert "20%" in resp.answer


def test_conflict_comparison_never_triggers_semantic_refusal() -> None:
    from engine.eval.metrics import is_predicted_refusal
    from engine.orchestration.citations import detect_generation_refusal

    conflict_with_marker = (
        "体力上限存在口径冲突：\n"
        "- 文档[1]：体力上限 100\n"
        "- 文档[2]：体力上限 120\n"
        "现有文档中未找到明确的版本号来判断何者为准。\n"
        "⚠️ 存在跨文档口径冲突：以上各方文档均为当前有效记录，请与对应系统策划确认最终采用口径。"
    )
    assert detect_generation_refusal(conflict_with_marker) is False
    assert is_predicted_refusal(conflict_with_marker, RefusalStage.NONE) is False

    conflict_with_table = (
        "两份文档对扫荡规则的对比如下：\n\n"
        "| 项目 | 文档A | 文档B |\n"
        "|---|---|---|\n"
        "| 解锁条件 | 三星通关 [1] | 通关即可 [2] |\n\n"
        "此外，文档未提及是否共用冷却时间，建议与对应系统策划确认最终口径。"
    )
    assert detect_generation_refusal(conflict_with_table) is False
    assert is_predicted_refusal(conflict_with_table, RefusalStage.NONE) is False

    genuine_refusal = (
        "根据现有策划文档，未明确列出8个初始自选金色战舰的具体名称与技能文本，"
        "具体名单与技能数据均缺失。"
    )
    assert detect_generation_refusal(genuine_refusal) is True
    assert is_predicted_refusal(genuine_refusal, RefusalStage.NONE) is True

    missing_plus_conflict = (
        "针对《建筑扩充》文档中“建筑改造”前置科技的研究消耗与时间，"
        "文档仅做了描述性规划，并未配置具体数值。\n"
        "| 来源 | 研究时间 |\n|---|---|\n| 文档[1] | 区间 |\n| 文档[2] | 3天 |\n"
        "⚠️ 存在跨文档口径冲突：以上各方文档均为当前有效记录，请与对应系统策划确认最终采用口径。"
    )
    assert detect_generation_refusal(missing_plus_conflict) is True
    assert is_predicted_refusal(missing_plus_conflict, RefusalStage.NONE) is True

    example_only_refusal = (
        "结论1：指挥中心升到14级的资源数值，现有策划文档中并未提供。\n"
        "结论2：图里的数值仅为示例，不能直接当配置使用。"
    )
    assert detect_generation_refusal(example_only_refusal) is True
    assert is_predicted_refusal(example_only_refusal, RefusalStage.NONE) is True
