"""Stage B1 文档清洗与切块审核工作台全面单测（隔离红线、路由行数、切块指令与哈希继承）。"""
from __future__ import annotations

import ast
from contextlib import contextmanager
from datetime import datetime, timezone
import io
from pathlib import Path
from typing import Any, Iterator
import zipfile

from fastapi.testclient import TestClient
import httpx
import pytest

from engine.config import DraftStatus, LLMAppSettings, StorageBackend
from apps.workbench.ingestion_workbench.local_draft_store import LocalDraftWorkbenchStore
from apps.workbench.ingestion_workbench.pg_draft_store import PostgresDraftWorkbenchStore
from apps.workbench.ingestion_workbench.preview_chunker import (
    apply_image_patches_to_markdown,
    preview_chunk_markdown,
)
from apps.workbench.ingestion_workbench.schemas import (
    ChunkAnnotationInput,
    ImagePatchItem,
    IngestionRunItem,
    OnlineDocSummary,
)
from engine.llm.factory import LLMClientFactory
from apps.workbench.main import create_app
from engine.mcp_client.registry import MCPRegistry

_FORBIDDEN_IMPORTS = frozenset(
    {
        "ingestion",
        "retrieval_mcp",
        "rag_core",
        "chunker",
        "cleaner",
        "chromadb",
        "sentence_transformers",
        "rank_bm25",
        "jieba",
    }
)
_FORBIDDEN_IMPORT_PREFIXES = ("engine.retrieval", "engine.ingestion", "engine.db_mcp")


def _sample_markdown() -> str:
    return (
        "---\n"
        "title: 一键募兵\n"
        "version: v0.0.1\n"
        "---\n\n"
        "# v0.0.2 一键募兵功能\n\n"
        "## 文档修改记录表\n"
        "<!-- chunk:ignore -->\n"
        "修改历史：2026-12-14 初版方案。\n\n"
        "## 1. 功能规则与消耗\n"
        "为提升玩家体验，新增一键征募全局功能。\n\n"
        "![募兵弹窗](images/recruit.png)\n"
        "> 待看图补充\n\n"
        "## 2. 边界与异常提示\n"
        "资源不足时弹出提示框。\n\n"
        "<!-- chunk:split -->\n\n"
        "兵营容量达到上限时按优先级补充。\n"
    )


