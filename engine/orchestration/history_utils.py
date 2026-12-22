"""多轮会话历史纯文本裁剪器（仅保留近期纯问答，严禁写入旧证据、图片、SQL 或工具输出）。"""
from __future__ import annotations

import re

from engine.config import MAX_HISTORY_ANSWER_CHARS, MAX_HISTORY_TURNS
from engine.schemas import ChatMessage

_MD_IMAGE_PATTERN = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_FENCED_CODE_BLOCK_PATTERN = re.compile(r"```[\s\S]*?```")
_NUMERIC_WARNING_PATTERN = re.compile(r"(?m)^\s*>\s*⚠️\s*数值核对提示：.*$")
_WHITESPACE_RUN_PATTERN = re.compile(r"\s+")

_LEAKED_EVIDENCE_MARKERS: tuple[str, ...] = (
    "=== 【数据库只读查询结果",
    "=== 【最高优先级：官方人工核定口径",
    "【参考文档片段】",
    "【数据库只读查询结果",
    "【工具返回",
)
_SENTENCE_BREAK_CHARS = ("。", "！", "？", "；", "\n")


def strip_evidence_and_media(text: str) -> str:
    """剥离历史文本中可能混入的旧证据块、代码块、图片 Markdown 与核对告警。"""
    cleaned = (text or "").strip()
    if not cleaned:
        return ""
    for marker in _LEAKED_EVIDENCE_MARKERS:
        idx = cleaned.find(marker)
        if idx >= 0:
            cleaned = cleaned[:idx]
    cleaned = _FENCED_CODE_BLOCK_PATTERN.sub(" ", cleaned)
    cleaned = _MD_IMAGE_PATTERN.sub("", cleaned)
    cleaned = _NUMERIC_WARNING_PATTERN.sub("", cleaned)
    cleaned = _WHITESPACE_RUN_PATTERN.sub(" ", cleaned).strip()
    return cleaned


def truncate_history_answer(
    text: str,
    max_chars: int = MAX_HISTORY_ANSWER_CHARS,
) -> str:
    """将单条历史助手回答净化并压缩至核心结论（默认不超过 200 字）。"""
    cleaned = strip_evidence_and_media(text)
    if not cleaned:
        return ""
    limit = max(1, max_chars)
    if len(cleaned) <= limit:
        return cleaned
    if limit == 1:
        return "…"
    head = cleaned[: limit - 1]
    min_cut = limit // 2
    best_pos = max((head.rfind(ch) for ch in _SENTENCE_BREAK_CHARS), default=-1)
    if best_pos >= min_cut:
        return head[: best_pos + 1].rstrip()
    return f"{head.rstrip()}…"


def trim_pure_qa_history(
    history: list[ChatMessage],
    max_turns: int = MAX_HISTORY_TURNS,
    max_answer_chars: int = MAX_HISTORY_ANSWER_CHARS,
) -> list[ChatMessage]:
    """裁剪多轮历史：仅保留最近 max_turns 轮纯文本问答，助手长回答压缩保留核心结论。"""
    if max_turns <= 0 or not history:
        return []
    sanitized: list[ChatMessage] = []
    for msg in history:
        if msg.role not in ("user", "assistant"):
            continue
        content = (
            strip_evidence_and_media(msg.content)
            if msg.role == "user"
            else truncate_history_answer(msg.content, max_chars=max_answer_chars)
        )
        if content:
            sanitized.append(ChatMessage(role=msg.role, content=content))
    return sanitized[-(max_turns * 2) :]


def format_history_lines(
    history: list[ChatMessage],
    max_turns: int = MAX_HISTORY_TURNS,
    max_answer_chars: int = MAX_HISTORY_ANSWER_CHARS,
) -> list[str]:
    """将裁剪净化后的纯文本问答格式化为前置理解层 Prompt 文本行。"""
    trimmed = trim_pure_qa_history(
        history,
        max_turns=max_turns,
        max_answer_chars=max_answer_chars,
    )
    return [
        f"{'用户' if msg.role == 'user' else '助手'}: {msg.content}"
        for msg in trimmed
    ]


def extract_last_assistant_answer(history: list[ChatMessage]) -> str:
    """提取最近一轮完整助手最终回答（纯文本，供 transform_previous 二次加工使用）。"""
    for msg in reversed(history or []):
        if msg.role != "assistant":
            continue
        cleaned = strip_evidence_and_media(msg.content)
        if cleaned:
            return cleaned
    return ""
