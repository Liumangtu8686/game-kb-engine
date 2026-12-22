"""Badcase 分诊回流与黄金错题本代理服务。"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import shutil
from typing import Any
from uuid import uuid4

import httpx

from engine.config import (
    ADMIN_TOKEN_HEADER,
    BadcaseStatus,
    DEFAULT_HTTP_TIMEOUT_SEC,
    LLMAppSettings,
)
from engine.eval.constants import BADCASE_EVAL_ID_PREFIX, SLOT_STATUS_READY
from engine.exceptions import BadcaseNotFoundError, FeedbackGraduationError
from apps.workbench.feedback.badcase_store import BaseBadcaseStore
from apps.workbench.feedback.pg_golden_qa_store import BaseGoldenQAWriter
from apps.workbench.feedback.pg_retrieval_config_store import BaseRetrievalConfigWriter
from engine.schemas import (
    BadcaseCreateRequest,
    BadcaseGraduateEvalRequest,
    BadcaseGraduateGoldenRequest,
    BadcaseListResponse,
    BadcaseRecord,
    BadcaseStatusUpdateRequest,
    BoundDocRef,
    EvalDatasetItem,
    GoldenQAProxyCreateRequest,
    GoldenQAProxyPatchRequest,
    RetrievalConfigProxyPayload,
)

logger = logging.getLogger(__name__)


def _utc_now() -> datetime:
    """返回当前 UTC 时间。"""
    return datetime.now(timezone.utc)


def _generate_unique_eval_id(seen_ids: set[str]) -> str:
    """生成与现有 eval_dataset.jsonl 不冲突的唯一条目 ID。"""
    index = 1
    while True:
        candidate = f"{BADCASE_EVAL_ID_PREFIX}{index:03d}"
        if candidate not in seen_ids:
            return candidate
        index += 1


def _extract_bound_docs(record: BadcaseRecord) -> list[BoundDocRef]:
    """从 Badcase 检索轨迹中提取去重后的文档哈希锚点。"""
    seen: set[str] = set()
    docs: list[BoundDocRef] = []
    for chunk in record.trace.chunks:
        if chunk.doc_id in seen:
            continue
        seen.add(chunk.doc_id)
        docs.append(BoundDocRef(doc_id=chunk.doc_id, doc_hash=chunk.doc_hash))
    return docs


class FeedbackService:
    """人工审核驱动的 Badcase 沉淀与 Golden QA 管理服务。"""

    def __init__(
        self,
        badcase_store: BaseBadcaseStore,
        http_client: httpx.AsyncClient,
        settings: LLMAppSettings,
        golden_qa_writer: BaseGoldenQAWriter | None = None,
        retrieval_config_writer: BaseRetrievalConfigWriter | None = None,
        release_id_getter: Any = None,
    ) -> None:
        self._store = badcase_store
        self._http = http_client
        self._settings = settings
        self._golden_writer = golden_qa_writer
        self._config_writer = retrieval_config_writer
        self._release_id_getter = release_id_getter
        self._eval_file_lock = asyncio.Lock()

    def _golden_scope_metadata(self) -> dict[str, str]:
        """生成黄金错题自动落盘的项目/环境/数据版本/发布版本溯源范围。"""
        ctx = self._settings.project_context
        release_id = str(self._release_id_getter() or "") if callable(self._release_id_getter) else ""
        return {
            "project_id": self._settings.project_id,
            "environment": self._settings.environment,
            "data_version": ctx.manifest.data_version if ctx else "",
            "release_id": release_id,
        }

    async def list_badcases(self, status: BadcaseStatus | None = None) -> BadcaseListResponse:
        """查询 Badcase 分诊列表。"""
        return await self._store.list_badcases(status=status)

    async def create_badcase(self, req: BadcaseCreateRequest) -> BadcaseRecord:
        """用户点踩入库：强制以 pending 状态落盘，绝不自动写入错题本。"""
        now = _utc_now()
        record = BadcaseRecord(
            badcase_id=f"bc_{uuid4().hex[:12]}",
            status=BadcaseStatus.PENDING,
            reason=req.reason,
            note=req.note.strip(),
            answer=req.answer,
            trace=req.trace,
            created_at=now,
            updated_at=now,
        )
        return await self._store.create_badcase(record)

    async def _require_badcase(self, badcase_id: str) -> BadcaseRecord:
        record = await self._store.get_badcase(badcase_id)
        if record is None:
            raise BadcaseNotFoundError(badcase_id)
        return record

    def _build_eval_item(
        self,
        record: BadcaseRecord,
        req: BadcaseGraduateEvalRequest,
        seen_ids: set[str],
    ) -> EvalDatasetItem:
        question = req.question.strip() or record.trace.original_query.strip()
        if not question:
            raise FeedbackGraduationError("question 不能为空")

        facts = [f.strip() for f in req.must_include_facts if f.strip()]
        if not facts and req.reference_answer.strip():
            facts = [req.reference_answer.strip()]
        if not facts:
            raise FeedbackGraduationError("must_include_facts 或 reference_answer 至少填写一项")

        return EvalDatasetItem(
            id=_generate_unique_eval_id(seen_ids),
            slot_status=SLOT_STATUS_READY,
            replace_guide="",
            role=req.role.strip() or "designer",
            category=req.category.strip() or "badcase_regression",
            difficulty=req.difficulty.strip() or "medium",
            question=question,
            is_unanswerable=req.is_unanswerable,
            expected_behavior=req.expected_behavior,
            expected_docs=list(req.expected_docs),
            expected_heading_paths=list(req.expected_heading_paths),
            must_include_facts=facts,
            reference_answer=req.reference_answer.strip(),
            eval_retrieval=not (req.is_unanswerable and not req.expected_docs),
            eval_llm=True,
        )

    def _append_eval_item_sync(
        self,
        record: BadcaseRecord,
        req: BadcaseGraduateEvalRequest,
    ) -> EvalDatasetItem:
        eval_path = self._settings.eval_dataset_path
        backup_path = self._settings.eval_dataset_backup_path
        existing_lines: list[str] = []
        seen_ids: set[str] = set()

        if eval_path.exists():
            raw_lines = eval_path.read_text(encoding="utf-8").splitlines()
            for raw in raw_lines:
                line = raw.strip()
                if not line:
                    continue
                existing_lines.append(line)
                parsed = json.loads(line)
                if parsed.get("id"):
                    seen_ids.add(str(parsed["id"]))
            backup_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(eval_path, backup_path)

        new_item = self._build_eval_item(record, req, seen_ids)
        new_lines = [*existing_lines, new_item.model_dump_json()]
        eval_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = eval_path.with_name(f"{eval_path.name}.{uuid4().hex[:8]}.tmp")
        tmp_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
        os.replace(tmp_path, eval_path)
        return new_item

    async def graduate_to_eval(
        self,
        badcase_id: str,
        req: BadcaseGraduateEvalRequest,
    ) -> BadcaseRecord:
        """备份并原子追加 Badcase 至 eval_dataset.jsonl，状态流转为 graduated_eval。"""
        record = await self._require_badcase(badcase_id)
        if record.status == BadcaseStatus.GRADUATED_EVAL:
            raise FeedbackGraduationError(f"Badcase {badcase_id} 已沉淀至评测集")

        async with self._eval_file_lock:
            new_item = self._append_eval_item_sync(record, req)

        updated = record.model_copy(
            update={
                "status": BadcaseStatus.GRADUATED_EVAL,
                "graduated_eval_id": new_item.id,
                "updated_at": _utc_now(),
            }
        )
        return await self._store.update_badcase(updated)

    def _admin_headers(self) -> dict[str, str]:
        token = self._settings.retrieval_mcp_admin_token.strip()
        return {ADMIN_TOKEN_HEADER: token} if token else {}

    async def _request_admin_api(
        self,
        method: str,
        path: str,
        json_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        base = self._settings.retrieval_mcp_admin_url.rstrip("/")
        url = f"{base}{path}"
        try:
            resp = await self._http.request(
                method=method,
                url=url,
                json=json_body,
                headers=self._admin_headers(),
                timeout=DEFAULT_HTTP_TIMEOUT_SEC,
            )
        except httpx.HTTPError as exc:
            logger.warning("请求 retrieval_mcp Admin API 失败 method=%s url=%s err=%s", method, url, exc)
            raise FeedbackGraduationError(f"连接检索底座管理接口失败: {exc}") from exc

        if resp.status_code >= 400:
            detail = resp.text[:300]
            raise FeedbackGraduationError(
                f"检索底座管理接口返回错误 ({resp.status_code}): {detail}"
            )
        if not resp.content:
            return {"ok": True}
        return resp.json()

    async def _notify_retrieval_reload(self) -> None:
        """PG 模式直写后，异步尽力通知只读 retrieval_mcp 刷新内存缓存（失败不阻塞写事务）。"""
        base = self._settings.retrieval_mcp_admin_url.rstrip("/")
        url = f"{base}/admin/reload"
        try:
            await self._http.post(url, headers=self._admin_headers(), timeout=5.0)
        except httpx.HTTPError as exc:
            logger.warning("通知 retrieval_mcp /admin/reload 失败（非致命，下次查询将自动感知）: %s", exc)

    async def graduate_to_golden_qa(
        self,
        badcase_id: str,
        req: BadcaseGraduateGoldenRequest,
    ) -> BadcaseRecord:
        """人工审核后写入黄金错题本，状态流转为 graduated_golden_qa。"""
        record = await self._require_badcase(badcase_id)
        if record.status == BadcaseStatus.GRADUATED_GOLDEN_QA:
            raise FeedbackGraduationError(f"Badcase {badcase_id} 已加入黄金错题本")

        question = req.question.strip() or record.trace.original_query.strip()
        if not question:
            raise FeedbackGraduationError("question 不能为空")

        bound_docs = req.bound_docs if req.bound_docs else _extract_bound_docs(record)
        scope = self._golden_scope_metadata()
        if self._golden_writer is not None:
            created = await self._golden_writer.create_record(
                question=question,
                verified_answer=req.verified_answer.strip(),
                reasoning_note=req.reasoning_note.strip(),
                bound_docs=bound_docs,
                source_badcase_id=record.badcase_id,
                **scope,
            )
            await self._notify_retrieval_reload()
        else:
            payload = {
                "question": question,
                "verified_answer": req.verified_answer.strip(),
                "reasoning_note": req.reasoning_note.strip(),
                "bound_docs": [doc.model_dump(mode="json") for doc in bound_docs],
                "source_badcase_id": record.badcase_id,
                **scope,
            }
            created = await self._request_admin_api("POST", "/admin/golden-qa", json_body=payload)
        qa_id = str(created.get("qa_id", ""))
        updated = record.model_copy(
            update={
                "status": BadcaseStatus.GRADUATED_GOLDEN_QA,
                "graduated_golden_qa_id": qa_id,
                "updated_at": _utc_now(),
            }
        )
        return await self._store.update_badcase(updated)

    async def update_status(
        self,
        badcase_id: str,
        req: BadcaseStatusUpdateRequest,
    ) -> BadcaseRecord:
        """更新 Badcase 分诊状态（如 doc_issue_logged / ignored）。"""
        record = await self._require_badcase(badcase_id)
        note = req.note.strip() if req.note.strip() else record.note
        updated = record.model_copy(
            update={"status": req.status, "note": note, "updated_at": _utc_now()}
        )
        return await self._store.update_badcase(updated)

    async def list_golden_qa(self) -> dict[str, Any]:
        """查询黄金错题本列表（PG 模式直读 PG，Local 模式代理 retrieval_mcp）。"""
        if self._golden_writer is not None:
            return await self._golden_writer.list_records()
        return await self._request_admin_api("GET", "/admin/golden-qa")

    async def create_golden_qa(self, req: GoldenQAProxyCreateRequest) -> dict[str, Any]:
        """新增黄金错题（自动附带 project_id/environment/data_version/release_id）。"""
        scope = self._golden_scope_metadata()
        if self._golden_writer is not None:
            created = await self._golden_writer.create_record(
                question=req.question,
                verified_answer=req.verified_answer,
                reasoning_note=req.reasoning_note,
                bound_docs=req.bound_docs,
                **scope,
            )
            await self._notify_retrieval_reload()
            return created
        payload = {**req.model_dump(mode="json"), **scope}
        return await self._request_admin_api(
            "POST",
            "/admin/golden-qa",
            json_body=payload,
        )

    async def patch_golden_qa(self, qa_id: str, req: GoldenQAProxyPatchRequest) -> dict[str, Any]:
        """复核更新/重新激活黄金错题（PG 模式带乐观锁校验直写）。"""
        if self._golden_writer is not None:
            updated = await self._golden_writer.patch_record(qa_id, req)
            await self._notify_retrieval_reload()
            return updated
        return await self._request_admin_api(
            "PATCH",
            f"/admin/golden-qa/{qa_id}",
            json_body=req.model_dump(mode="json", exclude_none=True),
        )

    async def delete_golden_qa(self, qa_id: str) -> dict[str, Any]:
        """删除黄金错题。"""
        if self._golden_writer is not None:
            result = await self._golden_writer.delete_record(qa_id)
            await self._notify_retrieval_reload()
            return result
        return await self._request_admin_api("DELETE", f"/admin/golden-qa/{qa_id}")

    async def get_retrieval_config(self) -> RetrievalConfigProxyPayload:
        """获取当前固定的全局检索配置。"""
        if self._config_writer is not None:
            return await self._config_writer.get_config()
        data = await self._request_admin_api("GET", "/admin/retrieval-config")
        return RetrievalConfigProxyPayload.model_validate(data)

    async def update_retrieval_config(
        self,
        payload: RetrievalConfigProxyPayload,
    ) -> RetrievalConfigProxyPayload:
        """更新全局检索配置并立即持久化固定。"""
        if self._config_writer is not None:
            updated = await self._config_writer.update_config(payload)
            await self._notify_retrieval_reload()
            return updated
        data = await self._request_admin_api(
            "PUT",
            "/admin/retrieval-config",
            json_body=payload.model_dump(mode="json", exclude={"updated_at"}),
        )
        return RetrievalConfigProxyPayload.model_validate(data)

    async def reset_retrieval_config(self) -> RetrievalConfigProxyPayload:
        """重置全局检索配置为生产级默认值。"""
        if self._config_writer is not None:
            reset = await self._config_writer.reset_config()
            await self._notify_retrieval_reload()
            return reset
        data = await self._request_admin_api("POST", "/admin/retrieval-config/reset")
        return RetrievalConfigProxyPayload.model_validate(data)
