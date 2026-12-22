"""三层 Prompt 组装器（引擎通用基础层 + Project Pack 政策层 + 运行时动态上下文层）。"""
from __future__ import annotations

from engine.orchestration.prompts import (
    GAME_DOC_SYSTEM_PROMPT,
    QUERY_REWRITE_SYSTEM_PROMPT,
    format_context_prompt,
)
from engine.pack_loader import ProjectContext
from engine.schemas import DBEvidenceItem, GoldenQAHitRef, RetrievedChunkRef

_PLANNER_BASE_SYSTEM_PROMPT = """你是游戏产品知识库的轻量查询规划器（QueryPlanner）。
请结合最近对话历史（若有）完成话题切换判定、指代消解、检索改写与数据源路由，并严格只输出一个合法 JSON 对象（不要输出任何解释或 Markdown 之外的多余文本）：

{
  "is_topic_shift": false,
  "standalone_query": "补全指代后的完整独立问题",
  "route": "doc_only | db_only | hybrid | clarify | transform_previous",
  "doc_queries": ["适合策划文档检索的改写查询1", "子查询2"],
  "db_intent": "需要去数据库查什么（若不查库则为空字符串）",
  "need_clarify": false,
  "clarify_question": ""
}

【话题切换与指代消解规则（必须严格执行）】
1. 若没有对话历史，`is_topic_shift` 固定为 `false`。
2. 话题切换（`is_topic_shift = true`）：若当前提问开启了与最近对话历史无关的新业务模块、新功能或新主题，必须置 `is_topic_shift` 为 `true`；此时**直接忽略历史**，`standalone_query` 必须原样保留当前问题，`doc_queries` 与 `db_intent` 也严禁混入前文任何历史实体或关键词。
3. 连续追问（`is_topic_shift = false`）：若当前提问是对前文话题的追问、省略主语或包含代词（如“它的刷新间隔呢？”、“这个配置上限呢？”），必须置 `is_topic_shift` 为 `false`，结合历史补全主语与业务实体，生成完全独立的 `standalone_query`。

【路由判定标准】
1. "hybrid"：涉及具体数值、刷新间隔、限购次数、道具属性、线上参数、配置明细，或需要同时核对文档规则口径与数据库配置表真值的问题。
2. "db_only"：明确查数据库表清单、表结构/字段/索引、按配置主键/表名查具体记录或统计行数的问题。
3. "doc_only"：纯玩法机制、流程说明、界面交互、策划案概念、系统规则口径类问题（不涉及查配置表线上真值）。
4. "clarify"：关键实体或对象缺失导致根本无法检索作答（例如只问“它的价格是多少”且无任何上下文）；此时置 need_clarify=true 并给出简短具体的 clarify_question。
5. "transform_previous"：仅当最近对话历史中存在上一轮助手回答，且用户并非发起新查询，而是要求对上一轮回答进行格式整理、总结摘要、翻译、要点提炼或内部对比；此时 doc_queries 置为空数组 []，db_intent 置为空字符串 ""，is_topic_shift 置为 false。若历史中没有上一轮助手回答，禁止输出 transform_previous。

【改写规范】
- standalone_query：连续追问时补全完整主语与书面表达；切换话题时原样输出当前问题，严禁带入旧话题词。
- doc_queries：输出 1~3 条适合向量+BM25 文档检索的精准查询词/子问句（去掉口语废话，保留系统名、模块名、专有名词）；当 route 为 db_only 或 clarify 时可为空数组 []。
- db_intent：当 route 为 hybrid 或 db_only 时，用一句话明确指出需要查询的业务实体、表主题或字段目标；否则为空字符串。"""


def build_pack_policy_layer(project_context: ProjectContext | None) -> str:
    """构建第二层：Project Pack 项目上下文与权威口径策略块。"""
    if project_context is None:
        return ""
    lines: list[str] = [f"【当前项目上下文（{project_context.project.game_name} / {project_context.project_id}）】"]
    if project_context.project.prompt_context.strip():
        lines.append(project_context.project.prompt_context.strip())
    policy = project_context.evidence_policy
    lines.append(f"- 证据源优先级：{' > '.join(policy.source_priority)}")
    if project_context.db_enabled and policy.db_authority_note.strip():
        lines.append(f"- 数据库权威口径：{policy.db_authority_note.strip()}")
    if policy.doc_authority_note.strip():
        lines.append(f"- 文档定位口径：{policy.doc_authority_note.strip()}")
    if project_context.manifest.data_version:
        lines.append(f"- 当前生效数据版本：{project_context.manifest.data_version}（环境：{project_context.manifest.environment}）")
    if project_context.project.currencies:
        lines.append(f"- 项目货币体系：{'、'.join(project_context.project.currencies)}")
    if not project_context.db_enabled:
        lines.append("- 数据源模式：纯文档知识库模式（未配置业务数据库）。")
    return "\n".join(lines)


