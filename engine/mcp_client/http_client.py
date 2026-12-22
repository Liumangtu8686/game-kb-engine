"""基于官方 mcp.client.streamable_http 的 Streamable HTTP MCP 客户端实现。"""
from __future__ import annotations

import asyncio
import json
import logging
from contextlib import AsyncExitStack
from typing import Any

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from engine.config import DEFAULT_MCP_TIMEOUT_SEC
from engine.exceptions import MCPConnectionError, MCPToolExecutionError
from engine.mcp_client.base import BaseMCPClient
from engine.schemas import MCPServerConfig, MCPToolSpec

logger = logging.getLogger(__name__)
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def _is_loopback_url(url: str) -> bool:
    """判断 URL 是否指向本机回环地址，若是则绕过系统代理。"""
    try:
        host = (httpx.URL(url).host or "").lower()
    except Exception:
        return False
    return host in _LOOPBACK_HOSTS


def _extract_call_result(tool_name: str, result: Any) -> dict[str, Any]:
    """从 MCP CallToolResult 提取统一 JSON 字典并校验错误标志。"""
    if getattr(result, "is_error", False):
        msg = _collect_text_content(getattr(result, "content", [])) or "MCP tool returned error"
        raise MCPToolExecutionError(msg, tool_name=tool_name)

    structured = getattr(result, "structured_content", None)
    if isinstance(structured, dict):
        return structured

    raw_text = _collect_text_content(getattr(result, "content", []))
    if not raw_text:
        return {}
    try:
        parsed = json.loads(raw_text)
    except json.JSONDecodeError:
        return {"text": raw_text}
    if isinstance(parsed, dict):
        return parsed
    return {"result": parsed}


def _collect_text_content(content_items: list[Any]) -> str:
    """拼接 CallToolResult.content 中的文本内容。"""
    parts: list[str] = []
    for item in content_items or []:
        text = getattr(item, "text", None)
        if isinstance(text, str) and text:
            parts.append(text)
    return "\n".join(parts)


