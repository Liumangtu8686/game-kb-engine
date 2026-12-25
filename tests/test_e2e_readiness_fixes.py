"""E2E 就绪修复专项回归单测（DB 降级感知、MCP URL 环境变量对齐、前端反馈与发布接线）。"""
from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
import httpx
import pytest

from apps.workbench.main import create_app
from apps.workbench.startup_checks import verify_downstream_project_handshakes
from engine.config import LLMAppSettings, StorageBackend
from engine.mcp_client.registry import MCPRegistry, load_mcp_servers_config
from engine.pack_loader import load_required_project_context

REPO_ROOT = Path(__file__).resolve().parent.parent


class _StubRegistry(MCPRegistry):
    def __init__(self) -> None:
        super().__init__(config_path=REPO_ROOT / "apps" / "workbench" / "mcp_servers.yaml")

    async def connect_all(self, strict: bool = False) -> dict[str, bool]:
        return {"doc_mcp": True, "db_mcp": True}

    async def close_all(self) -> None:
        return None

    async def health_check(self) -> dict[str, bool]:
        return {"doc_mcp": True, "db_mcp": True}


@pytest.mark.asyncio
async def test_db_degraded_health_marks_domain_unavailable(tmp_path: Path) -> None:
    """db_mcp HTTP 存活但 MySQL 不可达时，握手必须标记 db 域降级并透出原因。"""
    ctx = load_required_project_context("packs/demo_starfield", base_dir=REPO_ROOT)
    settings = LLMAppSettings(
        _env_file=None,
        STORAGE_BACKEND=StorageBackend.LOCAL,
        project_context=ctx,
        badcases_path=tmp_path / "badcases.jsonl",
        WORKBENCH_ALLOW_INSECURE_LOCAL_DEV=True,
    )
    registry = _StubRegistry()
    assert registry.is_domain_available("db") is True

    def _handler(req: httpx.Request) -> httpx.Response:
        if ":8791/health" in str(req.url):
            return httpx.Response(
                200,
                json={
                    "status": "degraded",
                    "project_id": "demo_starfield",
                    "mysql_reachable": False,
                    "unavailable_reason": "Can't connect to MySQL server on 127.0.0.1:3307",
                },
            )
        return httpx.Response(200, json={"status": "ok", "project_id": "demo_starfield"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as http_client:
        await verify_downstream_project_handshakes(settings, http_client, registry)

    assert registry.is_domain_available("db") is False
    assert "MySQL" in registry.get_domain_degraded_reason("db")

    app = create_app(
        settings=settings,
        mcp_registry=registry,
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(_handler)),
    )
    with TestClient(app) as client:
        resp = client.get("/health")
        assert resp.status_code == 200
        assert "MySQL" in resp.json()["db_degraded_reason"]


def test_mcp_registry_env_url_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    """RETRIEVAL_MCP_URL 与 DB_MCP_URL 环境变量应覆盖 mcp_servers.yaml 默认端点。"""
    monkeypatch.setenv("RETRIEVAL_MCP_URL", "http://127.0.0.1:9790")
    monkeypatch.setenv("DB_MCP_URL", "http://127.0.0.1:9791/mcp")
    cfg = load_mcp_servers_config(REPO_ROOT / "apps" / "workbench" / "mcp_servers.yaml")
    by_domain = {s.domain: s.url for s in cfg.servers}
    assert by_domain["doc"] == "http://127.0.0.1:9790/mcp"
    assert by_domain["db"] == "http://127.0.0.1:9791/mcp"


def test_frontend_feedback_events_and_release_modal_wired() -> None:
    """核验前端聊天反馈接入 /api/feedback/events，且工作台已接入发布/回滚入口。"""
    web_dir = REPO_ROOT / "apps" / "workbench" / "web"
    chat_js = (web_dir / "js" / "chat_view.js").read_text(encoding="utf-8")
    main_js = (web_dir / "js" / "main.js").read_text(encoding="utf-8")
    rel_js = (web_dir / "js" / "releases_modal.js").read_text(encoding="utf-8")
    index_html = (web_dir / "index.html").read_text(encoding="utf-8")

    assert "submitFeedbackEvent" in chat_js
    assert "submitEvolutionFeedback" not in chat_js
    assert "initReleasesModal" in main_js
    assert "open-releases-btn" in index_html
    assert "releases-modal" in index_html
    assert "publishRelease" in rel_js
    assert "activateRelease" in rel_js


def test_mask_dsn_redacts_uri_query_and_kv_password() -> None:
    """三种 DSN 格式（含密码、查询参数、libpq 键值串）均不得泄露敏感凭据。"""
    from engine.pg_pool import mask_dsn as app_mask
    from engine.retrieval.retrieval_mcp.pg_pool import mask_dsn as ret_mask
    from engine.ingestion.pg_store import mask_dsn as ing_mask

    for fn in (app_mask, ret_mask, ing_mask):
        uri_out = fn("postgresql://doc_rag:s3cr3t@127.0.0.1:5433/db?password=leak&sslmode=disable")
        assert "s3cr3t" not in uri_out
        assert "leak" not in uri_out
        assert "127.0.0.1:5433/db" in uri_out
        kv_out = fn("host=127.0.0.1 port=5433 user=doc_rag password='my secret' dbname=db")
        assert "my secret" not in kv_out
        assert "password=***" in kv_out
        kv_esc = fn(r"host=127.0.0.1 user=doc_rag password='abc\'def://ghi jkl' dbname=db")
        assert "abc" not in kv_esc
        assert "jkl" not in kv_esc
        assert "password=***" in kv_esc


@pytest.mark.asyncio
async def test_local_dev_bypass_rejects_non_loopback_client() -> None:
    """WORKBENCH_ALLOW_INSECURE_LOCAL_DEV=true 仅允许回环客户端免鉴权。"""
    from types import SimpleNamespace
    from apps.workbench.auth import TokenAndGatewayIdentityProvider

    provider = TokenAndGatewayIdentityProvider()
    cfg = LLMAppSettings(_env_file=None, STORAGE_BACKEND=StorageBackend.LOCAL, WORKBENCH_ALLOW_INSECURE_LOCAL_DEV=True)
    remote_req = SimpleNamespace(headers={}, client=SimpleNamespace(host="10.0.0.8"))
    local_req = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))
    assert await provider.authenticate(remote_req, cfg) is None  # type: ignore[arg-type]
    principal = await provider.authenticate(local_req, cfg)  # type: ignore[arg-type]
    assert principal is not None and principal.role == "admin"


