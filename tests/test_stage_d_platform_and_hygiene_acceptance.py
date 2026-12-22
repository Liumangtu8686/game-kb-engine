"""阶段 D 验收（8~12）：两层鉴权、发布快照/回滚、隔离反馈闭环、bootstrap/HNSW 工具与通用卫生校验。"""
from __future__ import annotations

import json
import logging
from pathlib import Path
import re
from typing import Any

from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
import httpx
import pytest
import yaml

from apps.workbench.auth import AuthPrincipal, require_admin_auth
from apps.workbench.main import create_app
from engine.config import LLMAppSettings, StorageBackend
from engine.mcp_client.registry import MCPRegistry
from engine.pack_loader import load_required_project_context
from engine.schemas import ChatTrace, RetrievedChunkRef
from scripts.bootstrap_pack import bootstrap_pack
from scripts.init_pgvector_hnsw import render_hnsw_ddl, render_hnsw_ddl_for_pack

REPO_ROOT = Path(__file__).resolve().parent.parent

# 显式允许普通用户（无管理员凭证）访问的写接口白名单（仅问答与只追加反馈）
_ALLOWED_USER_WRITE_ROUTES = frozenset(
    {
        ("POST", "/api/chat"),
        ("POST", "/api/chat/stream"),
        ("POST", "/api/feedback/badcases"),
        ("POST", "/api/feedback/events"),
        ("POST", "/api/evolution/feedback"),
    }
)


def _mock_handshake_http(project_id: str) -> httpx.AsyncClient:
    """构造返回匹配 project_id /health 响应的 Mock 异步 HTTP 客户端。"""

    def _handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/health"):
            return httpx.Response(200, json={"status": "ok", "project_id": project_id})
        return httpx.Response(200, json={"items": [], "total": 0})

    return httpx.AsyncClient(transport=httpx.MockTransport(_handler))


class _MinimalMCPRegistry(MCPRegistry):
    """零网络隔离 MCP Registry 桩。"""

    def __init__(self) -> None:
        super().__init__(config_path=REPO_ROOT / "apps" / "workbench" / "mcp_servers.yaml")

    async def connect_all(self, strict: bool = False) -> None:
        return None

    async def close_all(self) -> None:
        return None

    async def health_check(self) -> dict[str, bool]:
        return {"doc-mcp": True, "db-mcp": True}


def _route_has_admin_dep(route: APIRoute) -> bool:
    return any(dep.call is require_admin_auth for dep in route.dependant.dependencies)


