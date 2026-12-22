"""DeepSeek 与 OpenAI（及 OpenAI 兼容网关）异步适配器。"""
from __future__ import annotations

import logging
import time
from collections.abc import AsyncIterator, Callable
from typing import Any

from openai import AsyncOpenAI

from engine.config import DEFAULT_DEEPSEEK_BASE_URL, DEFAULT_OPENAI_BASE_URL, LLMProvider
from engine.exceptions import LLMProviderError
from engine.llm.base import (
    BaseLLMClient,
    call_with_retry,
    elapsed_ms,
    map_llm_exception,
    resolve_timeout_sec,
    safe_parse_json_dict,
)
from engine.mcp_client.schema_converter import mcp_tools_to_openai
from engine.schemas import (
    LLMMessage,
    LLMResponse,
    LLMStreamDelta,
    LLMToolCall,
    LLMUsage,
    MCPToolSpec,
    ProviderRuntimeConfig,
)

logger = logging.getLogger(__name__)
OpenAIClientFactory = Callable[[str, str | None, float], Any]


def _default_openai_factory(api_key: str, base_url: str | None, timeout: float) -> AsyncOpenAI:
    """创建原生 AsyncOpenAI 客户端（显式关闭内置重试，由领域层统一退避）。"""
    return AsyncOpenAI(api_key=api_key, base_url=base_url, timeout=timeout, max_retries=0)


def _extract_reasoning_text(obj: Any) -> str:
    """安全提取 deepseek-reasoner 等模型的 reasoning_content 字段。"""
    direct = getattr(obj, "reasoning_content", None)
    if isinstance(direct, str) and direct:
        return direct
    extra = getattr(obj, "model_extra", None)
    if isinstance(extra, dict):
        val = extra.get("reasoning_content")
        if isinstance(val, str) and val:
            return val
    return ""


def _to_openai_messages(messages: list[LLMMessage]) -> list[dict[str, Any]]:
    """将统一 LLMMessage 列表转换为 OpenAI Chat Completions 消息数组。"""
    converted: list[dict[str, Any]] = []
    for msg in messages:
        payload: dict[str, Any] = {"role": msg.role, "content": msg.content}
        if msg.role == "tool":
            payload["tool_call_id"] = msg.tool_call_id
            if msg.name:
                payload["name"] = msg.name
        elif msg.role == "assistant" and msg.tool_calls:
            payload["tool_calls"] = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {
                        "name": tc.name,
                        "arguments": _dumps_args(tc.arguments),
                    },
                }
                for tc in msg.tool_calls
            ]
        converted.append(payload)
    return converted


def _dumps_args(arguments: dict[str, Any]) -> str:
    """序列化工具参数字典。"""
    import json

    return json.dumps(arguments, ensure_ascii=False)


def _extract_usage(raw_usage: Any) -> LLMUsage:
    """提取 Token 统计信息。"""
    if raw_usage is None:
        return LLMUsage()
    return LLMUsage(
        prompt_tokens=int(getattr(raw_usage, "prompt_tokens", 0) or 0),
        completion_tokens=int(getattr(raw_usage, "completion_tokens", 0) or 0),
        total_tokens=int(getattr(raw_usage, "total_tokens", 0) or 0),
    )


def _parse_non_stream_tool_calls(message: Any) -> list[LLMToolCall]:
    """解析非流式响应中的工具调用列表。"""
    calls: list[LLMToolCall] = []
    for tc in getattr(message, "tool_calls", None) or []:
        func = getattr(tc, "function", None)
        calls.append(
            LLMToolCall(
                id=str(getattr(tc, "id", "") or ""),
                name=str(getattr(func, "name", "") or ""),
                arguments=safe_parse_json_dict(getattr(func, "arguments", "")),
            )
        )
    return calls


