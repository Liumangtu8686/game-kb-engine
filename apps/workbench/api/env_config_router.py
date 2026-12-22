"""前端 .env 模型配置读取与持久化路由（每条路由 <= 30 行）。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from apps.workbench.auth import require_admin_auth
from apps.workbench.env_config_service import (
    EnvConfigResponse,
    EnvConfigService,
    EnvConfigUpdateRequest,
)

router = APIRouter(
    prefix="/api/config",
    tags=["env-config"],
    dependencies=[Depends(require_admin_auth)],
)


def _get_service(request: Request) -> EnvConfigService:
    return request.app.state.env_config_service


@router.get("/env", response_model=EnvConfigResponse)
async def get_env_config(request: Request) -> EnvConfigResponse:
    return _get_service(request).get_config()


@router.put("/env", response_model=EnvConfigResponse)
async def update_env_config(
    request: Request,
    payload: EnvConfigUpdateRequest,
) -> EnvConfigResponse:
    return _get_service(request).update_config(payload)
