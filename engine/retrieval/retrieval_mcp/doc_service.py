"""只读游戏文档检索与目录阅读服务实现。"""
from __future__ import annotations

import asyncio
import inspect
import logging
import time
from typing import Any

from engine.retrieval.rag_core import RetrievalConfig
from engine.retrieval.retrieval_mcp.config import (
    DOC_PARENT_SUFFIX,
    MAX_SEARCH_TOP_K,
    RetrievalMCPSettings,
)
from engine.retrieval.retrieval_mcp.exceptions import DocumentNotFoundError, SectionNotFoundError
from engine.retrieval.retrieval_mcp.interfaces import BaseDocService, BaseParentStore, BaseRetrievalConfigStore
from engine.retrieval.retrieval_mcp.retrieval_config_store import default_retrieval_config_payload
from engine.retrieval.retrieval_mcp.schemas import (
    DocListItem,
    DocOutlineResponse,
    ListGameDocsResponse,
    OutlineNode,
    ReadDocSectionResponse,
    SearchGameDocsResponse,
)

logger = logging.getLogger(__name__)
_MS_PER_SECOND = 1000.0
_HEADING_SEP = " > "


def _clamp_top_k(top_k: int) -> int:
    return max(1, min(int(top_k), MAX_SEARCH_TOP_K))


def _accepts_index_namespace(fn: Any) -> bool:
    try:
        return "index_namespace" in inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False


def _match_section_node(
    doc_nodes: list[dict[str, Any]],
    target: str,
) -> dict[str, Any] | None:
    for node in doc_nodes:
        if str(node.get("heading_path", "")) == target or str(node.get("parent_id", "")) == target:
            return node
    suffix = f"{_HEADING_SEP}{target}"
    for node in doc_nodes:
        if str(node.get("heading_path", "")).endswith(suffix):
            return node
    return None


