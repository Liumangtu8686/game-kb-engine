"""离线评测实验室服务编排、沙箱隔离、409 校验与路由单测。"""
from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
import pytest

from engine.config import LLMAppSettings
from apps.workbench.eval_lab.dataset_service import JsonlDatasetRepository
from apps.workbench.eval_lab.experiment_store import LocalExperimentStore
from apps.workbench.eval_lab.interfaces import RetrievalEvalClient
from apps.workbench.eval_lab.schemas import (
    DocIndexResponse,
    EvalChildChunkPreview,
    EvalDocPreviewResponse,
    EvalParentChunkPreview,
    NamespaceInfo,
    RerankTestResponse,
    RetrievalEvalSearchHit,
    RetrievalEvalSearchResponse,
    RetrievalEvalRunRequest,
    RetrievalEvalSweepRequest,
    SandboxBuildRequest,
)
from apps.workbench.eval_lab.service import EvalLabService
from engine.exceptions import LLMAppError
from apps.workbench.feedback.pg_retrieval_config_store import BaseRetrievalConfigWriter
from apps.workbench.main import create_app
from engine.schemas import EvalDatasetItem, RetrievalConfigProxyPayload


class _FakeEvalClient(RetrievalEvalClient):
    def __init__(self) -> None:
        self.reloaded_count = 0
        self.search_calls: list[tuple[str, str, dict[str, Any]]] = []

    async def get_namespaces(self) -> list[NamespaceInfo]:
        return [
            NamespaceInfo(index_namespace="prod", embedding_model="BAAI/bge-m3", revision=5, chunk_count=100, doc_count=10),
            NamespaceInfo(index_namespace="exp_small", embedding_model="BAAI/bge-small-zh-v1.5", revision=1, chunk_count=100, doc_count=10),
        ]

    async def get_doc_index(self, index_namespace: str = "prod") -> DocIndexResponse:
        return DocIndexResponse(
            index_namespace=index_namespace,
            docs=["doc_a.md"],
            heading_paths_by_doc={"doc_a.md": ["战斗 > 伤害"]},
        )

    async def get_doc_preview(self, doc_id: str, index_namespace: str = "prod") -> EvalDocPreviewResponse:
        return EvalDocPreviewResponse(
            doc_id=doc_id,
            index_namespace=index_namespace,
            parents=[
                EvalParentChunkPreview(
                    parent_id="p1",
                    level=2,
                    heading_path="战斗 > 伤害",
                    char_len=12,
                    content="伤害公式说明文本",
                    children=[
                        EvalChildChunkPreview(
                            chunk_id="c1",
                            parent_id="p1",
                            chunk_index=0,
                            heading_path="战斗 > 伤害",
                            char_len=12,
                            content="伤害公式说明文本",
                        )
                    ],
                )
            ],
        )

    async def search_eval(
        self,
        query: str,
        index_namespace: str = "prod",
        config_override: dict[str, Any] | None = None,
        top_k: int | None = None,
    ) -> RetrievalEvalSearchResponse:
        override = dict(config_override or {})
        self.search_calls.append((query, index_namespace, override))
        emb = "BAAI/bge-small-zh-v1.5" if index_namespace == "exp_small" else "BAAI/bge-m3"
        hit_doc = "doc_a.md" if override.get("rrf_k", 60) >= 40 else "doc_other.md"
        return RetrievalEvalSearchResponse(
            hits=[
                RetrievalEvalSearchHit(
                    chunk_id="c1",
                    doc_id=hit_doc,
                    heading_path="战斗 > 伤害",
                    score=0.85,
                    text="伤害计算说明",
                    meta={"doc_id": hit_doc},
                )
            ],
            expanded_heading_paths=["战斗 > 伤害"],
            elapsed_ms=10,
            embedding_model=emb,
            index_namespace=index_namespace,
            revision=5,
        )

    async def reload_admin(self) -> bool:
        self.reloaded_count += 1
        return True

    async def test_rerank(self, payload: dict[str, Any]) -> RerankTestResponse:
        return RerankTestResponse(
            ok=True,
            mode=str(payload.get("rerank_mode", "api")),
            model=str(payload.get("rerank_model", "BAAI/bge-reranker-v2-m3")),
            scores=[0.91, 0.12],
            elapsed_ms=25,
        )


class _FakeConfigWriter(BaseRetrievalConfigWriter):
    def __init__(self, embedding_model: str = "BAAI/bge-m3") -> None:
        self.cfg = RetrievalConfigProxyPayload(embedding_model=embedding_model)
        self.updates: list[RetrievalConfigProxyPayload] = []

    async def get_config(self) -> RetrievalConfigProxyPayload:
        return self.cfg

    async def update_config(self, payload: RetrievalConfigProxyPayload) -> RetrievalConfigProxyPayload:
        self.cfg = payload
        self.updates.append(payload)
        return payload

    async def reset_config(self) -> RetrievalConfigProxyPayload:
        self.cfg = RetrievalConfigProxyPayload()
        return self.cfg


