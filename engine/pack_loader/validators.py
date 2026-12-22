"""Project Pack 校验、防密钥泄漏扫描、哈希指纹与咨询锁 ID 派生。"""
from __future__ import annotations

import hashlib
from pathlib import Path
import re
from typing import Any, Sequence

from engine.pack_loader.exceptions import PackSecretLeakError, PackValidationError

PROJECT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,63}$")
_SECRET_KEY_FRAGMENTS = (
    "api_key",
    "apikey",
    "secret_key",
    "access_key",
    "private_key",
    "password",
    "passwd",
    "admin_token",
    "auth_token",
    "bearer_token",
    "database_url",
    "mysql_password",
    "postgres_password",
)
_SECRET_VALUE_PATTERNS = (
    re.compile(r"sk-[A-Za-z0-9_-]{16,}"),
    re.compile(r"AIza[0-9A-Za-z_-]{20,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"postgresql(?:\+\w+)?://[^:\s]+:[^@\s]+@"),
    re.compile(r"mysql(?:\+\w+)?://[^:\s]+:[^@\s]+@"),
)
_ADVISORY_LOCK_MODULO = 2_147_000_000
_ADVISORY_LOCK_OFFSET = 10_000


def validate_project_id(project_id: str) -> str:
    """校验 project_id 命名格式（小写字母、数字、下划线或短横线）。"""
    clean = (project_id or "").strip()
    if not PROJECT_ID_RE.match(clean):
        raise PackValidationError(
            f"非法的 project_id '{project_id}'，必须匹配 {PROJECT_ID_RE.pattern}"
        )
    return clean


def _check_secret_value(value: str, location: str) -> None:
    for pattern in _SECRET_VALUE_PATTERNS:
        if pattern.search(value):
            raise PackSecretLeakError(f"Pack 配置疑似包含明文密钥或带密码连接串: {location}")


def _scan_mapping(data: Any, location: str) -> None:
    if isinstance(data, dict):
        for raw_key, val in data.items():
            key_str = str(raw_key)
            key_low = key_str.lower()
            child_loc = f"{location}.{key_str}"
            if any(frag in key_low for frag in _SECRET_KEY_FRAGMENTS):
                if isinstance(val, str) and val.strip():
                    raise PackSecretLeakError(f"Pack 禁止配置敏感凭据字段: {child_loc}")
            _scan_mapping(val, child_loc)
        return
    if isinstance(data, list):
        for idx, item in enumerate(data):
            _scan_mapping(item, f"{location}[{idx}]")
        return
    if isinstance(data, str) and data.strip():
        _check_secret_value(data, location)


def scan_pack_for_secrets(parsed_files: dict[str, Any], raw_texts: dict[str, str]) -> None:
    """扫描 Pack 配置文件，禁止明文密钥/密码进入可分发 Pack。"""
    for filename, payload in parsed_files.items():
        _scan_mapping(payload, filename)
    for filename, raw_text in raw_texts.items():
        _check_secret_value(raw_text, filename)


def compute_pack_hash(file_bytes: dict[str, bytes]) -> str:
    """对 Pack 配置文件字节计算确定性 SHA-256 前 16 位指纹。"""
    hasher = hashlib.sha256()
    for name in sorted(file_bytes):
        hasher.update(name.encode("utf-8"))
        hasher.update(b"\x00")
        hasher.update(file_bytes[name])
        hasher.update(b"\x00")
    return hasher.hexdigest()[:16]


def compute_schema_fingerprint(raw_bytes: bytes) -> str:
    """计算 TABLE_MANIFEST.json 的确定性 SHA-256 前 16 位指纹。"""
    if not raw_bytes:
        return ""
    return hashlib.sha256(raw_bytes).hexdigest()[:16]


def derive_advisory_lock_id(project_id: str, seed: str = "") -> int:
    """按 project_id 派生稳定的正 32 位 PostgreSQL 咨询锁 ID，避免多项目锁冲突。"""
    material = f"{project_id}:{seed}".encode("utf-8")
    digest = hashlib.sha256(material).digest()
    raw_int = int.from_bytes(digest[:4], byteorder="big", signed=False)
    return _ADVISORY_LOCK_OFFSET + (raw_int % _ADVISORY_LOCK_MODULO)


def validate_regex_patterns(patterns: Sequence[tuple[str, str]]) -> None:
    """提前校验路由配置中的正则表达式合法性。"""
    for field_name, expr in patterns:
        if not expr:
            continue
        try:
            re.compile(expr)
        except re.error as exc:
            raise PackValidationError(f"Pack 正则字段 {field_name} 编译失败: {exc}") from exc