def test_pgvector_rerank_degraded_preserves_dense_confidence(monkeypatch: pytest.MonkeyPatch) -> None:
    """线上精排 API 异常降级时，保留 RRF 排序但将 sim 校准回 dense_sim，防止被 0.03/0.30 误拒答。"""
    from engine.retrieval.rag_core.config import RetrievalConfig
    from engine.retrieval.rag_core.exceptions import RerankAPIError
    from engine.retrieval.retrieval_mcp.pg_parent_store import PostgresParentStore
    from engine.retrieval.retrieval_mcp.pg_vector_retriever import PgVectorHybridRetriever
    from engine.retrieval.retrieval_mcp.tests.conftest import FakeEmbedModel
    from engine.retrieval.retrieval_mcp.tests.test_pgvector_retriever import (
        _FakeReadOnlyPool,
        _make_pg_handler,
        _sample_pg_state,
    )

    state = _sample_pg_state()
    state["children"] = [state["children"][0]]
    pool = _FakeReadOnlyPool(_make_pg_handler(state))
    parent_store = PostgresParentStore(pool)
    retriever = PgVectorHybridRetriever(
        pg_pool=pool,
        parent_store=parent_store,
        embed_model_loader=lambda _m: FakeEmbedModel(),
    )

    class _FailingReranker:
        def score(self, _q: str, _docs: list[str]) -> list[float]:
            raise RerankAPIError("HTTP 402 insufficient balance")

    monkeypatch.setattr(
        "engine.retrieval.retrieval_mcp.pg_vector_retriever.create_reranker",
        lambda _cfg, _reg: _FailingReranker(),
    )
    cfg = RetrievalConfig(
        embedding_model="BAAI/bge-m3",
        enable_dense=True,
        enable_bm25=True,
        enable_rrf=True,
        enable_rerank=True,
        min_score=0.03,
    )
    res = retriever.retrieve_structured("月卡每日返还多少钻石", cfg=cfg, refusal_threshold=0.30)
    assert len(res["chunks"]) == 1
    assert res["top1_score"] >= 0.90
    assert res["low_confidence"] is False
    assert len(res["warnings"]) == 1


def test_resolve_provider_honors_default_llm_provider_when_unset() -> None:
    """请求未显式指定 llm.provider 时，应回退到 DEFAULT_LLM_PROVIDER 环境变量。"""
    from engine.config import LLMProvider
    from engine.llm.factory import resolve_provider_runtime_config
    from engine.schemas import ProviderRuntimeConfig

    settings = LLMAppSettings(
        _env_file=None,
        DEFAULT_LLM_PROVIDER="openai",
        OPENAI_API_KEY="sk-test-openai",
        OPENAI_DEFAULT_MODEL="Qwen/Test-Model",
    )
    default_cfg = resolve_provider_runtime_config(ProviderRuntimeConfig(), settings)
    assert default_cfg.provider == LLMProvider.OPENAI
    assert default_cfg.model == "Qwen/Test-Model"
    assert default_cfg.api_key == "sk-test-openai"

    explicit_cfg = resolve_provider_runtime_config(
        ProviderRuntimeConfig(provider=LLMProvider.DEEPSEEK),
        settings,
    )
    assert explicit_cfg.provider == LLMProvider.DEEPSEEK
