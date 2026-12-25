"""LLM Client 工厂与运行时配置回退解析。"""
from __future__ import annotations

from engine.config import LLMAppSettings, LLMProvider
from engine.exceptions import LLMProviderError
from engine.llm.base import BaseLLMClient
from engine.llm.gemini_client import GeminiClient
from engine.llm.openai_compat import DeepSeekClient, OpenAIClient
from engine.schemas import ProviderRuntimeConfig


def resolve_provider_runtime_config(
    runtime: ProviderRuntimeConfig,
    settings: LLMAppSettings,
    registered_providers: set[LLMProvider] | None = None,
) -> ProviderRuntimeConfig:
    """将请求体配置与服务端环境变量回退合并，不修改入参且绝不外泄密钥。"""
    resolved = runtime.model_copy(deep=True)
    if "provider" not in runtime.model_fields_set and settings.default_llm_provider.strip():
        try:
            candidate = LLMProvider(settings.default_llm_provider.strip().lower())
            if registered_providers is None or candidate in registered_providers:
                resolved.provider = candidate
        except ValueError:
            pass
    if resolved.provider == LLMProvider.DEEPSEEK:
        resolved.api_key = resolved.api_key.strip() or settings.deepseek_api_key
        resolved.base_url = resolved.base_url.strip() or settings.deepseek_base_url
        resolved.model = resolved.model.strip() or settings.deepseek_default_model
    elif resolved.provider == LLMProvider.OPENAI:
        resolved.api_key = resolved.api_key.strip() or settings.openai_api_key
        resolved.base_url = resolved.base_url.strip() or settings.openai_base_url
        resolved.model = resolved.model.strip() or settings.openai_default_model
    elif resolved.provider == LLMProvider.GEMINI:
        resolved.api_key = resolved.api_key.strip() or settings.gemini_api_key
        resolved.model = resolved.model.strip() or settings.gemini_default_model
    return resolved


def create_llm_client(provider: LLMProvider) -> BaseLLMClient:
    """按 Provider 枚举构建对应的原生异步适配器实例。"""
    if provider == LLMProvider.DEEPSEEK:
        return DeepSeekClient()
    if provider == LLMProvider.OPENAI:
        return OpenAIClient()
    if provider == LLMProvider.GEMINI:
        return GeminiClient()
    raise LLMProviderError(f"不支持的 LLM Provider: {provider}", provider=str(provider), status_code=400)


class LLMClientFactory:
    """可注入 Mock Client 的 LLM 适配器工厂（便于单测与服务注入）。"""

    def __init__(
        self,
        settings: LLMAppSettings,
        clients: dict[LLMProvider, BaseLLMClient] | None = None,
    ) -> None:
        self._settings = settings
        self._clients: dict[LLMProvider, BaseLLMClient] = dict(clients) if clients is not None else {
            LLMProvider.DEEPSEEK: DeepSeekClient(),
            LLMProvider.OPENAI: OpenAIClient(),
            LLMProvider.GEMINI: GeminiClient(),
        }

    def get_client(self, provider: LLMProvider) -> BaseLLMClient:
        """获取指定 Provider 的适配器实例。"""
        client = self._clients.get(provider)
        if client is None:
            raise LLMProviderError(
                f"未注册的 LLM Provider: {provider.value}",
                provider=provider.value,
                status_code=400,
            )
        return client

    def resolve_config(self, runtime: ProviderRuntimeConfig) -> ProviderRuntimeConfig:
        """结合服务端环境变量解析最终运行时配置。"""
        return resolve_provider_runtime_config(
            runtime,
            self._settings,
            registered_providers=set(self._clients.keys()),
        )
