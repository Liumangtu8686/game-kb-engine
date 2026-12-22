"""端到端评测并发执行器、断点续跑与安全持久化模块。"""
from __future__ import annotations

from abc import ABC, abstractmethod
import asyncio
from datetime import datetime, timezone
import logging
import os
import time
from pathlib import Path
from typing import Awaitable, Callable
from uuid import uuid4

from engine.config import (
    DEFAULT_SEARCH_TOP_K,
    LLMAppSettings,
    MAX_EVAL_CONCURRENCY,
    MIN_EVAL_CONCURRENCY,
)
from engine.eval.constants import EVAL_RUN_FILE_SUFFIX, EVAL_RUN_ID_PREFIX
from engine.eval.dataset_loader import filter_eval_items, load_eval_dataset
from engine.eval.judge import BaseEvalJudge, JudgeScore
from engine.eval.metrics import (
    compute_delta_metrics,
    compute_summary_metrics,
    score_eval_item,
)
from engine.exceptions import EvalRunError
from engine.schemas import (
    ChatRequest,
    ChatResponse,
    EvalDatasetItem,
    EvalDeltaMetrics,
    EvalItemResult,
    EvalReport,
    EvalRunRequest,
)

logger = logging.getLogger(__name__)

ChatCallable = Callable[[ChatRequest], Awaitable[ChatResponse]]


def _utc_now() -> datetime:
    """返回当前 UTC 时间。"""
    return datetime.now(timezone.utc)


_ATOMIC_REPLACE_MAX_ATTEMPTS = 5
_ATOMIC_REPLACE_DELAY_SEC = 0.05


def _atomic_write_text(target: Path, content: str) -> None:
    """原子写入文本文件（临时文件 + os.replace，兼容 Windows 文件瞬态占用重试）。"""
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_name(f"{target.name}.{uuid4().hex[:8]}.tmp")
    tmp_path.write_text(content, encoding="utf-8")
    for attempt in range(_ATOMIC_REPLACE_MAX_ATTEMPTS):
        try:
            os.replace(tmp_path, target)
            return
        except PermissionError:
            if attempt >= _ATOMIC_REPLACE_MAX_ATTEMPTS - 1:
                tmp_path.unlink(missing_ok=True)
                raise
            time.sleep(_ATOMIC_REPLACE_DELAY_SEC * (attempt + 1))


def _sanitize_error_text(exc: Exception, secrets: list[str]) -> str:
    """脱敏异常信息，严禁把任何 API Key 落盘到报告或日志。"""
    text = f"{type(exc).__name__}: {exc}"
    for secret in secrets:
        if secret:
            text = text.replace(secret, "***")
    return text[:400]


class BaseEvalStore(ABC):
    """评测报告存储抽象基类。"""

    @abstractmethod
    def list_reports(self) -> list[EvalReport]:
        """按创建时间倒序列出全部评测报告。"""

    @abstractmethod
    def get_report(self, run_id: str) -> EvalReport | None:
        """按 run_id 读取单个评测报告。"""

    @abstractmethod
    def save_report(self, report: EvalReport) -> None:
        """持久化保存评测报告。"""


