"""文档口径与数据库实时配置冲突检测子包。"""
from __future__ import annotations

from engine.conflict_checker.checker import (
    DocDBConflict,
    detect_doc_db_conflicts,
    has_explicit_doc_db_conflict_notice,
)
from engine.conflict_checker.evidence_model import EvidenceRecord
from engine.conflict_checker.unit_normalizer import (
    NormalizedQuantity,
    are_quantities_equivalent,
    infer_column_unit,
    normalize_quantity,
)

__all__ = [
    "DocDBConflict",
    "EvidenceRecord",
    "NormalizedQuantity",
    "are_quantities_equivalent",
    "detect_doc_db_conflicts",
    "has_explicit_doc_db_conflict_notice",
    "infer_column_unit",
    "normalize_quantity",
]
