"""离线评测实验室核心业务编排服务。"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import logging
import re
import time
from typing import Any
from uuid import uuid4

from engine.config import (
    DEFAULT_EVAL_EXPERIMENTS_LIMIT,
    DEFAULT_EVAL_K_LIST,
    DEFAULT_INDEX_NAMESPACE,
    EVAL_RUN_ID_PREFIX,
    EvalExperimentType,
    SANDBOX_JOB_ID_PREFIX,
    SANDBOX_NAMESPACE_PREFIX,
    SandboxJobStatus,
    SandboxJobType,
)
from apps.workbench.eval_lab.interfaces import (
    BaseDatasetRepository,
    BaseExperimentStore,
    RetrievalEvalClient,
)
from apps.workbench.eval_lab.metrics import build_retrieval_report, evaluate_single_item
from apps.workbench.eval_lab.schemas import (
    ApplyProdResponse,
    DeleteExperimentResponse,
    ExperimentListResponse,
    ExperimentSummaryItem,
    ExperimentTrendResponse,
    NamespaceInfo,
    RerankTestRequest,
    RerankTestResponse,
    RetrievalEvalReport,
    RetrievalEvalRunRequest,
    RetrievalEvalSweepRequest,
    RetrievalEvalSweepResponse,
    SandboxBuildRequest,
    SandboxJobItem,
    SandboxOverviewResponse,
    TrendPoint,
)
from engine.exceptions import EvalRunError, LLMAppError
from apps.workbench.feedback.pg_retrieval_config_store import BaseRetrievalConfigWriter
from engine.schemas import EvalDatasetItem, RetrievalConfigProxyPayload

logger = logging.getLogger(__name__)
_SLUG_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{1,40}$")
_RUN_ID_HEX_LEN = 12
_TREND_LIMIT = 100


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _validate_namespace(namespace: str) -> str:
    ns = (namespace or "").strip() or DEFAULT_INDEX_NAMESPACE
    if ns == DEFAULT_INDEX_NAMESPACE or ns.startswith(SANDBOX_NAMESPACE_PREFIX):
        return ns
    raise EvalRunError(
        f"非法命名空间: {ns!r}（仅允许 prod 或 exp_*）",
        status_code=400,
    )


def _parse_sweep_value(field_name: str, raw_val: Any, ref_cfg: RetrievalConfigProxyPayload) -> Any:
    ref_val = getattr(ref_cfg, field_name)
    if isinstance(ref_val, bool):
        if isinstance(raw_val, bool):
            return raw_val
        return str(raw_val).strip().lower() in {"1", "true", "yes", "on"}
    if isinstance(ref_val, int):
        return int(raw_val)
    if isinstance(ref_val, float):
        return float(raw_val)
    return str(raw_val)


def _build_auto_tag(cfg_override: dict[str, Any], ns: str) -> str:
    parts = [f"ns={ns}"]
    if "enable_dense" in cfg_override:
        parts.append("dense" if cfg_override["enable_dense"] else "no_dense")
    if "enable_bm25" in cfg_override:
        parts.append("bm25" if cfg_override["enable_bm25"] else "no_bm25")
    if "enable_rerank" in cfg_override:
        parts.append("rerank" if cfg_override["enable_rerank"] else "no_rerank")
    if "top_k" in cfg_override:
        parts.append(f"k={cfg_override['top_k']}")
    return " | ".join(parts)


_TREND_SKIP_FIELDS = {"updated_at", "embedding_model"}
_ALLOWED_OVERRIDE_FIELDS = frozenset(RetrievalConfigProxyPayload.model_fields) - _TREND_SKIP_FIELDS


def _sanitize_config_override(raw: dict[str, Any] | None) -> dict[str, Any]:
    """剔除 embedding_model/updated_at 等只读元信息，仅保留 /admin/eval/search 允许的覆写字段。"""
    if not raw:
        return {}
    return {k: v for k, v in raw.items() if k in _ALLOWED_OVERRIDE_FIELDS}


def _matches_controlled_baseline(
    candidate: ExperimentSummaryItem,
    baseline: ExperimentSummaryItem,
    vary_param: str,
    defaults: dict[str, Any],
) -> bool:
    if vary_param != "embedding_model":
        if candidate.index_namespace != baseline.index_namespace:
            return False
        if candidate.embedding_model != baseline.embedding_model:
            return False
    for key, default_val in defaults.items():
        if key in _TREND_SKIP_FIELDS or key == vary_param:
            continue
        c_val = candidate.retrieval_params.get(key, default_val)
        b_val = baseline.retrieval_params.get(key, default_val)
        if c_val != b_val:
            return False
    return True


def _extract_vary_value(run: ExperimentSummaryItem, vary_param: str, defaults: dict[str, Any]) -> Any:
    if not vary_param or vary_param == "__all__":
        return None
    if vary_param == "embedding_model":
        return run.embedding_model
    if vary_param == "index_namespace":
        return run.index_namespace
    return run.retrieval_params.get(vary_param, defaults.get(vary_param))


class EvalLabService:
    """纯检索调参评测、参数扫描、沙箱构建与一键应用线上服务。"""

    def __init__(
        self,
        dataset_repo: BaseDatasetRepository,
        experiment_store: BaseExperimentStore,
        retrieval_client: RetrievalEvalClient,
        config_writer: BaseRetrievalConfigWriter | None = None,
    ) -> None:
        self._dataset_repo = dataset_repo
        self._store = experiment_store
        self._client = retrieval_client
        self._config_writer = config_writer

    def _select_eval_items(
        self,
        request: RetrievalEvalRunRequest,
    ) -> tuple[list[EvalDatasetItem], int]:
        all_items = self._dataset_repo.load_all()
        selected: list[EvalDatasetItem] = []
        skipped_llm_only = 0
        for item in all_items:
            if request.only_ready and item.slot_status != "ready":
                continue
            if request.only_retrieval_eligible and not item.eval_retrieval:
                skipped_llm_only += 1
                continue
            selected.append(item)
            if request.limit is not None and len(selected) >= request.limit:
                break
        if not selected:
            raise EvalRunError("当前筛选条件下无可用评测题目", status_code=400)
        return selected, skipped_llm_only

    async def _eval_one_item(
        self,
        semaphore: asyncio.Semaphore,
        item: EvalDatasetItem,
        namespace: str,
        config_override: dict[str, Any],
        max_k: int,
        k_list: list[int],
        primary_k: int,
    ) -> tuple[dict[str, Any], float, str, int]:
        async with semaphore:
            t0 = time.perf_counter()
            resp = await self._client.search_eval(
                query=item.question,
                index_namespace=namespace,
                config_override=config_override,
                top_k=max_k,
            )
            wall_ms = (time.perf_counter() - t0) * 1000.0
            latency = float(resp.elapsed_ms) if resp.elapsed_ms > 0 else wall_ms
            row = evaluate_single_item(item, resp, k_list, primary_k, latency)
            return row, latency, resp.embedding_model, resp.revision

    async def run_retrieval_eval(
        self,
        request: RetrievalEvalRunRequest,
        eval_type: EvalExperimentType = EvalExperimentType.RETRIEVAL,
    ) -> RetrievalEvalReport:
        namespace = _validate_namespace(request.index_namespace)
        clean_override = _sanitize_config_override(request.config_override)
        items, skipped_llm_only = self._select_eval_items(request)
        default_cfg = RetrievalConfigProxyPayload()
        primary_k = int(clean_override.get("top_k", default_cfg.top_k))
        k_list = sorted(set(list(request.k_list or DEFAULT_EVAL_K_LIST) + [primary_k]))
        max_k = max(k_list)

        semaphore = asyncio.Semaphore(request.concurrency)
        tasks = [
            self._eval_one_item(
                semaphore,
                item,
                namespace,
                clean_override,
                max_k,
                k_list,
                primary_k,
            )
            for item in items
        ]
        outcomes = await asyncio.gather(*tasks)
        results = [out[0] for out in outcomes]
        latencies = [out[1] for out in outcomes]
        emb_model = outcomes[0][2] if outcomes else default_cfg.embedding_model
        revision = outcomes[0][3] if outcomes else 0

        run_id = f"{EVAL_RUN_ID_PREFIX}{uuid4().hex[:_RUN_ID_HEX_LEN]}"
        tag = request.tag.strip() or _build_auto_tag(clean_override, namespace)
        report = build_retrieval_report(
            run_id=run_id,
            eval_type=eval_type,
            tag=tag,
            experiment_group=request.experiment_group.strip(),
            index_namespace=namespace,
            embedding_model=emb_model,
            revision=revision,
            retrieval_params=dict(clean_override),
            results=results,
            k_list=k_list,
            primary_k=primary_k,
            skipped_llm_only=skipped_llm_only,
            latencies_ms=latencies,
        )
        return await self._store.save_experiment(report)

    async def run_retrieval_sweep(
        self,
        request: RetrievalEvalSweepRequest,
    ) -> RetrievalEvalSweepResponse:
        namespace = _validate_namespace(request.index_namespace)
        clean_base = _sanitize_config_override(request.base_config)
        ref_cfg = RetrievalConfigProxyPayload.model_validate(clean_base)
        if request.vary_param not in _ALLOWED_OVERRIDE_FIELDS:
            raise EvalRunError(f"不支持的控制变量参数: {request.vary_param}", status_code=400)

        group = request.experiment_group.strip() or (
            f"sweep_{request.vary_param}_{_utc_now().strftime('%m%d_%H%M%S')}"
        )
        runs: list[RetrievalEvalReport] = []
        for raw_val in request.values:
            parsed = _parse_sweep_value(request.vary_param, raw_val, ref_cfg)
            override = dict(clean_base)
            override[request.vary_param] = parsed
            run_req = RetrievalEvalRunRequest(
                index_namespace=namespace,
                config_override=override,
                k_list=request.k_list,
                tag=f"{group} | {request.vary_param}={parsed}",
                experiment_group=group,
                only_ready=request.only_ready,
                only_retrieval_eligible=request.only_retrieval_eligible,
                concurrency=request.concurrency,
                limit=request.limit,
            )
            runs.append(await self.run_retrieval_eval(run_req, eval_type=EvalExperimentType.SWEEP))
        return RetrievalEvalSweepResponse(
            experiment_group=group,
            vary_param=request.vary_param,
            runs=runs,
        )

    async def build_sandbox(self, request: SandboxBuildRequest) -> SandboxJobItem:
        slug = request.slug.strip().lower()
        if not _SLUG_PATTERN.match(slug):
            raise EvalRunError(
                "沙箱 slug 必须为 2-41 位小写字母/数字/下划线/连字符",
                status_code=400,
            )
        now = _utc_now()
        job = SandboxJobItem(
            job_id=f"{SANDBOX_JOB_ID_PREFIX}{uuid4().hex[:_RUN_ID_HEX_LEN]}",
            slug=slug,
            index_namespace=f"{SANDBOX_NAMESPACE_PREFIX}{slug}",
            embedding_model=request.embedding_model.strip(),
            chunk_params=request.chunk_params.model_dump(mode="json"),
            job_type=SandboxJobType.BUILD,
            status=SandboxJobStatus.QUEUED,
            progress={"done": 0, "total": 0, "stage": "queued", "current_doc": ""},
            error_message="",
            created_at=now,
            updated_at=now,
        )
        return await self._store.create_sandbox_job(job)

    async def list_sandboxes(self) -> SandboxOverviewResponse:
        namespaces: list[NamespaceInfo] = []
        try:
            namespaces = await self._client.get_namespaces()
        except LLMAppError as exc:
            logger.warning("获取 retrieval_mcp 命名空间列表失败: %s", exc.message)
        jobs = await self._store.list_sandbox_jobs()
        return SandboxOverviewResponse(namespaces=namespaces, jobs=jobs)

    async def drop_sandbox(self, namespace: str) -> SandboxJobItem:
        ns = namespace.strip()
        if not ns.startswith(SANDBOX_NAMESPACE_PREFIX) or len(ns) <= len(SANDBOX_NAMESPACE_PREFIX):
            raise EvalRunError(
                f"仅允许删除 exp_* 沙箱命名空间，拒绝操作: {ns!r}",
                status_code=400,
            )
        now = _utc_now()
        job = SandboxJobItem(
            job_id=f"{SANDBOX_JOB_ID_PREFIX}{uuid4().hex[:_RUN_ID_HEX_LEN]}",
            slug=ns[len(SANDBOX_NAMESPACE_PREFIX):],
            index_namespace=ns,
            embedding_model="",
            chunk_params={},
            job_type=SandboxJobType.DROP,
            status=SandboxJobStatus.QUEUED,
            progress={"done": 0, "total": 0, "stage": "queued", "current_doc": ""},
            error_message="",
            created_at=now,
            updated_at=now,
        )
        return await self._store.create_sandbox_job(job)

    async def list_experiments(
        self,
        eval_type: str = "",
        index_namespace: str = "",
        experiment_group: str = "",
        limit: int = DEFAULT_EVAL_EXPERIMENTS_LIMIT,
    ) -> ExperimentListResponse:
        runs = await self._store.list_experiments(
            eval_type=eval_type,
            index_namespace=index_namespace,
            experiment_group=experiment_group,
            limit=limit,
        )
        return ExperimentListResponse(runs=runs)

    async def get_experiment(self, run_id: str) -> RetrievalEvalReport:
        return await self._store.get_experiment(run_id)

    async def delete_experiment(self, run_id: str) -> DeleteExperimentResponse:
        await self._store.delete_experiment(run_id)
        return DeleteExperimentResponse(deleted=True, run_id=run_id)

    async def test_rerank(self, payload: RerankTestRequest) -> RerankTestResponse:
        return await self._client.test_rerank(payload.model_dump(mode="json"))

    async def get_trend(
        self,
        group: str = "",
        namespace: str = "",
        baseline_id: str = "",
        vary_param: str = "",
    ) -> ExperimentTrendResponse:
        runs = await self._store.list_experiments(
            experiment_group=group,
            index_namespace=namespace,
            limit=_TREND_LIMIT,
        )
        defaults = RetrievalConfigProxyPayload().model_dump(exclude={"updated_at"})
        baseline = next((r for r in runs if r.run_id == baseline_id), None) if baseline_id else None
        if baseline is not None and vary_param and vary_param != "__all__":
            runs = [r for r in runs if _matches_controlled_baseline(r, baseline, vary_param, defaults)]
        points = [
            TrendPoint(
                run_id=r.run_id,
                tag=r.tag,
                experiment_group=r.experiment_group,
                index_namespace=r.index_namespace,
                embedding_model=r.embedding_model,
                vary_value=_extract_vary_value(r, vary_param, defaults),
                recall=float(r.summary.get("recall", 0.0) or 0.0),
                mrr=float(r.summary.get("mrr", 0.0) or 0.0),
                hit_rate=float(r.summary.get("hit_rate", 0.0) or 0.0),
                heading_hit=float(r.summary.get("heading_hit", 0.0) or 0.0),
                heading_recall=float(r.summary.get("heading_recall", 0.0) or 0.0),
                expand_heading_recall=r.summary.get("expand_heading_recall"),
                multi_doc_all_hit=r.summary.get("multi_doc_all_hit"),
                badcase_count=int(r.badcase_count or r.summary.get("badcase_count", 0) or 0),
                avg_latency_ms=float(r.summary.get("avg_latency_ms", 0.0) or 0.0),
                p95_latency_ms=float(r.summary.get("p95_latency_ms", 0.0) or 0.0),
                retrieval_params=r.retrieval_params,
                created_at=r.created_at,
            )
            for r in reversed(runs)
        ]
        return ExperimentTrendResponse(
            group=group,
            namespace=namespace,
            baseline_id=baseline_id,
            vary_param=vary_param,
            points=points,
        )

    async def apply_run_to_prod(self, run_id: str) -> ApplyProdResponse:
        report = await self._store.get_experiment(run_id)
        if self._config_writer is None:
            raise EvalRunError("当前存储模式不支持写入线上全局检索配置", status_code=400)
        prod_cfg = await self._config_writer.get_config()
        if report.index_namespace != DEFAULT_INDEX_NAMESPACE:
            if report.embedding_model != prod_cfg.embedding_model:
                raise LLMAppError(
                    f"沙箱向量模型 ({report.embedding_model}) 与线上 ({prod_cfg.embedding_model}) 不一致，禁止直接应用参数",
                    code="embedding_model_mismatch",
                    status_code=409,
                )
        merged = prod_cfg.model_dump(exclude={"updated_at"})
        for key, value in report.retrieval_params.items():
            if key in RetrievalConfigProxyPayload.model_fields and key != "embedding_model":
                merged[key] = value
        new_cfg = RetrievalConfigProxyPayload.model_validate(merged)
        updated = await self._config_writer.update_config(new_cfg)
        reloaded = await self._client.reload_admin()
        return ApplyProdResponse(applied=True, run_id=run_id, config=updated, reloaded=reloaded)
