"""Fast 模式极简多轮指代消解与话题切换改写器（首轮零延迟跳过）。"""
from __future__ import annotations

import json
import logging
import re
from typing import Any

from engine.config import MAX_HISTORY_ANSWER_CHARS, MAX_HISTORY_TURNS
from engine.llm.factory import LLMClientFactory
from engine.orchestration.history_utils import format_history_lines
from engine.orchestration.prompt_builder import build_rewrite_system_prompt
from engine.pack_loader import ProjectContext
from engine.schemas import ChatMessage, LLMMessage, LLMUsage, ProviderRuntimeConfig

logger = logging.getLogger(__name__)

REWRITE_MAX_TOKENS = 256
REWRITE_TEMPERATURE = 0.0


def _parse_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "yes")
    return bool(value)


def _parse_rewrite_output(raw_text: str, clean_question: str) -> tuple[str, bool]:
    """解析极简改写输出：优先解析 JSON（含 is_topic_shift），兼容纯文本回退。"""
    cleaned = (raw_text or "").strip()
    match = re.search(r"\{.*\}", cleaned, re.DOTALL)
    if match:
        try:
            data = json.loads(match.group(0))
        except json.JSONDecodeError:
            data = None
        if isinstance(data, dict) and ("standalone_query" in data or "is_topic_shift" in data):
            is_topic_shift = _parse_bool(data.get("is_topic_shift", False))
            if is_topic_shift:
                return clean_question, True
            standalone = str(data.get("standalone_query") or "").strip()
            return (standalone or clean_question), False
    rewritten = cleaned.strip('"').strip("'")
    return (rewritten or clean_question), False


class QueryRewriter:
    """基于纯文本近期历史的轻量指代改写器（仅作用于理解层，首轮零延迟跳过）。"""

    def __init__(
        self,
        llm_factory: LLMClientFactory,
        max_history_turns: int = MAX_HISTORY_TURNS,
        max_history_answer_chars: int = MAX_HISTORY_ANSWER_CHARS,
        project_context: ProjectContext | None = None,
    ) -> None:
        self._llm_factory = llm_factory
        self._max_history_turns = max(1, max_history_turns)
        self._max_history_answer_chars = max(1, max_history_answer_chars)
        self._project_context = project_context

    async def rewrite_with_topic_shift(
        self,
        question: str,
        history: list[ChatMessage],
        llm_config: ProviderRuntimeConfig,
    ) -> tuple[str, bool, LLMUsage]:
        """无历史直接跳过；有历史时仅传入裁剪纯问答历史，输出 (standalone_query, is_topic_shift, usage)。"""
        clean_question = (question or "").strip()
        if not history or not clean_question:
            return clean_question, False, LLMUsage()

        history_lines = format_history_lines(
            history,
            max_turns=self._max_history_turns,
            max_answer_chars=self._max_history_answer_chars,
        )
        if not history_lines:
            return clean_question, False, LLMUsage()

        rewrite_cfg = llm_config.model_copy(
            update={"temperature": REWRITE_TEMPERATURE, "max_tokens": REWRITE_MAX_TOKENS}
        )
        user_prompt = (
            "【最近纯文本对话历史】\n"
            + "\n".join(history_lines)
            + f"\n\n【最新提问】\n{clean_question}\n\n请输出 JSON："
        )
        messages = [
            LLMMessage(role="system", content=build_rewrite_system_prompt(self._project_context)),
            LLMMessage(role="user", content=user_prompt),
        ]
        try:
            client = self._llm_factory.get_client(rewrite_cfg.provider)
            resp = await client.generate(messages, rewrite_cfg)
            standalone, is_topic_shift = _parse_rewrite_output(resp.text, clean_question)
            return standalone, is_topic_shift, resp.usage
        except Exception as exc:
            logger.warning("Query rewrite failed, falling back to original query: %s", exc)
            return clean_question, False, LLMUsage()

    async def rewrite(
        self,
        question: str,
        history: list[ChatMessage],
        llm_config: ProviderRuntimeConfig,
    ) -> tuple[str, LLMUsage]:
        """向后兼容包装：返回 (standalone_query, usage)。"""
        standalone, _, usage = await self.rewrite_with_topic_shift(question, history, llm_config)
        return standalone, usage