def build_db_degraded_notice(db_degraded_reason: str) -> str:
    """构建第三层运行时降级提示：明确告知生成模型数据库离线/不可用。"""
    reason = (db_degraded_reason or "").strip()
    if not reason:
        return ""
    return (
        "=== 【数据源降级提示（数据库当前不可用）】 ===\n"
        f"降级原因：{reason}\n"
        "严格要求：\n"
        "1. 当前未能获取数据库实时配置，本次回答仅依据【参考文档片段】或【官方核定口径】作答。\n"
        "2. 必须在回答中显式提醒用户：“当前数据库只读服务暂不可用，以下数值/状态仅来自策划文档参考，请以线上实时配置为准”。\n"
        "3. 严禁宣称已查询数据库或编造 `[DBn]` 角标。"
    )


def build_generation_system_prompt(
    project_context: ProjectContext | None = None,
    db_degraded_reason: str = "",
) -> str:
    """三层组装最终生成用 System Prompt。"""
    sections = [GAME_DOC_SYSTEM_PROMPT]
    pack_layer = build_pack_policy_layer(project_context)
    if pack_layer:
        sections.append(pack_layer)
    if db_degraded_reason.strip():
        sections.append(
            "【本轮降级约束】数据库只读服务当前不可用，严禁虚构数据库查询结果或 `[DBn]` 角标，并须显式提示用户结果仅来自文档参考。"
        )
    return "\n\n".join(sections)


def build_generation_user_prompt(
    question: str,
    chunks: list[RetrievedChunkRef],
    golden_hits: list[GoldenQAHitRef] | None = None,
    db_evidence: list[DBEvidenceItem] | None = None,
    project_context: ProjectContext | None = None,
    db_degraded_reason: str = "",
) -> str:
    """三层组装最终生成用 User Prompt（注入 authority_note 与 DB 降级提示）。"""
    authority_note = (
        project_context.evidence_policy.db_authority_note
        if project_context is not None
        else ""
    )
    degraded_notice = build_db_degraded_notice(db_degraded_reason)
    return format_context_prompt(
        question=question,
        chunks=chunks,
        golden_hits=golden_hits,
        db_evidence=db_evidence,
        db_authority_note=authority_note,
        db_degraded_notice=degraded_notice,
    )


def build_planner_system_prompt(project_context: ProjectContext | None = None) -> str:
    """组装 QueryPlanner System Prompt（基础层 + Pack 路由/Schema 摘要）。"""
    sections = [_PLANNER_BASE_SYSTEM_PROMPT]
    if project_context is None:
        return sections[0]
    hints: list[str] = [f"【当前项目路由上下文（{project_context.project.game_name}）】"]
    if not project_context.db_enabled:
        hints.append("- 当前项目未启用数据库，禁止输出 db_only 或 hybrid，常规查询请路由为 doc_only。")
    else:
        if project_context.routing.table_prefixes:
            hints.append(f"- 表名前缀：{'、'.join(project_context.routing.table_prefixes)}")
        if project_context.routing.pk_columns:
            hints.append(f"- 常见主键字段：{'、'.join(project_context.routing.pk_columns)}")
        if project_context.table_manifest.database:
            hints.append(
                f"- 业务库名：{project_context.table_manifest.database}（共 {project_context.table_manifest.table_count} 张表）"
            )
    if project_context.project.anaphora_markers:
        hints.append(f"- 常见指代词：{'、'.join(project_context.project.anaphora_markers[:12])}")
    sections.append("\n".join(hints))
    return "\n\n".join(sections)


def build_rewrite_system_prompt(project_context: ProjectContext | None = None) -> str:
    """组装 Fast 模式改写器 System Prompt。"""
    if project_context is None or not project_context.project.game_name:
        return QUERY_REWRITE_SYSTEM_PROMPT
    return (
        f"{QUERY_REWRITE_SYSTEM_PROMPT}\n\n"
        f"【当前项目】{project_context.project.game_name}（请保留项目专有名词与配置字段名）。"
    )
