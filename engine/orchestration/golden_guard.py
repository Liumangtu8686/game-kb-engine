"""Golden QA 作用域守卫：防止跨项目、跨版本、跨环境或 DB 降级/实时查库场景被高分直返短路覆盖。"""
from __future__ import annotations

import re

from engine.config import QueryIntent
from engine.orchestration.trace_utils import is_active_golden_hit
from engine.pack_loader import ProjectContext
from engine.schemas import ChatTrace, GoldenQAHitRef

_VERSION_TAG_RE = re.compile(r"\bV\d+\.\d+(?:\.\d+)?\b", re.IGNORECASE)


def _extract_versions(text: str) -> set[str]:
    return {m.group(0).upper() for m in _VERSION_TAG_RE.finditer(text or "")}


def is_golden_hit_in_scope(
    hit: GoldenQAHitRef,
    question: str,
    project_context: ProjectContext | None = None,
) -> bool:
    """校验单条 Golden QA 是否匹配当前项目、环境、生效数据版本与提问版本口径。"""
    if project_context is not None:
        if hit.project_id and hit.project_id.strip() != project_context.project_id:
            return False
        if (
            hit.environment
            and project_context.manifest.environment
            and hit.environment.strip().lower() != project_context.manifest.environment.strip().lower()
        ):
            return False
        if (
            hit.data_version
            and project_context.manifest.data_version
            and hit.data_version.strip().upper() != project_context.manifest.data_version.strip().upper()
        ):
            return False

    hit_versions = _extract_versions(f"{hit.question} {hit.verified_answer} {hit.reasoning_note}")
    q_versions = _extract_versions(question)
    if q_versions and hit_versions and not (q_versions & hit_versions):
        return False
    if (
        not q_versions
        and hit_versions
        and project_context is not None
        and project_context.manifest.data_version
    ):
        live_ver = project_context.manifest.data_version.strip().upper()
        if live_ver and live_ver not in hit_versions:
            return False
    return True


def select_scoped_direct_golden_hit(
    trace: ChatTrace,
    direct_enabled: bool,
    direct_threshold: float,
    project_context: ProjectContext | None = None,
) -> tuple[int, GoldenQAHitRef] | None:
    """在作用域、版本与 DB 权威性全部满足时，才允许 Golden QA 跳过 LLM 直接返回。"""
    if not direct_enabled or not trace.golden_hits:
        return None
    # 存在 DB 证据、意图需实时核库、或 DB 刚触发降级时，严禁无视线上配置直接短路
    if trace.db_evidence or trace.db_degraded_reason:
        return None
    if trace.intent in (QueryIntent.DB_ONLY, QueryIntent.HYBRID):
        return None

    require_scope = (
        project_context.evidence_policy.golden_qa_require_scope_match
        if project_context is not None
        else True
    )
    query_text = trace.standalone_query or trace.original_query

    candidates: list[tuple[int, GoldenQAHitRef]] = []
    for idx, hit in enumerate(trace.golden_hits, start=1):
        if not is_active_golden_hit(hit):
            continue
        if hit.similarity < direct_threshold:
            continue
        if require_scope and not is_golden_hit_in_scope(hit, query_text, project_context):
            continue
        candidates.append((idx, hit))

    if not candidates:
        return None
    return max(candidates, key=lambda pair: pair[1].similarity)
