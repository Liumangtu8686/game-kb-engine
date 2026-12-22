"""MCP Client 抽象基类定义。"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from engine.schemas import MCPToolSpec


class BaseMCPClient(ABC):
    """只读/动态 MCP Server 客户端抽象基类。"""

    server_name: str
    domain: str

    @abstractmethod
    async def connect(self) -> None:
        """建立与 MCP Server 的连接并完成会话初始化。"""

    @abstractmethod
    async def close(self) -> None:
        """安全关闭连接并释放底层传输资源。"""

    @abstractmethod
    async def health_check(self) -> bool:
        """检查 MCP Server 会话是否可用。"""

    @abstractmethod
    async def list_tools(self) -> list[MCPToolSpec]:
        """发现并列举该 Server 暴露的工具元数据。"""

    @abstractmethod
    async def call_tool(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """调用指定工具并返回结构化 JSON 字典。"""
