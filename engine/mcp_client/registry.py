"""Multi-MCP Client 动态注册表：加载 mcp_servers.yaml、工具发现、路由与 Schema 导出。"""
from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

import yaml

from engine.config import (
    DEFAULT_MCP_CB_FAILURE_THRESHOLD,
    DEFAULT_MCP_CB_RECOVERY_SEC,
    DEFAULT_MCP_SERVERS_YAML,
)
from engine.exceptions import MCPConnectionError, MCPToolExecutionError
from engine.mcp_client.base import BaseMCPClient
from engine.mcp_client.circuit_breaker import MCPCircuitBreaker
from engine.mcp_client.http_client import StreamableHTTPMCPClient
from engine.mcp_client.schema_converter import (
    denormalize_tool_name,
    mcp_tools_to_gemini,
    mcp_tools_to_openai,
    normalize_tool_name,
)
from engine.schemas import MCPServerConfig, MCPServersFileConfig, MCPToolSpec

logger = logging.getLogger(__name__)


def _derive_mcp_endpoint(raw_url: str) -> str:
    cleaned = raw_url.strip().rstrip("/")
    if not cleaned:
        return ""
    return cleaned if cleaned.endswith("/mcp") else f"{cleaned}/mcp"


def _apply_env_url_overrides(cfg: MCPServersFileConfig) -> MCPServersFileConfig:
    """当环境变量显式配置端口/URL 时，同步对齐 doc/db MCP 端点，避免修改一处连到旧端口。"""
    doc_override = _derive_mcp_endpoint(os.environ.get("RETRIEVAL_MCP_URL", ""))
    db_override = _derive_mcp_endpoint(os.environ.get("DB_MCP_URL", ""))
    if not db_override and os.environ.get("DB_MCP_PORT", "").strip():
        db_host = os.environ.get("DB_MCP_HOST", "127.0.0.1").strip() or "127.0.0.1"
        db_port = os.environ.get("DB_MCP_PORT", "").strip()
        db_override = f"http://{db_host}:{db_port}/mcp"
    if not doc_override and not db_override:
        return cfg
    updated: list[MCPServerConfig] = []
    for server in cfg.servers:
        if server.domain == "doc" and doc_override:
            updated.append(server.model_copy(update={"url": doc_override}))
        elif server.domain == "db" and db_override:
            updated.append(server.model_copy(update={"url": db_override}))
        else:
            updated.append(server)
    return cfg.model_copy(update={"servers": updated})


def load_mcp_servers_config(config_path: Path | None = None) -> MCPServersFileConfig:
    """从 YAML 读取 MCP Server 注册配置（并尊重 RETRIEVAL_MCP_URL / DB_MCP_URL 环境变量）。"""
    target = config_path or DEFAULT_MCP_SERVERS_YAML
    if not target.exists():
        logger.warning("mcp_servers.yaml not found at %s", target)
        return MCPServersFileConfig(servers=[])
    raw_text = target.read_text(encoding="utf-8")
    parsed = yaml.safe_load(raw_text) or {}
    return _apply_env_url_overrides(MCPServersFileConfig.model_validate(parsed))


def _build_client_for_server(server_cfg: MCPServerConfig) -> BaseMCPClient:
    """根据传输类型构建 MCP 客户端实例。"""
    if server_cfg.transport == "streamable_http":
        return StreamableHTTPMCPClient(server_cfg)
    raise MCPConnectionError(
        f"暂不支持的 MCP 传输类型: {server_cfg.transport}",
        server_name=server_cfg.name,
    )


