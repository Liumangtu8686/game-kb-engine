"""团队共享记忆、SQL 查库范例与知识盲区 API 路由（每条路由 <= 25 行，零业务逻辑）。"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request

from apps.workbench.auth import require_admin_auth

from engine.evolution.schemas import (
    KnowledgeGapCreateRequest,
    KnowledgeGapListResponse,
    KnowledgeGapRecord,
    KnowledgeGapResolveRequest,
    QuickFeedbackRequest,
    QuickFeedbackResponse,
    SQLExampleCreateRequest,
    SQLExampleListResponse,
    SQLExampleRecord,
    TeamMemoryAppendRequest,
    TeamMemoryState,
    TeamMemoryUpdateRequest,
)
from engine.evolution.service import EvolutionService

router = APIRouter(prefix="/api/evolution", tags=["evolution"])


def _svc(request: Request) -> EvolutionService:
    return request.app.state.evolution_service


@router.get("/team-memory", response_model=TeamMemoryState, dependencies=[Depends(require_admin_auth)])
async def get_team_memory(request: Request) -> TeamMemoryState:
    return _svc(request).get_team_memory()


@router.put("/team-memory", response_model=TeamMemoryState, dependencies=[Depends(require_admin_auth)])
async def update_team_memory(
    body: TeamMemoryUpdateRequest,
    request: Request,
) -> TeamMemoryState:
    return _svc(request).save_team_memory(body.content)


@router.post("/team-memory/append", response_model=TeamMemoryState, dependencies=[Depends(require_admin_auth)])
async def append_team_memory(
    body: TeamMemoryAppendRequest,
    request: Request,
) -> TeamMemoryState:
    return _svc(request).append_team_memory(body)


@router.get("/sql-examples", response_model=SQLExampleListResponse, dependencies=[Depends(require_admin_auth)])
async def list_sql_examples(request: Request) -> SQLExampleListResponse:
    return _svc(request).list_sql_examples()


@router.post("/sql-examples", response_model=SQLExampleRecord, dependencies=[Depends(require_admin_auth)])
async def create_sql_example(
    body: SQLExampleCreateRequest,
    request: Request,
) -> SQLExampleRecord:
    return _svc(request).create_sql_example(body)


@router.delete("/sql-examples/{example_id}", dependencies=[Depends(require_admin_auth)])
async def delete_sql_example(example_id: str, request: Request) -> dict[str, Any]:
    return _svc(request).delete_sql_example(example_id)


@router.get("/gaps", response_model=KnowledgeGapListResponse, dependencies=[Depends(require_admin_auth)])
async def list_knowledge_gaps(
    request: Request,
    status: str = "",
) -> KnowledgeGapListResponse:
    return _svc(request).list_gaps(status=status)


@router.post("/gaps", response_model=KnowledgeGapRecord, dependencies=[Depends(require_admin_auth)])
async def create_knowledge_gap(
    body: KnowledgeGapCreateRequest,
    request: Request,
) -> KnowledgeGapRecord:
    return _svc(request).create_gap(body)


@router.patch("/gaps/{gap_id}/resolve", response_model=KnowledgeGapRecord, dependencies=[Depends(require_admin_auth)])
async def resolve_knowledge_gap(
    gap_id: str,
    body: KnowledgeGapResolveRequest,
    request: Request,
) -> KnowledgeGapRecord:
    return _svc(request).resolve_gap(gap_id, resolved_note=body.resolved_note)


@router.post("/feedback", response_model=QuickFeedbackResponse)
async def submit_quick_feedback(
    body: QuickFeedbackRequest,
    request: Request,
) -> QuickFeedbackResponse:
    return _svc(request).submit_feedback(body)