class LocalEvalReportStore(BaseEvalStore):
    """基于本地 JSON 文件的评测报告存储。"""

    def __init__(self, runs_dir: Path) -> None:
        self._runs_dir = runs_dir

    def _report_path(self, run_id: str) -> Path:
        safe_id = Path(run_id).name
        return self._runs_dir / f"{safe_id}{EVAL_RUN_FILE_SUFFIX}"

    def list_reports(self) -> list[EvalReport]:
        if not self._runs_dir.exists():
            return []
        reports: list[EvalReport] = []
        for path in self._runs_dir.glob(f"*{EVAL_RUN_FILE_SUFFIX}"):
            try:
                reports.append(EvalReport.model_validate_json(path.read_text(encoding="utf-8")))
            except (OSError, ValueError) as exc:
                logger.warning("跳过损坏的评测报告 %s: %s", path.name, exc)
        reports.sort(key=lambda r: r.created_at, reverse=True)
        return reports

    def get_report(self, run_id: str) -> EvalReport | None:
        path = self._report_path(run_id)
        if not path.exists():
            return None
        try:
            return EvalReport.model_validate_json(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            logger.warning("读取评测报告失败 run_id=%s: %s", run_id, exc)
            return None

    def save_report(self, report: EvalReport) -> None:
        sanitized = report.model_copy(
            update={
                "llm_config_safe": {**report.llm_config_safe, "api_key": ""},
                "judge_config_safe": (
                    {**report.judge_config_safe, "api_key": ""}
                    if report.judge_config_safe is not None
                    else None
                ),
            }
        )
        path = self._report_path(sanitized.run_id)
        _atomic_write_text(path, sanitized.model_dump_json(indent=2))


class EvalRunner:
    """端到端 100 题并发评测引擎（支持 Semaphore 限流、断点续跑与脱敏落盘）。"""

    def __init__(
        self,
        chat_fn: ChatCallable,
        report_store: BaseEvalStore,
        settings: LLMAppSettings,
        judge: BaseEvalJudge | None = None,
    ) -> None:
        self._chat_fn = chat_fn
        self._report_store = report_store
        self._settings = settings
        self._judge = judge
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._save_locks: dict[str, asyncio.Lock] = {}

    def list_runs(self) -> list[EvalReport]:
        """返回历史及运行中的评测报告列表。"""
        return self._report_store.list_reports()

    def get_run(self, run_id: str) -> EvalReport:
        """获取指定 run_id 的报告，不存在则抛出 EvalRunError(404)。"""
        report = self._report_store.get_report(run_id)
        if report is None:
            raise EvalRunError(f"评测任务不存在: {run_id}", status_code=404)
        return report

    def compare_runs(self, baseline_run_id: str, target_run_id: str) -> EvalDeltaMetrics:
        """对比两次评测报告指标。"""
        baseline = self.get_run(baseline_run_id)
        target = self.get_run(target_run_id)
        return compute_delta_metrics(baseline, target)

    def _prepare_run(
        self,
        request: EvalRunRequest,
    ) -> tuple[EvalReport, list[EvalDatasetItem], dict[str, EvalItemResult]]:
        """加载并筛选评测集，初始化或恢复断点报告。"""
        all_items = load_eval_dataset(self._settings.eval_dataset_path)
        target_items = filter_eval_items(all_items, request)
        if not target_items:
            raise EvalRunError("筛选后的评测条目为空，请检查筛选条件", status_code=400)

        judge_safe = (
            request.judge_llm.to_safe_dict()
            if request.enable_judge and request.judge_llm is not None
            else None
        )
        now = _utc_now()
        succeeded: dict[str, EvalItemResult] = {}

        if request.resume_run_id.strip():
            existing = self.get_run(request.resume_run_id.strip())
            succeeded = {item.id: item for item in existing.items if not item.error}
            report = existing.model_copy(
                update={
                    "status": "running",
                    "updated_at": now,
                    "mode": request.mode,
                    "llm_config_safe": request.llm.to_safe_dict(),
                    "judge_config_safe": judge_safe,
                }
            )
        else:
            run_id = f"{EVAL_RUN_ID_PREFIX}{now.strftime('%Y%m%d_%H%M%S')}_{uuid4().hex[:6]}"
            ctx = self._settings.project_context
            report = EvalReport(
                run_id=run_id,
                status="running",
                created_at=now,
                updated_at=now,
                mode=request.mode,
                llm_config_safe=request.llm.to_safe_dict(),
                judge_config_safe=judge_safe,
                project_id=ctx.project_id if ctx else "",
                pack_hash=ctx.pack_hash if ctx else "",
                schema_fingerprint=ctx.schema_fingerprint if ctx else "",
            )

        ordered_done = [succeeded[i.id] for i in target_items if i.id in succeeded]
        report.items = ordered_done
        report.summary = compute_summary_metrics(ordered_done, total_items=len(target_items))
        self._report_store.save_report(report)
        return report, target_items, succeeded

    async def _evaluate_single_item(
        self,
        item: EvalDatasetItem,
        request: EvalRunRequest,
        semaphore: asyncio.Semaphore,
    ) -> EvalItemResult:
        """在并发信号量保护下执行单题问答与可选 Judge 评分。"""
        secrets = [
            request.llm.api_key,
            request.judge_llm.api_key if request.judge_llm else "",
        ]
        async with semaphore:
            try:
                chat_req = ChatRequest(
                    question=item.question,
                    history=[],
                    mode=request.mode,
                    top_k=DEFAULT_SEARCH_TOP_K,
                    llm=request.llm,
                )
                response = await self._chat_fn(chat_req)
                judge_score = await self._maybe_judge(item, response, request)
                return score_eval_item(item, response, judge_score=judge_score)
            except Exception as exc:
                safe_msg = _sanitize_error_text(exc, secrets)
                logger.warning("评测题目失败 id=%s err=%s", item.id, safe_msg)
                return EvalItemResult(
                    id=item.id,
                    category=item.category,
                    difficulty=item.difficulty,
                    question=item.question,
                    is_unanswerable=item.is_unanswerable,
                    expected_behavior=item.expected_behavior,
                    error=safe_msg,
                )

    async def _maybe_judge(
        self,
        item: EvalDatasetItem,
        response: ChatResponse,
        request: EvalRunRequest,
    ) -> JudgeScore | None:
        """按需调用 LLM-as-a-Judge 评分。"""
        if not request.enable_judge or self._judge is None:
            return None
        judge_cfg = request.judge_llm or request.llm
        return await self._judge.evaluate(
            item=item,
            answer=response.answer,
            chunks=response.trace.chunks,
            runtime_cfg=judge_cfg,
        )

    async def _execute_report(
        self,
        report: EvalReport,
        target_items: list[EvalDatasetItem],
        succeeded: dict[str, EvalItemResult],
        request: EvalRunRequest,
    ) -> EvalReport:
        """并发执行待测题目并实时刷新检查点。"""
        concurrency = max(
            MIN_EVAL_CONCURRENCY,
            min(MAX_EVAL_CONCURRENCY, request.concurrency or self._settings.eval_concurrency),
        )
        semaphore = asyncio.Semaphore(concurrency)
        lock = self._save_locks.setdefault(report.run_id, asyncio.Lock())
        results_by_id: dict[str, EvalItemResult] = dict(succeeded)
        pending_items = [item for item in target_items if item.id not in succeeded]

        async def _run_and_checkpoint(item: EvalDatasetItem) -> None:
            result = await self._evaluate_single_item(item, request, semaphore)
            async with lock:
                results_by_id[item.id] = result
                ordered = [results_by_id[t.id] for t in target_items if t.id in results_by_id]
                report.items = ordered
                report.summary = compute_summary_metrics(ordered, total_items=len(target_items))
                report.updated_at = _utc_now()
                self._report_store.save_report(report)

        try:
            await asyncio.gather(*(_run_and_checkpoint(item) for item in pending_items))
            report.status = "completed"
        except Exception as exc:
            logger.exception("评测任务异常中断 run_id=%s", report.run_id)
            report.status = "failed"
            raise EvalRunError(f"评测执行失败: {exc}") from exc
        finally:
            ordered = [results_by_id[t.id] for t in target_items if t.id in results_by_id]
            report.items = ordered
            report.summary = compute_summary_metrics(ordered, total_items=len(target_items))
            report.updated_at = _utc_now()
            self._report_store.save_report(report)
        return report

    def start_run(self, request: EvalRunRequest) -> EvalReport:
        """创建评测任务并异步调度后台执行，立即返回初始 EvalReport。"""
        report, target_items, succeeded = self._prepare_run(request)

        async def _runner() -> None:
            try:
                await self._execute_report(report, target_items, succeeded, request)
            except Exception:
                logger.exception("后台评测任务执行失败 run_id=%s", report.run_id)

        task = asyncio.create_task(_runner(), name=f"eval_{report.run_id}")
        self._tasks[report.run_id] = task
        task.add_done_callback(lambda _t: self._tasks.pop(report.run_id, None))
        return report

    async def run_to_completion(self, request: EvalRunRequest) -> EvalReport:
        """同步等待整批评测完成（供单测及脚本直接调用）。"""
        report, target_items, succeeded = self._prepare_run(request)
        return await self._execute_report(report, target_items, succeeded, request)
