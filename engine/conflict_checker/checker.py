"""文档口径 vs 数据库实时配置的确定性数值/开关冲突核对器（支持量纲换算、多行实体对齐与版本识别）。"""
from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any

from engine.config import DB_DOC_CONFLICT_MARKER
from engine.conflict_checker.evidence_model import EvidenceRecord
from engine.conflict_checker.unit_normalizer import (
    are_quantities_equivalent,
    infer_column_unit,
    normalize_quantity,
)
from engine.pack_loader import ProjectContext
from engine.schemas import DBEvidenceItem, RetrievedChunkRef

_CLAUSE_SPLIT_RE = re.compile(r"[，,、。！？；;\n]+")
_VERSION_TAG_RE = re.compile(r"\bV\d+\.\d+(?:\.\d+)?\b", re.IGNORECASE)
_SWITCH_TRUE_WORDS = ("开启", "打开", "启用", "生效", "开放", "默认开启", "true", "on")
_SWITCH_FALSE_WORDS = ("关闭", "禁用", "停用", "未开启", "未开放", "默认关闭", "false", "off")
_BASE_UNIT_TOKENS = (
    "万分比", "千分比", "人民币分", "毫秒", "小时", "分钟",
    "%", "％", "‰", "时", "分", "秒", "天", "次", "个", "元", "钻", "钻石", "金币", "点", "级", "倍",
)
_ENTITY_KEY_COLS = ("cfg_k", "offer_k", "bundle_k", "item_k", "site_k", "hero_k", "id", "pack_id", "item_id", "config_id")
_ENTITY_NAME_COLS = ("name", "title", "label", "pack_name", "item_name", "offer_name", "site_name", "hero_name")


@dataclass(frozen=True)
class _ParamDimension:
    label: str
    db_col_tokens: tuple[str, ...]
    doc_keywords: tuple[str, ...]
    is_switch: bool = False
    default_unit: str = ""
    preferred_canonical: str = ""


@dataclass(frozen=True)
class DocDBConflict:
    """检测到的单条文档口径与线上数据库配置冲突。"""

    label: str
    doc_display: str
    db_display: str
    chunk_index: int
    db_index: int
    entity_key: str = ""
    doc_version: str = ""

    def format_notice(self) -> str:
        entity_part = f"（实体 {self.entity_key}）" if self.entity_key else ""
        return (
            f"{DB_DOC_CONFLICT_MARKER}：{self.label}{entity_part}文档写为 {self.doc_display} [{self.chunk_index}]，"
            f"当前数据库配置为 {self.db_display} [DB{self.db_index}]，以下以线上数据库为准。"
        )


_PARAM_DIMENSIONS: tuple[_ParamDimension, ...] = (
    _ParamDimension(
        label="限购次数",
        db_col_tokens=("buy_limit", "purchase_limit", "limit_count", "max_buy", "daily_limit", "lim_n", "quota", "限购"),
        doc_keywords=("限购", "最多购买", "购买上限", "限买", "配额"),
        default_unit="次",
    ),
    _ParamDimension(
        label="刷新间隔",
        db_col_tokens=("refresh_hours", "refresh_interval", "refresh_sec", "reset_hours", "rf_s", "rf_sec", "rotate_s", "刷新间隔", "刷新周期"),
        doc_keywords=("刷新间隔", "刷新周期", "刷新时间", "轮换间隔", "轮换周期", "刷新"),
        preferred_canonical="second",
    ),
    _ParamDimension(
        label="冷却时间",
        db_col_tokens=("cooldown", "cd_sec", "cd_time", "cool_down", "cd_s", "cd_min", "冷却"),
        doc_keywords=("冷却时间", "冷却", "cd"),
        preferred_canonical="second",
    ),
    _ParamDimension(
        label="价格",
        db_col_tokens=("price", "cost_num", "rmb", "fen_n", "price_fen", "cost_fen", "售价", "价格"),
        doc_keywords=("售价", "价格", "定价"),
        preferred_canonical="yuan",
    ),
    _ParamDimension(
        label="开关状态",
        db_col_tokens=("is_open", "is_enabled", "enabled", "switch", "open_flag", "on_b", "open_b", "enable_b", "开关"),
        doc_keywords=("开关", "默认开启", "默认关闭", "启用状态", "开放状态", "状态"),
        is_switch=True,
    ),
    _ParamDimension(
        label="数量上限",
        db_col_tokens=("max_count", "max_stack", "max_num", "cap", "cap_n", "上限"),
        doc_keywords=("上限", "最多累计", "最大数量", "容量上限"),
    ),
    _ParamDimension(
        label="概率/倍率",
        db_col_tokens=("prob", "drop_rate", "rate", "chance", "crit_bp", "gain_pm", "prob_bp", "rate_bp", "rate_pm", "概率"),
        doc_keywords=("概率", "掉率", "几率", "暴击率", "暴击", "倍率", "加成", "增益"),
        default_unit="%",
        preferred_canonical="ratio",
    ),
)