class StreamableHTTPMCPClient(BaseMCPClient):
    """通过 Streamable HTTP 协议连接远端/本地 MCP Server。"""

    def __init__(self, config: MCPServerConfig) -> None:
        self.config = config
        self.server_name = config.name
        self.domain = config.domain
        self._timeout_sec = config.timeout_sec or DEFAULT_MCP_TIMEOUT_SEC
        self._session: ClientSession | None = None
        self._session_task: asyncio.Task[None] | None = None
        self._ready = asyncio.Event()
        self._close_requested = asyncio.Event()
        self._connect_error: Exception | None = None
        self._lock = asyncio.Lock()

    async def connect(self) -> None:
        """建立 Streamable HTTP 会话并初始化（幂等）。"""
        if not self.config.url:
            raise MCPConnectionError("MCP Server URL 为空", server_name=self.server_name)
        async with self._lock:
            if self._session is None and (self._session_task is None or self._session_task.done()):
                self._ready = asyncio.Event()
                self._close_requested = asyncio.Event()
                self._connect_error = None
                self._session_task = asyncio.create_task(self._run_session())
            ready = self._ready
        await ready.wait()
        error = self._connect_error
        if error is not None:
            detail = "连接被拒绝或中断" if isinstance(error, asyncio.CancelledError) else str(error)
            raise MCPConnectionError(
                f"连接 MCP Server [{self.server_name}] 失败: {detail or type(error).__name__}",
                server_name=self.server_name,
            ) from error
        if self._session is None:
            raise MCPConnectionError("MCP 会话已关闭", server_name=self.server_name)

    async def close(self) -> None:
        """关闭 MCP 会话与底层 HTTP 连接池。"""
        async with self._lock:
            task = self._session_task
            self._session_task = None
            self._session = None
            if task is None or task.done():
                return
            self._close_requested.set()
        await self._await_session_task(task)

    async def _await_session_task(self, task: asyncio.Task[None]) -> None:
        """等待宿主任务完成清理；宿主任务自身被取消时只记录日志，不误伤调用方。"""
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            if not task.cancelled():
                raise
            logger.warning("MCP session host task was cancelled server=%s", self.server_name)

    async def _run_session(self) -> None:
        """会话宿主任务：所有异步上下文都在本任务内进入与退出，任意任务调用 close 均安全。"""
        stack = AsyncExitStack()
        try:
            await self._host_session(stack)
        finally:
            self._session = None
            self._ready.set()
            await self._aclose_quietly(stack, connect_failed=self._connect_error is not None)

    async def _host_session(self, stack: AsyncExitStack) -> None:
        """建立会话并挂起等待关闭信号。"""
        try:
            session = await self._open_session(stack)
        except (Exception, asyncio.CancelledError) as exc:
            # httpx 在连接被拒绝时可能以 CancelledError 冒泡，统一按连接失败处理。
            self._connect_error = exc
            return
        self._session = session
        self._ready.set()
        await self._close_requested.wait()

    async def _open_session(self, stack: AsyncExitStack) -> ClientSession:
        """按顺序进入 HTTP 客户端、传输层与 ClientSession 上下文并完成初始化握手。"""
        http_client = httpx.AsyncClient(
            timeout=httpx.Timeout(self._timeout_sec, read=self._timeout_sec),
            trust_env=not _is_loopback_url(self.config.url),
        )
        await stack.enter_async_context(http_client)
        streams = await stack.enter_async_context(
            streamable_http_client(self.config.url, http_client=http_client)
        )
        session = await stack.enter_async_context(ClientSession(streams[0], streams[1]))
        await asyncio.wait_for(session.initialize(), timeout=self._timeout_sec)
        return session

    async def _aclose_quietly(self, stack: AsyncExitStack, connect_failed: bool = False) -> None:
        """退出全部上下文；关闭失败只记录日志，不向上掩盖原始错误。"""
        try:
            await stack.aclose()
        except Exception as exc:
            # 连接失败时任务组会再次报告同一个底层错误，无需重复告警。
            log = logger.debug if connect_failed else logger.warning
            log("MCP session close failed server=%s err=%s", self.server_name, exc)

    async def health_check(self) -> bool:
        """探测会话连通性。"""
        try:
            await self._ensure_session()
            await asyncio.wait_for(self._session.list_tools(), timeout=self._timeout_sec)  # type: ignore[union-attr]
            return True
        except Exception as exc:
            logger.warning("MCP health check failed server=%s err=%s", self.server_name, exc)
            await self.close()
            return False

    async def list_tools(self) -> list[MCPToolSpec]:
        """列举该 MCP Server 注册的所有工具及 JSON Schema。"""
        session = await self._ensure_session()
        try:
            response = await asyncio.wait_for(session.list_tools(), timeout=self._timeout_sec)
        except Exception as exc:
            await self.close()
            raise MCPConnectionError(
                f"获取工具列表失败 [{self.server_name}]: {exc}",
                server_name=self.server_name,
            ) from exc

        specs: list[MCPToolSpec] = []
        for tool in getattr(response, "tools", []):
            input_schema = getattr(tool, "input_schema", None) or getattr(tool, "inputSchema", None) or {}
            specs.append(
                MCPToolSpec(
                    server_name=self.server_name,
                    domain=self.domain,
                    name=tool.name,
                    description=tool.description or "",
                    input_schema=dict(input_schema),
                )
            )
        return specs

    async def call_tool(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """调用指定 MCP 工具；若连接断开则自动重连一次。"""
        session = await self._ensure_session()
        try:
            result = await asyncio.wait_for(
                session.call_tool(tool_name, arguments=arguments),
                timeout=self._timeout_sec,
            )
            return _extract_call_result(tool_name, result)
        except MCPToolExecutionError:
            raise
        except Exception as exc:
            logger.warning("MCP call_tool failed tool=%s err=%s; retrying reconnect", tool_name, exc)
            await self.close()
            return await self._retry_call_once(tool_name, arguments)

    async def _retry_call_once(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """重连并重放单次只读工具调用。"""
        session = await self._ensure_session()
        try:
            result = await asyncio.wait_for(
                session.call_tool(tool_name, arguments=arguments),
                timeout=self._timeout_sec,
            )
            return _extract_call_result(tool_name, result)
        except MCPToolExecutionError:
            raise
        except Exception as exc:
            await self.close()
            raise MCPConnectionError(
                f"调用 MCP 工具 {tool_name} 传输失败: {exc}",
                server_name=self.server_name,
            ) from exc

    async def _ensure_session(self) -> ClientSession:
        """确保存在可用 ClientSession。"""
        if self._session is None:
            await self.connect()
        if self._session is None:
            raise MCPConnectionError("MCP 会话未建立", server_name=self.server_name)
        return self._session