def _seed_dataset(path: Path) -> None:
    items = [
        EvalDatasetItem(id="q1", question="伤害怎么算", expected_docs=["doc_a.md"], expected_heading_paths=["战斗 > 伤害"], eval_retrieval=True),
        EvalDatasetItem(id="q2", question="仅LLM拒答", eval_retrieval=False),
    ]
    path.write_text(
        "\n".join(item.model_dump_json() for item in items) + "\n",
        encoding="utf-8",
    )


@pytest.mark.asyncio
async def test_sweep_sandbox_isolation_and_apply_prod_409_rule(tmp_path: Path) -> None:
    ds_path = tmp_path / "eval_dataset.jsonl"
    _seed_dataset(ds_path)
    repo = JsonlDatasetRepository(ds_path, tmp_path / "eval_dataset.jsonl.bak")
    store = LocalExperimentStore(tmp_path / "exp.jsonl", tmp_path / "jobs.jsonl")
    client = _FakeEvalClient()
    writer = _FakeConfigWriter()
    svc = EvalLabService(repo, store, client, config_writer=writer)

    sweep = await svc.run_retrieval_sweep(
        RetrievalEvalSweepRequest(
            index_namespace="prod",
            base_config={"top_k": 5},
            vary_param="rrf_k",
            values=[20, 60],
            experiment_group="grp_rrf",
        )
    )
    assert len(sweep.runs) == 2
    assert sweep.runs[0].summary.skipped_llm_only == 1
    assert sweep.runs[0].summary.recall == 0.0
    assert sweep.runs[1].summary.recall == 1.0

    trend = await svc.get_trend(group="grp_rrf", namespace="prod")
    assert len(trend.points) == 2

    applied = await svc.apply_run_to_prod(sweep.runs[1].run_id)
    assert applied.applied is True
    assert applied.reloaded is True
    assert writer.cfg.rrf_k == 60
    assert client.reloaded_count == 1

    exp_run = await svc.run_retrieval_eval(
        RetrievalEvalRunRequest(index_namespace="exp_small", config_override={"rrf_k": 80})
    )
    assert exp_run.embedding_model == "BAAI/bge-small-zh-v1.5"
    with pytest.raises(LLMAppError) as exc_info:
        await svc.apply_run_to_prod(exp_run.run_id)
    assert exc_info.value.status_code == 409

    job = await svc.build_sandbox(SandboxBuildRequest(slug="small_v2", embedding_model="BAAI/bge-small-zh-v1.5"))
    assert job.index_namespace == "exp_small_v2"
    with pytest.raises(LLMAppError):
        await svc.drop_sandbox("prod")
    drop_job = await svc.drop_sandbox("exp_small_v2")
    assert drop_job.job_type.value == "drop"


@pytest.mark.asyncio
async def test_eval_lab_sanitizes_readonly_fields_in_config_override(tmp_path: Path) -> None:
    ds_path = tmp_path / "eval_dataset.jsonl"
    _seed_dataset(ds_path)
    ds_repo = JsonlDatasetRepository(ds_path, tmp_path / "eval_dataset.jsonl.bak")
    exp_store = LocalExperimentStore(tmp_path / "exp.jsonl", tmp_path / "jobs.jsonl")
    client = _FakeEvalClient()
    svc = EvalLabService(dataset_repo=ds_repo, experiment_store=exp_store, retrieval_client=client)

    dirty_cfg = {
        "embedding_model": "BAAI/bge-m3",
        "updated_at": "2026-12-14T17:15:56.074411Z",
        "unknown_extra": 123,
        "rrf_k": 55,
    }
    run_report = await svc.run_retrieval_eval(
        RetrievalEvalRunRequest(index_namespace="prod", config_override=dirty_cfg)
    )
    sent_override = client.search_calls[-1][2]
    assert sent_override == {"rrf_k": 55}
    assert "embedding_model" not in run_report.retrieval_params
    assert "updated_at" not in run_report.retrieval_params

    sweep_res = await svc.run_retrieval_sweep(
        RetrievalEvalSweepRequest(
            index_namespace="prod",
            vary_param="top_k",
            values=[3, 5],
            base_config=dirty_cfg,
        )
    )
    assert len(sweep_res.runs) == 2
    assert client.search_calls[-1][2] == {"rrf_k": 55, "top_k": 5}


