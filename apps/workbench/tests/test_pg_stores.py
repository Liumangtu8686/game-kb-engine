"""llm_app Single-Writer PostgreSQL Store 与乐观锁冲突单元测试。"""
from __future__ import annotations

from contextlib import asynccontextmanager, contextmanager
from datetime import datetime, timezone
from typing import Any, AsyncIterator, Iterator

import httpx
import pytest

from engine.config import BadcaseReason, BadcaseStatus, ChatMode, LLMAppSettings
from engine.eval.pg_eval_store import PostgresEvalReportStore
from engine.exceptions import OptimisticLockConflictError
from apps.workbench.feedback.pg_badcase_store import PostgresBadcaseStore
from apps.workbench.feedback.pg_golden_qa_store import PostgresGoldenQAWriter
from apps.workbench.feedback.pg_retrieval_config_store import PostgresRetrievalConfigWriter
from apps.workbench.feedback.service import FeedbackService
from engine.pg_pool import mask_dsn
from engine.schemas import (
    BadcaseRecord,
    BoundDocRef,
    ChatTrace,
    EvalReport,
    EvalSummaryMetrics,
    GoldenQAProxyCreateRequest,
    GoldenQAProxyPatchRequest,
    RetrievalConfigProxyPayload,
)


class _FakeAsyncCursor:
    def __init__(self, handler: Any) -> None:
        self._handler = handler
        self._rows: list[tuple[Any, ...]] = []
        self.rowcount = 0

    async def __aenter__(self) -> _FakeAsyncCursor:
        return self

    async def __aexit__(self, *_args: Any) -> None:
        return None

    async def execute(self, sql: str, params: tuple[Any, ...] | None = None) -> None:
        rows, count = self._handler(sql, params)
        self._rows = rows
        self.rowcount = count

    async def fetchall(self) -> list[tuple[Any, ...]]:
        return list(self._rows)

    async def fetchone(self) -> tuple[Any, ...] | None:
        return self._rows[0] if self._rows else None


class _FakeAsyncConn:
    def __init__(self, handler: Any) -> None:
        self._handler = handler
        self.committed = False

    def cursor(self) -> _FakeAsyncCursor:
        return _FakeAsyncCursor(self._handler)

    async def commit(self) -> None:
        self.committed = True


class _FakeSyncCursor:
    def __init__(self, handler: Any) -> None:
        self._handler = handler
        self._rows: list[tuple[Any, ...]] = []
        self.rowcount = 0

    def __enter__(self) -> _FakeSyncCursor:
        return self

    def __exit__(self, *_args: Any) -> None:
        return None

    def execute(self, sql: str, params: tuple[Any, ...] | None = None) -> None:
        rows, count = self._handler(sql, params)
        self._rows = rows
        self.rowcount = count

    def fetchall(self) -> list[tuple[Any, ...]]:
        return list(self._rows)

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._rows[0] if self._rows else None


class _FakeSyncConn:
    def __init__(self, handler: Any) -> None:
        self._handler = handler

    def cursor(self) -> _FakeSyncCursor:
        return _FakeSyncCursor(self._handler)

    def commit(self) -> None:
        return None


class _FakePool:
    def __init__(self, handler: Any) -> None:
        self._handler = handler

    @asynccontextmanager
    async def async_connection(self) -> AsyncIterator[_FakeAsyncConn]:
        yield _FakeAsyncConn(self._handler)

    @contextmanager
    def sync_connection(self) -> Iterator[_FakeSyncConn]:
        yield _FakeSyncConn(self._handler)


def test_llm_app_mask_dsn() -> None:
    masked = mask_dsn("postgresql://user:secret_pwd@localhost:5432/doc_rag")
    assert "secret_pwd" not in masked
    assert "user:***@localhost:5432/doc_rag" in masked


@pytest.mark.asyncio
async def test_pg_golden_qa_writer_optimistic_lock_conflict() -> None:
    now = datetime.now(timezone.utc)
    row_state: dict[str, Any] = {
        "row": (
            "gqa_abc",
            "旧问题",
            "旧答案",
            "说明",
            "a.md",
            False,
            "active",
            "",
            "",
            2,  # 后台增量任务已将 version 从 1 推进到 2
            now,
            now,
        ),
        "links": [("a.md", "hash_v1")],
    }

    def handler(sql: str, params: tuple[Any, ...] | None) -> tuple[list[tuple[Any, ...]], int]:
        if "FROM golden_qa\nWHERE qa_id" in sql:
            return [row_state["row"]], 1
        if "FROM golden_qa_doc_links\nWHERE qa_id" in sql:
            return list(row_state["links"]), len(row_state["links"])
        if "FROM documents WHERE doc_id" in sql:
            return [("hash_v2",)], 1
        if "UPDATE golden_qa" in sql:
            assert params is not None
            expected_ver = params[-1]
            if expected_ver != row_state["row"][9]:
                return [], 0
            new_row = (
                "gqa_abc",
                params[0],
                params[1],
                params[2],
                params[3],
                params[4],
                params[5],
                params[6],
                "",
                row_state["row"][9] + 1,
                now,
                params[7],
            )
            row_state["row"] = new_row
            return [new_row], 1
        return [], 1

    writer = PostgresGoldenQAWriter(pg_pool=_FakePool(handler))

    # 人工携带过期 version=1 提交更新 -> 409 乐观锁冲突
    with pytest.raises(OptimisticLockConflictError) as exc_info:
        await writer.patch_record(
            "gqa_abc",
            GoldenQAProxyPatchRequest(verified_answer="人工新答案", expected_version=1),
        )
    assert exc_info.value.status_code == 409

    # 刷新后携带最新 version=2 -> 更新成功且 version 递增至 3
    updated = await writer.patch_record(
        "gqa_abc",
        GoldenQAProxyPatchRequest(
            verified_answer="人工核实答案",
            status="active",
            refresh_doc_hashes=True,
            expected_version=2,
        ),
    )
    assert updated["version"] == 3
    assert updated["is_stale"] is False
    assert updated["bound_docs"] == [{"doc_id": "a.md", "doc_hash": "hash_v2"}]


