"""端到端评测路由（所有路由仅做入参校验与 Service 调用，<= 30 行）。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request

from apps.workbench.auth import require_admin_auth
from engine.eval.runner import EvalRunner
from engine.schemas import EvalDeltaMetrics, EvalReport, EvalRunRequest

router = APIRouter(
    prefix="/api/eval",
    tags=["eval"],
    dependencies=[Depends(require_admin_auth)],
)


def _get_runner(request: Request) -> EvalRunner:
    return request.app.state.eval_runner


@router.get("/runs", response_model=list[EvalReport])
async def list_eval_runs(request: Request) -> list[EvalReport]:
    """列出全部历史与运行中评测报告。"""
    return _get_runner(request).list_runs()


@router.get("/runs/{run_id}", response_model=EvalReport)
async def get_eval_run(run_id: str, request: Request) -> EvalReport:
    """获取单次评测任务进度与完整明细。"""
    return _get_runner(request).get_run(run_id)


@router.post("/runs", response_model=EvalReport)
async def start_eval_run(payload: EvalRunRequest, request: Request) -> EvalReport:
    """异步启动全量或抽测端到端评测任务。"""
    return _get_runner(request).start_run(payload)


@router.get("/compare", response_model=EvalDeltaMetrics)
async def compare_eval_runs(
    request: Request,
    baseline_run_id: str = Query(..., min_length=1),
    target_run_id: str = Query(..., min_length=1),
) -> EvalDeltaMetrics:
    """对比两次评测报告的 KPI 变化量。"""
    return _get_runner(request).compare_runs(baseline_run_id, target_run_id)
