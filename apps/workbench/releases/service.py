"""配置固化发布与一键回滚服务（draft -> releases/<id> 不可变快照 -> active_release.json）。"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import logging
import os
from pathlib import Path
import re
from uuid import uuid4

from apps.workbench.releases.schemas import (
    ActiveReleasePointer,
    ChatReleaseIdentityResponse,
    DraftConfigState,
    DraftUpdateRequest,
    IngestionTimeParams,
    QueryTimeParams,
    ReleaseListResponse,
    ReleasePublishRequest,
    ReleaseSnapshot,
    contains_secret_key,
)
from engine.config import BASE_DIR, LLMAppSettings
from engine.exceptions import LLMAppError, ReleaseValidationError
from engine.orchestration.prompt_builder import build_generation_system_prompt

logger = logging.getLogger(__name__)
_RELEASE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _atomic_write_json(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{uuid4().hex[:8]}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _compute_prompt_hash(settings: LLMAppSettings) -> str:
    """对当前组装的系统提示词模板计算确定性哈希，保证发布可追溯。"""
    prompt_text = build_generation_system_prompt(settings.project_context)
    return hashlib.sha256(prompt_text.encode("utf-8")).hexdigest()[:16]


class ReleaseManagerService:
    """管理 var/<project_id>/draft、releases 与 active_release.json 生命周期。"""

    def __init__(self, settings: LLMAppSettings) -> None:
        self._settings = settings
        ctx = settings.project_context
        if ctx is not None:
            self._draft_dir = ctx.runtime_paths.draft_dir
            self._releases_dir = ctx.runtime_paths.releases_dir
            self._active_release_path = ctx.runtime_paths.active_release_path
        else:
            fallback_root = settings.badcases_path.parent
            self._draft_dir = fallback_root / "draft"
            self._releases_dir = fallback_root / "releases"
            self._active_release_path = fallback_root / "active_release.json"
        self._draft_path = self._draft_dir / "draft_config.json"

    def _project_id(self) -> str:
        return self._settings.project_id or "default"

    def _default_query_params(self) -> QueryTimeParams:
        ctx = self._settings.project_context
        if ctx is None:
            return QueryTimeParams(
                refusal_top1_threshold=self._settings.refusal_top1_threshold,
                rerank_min_score=self._settings.rerank_min_score,
                golden_qa_direct_return_enabled=self._settings.golden_qa_direct_return_enabled,
                golden_qa_direct_return_threshold=self._settings.golden_qa_direct_return_threshold,
            )
        ret = ctx.retrieval
        return QueryTimeParams(
            top_k=ret.top_k,
            min_score=ret.rerank_min_score,
            refusal_top1_threshold=ret.refusal_top1_threshold,
            rerank_min_score=ret.rerank_min_score,
            rerank_mode=ret.rerank_mode,
            rerank_model=ret.rerank_model,
            golden_qa_direct_return_enabled=self._settings.golden_qa_direct_return_enabled,
            golden_qa_direct_return_threshold=ret.golden_qa_direct_return_threshold,
        )

    def _default_ingestion_params(self) -> IngestionTimeParams:
        ctx = self._settings.project_context
        if ctx is None:
            return IngestionTimeParams(prod_namespace=self._settings.default_index_namespace)
        return IngestionTimeParams(
            embedding_model=ctx.retrieval.embedding_model,
            embedding_dim=ctx.retrieval.embedding_dim,
            prod_namespace=ctx.retrieval.prod_namespace,
        )

    def get_active_pointer(self) -> ActiveReleasePointer | None:
        """只读获取 active_release.json 指针。"""
        if not self._active_release_path.exists():
            return None
        return ActiveReleasePointer.model_validate_json(
            self._active_release_path.read_text(encoding="utf-8")
        )

    def _get_active_snapshot(self) -> ReleaseSnapshot | None:
        pointer = self.get_active_pointer()
        if pointer is None:
            return None
        snap_path = self._releases_dir / pointer.active_release_id / "release.json"
        if not snap_path.exists():
            return None
        return ReleaseSnapshot.model_validate_json(snap_path.read_text(encoding="utf-8"))

    def _needs_reindex(self, candidate_ing: IngestionTimeParams) -> bool:
        active = self._get_active_snapshot()
        if active is None:
            return False
        return candidate_ing.model_dump() != active.ingestion_params.model_dump()

    def get_draft(self) -> DraftConfigState:
        """读取当前草稿配置（首次自动按 Pack 默认值初始化）。"""
        if self._draft_path.exists():
            state = DraftConfigState.model_validate_json(self._draft_path.read_text(encoding="utf-8"))
            return state.model_copy(update={"requires_reindex": self._needs_reindex(state.ingestion_params)})
        ing = self._default_ingestion_params()
        return DraftConfigState(
            project_id=self._project_id(),
            query_params=self._default_query_params(),
            ingestion_params=ing,
            kb_revision=0,
            requires_reindex=self._needs_reindex(ing),
            updated_at=_utc_now(),
        )

    def save_draft(self, req: DraftUpdateRequest, actor: str = "") -> DraftConfigState:
        """更新并持久化 var/<project_id>/draft/draft_config.json。"""
        current = self.get_draft()
        next_query = req.query_params or current.query_params
        next_ing = req.ingestion_params or current.ingestion_params
        next_state = DraftConfigState(
            project_id=self._project_id(),
            query_params=next_query,
            ingestion_params=next_ing,
            kb_revision=req.kb_revision if req.kb_revision is not None else current.kb_revision,
            baseline_eval_run_id=(
                req.baseline_eval_run_id if req.baseline_eval_run_id is not None else current.baseline_eval_run_id
            ),
            candidate_eval_run_id=(
                req.candidate_eval_run_id if req.candidate_eval_run_id is not None else current.candidate_eval_run_id
            ),
            eval_comparison=req.eval_comparison if req.eval_comparison is not None else current.eval_comparison,
            notes=req.notes if req.notes is not None else current.notes,
            requires_reindex=self._needs_reindex(next_ing),
            updated_by=actor,
            updated_at=_utc_now(),
        )
        _atomic_write_json(self._draft_path, next_state.model_dump_json(indent=2))
        return next_state

    def _validate_release_id(self, raw_id: str) -> str:
        clean = raw_id.strip() or f"rel_{_utc_now().strftime('%Y%m%d_%H%M%S')}_{uuid4().hex[:6]}"
        if not _RELEASE_ID_RE.match(clean):
            raise ReleaseValidationError(f"非法 release_id: {clean}", status_code=400)
        return clean

    def publish_release(self, req: ReleasePublishRequest, actor: str = "") -> ReleaseSnapshot:
        """将当前草稿固化为不可变快照；若入库期参数变更则强制校验 kb_revision 已递增。"""
        draft = self.get_draft()
        active_snap = self._get_active_snapshot()
        if req.kb_revision is not None:
            kb_rev = req.kb_revision
        elif active_snap is not None:
            kb_rev = max(draft.kb_revision, active_snap.kb_revision)
        else:
            kb_rev = draft.kb_revision
        if active_snap is not None and draft.ingestion_params.model_dump() != active_snap.ingestion_params.model_dump():
            if kb_rev <= active_snap.kb_revision:
                raise ReleaseValidationError(
                    f"入库期参数已变更（embedding/namespace/切块），需先完成索引重建并提升 "
                    f"kb_revision（当前={kb_rev}，线上={active_snap.kb_revision}）后再发布",
                    code="reindex_required",
                    status_code=409,
                )

        release_id = self._validate_release_id(req.release_id)
        snap_path = self._releases_dir / release_id / "release.json"
        if snap_path.exists():
            raise ReleaseValidationError(f"发布快照已存在且不可覆写: {release_id}", status_code=409)

        ctx = self._settings.project_context
        merged_cmp = req.eval_comparison or draft.eval_comparison
        if contains_secret_key(merged_cmp):
            raise ReleaseValidationError("发布快照严禁包含密钥字段", status_code=400)

        snapshot = ReleaseSnapshot(
            release_id=release_id,
            project_id=self._project_id(),
            pack_version=self._settings.pack_version,
            pack_hash=self._settings.pack_hash,
            prompt_hash=_compute_prompt_hash(self._settings),
            schema_fingerprint=ctx.schema_fingerprint if ctx else "",
            kb_revision=kb_rev,
            environment=self._settings.environment,
            data_version=ctx.manifest.data_version if ctx else "",
            query_params=draft.query_params,
            ingestion_params=draft.ingestion_params,
            baseline_eval_run_id=draft.baseline_eval_run_id,
            candidate_eval_run_id=draft.candidate_eval_run_id,
            eval_comparison=merged_cmp,
            notes=req.notes.strip() or draft.notes,
            created_by=actor,
            created_at=_utc_now(),
        )
        _atomic_write_json(snap_path, snapshot.model_dump_json(indent=2))
        logger.info(
            "release_published project_id=%s release_id=%s kb_revision=%d actor=%s",
            snapshot.project_id,
            snapshot.release_id,
            snapshot.kb_revision,
            actor or "-",
        )
        if req.activate:
            self.activate_release(release_id, actor=actor)
        return snapshot

    def activate_release(self, release_id: str, actor: str = "") -> ActiveReleasePointer:
        """原子切换 active_release.json 指向目标不可变快照（支持一键回滚）。"""
        snapshot = self.get_release(release_id)
        if snapshot.project_id != self._project_id():
            raise ReleaseValidationError(
                f"发布快照 project_id 不匹配（快照={snapshot.project_id}，当前={self._project_id()}）",
                status_code=409,
            )
        prev = self.get_active_pointer()
        pointer = ActiveReleasePointer(
            project_id=snapshot.project_id,
            active_release_id=snapshot.release_id,
            pack_version=snapshot.pack_version,
            pack_hash=snapshot.pack_hash,
            prompt_hash=snapshot.prompt_hash,
            schema_fingerprint=snapshot.schema_fingerprint,
            kb_revision=snapshot.kb_revision,
            environment=snapshot.environment,
            data_version=snapshot.data_version,
            activated_at=_utc_now(),
            activated_by=actor,
            previous_release_id=prev.active_release_id if prev else "",
        )
        _atomic_write_json(self._active_release_path, pointer.model_dump_json(indent=2))
        logger.info(
            "release_activated project_id=%s active=%s previous=%s actor=%s",
            pointer.project_id,
            pointer.active_release_id,
            pointer.previous_release_id or "-",
            actor or "-",
        )
        return pointer

    def get_release(self, release_id: str) -> ReleaseSnapshot:
        """按 release_id 读取不可变发布快照。"""
        clean = self._validate_release_id(release_id)
        snap_path = self._releases_dir / clean / "release.json"
        if not snap_path.exists():
            raise LLMAppError(f"发布快照不存在: {clean}", code="release_not_found", status_code=404)
        return ReleaseSnapshot.model_validate_json(snap_path.read_text(encoding="utf-8"))

    def list_releases(self) -> ReleaseListResponse:
        """按创建时间倒序列出当前项目所有发布快照。"""
        items: list[ReleaseSnapshot] = []
        if self._releases_dir.exists():
            for snap_file in self._releases_dir.glob("*/release.json"):
                items.append(ReleaseSnapshot.model_validate_json(snap_file.read_text(encoding="utf-8")))
        items.sort(key=lambda item: item.created_at, reverse=True)
        pointer = self.get_active_pointer()
        return ReleaseListResponse(
            project_id=self._project_id(),
            active_release_id=pointer.active_release_id if pointer else "",
            items=items,
        )

    def get_chat_identity(self) -> ChatReleaseIdentityResponse:
        """返回普通问答端可见的只读项目身份与当前生效发布指针。"""
        ctx = self._settings.project_context
        return ChatReleaseIdentityResponse(
            project_id=self._project_id(),
            display_name=ctx.manifest.display_name if ctx else "default",
            pack_version=self._settings.pack_version,
            pack_hash=self._settings.pack_hash,
            environment=self._settings.environment,
            data_version=ctx.manifest.data_version if ctx else "",
            db_enabled=ctx.db_enabled if ctx else False,
            active_release=self.get_active_pointer(),
        )
