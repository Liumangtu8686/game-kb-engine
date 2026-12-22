"""多源意图路由器：与 QueryPlanner 共享 PackRoutingMatcher，消除 Fast/Deep 路由漂移。"""
from __future__ import annotations

from abc import ABC, abstractmethod
import json
import logging
import re

from engine.config import QueryIntent
from engine.llm.factory import LLMClientFactory
from engine.orchestration.routing_rules import PackRoutingMatcher
from engine.pack_loader import ProjectContext
from engine.schemas import IntentDecision, LLMMessage, LLMUsage, ProviderRuntimeConfig

logger = logging.getLogger(__name__)

_INTENT_CLASSIFIER_SYSTEM_PROMPT = """你是知识库多源路由分类器。请判断用户问题应该路由到哪个数据源：
- "doc_only"：游戏策划文档、玩法规则、机制说明、数值公式、文案口径类问题。
- "db_only"：查询业务数据库的表清单、表结构/字段/主键/索引、表内实时记录、统计行数或对比数据库字段值。
- "hybrid"：需要同时核对策划文档规则与数据库表结构/实际数据的复合问题。

只输出一行合法 JSON，格式为：{"intent": "doc_only"|"db_only"|"hybrid", "reason": "一句话理由"}。"""


class BaseIntentRouter(ABC):
    """多源意图路由器抽象基类。"""

    @abstractmethod
    async def route(
        self,
        query: str,
        db_available: bool,
        llm_config: ProviderRuntimeConfig | None = None,
    ) -> tuple[IntentDecision, LLMUsage | None]:
        """对用户问题进行意图路由，返回决策与可选 LLM Token 消耗。"""


class HybridIntentRouter(BaseIntentRouter):
    """规则优先 + 模糊场景轻量 LLM 兜底的多源意图路由器（支持 Pack 配置与 db_mcp 离线降级）。"""

    def __init__(
        self,
        llm_factory: LLMClientFactory | None = None,
        llm_fallback_enabled: bool = True,
        project_context: ProjectContext | None = None,
    ) -> None:
        self._llm_factory = llm_factory
        self._llm_fallback_enabled = llm_fallback_enabled
        self._matcher = PackRoutingMatcher(project_context)

    async def route(
        self,
        query: str,
        db_available: bool,
        llm_config: ProviderRuntimeConfig | None = None,
    ) -> tuple[IntentDecision, LLMUsage | None]:
        """先执行 Pack 驱动零成本规则判定；仅在弱信号且 db 可用时调用轻量 LLM 二次确认。"""
        text = (query or "").strip()
        if not text:
            return IntentDecision(intent=QueryIntent.DOC_ONLY, reason="empty_query", db_available=db_available), None

        if not self._matcher.db_enabled:
            return (
                IntentDecision(
                    intent=QueryIntent.DOC_ONLY,
                    confidence=1.0,
                    reason="当前项目为纯文档模式（db_enabled=false），固定走 doc_only",
                    db_available=False,
                ),
                None,
            )

        rule_decision, is_ambiguous = self._classify_by_rules(text, db_available)
        usage: LLMUsage | None = None
        decision = rule_decision

        if is_ambiguous and db_available and self._llm_fallback_enabled and self._llm_factory and llm_config:
            llm_decision, usage = await self._classify_by_llm(text, llm_config, db_available)
            if llm_decision is not None:
                decision = llm_decision

        if not db_available and decision.intent in (QueryIntent.DB_ONLY, QueryIntent.HYBRID):
            original = decision.intent
            decision = IntentDecision(
                intent=QueryIntent.DOC_ONLY,
                confidence=decision.confidence,
                reason=f"db_mcp 不可用，已从 {original.value} 自动降级为 doc_only（原判定: {decision.reason}）",
                used_llm=decision.used_llm,
                db_available=False,
                degraded_from=original,
            )
        return decision, usage

    def _classify_by_rules(self, query: str, db_available: bool) -> tuple[IntentDecision, bool]:
        l1_route, l1_reason, sig = self._matcher.classify_l1(query)
        if l1_route == QueryIntent.HYBRID:
            return (
                IntentDecision(
                    intent=QueryIntent.HYBRID,
                    confidence=0.92,
                    reason=l1_reason,
                    db_available=db_available,
                ),
                False,
            )
        if l1_route == QueryIntent.DB_ONLY:
            return (
                IntentDecision(
                    intent=QueryIntent.DB_ONLY,
                    confidence=0.90,
                    reason=l1_reason,
                    db_available=db_available,
                ),
                False,
            )
        if (sig.has_weak_db_kw or sig.has_numeric_kw) and not sig.has_strong_doc_kw:
            return (
                IntentDecision(
                    intent=QueryIntent.DOC_ONLY,
                    confidence=0.55,
                    reason="命中弱结构化/数值关键词，待确认是否需要查库",
                    db_available=db_available,
                ),
                True,
            )
        return (
            IntentDecision(
                intent=QueryIntent.DOC_ONLY,
                confidence=0.95,
                reason="常规策划文档问答",
                db_available=db_available,
            ),
            False,
        )

    async def _classify_by_llm(
        self,
        query: str,
        llm_config: ProviderRuntimeConfig,
        db_available: bool,
    ) -> tuple[IntentDecision | None, LLMUsage | None]:
        if self._llm_factory is None:
            return None, None
        try:
            client = self._llm_factory.get_client(llm_config.provider)
            messages = [
                LLMMessage(role="system", content=_INTENT_CLASSIFIER_SYSTEM_PROMPT),
                LLMMessage(role="user", content=f"用户问题：{query}"),
            ]
            resp = await client.generate(messages, llm_config, tools=None)
            parsed = self._parse_llm_intent(resp.text)
            if parsed is None:
                return None, resp.usage
            intent, reason = parsed
            return (
                IntentDecision(
                    intent=intent,
                    confidence=0.80,
                    reason=reason or "LLM 意图识别分类",
                    used_llm=True,
                    db_available=db_available,
                ),
                resp.usage,
            )
        except Exception as exc:
            logger.warning("Intent LLM fallback failed (degraded to rule decision): %s", exc)
            return None, None

    def _parse_llm_intent(self, raw_text: str) -> tuple[QueryIntent, str] | None:
        cleaned = (raw_text or "").strip()
        match = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if not match:
            return None
        try:
            data = json.loads(match.group(0))
        except json.JSONDecodeError:
            return None
        raw_intent = str(data.get("intent") or "").strip().lower()
        reason = str(data.get("reason") or "").strip()[:120]
        for item in QueryIntent:
            if item.value == raw_intent:
                return item, reason
        return None
