"""双车道问答编排引擎（Fast 确定性检索车道 + Deep 有界 ReAct 车道）。"""
from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections.abc import AsyncIterator
from typing import TYPE_CHECKING, Any

from engine.config import (
    DEEP_STOP_REASON_COMPLETE,
    DEEP_STOP_REASON_HARD_REFUSAL,
    DEEP_STOP_REASON_MAX_STEPS,
    DEEP_STOP_REASON_NO_GAP,
    DEEP_STOP_REASON_NO_NEW_EVIDENCE,
    DEEP_STOP_REASON_TRANSFORM_PREVIOUS,
    DEFAULT_SEARCH_TOP_K,
    FAST_PATH_TRANSFORM_PREVIOUS,
    MCP_DOMAIN_DB,
    ChatMode,
    LLMAppSettings,
    QueryIntent,
    RefusalStage,
)
from engine.exceptions import LLMAppError
from engine.llm.factory import LLMClientFactory
from engine.mcp_client.registry import MCPRegistry
from engine.orchestration.citations import finalize_chat_response
from engine.orchestration.db_lane import DBQueryLane
from engine.orchestration.golden_guard import select_scoped_direct_golden_hit
from engine.orchestration.history_utils import (
    extract_last_assistant_answer,
    trim_pure_qa_history,
)
from engine.orchestration.intent_router import BaseIntentRouter, HybridIntentRouter
from engine.orchestration.mcp_retrieval import (
    execute_agent_tool,
    fast_parallel_retrieve,
    retrieve_multi_doc_queries,
)
from engine.orchestration.prompt_builder import (
    build_generation_system_prompt,
    build_generation_user_prompt,
)
from engine.orchestration.prompts import (
    DEEP_GAP_CHECK_SYSTEM_PROMPT,
    TRANSFORM_PREVIOUS_SYSTEM_PROMPT,
    format_deep_gap_prompt,
    format_transform_previous_prompt,
)
from engine.orchestration.query_planner import BaseQueryPlanner, QueryPlanner
from engine.orchestration.rewriter import QueryRewriter
from engine.orchestration.trace_utils import (
    build_clarify_sse_events,
    build_golden_direct_sse_events,
    build_retrieval_refusal_sse_events,
    build_trace_init_payload,
    elapsed_ms,
    filter_chunks_by_rerank_score,
    merge_multi_query_chunks,
    merge_usage,
    parse_chunks,
    parse_golden_hits,
    seed_seen_chunk_keys,
    should_hard_refuse,
)
from engine.schemas import (
    ChatRequest,
    ChatResponse,
    ChatTrace,
    DeepTraceSummary,
    LLMMessage,
    ProviderRuntimeConfig,
)

if TYPE_CHECKING:
    from engine.evolution.service import EvolutionService

logger = logging.getLogger(__name__)
SSEEvent = tuple[str, dict[str, Any]]


