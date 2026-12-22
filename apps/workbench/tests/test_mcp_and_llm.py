"""MCP Client 注册表、Schema 转换器与多模型（DeepSeek/OpenAI/Gemini）适配器单测。"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import anyio
import pytest

from engine.config import LLMAppSettings, LLMProvider
from engine.exceptions import LLMProviderError, LLMRateLimitError, MCPConnectionError, MCPToolExecutionError
from engine.llm.factory import LLMClientFactory
from engine.llm.gemini_client import GeminiClient
from engine.llm.openai_compat import DeepSeekClient, OpenAIClient
import engine.mcp_client.http_client as http_client_module
from engine.mcp_client.base import BaseMCPClient
from engine.mcp_client.http_client import StreamableHTTPMCPClient
from engine.mcp_client.registry import MCPRegistry
from engine.mcp_client.schema_converter import (
    denormalize_tool_name,
    mcp_tools_to_gemini,
    mcp_tools_to_openai,
    normalize_tool_name,
    sanitize_json_schema,
)
from engine.schemas import LLMMessage, LLMToolCall, MCPServerConfig, MCPToolSpec, ProviderRuntimeConfig


class FakeMCPClient(BaseMCPClient):
    """用于单测的的内存 Mock MCP Client。"""

    def __init__(self, server_name: str, domain: str, tools: list[MCPToolSpec]) -> None:
        self.server_name = server_name
        self.domain = domain
        self._tools = tools
        self.connected = False
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def connect(self) -> None:
        self.connected = True

    async def close(self) -> None:
        self.connected = False

    async def health_check(self) -> bool:
        return self.connected

    async def list_tools(self) -> list[MCPToolSpec]:
        return list(self._tools)

    async def call_tool(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((tool_name, arguments))
        return {"tool": tool_name, "arguments": arguments, "ok": True}


def test_schema_converter_normalizes_and_sanitizes() -> None:
    tool = MCPToolSpec(
        server_name="doc_mcp",
        domain="doc",
        name="doc.search_game_docs",
        description="检索策划文档",
        input_schema={
            "$schema": "http://json-schema.org/draft-07/schema#",
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "query": {"type": "string", "default": ""},
                "top_k": {"type": "integer", "default": 5},
            },
            "required": ["query"],
        },
    )
    assert normalize_tool_name(tool.name) == "doc__search_game_docs"
    assert denormalize_tool_name("doc__search_game_docs", {tool.name}) == tool.name

    sanitized = sanitize_json_schema(tool.input_schema)
    assert "$schema" not in sanitized
    assert "additionalProperties" not in sanitized
    assert "default" not in sanitized["properties"]["query"]

    openai_tools = mcp_tools_to_openai([tool])
    assert openai_tools[0]["function"]["name"] == "doc__search_game_docs"
    gemini_tools = mcp_tools_to_gemini([tool])
    assert gemini_tools[0].function_declarations[0].name == "doc__search_game_docs"


@pytest.mark.asyncio
async def test_mcp_registry_discover_and_route_tool_call() -> None:
    spec = MCPToolSpec(
        server_name="doc_mcp",
        domain="doc",
        name="doc.search_game_docs",
        description="Search docs",
        input_schema={"type": "object", "properties": {"query": {"type": "string"}}},
    )
    fake_client = FakeMCPClient("doc_mcp", "doc", [spec])
    registry = MCPRegistry(clients={"doc_mcp": fake_client})

    statuses = await registry.connect_all(strict=True)
    assert statuses == {"doc_mcp": True}
    assert len(registry.list_tools()) == 1

    res = await registry.call_tool("doc__search_game_docs", {"query": "星港补给包"})
    assert res["tool"] == "doc.search_game_docs"
    assert fake_client.calls == [("doc.search_game_docs", {"query": "星港补给包"})]

    with pytest.raises(MCPToolExecutionError):
        await registry.call_tool("unknown.tool", {})

    await registry.close_all()
    assert await fake_client.health_check() is False


class _FakeAsyncStream:
    def __init__(self, chunks: list[Any]) -> None:
        self._chunks = list(chunks)
        self._idx = 0

    def __aiter__(self) -> _FakeAsyncStream:
        return self

    async def __anext__(self) -> Any:
        if self._idx >= len(self._chunks):
            raise StopAsyncIteration
        item = self._chunks[self._idx]
        self._idx += 1
        return item


class _FakeOpenAISDK:
    def __init__(self, response: Any = None, stream_chunks: list[Any] | None = None, err: Exception | None = None) -> None:
        self._response = response
        self._stream_chunks = stream_chunks or []
        self._err = err
        self.last_kwargs: dict[str, Any] = {}
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    async def __aenter__(self) -> _FakeOpenAISDK:
        return self

    async def __aexit__(self, *_args: Any) -> None:
        return None

    async def close(self) -> None:
        return None

    async def _create(self, **kwargs: Any) -> Any:
        self.last_kwargs = kwargs
        if self._err is not None:
            raise self._err
        if kwargs.get("stream"):
            return _FakeAsyncStream(self._stream_chunks)
        return self._response


@pytest.mark.asyncio
async def test_deepseek_generate_and_stream_with_reasoning_and_tool_calls() -> None:
    non_stream_resp = SimpleNamespace(
        choices=[
            SimpleNamespace(
                finish_reason="tool_calls",
                message=SimpleNamespace(
                    content="结论如下 [1]",
                    reasoning_content="先查文档",
                    tool_calls=[
                        SimpleNamespace(
                            id="call_1",
                            function=SimpleNamespace(
                                name="doc__search_game_docs",
                                arguments='{"query": "月卡"}',
                            ),
                        )
                    ],
                ),
            )
        ],
        usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5, total_tokens=15),
    )
    sdk = _FakeOpenAISDK(response=non_stream_resp)
    ds_client = DeepSeekClient(client_factory=lambda _k, _u, _t: sdk)
    cfg = ProviderRuntimeConfig(provider=LLMProvider.DEEPSEEK, model="deepseek-reasoner", api_key="sk-test")

    tool = MCPToolSpec(server_name="doc_mcp", domain="doc", name="doc.search_game_docs")
    res = await ds_client.generate([LLMMessage(role="user", content="月卡上限？")], cfg, tools=[tool])
    assert res.text == "结论如下 [1]"
    assert res.reasoning == "先查文档"
    assert res.tool_calls[0].name == "doc__search_game_docs"
    assert res.tool_calls[0].arguments == {"query": "月卡"}
    assert res.usage.total_tokens == 15

    stream_chunks = [
        SimpleNamespace(
            choices=[SimpleNamespace(delta=SimpleNamespace(content=None, reasoning_content="推理中", tool_calls=None))],
            usage=None,
        ),
        SimpleNamespace(
            choices=[
                SimpleNamespace(
                    delta=SimpleNamespace(
                        content="365天 [1]",
                        reasoning_content=None,
                        tool_calls=[
                            SimpleNamespace(
                                index=0,
                                id="call_s1",
                                function=SimpleNamespace(name="doc__search_game_docs", arguments='{"query":"月卡"}'),
                            )
                        ],
                    )
                )
            ],
            usage=SimpleNamespace(prompt_tokens=12, completion_tokens=6, total_tokens=18),
        ),
    ]
    stream_sdk = _FakeOpenAISDK(stream_chunks=stream_chunks)
    ds_stream_client = DeepSeekClient(client_factory=lambda _k, _u, _t: stream_sdk)
    deltas = [
        d async for d in ds_stream_client.stream_generate([LLMMessage(role="user", content="月卡")], cfg)
    ]
    assert "".join(d.reasoning_delta for d in deltas) == "推理中"
    assert "".join(d.text_delta for d in deltas) == "365天 [1]"
    assert deltas[-1].done is True
    assert deltas[-1].tool_calls[0].name == "doc__search_game_docs"
    assert deltas[-1].usage is not None and deltas[-1].usage.total_tokens == 18


@pytest.mark.asyncio
async def test_openai_client_missing_key_and_rate_limit_mapping(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _no_sleep(_sec: float) -> None:
        return None

    monkeypatch.setattr("engine.llm.base.asyncio.sleep", _no_sleep)
    client = OpenAIClient()
    with pytest.raises(LLMProviderError):
        await client.generate(
            [LLMMessage(role="user", content="hi")],
            ProviderRuntimeConfig(provider=LLMProvider.OPENAI, model="gpt-4o-mini", api_key=""),
        )

    class _RateLimitError(Exception):
        status_code = 429

    err_sdk = _FakeOpenAISDK(err=_RateLimitError("too many requests"))
    rate_client = OpenAIClient(client_factory=lambda _k, _u, _t: err_sdk)
    with pytest.raises(LLMRateLimitError):
        await rate_client.generate(
            [LLMMessage(role="user", content="hi")],
            ProviderRuntimeConfig(provider=LLMProvider.OPENAI, model="gpt-4o-mini", api_key="sk-test"),
        )


@pytest.mark.asyncio
async def test_gemini_client_generate_and_stream_and_factory_fallback() -> None:
    non_stream_raw = SimpleNamespace(
        candidates=[
            SimpleNamespace(
                finish_reason="STOP",
                content=SimpleNamespace(
                    parts=[
                        SimpleNamespace(text="内部思考", thought=True, function_call=None),
                        SimpleNamespace(text="Gemini 回答 [1]", thought=False, function_call=None),
                        SimpleNamespace(
                            text=None,
                            thought=False,
                            function_call=SimpleNamespace(name="doc__search_game_docs", args={"query": "VIP"}),
                        ),
                    ]
                ),
            )
        ],
        usage_metadata=SimpleNamespace(prompt_token_count=20, candidates_token_count=8, total_token_count=28),
    )
    stream_chunks = [
        SimpleNamespace(
            candidates=[
                SimpleNamespace(
                    finish_reason=None,
                    content=SimpleNamespace(parts=[SimpleNamespace(text="思考", thought=True, function_call=None)]),
                )
            ],
            usage_metadata=None,
        ),
        SimpleNamespace(
            candidates=[
                SimpleNamespace(
                    finish_reason="STOP",
                    content=SimpleNamespace(parts=[SimpleNamespace(text="正文", thought=False, function_call=None)]),
                )
            ],
            usage_metadata=SimpleNamespace(prompt_token_count=9, candidates_token_count=4, total_token_count=13),
        ),
    ]

    async def _gen_content(**_kwargs: Any) -> Any:
        return non_stream_raw

    async def _gen_stream(**_kwargs: Any) -> Any:
        return _FakeAsyncStream(stream_chunks)

    fake_gemini_sdk = SimpleNamespace(
        aio=SimpleNamespace(
            models=SimpleNamespace(
                generate_content=_gen_content,
                generate_content_stream=_gen_stream,
            )
        )
    )
    g_client = GeminiClient(client_factory=lambda _k, _u, _t: fake_gemini_sdk)
    cfg = ProviderRuntimeConfig(provider=LLMProvider.GEMINI, model="gemini-2.5-flash", api_key="gem-key")

    resp = await g_client.generate(
        [
            LLMMessage(role="system", content="系统提示"),
            LLMMessage(role="user", content="VIP10 特权？"),
            LLMMessage(
                role="assistant",
                content="",
                tool_calls=[LLMToolCall(id="1", name="doc__search_game_docs", arguments={"query": "VIP10"})],
            ),
            LLMMessage(role="tool", name="doc__search_game_docs", tool_call_id="1", content='{"ok": true}'),
        ],
        cfg,
    )
    assert resp.text == "Gemini 回答 [1]"
    assert resp.reasoning == "内部思考"
    assert resp.tool_calls[0].name == "doc__search_game_docs"
    assert resp.usage.total_tokens == 28

    stream_deltas = [d async for d in g_client.stream_generate([LLMMessage(role="user", content="VIP")], cfg)]
    assert "".join(d.reasoning_delta for d in stream_deltas) == "思考"
    assert "".join(d.text_delta for d in stream_deltas) == "正文"
    assert stream_deltas[-1].done is True
    assert stream_deltas[-1].usage is not None and stream_deltas[-1].usage.total_tokens == 13

    settings = LLMAppSettings(DEEPSEEK_API_KEY="env-ds-key", GEMINI_API_KEY="env-gem-key")
    factory = LLMClientFactory(settings=settings)
    resolved = factory.resolve_config(ProviderRuntimeConfig(provider=LLMProvider.GEMINI))
    assert resolved.api_key == "env-gem-key"
    assert resolved.model == settings.gemini_default_model


class _TaskBoundContext:
    """带 anyio 任务组的上下文替身：进入与退出必须在同一任务，否则抛出与线上一致的 RuntimeError。"""

    def __init__(self, events: list[str], name: str, value: Any = None) -> None:
        self._events = events
        self._name = name
        self._value = value
        self._task_group: Any = None

    async def __aenter__(self) -> Any:
        self._task_group = anyio.create_task_group()
        await self._task_group.__aenter__()
        self._events.append(f"enter:{self._name}")
        return self._value if self._value is not None else self

    async def __aexit__(self, *exc_info: Any) -> None:
        await self._task_group.__aexit__(*exc_info)
        self._events.append(f"exit:{self._name}")


def _patch_session_contexts(monkeypatch: pytest.MonkeyPatch, events: list[str], session: Any) -> None:
    """用任务绑定替身替换 HTTP 客户端、传输层与 ClientSession 三个异步上下文。"""
    monkeypatch.setattr(
        http_client_module.httpx, "AsyncClient", lambda **_: _TaskBoundContext(events, "http")
    )
    monkeypatch.setattr(
        http_client_module,
        "streamable_http_client",
        lambda *_args, **_kwargs: _TaskBoundContext(events, "transport", value=(object(), object())),
    )
    monkeypatch.setattr(
        http_client_module, "ClientSession", lambda *_args: _TaskBoundContext(events, "session", value=session)
    )


def _build_http_client(timeout_sec: float = 30.0) -> StreamableHTTPMCPClient:
    return StreamableHTTPMCPClient(
        MCPServerConfig(
            name="doc_mcp",
            domain="doc",
            transport="streamable_http",
            url="http://127.0.0.1:8790/mcp",
            enabled=True,
            timeout_sec=timeout_sec,
        )
    )


@pytest.mark.asyncio
async def test_streamable_client_closes_session_from_other_task(monkeypatch: pytest.MonkeyPatch) -> None:
    events: list[str] = []
    session = SimpleNamespace(
        initialize=_async_noop, list_tools=_async_empty_tools, call_tool=_async_empty_result
    )
    _patch_session_contexts(monkeypatch, events, session)
    client = _build_http_client()

    await asyncio.create_task(client.connect())
    assert await asyncio.create_task(client.list_tools()) == []
    # 回归：会话在任务 A 建立、在任务 B 关闭，曾抛出 "Attempted to exit cancel scope in a different task"
    await asyncio.create_task(client.close())
    assert events == [
        "enter:http", "enter:transport", "enter:session", "exit:session", "exit:transport", "exit:http",
    ]

    events.clear()
    await asyncio.create_task(client.connect())
    await client.close()
    assert events.count("enter:session") == 1 and events.count("exit:session") == 1


@pytest.mark.asyncio
async def test_streamable_client_reports_connect_failure_and_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    events: list[str] = []
    session = SimpleNamespace(
        initialize=_async_noop, list_tools=_async_empty_tools, call_tool=_async_empty_result
    )
    _patch_session_contexts(monkeypatch, events, session)
    monkeypatch.setattr(
        http_client_module,
        "streamable_http_client",
        lambda *_args, **_kwargs: _RaiseOnEnter(OSError("refused")),
    )
    client = _build_http_client()

    with pytest.raises(MCPConnectionError, match="refused"):
        await asyncio.create_task(client.connect())
    assert events == ["enter:http", "exit:http"]

    _patch_session_contexts(monkeypatch, events, session)
    await client.connect()
    assert events[-1] == "enter:session"


class _RaiseOnEnter:
    """进入时抛出指定异常的上下文替身。"""

    def __init__(self, error: Exception) -> None:
        self._error = error

    async def __aenter__(self) -> Any:
        raise self._error

    async def __aexit__(self, *exc_info: Any) -> None:
        return None


async def _async_noop() -> None:
    return None


async def _async_empty_tools() -> Any:
    return SimpleNamespace(tools=[])


async def _async_empty_result(*_args: Any, **_kwargs: Any) -> Any:
    return SimpleNamespace(is_error=False, content=[], structured_content={})
