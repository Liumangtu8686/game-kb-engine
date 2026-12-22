"""跨游戏量纲归一化、列单位安全推断与等价数值比较器（支持 Pack 自定义 unit_scales）。"""
from __future__ import annotations

from dataclasses import dataclass
import re

from engine.pack_loader import ProjectContext, UnitSpec

_TIME_ROOT_TOKENS = frozenset(
    {
        "rf",
        "refresh",
        "cd",
        "cool",
        "cooldown",
        "wait",
        "dur",
        "duration",
        "interval",
        "time",
        "reset",
        "expire",
        "delay",
        "ttl",
        "life",
        "buff",
        "stay",
        "lock",
        "rotate",
    }
)
_MINUTE_EXACT_TOKENS = frozenset({"minute", "minutes", "mins"})
_SECOND_EXACT_TOKENS = frozenset({"sec", "secs", "second", "seconds"})
_MS_EXACT_TOKENS = frozenset({"ms", "msec", "msecs", "millisecond", "milliseconds"})
_HOUR_EXACT_TOKENS = frozenset({"hr", "hrs", "hour", "hours"})
_DAY_EXACT_TOKENS = frozenset({"day", "days"})
_FEN_EXACT_TOKENS = frozenset({"fen"})
_BP_EXACT_TOKENS = frozenset({"bp", "bps"})
_PM_EXACT_TOKENS = frozenset({"pm", "permille"})
_PCT_EXACT_TOKENS = frozenset({"pct", "percent"})

_BUILTIN_UNIT_MAP: dict[str, tuple[str, float]] = {
    "毫秒": ("second", 0.001),
    "ms": ("second", 0.001),
    "秒": ("second", 1.0),
    "s": ("second", 1.0),
    "sec": ("second", 1.0),
    "分钟": ("second", 60.0),
    "min": ("second", 60.0),
    "时": ("second", 3600.0),
    "小时": ("second", 3600.0),
    "h": ("second", 3600.0),
    "hour": ("second", 3600.0),
    "天": ("second", 86400.0),
    "day": ("second", 86400.0),
    "人民币分": ("yuan", 0.01),
    "元": ("yuan", 1.0),
    "rmb": ("yuan", 1.0),
    "万分比": ("ratio", 0.0001),
    "bp": ("ratio", 0.0001),
    "千分比": ("ratio", 0.001),
    "‰": ("ratio", 0.001),
    "pm": ("ratio", 0.001),
    "%": ("ratio", 0.01),
    "％": ("ratio", 0.01),
    "倍": ("ratio", 1.0),
}

_TIME_CANONICAL = "second"
_YUAN_CANONICAL = "yuan"
_RATIO_CANONICAL = "ratio"


@dataclass(frozen=True)
class NormalizedQuantity:
    """归一化后的数值量纲。"""

    raw_value: float
    raw_unit: str
    canonical_value: float | None
    canonical_unit: str


def _collect_unit_table(
    project_context: ProjectContext | None = None,
    extra_scales: dict[str, UnitSpec] | None = None,
) -> dict[str, tuple[str, float]]:
    table = dict(_BUILTIN_UNIT_MAP)
    sources: list[dict[str, UnitSpec]] = []
    if project_context is not None:
        sources.append(project_context.project.unit_conventions)
        sources.append(project_context.evidence_policy.unit_scales)
    if extra_scales:
        sources.append(extra_scales)
    for mapping in sources:
        for key, spec in mapping.items():
            sym = spec.symbol.strip().lower()
            if sym:
                table[sym] = (spec.canonical.strip().lower(), float(spec.factor))
            clean_key = key.strip().lower()
            if clean_key:
                table[clean_key] = (spec.canonical.strip().lower(), float(spec.factor))
    return table


def _resolve_unit_scale(
    unit: str,
    table: dict[str, tuple[str, float]],
    preferred_canonical: str = "",
) -> tuple[str, float] | None:
    clean = (unit or "").strip().lower().replace("％", "%")
    if not clean:
        return None
    # 中文“分”歧义消解：根据上下文优先量纲选择 人民币分(0.01元) 或 分钟(60秒)
    if clean == "分":
        if preferred_canonical == _TIME_CANONICAL:
            return (_TIME_CANONICAL, 60.0)
        if preferred_canonical == _YUAN_CANONICAL:
            return (_YUAN_CANONICAL, 0.01)
        if "分" in table:
            return table["分"]
        return (_TIME_CANONICAL, 60.0)
    return table.get(clean)


