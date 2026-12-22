"""配置固化发布与回滚路由（普通问答端只读 /api/chat/release；管理端 /api/admin/releases/*，每路由 <= 30 行）。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from apps.workbench.auth import AuthPrincipal, require_admin_auth
from apps.workbench.releases.schemas import (
    ActiveReleasePointer,
    ChatReleaseIdentityResponse,
    DraftConfigState,
    DraftUpdateRequest,
    ReleaseListResponse,
    ReleasePublishRequest,
    ReleaseSnapshot,
)
from apps.workbench.releases.service import ReleaseManagerService

chat_release_router = APIRouter(prefix="/api/chat", tags=["chat-release"])
admin_releases_router = APIRouter(
    prefix="/api/admin/releases",
    tags=["admin-releases"],
    dependencies=[Depends(require_admin_auth)],
)


def _get_service(request: Request) -> ReleaseManagerService:
    return request.app.state.release_service


@chat_release_router.get("/release", response_model=ChatReleaseIdentityResponse)
async def get_chat_release_identity(request: Request) -> ChatReleaseIdentityResponse:
    """普通问答端只读读取当前 project_id、Pack 版本与 active_release.json。"""
    return _get_service(request).get_chat_identity()


@admin_releases_router.get("/draft", response_model=DraftConfigState)
async def get_release_draft(request: Request) -> DraftConfigState:
    """获取当前草稿调参状态与是否需要重建索引标记。"""
    return _get_service(request).get_draft()


@admin_releases_router.put("/draft", response_model=DraftConfigState)
async def update_release_draft(
    payload: DraftUpdateRequest,
    request: Request,
    principal: AuthPrincipal = Depends(require_admin_auth),
) -> DraftConfigState:
    """更新草稿配置（严禁夹带密钥）。"""
    return _get_service(request).save_draft(payload, actor=principal.subject)


@admin_releases_router.get("", response_model=ReleaseListResponse)
async def list_releases(request: Request) -> ReleaseListResponse:
    """列出当前项目所有不可变发布快照。"""
    return _get_service(request).list_releases()


@admin_releases_router.get("/{release_id}", response_model=ReleaseSnapshot)
async def get_release_snapshot(release_id: str, request: Request) -> ReleaseSnapshot:
    """读取单个不可变发布快照详情。"""
    return _get_service(request).get_release(release_id)


@admin_releases_router.post("/publish", response_model=ReleaseSnapshot)
async def publish_release(
    payload: ReleasePublishRequest,
    request: Request,
    principal: AuthPrincipal = Depends(require_admin_auth),
) -> ReleaseSnapshot:
    """固化草稿为不可变快照并按需激活为 active_release.json。"""
    return _get_service(request).publish_release(payload, actor=principal.subject)


@admin_releases_router.post("/{release_id}/activate", response_model=ActiveReleasePointer)
async def activate_release(
    release_id: str,
    request: Request,
    principal: AuthPrincipal = Depends(require_admin_auth),
) -> ActiveReleasePointer:
    """一键切换/回滚 active_release.json 指向指定历史不可变快照。"""
    return _get_service(request).activate_release(release_id, actor=principal.subject)
