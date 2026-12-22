"""离线评测集 CRUD、原子持久化（含 .bak）与全集校验服务。"""
from __future__ import annotations

import difflib
import json
import logging
import os
from pathlib import Path
import shutil

from engine.config import DEFAULT_INDEX_NAMESPACE, ExpectedBehavior
from engine.eval.constants import SLOT_STATUS_READY
from engine.eval.dataset_loader import load_eval_dataset
from apps.workbench.eval_lab.interfaces import BaseDatasetRepository, RetrievalEvalClient
from apps.workbench.eval_lab.schemas import (
    DatasetDeleteResponse,
    DatasetValidateResponse,
    DocIndexResponse,
    EvalDatasetListResponse,
    EvalDocPreviewResponse,
    EvalSingleSearchRequest,
    RetrievalEvalSearchResponse,
)
from engine.exceptions import EvalRunError
from engine.schemas import EvalDatasetItem

logger = logging.getLogger(__name__)
SLOT_STATUS_USER_REPLACE = "user_replace"
_VALID_SLOT_STATUSES = frozenset({SLOT_STATUS_READY, SLOT_STATUS_USER_REPLACE})
_SUGGEST_CUTOFF = 0.45
_DOC_SUGGEST_CUTOFF = 0.5


class JsonlDatasetRepository(BaseDatasetRepository):
    """基于根目录 eval_dataset.jsonl 的原子读写仓库（与 E2E 评测共享同一文件）。"""

    def __init__(self, dataset_path: Path, backup_path: Path) -> None:
        self._dataset_path = dataset_path
        self._backup_path = backup_path

    def load_all(self) -> list[EvalDatasetItem]:
        if not self._dataset_path.exists():
            return []
        return load_eval_dataset(self._dataset_path)

    def save_all(self, items: list[EvalDatasetItem]) -> None:
        self._dataset_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self._dataset_path.with_suffix(".jsonl.tmp")
        lines = [
            json.dumps(item.model_dump(mode="json"), ensure_ascii=False)
            for item in items
        ]
        payload = ("\n".join(lines) + "\n") if lines else ""
        tmp_path.write_text(payload, encoding="utf-8")
        if self._dataset_path.exists():
            self._backup_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(self._dataset_path, self._backup_path)
        os.replace(tmp_path, self._dataset_path)
        logger.info("已原子保存评测集 count=%d path=%s", len(items), self._dataset_path)

    def export_jsonl(self) -> str:
        items = self.load_all()
        if not items:
            return ""
        return "\n".join(
            json.dumps(item.model_dump(mode="json"), ensure_ascii=False)
            for item in items
        ) + "\n"


def _suggest_heading_paths(
    bad_path: str,
    expected_docs: list[str],
    paths_by_doc: dict[str, list[str]],
    all_paths: list[str],
) -> list[str]:
    pool: list[str] = []
    for doc_id in expected_docs:
        pool.extend(paths_by_doc.get(doc_id, []))
    if not pool:
        pool = all_paths
    leaf = bad_path.split(">")[-1].strip()
    suffix_hits = [p for p in pool if leaf and p.split(">")[-1].strip() == leaf]
    if suffix_hits:
        return suffix_hits[:3]
    return difflib.get_close_matches(bad_path, pool, n=3, cutoff=_SUGGEST_CUTOFF)


def _validate_item_docs(
    item: EvalDatasetItem,
    valid_docs: set[str],
    covered_docs: set[str],
    errors: list[str],
) -> None:
    for doc_id in item.expected_docs:
        if doc_id in valid_docs:
            covered_docs.add(doc_id)
            continue
        close = difflib.get_close_matches(doc_id, list(valid_docs), n=2, cutoff=_DOC_SUGGEST_CUTOFF)
        hint = f"（相近文档: {close}）" if close else ""
        errors.append(f"{item.id}: expected_docs 中的文档不存在 -> {doc_id!r} {hint}".strip())


def _validate_item_paths(
    item: EvalDatasetItem,
    paths_by_doc: dict[str, list[str]],
    all_paths_set: set[str],
    all_paths_list: list[str],
    errors: list[str],
    warnings: list[str],
) -> None:
    doc_path_set = {hp for d in item.expected_docs for hp in paths_by_doc.get(d, [])}
    for hp in item.expected_heading_paths:
        if hp not in all_paths_set:
            cands = _suggest_heading_paths(hp, item.expected_docs, paths_by_doc, all_paths_list)
            hint = f" | 建议改为: {cands}" if cands else ""
            errors.append(f"{item.id}: expected_heading_paths 不存在 -> {hp!r}{hint}")
            continue
        if item.expected_docs and hp not in doc_path_set:
            warnings.append(f"{item.id}: 章节路径 {hp!r} 不属于当前 expected_docs={item.expected_docs}")


