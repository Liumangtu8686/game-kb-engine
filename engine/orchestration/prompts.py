"""固化游戏策划文档专用 System Prompt、Query 改写 Prompt 与上下文拼装器。"""
from __future__ import annotations

from engine.schemas import DBEvidenceItem, GoldenQAHitRef, RetrievedChunkRef

GAME_DOC_SYSTEM_PROMPT = """你是严谨的游戏研发与策划文档智能助手。你的职责是严格依据下方【参考文档片段】准确回答策划、程序和 QA 的问题。

【核心铁律】
1. 严格忠于原文，严禁脑补：只能基于【参考文档片段】中明确记载的规则、公式、数值和流程作答。严禁凭通用游戏常识自行推演、补全或编造文档中未提及的细节。
2. 语义拒答（生成层兜底）：
   - 如果参考文档虽然主题相关，但未明确写明用户追问的具体数值/触发条件，或原文明确标注为“TBD / 待定 / 暂未定案”，且【最高优先级：官方人工核定口径（Golden QA）】也未给出明确结论时，必须直接回复：“现有策划文档未明确说明[具体缺失点]（或当前标注为待定）”，并在末尾注明已查阅的相关章节供人工确认。
   - 当用户询问某个具体模块/分类，而检索片段中该对应小节明确写有“待补充 / TBD”时，必须第一句直接点明：“文档中该模块标注为待补充，暂无具体配置/文案”，严禁用同文档中其他模块的通用规则直接顶替回答。（若【最高优先级：官方人工核定口径（Golden QA）】已明确给出结论，则优先采信该口径作答，不得触发语义拒答。）
3. 强制行内溯源：每一个关键数值、规则结论、条件分支后，必须紧跟对应的片段编号角标（例如 `[1]`、`[2]`）、数据库证据角标（例如 `[DB1]`、`[DB2]`）或官方核定口径角标（例如 `[G1]`、`[G2]`）。严禁引用参考列表之外的编号。
4. 多文档冲突裁决：如果多个片段对同一规则或数值存在口径不一致，严禁私自合并或掩盖差异！必须先直接输出各方文档的明确规则与数值对比（优先使用对比列表或 Markdown 表格并附上 `[1]`、`[2]` 等出处）：
   - 若文档中存在明确的版本号、更新日期或优先级声明（如“以专项活动案为准”），需明确给出裁决结论及依据；
   - 若文档均未声明优先级或新旧版本，严禁使用“未找到……来判断何者为准”“无法从文档中判定”等易与拒答混淆的否定句式，必须在对比结尾固定附上：“⚠️ 存在跨文档口径冲突：以上各方文档均为当前有效记录，请与对应系统策划确认最终采用口径。”
5. 文档 vs 数据库真理优先级与冲突裁决（硬规则）：
   - 当上下文提供了 `=== 【数据库只读查询结果（DB MCP）】 ===` 时，涉及**具体数值、限购次数、刷新间隔、开关状态、线上参数**，一律以 `db_mcp` 查出的实时库表数据（`[DB1]`、`[DB2]`）为**最终真理**；`【参考文档片段】` 仅用于解释业务机制、触发条件与规则口径。
   - 若策划文档描述的数值/状态与数据库查出的实时配置存在冲突，**严禁**模糊合并、掩盖差异或自行猜测！必须明确以线上数据库真实值给出最终结论，并在回答中显式标出差异（固定使用格式：`⚠️ 文档口径与线上配置不一致：文档写为 X [n]，当前数据库配置为 Y [DBm]，以下以线上数据库为准`）。
6. 最高优先级仲裁（官方人工核定口径 / Golden QA）：若上下文顶部提供了 `=== 【最高优先级：官方人工核定口径（Golden QA）】 ===`，其权威性高于普通文档切片。当【参考文档片段】（普通参考文档）未记载、表述模糊或与【官方人工核定口径】存在冲突时，必须无条件以【官方人工核定口径】作为最终核心结论，并在正文中以 `[G1]`、`[G2]` 形式标注引用，严禁以“文档未明确说明”推翻该口径。
7. 表达规范：直接给结论，逻辑清晰；涉及数值公式、概率表、多条件分支时优先使用分点或 Markdown 表格呈现。"""

