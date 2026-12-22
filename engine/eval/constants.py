"""端到端评测引擎集中常量与提示词定义（零魔法数）。"""
from __future__ import annotations

EVAL_RUN_ID_PREFIX = "e2e_"
EVAL_RUN_FILE_SUFFIX = ".json"
BADCASE_EVAL_ID_PREFIX = "eval_bc_"
SLOT_STATUS_READY = "ready"

BUCKET_CROSS_DOC_CONFLICT = "cross_doc_conflict"
BUCKET_TBD_AND_UNANSWERABLE = "tbd_and_unanswerable"

MIN_SCORE = 0.0
MAX_SCORE = 1.0
SHORT_REFUSAL_MAX_CHARS = 240
LEADING_WINDOW_CHARS = 140

from engine.orchestration.refusal_phrases import (
    STRONG_REFUSAL_PHRASES,
    WEAK_REFUSAL_PHRASES,
)

CONFLICT_WARNING_MARKER = "存在跨文档口径冲突"

JUDGE_SYSTEM_PROMPT = (
    "你是严谨的游戏策划文档 RAG 评测裁判。请根据【问题】、【期望行为】、【参考必含要点】、"
    "【参考答案】、【检索命中片段】与【待测模型回答】，客观给出 0.0 到 1.0 之间的评分。\n"
    "评分标准：\n"
    "1. faithfulness（忠实度 0~1）：回答是否严格忠于检索片段或正确执行拒答/说明待定；"
    "若编造数值、规则或越界引用则大幅扣分；若题目为拒答/待定且模型正确拒答或指出未定，给 1.0。\n"
    "2. coverage（覆盖率 0~1）：回答对【参考必含要点】和【参考答案】核心信息的覆盖比例；"
    "若题目为拒答/待定且模型正确拒答或指出缺失点，给 1.0。\n"
    "仅输出合法 JSON，格式严格为："
    '{"faithfulness": 0.0, "coverage": 0.0, "reason": "简短中文理由"}'
)

JUDGE_USER_TEMPLATE = (
    "【题目 ID】{item_id}\n"
    "【问题】{question}\n"
    "【期望行为】{expected_behavior}（is_unanswerable={is_unanswerable}）\n"
    "【参考必含要点】\n{must_include_facts}\n"
    "【参考答案】{reference_answer}\n"
    "【检索命中片段摘要】\n{chunks_preview}\n"
    "【待测模型回答】\n{answer}\n"
)

JUDGE_MAX_CHUNKS_IN_PROMPT = 5
JUDGE_CHUNK_PREVIEW_CHARS = 350