def _make_zip_bytes(md_name: str, md_text: str, extra_files: dict[str, bytes] | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(md_name, md_text.encode("utf-8"))
        for rel, data in (extra_files or {}).items():
            zf.writestr(rel, data)
    return buf.getvalue()


def _build_test_client(tmp_path: Path, mock_8790_handler: Any = None) -> tuple[TestClient, LLMAppSettings]:
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    settings = LLMAppSettings(
        STORAGE_BACKEND=StorageBackend.LOCAL,
        eval_e2e_runs_dir=tmp_path / "runs",
        badcases_path=tmp_path / "badcases.jsonl",
        workbench_state_path=tmp_path / "workbench_state.json",
        INGESTION_SOURCE_DIR=data_dir,
        RETRIEVAL_MCP_URL="http://127.0.0.1:8790",
    )

    def _default_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            return httpx.Response(
                200,
                json={
                    "status": "ok",
                    "vector_backend": "pgvector",
                    "loaded_revision": 42,
                    "embedding_model": "BAAI/bge-m3",
                    "doc_count": 7,
                    "chunk_count": 58,
                },
            )
        return httpx.Response(200, json={"items": [], "total": 0})

    http_client = httpx.AsyncClient(
        transport=httpx.MockTransport(mock_8790_handler or _default_handler),
        trust_env=False,
    )
    app = create_app(
        settings=settings,
        mcp_registry=MCPRegistry(clients={}),
        llm_factory=LLMClientFactory(settings=settings, clients={}),
        http_client=http_client,
    )
    return TestClient(app), settings


def test_preview_chunker_directives_and_captions() -> None:
    md_text = _sample_markdown()
    tree = preview_chunk_markdown("recruit.md", md_text)
    assert tree.parent_count == 3
    assert tree.ignored_parent_count == 1
    assert tree.uncaptioned_image_count == 1
    assert tree.parents[0].is_ignored is True
    assert all(c.is_ignored for c in tree.parents[0].children)
    # Section 2 has <!-- chunk:split --> producing 2 child chunks
    assert len(tree.parents[2].children) == 2

    patched = apply_image_patches_to_markdown(
        md_text,
        [ImagePatchItem(image="images/recruit.png", alt="募兵弹窗", caption="图示说明（图中数值为示例）：展示粮食消耗。")],
    )
    assert "待看图补充" not in patched
    assert "> 图示说明（图中数值为示例）：展示粮食消耗。" in patched


def test_preview_chunker_merge_next() -> None:
    md_text = (
        "# 主标题\n\n"
        "## 第一节\n"
        "<!-- chunk:merge-next -->\n"
        "内容A。\n\n"
        "## 第二节\n"
        "内容B。\n"
    )
    tree = preview_chunk_markdown("merge_test.md", md_text)
    assert tree.parent_count == 1
    assert "第一节 + 第二节" in tree.parents[0].content
    assert "内容A" in tree.parents[0].content
    assert "内容B" in tree.parents[0].content


def test_upload_preview_approve_and_assets(tmp_path: Path) -> None:
    client, settings = _build_test_client(tmp_path)
    with client:
        h_resp = client.get("/health")
        assert h_resp.status_code == 200
        assert h_resp.json()["vector_backend"] == "pgvector"
        assert h_resp.json()["loaded_revision"] == 42
        assert h_resp.json()["retrieval_online"] is True

        zip_bytes = _make_zip_bytes(
            "recruit.md",
            _sample_markdown(),
            {"images/recruit.png": b"\x89PNG\r\n\x1a\nfake-png"},
        )
        up_resp = client.post(
            "/api/ingestion/drafts/upload",
            files={"file": ("recruit.zip", zip_bytes, "application/zip")},
        )
        assert up_resp.status_code == 200
        draft_id = up_resp.json()["draft"]["draft_id"]

        detail = client.get(f"/api/ingestion/drafts/{draft_id}").json()
        assert "images/recruit.png" in detail["asset_paths"]
        assert len(detail["chunk_tree"]["parents"]) == 3
        assert client.get(f"/api/ingestion/drafts/{draft_id}/assets/images/recruit.png").status_code == 200
        assert client.get(f"/api/ingestion/drafts/{draft_id}/assets/%2e%2e/secret.png").status_code == 400

        staging_md = settings.ingestion_data_dir / ".staging" / draft_id / "recruit.md"
        before_text = staging_md.read_text(encoding="utf-8")
        prev_resp = client.post(
            f"/api/ingestion/drafts/{draft_id}/preview-chunks",
            json={"image_patches": [{"image": "images/recruit.png", "alt": "UI", "caption": "图中数值为示例"}]},
        )
        assert prev_resp.status_code == 200
        assert prev_resp.json()["uncaptioned_image_count"] == 0
        assert staging_md.read_text(encoding="utf-8") == before_text

        app_resp = client.post(
            f"/api/ingestion/drafts/{draft_id}/approve",
            json={
                "system_module": "军营/募兵",
                "version": "v0.0.2",
                "doc_status": "active",
                "image_patches": [{"image": "images/recruit.png", "alt": "UI", "caption": "图中数值为示例"}],
                "annotations": [
                    {
                        "heading_path": "v0.0.2 一键募兵功能 > 1. 功能规则与消耗",
                        "aliases": ["一键募兵"],
                        "linked_db_tables": ["cfg_recruit_cost"],
                    }
                ],
            },
        )
        assert app_resp.status_code == 200
        assert app_resp.json()["status"] == "approved"
        assert "system_module: 军营/募兵" in staging_md.read_text(encoding="utf-8")


def test_annotation_hash_inheritance_active_and_reconfirm(tmp_path: Path) -> None:
    client, _ = _build_test_client(tmp_path)
    md_text = _sample_markdown()
    with client:
        d1 = client.post(
            "/api/ingestion/drafts/upload",
            files={"file": ("recruit.md", md_text.encode("utf-8"), "text/markdown")},
        ).json()["draft"]["draft_id"]
        client.post(
            f"/api/ingestion/drafts/{d1}/approve",
            json={
                "system_module": "军营",
                "version": "v0.0.2",
                "annotations": [
                    {
                        "heading_path": "v0.0.2 一键募兵功能 > 1. 功能规则与消耗",
                        "aliases": ["一键募兵", "快捷征募"],
                        "linked_db_tables": ["cfg_recruit_cost"],
                    }
                ],
            },
        )

        d2 = client.post(
            "/api/ingestion/drafts/upload",
            files={"file": ("recruit.md", md_text.encode("utf-8"), "text/markdown")},
        ).json()["draft"]["draft_id"]
        d2_detail = client.get(f"/api/ingestion/drafts/{d2}").json()
        assert d2_detail["chunk_tree"]["parents"][1]["annotation"]["inheritance_state"] == "inherited_active"

        changed_md = md_text.replace("新增一键征募全局功能", "新增一键征募全局功能（V2改版）")
        p_changed = client.post(
            f"/api/ingestion/drafts/{d2}/preview-chunks",
            json={"markdown_content": changed_md},
        ).json()
        assert p_changed["parents"][1]["annotation"]["inheritance_state"] == "needs_reconfirm"


def test_reject_docx_upload_zipslip_and_online_ops(tmp_path: Path) -> None:
    client, settings = _build_test_client(tmp_path)
    with client:
        # ZipSlip blocked
        bad_zip = io.BytesIO()
        with zipfile.ZipFile(bad_zip, "w") as zf:
            zf.writestr("../evil.md", "# evil")
        bad_resp = client.post(
            "/api/ingestion/drafts/upload",
            files={"file": ("evil.zip", bad_zip.getvalue(), "application/zip")},
        )
        assert bad_resp.status_code == 400

        # .docx upload & reject cleans staging dir
        docx_resp = client.post(
            "/api/ingestion/drafts/upload",
            files={"file": ("v1.0_demo_shop.docx", b"PK\x03\x04fake-docx", "application/octet-stream")},
        )
        assert docx_resp.status_code == 200
        d_id = docx_resp.json()["draft"]["draft_id"]
        staging_dir = settings.ingestion_data_dir / ".staging" / d_id
        assert staging_dir.exists()

        rej_resp = client.post(f"/api/ingestion/drafts/{d_id}/reject", json={"reason": "重复上传"})
        assert rej_resp.status_code == 200
        assert rej_resp.json()["status"] == "rejected"
        assert not staging_dir.exists()


@pytest.mark.asyncio
async def test_online_docs_archive_delete_and_trigger(tmp_path: Path) -> None:
    client, settings = _build_test_client(tmp_path)
    store: LocalDraftWorkbenchStore = client.app.state.ingestion_service._store
    await store.seed_online_doc(
        OnlineDocSummary(
            doc_id="SF_A04_周期特权.md",
            rel_path="SF_A04_周期特权.md",
            doc_hash="abc123",
            status="active",
            version="v1.0",
            system_module="周期特权",
            parent_count=4,
            child_count=12,
            uncaptioned_image_count=1,
        )
    )
    await store.seed_run(IngestionRunItem(run_id="ing_001", status="completed", docs_added=1))
    online_md = settings.ingestion_data_dir / "SF_A04_周期特权.md"
    online_md.write_text("# 周期特权\n", encoding="utf-8")

    with client:
        docs_resp = client.get("/api/ingestion/docs?keyword=周期特权")
        assert docs_resp.status_code == 200
        assert docs_resp.json()["total"] == 1
        assert docs_resp.json()["items"][0]["uncaptioned_image_count"] == 1

        runs_resp = client.get("/api/ingestion/runs")
        assert runs_resp.status_code == 200
        assert runs_resp.json()["items"][0]["run_id"] == "ing_001"

        trig_resp = client.post("/api/ingestion/trigger")
        assert trig_resp.status_code == 200
        assert (settings.ingestion_data_dir / ".staging" / ".trigger_scan").exists()

        del_resp = client.delete("/api/ingestion/docs/SF_A04_周期特权.md")
        assert del_resp.status_code == 200
        assert del_resp.json()["status"] == "pending_delete"
        assert not online_md.exists()
        assert Path(del_resp.json()["archived_path"]).exists()

        drafts = client.get("/api/ingestion/drafts?status=pending_delete").json()
        assert drafts["total"] == 1


@pytest.mark.asyncio
async def test_postgres_draft_store_queries_and_upserts() -> None:
    executed: list[str] = []
    now = datetime.now(timezone.utc)

    class _FakeCursor:
        def __enter__(self) -> _FakeCursor:
            return self

        def __exit__(self, *_args: Any) -> None:
            return None

        def execute(self, sql: str, _params: Any = None) -> None:
            executed.append(sql.strip())

        def fetchall(self) -> list[tuple[Any, ...]]:
            last = executed[-1]
            if "FROM kb_state" in last:
                return [("prod", 17, "BAAI/bge-m3")]
            if "FROM documents d" in last:
                return [("doc.md", "doc.md", "h1", "active", "v1", "sys", {"uncaptioned_image_count": 2}, now, 3, 8)]
            if "FROM ingestion_runs" in last:
                return [("ing_1", "completed", 1, 0, 0, {}, "", now, now)]
            return []

    class _FakeConn:
        def cursor(self) -> _FakeCursor:
            return _FakeCursor()

        def commit(self) -> None:
            return None

    class _FakePool:
        @contextmanager
        def sync_connection(self) -> Iterator[_FakeConn]:
            yield _FakeConn()

    pg_store = PostgresDraftWorkbenchStore(_FakePool())
    kb = await pg_store.get_kb_state("prod")
    assert kb.revision == 17
    docs = await pg_store.list_online_docs()
    assert docs[0].uncaptioned_image_count == 2
    assert docs[0].child_count == 8
    runs = await pg_store.list_ingestion_runs()
    assert runs[0].run_id == "ing_1"
    saved = await pg_store.save_annotations(
        "doc.md",
        [ChunkAnnotationInput(heading_path="H1 > H2", content_hash="h123", aliases=["别名"])],
    )
    assert len(saved) == 1
    assert any("INSERT INTO chunk_annotations" in s for s in executed)


def _nesting_depth(node: ast.AST, depth: int = 0) -> int:
    block_types = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith, ast.Try)
    best = depth
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        next_depth = depth + 1 if isinstance(child, block_types) else depth
        best = max(best, _nesting_depth(child, next_depth))
    return best


