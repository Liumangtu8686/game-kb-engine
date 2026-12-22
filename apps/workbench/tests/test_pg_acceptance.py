"""阶段 A（PostgreSQL 持久化迁移）自动化工程验收单测：
1. 双后端（local vs postgres）配置/评测/错题本等价性与回滚；
2. 本地数据导入 PG 脚本幂等性与本地文件完整性；
3. golden_qa 乐观锁 409 冲突保护与 Windows FastAPI 连接池生命周期无泄漏验证。
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from typing import Any, Iterator

from fastapi.testclient import TestClient
import httpx
import pytest

from engine.config import ChatMode, LLMAppSettings, LLMProvider, StorageBackend
from engine.eval.runner import LocalEvalReportStore
from engine.llm.factory import LLMClientFactory
from apps.workbench.main import create_app
from engine.mcp_client.registry import MCPRegistry
import engine.pg_pool as pg_pool_module
from engine.schemas import EvalReport, EvalSummaryMetrics
from scripts import migrate_json_to_pg


class _InMemoryPGDatabase:
    """轻量级内存 PG 仿真器，用于验证 SQL 路由、UPSERT 幂等性与乐观锁。"""

    def __init__(self) -> None:
        self.documents: dict[str, tuple[Any, ...]] = {}
        self.parent_chunks: dict[str, tuple[Any, ...]] = {}
        self.retrieval_configs: dict[str, dict[str, Any]] = {}
        self.golden_qa: dict[str, dict[str, Any]] = {}
        self.golden_qa_links: dict[tuple[str, str], str] = {}
        self.badcases: dict[str, dict[str, Any]] = {}
        self.eval_reports: dict[str, dict[str, Any]] = {}


class _InMemoryCursor:
    def __init__(self, db: _InMemoryPGDatabase) -> None:
        self._db = db
        self._rows: list[tuple[Any, ...]] = []
        self.rowcount = 0

    def __enter__(self) -> _InMemoryCursor:
        return self

    def __exit__(self, *_args: Any) -> None:
        return None

    def execute(self, sql: str, params: tuple[Any, ...] | None = None) -> None:
        self._rows = []
        self.rowcount = 0
        norm = " ".join(sql.split())
        p = params or ()

        if norm.startswith("CREATE TABLE") or norm.startswith("CREATE INDEX") or "INSERT INTO schema_migrations" in norm:
            return
        if norm.startswith("INSERT INTO documents"):
            self._db.documents[p[0]] = p
            self.rowcount = 1
        elif norm.startswith("INSERT INTO parent_chunks"):
            self._db.parent_chunks[p[0]] = p
            self.rowcount = 1
        elif norm.startswith("SELECT payload_json, updated_at FROM retrieval_configs"):
            rec = self._db.retrieval_configs.get(p[0])
            if rec is not None:
                self._rows = [(rec["payload"], rec["updated_at"])]
        elif norm.startswith("INSERT INTO retrieval_configs"):
            key = p[0] if len(p) == 3 else "default"
            payload = p[1].obj if len(p) == 3 else p[0].obj
            updated = p[2] if len(p) == 3 else datetime.now(timezone.utc)
            self._db.retrieval_configs[key] = {"payload": payload, "updated_at": updated}
            self.rowcount = 1
        elif norm.startswith("SELECT doc_hash FROM documents"):
            doc = self._db.documents.get(p[0])
            if doc is not None:
                self._rows = [(doc[2],)]
        elif norm.startswith("INSERT INTO golden_qa ("):
            if len(p) == 8:
                qa_id, q, ans, note, src_doc, src_bc, c_at, u_at = p
                self._db.golden_qa[qa_id] = {
                    "qa_id": qa_id, "question": q, "verified_answer": ans,
                    "reasoning_note": note, "source_doc_id": src_doc,
                    "is_stale": False, "status": "active", "stale_reason": "",
                    "source_badcase_id": src_bc, "version": 1,
                    "created_at": c_at, "updated_at": u_at,
                }
            else:
                qa_id, q, ans, note, src_doc, stale, st, sr, src_bc, ver, c_at, u_at = p
                existing = self._db.golden_qa.get(qa_id)
                self._db.golden_qa[qa_id] = {
                    "qa_id": qa_id, "question": q, "verified_answer": ans,
                    "reasoning_note": note, "source_doc_id": src_doc,
                    "is_stale": stale, "status": st, "stale_reason": sr,
                    "source_badcase_id": src_bc,
                    "version": existing["version"] if existing else ver,
                    "created_at": c_at, "updated_at": u_at,
                }
            self.rowcount = 1
        elif norm.startswith("INSERT INTO golden_qa_doc_links"):
            self._db.golden_qa_links[(p[0], p[1])] = p[2]
            self.rowcount = 1
        elif norm.startswith("SELECT qa_id, question") and "WHERE qa_id = %s" in norm:
            rec = self._db.golden_qa.get(p[0])
            if rec is not None:
                self._rows = [self._qa_tuple(rec)]
        elif norm.startswith("SELECT qa_id, question"):
            self._rows = [self._qa_tuple(r) for r in self._db.golden_qa.values()]
        elif norm.startswith("SELECT doc_id, bound_doc_hash FROM golden_qa_doc_links"):
            self._rows = [(d, h) for (q, d), h in self._db.golden_qa_links.items() if q == p[0]]
        elif norm.startswith("SELECT qa_id, doc_id, bound_doc_hash FROM golden_qa_doc_links"):
            self._rows = [(q, d, h) for (q, d), h in self._db.golden_qa_links.items()]
        elif norm.startswith("UPDATE golden_qa"):
            q, ans, note, src_doc, stale, st, sr, u_at, qa_id, expected_ver = p
            rec = self._db.golden_qa.get(qa_id)
            if rec is not None and rec["version"] == expected_ver:
                rec.update({
                    "question": q, "verified_answer": ans, "reasoning_note": note,
                    "source_doc_id": src_doc, "is_stale": stale, "status": st,
                    "stale_reason": sr, "version": rec["version"] + 1, "updated_at": u_at,
                })
                self._rows = [self._qa_tuple(rec)]
                self.rowcount = 1
        elif norm.startswith("DELETE FROM golden_qa_doc_links"):
            keys = [k for k in self._db.golden_qa_links if k[0] == p[0]]
            for k in keys:
                del self._db.golden_qa_links[k]
            self.rowcount = len(keys)
        elif norm.startswith("DELETE FROM golden_qa"):
            if p[0] in self._db.golden_qa:
                del self._db.golden_qa[p[0]]
                self.rowcount = 1
        elif norm.startswith("INSERT INTO badcases"):
            self._db.badcases[p[0]] = {"badcase_id": p[0]}
            self.rowcount = 1
        elif norm.startswith("SELECT report_json FROM eval_reports WHERE run_id = %s"):
            rep = self._db.eval_reports.get(p[0])
            if rep is not None:
                self._rows = [(rep["report"],)]
        elif norm.startswith("SELECT report_json FROM eval_reports"):
            self._rows = [(r["report"],) for r in reversed(list(self._db.eval_reports.values()))]
        elif norm.startswith("INSERT INTO eval_reports"):
            self._db.eval_reports[p[0]] = {"report": p[6].obj}
            self.rowcount = 1
        elif norm.startswith("SELECT COUNT(*) FROM "):
            table = norm.split()[-1]
            self._rows = [(len(getattr(self._db, table)),)]

    @staticmethod
    def _qa_tuple(r: dict[str, Any]) -> tuple[Any, ...]:
        return (
            r["qa_id"], r["question"], r["verified_answer"], r["reasoning_note"],
            r["source_doc_id"], r["is_stale"], r["status"], r["stale_reason"],
            r["source_badcase_id"], r["version"], r["created_at"], r["updated_at"],
        )

    def fetchall(self) -> list[tuple[Any, ...]]:
        return list(self._rows)

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._rows[0] if self._rows else None


class _InMemoryConn:
    def __init__(self, db: _InMemoryPGDatabase) -> None:
        self._db = db

    def __enter__(self) -> _InMemoryConn:
        return self

    def __exit__(self, *_args: Any) -> None:
        return None

    def cursor(self) -> _InMemoryCursor:
        return _InMemoryCursor(self._db)

    def commit(self) -> None:
        return None


class _InMemoryPool:
    def __init__(self, db: _InMemoryPGDatabase) -> None:
        self._db = db
        self.closed = False

    @contextmanager
    def connection(self) -> Iterator[_InMemoryConn]:
        yield _InMemoryConn(self._db)

    def close(self) -> None:
        self.closed = True


def _build_local_admin_transport(tmp_path: Path) -> httpx.AsyncClient:
    """为 local 模式模拟 retrieval_mcp Admin API（配置 + 错题本 CRUD）。"""
    cfg_state: dict[str, Any] = {"top_k": 5, "min_score": 0.03, "embedding_model": "BAAI/bge-m3"}
    qa_state: dict[str, dict[str, Any]] = {}
    seq = {"n": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        path = req.url.path
        if path == "/admin/retrieval-config" and req.method == "GET":
            return httpx.Response(200, json=cfg_state)
        if path == "/admin/retrieval-config" and req.method == "PUT":
            cfg_state.update(json.loads(req.content))
            return httpx.Response(200, json=cfg_state)
        if path == "/admin/golden-qa" and req.method == "GET":
            items = list(qa_state.values())
            return httpx.Response(200, json={"total": len(items), "active_count": len(items), "stale_count": 0, "items": items})
        if path == "/admin/golden-qa" and req.method == "POST":
            seq["n"] += 1
            qa_id = f"gqa_local_{seq['n']}"
            body = json.loads(req.content)
            now_iso = datetime.now(timezone.utc).isoformat()
            rec = {
                "qa_id": qa_id, "question": body["question"], "verified_answer": body["verified_answer"],
                "reasoning_note": body.get("reasoning_note", ""), "source_doc_id": "",
                "bound_docs": body.get("bound_docs", []), "is_stale": False, "status": "active",
                "stale_reason": "", "source_badcase_id": "", "version": 1,
                "project_id": body.get("project_id", ""),
                "environment": body.get("environment", ""),
                "data_version": body.get("data_version", ""),
                "release_id": body.get("release_id", ""),
                "created_at": now_iso, "updated_at": now_iso,
            }
            qa_state[qa_id] = rec
            return httpx.Response(201, json=rec)
        if path.startswith("/admin/golden-qa/") and req.method == "PATCH":
            qa_id = path.rsplit("/", 1)[-1]
            rec = qa_state[qa_id]
            body = json.loads(req.content)
            if "verified_answer" in body:
                rec["verified_answer"] = body["verified_answer"]
            rec["version"] += 1
            return httpx.Response(200, json=rec)
        if path.startswith("/admin/golden-qa/") and req.method == "DELETE":
            qa_id = path.rsplit("/", 1)[-1]
            qa_state.pop(qa_id, None)
            return httpx.Response(200, json={"deleted": True, "qa_id": qa_id})
        return httpx.Response(200, json={"ok": True})

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_dual_backend_equivalence_and_rollback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """验证 local 与 postgres 双后端在配置/评测/错题本上的返回结构与行为等价，且可随时切回 local。"""
    db = _InMemoryPGDatabase()
    created_pools: list[_InMemoryPool] = []

    def fake_pool_factory(**_kwargs: Any) -> _InMemoryPool:
        pool = _InMemoryPool(db)
        created_pools.append(pool)
        return pool

    monkeypatch.setattr(pg_pool_module, "ConnectionPool", fake_pool_factory)

    now = datetime.now(timezone.utc)
    sample_report = EvalReport(
        run_id="e2e_eq_1", status="completed", mode=ChatMode.FAST,
        llm_config_safe={"provider": "openai", "model": "gpt-4o-mini"},
        summary=EvalSummaryMetrics(total_items=1, completed_items=1),
        created_at=now, updated_at=now,
    )
    runs_dir = tmp_path / "runs"
    LocalEvalReportStore(runs_dir).save_report(sample_report)
    db.eval_reports[sample_report.run_id] = {"report": sample_report.model_dump(mode="json")}

    def exercise_backend(backend: StorageBackend) -> dict[str, Any]:
        settings = LLMAppSettings(
            STORAGE_BACKEND=backend,
            DATABASE_URL="postgresql://u:p@127.0.0.1:5432/doc_rag" if backend == StorageBackend.POSTGRES else "",
            DEEPSEEK_API_KEY="sk-test",
            eval_e2e_runs_dir=runs_dir,
            badcases_path=tmp_path / "badcases.jsonl",
        )
        http_cli = _build_local_admin_transport(tmp_path) if backend == StorageBackend.LOCAL else httpx.AsyncClient(
            transport=httpx.MockTransport(lambda _r: httpx.Response(200, json={"reloaded": True}))
        )
        app = create_app(
            settings=settings,
            mcp_registry=MCPRegistry(clients={}),
            llm_factory=LLMClientFactory(settings=settings, clients={}),
            http_client=http_cli,
        )
        with TestClient(app) as client:
            cfg_get = client.get("/api/config/retrieval").json()
            cfg_put = client.put("/api/config/retrieval", json={**cfg_get, "top_k": 8}).json()
            runs_list = client.get("/api/eval/runs").json()
            run_one = client.get("/api/eval/runs/e2e_eq_1").json()
            run_404 = client.get("/api/eval/runs/missing_id")

            qa_new = client.post("/api/feedback/golden-qa", json={
                "question": "等价性测试问题", "verified_answer": "v1", "bound_docs": [],
            }).json()
            qa_id = qa_new["qa_id"]
            qa_list = client.get("/api/feedback/golden-qa").json()
            qa_patch = client.patch(f"/api/feedback/golden-qa/{qa_id}", json={"verified_answer": "v2"}).json()
            qa_del = client.delete(f"/api/feedback/golden-qa/{qa_id}").json()

        return {
            "top_k_after_put": cfg_put["top_k"],
            "runs_count": len(runs_list),
            "run_id": run_one["run_id"],
            "run_404_status": run_404.status_code,
            "qa_keys": sorted(qa_new.keys()),
            "qa_total_after_create": qa_list["total"],
            "qa_answer_after_patch": qa_patch["verified_answer"],
            "qa_deleted": qa_del["deleted"],
        }

    pg_res = exercise_backend(StorageBackend.POSTGRES)
    local_res = exercise_backend(StorageBackend.LOCAL)
    assert pg_res == local_res
    assert created_pools and all(p.closed for p in created_pools)


def test_migration_idempotency_and_local_files_intact(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """连续两次执行导入脚本，验证 PG 行数不翻倍且本地原始文件零改动。"""
    (tmp_path / "parents.json").write_text(
        json.dumps({"a.md#DOC": {"parent_id": "a.md#DOC", "doc_id": "a.md", "level": 0, "heading_path": "A", "text": "正文", "char_len": 2, "content_hash": "h1"}}),
        encoding="utf-8",
    )
    ds = tmp_path / "data_store"
    ds.mkdir()
    (ds / "retrieval_config.json").write_text(json.dumps({"top_k": 5}), encoding="utf-8")
    (ds / "golden_qa.jsonl").write_text(
        json.dumps({"qa_id": "g1", "question": "Q", "verified_answer": "A", "bound_docs": [{"doc_id": "a.md", "doc_hash": "h1"}]}) + "\n",
        encoding="utf-8",
    )
    (ds / "badcases.jsonl").write_text(
        json.dumps({"badcase_id": "b1", "status": "pending", "reason": "other", "answer": "A", "trace": {"original_query": "Q"}}) + "\n",
        encoding="utf-8",
    )
    runs = tmp_path / "llm_app" / "eval_e2e_runs"
    runs.mkdir(parents=True)
    (runs / "r1.json").write_text(json.dumps({"run_id": "r1", "status": "completed", "mode": "fast"}), encoding="utf-8")

    before_hashes = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in tmp_path.rglob("*") if p.is_file()
    }

    db = _InMemoryPGDatabase()
    monkeypatch.setattr(migrate_json_to_pg.psycopg, "connect", lambda *_a, **_kw: _InMemoryConn(db))

    r1 = migrate_json_to_pg.run_migration(dsn="postgresql://u:p@127.0.0.1:5432/doc_rag", root_dir=tmp_path)
    r2 = migrate_json_to_pg.run_migration(dsn="postgresql://u:p@127.0.0.1:5432/doc_rag", root_dir=tmp_path)
    assert r1 == r2
    assert r2["documents"] == (1, 1)
    assert r2["parent_chunks"] == (1, 1)
    assert r2["golden_qa"] == (1, 1)
    assert r2["badcases"] == (1, 1)
    assert r2["eval_reports"] == (1, 1)

    after_hashes = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in tmp_path.rglob("*") if p.is_file()
    }
    assert before_hashes == after_hashes


def test_optimistic_lock_409_and_pool_lifecycle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """验证携带旧 version 触发 409 冲突保护，以及 FastAPI 连续请求后关闭连接池无泄漏。"""
    db = _InMemoryPGDatabase()
    pools: list[_InMemoryPool] = []

    def fake_pool_factory(**_kwargs: Any) -> _InMemoryPool:
        pool = _InMemoryPool(db)
        pools.append(pool)
        return pool

    monkeypatch.setattr(pg_pool_module, "ConnectionPool", fake_pool_factory)

    settings = LLMAppSettings(
        STORAGE_BACKEND=StorageBackend.POSTGRES,
        DATABASE_URL="postgresql://u:p@127.0.0.1:5432/doc_rag",
        DEEPSEEK_API_KEY="sk-test",
        eval_e2e_runs_dir=tmp_path / "runs",
        badcases_path=tmp_path / "badcases.jsonl",
    )
    app = create_app(
        settings=settings,
        mcp_registry=MCPRegistry(clients={}),
        llm_factory=LLMClientFactory(settings=settings, clients={}),
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(lambda _r: httpx.Response(200, json={"ok": True}))),
    )

    with TestClient(app) as client:
        created = client.post("/api/feedback/golden-qa", json={
            "question": "乐观锁问题", "verified_answer": "v1", "bound_docs": [],
        }).json()
        qa_id = created["qa_id"]
        assert created["version"] == 1

        ok_resp = client.patch(f"/api/feedback/golden-qa/{qa_id}", json={
            "verified_answer": "v2", "expected_version": 1,
        })
        assert ok_resp.status_code == 200
        assert ok_resp.json()["version"] == 2

        conflict_resp = client.patch(f"/api/feedback/golden-qa/{qa_id}", json={
            "verified_answer": "stale_write", "expected_version": 1,
        })
        assert conflict_resp.status_code == 409
        assert conflict_resp.json()["code"] == "optimistic_lock_conflict"

        listed = client.get("/api/feedback/golden-qa").json()
        assert listed["items"][0]["verified_answer"] == "v2"
        assert listed["items"][0]["version"] == 2

    assert len(pools) == 1
    assert pools[0].closed is True