class DocService(BaseDocService):
    """基于注入的 BaseParentStore 与 HybridRetriever 提供只读文档工具能力。"""

    def __init__(
        self,
        parent_store: BaseParentStore,
        retriever: Any,
        settings: RetrievalMCPSettings | None = None,
        retrieval_config_store: BaseRetrievalConfigStore | None = None,
    ) -> None:
        self._parent_store = parent_store
        self._retriever = retriever
        self._settings = settings or RetrievalMCPSettings()
        self._config_store = retrieval_config_store

    def _resolve_active_config(self, top_k: int | None) -> tuple[RetrievalConfig, float]:
        if self._config_store is not None:
            stored = self._config_store.get_config()
        else:
            stored = default_retrieval_config_payload(self._settings.refusal_top1_threshold)
        cfg_dict = stored.model_dump(exclude={"refusal_top1_threshold", "updated_at"})
        if top_k is not None:
            cfg_dict["top_k"] = _clamp_top_k(top_k)
        return RetrievalConfig.from_dict(cfg_dict), stored.refusal_top1_threshold

    async def search_game_docs(
        self,
        query: str,
        top_k: int | None = None,
        index_namespace: str | None = None,
    ) -> SearchGameDocsResponse:
        """按全局固定检索配置调用混合检索管道（经由 asyncio.to_thread 防阻塞）。"""
        t0 = time.perf_counter()
        cfg, refusal_threshold = await asyncio.to_thread(self._resolve_active_config, top_k)
        try:
            if index_namespace is not None and _accepts_index_namespace(
                self._retriever.retrieve_structured
            ):
                raw = await asyncio.to_thread(
                    self._retriever.retrieve_structured,
                    query,
                    cfg,
                    refusal_threshold,
                    index_namespace=index_namespace,
                )
            else:
                raw = await asyncio.to_thread(
                    self._retriever.retrieve_structured,
                    query,
                    cfg,
                    refusal_threshold,
                )
        except Exception as exc:
            logger.exception("search_game_docs failed: top_k=%d err=%s", cfg.top_k, exc)
            raise
        resp = SearchGameDocsResponse.model_validate(raw)
        elapsed_ms = int(round((time.perf_counter() - t0) * _MS_PER_SECOND))
        logger.info(
            "search_game_docs completed: top_k=%d chunks=%d top1=%.4f elapsed_ms=%d",
            cfg.top_k,
            len(resp.chunks),
            resp.top1_score,
            elapsed_ms,
        )
        return resp

    async def list_game_docs(self, keyword: str = "") -> ListGameDocsResponse:
        """从父节点索引聚合文档清单并按关键词过滤。"""
        parents = await asyncio.to_thread(self._parent_store.get_all_parents)
        grouped: dict[str, dict[str, Any]] = {}
        for parent_id, node in parents.items():
            doc_id = str(node.get("doc_id") or "")
            if not doc_id:
                continue
            bucket = grouped.setdefault(doc_id, {"doc_hash": "", "section_count": 0, "char_len": 0})
            if parent_id == f"{doc_id}{DOC_PARENT_SUFFIX}" or int(node.get("level", 0)) == 0:
                bucket["doc_hash"] = str(node.get("content_hash", ""))
                bucket["char_len"] = int(node.get("char_len", 0))
            else:
                bucket["section_count"] += 1

        needle = keyword.strip().lower()
        docs = [
            DocListItem(
                doc_id=doc_id,
                doc_hash=info["doc_hash"],
                section_count=info["section_count"],
                char_len=info["char_len"],
            )
            for doc_id, info in sorted(grouped.items())
            if not needle or needle in doc_id.lower()
        ]
        return ListGameDocsResponse(keyword=keyword, total=len(docs), docs=docs)

    async def get_doc_outline(self, doc_id: str) -> DocOutlineResponse:
        """返回指定文档的多级标题目录树（level 0/2/3）。"""
        parents = await asyncio.to_thread(self._parent_store.get_all_parents)
        doc_nodes = [node for node in parents.values() if node.get("doc_id") == doc_id]
        doc_key = f"{doc_id}{DOC_PARENT_SUFFIX}"
        if not doc_nodes and doc_key not in parents:
            raise DocumentNotFoundError(doc_id)

        doc_hash = str((parents.get(doc_key) or {}).get("content_hash", ""))
        nodes = [
            OutlineNode(
                parent_id=str(node.get("parent_id", "")),
                level=int(node.get("level", 0)),
                heading_path=str(node.get("heading_path", "")),
                char_len=int(node.get("char_len", 0)),
            )
            for node in doc_nodes
        ]
        return DocOutlineResponse(doc_id=doc_id, doc_hash=doc_hash, nodes=nodes)

    async def read_doc_section(
        self,
        doc_id: str,
        heading_path: str = "",
        full_doc: bool = False,
    ) -> ReadDocSectionResponse:
        """读取指定章节父块或整篇 #DOC 原文。"""
        parents = await asyncio.to_thread(self._parent_store.get_all_parents)
        doc_nodes = [node for node in parents.values() if node.get("doc_id") == doc_id]
        doc_key = f"{doc_id}{DOC_PARENT_SUFFIX}"
        if not doc_nodes and doc_key not in parents:
            raise DocumentNotFoundError(doc_id)

        doc_node = parents.get(doc_key)
        doc_hash = str((doc_node or {}).get("content_hash", ""))
        target = heading_path.strip()

        if full_doc or not target:
            if doc_node is None:
                raise DocumentNotFoundError(doc_id)
            text = str(doc_node.get("text", ""))
            return ReadDocSectionResponse(
                doc_id=doc_id,
                doc_hash=doc_hash,
                parent_id=str(doc_node.get("parent_id", doc_key)),
                heading_path=str(doc_node.get("heading_path", "")),
                full_doc=True,
                char_len=int(doc_node.get("char_len", len(text))),
                text=text,
            )

        matched = _match_section_node(doc_nodes, target)
        if matched is None:
            raise SectionNotFoundError(doc_id, heading_path)
        text = str(matched.get("text", ""))
        return ReadDocSectionResponse(
            doc_id=doc_id,
            doc_hash=doc_hash,
            parent_id=str(matched.get("parent_id", "")),
            heading_path=str(matched.get("heading_path", "")),
            full_doc=False,
            char_len=int(matched.get("char_len", len(text))),
            text=text,
        )
