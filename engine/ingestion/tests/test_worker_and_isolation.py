"""Per-Doc QA 隔离、静默窗与目录过滤、PG 咨询锁及 IngestionWorker 单元测试。"""
from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path
import time
from typing import Any, Iterator

import httpx
import pytest

from engine.ingestion import cli, worker as worker_mod
from engine.ingestion.chunker import MarkdownDocChunker
from engine.ingestion.config import ARCHIVE_DIR_NAME, EXIT_OK, STAGING_DIR_NAME, IngestionSettings
from engine.ingestion.draft_processor import DraftProcessor
from engine.ingestion.pg_store import PostgresIngestionStore
from engine.ingestion.pgvector_writer import PgVectorIndexWriter
from engine.ingestion.qa_checker import MarkdownIngestionQAChecker
from engine.ingestion.review_agent import RestrictedDocumentReviewAgent
from engine.ingestion.schemas import DraftStatus, IngestionRunStatus
from engine.ingestion.sync_service import IncrementalSyncService
from engine.ingestion.tests.conftest import InMemoryIngestionStore, MockVectorIndexWriter
from engine.ingestion.tests.test_draft_processor import _DraftFakePool
from engine.ingestion.tests.test_pgvector_writer import _StubLocalEmbedder


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_windows_single_thread_guard_present_in_entrypoints() -> None:
    for mod in (cli, worker_mod):
        src = Path(mod.__file__).read_text(encoding="utf-8")
        assert 'OMP_NUM_THREADS", "1"' in src
        assert 'MKL_NUM_THREADS", "1"' in src
        assert 'OPENBLAS_NUM_THREADS", "1"' in src
        assert 'TOKENIZERS_PARALLELISM", "false"' in src
        assert 'KMP_DUPLICATE_LIB_OK", "TRUE"' in src


def test_per_doc_qa_isolation_skips_bad_doc_and_syncs_valid_doc(tmp_path: Path) -> None:
    _write(tmp_path, ) if False else None
    _write(tmp_path / "good.md", "# 正常文档\n\n## 规则\n完整有效的规则正文。\n")
    _write(tmp_path / "bad.md", "# 异常文档\n\n### 跳级标题\n缺了 H2 导致跳级。\n")
    _write(tmp_path / STAGING_DIR_NAME / "draft1" / "staged.md", "# 暂存文档\n\n不应被扫描。\n")
    _write(tmp_path / ARCHIVE_DIR_NAME / "old" / "archived.md", "# 归档文档\n\n不应被扫描。\n")

    store = InMemoryIngestionStore()
    vec = MockVectorIndexWriter()
    service = IncrementalSyncService(
        chunker=MarkdownDocChunker(),
        qa_checker=MarkdownIngestionQAChecker(source_dir=tmp_path),
        store=store,
        vector_writer=vec,
        settings=IngestionSettings(source_dir=tmp_path, INGESTION_PER_DOC_ISOLATE=True),
    )

    summary = service.sync(source_dir=tmp_path)
    assert summary.status == IngestionRunStatus.COMPLETED
    assert summary.diff.added == ["good.md"]
    assert "good.md" in vec.chunks_by_doc
    assert "bad.md" not in vec.chunks_by_doc
    assert len(summary.skipped_docs) == 1
    assert summary.skipped_docs[0]["doc_id"] == "bad.md"
    assert store.runs[summary.run_id].skipped_docs[0]["doc_id"] == "bad.md"


def test_quiet_window_skips_recent_file_without_false_delete(tmp_path: Path) -> None:
    file_path = tmp_path / "active.md"
    _write(file_path, "# 活跃文档\n\n## 正文\n第一版。\n")
    old_time = time.time() - 10.0
    os.utime(file_path, (old_time, old_time))

    store = InMemoryIngestionStore()
    vec = MockVectorIndexWriter()
    service = IncrementalSyncService(
        chunker=MarkdownDocChunker(),
        qa_checker=MarkdownIngestionQAChecker(source_dir=tmp_path),
        store=store,
        vector_writer=vec,
        settings=IngestionSettings(source_dir=tmp_path),
    )
    first = service.sync(source_dir=tmp_path, quiet_sec=3.0)
    assert first.diff.added == ["active.md"]

    _write(file_path, "# 活跃文档\n\n## 正文\n刚写入一半。\n")
    second = service.sync(source_dir=tmp_path, quiet_sec=3.0)
    assert second.diff.modified == []
    assert second.diff.deleted == []


