"""Cross-Encoder 精排适配器（支持本地模型与主流线上 Rerank API 双模式）。"""
from __future__ import annotations

import json
import logging
import os
import re
from typing import Any
import urllib.error
import urllib.request

from engine.retrieval.rag_core.config import RetrievalConfig
from engine.retrieval.rag_core.constants import (
    API_RERANK_MODE,
    DEFAULT_RERANK_API_TIMEOUT_SEC,
    DEFAULT_RERANK_MODE,
    DEFAULT_RERANK_PROVIDER,
    FALLBACK_SCORE_OFFSET,
    HTTP_ERR_SNIPPET_LEN,
    LOCALHOST_PREFIXES,
    MIN_RERANK_API_TIMEOUT_SEC,
    RERANK_PROVIDER_MAP,
)
from engine.retrieval.rag_core.exceptions import RerankAPIError
from engine.retrieval.rag_core.interfaces import BaseReranker

logger = logging.getLogger(__name__)


def describe_rerank_failure(exc: Exception, cfg: RetrievalConfig) -> str:
    """将线上精排故障转换为可直接展示给策划/运维的诊断信息。"""
    raw = str(exc).strip() or type(exc).__name__
    lowered = raw.lower()
    status_match = re.search(r"\b(?:http\s*)?(401|402|403|408|429|5\d{2})\b", raw, re.IGNORECASE)
    status = int(status_match.group(1)) if status_match else None
    provider = (cfg.rerank_api_provider or DEFAULT_RERANK_PROVIDER).strip() or DEFAULT_RERANK_PROVIDER
    url, _, model, _ = resolve_rerank_api_settings(cfg)

    if status == 402 or any(token in lowered for token in ("quota", "insufficient", "balance", "credit", "余额", "额度")):
        reason = "服务商额度或余额不足"
        action = "请检查服务商余额、模型计费和项目额度，补充额度后再启用线上精排"
    elif status == 429 or "rate limit" in lowered or "ratelimit" in lowered or "too many" in lowered:
        reason = "服务商请求频率受限"
        action = "请降低并发或等待限流窗口恢复，也可以切换本地精排"
    elif status in {401, 403} or "api key" in lowered or "unauthorized" in lowered or "forbidden" in lowered:
        reason = "API Key 无效、缺失或没有该模型权限"
        action = "请检查服务商 Key、模型权限和环境变量配置"
    elif "timed out" in lowered or "timeout" in lowered or "超时" in lowered:
        reason = "精排服务请求超时"
        action = "请检查网络和服务端延迟，或增大精排超时时间"
    elif "connection refused" in lowered or "winerror 10061" in lowered or "无法连接" in raw:
        reason = "精排服务地址无法连接"
        action = "请启动精排服务并确认地址可访问，或切换服务商/本地精排"
    else:
        reason = "精排服务返回异常"
        action = "请检查精排服务日志、模型名和兼容的 /v1/rerank 协议"

    status_text = f"HTTP {status}；" if status is not None else ""
    return (
        f"{reason}（服务商={provider}，模型={model}，地址={url or '未配置'}，{status_text}原因={raw}）。"
        f"{action}。系统已回退到 Dense/BM25 融合排序，本次问答仍可继续。"
    )


def resolve_rerank_api_settings(cfg: RetrievalConfig) -> tuple[str, str, str, str]:
    """解析线上 Rerank API 地址、协议、模型名与密钥（支持环境变量兜底）。"""
    provider_id = (cfg.rerank_api_provider or DEFAULT_RERANK_PROVIDER).strip().lower()
    preset = RERANK_PROVIDER_MAP.get(provider_id, RERANK_PROVIDER_MAP["custom"])
    url = (cfg.rerank_api_url or "").strip() or preset["default_url"]
    model = (cfg.rerank_model or "").strip() or preset["default_model"]
    protocol = preset.get("protocol", "standard")
    api_key = (
        (cfg.rerank_api_key or "").strip()
        or os.environ.get(preset.get("env_key", ""), "").strip()
        or os.environ.get("RERANK_API_KEY", "").strip()
    )
    return url, protocol, model, api_key


