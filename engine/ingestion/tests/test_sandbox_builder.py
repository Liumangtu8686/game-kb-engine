"""SandboxBuilder 沙箱构建与 prod 严格隔离单元测试（Mock PG Pool & Embeddings）。"""
from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Sequence
from unittest.mock import MagicMock

import pytest

from engine.ingestion.config import IngestionSettings
from engine.ingestion.exceptions import IngestionConfigError
from engine.ingestion.interfaces import BaseEmbeddingProvider
from engine.ingestion.sandbox_builder import SandboxBuilder, drop_namespace, validate_sandbox_namespace
from engine.ingestion.worker import IngestionWorker


class _MockEmbedder(BaseEmbeddingProvider):
    def __init__(self, model_name: str) -> None:
        self.model_name = model_name
        self.calls: list[list[str]] = []

    def encode(self, texts: Sequence[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        return [[0.1, 0.2, 0.3] for _ in texts]


class _FakeSandboxCursor:
    def __init__(self, state: dict[str, Any]) -> None:
        self._state = state
        self._rows: list[tuple[Any, ...]] = []

    def __enter__(self) -> _FakeSandboxCursor:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def execute(self, sql: str, params: Any = None) -> None:
        if "UPDATE sandbox_build_jobs" in sql and "RETURNING" in sql:
            for job in self._state["jobs"]:
                if job["status"] == "queued":
                    job["status"] = "running"
                    self._rows = [
                        (
                            job["job_id"], job["slug"], job["index_namespace"],
                            job["embedding_model"], job["chunk_params"], job["job_type"],
                        )
                    ]
                    return
            self._rows = []
            return
        if "UPDATE sandbox_build_jobs" in sql and "SET progress" in sql:
            progress, job_id = params
            for job in self._state["jobs"]:
                if job["job_id"] == job_id:
                    job["progress"] = dict(progress.obj)
            return
        if "UPDATE sandbox_build_jobs" in sql and "SET status" in sql:
            status, progress, err, job_id = params
            for job in self._state["jobs"]:
                if job["job_id"] == job_id:
                    job["status"] = status
                    job["progress"] = dict(progress.obj)
                    job["error_message"] = err
            return
        if "DELETE FROM child_chunks" in sql and "AND doc_id" in sql:
            ns, doc_id = params
            self._state["child_chunks"] = [
                r for r in self._state["child_chunks"] if not (r["ns"] == ns and r["doc_id"] == doc_id)
            ]
            return
        if "DELETE FROM child_chunks" in sql:
            ns = params[0]
            self._state["child_chunks"] = [r for r in self._state["child_chunks"] if r["ns"] != ns]
            return
        if "DELETE FROM kb_state" in sql:
            self._state["kb_state"].pop(params[0], None)
            return
        if "INSERT INTO kb_state" in sql:
            ns, model = params
            if "DO UPDATE" in sql or ns not in self._state["kb_state"]:
                rev = self._state["kb_state"].get(ns, {}).get("revision", 0)
                self._state["kb_state"][ns] = {"embedding_model": model, "revision": rev}
            return
        if "UPDATE kb_state" in sql:
            ns = params[0]
            self._state["kb_state"][ns]["revision"] += 1
            return
        if "INSERT INTO documents" in sql:
            doc_id = params[0]
            if doc_id not in self._state["documents"]:
                self._state["documents"][doc_id] = {"doc_id": doc_id}
            return
        if "FROM chunk_annotations" in sql or "FROM documents" in sql:
            self._rows = []
            return

    def executemany(self, sql: str, seq_params: Sequence[tuple[Any, ...]]) -> None:
        if "INSERT INTO child_chunks" in sql:
            for row in seq_params:
                self._state["child_chunks"].append(
                    {"chunk_id": row[0], "ns": row[1], "doc_id": row[2], "embedding_model": row[9]}
                )

    def fetchall(self) -> list[tuple[Any, ...]]:
        return list(self._rows)

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._rows[0] if self._rows else None


class _FakeSandboxPool:
    def __init__(self, state: dict[str, Any]) -> None:
        self.state = state

    @contextmanager
    def connection(self) -> Iterator[Any]:
        pool = self

        class _Conn:
            @contextmanager
            def transaction(self) -> Iterator[None]:
                yield

            @contextmanager
            def cursor(self) -> Iterator[_FakeSandboxCursor]:
                yield _FakeSandboxCursor(pool.state)

        yield _Conn()


def test_validate_sandbox_namespace_guard(tmp_path: Path) -> None:
    assert validate_sandbox_namespace("exp_v1") == "exp_v1"
    for bad in ("prod", "", "staging", "exp"):
        with pytest.raises(IngestionConfigError):
            validate_sandbox_namespace(bad)

    pool = _FakeSandboxPool({"kb_state": {"prod": {"revision": 10}}, "child_chunks": [], "jobs": [], "documents": {}})
    with pytest.raises(IngestionConfigError):
        drop_namespace(pool, "prod")


def _make_sandbox_state() -> dict[str, Any]:
    return {
        "kb_state": {"prod": {"embedding_model": "BAAI/bge-m3", "revision": 42}},
        "child_chunks": [{"chunk_id": "combat.md#prod0", "ns": "prod", "doc_id": "combat.md", "embedding_model": "BAAI/bge-m3"}],
        "documents": {"combat.md": {"doc_id": "combat.md"}},
        "jobs": [
            {
                "job_id": "job-1",
                "slug": "small",
                "index_namespace": "exp_small",
                "embedding_model": "BAAI/bge-small-zh-v1.5",
                "chunk_params": {"target_chars": 400, "max_chars": 600, "min_chars": 100, "tail_merge_chars": 80},
                "status": "queued",
                "progress": {},
                "error_message": "",
                "job_type": "build",
            }
        ],
    }


def test_sandbox_build_isolates_prod(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "combat.md").write_text("# 战斗系统\n\n## 暴击\n暴击率测试内容。\n", encoding="utf-8")

    state = _make_sandbox_state()
    pool = _FakeSandboxPool(state)
    settings = IngestionSettings().model_copy(update={"source_dir": data_dir})
    embedders: list[_MockEmbedder] = []

    def _factory(model_name: str) -> BaseEmbeddingProvider:
        emb = _MockEmbedder(model_name)
        embedders.append(emb)
        return emb

    builder = SandboxBuilder(pg_pool=pool, settings=settings, embedding_provider_factory=_factory)
    res = builder.poll_once()
    assert res is not None and res["status"] == "completed"
    assert embedders[0].model_name == "BAAI/bge-small-zh-v1.5"
    assert state["jobs"][0]["status"] == "completed"
    assert state["jobs"][0]["progress"]["done"] == 1
    assert state["kb_state"]["exp_small"]["embedding_model"] == "BAAI/bge-small-zh-v1.5"
    assert state["kb_state"]["exp_small"]["revision"] >= 1
    assert any(c["ns"] == "exp_small" for c in state["child_chunks"])
    assert state["kb_state"]["prod"] == {"embedding_model": "BAAI/bge-m3", "revision": 42}
    assert [c for c in state["child_chunks"] if c["ns"] == "prod"] == [
        {"chunk_id": "combat.md#prod0", "ns": "prod", "doc_id": "combat.md", "embedding_model": "BAAI/bge-m3"}
    ]


def test_sandbox_drop_isolates_prod(tmp_path: Path) -> None:
    state = _make_sandbox_state()
    state["kb_state"]["exp_small"] = {"embedding_model": "BAAI/bge-small-zh-v1.5", "revision": 1}
    state["child_chunks"].append({"chunk_id": "combat.md#exp0", "ns": "exp_small", "doc_id": "combat.md", "embedding_model": "BAAI/bge-small-zh-v1.5"})
    state["jobs"] = [
        {
            "job_id": "job-2",
            "slug": "small",
            "index_namespace": "exp_small",
            "embedding_model": "BAAI/bge-small-zh-v1.5",
            "chunk_params": {},
            "status": "queued",
            "progress": {},
            "error_message": "",
            "job_type": "drop",
        }
    ]
    pool = _FakeSandboxPool(state)
    builder = SandboxBuilder(pg_pool=pool, settings=IngestionSettings().model_copy(update={"source_dir": tmp_path}))
    drop_res = builder.poll_once()
    assert drop_res is not None and drop_res["status"] == "completed"
    assert "exp_small" not in state["kb_state"]
    assert not any(c["ns"] == "exp_small" for c in state["child_chunks"])
    assert state["kb_state"]["prod"]["revision"] == 42


def test_worker_tick_polls_sandbox_builder(tmp_path: Path) -> None:
    settings = IngestionSettings().model_copy(update={"source_dir": tmp_path, "watch_enabled": False})
    draft_proc = MagicMock()
    draft_proc.list_drafts_by_status.return_value = []
    sync_svc = MagicMock()
    sandbox = MagicMock()
    sandbox.poll_once.return_value = {"job_id": "j1", "status": "completed"}

    worker = IngestionWorker(settings, draft_proc, sync_svc, sandbox_builder=sandbox)
    out = worker.tick()
    sandbox.poll_once.assert_called_once()
    assert out["sandbox"] == {"job_id": "j1", "status": "completed"}