@pytest.mark.asyncio
async def test_pg_badcase_and_eval_store_strip_api_keys() -> None:
    now = datetime.now(timezone.utc)
    stored: dict[str, Any] = {}

    def handler(sql: str, params: tuple[Any, ...] | None) -> tuple[list[tuple[Any, ...]], int]:
        if "INSERT INTO badcases" in sql and params is not None:
            stored["badcase_trace"] = params[6].obj
            return [], 1
        if "INSERT INTO eval_reports" in sql and params is not None:
            stored["eval_report"] = params[6].obj
            return [], 1
        if "SELECT report_json\nFROM eval_reports\nWHERE run_id" in sql:
            return [(stored["eval_report"],)], 1
        return [], 0

    pool = _FakePool(handler)
    bc_store = PostgresBadcaseStore(pg_pool=pool)
    record = BadcaseRecord(
        badcase_id="bc_1",
        status=BadcaseStatus.IGNORED,
        reason=BadcaseReason.HALLUCINATION,
        note="test",
        answer="ans",
        trace=ChatTrace(
            request_id="req1",
            mode=ChatMode.FAST,
            original_query="q?",
            model_config_safe={"provider": "openai", "api_key": "sk-secret"},
        ),
        created_at=now,
        updated_at=now,
    )
    created = await bc_store.create_badcase(record)
    assert created.status == BadcaseStatus.PENDING
    assert stored["badcase_trace"]["model_config_safe"]["api_key"] == ""

    eval_store = PostgresEvalReportStore(pg_pool=pool)
    report = EvalReport(
        run_id="e2e_test_1",
        status="completed",
        mode=ChatMode.FAST,
        llm_config_safe={"provider": "openai", "model": "gpt-4o-mini", "api_key": "sk-leak"},
        judge_config_safe={"provider": "openai", "api_key": "sk-judge-leak"},
        summary=EvalSummaryMetrics(),
        created_at=now,
        updated_at=now,
    )
    eval_store.save_report(report)
    assert "api_key" not in stored["eval_report"]["llm_config_safe"]
    assert "api_key" not in stored["eval_report"]["judge_config_safe"]
    loaded = eval_store.get_report("e2e_test_1")
    assert loaded is not None and loaded.run_id == "e2e_test_1"


@pytest.mark.asyncio
async def test_feedback_service_uses_pg_writers_and_notifies_reload() -> None:
    reload_calls: list[str] = []

    def transport_handler(request: httpx.Request) -> httpx.Response:
        reload_calls.append(f"{request.method} {request.url.path}")
        return httpx.Response(200, json={"reloaded": True})

    def pg_handler(sql: str, params: tuple[Any, ...] | None) -> tuple[list[tuple[Any, ...]], int]:
        if "INSERT INTO retrieval_configs" in sql:
            return [], 1
        if "SELECT payload_json" in sql:
            return [({"embedding_model": "BAAI/bge-m3", "top_k": 6}, datetime.now(timezone.utc))], 1
        return [], 1

    pool = _FakePool(pg_handler)
    http_client = httpx.AsyncClient(transport=httpx.MockTransport(transport_handler))
    service = FeedbackService(
        badcase_store=PostgresBadcaseStore(pg_pool=pool),
        http_client=http_client,
        settings=LLMAppSettings(),
        golden_qa_writer=PostgresGoldenQAWriter(pg_pool=pool),
        retrieval_config_writer=PostgresRetrievalConfigWriter(pg_pool=pool),
    )

    cfg = await service.update_retrieval_config(RetrievalConfigProxyPayload(top_k=6))
    assert cfg.top_k == 6
    created = await service.create_golden_qa(
        GoldenQAProxyCreateRequest(
            question="测试问题",
            verified_answer="测试答案",
            bound_docs=[BoundDocRef(doc_id="a.md", doc_hash="h1")],
        )
    )
    assert created["source_doc_id"] == "a.md"
    assert created["version"] == 1
    assert reload_calls == ["POST /admin/reload", "POST /admin/reload"]
    await http_client.aclose()