def test_advisory_lock_busy_skips_sync_cleanly(tmp_path: Path) -> None:
    _write(tmp_path / "doc.md", "# 标题\n\n## 节\n正文。\n")
    executed: list[str] = []

    class _LockPool:
        @contextmanager
        def connection(self) -> Iterator[Any]:
            class _Conn:
                def __enter__(self) -> _Conn:
                    return self

                def __exit__(self, *args: object) -> None:
                    return None

                def cursor(self) -> Any:
                    class _Cur:
                        def __enter__(self) -> _Cur:
                            return self

                        def __exit__(self, *args: object) -> None:
                            return None

                        def execute(self, sql: str, params: Any = None) -> None:
                            executed.append(sql.strip())

                        def fetchone(self) -> tuple[bool]:
                            return (False,)

                    return _Cur()

            yield _Conn()

    pg_store = PostgresIngestionStore(pg_pool=_LockPool())
    service = IncrementalSyncService(
        chunker=MarkdownDocChunker(),
        qa_checker=MarkdownIngestionQAChecker(source_dir=tmp_path),
        store=pg_store,
        vector_writer=MockVectorIndexWriter(),
        settings=IngestionSettings(source_dir=tmp_path),
    )
    summary = service.sync(source_dir=tmp_path)
    assert summary.status == IngestionRunStatus.SKIPPED
    assert summary.error_message == "advisory_lock_busy"
    assert any("pg_try_advisory_lock" in q for q in executed)
    assert not any("pg_advisory_unlock" in q for q in executed)


def test_worker_tick_processes_drafts_and_warns_when_reload_offline(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    src_md = tmp_path / "hero.md"
    _write(src_md, "# 英雄系统\n\n## 技能\n释放大招。\n")

    pool = _DraftFakePool()
    settings = IngestionSettings(source_dir=data_dir, AUTO_APPROVE_LOW_RISK=True)
    writer = PgVectorIndexWriter(embedding_provider=_StubLocalEmbedder(), pg_pool=pool)
    offline_http = httpx.Client(
        transport=httpx.MockTransport(
            lambda req: (_ for _ in ()).throw(httpx.ConnectError("8790 down", request=req))
        )
    )
    processor = DraftProcessor(
        chunker=MarkdownDocChunker(),
        qa_checker=MarkdownIngestionQAChecker(source_dir=data_dir),
        review_agent=RestrictedDocumentReviewAgent(settings=settings),
        pgvector_writer=writer,
        settings=settings,
        pg_pool=pool,
        http_client=offline_http,
    )
    sync_service = IncrementalSyncService(
        chunker=MarkdownDocChunker(),
        qa_checker=MarkdownIngestionQAChecker(source_dir=data_dir),
        store=InMemoryIngestionStore(),
        vector_writer=MockVectorIndexWriter(),
        settings=settings,
    )
    draft = processor.create_uploaded_draft(src_md, doc_id="hero.md")
    w = worker_mod.IngestionWorker(settings, processor, sync_service, http_client=offline_http)

    tick1 = w.tick(force_dir_scan=False)
    assert tick1["drafts"]["uploaded"] == 1
    assert processor.get_draft(draft.draft_id).status == DraftStatus.APPROVED  # type: ignore[union-attr]

    tick2 = w.tick(force_dir_scan=True)
    assert tick2["drafts"]["approved"] == 1
    assert processor.get_draft(draft.draft_id).status == DraftStatus.INDEXED  # type: ignore[union-attr]
    assert tick2["sync"].status == IngestionRunStatus.COMPLETED


def test_cli_namespace_and_per_doc_isolate_flags(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "")
    _write(tmp_path / "ok.md", "# 标题\n\n## 节\n有效内容。\n")
    code = cli.main(
        [
            "--source-dir", str(tmp_path),
            "--dry-run",
            "--vector-backend", "pgvector",
            "--namespace", "exp_bge_small",
            "--per-doc-isolate",
        ]
    )
    assert code == EXIT_OK
