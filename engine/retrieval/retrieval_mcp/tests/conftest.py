"""retrieval_mcp 测试公共夹具（Mock Retriever / Embedder 与隔离临时存储）。"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from engine.retrieval.retrieval_mcp.config import RetrievalMCPSettings


@pytest.fixture(autouse=True)
def _isolate_local_backend_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """默认单测隔离本机 .env 中的 STORAGE_BACKEND/PROJECT_PACK，避免未启本地 PG 时误报 500。"""
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("PROJECT_PACK", "")


def make_sample_parents(hash_a: str = "hash_a_v1", hash_b: str = "hash_b_v1") -> dict[str, dict[str, Any]]:
    """构造覆盖两篇文档与多级章节的 parents.json 测试数据。"""
    return {
        "planet_dev.md#DOC": {
            "parent_id": "planet_dev.md#DOC",
            "doc_id": "planet_dev.md",
            "level": 0,
            "heading_path": "星球开发系统",
            "text": "# 星球开发系统\n\n## 体力\n自然恢复上限100体力，每6分钟恢复1点。\n\n## 资源点\n### 建设\n建设分0-3星。",
            "char_len": 60,
            "content_hash": hash_a,
        },
        "planet_dev.md#C1": {
            "parent_id": "planet_dev.md#C1",
            "doc_id": "planet_dev.md",
            "level": 2,
            "heading_path": "星球开发系统 > 体力",
            "text": "## 体力\n自然恢复上限100体力，每6分钟恢复1点。",
            "char_len": 25,
            "content_hash": "sec_c1",
        },
        "planet_dev.md#C2": {
            "parent_id": "planet_dev.md#C2",
            "doc_id": "planet_dev.md",
            "level": 2,
            "heading_path": "星球开发系统 > 资源点",
            "text": "## 资源点\n资源点产出随等级提升。",
            "char_len": 18,
            "content_hash": "sec_c2",
        },
        "planet_dev.md#C2S1": {
            "parent_id": "planet_dev.md#C2S1",
            "doc_id": "planet_dev.md",
            "level": 3,
            "heading_path": "星球开发系统 > 资源点 > 建设",
            "text": "### 建设\n建设分0-3星，每次消耗道具。",
            "char_len": 20,
            "content_hash": "sec_c2s1",
        },
        "arena_rules.md#DOC": {
            "parent_id": "arena_rules.md#DOC",
            "doc_id": "arena_rules.md",
            "level": 0,
            "heading_path": "竞技场规则",
            "text": "# 竞技场规则\n\n## 赛季结算\n每周一凌晨5点结算段位奖励。",
            "char_len": 32,
            "content_hash": hash_b,
        },
        "arena_rules.md#C1": {
            "parent_id": "arena_rules.md#C1",
            "doc_id": "arena_rules.md",
            "level": 2,
            "heading_path": "竞技场规则 > 赛季结算",
            "text": "## 赛季结算\n每周一凌晨5点结算段位奖励。",
            "char_len": 22,
            "content_hash": "sec_arena_c1",
        },
    }


def write_parents_file(path: Path, data: dict[str, dict[str, Any]], bump_mtime: float | None = None) -> None:
    """写入 parents.json，并可选显式推进 mtime 以避免文件系统时间戳精度抖动。"""
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    if bump_mtime is not None:
        os.utime(path, (bump_mtime, bump_mtime))


class FakeEmbedModel:
    """确定性轻量字符特征向量编码器（避免测试加载真实 bge-m3 权重）。"""

    _DIM = 16

    def __init__(self) -> None:
        self.encode_calls: int = 0

    def encode(self, texts: list[str] | str, normalize_embeddings: bool = True) -> np.ndarray:
        self.encode_calls += 1
        items = [texts] if isinstance(texts, str) else list(texts)
        rows: list[np.ndarray] = []
        for text in items:
            vec = np.zeros(self._DIM, dtype=np.float32)
            for ch in text.strip().lower():
                vec[ord(ch) % self._DIM] += 1.0
            if normalize_embeddings:
                norm = float(np.linalg.norm(vec))
                if norm > 0:
                    vec = vec / norm
            rows.append(vec)
        return np.vstack(rows) if rows else np.zeros((0, self._DIM), dtype=np.float32)


class FakeRegistry:
    """模拟 RuntimeRegistry，追踪 cache 失效与 embed model 获取。"""

    def __init__(self, embed_model: FakeEmbedModel) -> None:
        self._embed_model = embed_model
        self.invalidate_count: int = 0

    def invalidate_cache(self) -> None:
        self.invalidate_count += 1

    def get_embed_model(self, _model_name: str) -> FakeEmbedModel:
        return self._embed_model


class FakeRetriever:
    """模拟 HybridRetriever.retrieve_structured 接口。"""

    def __init__(self, embed_model: FakeEmbedModel | None = None) -> None:
        self.registry = FakeRegistry(embed_model or FakeEmbedModel())
        self.calls: list[dict[str, Any]] = []
        self.next_response: dict[str, Any] | None = None

    def retrieve_structured(
        self,
        question: str,
        cfg: Any = None,
        refusal_threshold: float = 0.30,
    ) -> dict[str, Any]:
        self.calls.append(
            {
                "question": question,
                "cfg": cfg,
                "refusal_threshold": refusal_threshold,
            }
        )
        if self.next_response is not None:
            return self.next_response
        return {
            "query": question,
            "expand_mode": "auto",
            "top1_score": 0.88,
            "low_confidence": False,
            "refusal_threshold_hint": refusal_threshold,
            "retrieval_ms": 12,
            "chunks": [
                {
                    "index": 1,
                    "doc_id": "planet_dev.md",
                    "doc_hash": "hash_a_v1",
                    "parent_id": "planet_dev.md#C1",
                    "heading_path": "星球开发系统 > 体力",
                    "score": 0.88,
                    "expanded_text": "## 体力\n自然恢复上限100体力，每6分钟恢复1点。",
                    "debug_scores": {"dense": 0.81, "bm25": 6.4, "rrf": 0.032, "rerank": 0.88},
                }
            ],
        }


@pytest.fixture()
def tmp_parents_path(tmp_path: Path) -> Path:
    path = tmp_path / "parents.json"
    write_parents_file(path, make_sample_parents())
    return path


@pytest.fixture()
def test_settings(tmp_path: Path, tmp_parents_path: Path) -> RetrievalMCPSettings:
    return RetrievalMCPSettings().model_copy(
        update={
            "parents_path": tmp_parents_path,
            "golden_qa_path": tmp_path / "data_store" / "golden_qa.jsonl",
            "admin_token": "",
        }
    )