class ChatOrchestrator:
    """双车道问答编排器（Fast Workflow + Deep Bounded ReAct Agent）。"""

    def __init__(
        self,
        mcp_registry: MCPRegistry,
        llm_factory: LLMClientFactory,
        settings: LLMAppSettings,
        rewriter: QueryRewriter | None = None,
        intent_router: BaseIntentRouter | None = None,
        db_lane: DBQueryLane | None = None,
        query_planner: BaseQueryPlanner | None = None,
        evolution_service: EvolutionService | None = None,
    ) -> None:
        self._mcp = mcp_registry
        self._llm_factory = llm_factory
        self._settings = settings
        self._evolution = evolution_service
        team_mem_store = evolution_service.team_memory_store if evolution_service is not None else None
        sql_ex_store = evolution_service.sql_example_store if evolution_service is not None else None
        ctx = settings.project_context
        self._rewriter = rewriter or QueryRewriter(
            llm_factory,
            max_history_turns=settings.max_history_turns,
            max_history_answer_chars=settings.max_history_answer_chars,
            project_context=ctx,
        )
        self._intent_router = intent_router or HybridIntentRouter(
            llm_factory=llm_factory,
            llm_fallback_enabled=settings.intent_llm_fallback_enabled,
            project_context=ctx,
        )
        self._db_lane = db_lane or DBQueryLane(
            mcp_registry=mcp_registry,
            llm_factory=llm_factory,
            max_steps=settings.db_max_steps,
            team_memory_store=team_mem_store,
            sql_example_store=sql_ex_store,
            sql_example_top_k=settings.sql_example_top_k,
            sql_example_min_score=settings.sql_example_min_score,
        )
        self._query_planner = query_planner or QueryPlanner(
            llm_factory=llm_factory,
            max_history_turns=settings.max_history_turns,
            max_history_answer_chars=settings.max_history_answer_chars,
            team_memory_store=team_mem_store,
            project_context=ctx,
        )

    async def run(self, request: ChatRequest, request_id: str | None = None) -> ChatResponse:
        """非流式执行问答编排，返回完整 ChatResponse。"""
        final_response: ChatResponse | None = None
        async for event_name, payload in self.stream(request, request_id=request_id):
            if event_name == "done":
                final_response = ChatResponse.model_validate(payload)
            elif event_name == "error":
                raise LLMAppError(
                    str(payload.get("message") or "问答执行失败"),
                    code=str(payload.get("code") or "llm_app_error"),
                )
        if final_response is None:
            raise LLMAppError("编排流未正常结束", code="orchestrator_incomplete")
        return final_response

    async def stream(
        self,
        request: ChatRequest,
        request_id: str | None = None,
    ) -> AsyncIterator[SSEEvent]:
        """流式执行双车道问答编排，按约定输出 SSE 事件元组。"""
        req_id = request_id or uuid.uuid4().hex[:12]
        start_perf = time.perf_counter()
        resolved_cfg = self._llm_factory.resolve_config(request.llm)
        ctx = self._settings.project_context
        trace = ChatTrace(
            request_id=req_id,
            mode=request.mode,
            original_query=request.question,
            model_config_safe=resolved_cfg.to_safe_dict(),
            project_id=ctx.project_id if ctx else "",
            pack_hash=ctx.pack_hash if ctx else "",
            schema_fingerprint=ctx.schema_fingerprint if ctx else "",
        )

        if request.mode == ChatMode.DEEP:
            async for event in self._stream_deep_entry(request, resolved_cfg, trace, start_perf):
                yield event
            return

        trimmed_history = trim_pure_qa_history(
            request.history,
            max_turns=self._settings.max_history_turns,
            max_answer_chars=self._settings.max_history_answer_chars,
        )
        standalone_query = request.question.strip()
        is_topic_shift = False
        if trimmed_history:
            yield ("status", {"stage": "rewriting", "message": "正在结合对话历史改写问题..."})
            standalone_query, is_topic_shift = await self._rewrite_fast_query(
                request.question, trimmed_history, resolved_cfg, trace
            )
        trace.is_topic_shift = is_topic_shift
        trace.standalone_query = standalone_query
        trace.rewritten_query = standalone_query

        db_enabled = True if ctx is None else ctx.db_enabled
        db_available = db_enabled and self._mcp.is_domain_available(MCP_DOMAIN_DB)
        decision, route_usage = await self._intent_router.route(
            standalone_query, db_available=db_available, llm_config=resolved_cfg
        )
        trace.usage = merge_usage(trace.usage, route_usage)
        trace.intent = decision.intent
        trace.intent_reason = decision.reason
        if decision.degraded_from is not None:
            self._apply_db_degraded_reason(trace, decision.reason)
        yield (
            "status",
            {
                "stage": "routing",
                "intent": decision.intent.value,
                "message": f"意图识别完成：{decision.intent.value}（{decision.reason}）",
            },
        )

        if decision.intent == QueryIntent.DB_ONLY:
            iterator = self._stream_db_only(request, resolved_cfg, trace, start_perf)
        else:
            iterator = self._stream_fast(request, resolved_cfg, trace, start_perf)
        async for event in iterator:
            yield event

    def _apply_db_degraded_reason(self, trace: ChatTrace, base_reason: str) -> None:
        detail = (
            self._mcp.get_domain_degraded_reason(MCP_DOMAIN_DB)
            if hasattr(self._mcp, "get_domain_degraded_reason")
            else ""
        )
        full_reason = f"{base_reason}；底层原因：{detail}" if detail and detail not in base_reason else base_reason
        self._append_warning(trace, full_reason)
        trace.db_degraded_reason = full_reason

    async def _rewrite_fast_query(
        self,
        question: str,
        trimmed_history: list[Any],
        resolved_cfg: ProviderRuntimeConfig,
        trace: ChatTrace,
    ) -> tuple[str, bool]:
        """Fast 模式极简追问改写（仅理解层消费裁剪纯文本历史，下游完全无状态）。"""
        if hasattr(self._rewriter, "rewrite_with_topic_shift"):
            standalone, is_topic_shift, usage = await self._rewriter.rewrite_with_topic_shift(
                question, trimmed_history, resolved_cfg
            )
            trace.usage = merge_usage(trace.usage, usage)
            return standalone, is_topic_shift
        rewritten, usage = await self._rewriter.rewrite(question, trimmed_history, resolved_cfg)
        trace.usage = merge_usage(trace.usage, usage)
        return rewritten, False

    async def _stream_deep_entry(
        self,
        request: ChatRequest,
        resolved_cfg: ProviderRuntimeConfig,
        trace: ChatTrace,
        start_perf: float,
    ) -> AsyncIterator[SSEEvent]:
        """Deep 模式前置入口：裁剪纯问答历史并执行 QueryPlanner，下游检索与生成全部无状态。"""
        yield ("status", {"stage": "planning", "message": "正在执行前置意图识别与查询规划..."})
        ctx = self._settings.project_context
        db_enabled = True if ctx is None else ctx.db_enabled
        db_available = db_enabled and self._mcp.is_domain_available(MCP_DOMAIN_DB)
        if self._evolution is not None:
            try:
                mem = self._evolution.get_team_memory()
                trace.team_memory_loaded = bool(mem.content.strip())
                trace.team_memory_chars = mem.char_count
            except Exception as exc:
                logger.warning("Failed to inspect team memory state: %s", exc)
        trimmed_history = trim_pure_qa_history(
            request.history,
            max_turns=self._settings.max_history_turns,
            max_answer_chars=self._settings.max_history_answer_chars,
        )
        plan, plan_usage = await self._query_planner.plan(
            request.question, trimmed_history, db_available=db_available, llm_config=resolved_cfg
        )
        trace.usage = merge_usage(trace.usage, plan_usage)
        trace.query_plan = plan
        trace.intent = plan.route
        trace.intent_reason = plan.reason
        trace.is_topic_shift = plan.is_topic_shift
        trace.standalone_query = plan.standalone_query or request.question.strip()
        trace.rewritten_query = trace.standalone_query
        if plan.degraded_from is not None:
            base_reason = plan.db_unavailable_reason or plan.reason
            if plan.degraded_from in (QueryIntent.DB_ONLY, QueryIntent.HYBRID):
                self._apply_db_degraded_reason(trace, base_reason)
            else:
                self._append_warning(trace, base_reason)
        logger.info(
            "deep_query_planned request_id=%s layer=%s route=%s topic_shift=%s standalone=%s doc_queries=%s db_intent=%s",
            trace.request_id,
            plan.planner_layer,
            plan.route.value,
            plan.is_topic_shift,
            trace.standalone_query,
            plan.doc_queries,
            plan.db_intent,
        )
        yield (
            "status",
            {
                "stage": "routing",
                "intent": plan.route.value,
                "query_plan": plan.model_dump(mode="json"),
                "message": f"规划完成：{plan.route.value}（{plan.reason}）",
            },
        )

        if plan.route == QueryIntent.CLARIFY and plan.clarify_question:
            for event in build_clarify_sse_events(plan, trace, start_perf):
                yield event
            return
        if plan.route == QueryIntent.TRANSFORM_PREVIOUS:
            prev_answer = extract_last_assistant_answer(request.history)
            if prev_answer:
                async for event in self._stream_transform_previous(
                    request.question, prev_answer, resolved_cfg, trace, start_perf
                ):
                    yield event
                return
            trace.intent = QueryIntent.DOC_ONLY
            self._append_warning(trace, "当前会话尚无上一轮助手回答，已自动降级回正常文档检索。")
        if plan.route == QueryIntent.DB_ONLY:
            async for event in self._stream_db_only(
                request, resolved_cfg, trace, start_perf, db_intent=plan.db_intent
            ):
                yield event
            return
        async for event in self._stream_deep(
            request, resolved_cfg, trace, start_perf, doc_queries=plan.doc_queries, db_intent=plan.db_intent
        ):
            yield event

    async def _stream_transform_previous(
        self,
        user_instruction: str,
        previous_answer: str,
        resolved_cfg: ProviderRuntimeConfig,
        trace: ChatTrace,
        start_perf: float,
    ) -> AsyncIterator[SSEEvent]:
        """跳过文档检索与 db_mcp，仅基于上一轮最终回答执行格式整理/摘要/翻译/对比。"""
        trace.fast_path = FAST_PATH_TRANSFORM_PREVIOUS
        trace.deep_trace = DeepTraceSummary(stop_reason=DEEP_STOP_REASON_TRANSFORM_PREVIOUS)
        yield ("trace_init", build_trace_init_payload(trace))
        yield ("status", {"stage": "transforming", "message": "已识别为上轮内容整理，跳过检索直接加工..."})
        messages = [
            LLMMessage(role="system", content=TRANSFORM_PREVIOUS_SYSTEM_PROMPT),
            LLMMessage(role="user", content=format_transform_previous_prompt(user_instruction, previous_answer)),
        ]
        async for event in self._stream_final_answer(messages, resolved_cfg, trace, start_perf):
            yield event

    @staticmethod
    def _append_warning(trace: ChatTrace, text: str) -> None:
        clean = (text or "").strip()
        if clean and clean not in trace.warnings:
            trace.warnings.append(clean)

    async def _stream_db_only(
        self,
        request: ChatRequest,
        resolved_cfg: ProviderRuntimeConfig,
        trace: ChatTrace,
        start_perf: float,
        db_intent: str = "",
    ) -> AsyncIterator[SSEEvent]:
        """数据库主动查询车道：优先查 db_mcp；若异常或无结果自动降级回退至 doc_mcp。"""
        yield ("status", {"stage": "db_querying", "message": "已识别为数据库查询意图，正在调用 db_mcp 检索..."})
        standalone_query = trace.standalone_query or trace.rewritten_query
        db_ok, db_records, db_warn = await self._db_lane.execute(
            standalone_query, resolved_cfg, trace, db_intent=db_intent
        )
        for rec in db_records:
            trace.tool_calls.append(rec)
            yield ("tool_call", rec.model_dump(mode="json"))
        if db_warn:
            self._append_warning(trace, db_warn)

        if db_ok and trace.db_evidence:
            yield ("trace_init", build_trace_init_payload(trace))
            yield ("status", {"stage": "generating", "message": "正在基于数据库只读查询结果生成回答..."})
            messages = self._build_stateless_generation_messages(trace)
            async for event in self._stream_final_answer(messages, resolved_cfg, trace, start_perf):
                yield event
            return

        degrade_msg = db_warn or "数据库只读查询未返回有效结果，已自动降级回退至策划文档检索。"
        self._append_warning(trace, degrade_msg)
        trace.db_degraded_reason = degrade_msg
        fallback_iter = (
            self._stream_deep(request, resolved_cfg, trace, start_perf)
            if request.mode == ChatMode.DEEP
            else self._stream_fast(request, resolved_cfg, trace, start_perf)
        )
        async for event in fallback_iter:
            yield event

    async def _stream_fast(
        self,
        request: ChatRequest,
        resolved_cfg: ProviderRuntimeConfig,
        trace: ChatTrace,
        start_perf: float,
    ) -> AsyncIterator[SSEEvent]:
        """快车道：并行检索文档与错题本 -> 检索硬拒答或流式生成。"""
        yield ("status", {"stage": "retrieving", "message": "正在并发检索策划文档与黄金错题本..."})
        ret_start = time.perf_counter()
        is_hybrid = trace.intent == QueryIntent.HYBRID
        docs_res, golden_res = await fast_parallel_retrieve(
            self._mcp,
            self._settings,
            trace.rewritten_query,
            request.top_k,
            trace,
            allow_doc_degrade=is_hybrid,
        )
        trace.retrieval_ms += elapsed_ms(ret_start)
        for record in trace.tool_calls:
            yield ("tool_call", record.model_dump(mode="json"))

        trace.expand_mode = str(docs_res.get("expand_mode") or "none")
        for item in docs_res.get("warnings") or []:
            self._append_warning(trace, str(item))
        kept_chunks, dropped = filter_chunks_by_rerank_score(
            parse_chunks(docs_res.get("chunks") or []), self._settings.rerank_min_score
        )
        trace.chunks = kept_chunks
        trace.filtered_low_score_chunks += dropped
        trace.top1_score = max((c.score for c in kept_chunks), default=0.0)
        trace.golden_hits = parse_golden_hits(golden_res.get("hits") or [])

        if is_hybrid:
            async for ev in self._run_hybrid_db_enrich(resolved_cfg, trace):
                yield ev

        if should_hard_refuse(
            trace.chunks,
            trace.top1_score,
            trace.golden_hits,
            self._settings.refusal_top1_threshold,
            trace.db_evidence,
        ):
            for event in build_retrieval_refusal_sse_events(trace, start_perf, emit_trace_init=True):
                if event[0] == "done":
                    self._record_auto_knowledge_gaps(trace, str(event[1].get("answer") or ""))
                yield event
            return

        direct_hit = select_scoped_direct_golden_hit(
            trace,
            self._settings.golden_qa_direct_return_enabled,
            self._settings.golden_qa_direct_return_threshold,
            project_context=self._settings.project_context,
        )
        if direct_hit is not None:
            hit_idx, hit = direct_hit
            for event in build_golden_direct_sse_events(hit_idx, hit, trace, start_perf):
                yield event
            return

        yield ("trace_init", build_trace_init_payload(trace))
        yield ("status", {"stage": "generating", "message": "正在基于检索证据流式生成回答..."})
        messages = self._build_stateless_generation_messages(trace)
        async for event in self._stream_final_answer(messages, resolved_cfg, trace, start_perf):
            yield event

    async def _run_hybrid_db_enrich(
        self,
        resolved_cfg: ProviderRuntimeConfig,
        trace: ChatTrace,
    ) -> AsyncIterator[SSEEvent]:
        """复合意图下无状态追加执行 db_mcp 只读检索；异常时仅记录告警，不影响文档证据。"""
        yield ("status", {"stage": "db_querying", "message": "复合意图：正在补充查询业务数据库（db_mcp）..."})
        standalone_query = trace.standalone_query or trace.rewritten_query
        _, db_records, db_warn = await self._db_lane.execute(
            standalone_query, resolved_cfg, trace
        )
        for rec in db_records:
            trace.tool_calls.append(rec)
            yield ("tool_call", rec.model_dump(mode="json"))
        if db_warn:
            self._append_warning(trace, db_warn)
            if not trace.db_evidence:
                trace.db_degraded_reason = db_warn

    def _build_stateless_generation_messages(self, trace: ChatTrace) -> list[LLMMessage]:
        """无状态构造最终生成消息栈：三层 Prompt + 本轮 standalone_query + 本轮证据与降级提示。"""
        standalone_query = trace.standalone_query or trace.rewritten_query
        ctx = self._settings.project_context
        system_prompt = build_generation_system_prompt(
            project_context=ctx,
            db_degraded_reason=trace.db_degraded_reason,
        )
        context_prompt = build_generation_user_prompt(
            question=standalone_query,
            chunks=trace.chunks,
            golden_hits=trace.golden_hits,
            db_evidence=trace.db_evidence,
            project_context=ctx,
            db_degraded_reason=trace.db_degraded_reason,
        )
        return [
            LLMMessage(role="system", content=system_prompt),
            LLMMessage(role="user", content=context_prompt),
        ]

    async def _stream_deep(
        self,
        request: ChatRequest,
        resolved_cfg: ProviderRuntimeConfig,
        trace: ChatTrace,
        start_perf: float,
        doc_queries: list[str] | None = None,
        db_intent: str = "",
    ) -> AsyncIterator[SSEEvent]:
        """深度增强车道：无状态按 standalone_query 并发检索文档与 db_mcp -> 精排硬过滤 -> 缺口补查 -> 收口。"""
        is_hybrid = trace.intent == QueryIntent.HYBRID
        standalone_query = trace.standalone_query or trace.rewritten_query
        queries = [q.strip() for q in (doc_queries or []) if q and q.strip()] or [standalone_query]
        msg = "复合意图：正在并发检索改写后的策划文档与业务数据库（db_mcp）..." if is_hybrid else "正在并发检索策划文档与黄金错题本..."
        yield ("status", {"stage": "retrieving", "message": msg})

        ret_start = time.perf_counter()
        prev_tool_count = len(trace.tool_calls)
        if is_hybrid:
            (docs_list, golden_res), (_, db_records, db_warn) = await asyncio.gather(
                retrieve_multi_doc_queries(
                    self._mcp, self._settings, queries, request.top_k, trace, allow_doc_degrade=True
                ),
                self._db_lane.execute(
                    standalone_query, resolved_cfg, trace, db_intent=db_intent
                ),
            )
            trace.tool_calls.extend(db_records)
            if db_warn:
                self._append_warning(trace, db_warn)
                if not trace.db_evidence:
                    trace.db_degraded_reason = db_warn
        else:
            docs_list, golden_res = await retrieve_multi_doc_queries(
                self._mcp, self._settings, queries, request.top_k, trace, allow_doc_degrade=False
            )
        trace.retrieval_ms += elapsed_ms(ret_start)
        for record in trace.tool_calls[prev_tool_count:]:
            yield ("tool_call", record.model_dump(mode="json"))

        cap = max(request.top_k or DEFAULT_SEARCH_TOP_K, DEFAULT_SEARCH_TOP_K)
        kept, dropped, expand_mode, doc_warns = merge_multi_query_chunks(
            docs_list, min_score=self._settings.rerank_min_score, max_chunks=cap
        )
        trace.expand_mode = expand_mode
        for item in doc_warns:
            self._append_warning(trace, item)
        trace.chunks = kept
        trace.filtered_low_score_chunks += dropped
        trace.top1_score = max((c.score for c in kept), default=0.0)
        trace.golden_hits = parse_golden_hits(golden_res.get("hits") or [])

        deep_trace = DeepTraceSummary(
            initial_chunk_count=len(trace.chunks),
            initial_top1_score=trace.top1_score,
            initial_golden_count=len(trace.golden_hits),
        )
        trace.deep_trace = deep_trace

        if should_hard_refuse(
            trace.chunks,
            trace.top1_score,
            trace.golden_hits,
            self._settings.refusal_top1_threshold,
            trace.db_evidence,
        ):
            deep_trace.stop_reason = DEEP_STOP_REASON_HARD_REFUSAL
            deep_trace.final_refusal_stage = RefusalStage.RETRIEVAL
            for event in build_retrieval_refusal_sse_events(trace, start_perf, emit_trace_init=True):
                if event[0] == "done":
                    self._record_auto_knowledge_gaps(trace, str(event[1].get("answer") or ""))
                yield event
            return

        direct_hit = select_scoped_direct_golden_hit(
            trace,
            self._settings.golden_qa_direct_return_enabled,
            self._settings.golden_qa_direct_return_threshold,
            project_context=self._settings.project_context,
        )
        if direct_hit is not None:
            hit_idx, hit = direct_hit
            for event in build_golden_direct_sse_events(hit_idx, hit, trace, start_perf):
                yield event
            return

        yield ("trace_init", build_trace_init_payload(trace))
        reasoning_parts: list[str] = []
        async for ev in self._run_deep_supplement_loop(
            resolved_cfg, trace, deep_trace, reasoning_parts
        ):
            yield ev

        yield ("trace_init", build_trace_init_payload(trace))
        yield ("status", {"stage": "generating", "message": "正在基于完整证据流式生成回答..."})
        messages = self._build_stateless_generation_messages(trace)
        async for ev in self._stream_final_answer(
            messages,
            resolved_cfg,
            trace,
            start_perf,
            initial_reasoning="\n".join(reasoning_parts),
        ):
            yield ev

    async def _run_deep_supplement_loop(
        self,
        resolved_cfg: ProviderRuntimeConfig,
        trace: ChatTrace,
        deep_trace: DeepTraceSummary,
        reasoning_parts: list[str],
    ) -> AsyncIterator[SSEEvent]:
        """无状态缺口驱动的有限步定向补查（仅基于 standalone_query 与本轮证据，无新增片段即止损）。"""
        tools = await self._mcp.discover_tools()
        client = self._llm_factory.get_client(resolved_cfg.provider)
        seen_chunk_keys = seed_seen_chunk_keys(trace.chunks)
        max_supp = max(1, self._settings.deep_max_supplement_steps)
        standalone_query = trace.standalone_query or trace.rewritten_query

        for round_idx in range(1, max_supp + 1):
            yield ("status", {"stage": "agent_step", "step": round_idx, "message": f"缺口评估与定向补查第 {round_idx}/{max_supp} 轮..."})
            gap_messages = [
                LLMMessage(role="system", content=DEEP_GAP_CHECK_SYSTEM_PROMPT),
                LLMMessage(
                    role="user",
                    content=format_deep_gap_prompt(
                        standalone_query,
                        trace.chunks,
                        trace.golden_hits,
                        round_idx,
                        max_supp,
                        db_evidence=trace.db_evidence,
                    ),
                ),
            ]
            resp = await client.generate(gap_messages, resolved_cfg, tools=tools or None)
            trace.usage = merge_usage(trace.usage, resp.usage)
            if resp.reasoning:
                reasoning_parts.append(resp.reasoning)
                yield ("reasoning_delta", {"delta": resp.reasoning})
            if not resp.tool_calls:
                deep_trace.stop_reason = (
                    DEEP_STOP_REASON_NO_GAP if round_idx == 1 else DEEP_STOP_REASON_COMPLETE
                )
                return

            deep_trace.supplement_triggered = True
            deep_trace.supplement_steps += 1
            reason_text = resp.text.strip() or ", ".join(tc.name for tc in resp.tool_calls)
            deep_trace.supplement_reasons.append(reason_text[:120])

            round_added = 0
            for tc in resp.tool_calls:
                record, _, added_ms, added_count = await execute_agent_tool(
                    self._mcp, self._settings, round_idx + 1, tc.name, tc.arguments, trace, seen_chunk_keys
                )
                trace.retrieval_ms += added_ms
                trace.tool_calls.append(record)
                round_added += added_count
                yield ("tool_call", record.model_dump(mode="json"))

            deep_trace.supplement_added_chunks += round_added
            yield ("trace_init", build_trace_init_payload(trace))
            if round_added == 0:
                deep_trace.stop_reason = DEEP_STOP_REASON_NO_NEW_EVIDENCE
                return

        if not deep_trace.stop_reason:
            deep_trace.stop_reason = DEEP_STOP_REASON_MAX_STEPS

    async def _stream_final_answer(
        self,
        messages: list[LLMMessage],
        resolved_cfg: ProviderRuntimeConfig,
        trace: ChatTrace,
        start_perf: float,
        initial_reasoning: str = "",
    ) -> AsyncIterator[SSEEvent]:
        """流式生成最终回答，执行溯源校验与语义拒答检测，并输出 done。"""
        client = self._llm_factory.get_client(resolved_cfg.provider)
        answer_parts: list[str] = []
        reasoning_parts: list[str] = [initial_reasoning] if initial_reasoning else []
        first_ttft: int | None = None

        async for delta in client.stream_generate(messages, resolved_cfg, tools=None):
            if delta.ttft_ms is not None and first_ttft is None:
                first_ttft = delta.ttft_ms
            if delta.reasoning_delta:
                reasoning_parts.append(delta.reasoning_delta)
                yield ("reasoning_delta", {"delta": delta.reasoning_delta})
            if delta.text_delta:
                answer_parts.append(delta.text_delta)
                yield ("text_delta", {"delta": delta.text_delta})
            if delta.usage is not None:
                trace.usage = merge_usage(trace.usage, delta.usage)

        trace.ttft_ms = first_ttft or elapsed_ms(start_perf)
        raw_answer = "".join(answer_parts)
        full_reasoning = "\n".join(p for p in reasoning_parts if p)
        yield self._finalize_done_event(raw_answer, full_reasoning, trace, start_perf)

    def _finalize_done_event(
        self,
        raw_answer: str,
        full_reasoning: str,
        trace: ChatTrace,
        start_perf: float,
    ) -> SSEEvent:
        """执行溯源角标清洗、数值核对告警、生成层拒答标注、自动盲区采集并构造最终 done 事件。"""
        resp = finalize_chat_response(
            raw_answer,
            full_reasoning,
            trace,
            start_perf,
            self._settings.rerank_min_score,
            project_context=self._settings.project_context,
        )
        self._record_auto_knowledge_gaps(trace, resp.answer)
        logger.info(
            "chat_completed request_id=%s mode=%s intent=%s topic_shift=%s fast_path=%s refusal=%s retrieval_ms=%d ttft_ms=%d total_ms=%d tokens=%d filtered_low=%d cited_images=%d out_of_range=%d ungrounded=%d",
            trace.request_id,
            trace.mode.value,
            trace.intent.value,
            trace.is_topic_shift,
            trace.fast_path or "none",
            trace.refusal_stage.value,
            trace.retrieval_ms,
            trace.ttft_ms,
            trace.total_ms,
            trace.usage.total_tokens,
            trace.filtered_low_score_chunks,
            len(trace.cited_images),
            trace.out_of_range_citations,
            len(trace.ungrounded_numbers),
        )
        return ("done", resp.model_dump(mode="json"))

    def _record_auto_knowledge_gaps(self, trace: ChatTrace, answer_preview: str) -> None:
        """自动采集检索低分无召回、数值核对告警与 db_mcp 查询失败至 knowledge_gaps.jsonl。"""
        if self._evolution is None:
            return
        q = trace.standalone_query or trace.original_query
        try:
            if trace.refusal_stage == RefusalStage.RETRIEVAL:
                self._evolution.record_auto_gap(
                    question=q,
                    trigger="low_retrieval_score",
                    reason=f"精排最高分 {trace.top1_score:.3f} 低于阈值 {self._settings.refusal_top1_threshold:.2f}，无有效召回",
                    answer_preview=answer_preview,
                    request_id=trace.request_id,
                    mode=trace.mode.value,
                    intent=trace.intent.value,
                    top1_score=trace.top1_score,
                )
            if trace.ungrounded_numbers:
                self._evolution.record_auto_gap(
                    question=q,
                    trigger="ungrounded_numbers",
                    reason=f"触发数值核对告警：未在引用原文匹配到 {', '.join(trace.ungrounded_numbers)}",
                    answer_preview=answer_preview,
                    request_id=trace.request_id,
                    mode=trace.mode.value,
                    intent=trace.intent.value,
                    top1_score=trace.top1_score,
                )
            failed_db_calls = [
                tc for tc in trace.tool_calls if tc.tool_name.startswith(f"{MCP_DOMAIN_DB}.") and not tc.ok
            ]
            if failed_db_calls or (any("数据库" in w and "降级" in w for w in trace.warnings) and not trace.db_evidence):
                err_detail = "; ".join(tc.error or tc.tool_name for tc in failed_db_calls) or "db_mcp 查询未返回有效证据或降级"
                self._evolution.record_auto_gap(
                    question=q,
                    trigger="db_query_failed",
                    reason=f"db_mcp 查询失败：{err_detail}",
                    answer_preview=answer_preview,
                    request_id=trace.request_id,
                    mode=trace.mode.value,
                    intent=trace.intent.value,
                    top1_score=trace.top1_score,
                )
        except Exception as exc:
            logger.warning("Failed to record auto knowledge gap request_id=%s err=%s", trace.request_id, exc)
