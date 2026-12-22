"""文档清洗与切块审核工作台 API 路由（所有路由仅做入参校验与 Service 调用，<= 30 行）。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, File, Query, Request, UploadFile
from fastapi.responses import FileResponse

from apps.workbench.auth import require_admin_auth
from engine.config import DEFAULT_RUNS_LIMIT, DraftStatus
from apps.workbench.ingestion_workbench.schemas import (
    ApproveDraftRequest,
    ChunkTreePreview,
    DeleteDocResponse,
    DraftDetail,
    DraftListResponse,
    DraftSummary,
    DraftUploadResponse,
    IngestionRunListResponse,
    KBStateSummary,
    OnlineDocListResponse,
    PreviewChunksRequest,
    RejectDraftRequest,
    TriggerScanResponse,
)
from apps.workbench.ingestion_workbench.service import IngestionWorkbenchService

router = APIRouter(
    prefix="/api/ingestion",
    tags=["ingestion-workbench"],
    dependencies=[Depends(require_admin_auth)],
)


def _get_service(request: Request) -> IngestionWorkbenchService:
    return request.app.state.ingestion_service


@router.post("/drafts/upload", response_model=DraftUploadResponse)
async def upload_draft(
    request: Request,
    file: UploadFile = File(...),
) -> DraftUploadResponse:
    """上传 .docx / .md / .zip 至暂存区并创建审核草稿。"""
    content = await file.read()
    return await _get_service(request).upload_draft(file.filename or "", content)


@router.get("/drafts", response_model=DraftListResponse)
async def list_drafts(
    request: Request,
    status: DraftStatus | None = Query(default=None),
) -> DraftListResponse:
    """列出入库审核草稿队列。"""
    return await _get_service(request).list_drafts(status=status)


@router.get("/drafts/{draft_id}", response_model=DraftDetail)
async def get_draft_detail(draft_id: str, request: Request) -> DraftDetail:
    """获取单个审核草稿的原文、图片与切块预览树。"""
    return await _get_service(request).get_draft_detail(draft_id)


@router.get("/drafts/{draft_id}/assets/{asset_path:path}")
async def get_draft_asset(
    draft_id: str,
    asset_path: str,
    request: Request,
) -> FileResponse:
    """安全返回暂存草稿关联的图片资源。"""
    target = await _get_service(request).resolve_draft_asset(draft_id, asset_path)
    return FileResponse(target)


@router.post("/drafts/{draft_id}/preview-chunks", response_model=ChunkTreePreview)
async def preview_draft_chunks(
    draft_id: str,
    payload: PreviewChunksRequest,
    request: Request,
) -> ChunkTreePreview:
    """实时内存重切预览（无磁盘或索引副作用）。"""
    return await _get_service(request).preview_chunks(draft_id, payload)


@router.post("/drafts/{draft_id}/approve", response_model=DraftDetail)
async def approve_draft(
    draft_id: str,
    payload: ApproveDraftRequest,
    request: Request,
) -> DraftDetail:
    """批准草稿并保存业务标注，标记为 approved 等待 Worker 入库。"""
    return await _get_service(request).approve_draft(draft_id, payload)


@router.post("/drafts/{draft_id}/reject", response_model=DraftSummary)
async def reject_draft(
    draft_id: str,
    request: Request,
    payload: RejectDraftRequest | None = None,
) -> DraftSummary:
    """驳回草稿并清理暂存目录。"""
    return await _get_service(request).reject_draft(draft_id, payload or RejectDraftRequest())


@router.get("/docs", response_model=OnlineDocListResponse)
async def list_online_docs(
    request: Request,
    keyword: str = Query(default=""),
) -> OnlineDocListResponse:
    """列出线上已入库文档与切片统计。"""
    return await _get_service(request).list_online_docs(keyword=keyword)


@router.delete("/docs/{doc_id:path}", response_model=DeleteDocResponse)
async def delete_online_doc(doc_id: str, request: Request) -> DeleteDocResponse:
    """归档下线文档并提交 pending_delete 删除队列。"""
    return await _get_service(request).delete_online_doc(doc_id)


@router.post("/trigger", response_model=TriggerScanResponse)
async def trigger_ingestion_scan(request: Request) -> TriggerScanResponse:
    """触发后台 Worker 目录增量巡检。"""
    return await _get_service(request).trigger_scan()


@router.get("/runs", response_model=IngestionRunListResponse)
async def list_ingestion_runs(
    request: Request,
    limit: int = Query(default=DEFAULT_RUNS_LIMIT, ge=1, le=200),
) -> IngestionRunListResponse:
    """查询入库同步历史批次记录。"""
    return await _get_service(request).list_runs(limit=limit)


@router.get("/kb-state", response_model=KBStateSummary)
async def get_kb_state(request: Request) -> KBStateSummary:
    """读取知识库检索后端、当前 revision 与模型状态。"""
    return await _get_service(request).get_kb_state()