class OpenAICompatClient(BaseLLMClient):
    """基于 openai.AsyncOpenAI 的通用异步适配器（供 DeepSeek 与 OpenAI 复用）。"""

    def __init__(
        self,
        provider: LLMProvider,
        default_base_url: str,
        client_factory: OpenAIClientFactory | None = None,
    ) -> None:
        self.provider = provider
        self._default_base_url = default_base_url
        self._client_factory = client_factory or _default_openai_factory

    def _build_kwargs(
        self,
        messages: list[LLMMessage],
        config: ProviderRuntimeConfig,
        tools: list[MCPToolSpec] | None,
        stream: bool,
    ) -> dict[str, Any]:
        """组装 Chat Completions 请求参数。"""
        kwargs: dict[str, Any] = {
            "model": config.model,
            "messages": _to_openai_messages(messages),
            "temperature": config.temperature,
            "max_tokens": config.max_tokens,
            "stream": stream,
        }
        if stream:
            kwargs["stream_options"] = {"include_usage": True}
        if tools:
            kwargs["tools"] = mcp_tools_to_openai(tools)
        return kwargs

    def _create_sdk_client(self, config: ProviderRuntimeConfig) -> Any:
        """校验密钥并构造 AsyncOpenAI 实例。"""
        if not config.api_key:
            raise LLMProviderError(
                f"{self.provider.value} 缺少 API Key，请在请求或环境变量中配置",
                provider=self.provider.value,
                status_code=400,
            )
        base_url = config.base_url.strip() or self._default_base_url
        return self._client_factory(config.api_key, base_url, resolve_timeout_sec(config))

    async def generate(
        self,
        messages: list[LLMMessage],
        config: ProviderRuntimeConfig,
        tools: list[MCPToolSpec] | None = None,
    ) -> LLMResponse:
        """执行非流式请求（含 429/5xx 指数退避重试）。"""
        start_perf = time.perf_counter()
        kwargs = self._build_kwargs(messages, config, tools, stream=False)

        async def _invoke() -> Any:
            async with self._create_sdk_client(config) as client:
                return await client.chat.completions.create(**kwargs)

        raw = await call_with_retry(_invoke, provider=self.provider.value)
        total = elapsed_ms(start_perf)
        choice = raw.choices[0] if getattr(raw, "choices", None) else None
        message = getattr(choice, "message", None)
        usage = _extract_usage(getattr(raw, "usage", None))
        return LLMResponse(
            text=(getattr(message, "content", None) or "") if message else "",
            reasoning=_extract_reasoning_text(message) if message else "",
            tool_calls=_parse_non_stream_tool_calls(message) if message else [],
            usage=usage,
            ttft_ms=total,
            total_ms=total,
            finish_reason=str(getattr(choice, "finish_reason", "") or ""),
        )

    async def stream_generate(
        self,
        messages: list[LLMMessage],
        config: ProviderRuntimeConfig,
        tools: list[MCPToolSpec] | None = None,
    ) -> AsyncIterator[LLMStreamDelta]:
        """执行流式请求；仅在首包前重试，透传 reasoning_delta 与 text_delta。"""
        start_perf = time.perf_counter()
        kwargs = self._build_kwargs(messages, config, tools, stream=True)
        client = self._create_sdk_client(config)
        try:
            stream = await call_with_retry(
                lambda: client.chat.completions.create(**kwargs),
                provider=self.provider.value,
            )
            async for delta in self._consume_stream(stream, start_perf):
                yield delta
        except Exception as exc:
            raise map_llm_exception(exc, self.provider.value) from exc
        finally:
            await client.close()

    async def _consume_stream(
        self,
        stream: Any,
        start_perf: float,
    ) -> AsyncIterator[LLMStreamDelta]:
        """消费 SSE 流并聚合工具调用分片。"""
        ttft_ms: int | None = None
        usage = LLMUsage()
        tool_acc: dict[int, dict[str, str]] = {}

        async for chunk in stream:
            chunk_usage = getattr(chunk, "usage", None)
            if chunk_usage is not None:
                usage = _extract_usage(chunk_usage)
            choices = getattr(chunk, "choices", None) or []
            if not choices:
                continue
            delta = getattr(choices[0], "delta", None)
            if delta is None:
                continue
            text_delta = getattr(delta, "content", None) or ""
            reasoning_delta = _extract_reasoning_text(delta)
            _accumulate_stream_tools(delta, tool_acc)
            if ttft_ms is None and (text_delta or reasoning_delta or tool_acc):
                ttft_ms = elapsed_ms(start_perf)
            if text_delta or reasoning_delta:
                yield LLMStreamDelta(
                    text_delta=text_delta,
                    reasoning_delta=reasoning_delta,
                    ttft_ms=ttft_ms,
                )

        parsed_tools = _finalize_stream_tools(tool_acc)
        yield LLMStreamDelta(
            tool_calls=parsed_tools,
            usage=usage,
            done=True,
            ttft_ms=ttft_ms or elapsed_ms(start_perf),
            total_ms=elapsed_ms(start_perf),
        )


def _accumulate_stream_tools(delta: Any, acc: dict[int, dict[str, str]]) -> None:
    """增量拼接流式返回的 function tool_calls 分片。"""
    for tc in getattr(delta, "tool_calls", None) or []:
        idx = int(getattr(tc, "index", 0) or 0)
        slot = acc.setdefault(idx, {"id": "", "name": "", "arguments": ""})
        tc_id = getattr(tc, "id", None)
        if tc_id:
            slot["id"] = str(tc_id)
        func = getattr(tc, "function", None)
        if func is not None:
            if getattr(func, "name", None):
                slot["name"] += str(func.name)
            if getattr(func, "arguments", None):
                slot["arguments"] += str(func.arguments)


def _finalize_stream_tools(acc: dict[int, dict[str, str]]) -> list[LLMToolCall]:
    """将聚合后的工具调用分片转换为 LLMToolCall 列表。"""
    calls: list[LLMToolCall] = []
    for idx in sorted(acc.keys()):
        slot = acc[idx]
        if not slot["name"]:
            continue
        calls.append(
            LLMToolCall(
                id=slot["id"] or f"call_{idx}",
                name=slot["name"],
                arguments=safe_parse_json_dict(slot["arguments"]),
            )
        )
    return calls


class DeepSeekClient(OpenAICompatClient):
    """DeepSeek 原生兼容适配器（支持 deepseek-chat 与 deepseek-reasoner）。"""

    def __init__(self, client_factory: OpenAIClientFactory | None = None) -> None:
        super().__init__(
            provider=LLMProvider.DEEPSEEK,
            default_base_url=DEFAULT_DEEPSEEK_BASE_URL,
            client_factory=client_factory,
        )


class OpenAIClient(OpenAICompatClient):
    """OpenAI 原生及兼容网关异步适配器。"""

    def __init__(self, client_factory: OpenAIClientFactory | None = None) -> None:
        super().__init__(
            provider=LLMProvider.OPENAI,
            default_base_url=DEFAULT_OPENAI_BASE_URL,
            client_factory=client_factory,
        )
