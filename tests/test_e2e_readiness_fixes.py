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
