"""Project Pack 加载与跨服务握手领域异常。"""
from __future__ import annotations


class PackLoaderError(Exception):
    """Project Pack 加载基础异常。"""

    code = "pack_loader_error"

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        if code:
            self.code = code


class PackNotFoundError(PackLoaderError):
    """指定的 PROJECT_PACK 目录或必要清单不存在。"""

    code = "pack_not_found"


class PackValidationError(PackLoaderError):
    """Pack YAML 配置格式、字段校验或引用路径不合法。"""

    code = "pack_validation_error"


class PackSecretLeakError(PackLoaderError):
    """检测到 Pack 文件中混入密钥、口令或敏感凭据。"""

    code = "pack_secret_leak"


class ProjectHandshakeMismatchError(PackLoaderError):
    """跨服务启动握手校验失败（project_id 缺失或不匹配）。"""

    code = "project_handshake_mismatch"