def _build_number_unit_re(project_context: ProjectContext | None) -> re.Pattern[str]:
    units: list[str] = list(_BASE_UNIT_TOKENS)
    if project_context is not None:
        units.extend(project_context.project.currencies)
        units.extend(project_context.evidence_policy.currency_symbols)
        units.extend(spec.symbol for spec in project_context.evidence_policy.unit_scales.values())
    dedup = sorted({u.strip() for u in units if u and u.strip()}, key=len, reverse=True)
    escaped = "|".join(re.escape(u) for u in dedup)
    return re.compile(rf"(?<![A-Za-z0-9_.])(\d+(?:,\d{{3}})*(?:\.\d+)?)\s*({escaped})?")


def _normalize_number(value: Any) -> str | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        fval = float(value)
        return str(int(fval)) if fval.is_integer() else f"{fval:g}"
    text = str(value or "").strip().replace(",", "")
    if not re.fullmatch(r"\d+(?:\.\d+)?", text):
        return None
    fval = float(text)
    return str(int(fval)) if fval.is_integer() else f"{fval:g}"


def _normalize_switch(value: Any) -> str | None:
    if isinstance(value, bool):
        return "开启" if value else "关闭"
    if isinstance(value, (int, float)) and value in (0, 1):
        return "开启" if int(value) == 1 else "关闭"
    low = str(value or "").strip().lower()
    if low in ("1", "true", "on", "open", "enabled", "开启", "启用"):
        return "开启"
    if low in ("0", "false", "off", "closed", "disabled", "关闭", "禁用"):
        return "关闭"
    return None


def _col_unit_hint(col_name: str, default_unit: str, col_comment: str = "", col_unit: str = "") -> str:
    """向后兼容的列单位推断包装（委托至 unit_normalizer.infer_column_unit）。"""
    return infer_column_unit(col_name, col_comment=col_comment, col_unit=col_unit, default_unit=default_unit)


def _same_numeric_with_unit(
    doc_num: str,
    doc_unit: str,
    db_num: str,
    db_unit: str,
    project_context: ProjectContext | None = None,
    preferred_canonical: str = "",
) -> bool:
    """比较文档与数据库数值是否语义等价（严格校验单位，支持换算）。"""
    tolerance = project_context.evidence_policy.conflict_tolerance if project_context else 1e-6
    return are_quantities_equivalent(
        doc_num,
        doc_unit,
        db_num,
        db_unit,
        tolerance=tolerance,
        project_context=project_context,
        preferred_canonical=preferred_canonical,
    )


def _lookup_manifest_column_meta(
    table_name: str,
    col_name: str,
    project_context: ProjectContext | None,
) -> tuple[str, str]:
    if project_context is None or not table_name:
        return "", ""
    t_low = table_name.lower()
    c_low = col_name.lower()
    for table in project_context.table_manifest.tables:
        if table.name.lower() != t_low:
            continue
        for col in table.columns:
            if col.name.lower() == c_low:
                return col.comment, col.unit
    return "", ""


def _extract_row_entity(row: dict[str, Any], project_context: ProjectContext | None) -> tuple[str, tuple[str, ...]]:
    pk_cols = list(project_context.routing.pk_columns) if project_context else []
    key_candidates = (*pk_cols, *_ENTITY_KEY_COLS)
    entity_key = ""
    aliases: list[str] = []
    lowered_row = {str(k).lower(): v for k, v in row.items()}
    for col in key_candidates:
        val = lowered_row.get(col.lower())
        if val is not None and str(val).strip():
            text = str(val).strip()
            if not entity_key:
                entity_key = text
            if text not in aliases:
                aliases.append(text)
    for col in _ENTITY_NAME_COLS:
        val = lowered_row.get(col)
        if val is not None and str(val).strip():
            text = str(val).strip()
            if text not in aliases:
                aliases.append(text)
    return entity_key, tuple(aliases)


def _match_column_to_dim(col_low: str, tokens: tuple[str, ...]) -> bool:
    parts = set(re.split(r"[^a-z0-9]+", col_low))
    for tok in tokens:
        t_low = tok.lower()
        if t_low == col_low or t_low in parts:
            return True
        if len(t_low) >= 4 and t_low in col_low:
            return True
    return False


