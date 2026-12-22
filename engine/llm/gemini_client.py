"""Google Gemini 原生 google-genai 异步适配器。"""
from __future__ import annotations

import logging
import time
from collections.abc import AsyncIterator, Callable
from typing import Any

from google import genai
from google.genai import types as genai_types

from engine.config import MS_PER_SECOND, LLMProvider
from engine.exceptions import LLMProviderError
from engine.llm.base import (
    BaseLLMClient,
    call_with_retry,
    elapsed_ms,
    map_llm_exception,
    resolve_timeout_sec,
)
from engine.mcp_client.schema_converter import mcp_tools_to_gemini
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
GeminiClientFactory = Callable[[str, str, float], Any]


def _default_gemini_factory(api_key: str, base_url: str, timeout_sec: float) -> genai.Client:
    """构造原生 google.genai.Client 并显式配置毫秒级超时。"""
    http_opts_kwargs: dict[str, Any] = {"timeout": int(timeout_sec * MS_PER_SECOND)}
    if base_url.strip():
        http_opts_kwargs["base_url"] = base_url.strip()
    return genai.Client(api_key=api_key, http_options=genai_types.HttpOptions(**http_opts_kwargs))


def _build_gemini_contents(
    messages: list[LLMMessage],
) -> tuple[str | None, list[genai_types.Content]]:
    """拆出 system_instruction 并构造 Gemini Content 列表。"""
    system_parts: list[str] = []
    contents: list[genai_types.Content] = []
    for msg in messages:
        if msg.role == "system":
            if msg.content:
                system_parts.append(msg.content)
            continue
        if msg.role == "assistant":
            contents.append(_assistant_msg_to_content(msg))
        elif msg.role == "tool":
            contents.append(_tool_msg_to_content(msg))
        else:
            contents.append(
                genai_types.Content(
                    role="user",
                    parts=[genai_types.Part.from_text(text=msg.content)],
                )
            )
    system_instruction = "\n\n".join(system_parts) if system_parts else None
    return system_instruction, contents


def _assistant_msg_to_content(msg: LLMMessage) -> genai_types.Content:
    """将 assistant 消息（含工具调用）转为 Gemini model Content。"""
    parts: list[genai_types.Part] = []
    if msg.content:
        parts.append(genai_types.Part.from_text(text=msg.content))
    for tc in msg.tool_calls:
        parts.append(genai_types.Part.from_function_call(name=tc.name, args=dict(tc.arguments)))
    if not parts:
        parts.append(genai_types.Part.from_text(text=""))
    return genai_types.Content(role="model", parts=parts)


def _tool_msg_to_content(msg: LLMMessage) -> genai_types.Content:
    """将 tool 执行结果消息转为 Gemini function_response Content。"""
    import json

    try:
        parsed = json.loads(msg.content) if msg.content else {}
    except json.JSONDecodeError:
        parsed = {"result": msg.content}
    response_dict = parsed if isinstance(parsed, dict) else {"result": parsed}
    tool_name = msg.name or "tool"
    return genai_types.Content(
        role="user",
        parts=[genai_types.Part.from_function_response(name=tool_name, response=response_dict)],
    )


def _extract_gemini_usage(usage_meta: Any) -> LLMUsage:
    """提取 Gemini usage_metadata。"""
    if usage_meta is None:
        return LLMUsage()
    prompt_t = int(getattr(usage_meta, "prompt_token_count", 0) or 0)
    comp_t = int(getattr(usage_meta, "candidates_token_count", 0) or 0)
    total_t = int(getattr(usage_meta, "total_token_count", 0) or (prompt_t + comp_t))
    return LLMUsage(prompt_tokens=prompt_t, completion_tokens=comp_t, total_tokens=total_t)


def _extract_parts_from_response(
    response: Any,
    tool_seq_start: int = 0,
) -> tuple[str, str, list[LLMToolCall], str]:
    """从 Gemini 响应/分片提取正文、思考文本、工具调用和结束原因。"""
    text_parts: list[str] = []
    thought_parts: list[str] = []
    tool_calls: list[LLMToolCall] = []
    finish_reason = ""

    candidates = getattr(response, "candidates", None) or []
    if not candidates:
        return "", "", [], ""
    cand = candidates[0]
    if getattr(cand, "finish_reason", None) is not None:
        finish_reason = str(cand.finish_reason)
    content = getattr(cand, "content", None)
    for idx, part in enumerate(getattr(content, "parts", None) or []):
        fc = getattr(part, "function_call", None)
        if fc is not None:
            tool_calls.append(
                LLMToolCall(
                    id=f"gemini_call_{tool_seq_start + idx}",
                    name=str(getattr(fc, "name", "") or ""),
                    arguments=dict(getattr(fc, "args", None) or {}),
                )
            )
            continue
        p_text = getattr(part, "text", None)
        if isinstance(p_text, str) and p_text:
            if getattr(part, "thought", False):
                thought_parts.append(p_text)
            else:
                text_parts.append(p_text)
    return "".join(text_parts), "".join(thought_parts), tool_calls, finish_reason