class MCPRegistry:
    """Multi-MCP 工具注册与调度中心（支持 domain.* 命名空间扩展与 Mock DI）。"""

    def __init__(
        self,
        config_path: Path | None = None,
        clients: dict[str, BaseMCPClient] | None = None,
        cb_failure_threshold: int = DEFAULT_MCP_CB_FAILURE_THRESHOLD,
        cb_recovery_sec: float = DEFAULT_MCP_CB_RECOVERY_SEC,
    ) -> None:
        self._config_path = config_path or DEFAULT_MCP_SERVERS_YAML
        self._clients: dict[str, BaseMCPClient] = {}
        self._breakers: dict[str, MCPCircuitBreaker] = {}
        self._degraded_domains: dict[str, str] = {}
        self._tools: dict[str, MCPToolSpec] = {}
        self._safe_name_to_mcp: dict[str, str] = {}
        self._cb_failure_threshold = cb_failure_threshold
        self._cb_recovery_sec = cb_recovery_sec

        if clients is not None:
            self._clients = dict(clients)
            self._init_breakers()
            return
        file_cfg = load_mcp_servers_config(self._config_path)
        for server in file_cfg.servers:
            if server.enabled:
                self._clients[server.name] = _build_client_for_server(server)
        self._init_breakers()

    def _init_breakers(self) -> None:
        for name in self._clients:
            self._breakers[name] = MCPCircuitBreaker(
                server_name=name,
                failure_threshold=self._cb_failure_threshold,
                recovery_sec=self._cb_recovery_sec,
            )

    @property
    def server_names(self) -> list[str]:
        """返回已启用的 MCP Server 名称列表。"""
        return list(self._clients.keys())

    async def connect_all(self, strict: bool = False) -> dict[str, bool]:
        """连接所有已启用 MCP Server 并拉取工具清单。"""
        statuses: dict[str, bool] = {}
        for name, client in self._clients.items():
            try:
                await client.connect()
                await self._refresh_server_tools(client)
                self._breakers[name].record_success()
                statuses[name] = True
            except Exception as exc:
                self._breakers[name].record_failure(str(exc))
                statuses[name] = False
                logger.warning("MCP server %s connect failed during startup: %s", name, exc)
                if strict:
                    raise
        return statuses

    async def close_all(self) -> None:
        """优雅关闭所有 MCP 客户端会话。"""
        for name, client in self._clients.items():
            try:
                await client.close()
            except Exception as exc:
                logger.warning("Error closing MCP client %s: %s", name, exc)

    async def health_check(self) -> dict[str, bool]:
        """返回各已启用 MCP Server 的健康状态。"""
        statuses: dict[str, bool] = {}
        for name, client in self._clients.items():
            ok = await client.health_check()
            if ok:
                self._breakers[name].record_success()
            else:
                self._breakers[name].record_failure("health_check failed")
            statuses[name] = ok
        return statuses

    def mark_domain_degraded(self, domain: str, reason: str) -> None:
        """标记指定业务域处于后端不可用降级态（即使 MCP 进程存活也阻止路由误调）。"""
        self._degraded_domains[domain] = reason.strip() or f"{domain}_degraded"

    def clear_domain_degraded(self, domain: str) -> None:
        """清除指定业务域的降级标记。"""
        self._degraded_domains.pop(domain, None)

    def get_domain_degraded_reason(self, domain: str) -> str:
        """返回指定业务域当前的降级原因（未降级返回空字符串）。"""
        return self._degraded_domains.get(domain, "")

    def is_domain_available(self, domain: str) -> bool:
        """判断指定域（如 doc / db）是否存在、未降级且未处于熔断打开状态。"""
        if domain in self._degraded_domains:
            return False
        for name, client in self._clients.items():
            if client.domain == domain and self._breakers[name].allow_request():
                return True
        return False

    def list_tools_by_domain(self, domain: str) -> list[MCPToolSpec]:
        """返回指定域下已缓存、未降级且未熔断的工具列表。"""
        if domain in self._degraded_domains:
            return []
        return [
            spec
            for spec in self._tools.values()
            if spec.domain == domain and self._breakers.get(spec.server_name, MCPCircuitBreaker(spec.server_name)).allow_request()
        ]

    def get_circuit_status(self) -> dict[str, str]:
        """返回各 MCP Server 熔断器当前状态字典。"""
        return {name: breaker.state.value for name, breaker in self._breakers.items()}

    async def discover_tools(self, refresh: bool = False) -> list[MCPToolSpec]:
        """发现全部 MCP Server 工具并更新路由映射（跳过熔断中的服务）。"""
        if self._tools and not refresh:
            return list(self._tools.values())
        self._tools.clear()
        self._safe_name_to_mcp.clear()
        for name, client in self._clients.items():
            breaker = self._breakers[name]
            if not breaker.allow_request():
                logger.info("Skipping tool discovery for circuit-open MCP server=%s", name)
                continue
            try:
                await self._refresh_server_tools(client)
                breaker.record_success()
            except Exception as exc:
                breaker.record_failure(str(exc))
                logger.warning("Failed to discover tools from %s: %s", name, exc)
        return list(self._tools.values())

    def list_tools(self) -> list[MCPToolSpec]:
        """同步获取当前缓存的工具列表。"""
        return list(self._tools.values())

    def resolve_tool_name(self, name: str) -> str:
        """将 LLM 调用名（含安全分隔符 __）解析为真实 MCP 工具名。"""
        if name in self._tools:
            return name
        if name in self._safe_name_to_mcp:
            return self._safe_name_to_mcp[name]
        return denormalize_tool_name(name, set(self._tools.keys()))

    async def call_tool(self, tool_name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        """路由并执行 MCP 工具调用。"""
        resolved_name = self.resolve_tool_name(tool_name)
        client = self._resolve_client_for_tool(resolved_name)
        if client is None:
            await self.discover_tools(refresh=True)
            resolved_name = self.resolve_tool_name(tool_name)
            client = self._resolve_client_for_tool(resolved_name)
        if client is None:
            raise MCPToolExecutionError(
                f"未找到工具 {tool_name} 对应的 MCP Server",
                tool_name=resolved_name,
            )
        breaker = self._breakers.get(client.server_name)
        if breaker is not None and not breaker.allow_request():
            snap = breaker.snapshot()
            raise MCPConnectionError(
                f"MCP Server [{client.server_name}] 熔断保护中（约 {snap.retry_after_sec:.0f}s 后重试）",
                server_name=client.server_name,
            )
        try:
            result = await client.call_tool(resolved_name, arguments or {})
        except MCPToolExecutionError:
            if breaker is not None:
                breaker.record_success()
            raise
        except Exception as exc:
            if breaker is not None:
                breaker.record_failure(str(exc))
            raise
        if breaker is not None:
            breaker.record_success()
        return result

    def get_openai_tools(self) -> list[dict[str, Any]]:
        """导出 OpenAI / DeepSeek 格式的工具声明。"""
        return mcp_tools_to_openai(self.list_tools())

    def get_gemini_tools(self) -> list[Any]:
        """导出 Gemini 格式的工具声明。"""
        return mcp_tools_to_gemini(self.list_tools())

    async def _refresh_server_tools(self, client: BaseMCPClient) -> None:
        """拉取单个 Server 工具并写入路由缓存。"""
        tools = await client.list_tools()
        for spec in tools:
            self._tools[spec.name] = spec
            self._safe_name_to_mcp[normalize_tool_name(spec.name)] = spec.name

    def _resolve_client_for_tool(self, tool_name: str) -> BaseMCPClient | None:
        """优先按精确工具缓存查找，其次按 domain.* 前缀回退路由。"""
        spec = self._tools.get(tool_name)
        if spec is not None:
            return self._clients.get(spec.server_name)
        if "." in tool_name:
            domain = tool_name.split(".", 1)[0]
            for client in self._clients.values():
                if client.domain == domain:
                    return client
        return None
