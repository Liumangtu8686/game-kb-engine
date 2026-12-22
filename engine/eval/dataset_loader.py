"""端到端评测数据集加载与过滤模块。"""
from __future__ import annotations

import json
import logging
from pathlib import Path

from engine.config import ExpectedBehavior
from engine.eval.constants import (
    BUCKET_CROSS_DOC_CONFLICT,
    BUCKET_TBD_AND_UNANSWERABLE,
    SLOT_STATUS_READY,
)
from engine.exceptions import EvalRunError
from engine.schemas import EvalDatasetItem, EvalRunRequest

logger = logging.getLogger(__name__)


def load_eval_dataset(dataset_path: Path) -> list[EvalDatasetItem]:
    """从 JSONL 加载全量评测条目（含仅 LLM 拒答题）。"""
    if not dataset_path.exists():
        raise EvalRunError(f"评测集文件不存在: {dataset_path}", status_code=404)

    items: list[EvalDatasetItem] = []
    try:
        with dataset_path.open("r", encoding="utf-8") as fp:
            for line_no, raw in enumerate(fp, start=1):
                line = raw.strip()
                if not line:
                    continue
                payload = json.loads(line)
                items.append(EvalDatasetItem.model_validate(payload))
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        logger.exception("加载评测集失败 path=%s", dataset_path)
        raise EvalRunError(f"评测集解析失败: {exc}", status_code=400) from exc
    return items


def _is_conflict_or_refusal(item: EvalDatasetItem) -> bool:
    """判断条目是否属于跨文档冲突或拒答/待定抽测桶。"""
    if item.category in {BUCKET_CROSS_DOC_CONFLICT, BUCKET_TBD_AND_UNANSWERABLE}:
        return True
    if item.is_unanswerable:
        return True
    return item.expected_behavior in {
        ExpectedBehavior.POINT_OUT_CONFLICT,
        ExpectedBehavior.REFUSE,
        ExpectedBehavior.STATE_TBD_OR_RESERVED,
    }


def filter_eval_items(
    items: list[EvalDatasetItem],
    request: EvalRunRequest,
) -> list[EvalDatasetItem]:
    """按请求条件筛选评测条目（始终保留 8 条 eval_llm 专用拒答题）。"""
    include_set = {item_id.strip() for item_id in request.include_ids if item_id.strip()}
    category_set = {cat.strip() for cat in request.categories if cat.strip()}

    filtered: list[EvalDatasetItem] = []
    for item in items:
        if not item.eval_llm:
            continue
        if include_set and item.id not in include_set:
            continue
        if not include_set and item.slot_status != SLOT_STATUS_READY:
            continue
        if category_set and item.category not in category_set:
            continue
        if request.only_conflict_and_refusal and not _is_conflict_or_refusal(item):
            continue
        filtered.append(item)

    if request.limit is not None and request.limit > 0:
        return filtered[: request.limit]
    return filtered
