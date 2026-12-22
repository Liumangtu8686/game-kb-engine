"""DraftProcessor 5 态工作流、.docx 清洗、标注继承与线上归档删除单元测试。"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator
import zipfile

import httpx

from engine.ingestion.chunker import MarkdownDocChunker, compute_content_hash
from engine.ingestion.config import IngestionSettings
from engine.ingestion.draft_processor import DraftProcessor
from engine.ingestion.pgvector_writer import PgVectorIndexWriter
from engine.ingestion.qa_checker import MarkdownIngestionQAChecker
from engine.ingestion.review_agent import RestrictedDocumentReviewAgent
from engine.ingestion.schemas import DraftStatus
from engine.ingestion.tests.test_pgvector_writer import _StubLocalEmbedder


class _DraftFakeCursor:
    def __init__(self, state: dict[str, Any]) -> None:
        self._state = state
        self._rows: list[tuple[Any, ...]] = []

    def __enter__(self) -> _DraftFakeCursor:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def execute(self, sql: str, params: Any = None) -> None:
        handlers = (
            ("INSERT INTO ingestion_drafts", self._handle_insert_draft),
            ("UPDATE ingestion_drafts", self._handle_update_draft),
            ("UPDATE chunk_annotations", self._handle_update_annotation),
            ("DELETE FROM child_chunks", self._handle_delete_child_chunks),
            ("DELETE FROM documents", self._handle_delete_docs),
            ("UPDATE golden_qa", self._handle_mark_stale),
            ("UPDATE kb_state", self._handle_bump_kb),
            ("INSERT INTO documents", self._handle_insert_doc),
        )
        for prefix, fn in handlers:
            if prefix in sql:
                fn(params)
                return
        self._handle_select(sql, params)

    def _handle_select(self, sql: str, params: Any) -> None:
        if "SELECT draft_id" in sql and "WHERE draft_id" in sql:
            rec = self._state["drafts"].get(params[0])
            self._rows = [rec] if rec else []
            return
        if "SELECT draft_id" in sql and "ANY(%s)" in sql:
            allowed = set(params[0])
            self._rows = [r for r in self._state["drafts"].values() if r[4] in allowed]
            return
        if "FROM chunk_annotations" in sql:
            self._handle_select_annotations(sql, params)

    def _handle_delete_child_chunks(self, params: tuple[Any, ...]) -> None:
        ns, did = params
        self._state["child_chunks"] = [r for r in self._state["child_chunks"] if not (r[1] == ns and r[2] == did)]

    def _handle_delete_docs(self, params: tuple[Any, ...]) -> None:
        self._state["documents"].pop(params[0][0], None)

    def _handle_mark_stale(self, params: Any) -> None:
        self._rows = [("qa_1",)]

    def _handle_bump_kb(self, params: tuple[Any, ...]) -> None:
        self._state["kb_state"][params[0]] = self._state["kb_state"].get(params[0], 0) + 1

    def _handle_insert_doc(self, params: tuple[Any, ...]) -> None:
        self._state["documents"][params[0]] = True

    def _handle_insert_draft(self, params: tuple[Any, ...]) -> None:
        now = datetime.now(timezone.utc)
        self._state["drafts"][params[0]] = (
            params[0], params[1], params[2], params[3], params[4], params[5],
            _unbox(params[6]), _unbox(params[7]), _unbox(params[8]),
            _unbox(params[9]), _unbox(params[10]), params[11], now, now,
        )

    def _handle_update_draft(self, params: tuple[Any, ...]) -> None:
        did = params[8]
        old = self._state["drafts"][did]
        self._state["drafts"][did] = (
            old[0], old[1], old[2], old[3], params[0], params[1],
            _unbox(params[2]), _unbox(params[3]), _unbox(params[4]),
            _unbox(params[5]), _unbox(params[6]), params[7], old[12], datetime.now(timezone.utc),
        )

    def _handle_select_annotations(self, sql: str, params: tuple[Any, ...]) -> None:
        did = params[0]
        only_active = "status = 'active'" in sql
        self._rows = [
            tuple(a.values())
            for a in self._state["annotations"].values()
            if a["doc_id"] == did and (not only_active or a["status"] == "active")
        ]

    def _handle_update_annotation(self, params: tuple[Any, ...]) -> None:
        status_val, aid = params
        if aid in self._state["annotations"]:
            self._state["annotations"][aid]["status"] = status_val

    def executemany(self, sql: str, seq_params: Any) -> None:
        if "INSERT INTO child_chunks" in sql:
            self._state["child_chunks"].extend(list(seq_params))

    def fetchall(self) -> list[tuple[Any, ...]]:
        return list(self._rows)

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._rows[0] if self._rows else None


def _unbox(val: Any) -> Any:
    return val.obj if hasattr(val, "obj") else val


class _DraftFakePool:
    def __init__(self) -> None:
        self.state: dict[str, Any] = {
            "drafts": {},
            "annotations": {},
            "documents": {},
            "child_chunks": [],
            "kb_state": {"prod": 0},
        }

    @contextmanager
    def connection(self) -> Iterator[Any]:
        pool_state = self.state

        class _Conn:
            def __enter__(self) -> _Conn:
                return self

            def __exit__(self, *args: object) -> None:
                return None

            @contextmanager
            def transaction(self) -> Iterator[None]:
                yield

            def cursor(self) -> _DraftFakeCursor:
                return _DraftFakeCursor(pool_state)

        yield _Conn()


def _create_sample_docx(path: Path) -> None:
    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
        ' xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
        ' xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
        '<w:body>'
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>公会战系统</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:pStyle w:val="Heading4"/></w:pPr><w:r><w:t>基础规则</w:t></w:r></w:p>'
        '<w:p><w:r><w:t>每周六晚八点开启公会领地争夺。</w:t></w:r></w:p>'
        '<w:p><w:r><w:drawing><a:blip r:embed="rId1"/></w:drawing></w:r></w:p>'
        '</w:body></w:document>'
    )
    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/guild.png"/>'
        '</Relationships>'
    )
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("word/document.xml", doc_xml)
        zf.writestr("word/_rels/document.xml.rels", rels_xml)
        zf.writestr("word/media/guild.png", b"pngdata")


def test_draft_processor_docx_5_state_and_archive_delete(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    upload_src = tmp_path / "guild.docx"
    _create_sample_docx(upload_src)

    reload_calls: list[str] = []
    client = httpx.Client(
        transport=httpx.MockTransport(
            lambda req: reload_calls.append(req.url.path) or httpx.Response(200, json={"reloaded": True})
        )
    )
    pool = _DraftFakePool()
    settings = IngestionSettings(source_dir=data_dir, AUTO_APPROVE_LOW_RISK=False)
    writer = PgVectorIndexWriter(embedding_provider=_StubLocalEmbedder(), pg_pool=pool)
    processor = DraftProcessor(
        chunker=MarkdownDocChunker(),
        qa_checker=MarkdownIngestionQAChecker(source_dir=data_dir),
        review_agent=RestrictedDocumentReviewAgent(settings=settings),
        pgvector_writer=writer,
        settings=settings,
        pg_pool=pool,
        http_client=client,
    )

    draft = processor.create_uploaded_draft(upload_src, doc_id="guild.md", doc_metadata={"author": "策划"})
    assert draft.status == DraftStatus.UPLOADED
    reviewed = processor.process_uploaded_draft(draft)
    assert reviewed.status == DraftStatus.PENDING_REVIEW
    assert len(reviewed.image_patches) == 1

    indexed = processor.process_approved_draft(reviewed)
    assert indexed.status == DraftStatus.INDEXED
    assert (data_dir / "guild" / "guild.md").exists()
    assert (data_dir / "guild" / "images" / "guild.png").exists()
    assert not Path(draft.staging_dir).exists()
    assert pool.state["kb_state"]["prod"] == 1
    assert reload_calls == ["/admin/reload"]

    stale = processor.archive_and_delete_doc("guild.md")
    assert stale == 1
    assert not (data_dir / "guild").exists()
    assert any(p.name.startswith("guild_") for p in (data_dir / ".archive").iterdir())
    assert pool.state["kb_state"]["prod"] == 2
    assert reload_calls == ["/admin/reload", "/admin/reload"]


def test_annotation_inheritance_exact_vs_needs_reconfirm(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    md_path = tmp_path / "combat.md"
    md_path.write_text("# 战斗\n\n## 连击规则\n连击触发概率 30%。\n\n## 护盾规则\n护盾吸收伤害。\n", encoding="utf-8")

    bundle1 = MarkdownDocChunker(min_chars=5, target_chars=30).parse("combat.md", "combat.md", md_path.read_text(encoding="utf-8"))
    unchanged_sec = [p for p in bundle1.parents if "护盾规则" in p.heading_path][0]
    changed_sec = [p for p in bundle1.parents if "连击规则" in p.heading_path][0]

    pool = _DraftFakePool()
    pool.state["annotations"] = {
        "ann_keep": {
            "annotation_id": "ann_keep",
            "doc_id": "combat.md",
            "heading_path": unchanged_sec.heading_path,
            "content_hash": unchanged_sec.content_hash,
            "aliases": ["护盾"],
            "linked_db_tables": ["cfg_shield"],
            "is_ignored": False,
            "custom_notes": "",
            "status": "active",
        },
        "ann_changed": {
            "annotation_id": "ann_changed",
            "doc_id": "combat.md",
            "heading_path": changed_sec.heading_path,
            "content_hash": compute_content_hash("旧版连击内容"),
            "aliases": ["连击"],
            "linked_db_tables": ["cfg_combo"],
            "is_ignored": False,
            "custom_notes": "",
            "status": "active",
        },
    }

    settings = IngestionSettings(source_dir=data_dir, AUTO_APPROVE_LOW_RISK=True)
    writer = PgVectorIndexWriter(embedding_provider=_StubLocalEmbedder(), pg_pool=pool)
    processor = DraftProcessor(
        chunker=MarkdownDocChunker(min_chars=5, target_chars=30),
        qa_checker=MarkdownIngestionQAChecker(source_dir=data_dir),
        review_agent=RestrictedDocumentReviewAgent(settings=settings),
        pgvector_writer=writer,
        settings=settings,
        pg_pool=pool,
    )

    draft = processor.create_uploaded_draft(md_path, doc_id="combat.md")
    res = processor.process_uploaded_draft(draft)
    assert res.status == DraftStatus.APPROVED
    assert pool.state["annotations"]["ann_keep"]["status"] == "active"
    assert pool.state["annotations"]["ann_changed"]["status"] == "needs_reconfirm"
    assert res.chunk_preview_summary["inherited_annotations"] == 1
    assert res.chunk_preview_summary["reconfirm_annotations"] == 1
