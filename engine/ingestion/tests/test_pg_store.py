"""PostgresIngestionStore 单元测试（Fake psycopg_pool 校验 SQL 事务、窄字段标旧与回滚）。"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Callable, Iterator

import pytest

from engine.ingestion.chunker import MarkdownDocChunker
from engine.ingestion.exceptions import IngestionConfigError
from engine.ingestion.pg_store import PostgresIngestionStore, mask_dsn
from engine.ingestion.schemas import (
    IngestionQAReport,
    IngestionRunRecord,
    IngestionRunStatus,
)


class _FakeDB:
    """模拟 PostgreSQL 相关表状态以验证 PostgresIngestionStore SQL 语义。"""

    def __init__(self) -> None:
        self.documents: dict[str, dict[str, Any]] = {}
        self.parent_chunks: dict[str, dict[str, Any]] = {}
        self.chunk_mappings: dict[str, dict[str, Any]] = {}
        self.ingestion_runs: dict[str, dict[str, Any]] = {}
        self.golden_qa: dict[str, dict[str, Any]] = {}
        self.golden_qa_doc_links: list[tuple[str, str, str]] = []
        self.executed_sql: list[str] = []
        self.txn_count = 0


class _FakeCursor:
    def __init__(self, db: _FakeDB) -> None:
        self._db = db
        self._rows: list[tuple[Any, ...]] = []
        self._handlers: list[tuple[str, Callable[[tuple[Any, ...]], list[tuple[Any, ...]]]]] = [
            ("SELECT doc_id, rel_path, doc_hash, status, version FROM documents ORDER BY", self._q_list_docs),
            ("SELECT doc_id, parent_id, content_hash FROM parent_chunks", self._q_list_parent_hashes),
            ("SELECT doc_id, child_id, content_hash FROM chunk_mappings", self._q_list_mapping_hashes),
            ("SELECT doc_id, rel_path, doc_hash, status, version, system_module, frontmatter, updated_at FROM documents WHERE", self._q_docs_by_ids),
            ("SELECT parent_id, doc_id, level, heading_path, content, char_len, content_hash, extra_meta FROM parent_chunks WHERE", self._q_parents_by_ids),
            ("SELECT child_id, parent_id, doc_id, chunk_index, content_hash, version, extra_meta FROM chunk_mappings WHERE", self._q_mappings_by_ids),
            ("SELECT qa_id, is_stale, status, stale_reason, version FROM golden_qa", self._q_golden_qa_for_stale),
            ("UPDATE golden_qa SET is_stale = TRUE", self._u_mark_golden_qa_stale),
            ("UPDATE golden_qa SET is_stale = %s", self._u_restore_golden_qa),
            ("INSERT INTO documents", self._u_upsert_doc),
            ("DELETE FROM documents WHERE doc_id = ANY", self._d_docs),
            ("DELETE FROM chunk_mappings WHERE doc_id = %s", self._d_mappings_doc),
            ("DELETE FROM parent_chunks WHERE doc_id = %s", self._d_parents_doc),
            ("INSERT INTO parent_chunks", self._u_insert_parent),
            ("INSERT INTO chunk_mappings", self._u_insert_mapping),
            ("INSERT INTO ingestion_runs", self._u_upsert_run),
            ("UPDATE ingestion_runs", self._u_update_run_status),
        ]

    def __enter__(self) -> "_FakeCursor":
        return self

    def __exit__(self, *args: Any) -> None:
        return None

    def executemany(self, sql: str, params_seq: list[tuple[Any, ...]]) -> None:
        for params in params_seq:
            self.execute(sql, params)

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> None:
        norm = " ".join(sql.split())
        self._db.executed_sql.append(norm)
        self._rows = []
        for prefix, handler in self._handlers:
            if norm.startswith(prefix):
                self._rows = handler(params)
                return

    def fetchall(self) -> list[tuple[Any, ...]]:
        return list(self._rows)

    def _q_list_docs(self, params: tuple[Any, ...]) -> list[tuple[Any, ...]]:
        return [
            (d["doc_id"], d["rel_path"], d["doc_hash"], d["status"], d["version"])
            for _, d in sorted(self._db.documents.items())
        ]

    def _q_list_parent_hashes(self, params: tuple[Any, ...]) -> list[tuple[Any, ...]]:
        return [(p["doc_id"], p["parent_id"], p["content_hash"]) for p in self._db.parent_chunks.values()]

    def _q_list_mapping_hashes(self, params: tuple[Any, ...]) -> list[tuple[Any, ...]]:
        return [(m["doc_id"], m["child_id"], m["content_hash"]) for m in self._db.chunk_mappings.values()]

    def _q_docs_by_ids(self, params: tuple[Any, ...]) -> list[tuple[Any, ...]]:
        ids = set(params[0])
        return [
            (
                d["doc_id"], d["rel_path"], d["doc_hash"], d["status"],
                d["version"], d["system_module"], d["frontmatter"], d["updated_at"],
            )
            for did, d in self._db.documents.items()
            if did in ids
        ]

    def _q_parents_by_ids(self, params: tuple[Any, ...]) -> list[tuple[Any, ...]]:
        ids = set(params[0])
        return [
            (
                p["parent_id"], p["doc_id"], p["level"], p["heading_path"],
                p["content"], p["char_len"], p["content_hash"], p["extra_meta"],
            )
            for p in self._db.parent_chunks.values()
            if p["doc_id"] in ids
        ]

    def _q_mappings_by_ids(self, params: tuple[Any, ...]) -> list[tuple[Any, ...]]:
        ids = set(params[0])
        return [
            (
                m["child_id"], m["parent_id"], m["doc_id"], m["chunk_index"],
                m["content_hash"], m["version"], m["extra_meta"],
            )
            for m in self._db.chunk_mappings.values()
            if m["doc_id"] in ids
        ]

    def _matching_stale_qas(self, changed: set[str]) -> list[dict[str, Any]]:
        linked_qas = {qa_id for qa_id, did, _ in self._db.golden_qa_doc_links if did in changed}
        return [
            qa for qa in self._db.golden_qa.values()
            if not qa["is_stale"] and (qa["source_doc_id"] in changed or qa["qa_id"] in linked_qas)
        ]

    def _q_golden_qa_for_stale(self, params: tuple[Any, ...]) -> list[tuple[Any, ...]]:
        return [
            (qa["qa_id"], qa["is_stale"], qa["status"], qa["stale_reason"], qa["version"])
            for qa in self._matching_stale_qas(set(params[0]))
        ]

    def _u_mark_golden_qa_stale(self, params: tuple[Any, ...]) -> list[tuple[Any, ...]]:
        reason = params[0]
        updated_ids: list[tuple[str]] = []
        for qa in self._matching_stale_qas(set(params[1])):
            qa["is_stale"] = True
            if qa["status"] == "active":
                qa["status"] = "stale"
            if not qa["stale_reason"]:
                qa["stale_reason"] = reason
            qa["version"] += 1
            updated_ids.append((qa["qa_id"],))
        return updated_ids

    def _u_restore_golden_qa(self, params: tuple[Any, ...]) -> list[tuple[Any, ...]]:
        is_stale, status, reason, version, qa_id = params
        qa = self._db.golden_qa[qa_id]
        qa["is_stale"] = is_stale
        qa["status"] = status
        qa["stale_reason"] = reason
        qa["version"] = version
        return []

    def _u_upsert_doc(self, params: tuple[Any, ...]) -> list[tuple[Any, ...]]:
        doc_id, rel_path, doc_hash, status, version, sys_mod, fm_jsonb = params
        self._db.documents[doc_id] = {
            "doc_id": doc_id,
            "rel_path": rel_path,
            "doc_hash": doc_hash,
            "status": status,
            "version": version,
            "system_module": sys_mod,
            "frontmatter": dict(fm_jsonb.obj),
            "updated_at": datetime.now(timezone.utc),
        }
        return []

    def _d_docs(self, params: tuple[Any, ...]) -> list[tuple[Any, ...]]:
        ids = set(params[0])
        for did in ids:
            self._db.documents.pop(did, None)
        self._db.chunk_mappings = {k: v for k, v in self._db.chunk_mappings.items() if v["doc_id"] not in ids}
        self._db.parent_chunks = {k: v for k, v in self._db.parent_chunks.items() if v["doc_id"] not in ids}
        return []

    def _d_mappings_doc(self, params: tuple[Any, ...]) -> list[tuple[Any, ...]]:
        self._db.chunk_mappings = {k: v for k, v in self._db.chunk_mappings.items() if v["doc_id"] != params[0]}
        return []

    def _d_parents_doc(self, params: tuple[Any, ...]) -> list[tuple[Any, ...]]:
        self._db.parent_chunks = {k: v for k, v in self._db.parent_chunks.items() if v["doc_id"] != params[0]}
        return []

    def _u_insert_parent(self, params: tuple[Any, ...]) -> list[tuple[Any, ...]]:
        pid, did, lv, hp, content, clen, chash, meta_jsonb = params
        self._db.parent_chunks[pid] = {
            "parent_id": pid, "doc_id": did, "level": lv, "heading_path": hp,
            "content": content, "char_len": clen, "content_hash": chash, "extra_meta": dict(meta_jsonb.obj),
        }
        return []

    def _u_insert_mapping(self, params: tuple[Any, ...]) -> list[tuple[Any, ...]]:
        cid, pid, did, idx, chash, ver, meta_jsonb = params
        self._db.chunk_mappings[cid] = {
            "child_id": cid, "parent_id": pid, "doc_id": did, "chunk_index": idx,
            "content_hash": chash, "version": ver, "extra_meta": dict(meta_jsonb.obj),
        }
        return []

    def _u_upsert_run(self, params: tuple[Any, ...]) -> list[tuple[Any, ...]]:
        run_id, status, add_c, upd_c, del_c, qa_jsonb, err_msg, started_at, finished_at = params
        self._db.ingestion_runs[run_id] = {
            "run_id": run_id, "status": status, "docs_added": add_c, "docs_updated": upd_c,
            "docs_deleted": del_c, "qa_report_json": dict(qa_jsonb.obj),
            "error_message": err_msg, "started_at": started_at, "finished_at": finished_at,
        }
        return []

    def _u_update_run_status(self, params: tuple[Any, ...]) -> list[tuple[Any, ...]]:
        status, err_msg, finished_at, run_id = params
        run = self._db.ingestion_runs[run_id]
        run["status"] = status
        run["error_message"] = err_msg
        run["finished_at"] = finished_at
        return []


class _FakeConn:
    def __init__(self, db: _FakeDB) -> None:
        self._db = db

    @contextmanager
    def transaction(self) -> Iterator[None]:
        self._db.txn_count += 1
        yield

    def cursor(self) -> _FakeCursor:
        return _FakeCursor(self._db)


class _FakePool:
    def __init__(self, db: _FakeDB) -> None:
        self._db = db

    @contextmanager
    def connection(self) -> Iterator[_FakeConn]:
        yield _FakeConn(self._db)


def _seed_db_with_qas() -> _FakeDB:
    db = _FakeDB()
    db.golden_qa = {
        "qa_1": {
            "qa_id": "qa_1", "question": "旧问题1", "verified_answer": "旧答案1",
            "source_doc_id": "a.md", "is_stale": False, "status": "active",
            "stale_reason": "", "version": 1,
        },
        "qa_2": {
            "qa_id": "qa_2", "question": "多文档问题2", "verified_answer": "多文档答案2",
            "source_doc_id": "other.md", "is_stale": False, "status": "active",
            "stale_reason": "", "version": 2,
        },
        "qa_archived": {
            "qa_id": "qa_archived", "question": "归档问题", "verified_answer": "归档答案",
            "source_doc_id": "a.md", "is_stale": False, "status": "archived",
            "stale_reason": "manual_archive", "version": 3,
        },
        "qa_untouched": {
            "qa_id": "qa_untouched", "question": "无关文档问题", "verified_answer": "无关答案",
            "source_doc_id": "c.md", "is_stale": False, "status": "active",
            "stale_reason": "", "version": 1,
        },
    }
    db.golden_qa_doc_links = [("qa_2", "b.md", "old_hash")]
    return db


def _make_run(run_id: str, added: int = 0, updated: int = 0, deleted: int = 0) -> IngestionRunRecord:
    return IngestionRunRecord(
        run_id=run_id,
        status=IngestionRunStatus.RUNNING,
        docs_added=added,
        docs_updated=updated,
        docs_deleted=deleted,
        qa_report=IngestionQAReport(passed=True, total_docs=max(1, added + updated)),
        started_at=datetime.now(timezone.utc),
    )


def test_mask_dsn_and_empty_dsn_error() -> None:
    assert mask_dsn("postgresql://postgres:secret123@127.0.0.1:5432/rag") == (
        "postgresql://postgres:***@127.0.0.1:5432/rag"
    )
    with pytest.raises(IngestionConfigError):
        PostgresIngestionStore(dsn="")


def test_pg_store_apply_sync_and_golden_qa_narrow_stale_mark() -> None:
    db = _seed_db_with_qas()
    store = PostgresIngestionStore(pg_pool=_FakePool(db))
    chunker = MarkdownDocChunker()
    b_a1 = chunker.parse("a.md", "a.md", "# A\n\n## S1\n第一版。\n")
    b_b1 = chunker.parse("b.md", "b.md", "# B\n\n## S1\nB第一版。\n")

    snap1 = store.apply_sync(_make_run("ing_1", added=2), [b_a1, b_b1], [], [])
    store.mark_run_status("ing_1", IngestionRunStatus.COMPLETED)
    assert snap1.stale_qa_count == 0
    assert set(store.list_active_documents().keys()) == {"a.md", "b.md"}

    b_a2 = chunker.parse("a.md", "a.md", "# A\n\n## S1\n第二版更新。\n")
    b_new = chunker.parse("new.md", "new.md", "# New\n\n## S1\n新增。\n")
    snap2 = store.apply_sync(
        _make_run("ing_2", added=1, updated=1, deleted=1),
        [b_a2, b_new],
        ["b.md"],
        ["a.md", "b.md"],
    )

    assert snap2.stale_qa_count == 3
    assert db.golden_qa["qa_1"]["is_stale"] is True
    assert db.golden_qa["qa_1"]["status"] == "stale"
    assert db.golden_qa["qa_1"]["stale_reason"] == "source_doc_changed"
    assert db.golden_qa["qa_1"]["version"] == 2
    assert db.golden_qa["qa_1"]["question"] == "旧问题1"
    assert db.golden_qa["qa_2"]["is_stale"] is True
    assert db.golden_qa["qa_archived"]["status"] == "archived"
    assert db.golden_qa["qa_archived"]["stale_reason"] == "manual_archive"
    assert db.golden_qa["qa_untouched"]["is_stale"] is False


def test_pg_store_rollback_restores_docs_and_golden_qa() -> None:
    db = _seed_db_with_qas()
    store = PostgresIngestionStore(pg_pool=_FakePool(db))
    chunker = MarkdownDocChunker()
    b_a1 = chunker.parse("a.md", "a.md", "# A\n\n## S1\n第一版。\n")
    b_b1 = chunker.parse("b.md", "b.md", "# B\n\n## S1\nB第一版。\n")
    store.apply_sync(_make_run("ing_1", added=2), [b_a1, b_b1], [], [])

    b_a2 = chunker.parse("a.md", "a.md", "# A\n\n## S1\n第二版更新。\n")
    b_new = chunker.parse("new.md", "new.md", "# New\n\n## S1\n新增。\n")
    snap2 = store.apply_sync(
        _make_run("ing_2", added=1, updated=1, deleted=1),
        [b_a2, b_new],
        ["b.md"],
        ["a.md", "b.md"],
    )
    assert "new.md" in db.documents and "b.md" not in db.documents

    store.rollback_sync("ing_2", snap2, ["new.md"], "vector write failed")
    assert set(db.documents.keys()) == {"a.md", "b.md"}
    assert db.documents["a.md"]["doc_hash"] == b_a1.document.doc_hash
    assert db.golden_qa["qa_1"]["is_stale"] is False
    assert db.golden_qa["qa_1"]["status"] == "active"
    assert db.golden_qa["qa_1"]["version"] == 1
    assert db.ingestion_runs["ing_2"]["status"] == "rolled_back"
