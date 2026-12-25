"""两层权限隔离鉴权模块（支持环境变量 Token、内网网关身份头与可插拔 SSO 适配器接口）。"""
from __future__ import annotations

import hmac
import logging
from typing import Literal, Protocol

from fastapi import Request
from pydantic import BaseModel, ConfigDict

from engine.config import (
    ADMIN_ALLOWED_ROLES,
    ADMIN_TOKEN_HEADER,
    GATEWAY_ROLE_HEADER,
    GATEWAY_USER_HEADER,
    LLMAppSettings,
)
from engine.exceptions import ForbiddenAdminError, UnauthorizedAdminError

logger = logging.getLogger(__name__)

_BEARER_PREFIX = "bearer "
_VALID_ROLES = frozenset({"anonymous", "viewer", "admin", "maintainer"})
_LOOPBACK_CLIENT_HOSTS = frozenset({"127.0.0.1", "::1", "localhost", "testclient"})


def _is_loopback_request(request: Request) -> bool:
    client = getattr(request, "client", None)
    host = (getattr(client, "host", None) or "").strip().lower()
    return host in _LOOPBACK_CLIENT_HOSTS


class AuthPrincipal(BaseModel):
    """已鉴权主体信息（只读不可变）。"""

    model_config = ConfigDict(frozen=True)

    subject: str
    role: Literal["anonymous", "viewer", "admin", "maintainer"] = "anonymous"
    auth_method: str = "none"


class BaseIdentityProvider(Protocol):
    """可插拔身份认证适配器契约（预留后续飞书/企微/OIDC SSO 接入点）。"""

    async def authenticate(
        self,
        request: Request,
        settings: LLMAppSettings | None,
    ) -> AuthPrincipal | None:
        """解析请求身份；返回 None 表示未携带有效凭证。"""


def _extract_provided_token(request: Request) -> str:
    """从 X-Admin-Token 或 Authorization: Bearer 提取管理员令牌。"""
    header_token = (request.headers.get(ADMIN_TOKEN_HEADER) or "").strip()
    if header_token:
        return header_token
    auth_header = (request.headers.get("Authorization") or "").strip()
    if auth_header.lower().startswith(_BEARER_PREFIX):
        return auth_header[len(_BEARER_PREFIX) :].strip()
    return ""


def _parse_gateway_principal(request: Request) -> AuthPrincipal | None:
    """从可信内网网关注入的请求头解析用户与角色。"""
    user = (request.headers.get(GATEWAY_USER_HEADER) or "").strip()
    role = (request.headers.get(GATEWAY_ROLE_HEADER) or "").strip().lower()
    if not user:
        return None
    normalized_role = role if role in _VALID_ROLES else "viewer"
    return AuthPrincipal(subject=user, role=normalized_role, auth_method="gateway_header")


class TokenAndGatewayIdentityProvider:
    """默认 MVP 身份认证实现：支持 WORKBENCH_ADMIN_TOKEN 与内网网关身份头。"""

    async def authenticate(
        self,
        request: Request,
        settings: LLMAppSettings | None,
    ) -> AuthPrincipal | None:
        expected_token = (settings.workbench_admin_token if settings else "").strip()
        trust_gateway = bool(settings.workbench_trust_gateway_headers) if settings else False
        allow_local_dev = bool(settings.workbench_allow_insecure_local_dev) if settings else False

        provided_token = _extract_provided_token(request)
        if expected_token and provided_token:
            if hmac.compare_digest(provided_token, expected_token):
                return AuthPrincipal(subject="admin-token", role="admin", auth_method="admin_token")
            return None

        if trust_gateway:
            gw_principal = _parse_gateway_principal(request)
            if gw_principal is not None:
                return gw_principal

        if not expected_token and not trust_gateway and allow_local_dev and _is_loopback_request(request):
            return AuthPrincipal(subject="local-dev", role="admin", auth_method="local_dev_bypass")

        return None


DEFAULT_IDENTITY_PROVIDER = TokenAndGatewayIdentityProvider()


def log_auth_startup_warning(settings: LLMAppSettings | None) -> None:
    """若显式开启了本机免鉴权开关且未配管理凭证，启动时输出醒目安全警告。"""
    if (
        settings is not None
        and settings.workbench_allow_insecure_local_dev
        and not settings.workbench_admin_token.strip()
        and not settings.workbench_trust_gateway_headers
    ):
        logger.warning(
            "SECURITY WARNING: WORKBENCH_ALLOW_INSECURE_LOCAL_DEV=true 且未配置 "
            "WORKBENCH_ADMIN_TOKEN，管理接口处于免鉴权本机演示模式！生产/团队环境请关闭该开关并配置强令牌。"
        )


async def require_admin_auth(request: Request) -> AuthPrincipal:
    """FastAPI 依赖：强制校验研发管理端身份与写操作权限。"""
    settings = getattr(request.app.state, "settings", None)
    provider: BaseIdentityProvider = (
        getattr(request.app.state, "identity_provider", None) or DEFAULT_IDENTITY_PROVIDER
    )
    principal = await provider.authenticate(request, settings)
    if principal is None:
        raise UnauthorizedAdminError()
    if principal.role not in ADMIN_ALLOWED_ROLES:
        raise ForbiddenAdminError(f"用户 {principal.subject}（角色={principal.role}）无管理权限")
    return principal
