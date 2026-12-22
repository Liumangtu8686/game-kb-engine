"""retrieval_mcp (:8790) 离线评测 HTTP 客户端实现。"""
from __future__ import annotations

import logging
from typing import Any

import httpx

from engine.config import (
    ADMIN_TOKEN_HEADER,
    DEFAULT_EVAL_SEARCH_TIMEOUT_SEC,
    DEFAULT_HTTP_TIMEOUT_SEC,
    DEFAULT_INDEX_NAMESPACE,
    LLMAppSettings,
)
from apps.workbench.eval_lab.interfaces import RetrievalEvalClient
from apps.workbench.eval_lab.schemas import (
    DocIndexResponse,
    EvalDocPreviewResponse,
    NamespaceInfo,
    RerankTestResponse,
    RetrievalEvalSearchResponse,
)
from engine.exceptions import LLMAppError

logger = logging.getLogger(__name__)


class HttpRetrievalEvalClient(RetrievalEvalClient):
    """通过本地 HTTP Admin 契约调用 retrieval_mcp 的离线评测客户端。"""

    def __init__(self, http_client: httpx.AsyncClient, settings: LLMAppSettings) -> None:
        self._http = http_client
        self._settings = settings

    def _headers(self) -> dict[str, str]:
        token = self._settings.retrieval_mcp_admin_token.strip()
        return {ADMIN_TOKEN_HEADER: token} if token else {}

    def _url(self, path: str) -> str:
        base = self._settings.retrieval_mcp_admin_url.rstrip("/")
        return f"{base}{path}"

    async def _request_json(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        timeout_sec: float = DEFAULT_HTTP_TIMEOUT_SEC,
    ) -> dict[str, Any]:
        url = self._url(path)
        try:
            resp = await self._http.request(
                method=method,
                url=url,
                params=params,
                json=json_body,
                headers=self._headers(),
                timeout=timeout_sec,
            )
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPStatusError as exc:
            detail = exc.response.text[:300]
            raise LLMAppError(
                f"retrieval_mcp 请求失败 ({exc.response.status_code}): {detail}",
                code="retrieval_eval_http_error",
                status_code=exc.response.status_code,
            ) from exc
        except (httpx.RequestError, ValueError) as exc:
            logger.warning("调用 retrieval_mcp 失败 method=%s url=%s err=%s", method, url, exc)
            raise LLMAppError(
                f"无法连接 retrieval_mcp ({path}): {exc}",
                code="retrieval_eval_unreachable",
                status_code=502,
            ) from exc

    async def get_namespaces(self) -> list[NamespaceInfo]:
        data = await self._request_json("GET", "/admin/eval/namespaces")
        raw_list = data.get("namespaces", [])
        return [NamespaceInfo.model_validate(row) for row in raw_list]

    async def get_doc_index(self, index_namespace: str = DEFAULT_INDEX_NAMESPACE) -> DocIndexResponse:
        data = await self._request_json(
            "GET",
            "/admin/eval/doc-index",
            params={"index_namespace": index_namespace},
        )
        return DocIndexResponse.model_validate(data)

    async def search_eval(
        self,
        query: str,
        index_namespace: str = DEFAULT_INDEX_NAMESPACE,
        config_override: dict[str, Any] | None = None,
        top_k: int | None = None,
    ) -> RetrievalEvalSearchResponse:
        body: dict[str, Any] = {
            "query": query,
            "index_namespace": index_namespace,
            "config_override": config_override or {},
            "top_k": top_k,
        }
        data = await self._request_json(
            "POST",
            "/admin/eval/search",
            json_body=body,
            timeout_sec=DEFAULT_EVAL_SEARCH_TIMEOUT_SEC,
        )
        return RetrievalEvalSearchResponse.model_validate(data)

    async def reload_admin(self) -> bool:
        try:
            await self._request_json("POST", "/admin/reload")
            return True
        except LLMAppError as exc:
            logger.warning("通知 retrieval_mcp /admin/reload 失败: %s", exc.message)
            return False

    async def test_rerank(self, payload: dict[str, Any]) -> RerankTestResponse:
        data = await self._request_json(
            "POST",
            "/admin/eval/rerank-test",
            json_body=payload,
            timeout_sec=DEFAULT_EVAL_SEARCH_TIMEOUT_SEC,
        )
        return RerankTestResponse.model_validate(data)

    async def get_doc_preview(
        self,
        doc_id: str,
        index_namespace: str = DEFAULT_INDEX_NAMESPACE,
    ) -> EvalDocPreviewResponse:
        data = await self._request_json(
            "GET",
            "/admin/eval/doc-preview",
            params={"doc_id": doc_id, "index_namespace": index_namespace},
        )
        return EvalDocPreviewResponse.model_validate(data)
