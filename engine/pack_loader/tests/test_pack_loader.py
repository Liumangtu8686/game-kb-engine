"""Stage B 解耦与隔离全面单元测试（pack_loader 零反向导入、防密钥泄漏、握手拒启、独立 BM25 与入库隔离）。"""
from __future__ import annotations

import ast
from pathlib import Path
import re
import sys

from fastapi.testclient import TestClient
import httpx
import pytest

from apps.workbench.main import create_app
from engine.config import LLMAppSettings, StorageBackend
from engine.db_mcp.config import DBMCPSettings
from engine.evolution.team_memory import DEFAULT_TEAM_MEMORY_TEMPLATE, FileTeamMemoryStore
from engine.ingestion.config import IngestionSettings
from engine.ingestion.exceptions import VectorIndexWriteError
from engine.ingestion.pgvector_writer import PgVectorIndexWriter
from engine.ingestion.sync_helpers import load_source_documents
from engine.mcp_client.registry import MCPRegistry
from engine.pack_loader import (
    PackNotFoundError,
    PackSecretLeakError,
    ProjectHandshakeMismatchError,
    derive_advisory_lock_id,
    load_project_context,
    load_required_project_context,
    validate_service_handshake,
)
from engine.retrieval.rag_core.bm25_engine import BM25Engine
from engine.retrieval.rag_core.constants import GAME_DOMAIN_TERMS
from engine.retrieval.retrieval_mcp.config import RetrievalMCPSettings

REPO_ROOT = Path(__file__).resolve().parents[3]
PACK_LOADER_DIR = REPO_ROOT / "engine" / "pack_loader"


def test_pack_loader_zero_reverse_imports_and_size_redlines() -> None:
    """红线：engine/pack_loader 仅允许标准库 + pydantic + yaml，禁止反向导入任何业务包。"""
    stdlib = set(sys.stdlib_module_names)
    allowed_third_party = {"pydantic", "yaml"}
    for py_file in sorted(PACK_LOADER_DIR.glob("*.py")):
        lines = py_file.read_text(encoding="utf-8").splitlines()
        assert len(lines) <= 500, f"{py_file.name} exceeds 500 lines ({len(lines)})"
        tree = ast.parse("\n".join(lines), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    assert top in stdlib or top in allowed_third_party, f"Forbidden import {alias.name} in {py_file.name}"
            elif isinstance(node, ast.ImportFrom) and node.module:
                if node.module.startswith("engine.pack_loader"):
                    continue
                top = node.module.split(".")[0]
                assert top in stdlib or top in allowed_third_party, f"Forbidden import {node.module} in {py_file.name}"
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "print":
                raise AssertionError(f"print() forbidden in {py_file.name}")


def test_load_builtin_packs_starfield_doc_only_and_template() -> None:
    starfield = load_required_project_context("demo_starfield", base_dir=REPO_ROOT)
    assert starfield.project_id == "demo_starfield"
    assert starfield.db_enabled is True
    assert starfield.table_manifest.database == "starfield_cfg"
    assert starfield.table_manifest.table_count == 100
    assert "sx_cm_offer" in starfield.table_names()
    assert starfield.schema_fingerprint != ""
    assert starfield.pack_hash != ""
    assert starfield.runtime_paths.root == (REPO_ROOT / "var" / "demo_starfield").resolve()

    doc_only = load_required_project_context("demo_doc_only", base_dir=REPO_ROOT)
    assert doc_only.project_id == "demo_doc_only"
    assert doc_only.db_enabled is False
    assert doc_only.table_manifest.table_count == 0
    assert doc_only.resolve_doc_source_dir().is_dir()
    assert doc_only.advisory_lock_id != starfield.advisory_lock_id

    tpl = load_required_project_context("_template", base_dir=REPO_ROOT)
    assert tpl.project_id == "template_game"


def test_invalid_project_pack_fails_fast_without_fallback(tmp_path: Path) -> None:
    assert load_project_context("", base_dir=REPO_ROOT) is None
    with pytest.raises(PackNotFoundError):
        load_project_context("non_existent_game_pack", base_dir=REPO_ROOT)

    bad_pack = tmp_path / "packs" / "leaky_game"
    bad_pack.mkdir(parents=True)
    (bad_pack / "manifest.yaml").write_text(
        "project_id: leaky_game\ndisplay_name: Leaky\n",
        encoding="utf-8",
    )
    (bad_pack / "project.yaml").write_text(
        "game_name: Leaky\nprompt_context: 'key=sk-1234567890abcdef123456'\n",
        encoding="utf-8",
    )
    with pytest.raises(PackSecretLeakError):
        load_required_project_context("leaky_game", base_dir=tmp_path)


def test_var_isolation_and_per_project_settings_wiring() -> None:
    sf_app = LLMAppSettings(PROJECT_PACK="demo_starfield", STORAGE_BACKEND=StorageBackend.LOCAL)
    do_app = LLMAppSettings(PROJECT_PACK="demo_doc_only", STORAGE_BACKEND=StorageBackend.LOCAL)
    assert sf_app.project_id == "demo_starfield"
    assert do_app.project_id == "demo_doc_only"
    assert "demo_starfield" in str(sf_app.team_memory_path)
    assert "demo_doc_only" in str(do_app.team_memory_path)
    assert sf_app.team_memory_path != do_app.team_memory_path

    sf_ret = RetrievalMCPSettings(PROJECT_PACK="demo_starfield", STORAGE_BACKEND="local")
    assert sf_ret.project_id == "demo_starfield"
    assert "demo_starfield" in str(sf_ret.golden_qa_path)
    assert sf_ret.embedding_model == "BAAI/bge-m3"

    sf_db = DBMCPSettings(PROJECT_PACK="demo_starfield")
    assert sf_db.project_id == "demo_starfield"
    assert sf_db.data_version == "V1.2"

    sf_ing = IngestionSettings(PROJECT_PACK="demo_starfield")
    do_ing = IngestionSettings(PROJECT_PACK="demo_doc_only")
    assert sf_ing.advisory_lock_id == derive_advisory_lock_id("demo_starfield", "demo_starfield_v1")
    assert sf_ing.advisory_lock_id != do_ing.advisory_lock_id


def test_cross_service_project_id_handshake_rejects_mismatch(tmp_path: Path) -> None:
    validate_service_handshake("demo_starfield", {"project_id": "demo_starfield"}, "retrieval_mcp")
    with pytest.raises(ProjectHandshakeMismatchError):
        validate_service_handshake("demo_starfield", {"project_id": "demo_doc_only"}, "retrieval_mcp")
    with pytest.raises(ProjectHandshakeMismatchError):
        validate_service_handshake("demo_starfield", {}, "retrieval_mcp")

    settings = LLMAppSettings(
        PROJECT_PACK="demo_doc_only",
        STORAGE_BACKEND=StorageBackend.LOCAL,
        RETRIEVAL_MCP_URL="http://mock-retrieval:8790",
        eval_e2e_runs_dir=tmp_path / "runs",
        badcases_path=tmp_path / "badcases.jsonl",
    )
    mismatch_http = httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, json={"status": "ok", "project_id": "demo_starfield"})
            if req.url.path == "/health"
            else httpx.Response(200, json={"items": [], "total": 0})
        )
    )
    app_bad = create_app(settings=settings, mcp_registry=MCPRegistry(clients={}), http_client=mismatch_http)
    with pytest.raises(ProjectHandshakeMismatchError):
        with TestClient(app_bad):
            pass

    match_http = httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, json={"status": "ok", "project_id": "demo_doc_only"})
            if req.url.path == "/health"
            else httpx.Response(200, json={"items": [], "total": 0})
        )
    )
    app_ok = create_app(settings=settings, mcp_registry=MCPRegistry(clients={}), http_client=match_http)
    with TestClient(app_ok) as client:
        resp = client.get("/health")
        assert resp.status_code == 200
        body = resp.json()
        assert body["project_id"] == "demo_doc_only"
        assert body["pack_version"] == "1.0.0"
        assert body["db_enabled"] is False