def _check_imports_for_file(py_path: Path) -> None:
    tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=str(py_path))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name.split(".")[0] not in _FORBIDDEN_IMPORTS, f"ISOLATION_FAIL {py_path}: {alias.name}"
                assert not alias.name.startswith(_FORBIDDEN_IMPORT_PREFIXES), f"ISOLATION_FAIL {py_path}: {alias.name}"
        elif isinstance(node, ast.ImportFrom) and node.module:
            assert node.module.split(".")[0] not in _FORBIDDEN_IMPORTS, f"ISOLATION_FAIL {py_path}: {node.module}"
            assert not node.module.startswith(_FORBIDDEN_IMPORT_PREFIXES), f"ISOLATION_FAIL {py_path}: {node.module}"


def _check_redlines_for_file(py_path: Path) -> None:
    lines = py_path.read_text(encoding="utf-8").splitlines()
    assert len(lines) <= 500, f"{py_path} exceeds 500 lines ({len(lines)})"
    tree = ast.parse("\n".join(lines), filename=str(py_path))
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            func_len = (node.end_lineno or node.lineno) - node.lineno + 1
            assert func_len <= 60, f"{py_path}:{node.name} len={func_len} > 60"
            if py_path.name == "ingestion_router.py" and node.decorator_list:
                assert func_len <= 30, f"Route {node.name} len={func_len} > 30"
            assert _nesting_depth(node) <= 3, f"{py_path}:{node.name} nesting > 3"
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "print":
            raise AssertionError(f"print() forbidden in {py_path}")


def test_isolation_and_ast_engineering_redlines() -> None:
    llm_app_root = Path(__file__).resolve().parents[1]
    for py_path in llm_app_root.rglob("*.py"):
        if "tests" not in py_path.parts:
            _check_imports_for_file(py_path)

    for directory in (llm_app_root / "ingestion_workbench", llm_app_root / "api"):
        for py_path in directory.glob("*.py"):
            _check_redlines_for_file(py_path)
