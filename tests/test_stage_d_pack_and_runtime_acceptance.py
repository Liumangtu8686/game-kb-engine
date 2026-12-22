"""阶段 D 验收（1~7）：双 Pack 接入、握手拒启、路由、单位换算/冲突/引用、降级自动捕获与 Golden QA 守卫。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
import httpx
import pytest

from apps.workbench.main import create_app
from apps.workbench.startup_checks import verify_downstream_project_handshakes
from engine.config import ChatMode, LLMAppSettings, LLMProvider, QueryIntent, StorageBackend
from engine.conflict_checker.checker import detect_doc_db_conflicts
from engine.conflict_checker.unit_normalizer import infer_column_unit
from engine.llm.base import BaseLLMClient
from engine.llm.factory import LLMClientFactory
from engine.mcp_client.registry import MCPRegistry
from engine.orchestration.citations import validate_and_extract_citations
from engine.orchestration.engine import ChatOrchestrator
from engine.orchestration.golden_guard import select_scoped_direct_golden_hit
from engine.orchestration.routing_rules import PackRoutingMatcher
from engine.pack_loader import load_required_project_context
from engine.pack_loader.exceptions import ProjectHandshakeMismatchError
from engine.schemas import (
    ChatRequest,
    ChatTrace,
    DBEvidenceItem,
    GoldenQAHitRef,
    LLMMessage,
    LLMResponse,
    LLMStreamDelta,
    LLMUsage,
    ProviderRuntimeConfig,
    RetrievedChunkRef,
)
from scripts.bootstrap_pack import bootstrap_pack

REPO_ROOT = Path(__file__).resolve().parent.parent


class _StubLLMClient(BaseLLMClient):
    """捕获实际发送给模型的 Prompt 并返回预设回答。"""

    provider = LLMProvider.DEEPSEEK

    def __init__(self, reply: str = "依据策划文档，当前限购为 3 次 [1]。") -> None:
        self.reply = reply
        self.captured_messages: list[list[LLMMessage]] = []

    async def generate(
        self,
        messages: list[LLMMessage],
        config: ProviderRuntimeConfig,
        tools: list[Any] | None = None,
    ) -> LLMResponse:
        self.captured_messages.append(messages)
        return LLMResponse(
            text=self.reply,
            usage=LLMUsage(prompt_tokens=10, completion_tokens=10, total_tokens=20),
        )

    async def stream_generate(
        self,
        messages: list[LLMMessage],
        config: ProviderRuntimeConfig,
        tools: list[Any] | None = None,
    ):
        self.captured_messages.append(messages)
        yield LLMStreamDelta(text_delta=self.reply, done=True)


def _mock_handshake_http(project_id: str) -> httpx.AsyncClient:
    """构造返回匹配 project_id /health 响应的 Mock 异步 HTTP 客户端。"""

    def _handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/health"):
            return httpx.Response(200, json={"status": "ok", "project_id": project_id})
        return httpx.Response(200, json={"items": [], "total": 0})

    return httpx.AsyncClient(transport=httpx.MockTransport(_handler))


class _StubMCPRegistry(MCPRegistry):
    """零网络隔离 MCP Registry 桩，按配置模拟在线/离线工具。"""

    def __init__(self, *, db_online: bool = True, doc_chunks: list[dict[str, Any]] | None = None) -> None:
        super().__init__(config_path=REPO_ROOT / "apps" / "workbench" / "mcp_servers.yaml")
        self._db_online = db_online
        self._doc_chunks = doc_chunks or [
            {
                "index": 1,
                "doc_id": "a/SF_A01.md",
                "doc_hash": "h1",
                "parent_id": "p1",
                "heading_path": "星港补给包 > 每日礼包",
                "score": 0.88,
                "expanded_text": "每日礼包限购 3 次，刷新冷却为 3600 秒，售价 1700 分。",
            }
        ]
        self.called_tools: list[str] = []

    async def connect_all(self, strict: bool = False) -> None:
        return None

    async def close_all(self) -> None:
        return None

    async def health_check(self) -> dict[str, bool]:
        return {"doc-mcp": True, "db-mcp": self._db_online}

    def has_tool(self, tool_name: str) -> bool:
        if tool_name.startswith("db."):
            return self._db_online
        return tool_name in {
            "doc.search_game_docs",
            "doc.search_golden_qa",
            "doc.list_game_docs",
            "doc.get_doc_outline",
            "doc.read_doc_section",
        }

    async def call_tool(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        self.called_tools.append(tool_name)
        if tool_name == "doc.search_golden_qa":
            return {"query": arguments.get("query", ""), "min_score": 0.85, "hits": []}
        if tool_name == "doc.search_game_docs":
            return {
                "query": arguments.get("query", ""),
                "expand_mode": "auto",
                "top1_score": 0.88,
                "low_confidence": False,
                "refusal_threshold_hint": 0.30,
                "retrieval_ms": 5,
                "chunks": self._doc_chunks,
                "warnings": [],
            }
        if tool_name.startswith("db.") and not self._db_online:
            raise RuntimeError("db-mcp offline")
        return {"rows": [], "columns": []}


# =====================================================================
# 验收 1: demo_starfield (100 张 sx_ 表) 零改动加载与运行态路径隔离
# =====================================================================
def test_acceptance_01_demo_starfield_pack_and_100_tables() -> None:
    ctx = load_required_project_context("packs/demo_starfield", base_dir=REPO_ROOT)
    assert ctx.project_id == "demo_starfield"
    assert ctx.db_enabled is True
    assert ctx.table_manifest.table_count == 100
    assert all(name.startswith("sx_") for name in ctx.table_names())
    assert len(ctx.pack_hash) >= 12
    assert len(ctx.schema_fingerprint) >= 12
    assert ctx.runtime_paths.root == (REPO_ROOT / "var" / "demo_starfield").resolve()
    assert ctx.runtime_paths.feedback_dir == ctx.runtime_paths.root / "feedback"
    assert ctx.runtime_paths.active_release_path == ctx.runtime_paths.root / "active_release.json"


# =====================================================================
# 验收 2: 纯文档包 (demo_doc_only, db_enabled=false) 跳过 DB 握手与零降级告警
# =====================================================================
@pytest.mark.asyncio
async def test_acceptance_02_pure_doc_pack_skips_db_handshake_and_runs_cleanly() -> None:
    ctx = load_required_project_context("packs/demo_doc_only", base_dir=REPO_ROOT)
    assert ctx.db_enabled is False
    settings = LLMAppSettings(project_context=ctx, RETRIEVAL_MCP_URL="http://mock-doc:8790")

    requested_urls: list[str] = []

    def _handler(req: httpx.Request) -> httpx.Response:
        requested_urls.append(str(req.url))
        return httpx.Response(200, json={"status": "ok", "project_id": "demo_doc_only"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as http_client:
        await verify_downstream_project_handshakes(settings, http_client, mcp_registry=None)
    assert len(requested_urls) == 1
    assert "mock-doc:8790/health" in requested_urls[0]

    mcp = _StubMCPRegistry(db_online=False)
    llm = _StubLLMClient(reply="根据纯文档记录，当前规则已确认 [1]。")
    factory = LLMClientFactory(settings=settings, clients={LLMProvider.DEEPSEEK: llm})
    orch = ChatOrchestrator(mcp, factory, settings)
    resp = await orch.run(
        ChatRequest(
            question="请问每日限购次数和价格是多少？",
            mode=ChatMode.FAST,
            provider_config=ProviderRuntimeConfig(provider=LLMProvider.DEEPSEEK, api_key="test-key"),
        )
    )
    assert resp.trace.db_degraded_reason == ""
    assert not any(t.startswith("db.") for t in mcp.called_tools)


# =====================================================================
# 验收 3: 跨服务 project_id 握手错配立即拒启（禁止静默回退）
# =====================================================================
@pytest.mark.asyncio
async def test_acceptance_03_cross_service_project_id_mismatch_fails_fast() -> None:
    ctx = load_required_project_context("packs/demo_starfield", base_dir=REPO_ROOT)
    settings = LLMAppSettings(project_context=ctx, RETRIEVAL_MCP_URL="http://mock-doc:8790")

    def _bad_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"status": "ok", "project_id": "wrong_game"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(_bad_handler)) as http_client:
        with pytest.raises(ProjectHandshakeMismatchError) as exc_info:
            await verify_downstream_project_handshakes(settings, http_client, mcp_registry=None)
    assert "wrong_game" in str(exc_info.value)


# =====================================================================
# 验收 4: sx_* 与无前缀新表名路由（零修改 engine/ 源码）
# =====================================================================
def test_acceptance_04_sx_prefix_and_unprefixed_table_routing(tmp_path: Path) -> None:
    starfield_ctx = load_required_project_context("packs/demo_starfield", base_dir=REPO_ROOT)
    sf_matcher = PackRoutingMatcher(starfield_ctx)
    first_table = starfield_ctx.table_names()[0]
    sf_sig = sf_matcher.extract_signals(f"帮我查下 {first_table} 里的 cfg_k=1001")
    assert first_table in sf_sig.matched_tables
    assert sf_sig.has_config_id is True

    new_pack = tmp_path / "unprefixed_rpg"
    bootstrap_pack(
        project_id="unprefixed_rpg",
        display_name="无前缀测试项目",
        pack_dir=new_pack,
        db_enabled=True,
        scanned_manifest={
            "database": "rpg_cfg",
            "tables": [
                {
                    "table_name": "weapon_stats",
                    "table_comment": "武器数值表",
                    "pk_columns": ["weapon_code"],
                    "columns": [
                        {"name": "weapon_code", "data_type": "varchar(32)"},
                        {"name": "crit_bp", "data_type": "int"},
                    ],
                }
            ],
        },
    )
    rpg_ctx = load_required_project_context(str(new_pack), base_dir=REPO_ROOT)
    rpg_matcher = PackRoutingMatcher(rpg_ctx)
    rpg_sig = rpg_matcher.extract_signals("请查 weapon_stats 的暴击率")
    assert "weapon_stats" in rpg_sig.matched_tables


# =====================================================================
# 验收 5: 单位换算、冲突检测防误报与 Citations 单位等价校验
# =====================================================================
def test_acceptance_05_unit_conversion_conflict_and_citation_grounding() -> None:
    ctx = load_required_project_context("packs/demo_starfield", base_dir=REPO_ROOT)

    assert infer_column_unit("admin_price") == ""
    assert infer_column_unit("min_level") == ""
    assert infer_column_unit("fen_n") == "分"
    assert infer_column_unit("rf_s") == "秒"
    assert infer_column_unit("crit_bp") == "万分比"
    assert infer_column_unit("gain_pm") == "千分比"

    db_ev = [
        DBEvidenceItem(
            index=1,
            tool_name="db.query_table",
            table="sx_cm_offer",
            columns=["cfg_k", "fen_n", "rf_s", "crit_bp", "gain_pm", "on_b"],
            rows=[{"cfg_k": 101, "fen_n": 1700, "rf_s": 3600, "crit_bp": 1500, "gain_pm": 1270, "on_b": 1}],
        )
    ]
    doc_chunks = [
        RetrievedChunkRef(
            index=1,
            doc_id="a/SF_A01.md",
            parent_id="p1",
            heading_path="星港补给包 > 礼包",
            score=0.9,
            expanded_text="101号礼包定价 17 元，冷却 1 小时，暴击加成 15%，产出倍率 1.27 倍。",
        )
    ]
    assert detect_doc_db_conflicts(doc_chunks, db_ev, project_context=ctx) == []

    bad_chunks = [
        RetrievedChunkRef(
            index=1,
            doc_id="a/SF_A01.md",
            parent_id="p1",
            heading_path="星港补给包 > 礼包",
            score=0.9,
            expanded_text="101号礼包刷新冷却为 1 秒。",
        )
    ]
    db_hour = [
        DBEvidenceItem(
            index=1,
            tool_name="db.query_table",
            table="sx_cm_offer",
            columns=["cfg_k", "rf_s"],
            rows=[{"cfg_k": 101, "rf_s": 3600}],
        )
    ]
    conflicts = detect_doc_db_conflicts(bad_chunks, db_hour, project_context=ctx)
    assert len(conflicts) >= 1

    cit_result = validate_and_extract_citations(
        "该礼包刷新间隔为 1 小时，售价 17 元 [1]。",
        [
            RetrievedChunkRef(
                index=1,
                doc_id="a/SF_A01.md",
                parent_id="p1",
                heading_path="星港补给包 > 礼包",
                score=0.9,
                expanded_text="配置表记录 rf_s=3600 秒，fen_n=1700 分。",
            )
        ],
        project_context=ctx,
    )
    assert cit_result.ungrounded_numbers == []


# =====================================================================
# 验收 6: DB 离线降级显式透传最终 Prompt 并自动入隔离反馈池
# =====================================================================
def test_acceptance_06_db_offline_degradation_prompt_and_auto_capture(tmp_path: Path) -> None:
    ctx = load_required_project_context("packs/demo_starfield", base_dir=REPO_ROOT)
    settings = LLMAppSettings(
        storage_backend=StorageBackend.LOCAL,
        project_context=ctx,
        badcases_path=tmp_path / "badcases.jsonl",
        eval_dataset_path=tmp_path / "eval.jsonl",
        eval_dataset_backup_path=tmp_path / "eval.jsonl.bak",
        WORKBENCH_ADMIN_TOKEN="tok-06",
    )
    llm = _StubLLMClient(reply="当前数据库离线，仅依据策划文档每日礼包限购 3 次 [1]。")
    mcp = _StubMCPRegistry(db_online=False)
    app = create_app(
        settings=settings,
        mcp_registry=mcp,
        llm_factory=LLMClientFactory(settings=settings, clients={LLMProvider.DEEPSEEK: llm}),
        http_client=_mock_handshake_http("demo_starfield"),
    )
    app.state.feedback_events_service._feedback_dir = tmp_path / "feedback"
    app.state.feedback_events_service._events_path = tmp_path / "feedback" / "feedback_events.jsonl"
    app.state.feedback_events_service._reviews_path = tmp_path / "feedback" / "feedback_reviews.jsonl"

    with TestClient(app) as client:
        resp = client.post(
            "/api/chat",
            json={
                "question": "请查 sx_cm_offer 表里的价格和限购次数是多少？",
                "mode": "fast",
                "provider_config": {"provider": "deepseek", "api_key": "test-key"},
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["trace"]["db_degraded_reason"] != ""
        sent_text = "\n".join(m.content for m in llm.captured_messages[-1])
        assert "数据源降级提示" in sent_text

        ev_resp = client.get(
            "/api/admin/feedback/events",
            headers={"X-Admin-Token": "tok-06"},
            params={"source": "auto_capture"},
        )
        assert ev_resp.status_code == 200
        events = ev_resp.json()["items"]
        assert len(events) >= 1
        assert "db_offline_degraded" in events[0]["capture_triggers"]


# =====================================================================
# 验收 7: Golden QA 范围守卫 + 管理接口自动落盘范围元数据
# =====================================================================
@pytest.mark.asyncio
async def test_acceptance_07_golden_qa_scope_guard_and_auto_stamping(tmp_path: Path) -> None:
    ctx = load_required_project_context("packs/demo_starfield", base_dir=REPO_ROOT)

    cross_proj_hit = GoldenQAHitRef(
        qa_id="g1",
        question="每日礼包价格？",
        verified_answer="旧答案",
        similarity=0.99,
        project_id="other_game",
        environment="demo",
        data_version="V1.2",
    )
    trace_cross = ChatTrace(
        request_id="req_g1",
        original_query="每日礼包价格？",
        intent=QueryIntent.DOC_ONLY,
        golden_hits=[cross_proj_hit],
    )
    assert select_scoped_direct_golden_hit(
        trace=trace_cross,
        direct_enabled=True,
        direct_threshold=0.95,
        project_context=ctx,
    ) is None

    captured_payloads: list[dict[str, Any]] = []

    def _mock_8790(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/health"):
            return httpx.Response(200, json={"status": "ok", "project_id": "demo_starfield"})
        if req.method == "POST" and req.url.path == "/admin/golden-qa":
            data = json.loads(req.content.decode("utf-8"))
            captured_payloads.append(data)
            return httpx.Response(200, json={"qa_id": "gqa_stamped", **data})
        return httpx.Response(200, json={"items": [], "total": 0})

    settings = LLMAppSettings(
        storage_backend=StorageBackend.LOCAL,
        project_context=ctx,
        RETRIEVAL_MCP_URL="http://mock-mcp:8790",
        badcases_path=tmp_path / "badcases.jsonl",
        WORKBENCH_ADMIN_TOKEN="tok-123",
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(_mock_8790)) as http_client:
        app = create_app(settings=settings, mcp_registry=_StubMCPRegistry(), http_client=http_client)
        rel_svc = app.state.release_service
        rel_svc._draft_dir = tmp_path / "draft"
        rel_svc._draft_path = tmp_path / "draft" / "draft_config.json"
        rel_svc._releases_dir = tmp_path / "releases"
        rel_svc._active_release_path = tmp_path / "active_release.json"

        with TestClient(app) as client:
            pub = client.post(
                "/api/admin/releases/publish",
                headers={"X-Admin-Token": "tok-123"},
                json={"release_id": "rel_stamp_v1", "activate": True},
            )
            assert pub.status_code == 200
            res = client.post(
                "/api/feedback/golden-qa",
                headers={"X-Admin-Token": "tok-123"},
                json={"question": "星铢怎么获得？", "verified_answer": "通过日常任务获得。"},
            )
            assert res.status_code == 200
            assert captured_payloads[-1]["project_id"] == "demo_starfield"
            assert captured_payloads[-1]["environment"] == "demo"
            assert captured_payloads[-1]["data_version"] == "V1.2"
            assert captured_payloads[-1]["release_id"] == "rel_stamp_v1"
