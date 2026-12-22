"""全局检索层配置代理路由（透传至 retrieval_mcp，每条路由 <= 30 行）。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from apps.workbench.auth import require_admin_auth
from apps.workbench.feedback.service import FeedbackService
from engine.schemas import RetrievalConfigProxyPayload

router = APIRouter(
    prefix="/api/config",
    tags=["retrieval-config"],
    dependencies=[Depends(require_admin_auth)],
)


def _get_service(request: Request) -> FeedbackService:
    return request.app.state.feedback_service


@router.get("/retrieval", response_model=RetrievalConfigProxyPayload)
async def get_retrieval_config(request: Request) -> RetrievalConfigProxyPayload:
    return await _get_service(request).get_retrieval_config()


@router.put("/retrieval", response_model=RetrievalConfigProxyPayload)
async def update_retrieval_config(
    request: Request,
    payload: RetrievalConfigProxyPayload,
) -> RetrievalConfigProxyPayload:
    return await _get_service(request).update_retrieval_config(payload)


@router.post("/retrieval/reset", response_model=RetrievalConfigProxyPayload)
async def reset_retrieval_config(request: Request) -> RetrievalConfigProxyPayload:
    return await _get_service(request).reset_retrieval_config()