def test_eval_lab_router_endpoints_and_e2e_compat(tmp_path: Path) -> None:
    ds_path = tmp_path / "eval_dataset.jsonl"
    _seed_dataset(ds_path)
    settings = LLMAppSettings(
        eval_dataset_path=ds_path,
        eval_dataset_backup_path=tmp_path / "eval_dataset.jsonl.bak",
        eval_e2e_runs_dir=tmp_path / "e2e_runs",
        badcases_path=tmp_path / "badcases.jsonl",
        workbench_state_path=tmp_path / "wb.json",
        eval_experiments_path=tmp_path / "exp.jsonl",
        sandbox_jobs_path=tmp_path / "jobs.jsonl",
    )
    app = create_app(settings=settings)
    fake_client = _FakeEvalClient()
    app.state.dataset_lab_service._client = fake_client
    app.state.eval_lab_service._client = fake_client
    app.state.eval_lab_service._config_writer = _FakeConfigWriter()

    with TestClient(app) as tc:
        assert tc.get("/api/eval/runs").status_code == 200
        assert tc.get("/api/eval/datasets").json()["total"] == 2
        assert tc.post("/api/eval/datasets/validate").json()["valid"] is True
        run_resp = tc.post("/api/eval/retrieval/run", json={"index_namespace": "prod", "config_override": {"rrf_k": 60}})
        assert run_resp.status_code == 200
        run_id = run_resp.json()["run_id"]
        assert tc.get("/api/eval/experiments").status_code == 200
        assert tc.get(f"/api/eval/experiments/{run_id}").status_code == 200
        assert tc.get(f"/api/eval/experiments/trend?baseline_id={run_id}&vary_param=rrf_k").status_code == 200
        assert tc.post("/api/eval/rerank/test", json={"rerank_mode": "api", "rerank_model": "BAAI/bge-reranker-v2-m3"}).json()["ok"] is True
        assert tc.post("/api/eval/sandbox/build", json={"slug": "test_ns", "embedding_model": "BAAI/bge-m3"}).status_code == 200
        assert tc.get("/api/eval/sandbox").status_code == 200
        assert tc.delete("/api/eval/sandbox/prod").status_code == 400
        assert tc.post(f"/api/eval/runs/{run_id}/apply-prod").status_code == 200
        assert tc.delete(f"/api/eval/experiments/{run_id}").json()["deleted"] is True
        assert tc.get(f"/api/eval/experiments/{run_id}").status_code == 404


def test_eval_lab_architecture_and_isolation_redlines() -> None:
    forbidden = {"rag_core", "retrieval_mcp", "ingestion", "chromadb", "chunker", "cleaner", "rank_bm25", "jieba", "sentence_transformers"}
    forbidden_prefixes = ("engine.retrieval", "engine.ingestion", "engine.db_mcp")
    root = Path(__file__).resolve().parents[1]
    targets = list((root / "eval_lab").glob("*.py")) + [root / "api" / "eval_lab_router.py"]
    for path in targets:
        text = path.read_text(encoding="utf-8")
        lines = text.splitlines()
        assert len(lines) <= 500, f"{path.name} exceeds 500 lines: {len(lines)}"
        tree = ast.parse(text)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0] not in forbidden
                    assert not alias.name.startswith(forbidden_prefixes)
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert node.module.split(".")[0] not in forbidden
                assert not node.module.startswith(forbidden_prefixes)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                func_lines = (node.end_lineno or node.lineno) - node.lineno + 1
                assert func_lines <= 60, f"{path.name}:{node.name} has {func_lines} lines"
                if path.name == "eval_lab_router.py" and node.decorator_list:
                    assert func_lines <= 30, f"Route {node.name} has {func_lines} lines"


def test_eval_lab_doc_preview_and_single_search_routes(tmp_path: Path) -> None:
    app = create_app(LLMAppSettings(eval_dataset_path=tmp_path / "ds.jsonl"))
    client = TestClient(app)
    app.state.eval_lab_service._client = _FakeEvalClient()
    app.state.dataset_lab_service._client = _FakeEvalClient()

    idx_resp = client.get("/api/eval/doc-index")
    assert idx_resp.status_code == 200
    assert idx_resp.json()["docs"] == ["doc_a.md"]

    prev_resp = client.get("/api/eval/doc-preview", params={"doc_id": "doc_a.md"})
    assert prev_resp.status_code == 200
    parents = prev_resp.json()["parents"]
    assert len(parents) == 1
    assert parents[0]["children"][0]["chunk_id"] == "c1"

    search_resp = client.post("/api/eval/search", json={"query": "伤害怎么算", "top_k": 4})
    assert search_resp.status_code == 200
    assert search_resp.json()["hits"][0]["doc_id"] == "doc_a.md"
