"""IncrementalSyncService 与 CLI 端到端测试（tmp_path 真实 Markdown + Mock PG/Vector）。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from engine.ingestion import cli
from engine.ingestion.chunker import MarkdownDocChunker
from engine.ingestion.config import EXIT_ERROR, EXIT_OK, EXIT_QA_FAILED, IngestionSettings
from engine.ingestion.exceptions import VectorIndexWriteError
from engine.ingestion.qa_checker import MarkdownIngestionQAChecker
from engine.ingestion.schemas import IngestionRunStatus
from engine.ingestion.sync_service import IncrementalSyncService
from engine.ingestion.tests.conftest import (
    InMemoryGoldenQA,
    InMemoryIngestionStore,
    MockVectorIndexWriter,
)


def _write_md(directory: Path, rel_path: str, content: str) -> Path:
    target = directory / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return target


def _build_service(
    source_dir: Path,
    store: InMemoryIngestionStore | None,
    vector_writer: MockVectorIndexWriter,
) -> IncrementalSyncService:
    return IncrementalSyncService(
        chunker=MarkdownDocChunker(),
        qa_checker=MarkdownIngestionQAChecker(source_dir=source_dir),
        store=store,
        vector_writer=vector_writer,
        settings=IngestionSettings(source_dir=source_dir),
    )


def test_incremental_sync_add_modify_delete_idempotent_and_stale(tmp_path: Path) -> None:
    _write_md(tmp_path, "a.md", "# 系统A\n\n## 机制\n第一版说明。\n")
    _write_md(tmp_path, "b.md", "# 系统B\n\n## 数值\n旧版数值。\n")

    store = InMemoryIngestionStore(
        golden_qas=[
            InMemoryGoldenQA("qa_a", source_doc_id="a.md"),
            InMemoryGoldenQA("qa_b", linked_doc_ids=["b.md"]),
            InMemoryGoldenQA("qa_c", source_doc_id="c.md"),
        ]
    )
    vector_writer = MockVectorIndexWriter()
    service = _build_service(tmp_path, store, vector_writer)

    sum1 = service.sync(source_dir=tmp_path)
    assert sum1.status == IngestionRunStatus.COMPLETED
    assert sum1.diff.added == ["a.md", "b.md"]
    assert sum1.stale_qa_marked == 0
    assert set(vector_writer.chunks_by_doc.keys()) == {"a.md", "b.md"}

    sum2 = service.sync(source_dir=tmp_path)
    assert sum2.status == IngestionRunStatus.COMPLETED
    assert sum2.diff.added == []
    assert sum2.diff.modified == []
    assert sum2.diff.deleted == []
    assert sum2.diff.unchanged == ["a.md", "b.md"]
    assert store.apply_calls == 1

    _write_md(tmp_path, "a.md", "# 系统A\n\n## 机制\n第二版说明，新增玩法。\n")
    (tmp_path / "b.md").unlink()
    _write_md(tmp_path, "c.md", "# 系统C\n\n## 简介\n全新模块。\n")

    sum3 = service.sync(source_dir=tmp_path)
    assert sum3.status == IngestionRunStatus.COMPLETED
    assert sum3.diff.added == ["c.md"]
    assert sum3.diff.modified == ["a.md"]
    assert sum3.diff.deleted == ["b.md"]
    assert sum3.stale_qa_marked == 2
    assert store.golden_qas["qa_a"].is_stale is True
    assert store.golden_qas["qa_a"].status == "stale"
    assert store.golden_qas["qa_b"].is_stale is True
    assert store.golden_qas["qa_c"].is_stale is False
    assert set(vector_writer.chunks_by_doc.keys()) == {"a.md", "c.md"}


def test_qa_gate_blocks_before_pg_and_vector_writes(tmp_path: Path) -> None:
    _write_md(tmp_path, "broken.md", "# 标题\n\n坏链接：[不存在](./ghost.md)\n")
    store = InMemoryIngestionStore()
    vector_writer = MockVectorIndexWriter()
    service = _build_service(tmp_path, store, vector_writer)

    summary = service.sync(source_dir=tmp_path)
    assert summary.status == IngestionRunStatus.QA_FAILED
    assert summary.qa_report.passed is False
    assert summary.qa_report.error_count >= 1
    assert store.apply_calls == 0
    assert vector_writer.upsert_calls == []
    assert store.runs[summary.run_id].status == IngestionRunStatus.QA_FAILED


def test_vector_failure_triggers_compensation_rollback_and_idempotent_rerun(tmp_path: Path) -> None:
    _write_md(tmp_path, "a.md", "# 文档A\n\n## 节1\n初始内容。\n")
    store = InMemoryIngestionStore(
        golden_qas=[InMemoryGoldenQA("qa_a", source_doc_id="a.md")]
    )
    vector_writer = MockVectorIndexWriter()
    service = _build_service(tmp_path, store, vector_writer)
    service.sync(source_dir=tmp_path)
    orig_hash = store.documents["a.md"].document.doc_hash
    orig_vec_text = vector_writer.chunks_by_doc["a.md"][0].content

    _write_md(tmp_path, "a.md", "# 文档A\n\n## 节1\n修改后的内容。\n")
    _write_md(tmp_path, "b.md", "# 文档B\n\n## 节1\n新增文档B。\n")
    vector_writer.fail_on_doc_id = "a.md"

    with pytest.raises(VectorIndexWriteError) as exc_info:
        service.sync(source_dir=tmp_path)
    assert exc_info.value.rolled_back is True
    assert store.rollback_calls == 1
    assert "b.md" not in store.documents
    assert store.documents["a.md"].document.doc_hash == orig_hash
    assert store.golden_qas["qa_a"].is_stale is False
    assert "b.md" not in vector_writer.chunks_by_doc
    assert vector_writer.chunks_by_doc["a.md"][0].content == orig_vec_text

    vector_writer.fail_on_doc_id = None
    rerun = service.sync(source_dir=tmp_path)
    assert rerun.status == IngestionRunStatus.COMPLETED
    assert rerun.diff.added == ["b.md"]
    assert rerun.diff.modified == ["a.md"]
    assert rerun.stale_qa_marked == 1
    assert set(vector_writer.chunks_by_doc.keys()) == {"a.md", "b.md"}


def test_cli_qa_only_and_dry_run(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "")
    _write_md(tmp_path, "ok.md", "# 正常文档\n\n## 小节\n有效正文。\n")

    code_qa = cli.main(["--source-dir", str(tmp_path), "--qa-only"])
    assert code_qa == EXIT_OK
    out_qa = json.loads(capsys.readouterr().out)
    assert out_qa["qa_only"] is True
    assert out_qa["qa_report"]["passed"] is True

    code_dry = cli.main(["--source-dir", str(tmp_path), "--dry-run"])
    assert code_dry == EXIT_OK
    out_dry = json.loads(capsys.readouterr().out)
    assert out_dry["dry_run"] is True
    assert out_dry["diff"]["added"] == ["ok.md"]

    _write_md(tmp_path, "bad.md", "## 无H1标题\n\n正文。\n")
    code_fail = cli.main(["--source-dir", str(tmp_path), "--qa-only"])
    assert code_fail == EXIT_QA_FAILED
    out_fail = json.loads(capsys.readouterr().out)
    assert out_fail["status"] == "qa_failed"

    missing_dir = tmp_path / "does_not_exist"
    assert cli.main(["--source-dir", str(missing_dir), "--qa-only"]) == EXIT_ERROR