def _build_db_cell_record(
    dim: _ParamDimension,
    item: DBEvidenceItem,
    col_str: str,
    val: Any,
    entity_key: str,
    entity_aliases: tuple[str, ...],
    project_context: ProjectContext | None,
) -> EvidenceRecord | None:
    data_ver = project_context.manifest.data_version if project_context else ""
    env = project_context.manifest.environment if project_context else ""
    if dim.is_switch:
        state = _normalize_switch(val)
        if not state:
            return None
        return EvidenceRecord(
            source_type="db",
            source_ref=f"[DB{item.index}]",
            source_index=item.index,
            entity_key=entity_key,
            entity_aliases=entity_aliases,
            table_or_doc=item.table_name,
            attribute=dim.label,
            column_name=col_str,
            raw_value=state,
            display_text=f"{state}({col_str}={val})",
            canonical_value=state,
            version=data_ver,
            environment=env,
        )
    norm = _normalize_number(val)
    if norm is None:
        return None
    col_comment, col_unit = _lookup_manifest_column_meta(item.table_name, col_str, project_context)
    unit = _col_unit_hint(col_str, dim.default_unit, col_comment=col_comment, col_unit=col_unit)
    qty = normalize_quantity(
        float(norm), unit, project_context=project_context, preferred_canonical=dim.preferred_canonical
    )
    return EvidenceRecord(
        source_type="db",
        source_ref=f"[DB{item.index}]",
        source_index=item.index,
        entity_key=entity_key,
        entity_aliases=entity_aliases,
        table_or_doc=item.table_name,
        attribute=dim.label,
        column_name=col_str,
        raw_value=norm,
        raw_unit=unit,
        display_text=f"{norm}{unit}",
        canonical_value=qty.canonical_value,
        canonical_unit=qty.canonical_unit,
        version=data_ver,
        environment=env,
    )


def _extract_db_records(
    dim: _ParamDimension,
    db_evidence: list[DBEvidenceItem],
    project_context: ProjectContext | None = None,
) -> list[EvidenceRecord]:
    records: list[EvidenceRecord] = []
    for item in db_evidence:
        for row in item.rows:
            if not isinstance(row, dict):
                continue
            entity_key, entity_aliases = _extract_row_entity(row, project_context)
            for col, val in row.items():
                col_str = str(col)
                if not _match_column_to_dim(col_str.lower(), dim.db_col_tokens):
                    continue
                rec = _build_db_cell_record(dim, item, col_str, val, entity_key, entity_aliases, project_context)
                if rec is not None:
                    records.append(rec)
    return records


def _extract_version_tag(text: str) -> str:
    match = _VERSION_TAG_RE.search(text or "")
    return match.group(0).upper() if match else ""


def _extract_clause_record(
    dim: _ParamDimension,
    chunk: RetrievedChunkRef,
    clause: str,
    clause_ver: str,
    num_re: re.Pattern[str],
) -> EvidenceRecord | None:
    low = clause.lower()
    if dim.is_switch:
        state = "关闭" if any(w in low for w in _SWITCH_FALSE_WORDS) else ("开启" if any(w in low for w in _SWITCH_TRUE_WORDS) else "")
        if not state:
            return None
        return EvidenceRecord(
            source_type="doc",
            source_ref=f"[{chunk.index}]",
            source_index=chunk.index,
            table_or_doc=chunk.doc_id,
            attribute=dim.label,
            raw_value=state,
            display_text=state,
            canonical_value=state,
            version=clause_ver,
            entity_aliases=(clause.strip(), chunk.heading_path.strip()),
        )
    for kw in dim.doc_keywords:
        pos = low.find(kw)
        if pos < 0:
            continue
        after_window = clause[pos + len(kw) : pos + len(kw) + 24]
        before_window = clause[max(0, pos - 10) : pos]
        match = num_re.search(after_window) or num_re.search(before_window)
        if not match:
            continue
        norm = _normalize_number(match.group(1))
        unit = (match.group(2) or "").replace("％", "%")
        if norm is not None:
            return EvidenceRecord(
                source_type="doc",
                source_ref=f"[{chunk.index}]",
                source_index=chunk.index,
                table_or_doc=chunk.doc_id,
                attribute=dim.label,
                raw_value=norm,
                raw_unit=unit,
                display_text=f"{norm}{unit or dim.default_unit}",
                version=clause_ver,
                entity_aliases=(clause.strip(), chunk.heading_path.strip()),
            )
    return None


