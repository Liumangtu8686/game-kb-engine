"""统一的语义拒答与跨文档冲突短语表（orchestration 与 eval 单一真源，支持 Pack 扩展）。"""
from __future__ import annotations

from engine.config import DB_DOC_CONFLICT_MARKER
from engine.pack_loader import EvidencePolicy

BOILERPLATE_PREAMBLE_PHRASES: tuple[str, ...] = (
    "已查阅",
    "相关章节",
    "参考章节",
    "供人工确认",
)

CONFLICT_COMPARISON_MARKERS: tuple[str, ...] = (
    "⚠️ 存在跨文档口径冲突",
    "存在跨文档口径冲突",
    "跨文档口径冲突",
    "存在口径冲突",
    DB_DOC_CONFLICT_MARKER,
    "文档口径与线上配置不一致",
)

CORE_MISSING_CONCLUSION_PHRASES: tuple[str, ...] = (
    "标注为待补充",
    "暂无具体配置",
    "不能直接当配置",
    "不可作为配置",
    "不可直接作为配置",
    "并未配置具体数值",
    "未配置具体数值",
    "未提供具体数值",
    "无法从文档中提取",
)

LEADING_CORE_MISSING_PHRASES: tuple[str, ...] = (
    "并未提供",
    "并未配置",
    "仅为示例",
    "数值为示例",
    "待补充",
)

STRONG_REFUSAL_PHRASES: tuple[str, ...] = (
    "现有策划文档中未找到",
    "未找到与该问题直接相关的依据",
    "现有策划文档未明确说明",
    "现有文档未明确说明",
    "策划文档未明确说明",
    "文档未明确说明",
    "当前标注为待定",
    "标注为待定",
    "暂未定案",
    "无法据此给出可靠结论",
    "不在现有策划文档",
    "文档中未明确记载",
    "文档未提及该内容",
    "无法从参考文档中得知",
    "没有相关策划文档",
    "未明确列出",
    "数据均缺失",
    "预留位置，案子暂时不包含",
)

WEAK_REFUSAL_PHRASES: tuple[str, ...] = (
    "未明确说明",
    "未明确配置",
    "未明确给出",
    "未提及",
    "没有提及",
    "暂未配置",
    "未公开",
    "无法回答",
    "无法确定",
    "无法确认",
    "无法判断",
    "待定",
    "tbd",
    "均缺失",
    "文档未说明",
    "没有相关记录",
)


def merge_refusal_phrases(
    evidence_policy: EvidencePolicy | None = None,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """合并引擎通用拒答短语与 Project Pack 自定义拒答短语（按小写去重保序）。"""
    if evidence_policy is None:
        return STRONG_REFUSAL_PHRASES, WEAK_REFUSAL_PHRASES

    strong = tuple(
        dict.fromkeys(
            p.strip().lower()
            for p in (*STRONG_REFUSAL_PHRASES, *evidence_policy.refusal_phrases_strong)
            if p and p.strip()
        )
    )
    weak = tuple(
        dict.fromkeys(
            p.strip().lower()
            for p in (*WEAK_REFUSAL_PHRASES, *evidence_policy.refusal_phrases_weak)
            if p and p.strip()
        )
    )
    return strong, weak
