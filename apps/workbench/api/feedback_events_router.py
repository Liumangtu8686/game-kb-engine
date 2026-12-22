"""防污染隔离反馈池路由（普通用户提交 /api/feedback/events；研发审核导出 /api/admin/feedback/events/*）。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request

from apps.workbench.auth import AuthPrincipal, require_admin_auth
from apps.workbench.feedback.events_store import (
    FeedbackEventCreateRequest,
    FeedbackEventExportEvalRequest,
    FeedbackEventListResponse,
    FeedbackEventRecord,
    FeedbackEventReviewRequest,
    FeedbackEventsService,
)

user_feedback_events_router = APIRouter(prefix="/api/feedback", tags=["feedback-events"])
admin_feedback_events_router = APIRouter(
    prefix="/api/admin/feedback",
    tags=["admin-feedback-events"],
    dependencies=[Depends(require_admin_auth)],
)


def _get_service(request: Request) -> FeedbackEventsService:
    return request.app.state.feedback_events_service


@user_feedback_events_router.post("/events", response_model=FeedbackEventRecord)
async def submit_feedback_event(
    payload: FeedbackEventCreateRequest,
    request: Request,
) -> FeedbackEventRecord:
    """普通用户提交 👍/👎 与原因备注至隔离待审池（严禁自动直写线上知识库）。"""
    return _get_service(request).record_manual_feedback(payload)


@admin_feedback_events_router.get("/events", response_model=FeedbackEventListResponse)
async def list_feedback_events(
    request: Request,
    status: str = Query(default=""),
    source: str = Query(default=""),
) -> FeedbackEventListResponse:
    """研发端查看隔离待审池事件（含自动捕获异常与人工点踩）。"""
    return _get_service(request).list_events(status=status, source=source)


@admin_feedback_events_router.patch("/events/{event_id}/review", response_model=FeedbackEventRecord)
async def review_feedback_event(
    event_id: str,
    payload: FeedbackEventReviewRequest,
    request: Request,
    principal: AuthPrincipal = Depends(require_admin_auth),
) -> FeedbackEventRecord:
    """研发端审核并标记待审池事件状态。"""
    return _get_service(request).review_event(event_id, payload, reviewer=principal.subject)


@admin_feedback_events_router.post("/events/{event_id}/export-eval", response_model=FeedbackEventRecord)
async def export_feedback_event_to_eval(
    event_id: str,
    payload: FeedbackEventExportEvalRequest,
    request: Request,
    principal: AuthPrincipal = Depends(require_admin_auth),
) -> FeedbackEventRecord:
    """研发端人工审核后导出沉淀至本项目评测集。"""
    return _get_service(request).export_event_to_eval(event_id, payload, reviewer=principal.subject)
