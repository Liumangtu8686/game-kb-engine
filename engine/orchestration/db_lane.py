"""db_mcp 主动只读查询车道：有界多步 Schema 探索与只读 SQL/表查询执行器。"""
from __future__ import annotations

import json
import logging
import time
from typing import Any

from engine.config import (
    DEFAULT_DB_MAX_STEPS,
    DEFAULT_SQL_EXAMPLE_MIN_SCORE,
    DEFAULT_SQL_EXAMPLE_TOP_K,
    MCP_DOMAIN_DB,
)
from engine.evolution.sql_examples import BaseSQLExampleStore
from engine.evolution.team_memory import BaseTeamMemoryStore
from engine.exceptions import MCPConnectionError, MCPToolExecutionError
from engine.llm.factory import LLMClientFactory
from engine.mcp_client.registry import MCPRegistry
from engine.orchestration.prompts import DB_QUERY_SYSTEM_PROMPT
from engine.orchestration.trace_utils import (
    absorb_tool_evidence,
    elapsed_ms,
    merge_usage,
    summarize_tool_payload,
)
from engine.schemas import (
    ChatTrace,
    LLMMessage,
    MCPToolCallRecord,
    MCPToolSpec,
    ProviderRuntimeConfig,
    SQLExampleHitRef,
)

logger = logging.getLogger(__name__)
_OBSERVATION_MAX_CHARS = 4000


