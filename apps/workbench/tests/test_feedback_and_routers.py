"""Badcase 回流、沉淀兼容 validate_eval.py 与 API 路由单测。"""
from __future__ import annotations

import json
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
import httpx
import pytest

from apps.workbench.api.eval_router import router as eval_router
from apps.workbench.api.feedback_router import router as feedback_router
from engine.config import BadcaseReason, BadcaseStatus, ExpectedBehavior, LLMAppSettings
from engine.eval.runner import EvalRunner, LocalEvalReportStore
from engine.exceptions import LLMAppError
from apps.workbench.feedback.badcase_store import LocalBadcaseStore
from apps.workbench.feedback.service import FeedbackService
from engine.schemas import (
    BadcaseCreateRequest,
    BadcaseGraduateEvalRequest,
    BadcaseGraduateGoldenRequest,
    BadcaseStatusUpdateRequest,
    ChatRequest,
    ChatResponse,
    ChatTrace,
    CitationItem,
    GoldenQAProxyCreateRequest,
    GoldenQAProxyPatchRequest,
    RetrievedChunkRef,
)
from validate_eval import validate_dataset


def _sample_trace() -> ChatTrace:
    return ChatTrace(
        request_id="req_bc_1",
        original_query="周期特权卡最多累计多少天？",
        rewritten_query="周期特权卡最多累计多少天？",
        chunks=[
            RetrievedChunkRef(
                index=1,
                doc_id="a/SF_A04.md",
                doc_hash="hash_subcard_v1",
                parent_id="p1",
                heading_path="周期特权 > 具体设计 > 价格:30元/30天",
                score=0.92,
                expanded_text="最多可累计至365天。",
            )
        ],
        citations=[CitationItem(index=1, doc_id="a/SF_A04.md", score=0.92)],
        model_config_safe={"provider": "deepseek", "api_key": "should-be-stripped"},
    )


def _write_seed_eval_dataset(path: Path) -> int:
    """构造自包含基础评测集，避免依赖本机未跟踪的 eval_dataset.jsonl。"""
    seed_items = [
        {
            "id": "eval_001",
            "role": "designer",
            "category": "spec_exact",
            "difficulty": "easy",
            "question": "星港补给包每日限购几次？",
            "expected_behavior": "answer",
            "expected_docs": ["a/SF_A01.md"],
            "expected_heading_paths": ["星港补给包 > 购买规则"],
            "must_include_facts": ["每日限购 3 次"],
            "reference_answer": "每日限购 3 次。",
            "eval_retrieval": True,
        },
        {
            "id": "eval_002",
            "role": "qa",
            "category": "spec_exact",
            "difficulty": "easy",
            "question": "周期特权卡售价多少？",
            "expected_behavior": "answer",
            "expected_docs": ["a/SF_A04.md"],
            "expected_heading_paths": ["周期特权 > 具体设计 > 价格:30元/30天"],
            "must_include_facts": ["30元/30天"],
            "reference_answer": "30元/30天。",
            "eval_retrieval": True,
        },
    ]
    path.write_text(
        "\n".join(json.dumps(item, ensure_ascii=False) for item in seed_items) + "\n",
        encoding="utf-8",
    )
    return len(seed_items)


def _build_temp_validation_refs(tmp_path: Path, eval_path: Path) -> tuple[Path, Path]:
    """根据临时评测集构造 index_manifest.json 与 parents.json 供 validate_eval 校验。"""
    manifest_docs: set[str] = set()
    parents_map: dict[str, dict[str, str]] = {}
    for line in eval_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        item = json.loads(line)
        docs = item.get("expected_docs") or []
        for doc_id in docs:
            manifest_docs.add(doc_id)
        for idx_hp, hp in enumerate(item.get("expected_heading_paths") or []):
            owner = docs[0] if docs else "a/SF_A04.md"
            manifest_docs.add(owner)
            parents_map[f"{item.get('id')}_{idx_hp}"] = {
                "doc_id": owner,
                "heading_path": hp,
                "text": " ".join(item.get("must_include_facts") or []),
            }
    tmp_manifest = tmp_path / "index_manifest.json"
    tmp_parents = tmp_path / "parents.json"
    tmp_manifest.write_text(
        json.dumps({"docs": [{"doc_id": d} for d in sorted(manifest_docs)]}, ensure_ascii=False),
        encoding="utf-8",
    )
    tmp_parents.write_text(json.dumps(parents_map, ensure_ascii=False), encoding="utf-8")
    return tmp_manifest, tmp_parents