def normalize_quantity(
    value: float,
    unit: str,
    project_context: ProjectContext | None = None,
    preferred_canonical: str = "",
) -> NormalizedQuantity:
    """将带单位的数值换算为标准量纲值。"""
    clean_unit = (unit or "").strip().replace("％", "%")
    table = _collect_unit_table(project_context)
    scale = _resolve_unit_scale(clean_unit, table, preferred_canonical=preferred_canonical)
    if scale is None:
        return NormalizedQuantity(
            raw_value=value,
            raw_unit=clean_unit,
            canonical_value=None,
            canonical_unit="",
        )
    canonical_unit, factor = scale
    return NormalizedQuantity(
        raw_value=value,
        raw_unit=clean_unit,
        canonical_value=value * factor,
        canonical_unit=canonical_unit,
    )


def _close(a: float, b: float, tolerance: float) -> bool:
    bound = max(tolerance, tolerance * max(abs(a), abs(b), 1.0))
    return abs(a - b) <= bound


def are_quantities_equivalent(
    doc_num: float | str,
    doc_unit: str,
    db_num: float | str,
    db_unit: str,
    tolerance: float = 1e-6,
    project_context: ProjectContext | None = None,
    preferred_canonical: str = "",
) -> bool:
    """比较两个带单位数值是否语义等价（严禁在数字相同但单位矛盾时跳过单位校验）。"""
    d_val = float(doc_num)
    b_val = float(db_num)
    u_doc = (doc_unit or "").strip().replace("％", "%")
    u_db = (db_unit or "").strip().replace("％", "%")
    table = _collect_unit_table(project_context)

    if not u_doc and not u_db:
        return _close(d_val, b_val, tolerance)

    if u_doc and u_db:
        # 若一侧是“分”，用另一侧量纲做消歧
        db_scale = _resolve_unit_scale(u_db, table, preferred_canonical=preferred_canonical)
        doc_pref = db_scale[0] if db_scale is not None else preferred_canonical
        doc_scale = _resolve_unit_scale(u_doc, table, preferred_canonical=doc_pref)
        if db_scale is None and doc_scale is not None:
            db_scale = _resolve_unit_scale(u_db, table, preferred_canonical=doc_scale[0])

        if doc_scale is not None and db_scale is not None:
            if doc_scale[0] != db_scale[0]:
                return False
            return _close(d_val * doc_scale[1], b_val * db_scale[1], tolerance)
        # 未知单位：仅当单位字面一致且数值相等时才视为一致
        if u_doc.lower() != u_db.lower():
            return False
        return _close(d_val, b_val, tolerance)

    # 仅一侧带单位：支持比例类（如 1270 千分比 == 1.27，1500 万分比 == 0.15）与裸数字匹配
    present_unit = u_doc or u_db
    present_val = d_val if u_doc else b_val
    bare_val = b_val if u_doc else d_val
    scale = _resolve_unit_scale(present_unit, table, preferred_canonical=preferred_canonical)
    if scale is not None and scale[0] == _RATIO_CANONICAL:
        if _close(present_val * scale[1], bare_val, tolerance):
            return True
    return _close(d_val, b_val, tolerance)


def infer_column_unit(
    col_name: str,
    col_comment: str = "",
    col_unit: str = "",
    default_unit: str = "",
) -> str:
    """基于列元数据与下划线词元边界推断列单位（彻底杜绝 'min' 子串误伤 admin_price/min_level）。"""
    if col_unit.strip():
        return col_unit.strip()

    comment = (col_comment or "").strip()
    if comment:
        for marker, unit in (
            ("人民币分", "分"),
            ("单位：分", "分"),
            ("单位:分", "分"),
            ("(分)", "分"),
            ("（分）", "分"),
            ("万分比", "万分比"),
            ("千分比", "千分比"),
            ("毫秒", "毫秒"),
            ("分钟", "分钟"),
            ("小时", "小时"),
            ("秒", "秒"),
            ("元", "元"),
            ("%", "%"),
        ):
            if marker in comment:
                return unit

    tokens = [tok for tok in re.split(r"[^a-z0-9]+", (col_name or "").lower()) if tok]
    if not tokens:
        return default_unit
    token_set = set(tokens)
    last = tokens[-1]
    has_time_root = any(tok in _TIME_ROOT_TOKENS for tok in tokens)

    if token_set & _MS_EXACT_TOKENS:
        return "毫秒"
    if token_set & _SECOND_EXACT_TOKENS or (last == "s" and has_time_root):
        return "秒"
    if token_set & _MINUTE_EXACT_TOKENS or (last == "min" and len(tokens) >= 2 and has_time_root):
        return "分钟"
    if token_set & _HOUR_EXACT_TOKENS or (last == "h" and len(tokens) >= 2 and has_time_root):
        return "小时"
    if token_set & _DAY_EXACT_TOKENS:
        return "天"
    if token_set & _FEN_EXACT_TOKENS:
        return "分"
    if token_set & _BP_EXACT_TOKENS:
        return "万分比"
    if token_set & _PM_EXACT_TOKENS:
        return "千分比"
    if token_set & _PCT_EXACT_TOKENS:
        return "%"
    return default_unit