class DBQueryLane:
    """面向 db_mcp 的有界只读查询车道（具备容错与自修复能力）。"""

    def __init__(
        self,
        mcp_registry: MCPRegistry,
        llm_factory: LLMClientFactory,
        max_steps: int = DEFAULT_DB_MAX_STEPS,
        team_memory_store: BaseTeamMemoryStore | None = None,
        sql_example_store: BaseSQLExampleStore | None = None,
        sql_example_top_k: int = DEFAULT_SQL_EXAMPLE_TOP_K,
        sql_example_min_score: float = DEFAULT_SQL_EXAMPLE_MIN_SCORE,
    ) -> None:
        self._mcp = mcp_registry
        self._llm_factory = llm_factory
        self._max_steps = max(1, max_steps)
        self._team_memory_store = team_memory_store
        self._sql_example_store = sql_example_store
        self._sql_example_top_k = max(1, sql_example_top_k)
        self._sql_example_min_score = sql_example_min_score

    async def execute(
        self,
        query: str,
        llm_config: ProviderRuntimeConfig,
        trace: ChatTrace,
        db_intent: str = "",
    ) -> tuple[bool, list[MCPToolCallRecord], str]:
        """无状态执行有界 db.* 工具查询循环（热加载 TEAM_MEMORY 与 SQL Few-shot 范例）。"""
        if not self._mcp.is_domain_available(MCP_DOMAIN_DB):
            return False, [], "数据库只读服务（db_mcp）当前不可用或处于熔断保护期，已触发容灾降级。"

        db_tools = await self._load_db_tools()
        if not db_tools:
            return False, [], "未发现可用的 db_mcp 工具，已触发容灾降级。"

        user_prompt = await self._build_db_user_prompt(query, db_intent, trace)
        client = self._llm_factory.get_client(llm_config.provider)
        messages: list[LLMMessage] = [
            LLMMessage(role="system", content=DB_QUERY_SYSTEM_PROMPT),
            LLMMessage(role="user", content=user_prompt),
        ]
        records: list[MCPToolCallRecord] = []

        for step in range(1, self._max_steps + 1):
            try:
                resp = await client.generate(messages, llm_config, tools=db_tools)
                trace.usage = merge_usage(trace.usage, resp.usage)
            except Exception as exc:
                logger.warning("DB lane LLM planning failed step=%d err=%s", step, exc)
                return bool(trace.db_evidence), records, f"数据库查询规划异常（{exc}），已降级处理。"

            if not resp.tool_calls:
                break

            messages.append(
                LLMMessage(role="assistant", content=resp.text, tool_calls=resp.tool_calls)
            )
            conn_err = await self._run_step_tool_calls(step, resp.tool_calls, messages, trace, records)
            if conn_err:
                return bool(trace.db_evidence), records, conn_err

        return bool(trace.db_evidence), records, ""

    async def _build_db_user_prompt(
        self,
        query: str,
        db_intent: str,
        trace: ChatTrace,
    ) -> str:
        """组装查库提示词：注入热读取的 TEAM_MEMORY 与 Dynamic Few-shot SQL 范例。"""
        parts = [f"请通过只读数据库工具查询以下问题所需的结构或数据：\n{query}"]
        if db_intent.strip():
            parts.append(
                f"【查库目标（QueryPlanner）】\n{db_intent.strip()}\n"
                "请优先使用 db.search_schema / db.list_tables 利用表功能索引与注释缩小候选表范围，再查询明细。"
            )

        memory_text = self._load_team_memory_for_trace(trace)
        if memory_text:
            parts.append(f"【团队共享记忆（表映射与字段坑点）】\n{memory_text}")

        examples = await self._recall_sql_examples(query, trace)
        if examples:
            parts.append(_format_sql_examples_block(examples))
        return "\n\n".join(parts)

    def _load_team_memory_for_trace(self, trace: ChatTrace) -> str:
        if self._team_memory_store is None:
            return ""
        try:
            state = self._team_memory_store.load()
        except Exception as exc:
            logger.warning("DB lane failed to load TEAM_MEMORY.md: %s", exc)
            return ""
        trace.team_memory_loaded = True
        trace.team_memory_chars = state.char_count
        return state.content.strip()

    async def _recall_sql_examples(
        self,
        query: str,
        trace: ChatTrace,
    ) -> list[SQLExampleHitRef]:
        if self._sql_example_store is None:
            return []
        try:
            hits = await self._sql_example_store.retrieve(
                query,
                top_k=self._sql_example_top_k,
                min_score=self._sql_example_min_score,
            )
        except Exception as exc:
            logger.warning("DB lane SQL_EXAMPLES recall failed: %s", exc)
            return []
        trace.recalled_sql_examples = hits
        if hits:
            logger.info(
                "db_lane_sql_examples_recalled count=%d ids=%s mode=%s",
                len(hits),
                [h.id for h in hits],
                hits[0].retriever_mode,
            )
        return hits

    async def _load_db_tools(self) -> list[MCPToolSpec]:
        tools = self._mcp.list_tools_by_domain(MCP_DOMAIN_DB)
        if tools:
            return tools
        await self._mcp.discover_tools(refresh=True)
        return self._mcp.list_tools_by_domain(MCP_DOMAIN_DB)

    async def _run_step_tool_calls(
        self,
        step: int,
        tool_calls: list[Any],
        messages: list[LLMMessage],
        trace: ChatTrace,
        records: list[MCPToolCallRecord],
    ) -> str:
        """执行单步中的所有 db.* 工具调用；若遇连接/熔断异常立即返回告警文本。"""
        for tc in tool_calls:
            mcp_name = self._mcp.resolve_tool_name(tc.name)
            t0 = time.perf_counter()
            if not mcp_name.startswith(f"{MCP_DOMAIN_DB}."):
                err_msg = f"非数据库工具 {mcp_name} 已在 DB 车道拦截"
                rec = MCPToolCallRecord(
                    step=step, tool_name=mcp_name, arguments=tc.arguments, ok=False, error=err_msg
                )
                records.append(rec)
                messages.append(
                    LLMMessage(
                        role="tool",
                        name=tc.name,
                        tool_call_id=tc.id,
                        content=json.dumps({"error": err_msg}, ensure_ascii=False),
                    )
                )
                continue

            try:
                payload = await self._mcp.call_tool(mcp_name, tc.arguments)
                latency_ms = elapsed_ms(t0)
                trace.retrieval_ms += latency_ms
                absorb_tool_evidence(mcp_name, payload, trace, set())
                rec = MCPToolCallRecord(
                    step=step,
                    tool_name=mcp_name,
                    arguments=tc.arguments,
                    latency_ms=latency_ms,
                    ok=True,
                    result_summary=summarize_tool_payload(payload),
                )
                records.append(rec)
                obs = json.dumps(payload, ensure_ascii=False)[:_OBSERVATION_MAX_CHARS]
                messages.append(
                    LLMMessage(role="tool", name=tc.name, tool_call_id=tc.id, content=obs)
                )
            except MCPConnectionError as exc:
                latency_ms = elapsed_ms(t0)
                trace.retrieval_ms += latency_ms
                logger.warning("DB lane MCP connection failure tool=%s err=%s", mcp_name, exc.message)
                records.append(
                    MCPToolCallRecord(
                        step=step,
                        tool_name=mcp_name,
                        arguments=tc.arguments,
                        latency_ms=latency_ms,
                        ok=False,
                        error=exc.message,
                    )
                )
                return f"数据库只读服务连接异常（{exc.message}），已触发容灾降级。"
            except MCPToolExecutionError as exc:
                latency_ms = elapsed_ms(t0)
                trace.retrieval_ms += latency_ms
                logger.info("DB lane business tool error tool=%s err=%s", mcp_name, exc.message)
                records.append(
                    MCPToolCallRecord(
                        step=step,
                        tool_name=mcp_name,
                        arguments=tc.arguments,
                        latency_ms=latency_ms,
                        ok=False,
                        error=exc.message,
                    )
                )
                messages.append(
                    LLMMessage(
                        role="tool",
                        name=tc.name,
                        tool_call_id=tc.id,
                        content=json.dumps({"error": exc.message}, ensure_ascii=False),
                    )
                )
            except Exception as exc:
                latency_ms = elapsed_ms(t0)
                trace.retrieval_ms += latency_ms
                logger.warning("DB lane unexpected error tool=%s err=%s", mcp_name, exc)
                records.append(
                    MCPToolCallRecord(
                        step=step,
                        tool_name=mcp_name,
                        arguments=tc.arguments,
                        latency_ms=latency_ms,
                        ok=False,
                        error=str(exc),
                    )
                )
                return f"数据库查询发生未预期异常（{exc}），已触发容灾降级。"
        return ""


def _format_sql_examples_block(examples: list[SQLExampleHitRef]) -> str:
    """将召回的查库范例格式化为 Dynamic Few-shot 参考块（严禁复用历史数值）。"""
    lines = [
        "【历史高分查库范例（Dynamic Few-shot，仅参考表名/字段与只读 SQL 写法）】",
        "⚠️ 严禁复用范例中的历史数值，必须实际调用 db.* 工具获取线上实时数据并经 sql_guard 校验：",
    ]
    for idx, ex in enumerate(examples, start=1):
        tables = ", ".join(ex.tables) if ex.tables else "未指定"
        lines.append(f"范例{idx}（匹配度 {ex.score:.3f}，关联表: {tables}）")
        lines.append(f"  参考问题: {ex.question}")
        lines.append(f"  参考SQL: {ex.sql}")
        if ex.note:
            lines.append(f"  备注: {ex.note}")
    return "\n".join(lines)
