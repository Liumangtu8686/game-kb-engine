"""retrieval_mcp 评测实验室 Admin 端点与多命名空间检索单元测试。"""
from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from fastapi import FastAPI
from fastapi.testclient import TestClient

from engine.retrieval.retrieval_mcp.admin_api import create_admin_router
from engine.retrieval.retrieval_mcp.config import ADMIN_TOKEN_HEADER, RetrievalMCPSettings
from engine.retrieval.retrieval_mcp.eval_service import EvalRetrievalService
from engine.retrieval.retrieval_mcp.exceptions import RetrievalMCPError
from engine.retrieval.retrieval_mcp.golden_qa_store import LocalGoldenQAStore
from engine.retrieval.retrieval_mcp.parent_store import LocalParentStore
from engine.retrieval.retrieval_mcp.pg_vector_retriever import PgVectorHybridRetriever
from engine.retrieval.retrieval_mcp.retrieval_config_store import LocalRetrievalConfigStore
from engine.retrieval.retrieval_mcp.tests.conftest import FakeEmbedModel, make_sample_parents, write_parents_file


class _FakeEvalPgCursor:
    def __init__(self, state: dict[str, Any]) -> None:
        self._state = state
        self._rows: list[tuple[Any, ...]] = []

    def __enter__(self) -> _FakeEvalPgCursor:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def execute(self, sql: str, params: Any = None) -> None:
        if "FROM kb_state k" in sql:
            rows = []
            for ns, kb in self._state["kb_state"].items():
                chunks = [c for c in self._state["child_chunks"] if c["ns"] == ns]
                doc_cnt = len({c["doc_id"] for c in chunks})
                rows.append((ns, kb["embedding_model"], kb["revision"], len(chunks), doc_cnt))
            rows.sort(key=lambda r: (r[0] != "prod", r[0]))
            self._rows = rows
            return
        if "SELECT embedding_model, revision" in sql and "FROM kb_state" in sql:
            kb = self._state["kb_state"].get(params[0])
            self._rows = [(kb["embedding_model"], kb["revision"])] if kb else []
            return
        if "SELECT embedding_model FROM kb_state" in sql:
            kb = self._state["kb_state"].get(params[0])
            self._rows = [(kb["embedding_model"],)] if kb else []
            return
        if "SELECT revision FROM kb_state" in sql:
            kb = self._state["kb_state"].get(params[0])
            self._rows = [(kb["revision"],)] if kb else []
            return
        if "SELECT DISTINCT doc_id, heading_path" in sql:
            ns = params[0]
            pairs = sorted({(c["doc_id"], c["heading_path"]) for c in self._state["child_chunks"] if c["ns"] == ns})
            self._rows = pairs
            return
        if "FROM child_chunks WHERE index_namespace = %s ORDER BY doc_id" in sql:
            ns = params[0]
            self._rows = [
                (
                    c["chunk_id"], c["doc_id"], c["parent_id"], c["chunk_index"],
                    c["heading_path"], c["content"], c["search_text"], c["content_hash"], c["metadata"],
                )
                for c in self._state["child_chunks"] if c["ns"] == ns
            ]
            return
        if "ORDER BY embedding <=>" in sql:
            ns = params[1]
            limit = int(params[3])
            matches = [
                (
                    c["chunk_id"], c["doc_id"], c["parent_id"], c["chunk_index"],
                    c["heading_path"], c["content"], c["content_hash"], c["metadata"], 0.88,
                )
                for c in self._state["child_chunks"] if c["ns"] == ns
            ]
            self._rows = matches[:limit]
            return
        self._rows = []

    def fetchall(self) -> list[tuple[Any, ...]]:
        return list(self._rows)

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._rows[0] if self._rows else None


class _FakeEvalPgPool:
    def __init__(self, state: dict[str, Any]) -> None:
        self.state = state

    @contextmanager
    def connection(self) -> Iterator[Any]:
        pool = self

        class _Conn:
            @contextmanager
            def cursor(self) -> Iterator[_FakeEvalPgCursor]:
                yield _FakeEvalPgCursor(pool.state)

        yield _Conn()


def _make_state() -> dict[str, Any]:
    return {
        "kb_state": {
            "prod": {"embedding_model": "BAAI/bge-m3", "revision": 5},
            "exp_small": {"embedding_model": "BAAI/bge-small-zh-v1.5", "revision": 2},
        },
        "child_chunks": [
            {
                "ns": "prod",
                "chunk_id": "combat.md#c0",
                "doc_id": "combat.md",
                "parent_id": "combat.md#S1",
                "chunk_index": 0,
                "heading_path": "战斗系统 > 暴击率公式",
                "content": "暴击率 = 基础暴击 + 装备加成",
                "search_text": "暴击率 = 基础暴击 + 装备加成",
                "content_hash": "h1",
                "metadata": {"section_ids": ["sec-1"]},
            },
            {
                "ns": "exp_small",
                "chunk_id": "combat.md#exp0",
                "doc_id": "combat.md",
                "parent_id": "combat.md#S1",
                "chunk_index": 0,
                "heading_path": "战斗系统 > 沙箱暴击章节",
                "content": "沙箱暴击率测试内容",
                "search_text": "沙箱暴击率测试内容",
                "content_hash": "h2",
                "metadata": {"section_ids": ["sec-exp"]},
            },
        ],
    }


