"""Golden QA 生成优先级仲裁、高置信度直出分流与 is_stale 过滤单测。"""
from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import pytest

from engine.config import (
    FAST_PATH_GOLDEN_QA_DIRECT,
    ChatMode,
    LLMAppSettings,
    LLMProvider,
    RefusalStage,
)
from engine.llm.base import BaseLLMClient
from engine.llm.factory import LLMClientFactory
from engine.mcp_client.base import BaseMCPClient
from engine.mcp_client.registry import MCPRegistry
from engine.orchestration.engine import ChatOrchestrator
from engine.orchestration.prompts import GAME_DOC_SYSTEM_PROMPT, format_context_prompt
from engine.schemas import (
    BoundDocRef,
    ChatRequest,
    GoldenQAHitRef,
    LLMMessage,
    LLMResponse,
    LLMStreamDelta,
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
        handler = self._handlers[tool_name]
        return handler(arguments) if callable(handler) else handler


class _CapturingLLMClient(BaseLLMClient):
    """记录收到的消息栈并返回预设流式文本的 Mock LLM 客户端。"""

    def __init__(self, stream_text: str = "每日最多购买 3 次 [G1]。") -> None:
        self.provider = LLMProvider.DEEPSEEK
        self._stream_text = stream_text
        self.generate_calls = 0
        self.stream_calls = 0
        self.captured_messages: list[list[LLMMessage]] = []

    async def generate(
        self,
        messages: list[LLMMessage],
        config: ProviderRuntimeConfig,
        tools: list[MCPToolSpec] | None = None,
    ) -> LLMResponse:
        self.generate_calls += 1
        self.captured_messages.append(messages)
        return LLMResponse(text="SUFFICIENT")

    async def stream_generate(
        self,
        messages: list[LLMMessage],
        config: ProviderRuntimeConfig,
        tools: list[MCPToolSpec] | None = None,
    ) -> AsyncIterator[LLMStreamDelta]:
        self.stream_calls += 1
        self.captured_messages.append(messages)
        yield LLMStreamDelta(text_delta=self._stream_text, ttft_ms=8)
        yield LLMStreamDelta(
            usage=LLMUsage(prompt_tokens=20, completion_tokens=10, total_tokens=30),
            done=True,
            ttft_ms=8,
            total_ms=15,
        )


def _sample_docs_payload(score: float = 0.85) -> dict[str, Any]:
    return {
        "expand_mode": "auto",
        "top1_score": score,
        "chunks": [
            {
                "index": 1,
                "doc_id": "a/SF_A02.md",
                "doc_hash": "h_shop",
                "parent_id": "p_shop",
                "heading_path": "限时礼包",
                "score": score,
                "expanded_text": "限时礼包具体限购次数暂未在正文列出。",
            }
        ],
    }


def test_format_context_prompt_places_golden_qa_at_top_with_g_labels() -> None:
    golden_hits = [
        GoldenQAHitRef(
            qa_id="gqa_001",
            question="限时礼包每日限购几次？",
            verified_answer="每日限购 3 次。",
            bound_docs=[BoundDocRef(doc_id="a/SF_A02.md", doc_hash="h_shop")],
            similarity=0.92,
        ),
        GoldenQAHitRef(
            qa_id="gqa_002",
            question="限时礼包刷新时间？",
            verified_answer="每日 05:00 刷新。",
            similarity=0.88,
        ),
    ]
    chunks = [
        RetrievedChunkRef(
            index=1,
            doc_id="a/SF_A02.md",
            doc_hash="h_shop",
            heading_path="限时礼包",
            score=0.85,
            expanded_text="正文内容",
        )
    ]
    prompt = format_context_prompt("限时礼包每日限购几次？", chunks, golden_hits)

    golden_header = "=== 【最高优先级：官方人工核定口径（Golden QA）】 ==="
    assert prompt.startswith(golden_header)
    assert "[G1]" in prompt
    assert "[G2]" in prompt
    assert prompt.index(golden_header) < prompt.index("【用户问题】") < prompt.index("【参考文档片段】")
    assert "严禁以“文档未明确说明”推翻该口径" in GAME_DOC_SYSTEM_PROMPT


@pytest.mark.asyncio
async def test_golden_qa_above_threshold_triggers_fast_path_direct_return() -> None:
    mcp_client = _ScriptedMCPClient(
        {
            "doc.search_game_docs": _sample_docs_payload(0.85),
            "doc.search_golden_qa": {
                "hits": [
                    {
                        "qa_id": "gqa_direct",
                        "question": "限时礼包每日限购几次？",
                        "verified_answer": "官方核定：限时礼包每日限购 3 次。",
                        "reasoning_note": "主策确认",
                        "bound_docs": [{"doc_id": "a/SF_A02.md", "doc_hash": "h_shop"}],
                        "similarity": 0.96,
                        "status": "active",
                        "is_stale": False,
                    }
                ]
            },
        }
    )
    registry = MCPRegistry(clients={"doc_mcp": mcp_client})
    await registry.connect_all(strict=True)

    llm = _CapturingLLMClient()
    settings = LLMAppSettings(
        DEEPSEEK_API_KEY="sk-test",
        GOLDEN_QA_DIRECT_RETURN_ENABLED=True,
        GOLDEN_QA_DIRECT_RETURN_THRESHOLD=0.95,
    )
    factory = LLMClientFactory(settings=settings, clients={LLMProvider.DEEPSEEK: llm})
    orch = ChatOrchestrator(mcp_registry=registry, llm_factory=factory, settings=settings)

    events: list[tuple[str, dict[str, Any]]] = []
    async for ev_name, payload in orch.stream(
        ChatRequest(question="限时礼包每日限购几次？", mode=ChatMode.FAST),
        request_id="req_direct",
    ):
        events.append((ev_name, payload))

    assert llm.stream_calls == 0
    assert llm.generate_calls == 0

    done_payload = dict(events[-1][1])
    assert done_payload["answer"] == "官方核定：限时礼包每日限购 3 次。 [G1]"
    assert done_payload["trace"]["fast_path"] == FAST_PATH_GOLDEN_QA_DIRECT
    assert len(done_payload["trace"]["golden_hits"]) == 1
    assert len(done_payload["trace"]["chunks"]) == 1
    assert any(ev == "status" and pl.get("fast_path") == FAST_PATH_GOLDEN_QA_DIRECT for ev, pl in events)


@pytest.mark.asyncio
async def test_golden_qa_direct_return_can_be_disabled_via_config() -> None:
    mcp_client = _ScriptedMCPClient(
        {
            "doc.search_game_docs": _sample_docs_payload(0.85),
            "doc.search_golden_qa": {
                "hits": [
                    {
                        "qa_id": "gqa_direct",
                        "question": "限时礼包每日限购几次？",
                        "verified_answer": "官方核定：每日限购 3 次。",
                        "similarity": 0.99,
                        "status": "active",
                        "is_stale": False,
                    }
                ]
            },
        }
    )
    registry = MCPRegistry(clients={"doc_mcp": mcp_client})
    await registry.connect_all(strict=True)

    llm = _CapturingLLMClient(stream_text="根据官方核定口径，每日限购 3 次 [G1]。")
    settings = LLMAppSettings(
        DEEPSEEK_API_KEY="sk-test",
        GOLDEN_QA_DIRECT_RETURN_ENABLED=False,
        GOLDEN_QA_DIRECT_RETURN_THRESHOLD=0.95,
    )
    factory = LLMClientFactory(settings=settings, clients={LLMProvider.DEEPSEEK: llm})
    orch = ChatOrchestrator(mcp_registry=registry, llm_factory=factory, settings=settings)

    resp = await orch.run(
        ChatRequest(question="限时礼包每日限购几次？", mode=ChatMode.FAST),
        request_id="req_disabled_direct",
    )
    assert llm.stream_calls == 1
    assert resp.trace.fast_path == ""
    assert "[G1]" in resp.answer


@pytest.mark.asyncio
async def test_golden_qa_below_threshold_uses_g1_arbitration_generation() -> None:
    mcp_client = _ScriptedMCPClient(
        {
            "doc.search_game_docs": _sample_docs_payload(0.85),
            "doc.search_golden_qa": {
                "hits": [
                    {
                        "qa_id": "gqa_mid",
                        "question": "限时礼包每日限购几次？",
                        "verified_answer": "每日限购 3 次。",
                        "similarity": 0.90,
                        "status": "active",
                        "is_stale": False,
                    }
                ]
            },
        }
    )
    registry = MCPRegistry(clients={"doc_mcp": mcp_client})
    await registry.connect_all(strict=True)

    llm = _CapturingLLMClient(stream_text="限时礼包每日限购 3 次 [G1]。")
    settings = LLMAppSettings(
        DEEPSEEK_API_KEY="sk-test",
        GOLDEN_QA_DIRECT_RETURN_ENABLED=True,
        GOLDEN_QA_DIRECT_RETURN_THRESHOLD=0.95,
    )
    factory = LLMClientFactory(settings=settings, clients={LLMProvider.DEEPSEEK: llm})
    orch = ChatOrchestrator(mcp_registry=registry, llm_factory=factory, settings=settings)

    resp = await orch.run(
        ChatRequest(question="限时礼包一天能买几次？", mode=ChatMode.FAST),
        request_id="req_below_thresh",
    )
    assert llm.stream_calls == 1
    assert resp.trace.fast_path == ""
    assert resp.trace.refusal_stage == RefusalStage.NONE
    assert "[G1]" in resp.answer
    assert resp.trace.out_of_range_citations == 0
    assert resp.trace.ungrounded_numbers == []

    sent_messages = llm.captured_messages[0]
    assert "=== 【最高优先级：官方人工核定口径（Golden QA）】 ===" in sent_messages[0].content
    assert sent_messages[-1].content.startswith("=== 【最高优先级：官方人工核定口径（Golden QA）】 ===")
    assert "[G1]" in sent_messages[-1].content


@pytest.mark.asyncio
async def test_stale_golden_qa_is_neither_recalled_nor_direct_returned() -> None:
    mcp_client = _ScriptedMCPClient(
        {
            "doc.search_game_docs": {
                "expand_mode": "none",
                "top1_score": 0.12,
                "chunks": [],
            },
            "doc.search_golden_qa": {
                "hits": [
                    {
                        "qa_id": "gqa_stale",
                        "question": "限时礼包每日限购几次？",
                        "verified_answer": "旧口径：每日限购 1 次。",
                        "similarity": 0.99,
                        "status": "active",
                        "is_stale": True,
                    }
                ]
            },
        }
    )
    registry = MCPRegistry(clients={"doc_mcp": mcp_client})
    await registry.connect_all(strict=True)

    llm = _CapturingLLMClient()
    settings = LLMAppSettings(
        DEEPSEEK_API_KEY="sk-test",
        REFUSAL_TOP1_THRESHOLD=0.30,
        GOLDEN_QA_DIRECT_RETURN_ENABLED=True,
        GOLDEN_QA_DIRECT_RETURN_THRESHOLD=0.95,
    )
    factory = LLMClientFactory(settings=settings, clients={LLMProvider.DEEPSEEK: llm})
    orch = ChatOrchestrator(mcp_registry=registry, llm_factory=factory, settings=settings)

    resp = await orch.run(
        ChatRequest(question="限时礼包每日限购几次？", mode=ChatMode.FAST),
        request_id="req_stale",
    )
    assert resp.trace.golden_hits == []
    assert resp.trace.fast_path == ""
    assert resp.trace.refusal_stage == RefusalStage.RETRIEVAL
    assert llm.stream_calls == 0
