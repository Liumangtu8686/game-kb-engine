"""问答与 Provider 配置 FastAPI 路由（每条路由 <= 30 行，严禁业务逻辑）。"""
from __future__ import annotations

import asyncio
import json
import logging
import uuid
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from engine.config import DEFAULT_SEARCH_TOP_K, ChatMode, LLMAppSettings, LLMProvider
from engine.exceptions import LLMAppError, LLMTimeoutError
from engine.orchestration.engine import ChatOrchestrator
from engine.schemas import ChatRequest, ChatResponse, ChatTrace

logger = logging.getLogger(__name__)


class ProviderConfigMetadata(BaseModel):
    """前端可见的 Provider 元数据（严禁泄露任何密钥）。"""

    provider: LLMProvider
    default_model: str
    default_base_url: str
    has_server_key: bool


class ProvidersConfigResponse(BaseModel):
    """GET /api/config/providers 响应。"""

    providers: list[ProviderConfigMetadata]
    default_mode: str = ChatMode.FAST.value
    default_top_k: int = DEFAULT_SEARCH_TOP_K


def _build_providers_response(settings: LLMAppSettings) -> ProvidersConfigResponse:
    """组装 Provider 列表与服务端密钥可用性标志。"""
    return ProvidersConfigResponse(
        providers=[
            ProviderConfigMetadata(
                provider=LLMProvider.DEEPSEEK,
                default_model=settings.deepseek_default_model,
                default_base_url=settings.deepseek_base_url,
                has_server_key=bool(settings.deepseek_api_key.strip()),
            ),
            ProviderConfigMetadata(
                provider=LLMProvider.OPENAI,
                default_model=settings.openai_default_model,
                default_base_url=settings.openai_base_url,
                has_server_key=bool(settings.openai_api_key.strip()),
            ),
            ProviderConfigMetadata(
                provider=LLMProvider.GEMINI,
                default_model=settings.gemini_default_model,
                default_base_url="",
                has_server_key=bool(settings.gemini_api_key.strip()),
            ),
        ]
    )


def _format_sse_frame(event_name: str, payload: dict[str, Any]) -> str:
    """格式化单帧 SSE 文本。"""
    data_str = json.dumps(payload, ensure_ascii=False)
    return f"event: {event_name}\ndata: {data_str}\n\n"


def _safe_auto_capture(
    events_service: Any,
    trace: ChatTrace,
    answer: str,
    *,
    timed_out: bool = False,
) -> None:
    """尽力将引用告警/冲突/DB降级/超时等异常轨迹写入隔离待审池，不阻塞主链路。"""
    if events_service is None:
        return
    try:
        events_service.capture_from_trace(trace, answer, timed_out=timed_out)
    except Exception as exc:
        logger.warning("feedback_auto_capture_failed trace_id=%s err=%s", trace.request_id, exc)


async def _sse_event_stream(
    orchestrator: ChatOrchestrator,
    request: ChatRequest,
    events_service: Any = None,
) -> AsyncIterator[str]:
    """将编排器事件流编码为 SSE 字节帧并拦截边界异常（带 request_id 精准定位）。"""
    req_id = uuid.uuid4().hex[:12]
    try:
        async for event_name, payload in orchestrator.stream(request, request_id=req_id):
            if event_name == "done" and isinstance(payload, dict) and isinstance(payload.get("trace"), dict):
                trace_obj = ChatTrace.model_validate(payload["trace"])
                _safe_auto_capture(events_service, trace_obj, str(payload.get("answer", "")))
            yield _format_sse_frame(event_name, payload)
    except asyncio.CancelledError:
        logger.info("SSE stream cancelled by client request_id=%s", req_id)
        raise
    except LLMAppError as exc:
        if isinstance(exc, LLMTimeoutError):
            timeout_trace = ChatTrace(request_id=req_id, original_query=request.question)
            _safe_auto_capture(events_service, timeout_trace, "", timed_out=True)
        logger.warning(
            "Chat stream domain error request_id=%s code=%s msg=%s",
            req_id,
            exc.code,
            exc.message,
        )
        yield _format_sse_frame(
            "error", {"code": exc.code, "message": exc.message, "request_id": req_id}
        )
    except Exception as exc:
        logger.exception("Unexpected chat stream error request_id=%s err=%s", req_id, exc)
        yield _format_sse_frame(
            "error", {"code": "internal_error", "message": str(exc), "request_id": req_id}
        )


def create_chat_router(
    orchestrator: ChatOrchestrator,
    settings: LLMAppSettings,
) -> APIRouter:
    """构造问答与 Provider 配置路由实例（依赖注入 orchestrator 与 settings）。"""
    router = APIRouter(prefix="/api", tags=["chat"])

    @router.get("/config/providers", response_model=ProvidersConfigResponse)
    async def get_providers_config() -> ProvidersConfigResponse:
        return _build_providers_response(settings)

    @router.post("/chat", response_model=ChatResponse)
    async def chat_once(payload: ChatRequest, request: Request) -> ChatResponse:
        events_svc = getattr(request.app.state, "feedback_events_service", None)
        try:
            resp = await orchestrator.run(payload)
        except LLMTimeoutError:
            _safe_auto_capture(events_svc, ChatTrace(request_id=uuid.uuid4().hex[:12], original_query=payload.question), "", timed_out=True)
            raise
        _safe_auto_capture(events_svc, resp.trace, resp.answer)
        return resp

    @router.post("/chat/stream")
    async def chat_stream(payload: ChatRequest, request: Request) -> StreamingResponse:
        events_svc = getattr(request.app.state, "feedback_events_service", None)
        return StreamingResponse(
            _sse_event_stream(orchestrator, payload, events_service=events_svc),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    return router