def _make_admin_mock_handler(
    admin_calls: list[tuple[str, str, dict[str, object] | None, str | None]],
):
    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8")) if request.content else None
        admin_calls.append(
            (request.method, request.url.path, body, request.headers.get("X-Admin-Token"))
        )
        if request.method == "POST" and request.url.path == "/admin/golden-qa":
            return httpx.Response(200, json={"qa_id": "gqa_001", "status": "active"})
        if request.method == "GET" and request.url.path == "/admin/golden-qa":
            return httpx.Response(200, json={"total": 1, "active_count": 1, "stale_count": 0, "items": []})
        if request.method == "PATCH":
            return httpx.Response(200, json={"qa_id": "gqa_001", "status": "active"})
        if request.method == "DELETE":
            return httpx.Response(200, json={"deleted": True})
        return httpx.Response(404, json={"detail": "not found"})

    return _handler


@pytest.mark.asyncio
async def test_badcase_pending_and_graduate_to_eval_compatible_with_validate_eval(
    tmp_path: Path,
) -> None:
    eval_copy = tmp_path / "eval_dataset.jsonl"
    eval_bak = tmp_path / "eval_dataset.jsonl.bak"
    seed_count = _write_seed_eval_dataset(eval_copy)

    badcases_path = tmp_path / "badcases.jsonl"
    settings = LLMAppSettings(
        eval_dataset_path=eval_copy,
        eval_dataset_backup_path=eval_bak,
        badcases_path=badcases_path,
        RETRIEVAL_MCP_URL="http://mock-mcp:8790",
        RETRIEVAL_MCP_ADMIN_TOKEN="secret-admin-token",
    )
    admin_calls: list[tuple[str, str, dict[str, object] | None, str | None]] = []

    async with httpx.AsyncClient(transport=httpx.MockTransport(_make_admin_mock_handler(admin_calls))) as http_client:
        service = FeedbackService(badcase_store=LocalBadcaseStore(badcases_path), http_client=http_client, settings=settings)

        created = await service.create_badcase(
            BadcaseCreateRequest(reason=BadcaseReason.HALLUCINATION, note="写错了上限", answer="最多180天", trace=_sample_trace())
        )
        assert created.status == BadcaseStatus.PENDING
        assert created.trace.model_config_safe["api_key"] == ""
        assert admin_calls == []

        grad_eval = await service.graduate_to_eval(
            created.badcase_id,
            BadcaseGraduateEvalRequest(
                role="designer",
                category="spec_exact",
                difficulty="easy",
                expected_behavior=ExpectedBehavior.ANSWER,
                expected_docs=["a/SF_A04.md"],
                expected_heading_paths=["周期特权 > 具体设计 > 价格:30元/30天"],
                must_include_facts=["最多可累计365天"],
                reference_answer="最多可累计至365天。",
            ),
        )
        assert grad_eval.status == BadcaseStatus.GRADUATED_EVAL
        assert grad_eval.graduated_eval_id == "eval_bc_001"
        assert eval_bak.exists()

        tmp_manifest, tmp_parents = _build_temp_validation_refs(tmp_path, eval_copy)
        val_res = validate_dataset(eval_copy, tmp_manifest, tmp_parents)
        assert val_res["errors"] == []
        assert len(val_res["items"]) == seed_count + 1

        created2 = await service.create_badcase(
            BadcaseCreateRequest(reason=BadcaseReason.INCOMPLETE, note="漏了条件", answer="365天", trace=_sample_trace())
        )
        grad_golden = await service.graduate_to_golden_qa(
            created2.badcase_id,
            BadcaseGraduateGoldenRequest(verified_answer="周期特权每次购买30天，最多可累计至365天。", reasoning_note="策划确认"),
        )
        assert grad_golden.status == BadcaseStatus.GRADUATED_GOLDEN_QA
        assert grad_golden.graduated_golden_qa_id == "gqa_001"
        assert admin_calls[-1][0] == "POST"
        assert admin_calls[-1][3] == "secret-admin-token"
        assert admin_calls[-1][2]["bound_docs"] == [{"doc_id": "a/SF_A04.md", "doc_hash": "hash_subcard_v1"}]

        created3 = await service.create_badcase(BadcaseCreateRequest(reason=BadcaseReason.OTHER, answer="bad", trace=_sample_trace()))
        ignored = await service.update_status(created3.badcase_id, BadcaseStatusUpdateRequest(status=BadcaseStatus.IGNORED, note="误点"))
        assert ignored.status == BadcaseStatus.IGNORED

        await service.list_golden_qa()
        await service.create_golden_qa(GoldenQAProxyCreateRequest(question="Q", verified_answer="A"))
        await service.patch_golden_qa("gqa_001", GoldenQAProxyPatchRequest(status="active"))
        await service.delete_golden_qa("gqa_001")
        assert [c[0] for c in admin_calls[-4:]] == ["GET", "POST", "PATCH", "DELETE"]