class GeminiClient(BaseLLMClient):
    """Google Gemini 原生异步适配器（支持 system_instruction、流式与 Tool Calling）。"""

    def __init__(self, client_factory: GeminiClientFactory | None = None) -> None:
        self.provider = LLMProvider.GEMINI
        self._client_factory = client_factory or _default_gemini_factory

    def _create_sdk_client(self, config: ProviderRuntimeConfig) -> Any:
        """校验密钥并构造 google.genai Client。"""
        if not config.api_key:
            raise LLMProviderError(
                "gemini 缺少 API Key，请在请求或环境变量中配置",
                provider=self.provider.value,
                status_code=400,
            )
        return self._client_factory(config.api_key, config.base_url, resolve_timeout_sec(config))

    def _build_gen_config(
        self,
        system_instruction: str | None,
        config: ProviderRuntimeConfig,
        tools: list[MCPToolSpec] | None,
    ) -> genai_types.GenerateContentConfig:
        """构建 GenerateContentConfig。"""
        kwargs: dict[str, Any] = {
            "temperature": config.temperature,
            "max_output_tokens": config.max_tokens,
        }
        if system_instruction:
            kwargs["system_instruction"] = system_instruction
        if tools:
            kwargs["tools"] = mcp_tools_to_gemini(tools)
        return genai_types.GenerateContentConfig(**kwargs)

    async def generate(
        self,
        messages: list[LLMMessage],
        config: ProviderRuntimeConfig,
        tools: list[MCPToolSpec] | None = None,
    ) -> LLMResponse:
        """非流式调用 Gemini（含指数退避重试）。"""
        start_perf = time.perf_counter()
        system_instruction, contents = _build_gemini_contents(messages)
        gen_config = self._build_gen_config(system_instruction, config, tools)
        client = self._create_sdk_client(config)

        raw = await call_with_retry(
            lambda: client.aio.models.generate_content(
                model=config.model,
                contents=contents,
                config=gen_config,
            ),
            provider=self.provider.value,
        )
        total = elapsed_ms(start_perf)
        text, reasoning, tool_calls, finish_reason = _extract_parts_from_response(raw)
        usage = _extract_gemini_usage(getattr(raw, "usage_metadata", None))
        return LLMResponse(
            text=text,
            reasoning=reasoning,
            tool_calls=tool_calls,
            usage=usage,
            ttft_ms=total,
            total_ms=total,
            finish_reason=finish_reason,
        )

    async def stream_generate(
        self,
        messages: list[LLMMessage],
        config: ProviderRuntimeConfig,
        tools: list[MCPToolSpec] | None = None,
    ) -> AsyncIterator[LLMStreamDelta]:
        """流式调用 Gemini（首包建连阶段支持重试）。"""
        start_perf = time.perf_counter()
        system_instruction, contents = _build_gemini_contents(messages)
        gen_config = self._build_gen_config(system_instruction, config, tools)
        client = self._create_sdk_client(config)

        try:
            stream = await call_with_retry(
                lambda: client.aio.models.generate_content_stream(
                    model=config.model,
                    contents=contents,
                    config=gen_config,
                ),
                provider=self.provider.value,
            )
            async for delta in self._consume_stream(stream, start_perf):
                yield delta
        except Exception as exc:
            raise map_llm_exception(exc, self.provider.value) from exc

    async def _consume_stream(
        self,
        stream: Any,
        start_perf: float,
    ) -> AsyncIterator[LLMStreamDelta]:
        """消费 Gemini 异步分片流并汇总 Tool Calls 与 Usage。"""
        ttft_ms: int | None = None
        usage = LLMUsage()
        collected_tools: list[LLMToolCall] = []

        async for chunk in stream:
            chunk_usage = getattr(chunk, "usage_metadata", None)
            if chunk_usage is not None:
                usage = _extract_gemini_usage(chunk_usage)
            text, reasoning, chunk_tools, _ = _extract_parts_from_response(
                chunk,
                tool_seq_start=len(collected_tools),
            )
            if chunk_tools:
                collected_tools.extend(chunk_tools)
            if ttft_ms is None and (text or reasoning or chunk_tools):
                ttft_ms = elapsed_ms(start_perf)
            if text or reasoning:
                yield LLMStreamDelta(
                    text_delta=text,
                    reasoning_delta=reasoning,
                    ttft_ms=ttft_ms,
                )

        yield LLMStreamDelta(
            tool_calls=collected_tools,
            usage=usage,
            done=True,
            ttft_ms=ttft_ms or elapsed_ms(start_perf),
            total_ms=elapsed_ms(start_perf),
        )
