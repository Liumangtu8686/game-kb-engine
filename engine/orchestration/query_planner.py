"""Deep 模式前置 QueryPlanner（Pack 驱动 L1 确定性规则直通 + L3 轻量 JSON 规划 + 安全降级）。"""
from __future__ import annotations

from abc import ABC, abstractmethod
import json
import logging
import re
from typing import Any

from engine.config import (
    DEFAULT_PLANNER_MAX_DOC_QUERIES,
    DEFAULT_PLANNER_MAX_TOKENS,
    DEFAULT_PLANNER_TEMPERATURE,
    MAX_HISTORY_ANSWER_CHARS,
    MAX_HISTORY_TURNS,
    QueryIntent,
)
from engine.evolution.team_memory import BaseTeamMemoryStore
from engine.llm.factory import LLMClientFactory
from engine.orchestration.history_utils import format_history_lines, trim_pure_qa_history
from engine.orchestration.prompt_builder import build_planner_system_prompt
from engine.orchestration.routing_rules import PackRoutingMatcher
from engine.pack_loader import ProjectContext
from engine.schemas import (
    ChatMessage,
    LLMMessage,
    LLMUsage,
    ProviderRuntimeConfig,
    QueryPlan,
)

logger = logging.getLogger(__name__)


def _parse_bool(value: Any) -> bool:
    """兼容布尔值与字符串形式（'true'/'false'）的布尔解析。"""
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "yes")
    return bool(value)


class BaseQueryPlanner(ABC):
    """Deep 模式前置查询规划器抽象基类。"""

    @abstractmethod
    async def plan(
        self,
        question: str,
        history: list[ChatMessage],
        db_available: bool,
        llm_config: ProviderRuntimeConfig | None = None,
    ) -> tuple[QueryPlan, LLMUsage | None]:
        """对输入问题进行 L1 规则 + L3 结构化规划，返回 QueryPlan 与可选 LLM 用量。"""