# =====================================================================
# 验收 8: 两层权限隔离 + 自动化路由安全审计（所有写接口必挂管理鉴权）
# =====================================================================
def test_acceptance_08_two_tier_auth_and_all_write_routes_guarded(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # 0) 代码层默认 Fail-Closed：WORKBENCH_ALLOW_INSECURE_LOCAL_DEV 默认必须为 False
    default_cfg = LLMAppSettings(_env_file=None, STORAGE_BACKEND=StorageBackend.LOCAL, PROJECT_PACK="")
    assert default_cfg.workbench_allow_insecure_local_dev is False
    fail_closed_app = create_app(settings=default_cfg, mcp_registry=_MinimalMCPRegistry())
    with TestClient(fail_closed_app) as fc_client:
        assert fc_client.get("/api/admin/releases").status_code == 401

    # 显式开启本机演示免鉴权时，启动必须输出醒目安全警告日志
    dev_cfg = LLMAppSettings(
        _env_file=None,
        STORAGE_BACKEND=StorageBackend.LOCAL,
        PROJECT_PACK="",
        WORKBENCH_ALLOW_INSECURE_LOCAL_DEV=True,
    )
    dev_app = create_app(settings=dev_cfg, mcp_registry=_MinimalMCPRegistry())
    with caplog.at_level(logging.WARNING, logger="apps.workbench.auth"):
        with TestClient(dev_app) as dev_client:
            assert dev_client.get("/api/admin/releases").status_code == 200
    assert any("SECURITY WARNING: WORKBENCH_ALLOW_INSECURE_LOCAL_DEV=true" in r.message for r in caplog.records)

    ctx = load_required_project_context("packs/demo_starfield", base_dir=REPO_ROOT)
    settings = LLMAppSettings(
        storage_backend=StorageBackend.LOCAL,
        project_context=ctx,
        badcases_path=tmp_path / "badcases.jsonl",
        WORKBENCH_ADMIN_TOKEN="super-secret-admin",
        WORKBENCH_TRUST_GATEWAY_HEADERS=True,
        WORKBENCH_ALLOW_INSECURE_LOCAL_DEV=False,
    )
    app = create_app(
        settings=settings,
        mcp_registry=_MinimalMCPRegistry(),
        http_client=_mock_handshake_http("demo_starfield"),
    )

    # 自动化静态路由审计：所有写接口（除显式普通用户白名单）与全部 /api/admin/* 均必须挂载 require_admin_auth
    unprotected_routes: list[str] = []
    for route in app.routes:
        if not isinstance(route, APIRoute):
            continue
        for method in sorted(route.methods or ()):
            if method in {"HEAD", "OPTIONS"}:
                continue
            is_admin_path = route.path.startswith("/api/admin/")
            is_write_method = method in {"POST", "PUT", "PATCH", "DELETE"}
            if is_admin_path or (is_write_method and (method, route.path) not in _ALLOWED_USER_WRITE_ROUTES):
                if not _route_has_admin_dep(route):
                    unprotected_routes.append(f"{method} {route.path}")
    assert unprotected_routes == [], f"发现未挂载管理权限依赖的接口: {unprotected_routes}"

    with TestClient(app) as client:
        assert client.get("/chat").status_code == 200
        assert client.get("/workbench").status_code == 200
        rel_id = client.get("/api/chat/release")
        assert rel_id.status_code == 200
        assert rel_id.json()["project_id"] == "demo_starfield"
        assert "token" not in json.dumps(rel_id.json()).lower()

        # 匿名请求管理接口 -> 401
        assert client.get("/api/admin/releases").status_code == 401
        assert client.put("/api/config/env", json={}).status_code == 401
        assert client.post("/api/eval/runs", json={}).status_code == 401
        assert client.post("/api/ingestion/trigger").status_code == 401
        assert client.put("/api/evolution/team-memory", json={"content": "x"}).status_code == 401
        assert client.post("/api/feedback/golden-qa", json={"question": "q", "verified_answer": "a"}).status_code == 401

        # 错误 Token -> 401
        assert client.get("/api/admin/releases", headers={"X-Admin-Token": "wrong"}).status_code == 401

        # 内网网关普通角色 viewer -> 403；admin -> 200
        assert client.get(
            "/api/admin/releases",
            headers={"X-Auth-User": "alice", "X-Auth-Role": "viewer"},
        ).status_code == 403
        assert client.get(
            "/api/admin/releases",
            headers={"X-Auth-User": "bob", "X-Auth-Role": "admin"},
        ).status_code == 200

        # 正确 Token（X-Admin-Token 与 Bearer）-> 200
        assert client.get("/api/admin/releases", headers={"X-Admin-Token": "super-secret-admin"}).status_code == 200
        assert client.get(
            "/api/admin/releases",
            headers={"Authorization": "Bearer super-secret-admin"},
        ).status_code == 200

        # 可插拔 SSO 适配器接口验证
        class _MockSSOProvider:
            async def authenticate(self, request: Any, _settings: Any) -> AuthPrincipal | None:
                if request.headers.get("X-SSO-Ticket") == "sso-ticket-ok":
                    return AuthPrincipal(subject="sso:u_01", role="maintainer", auth_method="custom_sso")
                return None

        app.state.identity_provider = _MockSSOProvider()
        assert client.get("/api/admin/releases", headers={"X-SSO-Ticket": "sso-ticket-ok"}).status_code == 200
        assert client.get("/api/admin/releases").status_code == 401


# =====================================================================
# 验收 9: 固化发布快照（区分查询期/入库期参数）与一键回滚
# =====================================================================
def test_acceptance_09_release_snapshot_reindex_guard_and_rollback(tmp_path: Path) -> None:
    ctx = load_required_project_context("packs/demo_starfield", base_dir=REPO_ROOT)
    settings = LLMAppSettings(
        storage_backend=StorageBackend.LOCAL,
        project_context=ctx,
        badcases_path=tmp_path / "badcases.jsonl",
        WORKBENCH_ADMIN_TOKEN="rel-token",
    )
    app = create_app(
        settings=settings,
        mcp_registry=_MinimalMCPRegistry(),
        http_client=_mock_handshake_http("demo_starfield"),
    )
    rel_svc = app.state.release_service
    rel_svc._draft_dir = tmp_path / "draft"
    rel_svc._draft_path = tmp_path / "draft" / "draft_config.json"
    rel_svc._releases_dir = tmp_path / "releases"
    rel_svc._active_release_path = tmp_path / "active_release.json"
    headers = {"X-Admin-Token": "rel-token"}

    with TestClient(app) as client:
        r1 = client.post("/api/admin/releases/publish", headers=headers, json={"release_id": "rel_v1", "kb_revision": 1})
        assert r1.status_code == 200
        snap1 = r1.json()
        assert snap1["project_id"] == "demo_starfield"
        assert snap1["pack_hash"] == ctx.pack_hash
        assert snap1["schema_fingerprint"] == ctx.schema_fingerprint
        assert len(snap1["prompt_hash"]) == 16
        assert "api_key" not in json.dumps(snap1).lower()

        d2 = client.put("/api/admin/releases/draft", headers=headers, json={"query_params": {"top_k": 8}})
        assert d2.status_code == 200
        assert d2.json()["requires_reindex"] is False
        r2 = client.post("/api/admin/releases/publish", headers=headers, json={"release_id": "rel_v2"})
        assert r2.status_code == 200

        d3 = client.put(
            "/api/admin/releases/draft",
            headers=headers,
            json={"ingestion_params": {"embedding_model": "Qwen/Qwen3-Embedding-0.6B", "embedding_dim": 1536}},
        )
        assert d3.status_code == 200
        assert d3.json()["requires_reindex"] is True
        blocked = client.post("/api/admin/releases/publish", headers=headers, json={"release_id": "rel_v3", "kb_revision": 1})
        assert blocked.status_code == 409
        assert blocked.json()["code"] == "reindex_required"

        r3 = client.post("/api/admin/releases/publish", headers=headers, json={"release_id": "rel_v3", "kb_revision": 2})
        assert r3.status_code == 200

        assert client.post("/api/admin/releases/publish", headers=headers, json={"release_id": "rel_v1"}).status_code == 409
        assert client.post(
            "/api/admin/releases/publish",
            headers=headers,
            json={"release_id": "rel_bad", "eval_comparison": {"openai_api_key": "sk-leak"}},
        ).status_code == 422

        rb = client.post("/api/admin/releases/rel_v1/activate", headers=headers)
        assert rb.status_code == 200
        assert rb.json()["active_release_id"] == "rel_v1"
        assert rb.json()["previous_release_id"] == "rel_v3"
        chat_rel = client.get("/api/chat/release").json()
        assert chat_rel["active_release"]["active_release_id"] == "rel_v1"


# =====================================================================
# 验收 10: 隔离只追加 Feedback 池、人工审核与导出评测集（严禁污染 KB）
# =====================================================================
def test_acceptance_10_isolated_feedback_loop_and_no_kb_pollution(tmp_path: Path) -> None:
    ctx = load_required_project_context("packs/demo_starfield", base_dir=REPO_ROOT)
    eval_path = tmp_path / "eval_dataset.jsonl"
    team_mem_path = tmp_path / "TEAM_MEMORY.md"
    team_mem_path.write_text("# 团队记忆\n", encoding="utf-8")
    settings = LLMAppSettings(
        storage_backend=StorageBackend.LOCAL,
        project_context=ctx,
        badcases_path=tmp_path / "badcases.jsonl",
        eval_dataset_path=eval_path,
        eval_dataset_backup_path=tmp_path / "eval_dataset.jsonl.bak",
        team_memory_path=team_mem_path,
        WORKBENCH_ADMIN_TOKEN="fb-token",
    )
    app = create_app(
        settings=settings,
        mcp_registry=_MinimalMCPRegistry(),
        http_client=_mock_handshake_http("demo_starfield"),
    )
    ev_svc = app.state.feedback_events_service
    ev_svc._feedback_dir = tmp_path / "feedback"
    ev_svc._events_path = tmp_path / "feedback" / "feedback_events.jsonl"
    ev_svc._reviews_path = tmp_path / "feedback" / "feedback_reviews.jsonl"

    trace = ChatTrace(
        request_id="req_fb_01",
        original_query="每日礼包刷新时间是多少？",
        model_config_safe={"provider": "deepseek", "api_key": "sk-must-redact"},
        chunks=[RetrievedChunkRef(index=1, doc_id="a/SF_A01.md", score=0.85)],
    )
    with TestClient(app) as client:
        sub = client.post(
            "/api/feedback/events",
            json={
                "vote": "down",
                "reason": "hallucination",
                "note": "写成了 2 小时",
                "answer": "2 小时",
                "trace": trace.model_dump(mode="json"),
            },
        )
        assert sub.status_code == 200
        ev_id = sub.json()["event_id"]
        assert sub.json()["trace_snapshot"]["model_config_safe"]["api_key"] == ""
        assert sub.json()["review_status"] == "pending"
        assert team_mem_path.read_text(encoding="utf-8") == "# 团队记忆\n"
        assert not eval_path.exists()

        headers = {"X-Admin-Token": "fb-token"}
        rev = client.patch(
            f"/api/admin/feedback/events/{ev_id}/review",
            headers=headers,
            json={"review_status": "reviewed", "review_note": "确认为单位换算问题"},
        )
        assert rev.status_code == 200
        assert rev.json()["review_status"] == "reviewed"

        exp = client.post(
            f"/api/admin/feedback/events/{ev_id}/export-eval",
            headers=headers,
            json={
                "must_include_facts": ["刷新冷却为 1 小时"],
                "reference_answer": "每日礼包刷新冷却为 1 小时。",
                "expected_docs": ["a/SF_A01.md"],
            },
        )
        assert exp.status_code == 200
        assert exp.json()["review_status"] == "exported_eval"
        assert eval_path.exists()
        assert "刷新冷却为 1 小时" in eval_path.read_text(encoding="utf-8")
        assert len(ev_svc._events_path.read_text(encoding="utf-8").splitlines()) == 1


# =====================================================================
# 验收 11: 只读幂等 bootstrap_pack.py（保留人工映射 + Schema Diff）与动态 HNSW 模板
# =====================================================================
def test_acceptance_11_bootstrap_pack_idempotent_diff_and_dynamic_hnsw(tmp_path: Path) -> None:
    pack_dir = tmp_path / "my_new_game"
    manifest_v1 = {
        "database": "my_game_cfg",
        "tables": [
            {
                "table_name": "mg_item",
                "table_comment": "道具表",
                "pk_columns": ["item_id"],
                "columns": [
                    {"name": "item_id", "data_type": "int"},
                    {"name": "price_fen", "data_type": "int"},
                ],
            },
            {
                "table_name": "mg_legacy",
                "table_comment": "旧表",
                "pk_columns": ["id"],
                "columns": [{"name": "id", "data_type": "int"}],
            },
        ],
    }
    r1 = bootstrap_pack(
        project_id="my_new_game",
        display_name="新游测试包",
        pack_dir=pack_dir,
        db_enabled=True,
        scanned_manifest=manifest_v1,
    )
    assert "manifest.yaml" in r1.created_files
    assert "TABLE_MANIFEST.json" in r1.created_files

    glossary_path = pack_dir / "glossary.yaml"
    glossary_path.write_text(
        yaml.safe_dump({"domain_terms": ["星能核心"], "aliases": {"星能": ["星能核心"]}, "entity_types": ["道具"]}, allow_unicode=True),
        encoding="utf-8",
    )
    tm_path = pack_dir / "TABLE_MANIFEST.json"
    tm_data = json.loads(tm_path.read_text(encoding="utf-8"))
    tm_data["tables"][0]["domain"] = "商业化道具"
    tm_data["tables"][0]["columns"][1]["unit"] = "分"
    tm_path.write_text(json.dumps(tm_data, ensure_ascii=False, indent=2), encoding="utf-8")

    manifest_v2 = {
        "database": "my_game_cfg",
        "tables": [
            {
                "table_name": "mg_item",
                "table_comment": "道具表",
                "pk_columns": ["item_id"],
                "columns": [
                    {"name": "item_id", "data_type": "bigint"},
                    {"name": "price_fen", "data_type": "int"},
                    {"name": "limit_cnt", "data_type": "int"},
                ],
            },
            {
                "table_name": "mg_shop",
                "table_comment": "商店表",
                "pk_columns": ["shop_id"],
                "columns": [{"name": "shop_id", "data_type": "int"}],
            },
        ],
    }
    r2 = bootstrap_pack(
        project_id="my_new_game",
        display_name="新游测试包",
        pack_dir=pack_dir,
        db_enabled=True,
        scanned_manifest=manifest_v2,
    )
    assert "glossary.yaml" in r2.preserved_files
    assert r2.schema_diff.added_tables == ("mg_shop",)
    assert r2.schema_diff.removed_tables == ("mg_legacy",)
    assert r2.schema_diff.modified_tables["mg_item"]["added_columns"] == ["limit_cnt"]
    assert r2.schema_diff.modified_tables["mg_item"]["type_changed_columns"] == ["item_id"]

    ctx_after = load_required_project_context(str(pack_dir), base_dir=REPO_ROOT)
    assert "星能核心" in ctx_after.glossary.domain_terms
    item_tbl = next(t for t in ctx_after.table_manifest.tables if t.name == "mg_item")
    assert item_tbl.domain == "商业化道具"
    price_col = next(c for c in item_tbl.columns if c.name == "price_fen")
    assert price_col.unit == "分"

    ddl_sf = render_hnsw_ddl_for_pack("packs/demo_starfield")
    assert "vector(1024)" in ddl_sf
    assert "WHERE index_namespace = 'prod'" in ddl_sf
    ddl_custom = render_hnsw_ddl(embedding_dim=1536, prod_namespace="rpg_prod")
    assert "idx_child_chunks_hnsw_rpg_prod_d1536" in ddl_custom
    with pytest.raises(ValueError):
        render_hnsw_ddl(embedding_dim=1024, prod_namespace="prod'; DROP TABLE child_chunks; --")


# =====================================================================
# 验收 12: 前端只读身份展示（无多项目下拉框）与周边配置通用卫生校验
# =====================================================================
def test_acceptance_12_clean_frontend_and_no_local_hardcoding() -> None:
    abs_path_pat = re.compile(r"(?:(?<![A-Za-z0-9_])[CDEFcdef]:[/\\]|/[Uu]sers/)")
    concrete_cfg_table_pat = re.compile(r"\b[a-z]{1,3}_cfg_[a-z0-9_]+\b")
    hardcoded_java_file_pat = re.compile(r"\b[A-Z][A-Za-z0-9_]+\.java\b")

    index_html = (REPO_ROOT / "apps" / "workbench" / "web" / "index.html").read_text(encoding="utf-8")
    assert "pack-identity-pill" in index_html
    assert "project-switcher" not in index_html
    assert concrete_cfg_table_pat.search(index_html) is None
    assert "100 题" not in index_html

    ing_render = (REPO_ROOT / "apps" / "workbench" / "web" / "js" / "ingestion_render.js").read_text(encoding="utf-8")
    assert "军营/招募" not in ing_render
    assert "关联 MySQL 表" not in ing_render

    extract_py = (REPO_ROOT / "scripts" / "extract_table_feature_index.py").read_text(encoding="utf-8")
    assert hardcoded_java_file_pat.search(extract_py) is None
    assert abs_path_pat.search(extract_py) is None

    env_example = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    assert "PROJECT_PACK=" in env_example
    assert "WORKBENCH_ADMIN_TOKEN=" in env_example
    assert env_example.count("POSTGRES_HOST=") == 1
    assert abs_path_pat.search(env_example) is None

    rerank_py = (REPO_ROOT / "local_rerank_server.py").read_text(encoding="utf-8")
    assert abs_path_pat.search(rerank_py) is None
