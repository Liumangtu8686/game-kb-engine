"""LLM Provider 抽象基类、重试策略与统一异常映射。"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any, TypeVar

from engine.config import (
    DEFAULT_LLM_TIMEOUT_SEC,
    DEFAULT_RETRY_BASE_DELAY_SEC,
    DEFAULT_RETRY_MAX_ATTEMPTS,
    MS_PER_SECOND,
    RETRYABLE_STATUS_CODES,
    LLMProvider,
)
from engine.exceptions import (
    LLMAppError,
    LLMProviderError,
    LLMRateLimitError,
    LLMTimeoutError,
)
from engine.schemas import (
    LLMMessage,
    LLMResponse,
    LLMStreamDelta,
    MCPToolSpec,
    ProviderRuntimeConfig,
)

logger = logging.getLogger(__name__)
T = TypeVar("T")

_EXPONENTIAL_BASE = 2


def elapsed_ms(start_perf: float) -> int:
    """计算自 start_perf 起经过的毫秒数。"""
    return max(0, int((time.perf_counter() - start_perf) * MS_PER_SECOND))


def safe_parse_json_dict(raw: str | dict[str, Any] | None) -> dict[str, Any]:
    """安全解析工具参数或响应为字典，避免非法 JSON 导致崩溃。"""
    if raw is None:
        return {}
    if isinstance(raw, dict):
        return raw
    text = raw.strip()
    if not text:
        return {}
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return {"raw": text}
    return parsed if isinstance(parsed, dict) else {"value": parsed}


def extract_status_code(exc: Exception) -> int | None:
    """从各家 SDK 异常中提取 HTTP 状态码（如有）。"""
    for attr in ("status_code", "code"):
        val = getattr(exc, attr, None)
        if isinstance(val, int) and val >= 100:
            return val
    resp = getattr(exc, "response", None)
    if resp is not None:
        code = getattr(resp, "status_code", None)
        if isinstance(code, int):
            return code
    return None


def is_timeout_exception(exc: Exception) -> bool:
    """判断异常是否属于请求超时。"""
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError)):
        return True
    name = type(exc).__name__.lower()
    return "timeout" in name


def is_retryable_exception(exc: Exception) -> bool:
    """判断异常是否适合执行指数退避重试（429/5xx/瞬态超时）。"""
    status = extract_status_code(exc)
    if status in RETRYABLE_STATUS_CODES:
        return True
    if is_timeout_exception(exc):
        return True
    name = type(exc).__name__.lower()
    return "connection" in name or "ratelimit" in name


def map_llm_exception(exc: Exception, provider: str) -> LLMAppError:
    """将底层 SDK 异常统一映射为领域异常（不泄露密钥）。"""
    if isinstance(exc, LLMAppError):
        return exc
    status = extract_status_code(exc)
    if status == 429 or "ratelimit" in type(exc).__name__.lower():
        return LLMRateLimitError(f"{provider} 请求限流 (429): {type(exc).__name__}", provider=provider)
    if is_timeout_exception(exc):
        return LLMTimeoutError(f"{provider} 请求超时", provider=provider)
    detail = str(exc).strip() or type(exc).__name__
    return LLMProviderError(
        f"{provider} 调用失败: {detail}",
        provider=provider,
        status_code=status if isinstance(status, int) and 400 <= status < 600 else 502,
    )


async def call_with_retry(
    fn: Callable[[], Awaitable[T]],
    provider: str,
    max_attempts: int = DEFAULT_RETRY_MAX_ATTEMPTS,
    base_delay_sec: float = DEFAULT_RETRY_BASE_DELAY_SEC,
) -> T:
    """带指数退避的异步调用包装器（仅用于非流式或流首包建连阶段）。"""
    last_exc: Exception | None = None
    for attempt in range(max_attempts):
        try:
            return await fn()
        except Exception as exc:
            last_exc = exc
            if not is_retryable_exception(exc) or attempt >= max_attempts - 1:
                raise map_llm_exception(exc, provider) from exc
            delay = base_delay_sec * (_EXPONENTIAL_BASE ** attempt)
            logger.warning(
                "LLM transient error provider=%s attempt=%d/%d status=%s; retrying in %.2fs",
                provider,
                attempt + 1,
                max_attempts,
                extract_status_code(exc),
                delay,
            )
            await asyncio.sleep(delay)
    raise map_llm_exception(last_exc or RuntimeError("unknown error"), provider)


def resolve_timeout_sec(config: ProviderRuntimeConfig) -> float:
    """获取显式超时时间（秒）。"""
    return config.timeout_sec if config.timeout_sec > 0 else DEFAULT_LLM_TIMEOUT_SEC


class BaseLLMClient(ABC):
    """统一多模型异步适配器抽象基类。"""

    provider: LLMProvider

    @abstractmethod
    async def generate(
        self,
        messages: list[LLMMessage],
        config: ProviderRuntimeConfig,
        tools: list[MCPToolSpec] | None = None,
    ) -> LLMResponse:
        """非流式补全调用。"""

    @abstractmethod
    def stream_generate(
        self,
        messages: list[LLMMessage],
        config: ProviderRuntimeConfig,
        tools: list[MCPToolSpec] | None = None,
    ) -> AsyncIterator[LLMStreamDelta]:
        """流式补全调用（返回异步迭代器）。"""