class QueryPlanner(BaseQueryPlanner):
    """L1 确定性规则直通 + L3 轻量 JSON 规划（与 Fast 共享 PackRoutingMatcher）。"""

    def __init__(
        self,
        llm_factory: LLMClientFactory | None = None,
        max_history_turns: int = MAX_HISTORY_TURNS,
        max_history_answer_chars: int = MAX_HISTORY_ANSWER_CHARS,
        max_doc_queries: int = DEFAULT_PLANNER_MAX_DOC_QUERIES,
        team_memory_store: BaseTeamMemoryStore | None = None,
        project_context: ProjectContext | None = None,
    ) -> None:
        self._llm_factory = llm_factory
        self._max_history_turns = max(1, max_history_turns)
        self._max_history_answer_chars = max(1, max_history_answer_chars)
        self._max_doc_queries = max(1, max_doc_queries)
        self._team_memory_store = team_memory_store
        self._project_context = project_context
        self._matcher = PackRoutingMatcher(project_context)

    def _load_team_memory_text(self) -> str:
        """热读取 TEAM_MEMORY.md 并输出结构化加载日志。"""
        if self._team_memory_store is None:
            return ""
        try:
            state = self._team_memory_store.load()
        except Exception as exc:
            logger.warning("QueryPlanner failed to load TEAM_MEMORY.md: %s", exc)
            return ""
        text = state.content.strip()
        if text:
            logger.info(
                "query_planner_team_memory_loaded chars=%d over_limit=%s content=%s",
                state.char_count,
                state.over_limit,
                text.replace("\n", " | ")[:300],
            )
        return text

    async def plan(
        self,
        question: str,
        history: list[ChatMessage],
        db_available: bool,
        llm_config: ProviderRuntimeConfig | None = None,
    ) -> tuple[QueryPlan, LLMUsage | None]:
        """执行 L1 直通或 L3 结构化规划，并在 db_mcp 不可用或纯文档模式时安全收口。"""
        clean_q = (question or "").strip()
        if not clean_q:
            return QueryPlan(route=QueryIntent.DOC_ONLY, reason="empty_query", planner_layer="fallback"), None

        effective_db_available = db_available and self._matcher.db_enabled
        team_memory_text = self._load_team_memory_text()
        clean_history = trim_pure_qa_history(
            history,
            max_turns=self._max_history_turns,
            max_answer_chars=self._max_history_answer_chars,
        )
        l1_plan = self._match_l1_rule(clean_q)
        needs_coref = self._matcher.needs_coreference(clean_q, bool(clean_history))
        if l1_plan is not None and not needs_coref:
            return self._apply_db_availability(l1_plan, effective_db_available), None

        usage: LLMUsage | None = None
        plan: QueryPlan | None = None
        if self._llm_factory is not None and llm_config is not None:
            plan, usage = await self._plan_with_llm(
                clean_q, clean_history, llm_config, team_memory_text=team_memory_text
            )

        if plan is None:
            plan = l1_plan or self._build_fallback_plan(clean_q)
        elif l1_plan is not None and l1_plan.route != QueryIntent.DOC_ONLY and plan.route == QueryIntent.DOC_ONLY:
            plan = self._merge_l1_floor(plan, l1_plan)

        return self._apply_db_availability(plan, effective_db_available), usage

    def _match_l1_rule(self, query: str) -> QueryPlan | None:
        """L1 确定性规则：使用 PackRoutingMatcher 匹配显式表名、配置 ID、表清单或查库指令。"""
        route, reason, sig = self._matcher.classify_l1(query)
        if route is None:
            return None
        if route == QueryIntent.DOC_ONLY:
            return QueryPlan(
                route=QueryIntent.DOC_ONLY,
                standalone_query=query,
                doc_queries=[query],
                db_intent="",
                planner_layer="L1_rule",
                reason=reason,
                matched_tables=list(sig.matched_tables),
                matched_signals=list(sig.matched_signals),
            )
        return QueryPlan(
            route=route,
            standalone_query=query,
            doc_queries=[query] if route == QueryIntent.HYBRID else [],
            db_intent=query,
            planner_layer="L1_rule",
            reason=reason,
            matched_tables=list(sig.matched_tables),
            matched_signals=list(sig.matched_signals),
        )

    def _merge_l1_floor(self, l3_plan: QueryPlan, l1_plan: QueryPlan) -> QueryPlan:
        """当 L1 已明确命中表名/配置ID但 L3 误判为 doc_only 时，保底升级为 L1 路由。"""
        return l3_plan.model_copy(
            update={
                "route": l1_plan.route,
                "db_intent": l3_plan.db_intent or l3_plan.standalone_query or l1_plan.db_intent,
                "matched_tables": l1_plan.matched_tables,
                "matched_signals": l1_plan.matched_signals,
                "reason": f"{l1_plan.reason}（结合 L3 指代消解）",
            }
        )

    async def _plan_with_llm(
        self,
        question: str,
        history: list[ChatMessage],
        llm_config: ProviderRuntimeConfig,
        team_memory_text: str = "",
    ) -> tuple[QueryPlan | None, LLMUsage | None]:
        """L3 轻量规划：结合近期对话历史与 TEAM_MEMORY.md 输出强约束 JSON。"""
        if self._llm_factory is None:
            return None, None
        planner_cfg = llm_config.model_copy(
            update={
                "temperature": DEFAULT_PLANNER_TEMPERATURE,
                "max_tokens": DEFAULT_PLANNER_MAX_TOKENS,
            }
        )
        user_content, has_history = self._build_planner_user_prompt(
            question, history, team_memory_text=team_memory_text
        )
        has_prev_assistant = any(msg.role == "assistant" and msg.content.strip() for msg in history)
        messages = [
            LLMMessage(role="system", content=build_planner_system_prompt(self._project_context)),
            LLMMessage(role="user", content=user_content),
        ]
        try:
            client = self._llm_factory.get_client(planner_cfg.provider)
            resp = await client.generate(messages, planner_cfg, tools=None)
            parsed = self._parse_plan_json(
                resp.text,
                original_question=question,
                has_history=has_history,
                has_prev_assistant=has_prev_assistant,
            )
            return parsed, resp.usage
        except Exception as exc:
            logger.warning("QueryPlanner L3 LLM failed, falling back to safe rules: %s", exc)
            return None, None

    def _build_planner_user_prompt(
        self,
        question: str,
        history: list[ChatMessage],
        team_memory_text: str = "",
    ) -> tuple[str, bool]:
        lines = format_history_lines(
            history,
            max_turns=self._max_history_turns,
            max_answer_chars=self._max_history_answer_chars,
        )
        sections: list[str] = []
        if team_memory_text:
            sections.append(
                f"【团队共享记忆（TEAM_MEMORY：黑话映射、字段坑点与全局口径）】\n{team_memory_text}"
            )
        if lines:
            sections.append(
                "【最近纯文本对话历史（仅用于指代消解与话题切换判定）】\n" + "\n".join(lines)
            )
        sections.append(f"【当前用户提问】\n{question}\n\n请输出规划 JSON：")
        return "\n\n".join(sections), bool(lines)

    def _extract_json_dict(self, raw_text: str) -> dict[str, Any] | None:
        match = re.search(r"\{.*\}", (raw_text or "").strip(), re.DOTALL)
        if not match:
            return None
        try:
            data = json.loads(match.group(0))
        except json.JSONDecodeError:
            return None
        return data if isinstance(data, dict) else None

    def _parse_plan_json(
        self,
        raw_text: str,
        original_question: str,
        has_history: bool = False,
        has_prev_assistant: bool = False,
    ) -> QueryPlan | None:
        """从 LLM 输出中提取并校验 QueryPlan JSON，解析失败返回 None 触发安全降级。"""
        data = self._extract_json_dict(raw_text)
        if data is None:
            return None

        raw_route = str(data.get("route") or "").strip().lower()
        route = next((item for item in QueryIntent if item.value == raw_route), None)
        if route is None:
            return None
        if route == QueryIntent.TRANSFORM_PREVIOUS and not has_prev_assistant:
            return self._degrade_missing_previous_transform(original_question)

        need_clarify = bool(data.get("need_clarify", False)) or route == QueryIntent.CLARIFY
        clarify_question = str(data.get("clarify_question") or "").strip()
        if need_clarify and clarify_question:
            route = QueryIntent.CLARIFY
        elif route == QueryIntent.CLARIFY and not clarify_question:
            need_clarify, route = False, QueryIntent.DOC_ONLY

        is_topic_shift = (
            False
            if route == QueryIntent.TRANSFORM_PREVIOUS or not has_history
            else _parse_bool(data.get("is_topic_shift", False))
        )
        raw_standalone = str(data.get("standalone_query") or "").strip()
        standalone = original_question if is_topic_shift else (raw_standalone or original_question)
        doc_queries = self._normalize_doc_queries(data.get("doc_queries"), standalone, route)
        db_intent = "" if route == QueryIntent.TRANSFORM_PREVIOUS else str(data.get("db_intent") or "").strip()
        if route in (QueryIntent.DB_ONLY, QueryIntent.HYBRID) and not db_intent:
            db_intent = standalone

        sig = self._matcher.extract_signals(standalone)
        return QueryPlan(
            route=route,
            is_topic_shift=is_topic_shift,
            standalone_query=standalone,
            doc_queries=doc_queries,
            db_intent=db_intent,
            need_clarify=need_clarify,
            clarify_question=clarify_question,
            planner_layer="L3_llm",
            reason=f"L3结构化规划路由为 {route.value}",
            matched_tables=list(sig.matched_tables),
            matched_signals=list(sig.matched_signals),
        )

    def _degrade_missing_previous_transform(self, original_question: str) -> QueryPlan:
        """无上一轮助手回答却误判为 transform_previous 时，自动降级回正常查询路由。"""
        base = self._match_l1_rule(original_question) or self._build_fallback_plan(original_question)
        return base.model_copy(
            update={
                "degraded_from": QueryIntent.TRANSFORM_PREVIOUS,
                "reason": f"当前会话尚无上一轮助手回答，已从 transform_previous 自动降级为 {base.route.value}",
            }
        )

    def _normalize_doc_queries(
        self,
        raw_queries: Any,
        standalone: str,
        route: QueryIntent,
    ) -> list[str]:
        if route in (QueryIntent.DB_ONLY, QueryIntent.CLARIFY, QueryIntent.TRANSFORM_PREVIOUS):
            return []
        result: list[str] = []
        if isinstance(raw_queries, list):
            for item in raw_queries:
                text = str(item or "").strip()
                if text and text not in result:
                    result.append(text)
                if len(result) >= self._max_doc_queries:
                    break
        if not result:
            result.append(standalone)
        return result

    def _build_fallback_plan(self, query: str) -> QueryPlan:
        """L3 异常时的安全规则兜底（与 PackRoutingMatcher 一致）。"""
        route, reason, sig = self._matcher.classify_fallback(query)
        return QueryPlan(
            route=route,
            standalone_query=query,
            doc_queries=[query],
            db_intent=query if route in (QueryIntent.DB_ONLY, QueryIntent.HYBRID) else "",
            planner_layer="fallback",
            reason=reason,
            matched_tables=list(sig.matched_tables),
            matched_signals=list(sig.matched_signals),
        )

    def _apply_db_availability(self, plan: QueryPlan, db_available: bool) -> QueryPlan:
        """若 db_mcp 不可用或未启用数据库，将 db_only/hybrid 自动容灾降级为 doc_only。"""
        if db_available or plan.route not in (QueryIntent.DB_ONLY, QueryIntent.HYBRID):
            return plan
        original = plan.route
        fallback_queries = plan.doc_queries or ([plan.standalone_query] if plan.standalone_query else [])
        if not self._matcher.db_enabled:
            return plan.model_copy(
                update={
                    "route": QueryIntent.DOC_ONLY,
                    "doc_queries": fallback_queries,
                    "db_intent": "",
                    "reason": "当前项目为纯文档模式（db_enabled=false），已路由为 doc_only",
                }
            )
        reason = f"db_mcp 不可用，已从 {original.value} 自动降级为 doc_only（原判定: {plan.reason}）"
        return plan.model_copy(
            update={
                "route": QueryIntent.DOC_ONLY,
                "doc_queries": fallback_queries,
                "degraded_from": original,
                "db_unavailable_reason": reason,
                "reason": reason,
            }
        )