def _extract_doc_records(
    dim: _ParamDimension,
    chunks: list[RetrievedChunkRef],
    project_context: ProjectContext | None = None,
) -> list[EvidenceRecord]:
    num_re = _build_number_unit_re(project_context)
    records: list[EvidenceRecord] = []
    for chunk in chunks:
        chunk_ver = _extract_version_tag(f"{chunk.doc_id} {chunk.heading_path}")
        for clause in _CLAUSE_SPLIT_RE.split(chunk.expanded_text or ""):
            if not any(kw in clause.lower() for kw in dim.doc_keywords):
                continue
            rec = _extract_clause_record(dim, chunk, clause, _extract_version_tag(clause) or chunk_ver, num_re)
            if rec is not None:
                records.append(rec)
    return records


def _select_aligned_db_records(doc_rec: EvidenceRecord, db_recs: list[EvidenceRecord]) -> list[EvidenceRecord]:
    """多行场景按实体主键或名称对齐目标 DB 行，避免盲取 db_vals[0] 误报。"""
    if len(db_recs) <= 1:
        return db_recs
    doc_context = " ".join(doc_rec.entity_aliases).lower()
    aligned: list[EvidenceRecord] = []
    for db_rec in db_recs:
        if any(alias and len(alias) >= 2 and alias.lower() in doc_context for alias in db_rec.entity_aliases):
            aligned.append(db_rec)
    return aligned or db_recs


def _is_historical_doc_record(doc_rec: EvidenceRecord, project_context: ProjectContext | None) -> bool:
    """若文档显式标注为历史版本（如 V1.0/V1.1）且与当前生效数据版本（V1.2）不同，则不误判为现行口径冲突。"""
    if project_context is None or not project_context.manifest.data_version:
        return False
    live_ver = project_context.manifest.data_version.strip().upper()
    if not doc_rec.version:
        return False
    return doc_rec.version.upper() != live_ver


def _records_match(
    dim: _ParamDimension,
    doc_rec: EvidenceRecord,
    db_rec: EvidenceRecord,
    project_context: ProjectContext | None,
) -> bool:
    if dim.is_switch:
        return str(doc_rec.raw_value) == str(db_rec.raw_value)
    return _same_numeric_with_unit(
        str(doc_rec.raw_value),
        doc_rec.raw_unit,
        str(db_rec.raw_value),
        db_rec.raw_unit,
        project_context=project_context,
        preferred_canonical=dim.preferred_canonical,
    )


def detect_doc_db_conflicts(
    chunks: list[RetrievedChunkRef],
    db_evidence: list[DBEvidenceItem],
    project_context: ProjectContext | None = None,
) -> list[DocDBConflict]:
    """比对文档片段与数据库实时行记录，返回存在实质冲突的字段列表。"""
    if not chunks or not db_evidence:
        return []
    conflicts: list[DocDBConflict] = []
    seen_keys: set[tuple[str, str]] = set()

    for dim in _PARAM_DIMENSIONS:
        db_recs = _extract_db_records(dim, db_evidence, project_context=project_context)
        if not db_recs:
            continue
        doc_recs = _extract_doc_records(dim, chunks, project_context=project_context)
        active_doc_recs = [r for r in doc_recs if not _is_historical_doc_record(r, project_context)]
        if not active_doc_recs:
            continue

        for doc_rec in active_doc_recs:
            candidates = _select_aligned_db_records(doc_rec, db_recs)
            if any(_records_match(dim, doc_rec, db_rec, project_context) for db_rec in candidates):
                continue
            target_db = candidates[0]
            dedup_key = (dim.label, target_db.entity_key)
            if dedup_key in seen_keys:
                continue
            seen_keys.add(dedup_key)
            conflicts.append(
                DocDBConflict(
                    label=dim.label,
                    doc_display=doc_rec.display_text,
                    db_display=target_db.display_text,
                    chunk_index=doc_rec.source_index,
                    db_index=target_db.source_index,
                    entity_key=target_db.entity_key,
                    doc_version=doc_rec.version,
                )
            )
    return conflicts


def has_explicit_doc_db_conflict_notice(answer: str) -> bool:
    """判断回答正文中是否已显式标出文档与线上数据库的配置差异及以数据库为准的结论。"""
    text = answer or ""
    if DB_DOC_CONFLICT_MARKER in text:
        return True
    has_diff = ("不一致" in text) or ("冲突" in text)
    has_db_truth = ("以线上数据库为准" in text) or ("以数据库为准" in text)
    return has_diff and has_db_truth