def test_bm25_engine_isolated_tokenizer_and_empty_engine_constants(tmp_path: Path) -> None:
    assert GAME_DOMAIN_TERMS == ()

    dir_a = tmp_path / "a"
    dir_a.mkdir()
    (dir_a / "01-星港补给包.md").write_text("# 星港补给包", encoding="utf-8")

    eng_a = BM25Engine(corpus_loader=lambda: [], domain_terms=("星域超频协议",), data_dir=dir_a)
    eng_b = BM25Engine(corpus_loader=lambda: [], domain_terms=("云岚护宗大阵",), data_dir=None)

    toks_a = eng_a.tokenize("星域超频协议与云岚护宗大阵", use_game_dict=True)
    toks_b = eng_b.tokenize("星域超频协议与云岚护宗大阵", use_game_dict=True)
    assert "星域超频协议" in toks_a
    assert "星域超频协议" not in toks_b
    assert "云岚护宗大阵" in toks_b
    assert "云岚护宗大阵" not in toks_a


def test_team_memory_template_neutral_and_relative_doc_id_no_collision(tmp_path: Path) -> None:
    concrete_table_pat = re.compile(r"\b[a-z]{1,3}_[a-z]{2,4}_[a-z0-9_]+\b")
    assert " -> " not in DEFAULT_TEAM_MEMORY_TEMPLATE
    assert concrete_table_pat.search(DEFAULT_TEAM_MEMORY_TEMPLATE) is None
    store = FileTeamMemoryStore(tmp_path / "mem" / "TEAM_MEMORY.md")
    state = store.load()
    assert " -> " not in state.content
    assert concrete_table_pat.search(state.content) is None

    docs_root = tmp_path / "docs"
    (docs_root / "a").mkdir(parents=True)
    (docs_root / "b").mkdir(parents=True)
    (docs_root / "a" / "rules.md").write_text("# A 规则\n内容 A", encoding="utf-8")
    (docs_root / "b" / "rules.md").write_text("# B 规则\n内容 B", encoding="utf-8")
    docs, _ = load_source_documents(docs_root)
    assert [d.doc_id for d in docs] == ["a/rules.md", "b/rules.md"]


def test_pgvector_writer_configurable_prod_namespace_and_vector_dim() -> None:
    class _FixedDimEmbedder:
        def encode(self, texts: list[str]) -> list[list[float]]:
            return [[0.1] * 512 for _ in texts]

    writer = PgVectorIndexWriter(
        embedding_provider=_FixedDimEmbedder(),  # type: ignore[arg-type]
        index_namespace="custom_prod",
        prod_namespace="custom_prod",
        vector_dim=1024,
        pg_pool=object(),
    )
    assert writer._prod_namespace == "custom_prod"
    with pytest.raises(VectorIndexWriteError, match="1024"):
        writer._encode_search_texts(["hello"])