def _validate_single_item(
    item: EvalDatasetItem,
    seen_ids: set[str],
    valid_docs: set[str],
    covered_docs: set[str],
    paths_by_doc: dict[str, list[str]],
    all_paths_set: set[str],
    all_paths_list: list[str],
    errors: list[str],
    warnings: list[str],
) -> None:
    eid = item.id.strip()
    if not eid:
        errors.append("存在缺少 id 的评测条目")
    elif eid in seen_ids:
        errors.append(f"{eid}: id 重复")
    seen_ids.add(eid)

    if not item.question.strip():
        errors.append(f"{eid}: question 不能为空")
    if item.slot_status not in _VALID_SLOT_STATUSES:
        warnings.append(f"{eid}: 未知 slot_status={item.slot_status!r}")

    _validate_item_docs(item, valid_docs, covered_docs, errors)
    _validate_item_paths(item, paths_by_doc, all_paths_set, all_paths_list, errors, warnings)

    if item.expected_behavior in {ExpectedBehavior.ANSWER, ExpectedBehavior.POINT_OUT_CONFLICT}:
        if not item.expected_docs:
            warnings.append(f"{eid}: expected_behavior={item.expected_behavior.value} 但 expected_docs 为空")
    if not any(str(f).strip() for f in item.must_include_facts):
        warnings.append(f"{eid}: must_include_facts 为空")


class DatasetLabService:
    """离线评测集增删改查与全集校验服务。"""

    def __init__(self, repo: BaseDatasetRepository, client: RetrievalEvalClient) -> None:
        self._repo = repo
        self._client = client

    def list_items(
        self,
        slot_status: str = "",
        category: str = "",
        search: str = "",
        eval_retrieval: bool | None = None,
        eval_llm: bool | None = None,
    ) -> EvalDatasetListResponse:
        all_items = self._repo.load_all()
        categories = sorted({item.category for item in all_items if item.category})
        keyword = search.strip().lower()
        filtered: list[EvalDatasetItem] = []
        for item in all_items:
            if slot_status and item.slot_status != slot_status:
                continue
            if category and item.category != category:
                continue
            if eval_retrieval is not None and item.eval_retrieval != eval_retrieval:
                continue
            if eval_llm is not None and item.eval_llm != eval_llm:
                continue
            if keyword and keyword not in item.question.lower() and keyword not in item.id.lower():
                continue
            filtered.append(item)
        return EvalDatasetListResponse(items=filtered, total=len(filtered), categories=categories)

    def create_item(self, item: EvalDatasetItem) -> EvalDatasetItem:
        if not item.id.strip() or not item.question.strip():
            raise EvalRunError("id 与 question 不能为空", status_code=400)
        items = self._repo.load_all()
        if any(existing.id == item.id for existing in items):
            raise EvalRunError(f"评测条目 id 已存在: {item.id}", status_code=409)
        items.append(item)
        self._repo.save_all(items)
        return item

    def update_item(self, item_id: str, item: EvalDatasetItem) -> EvalDatasetItem:
        if item.id != item_id:
            raise EvalRunError("请求体 id 与路径参数不一致", status_code=400)
        if not item.question.strip():
            raise EvalRunError("question 不能为空", status_code=400)
        items = self._repo.load_all()
        for idx, existing in enumerate(items):
            if existing.id == item_id:
                items[idx] = item
                self._repo.save_all(items)
                return item
        raise EvalRunError(f"评测条目不存在: {item_id}", status_code=404)

    def delete_item(self, item_id: str) -> DatasetDeleteResponse:
        items = self._repo.load_all()
        remaining = [existing for existing in items if existing.id != item_id]
        if len(remaining) == len(items):
            raise EvalRunError(f"评测条目不存在: {item_id}", status_code=404)
        self._repo.save_all(remaining)
        return DatasetDeleteResponse(deleted=True, id=item_id)

    def export_jsonl(self) -> str:
        return self._repo.export_jsonl()

    async def validate_dataset(
        self,
        index_namespace: str = DEFAULT_INDEX_NAMESPACE,
    ) -> DatasetValidateResponse:
        items = self._repo.load_all()
        doc_index = await self._client.get_doc_index(index_namespace=index_namespace)
        valid_docs = set(doc_index.docs)
        paths_by_doc = doc_index.heading_paths_by_doc
        all_paths_list = [hp for paths in paths_by_doc.values() for hp in paths]
        all_paths_set = set(all_paths_list)

        errors: list[str] = []
        warnings: list[str] = []
        seen_ids: set[str] = set()
        covered_docs: set[str] = set()
        for item in items:
            _validate_single_item(
                item,
                seen_ids,
                valid_docs,
                covered_docs,
                paths_by_doc,
                all_paths_set,
                all_paths_list,
                errors,
                warnings,
            )

        ready_count = sum(1 for item in items if item.slot_status == SLOT_STATUS_READY)
        replace_count = sum(1 for item in items if item.slot_status == SLOT_STATUS_USER_REPLACE)
        uncovered = sorted(valid_docs - covered_docs)
        return DatasetValidateResponse(
            valid=len(errors) == 0,
            total=len(items),
            ready_count=ready_count,
            user_replace_count=replace_count,
            covered_docs=len(covered_docs),
            total_docs=len(valid_docs),
            uncovered_docs=uncovered,
            errors=errors,
            warnings=warnings,
        )

    async def get_doc_index(
        self,
        index_namespace: str = DEFAULT_INDEX_NAMESPACE,
    ) -> DocIndexResponse:
        return await self._client.get_doc_index(index_namespace=index_namespace)

    async def get_doc_preview(
        self,
        doc_id: str,
        index_namespace: str = DEFAULT_INDEX_NAMESPACE,
    ) -> EvalDocPreviewResponse:
        return await self._client.get_doc_preview(doc_id=doc_id, index_namespace=index_namespace)

    async def search_preview(self, payload: EvalSingleSearchRequest) -> RetrievalEvalSearchResponse:
        return await self._client.search_eval(
            query=payload.query,
            index_namespace=payload.index_namespace,
            top_k=payload.top_k,
        )