def _build_eval_test_app(
    tmp_path: Path,
    admin_token: str = "tok-123",
) -> tuple[FastAPI, dict[str, Any], list[str], LocalRetrievalConfigStore]:
    parents_path = tmp_path / "parents.json"
    write_parents_file(parents_path, make_sample_parents())
    settings = RetrievalMCPSettings().model_copy(
        update={
            "parents_path": parents_path,
            "golden_qa_path": tmp_path / "golden_qa.jsonl",
            "retrieval_config_path": tmp_path / "retrieval_config.json",
            "admin_token": admin_token,
        }
    )
    state = _make_state()
    pool = _FakeEvalPgPool(state)
    loaded_models: list[str] = []

    def _model_loader(name: str) -> FakeEmbedModel:
        loaded_models.append(name)
        return FakeEmbedModel()

    p_store = LocalParentStore(parents_path=parents_path)
    qa_store = LocalGoldenQAStore(golden_qa_path=settings.golden_qa_path, parent_store=p_store, embed_model=FakeEmbedModel())
    rc_store = LocalRetrievalConfigStore(config_path=settings.retrieval_config_path)
    retriever = PgVectorHybridRetriever(pg_pool=pool, parent_store=p_store, embed_model_loader=_model_loader)
    eval_svc = EvalRetrievalService(
        parent_store=p_store,
        settings=settings,
        retrieval_config_store=rc_store,
        retriever=retriever,
        pg_pool=pool,
    )
    app = FastAPI()

    @app.exception_handler(RetrievalMCPError)
    async def _err(_req: Any, exc: RetrievalMCPError):
        from fastapi.responses import JSONResponse
        return JSONResponse(status_code=exc.status_code, content={"error": exc.code, "message": exc.message})

    app.include_router(
        create_admin_router(
            p_store, qa_store, settings, rc_store,
            retriever=retriever, pg_pool=pool, eval_service=eval_svc,
        )
    )
    return app, state, loaded_models, rc_store


def test_eval_admin_auth_and_namespaces(tmp_path: Path) -> None:
    app, _state, _models, _rc = _build_eval_test_app(tmp_path)
    client = TestClient(app)
    assert client.get("/admin/eval/namespaces").status_code == 401
    assert client.get("/admin/eval/doc-index", headers={ADMIN_TOKEN_HEADER: "bad"}).status_code == 401

    resp = client.get("/admin/eval/namespaces", headers={ADMIN_TOKEN_HEADER: "tok-123"})
    assert resp.status_code == 200
    data = resp.json()
    assert [n["index_namespace"] for n in data["namespaces"]] == ["prod", "exp_small"]
    assert data["namespaces"][0]["revision"] == 5
    assert data["namespaces"][1]["embedding_model"] == "BAAI/bge-small-zh-v1.5"


def test_eval_doc_index_prod_and_sandbox(tmp_path: Path) -> None:
    app, _state, _models, _rc = _build_eval_test_app(tmp_path)
    client = TestClient(app)
    headers = {ADMIN_TOKEN_HEADER: "tok-123"}

    prod_idx = client.get("/admin/eval/doc-index?index_namespace=prod", headers=headers)
    assert prod_idx.status_code == 200
    assert "arena_rules.md" in prod_idx.json()["docs"]

    exp_idx = client.get("/admin/eval/doc-index?index_namespace=exp_small", headers=headers)
    assert exp_idx.status_code == 200
    assert exp_idx.json()["heading_paths_by_doc"]["combat.md"] == ["战斗系统 > 沙箱暴击章节"]

    missing = client.get("/admin/eval/doc-index?index_namespace=exp_missing", headers=headers)
    assert missing.status_code == 404


def test_eval_search_overrides_without_persisting_and_sandbox_model(tmp_path: Path) -> None:
    app, state, loaded_models, rc_store = _build_eval_test_app(tmp_path)
    client = TestClient(app)
    headers = {ADMIN_TOKEN_HEADER: "tok-123"}
    before_cfg = rc_store.get_config().model_dump()

    bad = client.post(
        "/admin/eval/search",
        headers=headers,
        json={"query": "暴击率", "config_override": {"unknown_key": 1}},
    )
    assert bad.status_code == 422

    resp = client.post(
        "/admin/eval/search",
        headers=headers,
        json={
            "query": "暴击率",
            "index_namespace": "exp_small",
            "config_override": {
                "enable_rerank": False,
                "expand": "none",
                "top_k": 1,
                "rrf_k": 40,
                "dense_weight": 0.5,
                "min_score": 0.0,
            },
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["index_namespace"] == "exp_small"
    assert body["embedding_model"] == "BAAI/bge-small-zh-v1.5"
    assert body["revision"] == 2
    assert body["expand_mode"] == "none"
    assert "BAAI/bge-small-zh-v1.5" in loaded_models
    assert len(body["hits"]) == 1
    assert body["hits"][0]["chunk_id"] == "combat.md#exp0"
    assert body["hits"][0]["section_ids"] == ["sec-exp"]
    assert set(body["stage_ms"].keys()) == {"dense", "bm25", "fuse", "rerank", "expand"}
    assert state["kb_state"]["prod"]["revision"] == 5
    assert rc_store.get_config().model_dump() == before_cfg


def test_embed_executor_uses_single_dedicated_thread() -> None:
    import threading
    from engine.retrieval.retrieval_mcp.embed_executor import encode_on_embed_thread, load_model_on_embed_thread

    seen_threads: list[str] = []

    def _loader(name: str) -> Any:
        seen_threads.append(threading.current_thread().name)
        return FakeEmbedModel()

    model = load_model_on_embed_thread(_loader, "BAAI/bge-m3")
    _ = encode_on_embed_thread(model, "hello")
    assert all(name.startswith("embed-torch") for name in seen_threads)
