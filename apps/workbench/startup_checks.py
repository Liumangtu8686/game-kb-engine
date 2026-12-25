"""Workbench 启动期跨服务 project_id 握手校验。"""
from __future__ import annotations

import logging
from typing import Any

import httpx

from engine.config import LLMAppSettings
from engine.mcp_client.registry import MCPRegistry
from engine.pack_loader import ProjectHandshakeMismatchError, validate_service_handshake

logger = logging.getLogger(__name__)
_HEALTH_PATH = "/health"
_MCP_SUFFIX = "/mcp"
_HANDSHAKE_TIMEOUT_SEC = 5.0


def _derive_health_url(endpoint_url: str) -> str:
    cleaned = (endpoint_url or "").strip().rstrip("/")
    if not cleaned:
        return ""
    if cleaned.endswith(_MCP_SUFFIX):
        cleaned = cleaned[: -len(_MCP_SUFFIX)]
    return f"{cleaned}{_HEALTH_PATH}"


async def _fetch_health_json(client: httpx.AsyncClient, health_url: str, service_name: str) -> dict[str, Any]:
    try:
        resp = await client.get(health_url, timeout=_HANDSHAKE_TIMEOUT_SEC)
        resp.raise_for_status()
        payload = resp.json()
    except Exception as exc:
        raise ProjectHandshakeMismatchError(
            f"启动握手无法访问 {service_name} ({health_url}): {exc}"
        ) from exc
    if not isinstance(payload, dict):
        raise ProjectHandshakeMismatchError(f"下游服务 {service_name} /health 返回非 JSON 对象")
    return payload


def _extract_client_url(client: Any) -> str:
    cfg = getattr(client, "config", None)
    cfg_url = getattr(cfg, "url", "") if cfg is not None else ""
    return str(cfg_url or getattr(client, "url", "") or getattr(client, "_url", "") or "")


def _collect_target_services(
    settings: LLMAppSettings,
    mcp_registry: MCPRegistry,
) -> list[tuple[str, str, bool]]:
    targets: list[tuple[str, str, bool]] = []
    retrieval_url = _derive_health_url(settings.retrieval_mcp_admin_url)
    if retrieval_url:
        targets.append(("retrieval_mcp", retrieval_url, True))
    db_enabled = settings.project_context.db_enabled if settings.project_context else False
    clients_map = getattr(mcp_registry, "_clients", None) or {}
    for name, client in clients_map.items():
        is_db = getattr(client, "domain", "") == "db"
        if is_db and not db_enabled:
            logger.info("handshake_skipped_db_disabled service=%s project_id=%s", name, settings.project_id)
            continue
        raw_url = _extract_client_url(client)
        health_url = _derive_health_url(raw_url)
        if not health_url or any(existing == health_url for _, existing, _ in targets):
            continue
        targets.append((name, health_url, not is_db))
    return targets


async def verify_downstream_project_handshakes(
    settings: LLMAppSettings,
    http_client: httpx.AsyncClient,
    mcp_registry: MCPRegistry,
) -> None:
    """启用 PROJECT_PACK 时校验下游服务 project_id 一致性，错配直接拒启。"""
    expected_pid = settings.project_id
    if not expected_pid:
        return
    for service_name, health_url, required in _collect_target_services(settings, mcp_registry):
        is_optional_db = not required
        try:
            payload = await _fetch_health_json(http_client, health_url, service_name)
        except ProjectHandshakeMismatchError as exc:
            if required:
                raise
            if hasattr(mcp_registry, "mark_domain_degraded"):
                mcp_registry.mark_domain_degraded("db", str(exc))
            logger.warning("handshake_skipped_optional_offline service=%s url=%s", service_name, health_url)
            continue
        validate_service_handshake(expected_pid, payload, service_name)
        if is_optional_db:
            db_ok = payload.get("status") == "ok" and payload.get("mysql_reachable") is not False
            if not db_ok:
                reason = str(payload.get("unavailable_reason") or payload.get("detail") or "mysql_unreachable")
                if hasattr(mcp_registry, "mark_domain_degraded"):
                    mcp_registry.mark_domain_degraded("db", reason)
                logger.warning("handshake_db_degraded service=%s reason=%s", service_name, reason)
            elif hasattr(mcp_registry, "clear_domain_degraded"):
                mcp_registry.clear_domain_degraded("db")
        logger.info("handshake_ok service=%s project_id=%s", service_name, expected_pid)