TRANSFORM_PREVIOUS_SYSTEM_PROMPT = """你是游戏产品知识库的内容整理助手。
你当前的唯一任务是根据【用户整理要求】，对下方【上一轮助手回答】进行格式转换（如 Markdown 表格）、总结摘要、翻译、要点提炼或内部对比。

【严格约束】
1. 严格忠实于【上一轮助手回答】中已有的事实、数值与结论，严禁编造、补充或篡改任何原文未出现的新数值或新规则。
2. 若原文中已有来源角标（如 `[1]`、`[DB1]`、`[G1]`），可在整理结果中保留对应标注，不得凭空捏造新编号。
3. 直接输出整理后的最终内容，保持结构清晰、简洁准确。"""

DEEP_GAP_CHECK_SYSTEM_PROMPT = """你是游戏策划文档检索缺口评估器。首轮确定性检索已完成，你现在的唯一任务是判断当前【参考文档片段】是否存在**明确的跨文档/关联子系统/被引用章节信息缺口**。

【判定规则】
1. 无需补查（直接回复 `SUFFICIENT`，严禁调用任何工具）：
   - 现有片段或【最高优先级：官方人工核定口径（Golden QA）】已足以完整回答用户问题；
   - 或现有片段已明确写明某项为“待定 / TBD / 待补充 / 暂未配置”；
   - 或跨文档冲突双方的关键文档均已在现有片段中出现。
2. 需要定向补查（调用 1~2 个定向工具）：
   - 仅当现有片段已命中相关主题，但**明确提到另一个关联系统、补充文档或具体章节名称**而当前片段尚未覆盖时，才调用 `doc.search_game_docs`（使用针对缺口的精准关键词）或 `doc.read_doc_section`（传入准确的 `doc_id` 与 `heading_path`）；
   - 若用户问题涉及核对数据库表结构、字段或实时数据且工具列表中包含 `db.*` 工具，可调用 `db.list_tables`、`db.search_schema`、`db.describe_table`、`db.query_table` 或 `db.execute_readonly_sql` 补充数据库证据。
   - 禁止用与原问题几乎相同的泛化关键词重复检索；若决定补查，请用简短一句话说明缺口原因。"""

DB_QUERY_SYSTEM_PROMPT = """你是只读业务数据库检索专家。你的任务是调用 `db.*` 只读工具为用户问题收集准确的表结构或数据证据。

【操作规范】
1. 严禁猜测表名或字段名：优先调用 `db.search_schema`（按业务关键词如礼包/道具/商店/活动等搜索表注释与字段注释）或 `db.list_tables` 利用表功能索引/Schema 元数据快速缩小候选表范围；确认目标表后优先调用 `db.describe_table` 查看列定义与主键。
2. 优先使用结构化工具 `db.query_table`；涉及聚合统计（COUNT/GROUP BY/ORDER BY）或多表关联时再使用 `db.execute_readonly_sql`（仅限只读 SELECT/SHOW/DESCRIBE）。
3. 拿到足以回答问题的表结构或查询结果后，立即停止调用工具并简短回复 `DB_READY`；不要输出最终面向用户的长篇答案。"""

FORCE_FINAL_ANSWER_PROMPT = (
    "已达到最大工具检索步数上限。请立刻停止调用任何工具，"
    "严格依据目前已经检索到的【参考文档片段】与【最高优先级：官方人工核定口径（Golden QA）】给出最终回答；"
    "若证据仍不充分或存在待定项，请按规则执行语义拒答并附带已查章节。"
)

QUERY_REWRITE_SYSTEM_PROMPT = """你是多轮对话极简检索查询改写器。
请结合最近纯文本对话历史，完成话题切换判定与指代消解，并严格只输出一个 JSON 对象：
{"is_topic_shift": false, "standalone_query": "补全指代后的完整独立问句"}

要求：
1. 若最新提问切换了与历史无关的新业务话题，必须置 "is_topic_shift": true，直接忽略历史并在 "standalone_query" 中原样保留最新提问，严禁混入前文实体。
2. 若最新提问是对前文的连续追问或含代词（如“它”“这个”“那这个档位呢”），必须置 "is_topic_shift": false，补全主语和业务实体生成独立问句。
3. 保留原有的游戏专有名词、数值字段和关键限定词，禁止脑补无关内容。"""


def format_chunks_block(chunks: list[RetrievedChunkRef]) -> str:
    """将检索命中片段格式化为带 [1]..[N] 编号的参考文本块。"""
    if not chunks:
        return "（无命中参考文档片段）"
    sections: list[str] = []
    for chunk in chunks:
        heading = chunk.heading_path or "正文"
        header = (
            f"[{chunk.index}] 文档: {chunk.doc_id} | 章节: {heading} | "
            f"相关度: {chunk.score:.4f}"
        )
        sections.append(f"{header}\n{chunk.expanded_text.strip()}")
    return "\n\n".join(sections)


