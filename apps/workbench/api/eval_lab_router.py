"""离线评测实验室路由（所有路由函数 <= 30 行）。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request, Response

from apps.workbench.auth import require_admin_auth
from engine.config import DEFAULT_EVAL_EXPERIMENTS_LIMIT, DEFAULT_INDEX_NAMESPACE
from apps.workbench.eval_lab.dataset_service import DatasetLabService
from apps.workbench.eval_lab.schemas import (
    ApplyProdResponse,
    DatasetDeleteResponse,
    DatasetValidateResponse,
    DeleteExperimentResponse,
    DocIndexResponse,
    EvalDatasetListResponse,
    EvalDocPreviewResponse,
    EvalSingleSearchRequest,
    ExperimentListResponse,
    ExperimentTrendResponse,
    RerankTestRequest,
    RerankTestResponse,
    RetrievalEvalReport,
    RetrievalEvalRunRequest,
    RetrievalEvalSearchResponse,
    RetrievalEvalSweepRequest,
    RetrievalEvalSweepResponse,
    SandboxBuildRequest,
    SandboxJobItem,
    SandboxOverviewResponse,
)
from apps.workbench.eval_lab.service import EvalLabService
from engine.schemas import EvalDatasetItem

router = APIRouter(
    prefix="/api/eval",
    tags=["eval-lab"],
    dependencies=[Depends(require_admin_auth)],
)


def _get_dataset_service(request: Request) -> DatasetLabService:
    return request.app.state.dataset_lab_service


def _get_eval_lab_service(request: Request) -> EvalLabService:
    return request.app.state.eval_lab_service


@router.get("/datasets", response_model=EvalDatasetListResponse)
async def list_datasets(
    request: Request,
    slot_status: str = Query(default=""),
    category: str = Query(default=""),
    search: str = Query(default=""),
    eval_retrieval: bool | None = Query(default=None),
    eval_llm: bool | None = Query(default=None),
) -> EvalDatasetListResponse:
    """列出并筛选离线评测集条目。"""
    return _get_dataset_service(request).list_items(
        slot_status=slot_status,
        category=category,
        search=search,
        eval_retrieval=eval_retrieval,
        eval_llm=eval_llm,
    )


@router.post("/datasets", response_model=EvalDatasetItem)
async def create_dataset_item(payload: EvalDatasetItem, request: Request) -> EvalDatasetItem:
    """新增评测集条目并原子持久化。"""
    return _get_dataset_service(request).create_item(payload)


@router.put("/datasets/{item_id}", response_model=EvalDatasetItem)
async def update_dataset_item(
    item_id: str,
    payload: EvalDatasetItem,
    request: Request,
) -> EvalDatasetItem:
    """更新指定评测集条目并原子持久化。"""
    return _get_dataset_service(request).update_item(item_id, payload)


@router.delete("/datasets/{item_id}", response_model=DatasetDeleteResponse)
async def delete_dataset_item(item_id: str, request: Request) -> DatasetDeleteResponse:
    """删除指定评测集条目。"""
    return _get_dataset_service(request).delete_item(item_id)


@router.post("/datasets/validate", response_model=DatasetValidateResponse)
async def validate_datasets(
    request: Request,
    index_namespace: str = Query(default=DEFAULT_INDEX_NAMESPACE),
) -> DatasetValidateResponse:
    """基于 retrieval_mcp 文档/章节索引校验全量评测集。"""
    return await _get_dataset_service(request).validate_dataset(index_namespace=index_namespace)


@router.get("/datasets/export")
async def export_datasets(request: Request) -> Response:
    """导出标准 JSONL 格式评测集。"""
    jsonl_text = _get_dataset_service(request).export_jsonl()
    return Response(
        content=jsonl_text,
        media_type="application/x-ndjson",
        headers={"Content-Disposition": 'attachment; filename="eval_dataset.jsonl"'},
    )


@router.get("/doc-index", response_model=DocIndexResponse)
async def get_eval_doc_index(
    request: Request,
    index_namespace: str = Query(default=DEFAULT_INDEX_NAMESPACE),
) -> DocIndexResponse:
    """返回所有已入库文档与章节路径索引。"""
    return await _get_dataset_service(request).get_doc_index(index_namespace=index_namespace)


@router.get("/doc-preview", response_model=EvalDocPreviewResponse)
async def get_eval_doc_preview(
    request: Request,
    doc_id: str = Query(min_length=1),
    index_namespace: str = Query(default=DEFAULT_INDEX_NAMESPACE),
) -> EvalDocPreviewResponse:
    """返回指定文档的父级章节与子切片预览树。"""
    return await _get_dataset_service(request).get_doc_preview(
        doc_id=doc_id,
        index_namespace=index_namespace,
    )


@router.post("/search", response_model=RetrievalEvalSearchResponse)
async def search_eval_preview(
    payload: EvalSingleSearchRequest,
    request: Request,
) -> RetrievalEvalSearchResponse:
    """单题试跑检索（用于评测集编辑页实时验证召回）。"""
    return await _get_dataset_service(request).search_preview(payload)


@router.post("/retrieval/run", response_model=RetrievalEvalReport)
async def run_retrieval_eval(
    payload: RetrievalEvalRunRequest,
    request: Request,
) -> RetrievalEvalReport:
    """执行一次离线纯检索评测并落库。"""
    return await _get_eval_lab_service(request).run_retrieval_eval(payload)


@router.post("/retrieval/sweep", response_model=RetrievalEvalSweepResponse)
async def run_retrieval_sweep(
    payload: RetrievalEvalSweepRequest,
    request: Request,
) -> RetrievalEvalSweepResponse:
    """执行控制变量参数扫描。"""
    return await _get_eval_lab_service(request).run_retrieval_sweep(payload)


@router.post("/sandbox/build", response_model=SandboxJobItem)
async def build_sandbox(payload: SandboxBuildRequest, request: Request) -> SandboxJobItem:
    """提交 exp_* 沙箱索引构建任务。"""
    return await _get_eval_lab_service(request).build_sandbox(payload)


@router.get("/sandbox", response_model=SandboxOverviewResponse)
async def list_sandboxes(request: Request) -> SandboxOverviewResponse:
    """查询现有索引命名空间与沙箱构建任务队列。"""
    return await _get_eval_lab_service(request).list_sandboxes()


@router.delete("/sandbox/{ns}", response_model=SandboxJobItem)
async def delete_sandbox(ns: str, request: Request) -> SandboxJobItem:
    """提交 exp_* 沙箱命名空间删除任务。"""
    return await _get_eval_lab_service(request).drop_sandbox(ns)


@router.get("/experiments", response_model=ExperimentListResponse)
async def list_experiments(
    request: Request,
    eval_type: str = Query(default=""),
    index_namespace: str = Query(default=""),
    experiment_group: str = Query(default=""),
    limit: int = Query(default=DEFAULT_EVAL_EXPERIMENTS_LIMIT, ge=1, le=200),
) -> ExperimentListResponse:
    """查询历史离线检索/扫描实验摘要。"""
    return await _get_eval_lab_service(request).list_experiments(
        eval_type=eval_type,
        index_namespace=index_namespace,
        experiment_group=experiment_group,
        limit=limit,
    )


@router.get("/experiments/trend", response_model=ExperimentTrendResponse)
async def get_experiments_trend(
    request: Request,
    group: str = Query(default=""),
    namespace: str = Query(default=""),
    baseline_id: str = Query(default=""),
    vary_param: str = Query(default=""),
) -> ExperimentTrendResponse:
    """获取实验指标趋势序列（支持按基线与控制变量过滤）。"""
    return await _get_eval_lab_service(request).get_trend(
        group=group,
        namespace=namespace,
        baseline_id=baseline_id,
        vary_param=vary_param,
    )


@router.get("/experiments/{run_id}", response_model=RetrievalEvalReport)
async def get_experiment(run_id: str, request: Request) -> RetrievalEvalReport:
    """获取单次实验完整报告（含 Badcase 下钻）。"""
    return await _get_eval_lab_service(request).get_experiment(run_id)


@router.delete("/experiments/{run_id}", response_model=DeleteExperimentResponse)
async def delete_experiment(run_id: str, request: Request) -> DeleteExperimentResponse:
    """删除指定离线评测实验记录。"""
    return await _get_eval_lab_service(request).delete_experiment(run_id)


@router.post("/rerank/test", response_model=RerankTestResponse)
async def test_rerank(payload: RerankTestRequest, request: Request) -> RerankTestResponse:
    """测试当前精排配置连通性与打分耗时。"""
    return await _get_eval_lab_service(request).test_rerank(payload)


@router.post("/runs/{run_id}/apply-prod", response_model=ApplyProdResponse)
async def apply_run_to_prod(run_id: str, request: Request) -> ApplyProdResponse:
    """将指定实验的检索参数一键应用至线上全局配置并热重载。"""
    return await _get_eval_lab_service(request).apply_run_to_prod(run_id)
