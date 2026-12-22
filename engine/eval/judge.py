"""LLM-as-a-Judge 抽象基类与实现（支持依赖注入与 Mock）。"""
from __future__ import annotations

from abc import ABC, abstractmethod
import json
import logging
import re
from typing import Protocol

from pydantic import BaseModel

from engine.eval.constants import (
    JUDGE_CHUNK_PREVIEW_CHARS,
    JUDGE_MAX_CHUNKS_IN_PROMPT,
    JUDGE_SYSTEM_PROMPT,
    JUDGE_USER_TEMPLATE,
    MAX_SCORE,
    MIN_SCORE,
)
from engine.schemas import (
    EvalDatasetItem,
    LLMMessage,
    LLMResponse,
    ProviderRuntimeConfig,
    RetrievedChunkRef,
)

logger = logging.getLogger(__name__)
_JSON_BLOCK_RE = re.compile(r"\{.*\}", re.DOTALL)


class JudgeScore(BaseModel):
    """单条评测的 LLM Judge 评分结果。"""

    faithfulness: float | None = None
    coverage: float | None = None
    reason: str = ""


class JudgeLLMProtocol(Protocol):
    """Judge 所需的最小异步 LLM 客户端协议。"""

    async def generate(
        self,
        messages: list[LLMMessage],
        config: ProviderRuntimeConfig,
    ) -> LLMResponse: ...


class JudgeClientFactory(Protocol):
    """按 ProviderRuntimeConfig 构建 LLM 客户端的工厂协议。"""

    def __call__(self, config: ProviderRuntimeConfig) -> JudgeLLMProtocol: ...


class BaseEvalJudge(ABC):
    """评测裁判抽象基类。"""

    @abstractmethod
    async def evaluate(
        self,
        item: EvalDatasetItem,
        answer: str,
        chunks: list[RetrievedChunkRef],
        runtime_cfg: ProviderRuntimeConfig,
    ) -> JudgeScore:
        """对单条回答执行忠实度与覆盖率打分。"""


def _clamp_score(raw_value: object) -> float | None:
    """将裁判分数收敛至 [0.0, 1.0]。"""
    if raw_value is None:
        return None
    try:
        numeric = float(raw_value)
    except (TypeError, ValueError):
        return None
    return max(MIN_SCORE, min(MAX_SCORE, round(numeric, 4)))


def parse_judge_json(raw_text: str) -> JudgeScore:
    """从裁判输出文本中稳健提取 JSON 分数。"""
    cleaned = raw_text.strip()
    match = _JSON_BLOCK_RE.search(cleaned)
    if not match:
        return JudgeScore(reason="Judge 未输出合法 JSON")
    try:
        payload = json.loads(match.group(0))
    except json.JSONDecodeError as exc:
        logger.warning("Judge JSON 解析失败: %s", exc)
        return JudgeScore(reason=f"Judge JSON 解析失败: {exc}")

    return JudgeScore(
        faithfulness=_clamp_score(payload.get("faithfulness")),
        coverage=_clamp_score(payload.get("coverage")),
        reason=str(payload.get("reason", ""))[:300],
    )


def _format_chunks_preview(chunks: list[RetrievedChunkRef]) -> str:
    """格式化命中的检索片段摘要供裁判参考。"""
    if not chunks:
        return "(无检索命中片段)"
    lines: list[str] = []
    for chunk in chunks[:JUDGE_MAX_CHUNKS_IN_PROMPT]:
        snippet = chunk.expanded_text[:JUDGE_CHUNK_PREVIEW_CHARS].replace("\n", " ")
        lines.append(f"[{chunk.index}] {chunk.doc_id} | {chunk.heading_path}: {snippet}")
    return "\n".join(lines)


class LLMEvalJudge(BaseEvalJudge):
    """基于注入 LLM 客户端工厂的端到端评测裁判。"""

    def __init__(self, client_factory: JudgeClientFactory) -> None:
        self._client_factory = client_factory

    async def evaluate(
        self,
        item: EvalDatasetItem,
        answer: str,
        chunks: list[RetrievedChunkRef],
        runtime_cfg: ProviderRuntimeConfig,
    ) -> JudgeScore:
        """调用指定 Judge LLM 评估回答忠实度与覆盖率。"""
        facts_text = "\n".join(f"- {fact}" for fact in item.must_include_facts) or "(无)"
        user_prompt = JUDGE_USER_TEMPLATE.format(
            item_id=item.id,
            question=item.question,
            expected_behavior=item.expected_behavior.value,
            is_unanswerable=item.is_unanswerable,
            must_include_facts=facts_text,
            reference_answer=item.reference_answer or "(无)",
            chunks_preview=_format_chunks_preview(chunks),
            answer=answer or "(空回答)",
        )
        messages = [
            LLMMessage(role="system", content=JUDGE_SYSTEM_PROMPT),
            LLMMessage(role="user", content=user_prompt),
        ]
        client = self._client_factory(runtime_cfg)
        response = await client.generate(messages=messages, config=runtime_cfg)
        return parse_judge_json(response.text)
