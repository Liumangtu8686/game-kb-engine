"""双后端返回结果对比工具：时间、浮点与列表顺序做规范化后逐字段比较。"""
from __future__ import annotations

from datetime import datetime
from typing import Any

_ID_KEYS = ("badcase_id", "qa_id", "run_id")
_FLOAT_TOLERANCE = 1e-9


def _as_instant(value: str) -> str | None:
    """ISO 时间串统一成带时区的标准形式；不是时间串则返回 None。"""
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.isoformat()


def normalize(value: Any) -> Any:
    """规范化 JSON 值：字典键无关顺序、时间串统一格式、浮点消除精度噪声。"""
    if isinstance(value, dict):
        return {str(key): normalize(item) for key, item in value.items()}
    if isinstance(value, list):
        return [normalize(item) for item in value]
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, float):
        return round(value, 9)
    if isinstance(value, str):
        instant = _as_instant(value)
        return f"<instant>{instant}" if instant is not None else value
    return value


def _id_key(items: list[Any]) -> str | None:
    if not items or not all(isinstance(item, dict) for item in items):
        return None
    for key in _ID_KEYS:
        if all(key in item for item in items):
            return key
    return None


def deep_diff(
    left: Any,
    right: Any,
    path: str = "$",
    known: dict[str, str] | None = None,
    notes: list[str] | None = None,
) -> list[str]:
    """递归比较两个 JSON 值，返回不一致的路径说明列表。

    - 带主键的列表先按主键排序再比较（排序方式不同不算数据不一致，但会记入 notes）。
    - known 为“已知且可解释的差异”路径 -> 原因，命中时跳过并记入 notes。
    """
    known = known or {}
    notes = notes if notes is not None else []
    if path in known:
        notes.append(f"已知差异 {path}：{known[path]}")
        return []
    if isinstance(left, list) and isinstance(right, list):
        return _diff_lists(left, right, path, known, notes)
    if isinstance(left, dict) and isinstance(right, dict):
        return _diff_dicts(left, right, path, known, notes)
    if normalize(left) != normalize(right):
        return [f"{path}: local={left!r} postgres={right!r}"]
    return []


def _diff_dicts(left: dict, right: dict, path: str, known: dict, notes: list) -> list[str]:
    diffs: list[str] = []
    for key in sorted(set(left) | set(right)):
        if key not in left or key not in right:
            diffs.append(f"{path}.{key}: 仅 {'postgres' if key in right else 'local'} 存在")
            continue
        diffs.extend(deep_diff(left[key], right[key], f"{path}.{key}", known, notes))
    return diffs


def _diff_lists(left: list, right: list, path: str, known: dict, notes: list) -> list[str]:
    if len(left) != len(right):
        return [f"{path}: 数量不同 local={len(left)} postgres={len(right)}"]
    id_key = _id_key(left)
    if id_key is not None and [item[id_key] for item in left] != [item[id_key] for item in right]:
        notes.append(f"排序方式不同 {path}：已按 {id_key} 排序后比较")
        left = sorted(left, key=lambda item: str(item[id_key]))
        right = sorted(right, key=lambda item: str(item[id_key]))
    diffs: list[str] = []
    for idx, (item_left, item_right) in enumerate(zip(left, right)):
        diffs.extend(deep_diff(item_left, item_right, f"{path}[{idx}]", known, notes))
    return diffs
