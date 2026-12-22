"""读写项目 .env 中的 LLM Provider 配置（严禁明文外泄 API Key）。"""
from __future__ import annotations

import os
from pathlib import Path
import threading

from pydantic import BaseModel, Field

from engine.config import BASE_DIR, LLMAppSettings, LLMProvider
from engine.exceptions import LLMAppError

_MASK_MIN_LEN = 8
_MASK_PREFIX_LEN = 3
_MASK_SUFFIX_LEN = 4


def mask_api_key(key: str) -> str:
    """对 API Key 做脱敏展示，绝不在接口返回明文密钥。"""
    clean = (key or "").strip()
    if not clean:
        return ""
    if len(clean) < _MASK_MIN_LEN:
        return "****"
    return f"{clean[:_MASK_PREFIX_LEN]}****{clean[-_MASK_SUFFIX_LEN:]}"


class EnvProviderConfig(BaseModel):
    """单个 Provider 的脱敏环境配置。"""

    model: str = ""
    base_url: str = ""
    has_api_key: bool = False
    api_key_masked: str = ""


class EnvConfigResponse(BaseModel):
    """GET/PUT /api/config/env 响应结构。"""

    default_provider: LLMProvider
    doc_assets_base_url: str = ""
    providers: dict[str, EnvProviderConfig] = Field(default_factory=dict)


class EnvConfigUpdateRequest(BaseModel):
    """保存前端左侧模型配置到 .env 的请求体。"""

    provider: LLMProvider
    model: str = ""
    base_url: str = ""
    api_key: str = ""


def _upsert_dotenv_lines(lines: list[str], updates: dict[str, str]) -> list[str]:
    """原地更新 .env 行列表（保留注释与无关环境变量），缺失键追加到末尾。"""
    remaining = dict(updates)
    result: list[str] = []
    for raw in lines:
        stripped = raw.strip()
        if not stripped or stripped.startswith("#") or "=" not in raw:
            result.append(raw)
            continue
        key = raw.split("=", 1)[0].strip()
        if key in remaining:
            result.append(f"{key}={remaining.pop(key)}")
        else:
            result.append(raw)
    if remaining:
        if result and result[-1].strip():
            result.append("")
        for key, val in remaining.items():
            result.append(f"{key}={val}")
    return result


class EnvConfigService:
    """管理 .env 与内存 LLMAppSettings 的同步读取和原子写入。"""

    def __init__(self, settings: LLMAppSettings, env_path: Path | None = None) -> None:
        self._settings = settings
        self._env_path = env_path or (BASE_DIR / ".env")
        self._lock = threading.RLock()

    def _infer_default_provider(self) -> LLMProvider:
        configured = (self._settings.default_llm_provider or "").strip().lower()
        for item in LLMProvider:
            if item.value == configured:
                return item
        if self._settings.deepseek_api_key.strip():
            return LLMProvider.DEEPSEEK
        if self._settings.openai_api_key.strip():
            return LLMProvider.OPENAI
        if self._settings.gemini_api_key.strip():
            return LLMProvider.GEMINI
        return LLMProvider.DEEPSEEK

    def get_config(self) -> EnvConfigResponse:
        """返回各 Provider 的当前 .env 配置（仅脱敏状态）。"""
        with self._lock:
            s = self._settings
            providers = {
                LLMProvider.DEEPSEEK.value: EnvProviderConfig(
                    model=s.deepseek_default_model,
                    base_url=s.deepseek_base_url,
                    has_api_key=bool(s.deepseek_api_key.strip()),
                    api_key_masked=mask_api_key(s.deepseek_api_key),
                ),
                LLMProvider.OPENAI.value: EnvProviderConfig(
                    model=s.openai_default_model,
                    base_url=s.openai_base_url,
                    has_api_key=bool(s.openai_api_key.strip()),
                    api_key_masked=mask_api_key(s.openai_api_key),
                ),
                LLMProvider.GEMINI.value: EnvProviderConfig(
                    model=s.gemini_default_model,
                    base_url="",
                    has_api_key=bool(s.gemini_api_key.strip()),
                    api_key_masked=mask_api_key(s.gemini_api_key),
                ),
            }
            return EnvConfigResponse(
                default_provider=self._infer_default_provider(),
                doc_assets_base_url=(s.doc_assets_base_url or "").strip().rstrip("/"),
                providers=providers,
            )

    def _build_updates(self, req: EnvConfigUpdateRequest) -> dict[str, str]:
        updates: dict[str, str] = {"DEFAULT_LLM_PROVIDER": req.provider.value}
        model = req.model.strip()
        base_url = req.base_url.strip()
        api_key = req.api_key.strip()

        if req.provider == LLMProvider.DEEPSEEK:
            if model:
                updates["DEEPSEEK_DEFAULT_MODEL"] = model
                self._settings.deepseek_default_model = model
            if base_url:
                updates["DEEPSEEK_BASE_URL"] = base_url
                self._settings.deepseek_base_url = base_url
            if api_key:
                updates["DEEPSEEK_API_KEY"] = api_key
                self._settings.deepseek_api_key = api_key
        elif req.provider == LLMProvider.OPENAI:
            if model:
                updates["OPENAI_DEFAULT_MODEL"] = model
                self._settings.openai_default_model = model
            if base_url:
                updates["OPENAI_BASE_URL"] = base_url
                self._settings.openai_base_url = base_url
            if api_key:
                updates["OPENAI_API_KEY"] = api_key
                self._settings.openai_api_key = api_key
        elif req.provider == LLMProvider.GEMINI:
            if model:
                updates["GEMINI_DEFAULT_MODEL"] = model
                self._settings.gemini_default_model = model
            if api_key:
                updates["GEMINI_API_KEY"] = api_key
                self._settings.gemini_api_key = api_key

        self._settings.default_llm_provider = req.provider.value
        return updates

    def update_config(self, req: EnvConfigUpdateRequest) -> EnvConfigResponse:
        """更新 .env 文件并同步刷新内存配置与进程环境变量。"""
        with self._lock:
            updates = self._build_updates(req)
            try:
                existing = (
                    self._env_path.read_text(encoding="utf-8").splitlines()
                    if self._env_path.exists()
                    else []
                )
                merged = _upsert_dotenv_lines(existing, updates)
                tmp_path = self._env_path.with_suffix(".env.tmp")
                tmp_path.write_text("\n".join(merged) + "\n", encoding="utf-8")
                os.replace(tmp_path, self._env_path)
                for key, val in updates.items():
                    os.environ[key] = val
            except Exception as exc:
                raise LLMAppError(
                    f"写入 .env 失败: {exc}",
                    code="env_write_error",
                    status_code=500,
                ) from exc
            return self.get_config()
