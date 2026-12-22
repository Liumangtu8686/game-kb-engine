"""Badcase 分诊回流与黄金错题本代理路由（所有路由 <= 30 行）。"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Request

from apps.workbench.auth import require_admin_auth

from engine.config import BadcaseStatus
from apps.workbench.feedback.service import FeedbackService
from engine.schemas import (
    BadcaseCreateRequest,
    BadcaseGraduateEvalRequest,
    BadcaseGraduateGoldenRequest,
    BadcaseListResponse,
    BadcaseRecord,
    BadcaseStatusUpdateRequest,
    GoldenQAProxyCreateRequest,
    GoldenQAProxyPatchRequest,
)

router = APIRouter(prefix="/api/feedback", tags=["feedback"])


def _get_service(request: Request) -> FeedbackService:
    return request.app.state.feedback_service


@router.get("/badcases", response_model=BadcaseListResponse, dependencies=[Depends(require_admin_auth)])
async def list_badcases(
    request: Request,
    status: BadcaseStatus | None = Query(default=None),
) -> BadcaseListResponse:
    """列出待审与已分诊 Badcase 列表。"""
    return await _get_service(request).list_badcases(status=status)


@router.post("/badcases", response_model=BadcaseRecord)
async def create_badcase(payload: BadcaseCreateRequest, request: Request) -> BadcaseRecord:
    """提交点踩 Badcase（仅以 pending 落盘，不自动写错题本）。"""
    return await _get_service(request).create_badcase(payload)


@router.post(
    "/badcases/{badcase_id}/graduate-eval",
    response_model=BadcaseRecord,
    dependencies=[Depends(require_admin_auth)],
)
async def graduate_badcase_to_eval(
    badcase_id: str,
    payload: BadcaseGraduateEvalRequest,
    request: Request,
) -> BadcaseRecord:
    """审核并沉淀 Badcase 至 eval_dataset.jsonl。"""
    return await _get_service(request).graduate_to_eval(badcase_id, payload)


@router.post(
    "/badcases/{badcase_id}/graduate-golden",
    response_model=BadcaseRecord,
    dependencies=[Depends(require_admin_auth)],
)
async def graduate_badcase_to_golden(
    badcase_id: str,
    payload: BadcaseGraduateGoldenRequest,
    request: Request,
) -> BadcaseRecord:
    """审核并写入 retrieval_mcp 黄金错题本。"""
    return await _get_service(request).graduate_to_golden_qa(badcase_id, payload)


@router.patch(
    "/badcases/{badcase_id}/status",
    response_model=BadcaseRecord,
    dependencies=[Depends(require_admin_auth)],
)
async def update_badcase_status(
    badcase_id: str,
    payload: BadcaseStatusUpdateRequest,
    request: Request,
) -> BadcaseRecord:
    """标记 Badcase 为文档问题或忽略。"""
    return await _get_service(request).update_status(badcase_id, payload)


@router.get("/golden-qa", dependencies=[Depends(require_admin_auth)])
async def list_golden_qa(request: Request) -> dict[str, Any]:
    """代理获取 retrieval_mcp 黄金错题本列表。"""
    return await _get_service(request).list_golden_qa()


@router.post("/golden-qa", dependencies=[Depends(require_admin_auth)])
async def create_golden_qa(payload: GoldenQAProxyCreateRequest, request: Request) -> dict[str, Any]:
    """代理新增黄金错题。"""
    return await _get_service(request).create_golden_qa(payload)


@router.patch("/golden-qa/{qa_id}", dependencies=[Depends(require_admin_auth)])
async def patch_golden_qa(
    qa_id: str,
    payload: GoldenQAProxyPatchRequest,
    request: Request,
) -> dict[str, Any]:
    """代理复核更新或重新激活黄金错题。"""
    return await _get_service(request).patch_golden_qa(qa_id, payload)


@router.delete("/golden-qa/{qa_id}", dependencies=[Depends(require_admin_auth)])
async def delete_golden_qa(qa_id: str, request: Request) -> dict[str, Any]:
    """代理删除黄金错题。"""
    return await _get_service(request).delete_golden_qa(qa_id)