def test_eval_and_feedback_routers_end_to_end(tmp_path: Path) -> None:
    dataset_path = tmp_path / "eval.jsonl"
    dataset_path.write_text(
        json.dumps(
            {
                "id": "e1",
                "question": "Q1",
                "expected_behavior": "answer",
                "must_include_facts": ["A1"],
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    runs_dir = tmp_path / "runs"
    settings = LLMAppSettings(
        eval_dataset_path=dataset_path,
        eval_e2e_runs_dir=runs_dir,
        badcases_path=tmp_path / "badcases.jsonl",
    )

    async def _chat_fn(req: ChatRequest) -> ChatResponse:
        return ChatResponse(
            answer="A1 [1]",
            trace=ChatTrace(
                request_id="r1",
                original_query=req.question,
                chunks=[RetrievedChunkRef(index=1, doc_id="d.md", score=0.9)],
                citations=[CitationItem(index=1, doc_id="d.md", score=0.9)],
            ),
        )

    app = FastAPI()

    @app.exception_handler(LLMAppError)
    async def _handle_err(_req: object, exc: LLMAppError) -> object:
        from fastapi.responses import JSONResponse

        return JSONResponse(status_code=exc.status_code, content={"code": exc.code, "message": exc.message})

    app.include_router(eval_router)
    app.include_router(feedback_router)
    app.state.settings = settings
    app.state.eval_runner = EvalRunner(
        chat_fn=_chat_fn,
        report_store=LocalEvalReportStore(runs_dir),
        settings=settings,
    )
    app.state.feedback_service = FeedbackService(
        badcase_store=LocalBadcaseStore(settings.badcases_path),
        http_client=httpx.AsyncClient(
            transport=httpx.MockTransport(lambda _r: httpx.Response(200, json={"items": [], "total": 0}))
        ),
        settings=settings,
    )

    with TestClient(app) as client:
        start_resp = client.post("/api/eval/runs", json={"concurrency": 1})
        assert start_resp.status_code == 200
        run_id = start_resp.json()["run_id"]

        runs_resp = client.get("/api/eval/runs")
        assert runs_resp.status_code == 200
        assert len(runs_resp.json()) == 1

        detail_resp = client.get(f"/api/eval/runs/{run_id}")
        assert detail_resp.status_code == 200

        cmp_resp = client.get(
            "/api/eval/compare",
            params={"baseline_run_id": run_id, "target_run_id": run_id},
        )
        assert cmp_resp.status_code == 200
        assert cmp_resp.json()["overall_refusal_accuracy_delta"] == 0.0

        bc_resp = client.post(
            "/api/feedback/badcases",
            json={
                "reason": "other",
                "note": "测试",
                "answer": "错误答案",
                "trace": _sample_trace().model_dump(mode="json"),
            },
        )
        assert bc_resp.status_code == 200
        assert bc_resp.json()["status"] == "pending"

        list_resp = client.get("/api/feedback/badcases", params={"status": "pending"})
        assert list_resp.status_code == 200
        assert list_resp.json()["pending_count"] == 1
