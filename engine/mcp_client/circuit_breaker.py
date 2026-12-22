"""MCP Server 熔断器：防止离线或超时 MCP 服务拖垮问答主链路。"""
from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass

from engine.config import (
    DEFAULT_MCP_CB_FAILURE_THRESHOLD,
    DEFAULT_MCP_CB_RECOVERY_SEC,
    CircuitState,
)

logger = logging.getLogger(__name__)


@dataclass
class CircuitSnapshot:
    """单个 MCP Server 熔断器当前可观测快照。"""

    server_name: str
    state: CircuitState
    consecutive_failures: int
    retry_after_sec: float
    last_error: str


class MCPCircuitBreaker:
    """按 MCP Server 隔离的轻量熔断器（CLOSED -> OPEN -> HALF_OPEN）。"""

    def __init__(
        self,
        server_name: str,
        failure_threshold: int = DEFAULT_MCP_CB_FAILURE_THRESHOLD,
        recovery_sec: float = DEFAULT_MCP_CB_RECOVERY_SEC,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._server_name = server_name
        self._failure_threshold = max(1, failure_threshold)
        self._recovery_sec = max(1.0, recovery_sec)
        self._clock = clock or time.monotonic
        self._state = CircuitState.CLOSED
        self._consecutive_failures = 0
        self._opened_at: float | None = None
        self._last_error = ""

    @property
    def state(self) -> CircuitState:
        """返回当前熔断状态（若 OPEN 已过冷却期则自动转入 HALF_OPEN）。"""
        if self._state == CircuitState.OPEN and self._opened_at is not None:
            if (self._clock() - self._opened_at) >= self._recovery_sec:
                self._state = CircuitState.HALF_OPEN
        return self._state

    def allow_request(self) -> bool:
        """判断当前是否允许放行请求（CLOSED/HALF_OPEN 放行，OPEN 快速失败）。"""
        return self.state != CircuitState.OPEN

    def record_success(self) -> None:
        """记录成功调用并闭合熔断器。"""
        if self._state != CircuitState.CLOSED:
            logger.info("MCP circuit closed (recovered) server=%s", self._server_name)
        self._state = CircuitState.CLOSED
        self._consecutive_failures = 0
        self._opened_at = None
        self._last_error = ""

    def record_failure(self, error_detail: str = "") -> None:
        """记录连接/超时类传输失败；达到阈值或半开探测失败时打开熔断器。"""
        self._consecutive_failures += 1
        self._last_error = error_detail[:200]
        if self._state == CircuitState.HALF_OPEN or self._consecutive_failures >= self._failure_threshold:
            self._state = CircuitState.OPEN
            self._opened_at = self._clock()
            logger.warning(
                "MCP circuit opened server=%s failures=%d recovery_sec=%.1f err=%s",
                self._server_name,
                self._consecutive_failures,
                self._recovery_sec,
                self._last_error,
            )

    def snapshot(self) -> CircuitSnapshot:
        """返回当前状态快照（供健康检查与日志诊断使用）。"""
        current = self.state
        retry_after = 0.0
        if current == CircuitState.OPEN and self._opened_at is not None:
            retry_after = max(0.0, self._recovery_sec - (self._clock() - self._opened_at))
        return CircuitSnapshot(
            server_name=self._server_name,
            state=current,
            consecutive_failures=self._consecutive_failures,
            retry_after_sec=round(retry_after, 2),
            last_error=self._last_error,
        )