def _build_api_payload(protocol: str, model: str, query: str, documents: list[str]) -> dict[str, Any]:
    if protocol == "dashscope":
        return {
            "model": model,
            "input": {"query": query, "documents": documents},
            "parameters": {"top_n": len(documents), "return_documents": False},
        }
    return {
        "model": model,
        "query": query,
        "documents": documents,
        "top_n": len(documents),
    }


def _extract_result_items(data: Any) -> list[dict[str, Any]]:
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        if isinstance(data.get("results"), list):
            return data["results"]
        if isinstance(data.get("output"), dict) and isinstance(data["output"].get("results"), list):
            return data["output"]["results"]
        if isinstance(data.get("data"), list):
            return data["data"]
    raise RerankAPIError(f"线上精排 API 响应格式无法识别：{str(data)[:HTTP_ERR_SNIPPET_LEN]}")


def _align_scores(items: list[dict[str, Any]], doc_count: int) -> list[float]:
    scores = [float("-inf")] * doc_count
    for row in items:
        if not isinstance(row, dict):
            continue
        idx = row.get("index")
        sc = row.get("relevance_score")
        if sc is None:
            sc = row.get("score")
        if idx is not None and sc is not None and 0 <= int(idx) < doc_count:
            scores[int(idx)] = float(sc)
    valid = [s for s in scores if s != float("-inf")]
    fallback = (min(valid) - FALLBACK_SCORE_OFFSET) if valid else 0.0
    return [fallback if s == float("-inf") else s for s in scores]


class LocalCrossEncoderReranker(BaseReranker):
    """本地 SentenceTransformers CrossEncoder 精排实现。"""

    def __init__(self, model: Any) -> None:
        self._model = model

    def score(self, query: str, documents: list[str]) -> list[float]:
        if not documents:
            return []
        raw_scores = self._model.predict([(query, doc) for doc in documents])
        return [float(s) for s in raw_scores]


class APIReranker(BaseReranker):
    """线上 HTTP Rerank API 精排实现（兼容 SiliconFlow / Jina / Cohere / DashScope / TEI）。"""

    def __init__(self, cfg: RetrievalConfig) -> None:
        self._cfg = cfg

    def _post_json(self, url: str, payload: dict[str, Any], api_key: str) -> Any:
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        req = urllib.request.Request(
            url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        timeout = max(
            MIN_RERANK_API_TIMEOUT_SEC,
            float(self._cfg.rerank_api_timeout or DEFAULT_RERANK_API_TIMEOUT_SEC),
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")[:HTTP_ERR_SNIPPET_LEN] if exc.fp else ""
            logger.error("Rerank API HTTP error %s at %s: %s", exc.code, url, err_body)
            raise RerankAPIError(f"线上精排 API 返回 HTTP {exc.code}（{url}）：{err_body or exc.reason}") from exc
        except urllib.error.URLError as exc:
            logger.error("Rerank API connection error at %s: %s", url, exc.reason)
            raise RerankAPIError(f"无法连接线上精排 API（{url}）：{exc.reason}") from exc
        except Exception as exc:
            logger.error("Rerank API unexpected error at %s: %s", url, exc)
            raise RerankAPIError(f"线上精排 API 调用失败（{url}）：{exc}") from exc

    def score(self, query: str, documents: list[str]) -> list[float]:
        if not documents:
            return []
        url, protocol, model, api_key = resolve_rerank_api_settings(self._cfg)
        if not url:
            raise RerankAPIError("线上精排 API URL 不能为空，请在配置中填写接口地址。")
        if not api_key and not url.startswith(LOCALHOST_PREFIXES):
            raise RerankAPIError(
                f"未配置线上精排 API Key：请配置对应服务商环境变量或 RERANK_API_KEY（服务商：{self._cfg.rerank_api_provider}）。"
            )
        payload = _build_api_payload(protocol, model, query, documents)
        data = self._post_json(url, payload, api_key)
        items = _extract_result_items(data)
        return _align_scores(items, len(documents))


def create_reranker(cfg: RetrievalConfig, registry: Any) -> BaseReranker:
    """根据配置构建本地或线上精排器实例。"""
    if (cfg.rerank_mode or DEFAULT_RERANK_MODE).strip().lower() == API_RERANK_MODE:
        return APIReranker(cfg)
    return LocalCrossEncoderReranker(registry.get_rerank_model(cfg.rerank_model))