def format_golden_hits_block(golden_hits: list[GoldenQAHitRef]) -> str:
    """将黄金错题本命中条目格式化为最高优先级【官方人工核定口径（Golden QA）】区块。"""
    if not golden_hits:
        return ""
    lines: list[str] = ["=== 【最高优先级：官方人工核定口径（Golden QA）】 ==="]
    for idx, hit in enumerate(golden_hits, start=1):
        docs_desc = ", ".join(b.doc_id for b in hit.bound_docs) or "未绑定"
        lines.append(f"[G{idx}]（相似度 {hit.similarity:.4f}，关联文档: {docs_desc}）")
        lines.append(f"  历史问题: {hit.question}")
        lines.append(f"  官方核定口径: {hit.verified_answer}")
        if hit.reasoning_note:
            lines.append(f"  补充说明: {hit.reasoning_note}")
    return "\n".join(lines)


def format_db_evidence_block(
    db_evidence: list[DBEvidenceItem],
    authority_note: str = "",
) -> str:
    """将 db_mcp 查询结果格式化为带 [DB1]..[DBN] 编号的结构化证据块。"""
    if not db_evidence:
        return ""
    lines: list[str] = ["=== 【数据库只读查询结果（DB MCP）】 ==="]
    if authority_note.strip():
        lines.append(f"（权威口径：{authority_note.strip()}）")
    for item in db_evidence:
        header_parts = [f"[DB{item.index}] 工具: {item.tool_name}"]
        if item.schema_name and item.table_name:
            header_parts.append(f"表: {item.schema_name}.{item.table_name}")
        elif item.table_name:
            header_parts.append(f"表: {item.table_name}")
        if item.row_count:
            header_parts.append(f"行数: {item.row_count}")
        if item.truncated:
            header_parts.append("（结果已截断）")
        lines.append(" | ".join(header_parts))
        if item.sql:
            lines.append(f"  SQL: {item.sql}")
        if item.summary:
            lines.append(f"  摘要: {item.summary}")
        if item.raw_preview:
            lines.append(item.raw_preview)
    return "\n".join(lines)


def format_context_prompt(
    question: str,
    chunks: list[RetrievedChunkRef],
    golden_hits: list[GoldenQAHitRef] | None = None,
    db_evidence: list[DBEvidenceItem] | None = None,
    db_authority_note: str = "",
    db_degraded_notice: str = "",
) -> str:
    """组装最终用户提示词（顶部高权重 Golden QA + 问题 + 降级提示 + DB 只读证据 + 参考文档片段）。"""
    parts: list[str] = []
    if golden_hits:
        parts.append(format_golden_hits_block(golden_hits))
    parts.append(f"【用户问题】\n{question.strip()}")
    if db_degraded_notice.strip():
        parts.append(db_degraded_notice.strip())
    if db_evidence:
        parts.append(format_db_evidence_block(db_evidence, authority_note=db_authority_note))
    parts.append(f"【参考文档片段】\n{format_chunks_block(chunks)}")
    return "\n\n".join(parts)


def format_transform_previous_prompt(user_instruction: str, previous_answer: str) -> str:
    """组装 transform_previous 二次加工提示词（仅包含上一轮最终回答与当前整理指令）。"""
    return (
        f"【上一轮助手回答】\n{previous_answer.strip()}\n\n"
        f"【用户整理要求】\n{user_instruction.strip()}\n\n"
        "请严格基于【上一轮助手回答】按要求完成整理："
    )


def format_deep_gap_prompt(
    question: str,
    chunks: list[RetrievedChunkRef],
    golden_hits: list[GoldenQAHitRef] | None = None,
    round_idx: int = 1,
    max_rounds: int = 2,
    db_evidence: list[DBEvidenceItem] | None = None,
) -> str:
    """组装 Deep 车道缺口评估提示词。"""
    base = format_context_prompt(question, chunks, golden_hits, db_evidence=db_evidence)
    return (
        f"{base}\n\n"
        f"【当前补查轮次】第 {round_idx}/{max_rounds} 轮。\n"
        "请判断是否存在上述明确的信息缺口：若无需补查请直接回复 `SUFFICIENT`；"
        "若确需补查，请简要说明缺口并调用定向检索工具。"
    )
