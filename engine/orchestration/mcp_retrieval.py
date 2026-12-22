"""MCP 文档检索并发调用与 Agent 工具步执行辅助模块。"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any

from engine.config import (
    DEFAULT_GOLDEN_TOP_K,
    TOOL_SEARCH_GAME_DOCS,
    TOOL_SEARCH_GOLDEN_QA,
    LLMAppSettings,
)
from engine.mcp_client.registry import MCPRegistry
from engine.orchestration.trace_utils import (
    absorb_tool_evidence,
    elapsed_ms,
    format_tool_observation,
    summarize_tool_payload,
)
from engine.schemas import ChatTrace, MCPToolCallRecord

logger = logging.getLogger(__name__)


def _append_warning(trace: ChatTrace, text: str) -> None:
    clean = (text or "").strip()
    if clean and clean not in trace.warnings:
        trace.warnings.append(clean)


async def timed_mcp_call(
    mcp: MCPRegistry,
    tool_name: str,
    arguments: dict[str, Any],
    ignore_error: bool,
) -> tuple[dict[str, Any], MCPToolCallRecord]:
    """带耗时统计的 MCP 工具调用包装。"""
    t0 = time.perf_counter()
    try:
        res = await mcp.call_tool(tool_name, arguments)
        return res, MCPToolCallRecord(
            step=1,
            tool_name=tool_name,
            arguments=arguments,
            latency_ms=elapsed_ms(t0),
            ok=True,
            result_summary=summarize_tool_payload(res),
        )
    except Exception as exc:
        if not ignore_error:
            raise
        logger.warning("%s failed (degraded): %s", tool_name, exc)
        return {"hits": []}, MCPToolCallRecord(
            step=1,
            tool_name=tool_name,
            arguments=arguments,
            latency_ms=elapsed_ms(t0),
            ok=False,
            error=str(exc),
        )


async def fast_parallel_retrieve(
    mcp: MCPRegistry,
    settings: LLMAppSettings,
    query: str,
    top_k: int | None,
    trace: ChatTrace,
    allow_doc_degrade: bool = False,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """并发调用 doc.search_game_docs 与 doc.search_golden_qa 并记录轨迹。"""
    docs_args: dict[str, Any] = {"query": query}
    if top_k is not None:
        docs_args["top_k"] = top_k
    golden_args = {
        "query": query,
        "top_k": DEFAULT_GOLDEN_TOP_K,
        "min_score": settings.golden_qa_min_score,
    }
    (docs_res, docs_rec), (golden_res, golden_rec) = await asyncio.gather(
        timed_mcp_call(mcp, TOOL_SEARCH_GAME_DOCS, docs_args, ignore_error=allow_doc_degrade),
        timed_mcp_call(mcp, TOOL_SEARCH_GOLDEN_QA, golden_args, ignore_error=True),
    )
    if not docs_rec.ok and allow_doc_degrade:
        _append_warning(
            trace,
            f"策划文档检索服务异常（{docs_rec.error}），已降级为仅基于数据库结果作答。",
        )
    trace.tool_calls.extend([docs_rec, golden_rec])
    return docs_res, golden_res


async def retrieve_multi_doc_queries(
    mcp: MCPRegistry,
    settings: LLMAppSettings,
    queries: list[str],
    top_k: int | None,
    trace: ChatTrace,
    allow_doc_degrade: bool = False,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """并发执行 1~3 条改写子查询与 Golden QA 检索。"""
    doc_coros = []
    for q in queries:
        args: dict[str, Any] = {"query": q}
        if top_k is not None:
            args["top_k"] = top_k
        doc_coros.append(timed_mcp_call(mcp, TOOL_SEARCH_GAME_DOCS, args, ignore_error=allow_doc_degrade))
    golden_args = {
        "query": trace.rewritten_query,
        "top_k": DEFAULT_GOLDEN_TOP_K,
        "min_score": settings.golden_qa_min_score,
    }
    results = await asyncio.gather(
        *doc_coros,
        timed_mcp_call(mcp, TOOL_SEARCH_GOLDEN_QA, golden_args, ignore_error=True),
    )
    doc_pairs = results[:-1]
    golden_res, golden_rec = results[-1]
    docs_list: list[dict[str, Any]] = []
    for docs_res, docs_rec in doc_pairs:
        trace.tool_calls.append(docs_rec)
        if not docs_rec.ok and allow_doc_degrade:
            _append_warning(
                trace,
                f"策划文档检索服务异常（{docs_rec.error}），已降级为仅基于数据库结果作答。",
            )
        else:
            docs_list.append(docs_res)
    trace.tool_calls.append(golden_rec)
    return docs_list, golden_res


async def execute_agent_tool(
    mcp: MCPRegistry,
    settings: LLMAppSettings,
    step: int,
    llm_tool_name: str,
    arguments: dict[str, Any],
    trace: ChatTrace,
    seen_chunk_keys: set[str],
) -> tuple[MCPToolCallRecord, str, int, int]:
    """执行 Agent 单步 MCP 工具调用，并将新片段纳入统一编号表。"""
    mcp_name = mcp.resolve_tool_name(llm_tool_name)
    t0 = time.perf_counter()
    try:
        payload = await mcp.call_tool(mcp_name, arguments)
        latency_ms = elapsed_ms(t0)
        added_count = absorb_tool_evidence(
            mcp_name,
            payload,
            trace,
            seen_chunk_keys,
            min_chunk_score=max(settings.refusal_top1_threshold, settings.rerank_min_score),
        )
        formatted = format_tool_observation(mcp_name, payload, trace)
        record = MCPToolCallRecord(
            step=step,
            tool_name=mcp_name,
            arguments=arguments,
            latency_ms=latency_ms,
            ok=True,
            result_summary=summarize_tool_payload(payload),
        )
        return record, formatted, latency_ms, added_count
    except Exception as exc:
        latency_ms = elapsed_ms(t0)
        logger.warning("Agent tool call failed tool=%s err=%s", mcp_name, exc)
        record = MCPToolCallRecord(
            step=step,
            tool_name=mcp_name,
            arguments=arguments,
            latency_ms=latency_ms,
            ok=False,
            error=str(exc),
        )
        return record, json.dumps({"error": str(exc)}, ensure_ascii=False), latency_ms, 0
