"""llm_app 领域异常定义。"""
from __future__ import annotations


class LLMAppError(Exception):
    """llm_app 基础领域异常。"""

    def __init__(self, message: str, code: str = "llm_app_error", status_code: int = 500) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code


class LLMProviderError(LLMAppError):
    """LLM Provider 调用失败。"""

    def __init__(self, message: str, provider: str = "", status_code: int = 502) -> None:
        super().__init__(message, code="llm_provider_error", status_code=status_code)
        self.provider = provider


class LLMRateLimitError(LLMProviderError):
    """LLM Provider 限流（429）或重试耗尽。"""

    def __init__(self, message: str, provider: str = "") -> None:
        super().__init__(message, provider=provider, status_code=429)
        self.code = "llm_rate_limit"


class LLMTimeoutError(LLMProviderError):
    """LLM Provider 请求超时。"""

    def __init__(self, message: str, provider: str = "") -> None:
        super().__init__(message, provider=provider, status_code=504)
        self.code = "llm_timeout"


class MCPConnectionError(LLMAppError):
    """MCP Server 连接或工具发现失败。"""

    def __init__(self, message: str, server_name: str = "") -> None:
        super().__init__(message, code="mcp_connection_error", status_code=503)
        self.server_name = server_name


class MCPToolExecutionError(LLMAppError):
    """MCP 工具执行失败。"""

    def __init__(self, message: str, tool_name: str = "") -> None:
        super().__init__(message, code="mcp_tool_error", status_code=502)
        self.tool_name = tool_name


class BadcaseNotFoundError(LLMAppError):
    """Badcase 记录不存在。"""

    def __init__(self, badcase_id: str) -> None:
        super().__init__(f"Badcase 不存在: {badcase_id}", code="badcase_not_found", status_code=404)


class FeedbackGraduationError(LLMAppError):
    """Badcase 沉淀至评测集或错题本失败。"""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="feedback_graduation_error", status_code=400)


class EvalRunError(LLMAppError):
    """端到端评测运行异常。"""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message, code="eval_run_error", status_code=status_code)


class GoldenQANotFoundError(LLMAppError):
    """黄金错题记录不存在。"""

    def __init__(self, qa_id: str) -> None:
        super().__init__(f"黄金错题记录不存在: {qa_id}", code="golden_qa_not_found", status_code=404)


class OptimisticLockConflictError(LLMAppError):
    """乐观锁版本冲突（如人工编辑与后台增量标过期并发碰撞）。"""

    def __init__(self, resource_id: str, expected_version: int) -> None:
        super().__init__(
            f"记录 {resource_id} 版本冲突（期望 version={expected_version}），请刷新最新数据后重试",
            code="optimistic_lock_conflict",
            status_code=409,
        )


class DraftNotFoundError(LLMAppError):
    """入库审核草稿不存在。"""

    def __init__(self, draft_id: str) -> None:
        super().__init__(f"草稿不存在: {draft_id}", code="draft_not_found", status_code=404)


class DraftValidationError(LLMAppError):
    """入库审核草稿输入或路径校验失败。"""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message, code="draft_validation_error", status_code=status_code)


class DraftStateError(LLMAppError):
    """入库审核草稿当前状态不允许该操作。"""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="draft_state_error", status_code=409)


class UnauthorizedAdminError(LLMAppError):
    """缺少有效管理员凭证或未通过身份鉴权。"""

    def __init__(self, message: str = "需要管理员权限凭证（请提供 X-Admin-Token 或配置内网网关身份头）") -> None:
        super().__init__(message, code="unauthorized_admin", status_code=401)


class ForbiddenAdminError(LLMAppError):
    """已识别用户身份但无管理操作权限。"""

    def __init__(self, message: str = "当前身份无研发管理端操作权限") -> None:
        super().__init__(message, code="forbidden_admin", status_code=403)


class ReleaseValidationError(LLMAppError):
    """发布快照校验失败或需要重建索引后才可发布。"""

    def __init__(self, message: str, code: str = "release_validation_error", status_code: int = 409) -> None:
        super().__init__(message, code=code, status_code=status_code)
