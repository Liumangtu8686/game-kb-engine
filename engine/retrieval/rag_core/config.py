"""检索配置契约与控制变量 Diff 计算。"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from engine.retrieval.rag_core.constants import (
    API_RERANK_MODE,
    DEFAULT_BM25_B,
    DEFAULT_BM25_K1,
    DEFAULT_BM25_TOP_N,
    DEFAULT_BM25_WEIGHT,
    DEFAULT_DENSE_TOP_N,
    DEFAULT_DENSE_WEIGHT,
    DEFAULT_EMBEDDING_MODEL,
    DEFAULT_EXPAND_BUDGET,
    DEFAULT_EXPAND_MODE,
    DEFAULT_LOCAL_RERANK_MODEL,
    DEFAULT_MAX_CHUNKS_PER_DOC,
    DEFAULT_MIN_SCORE,
    DEFAULT_RERANK_API_TIMEOUT_SEC,
    DEFAULT_RERANK_MODE,
    DEFAULT_RERANK_PROVIDER,
    DEFAULT_RERANK_TOP_N,
    DEFAULT_RRF_K,
    DEFAULT_TOP_K,
    PRODUCTION_API_RERANK_MODEL,
    PRODUCTION_BM25_TOP_N,
    PRODUCTION_DENSE_TOP_N,
    PRODUCTION_EMBEDDING_MODEL,
    PRODUCTION_MAX_CHUNKS_PER_DOC,
    PRODUCTION_MIN_SCORE,
    PRODUCTION_RERANK_TOP_N,
    PRODUCTION_RRF_K,
    PRODUCTION_TOP_K,
)

_ALWAYS_DIFF_KEYS = (
    "enable_dense",
    "enable_bm25",
    "enable_rerank",
    "top_k",
    "min_score",
    "dedup_parent",
    "max_chunks_per_doc",
    "expand",
    "budget",
    "only_ready",
    "only_retrieval_eligible",
)
_DENSE_DIFF_KEYS = ("embedding_model", "dense_top_n")
_BM25_DIFF_KEYS = ("bm25_top_n", "bm25_k1", "bm25_b", "use_game_dict")
_FUSION_DIFF_KEYS = ("enable_rrf", "dense_weight", "bm25_weight")
_RERANK_DIFF_KEYS = ("rerank_mode", "rerank_model", "rerank_top_n")
_RERANK_API_DIFF_KEYS = ("rerank_api_provider", "rerank_api_url")


@dataclass
class RetrievalConfig:
    """单次检索实验的完整可控参数集合（默认值保持与既有历史评测报告兼容）。"""

    embedding_model: str = DEFAULT_EMBEDDING_MODEL
    enable_dense: bool = True
    dense_top_n: int = DEFAULT_DENSE_TOP_N

    enable_bm25: bool = False
    bm25_top_n: int = DEFAULT_BM25_TOP_N
    bm25_k1: float = DEFAULT_BM25_K1
    bm25_b: float = DEFAULT_BM25_B
    use_game_dict: bool = True

    enable_rrf: bool = True
    rrf_k: int = DEFAULT_RRF_K
    dense_weight: float = DEFAULT_DENSE_WEIGHT
    bm25_weight: float = DEFAULT_BM25_WEIGHT

    enable_rerank: bool = False
    rerank_mode: str = DEFAULT_RERANK_MODE
    rerank_model: str = DEFAULT_LOCAL_RERANK_MODEL
    rerank_top_n: int = DEFAULT_RERANK_TOP_N
    rerank_api_provider: str = DEFAULT_RERANK_PROVIDER
    rerank_api_url: str = ""
    rerank_api_key: str = ""
    rerank_api_timeout: float = DEFAULT_RERANK_API_TIMEOUT_SEC

    top_k: int = DEFAULT_TOP_K
    min_score: float = DEFAULT_MIN_SCORE
    dedup_parent: bool = False
    max_chunks_per_doc: int = DEFAULT_MAX_CHUNKS_PER_DOC
    expand: str = DEFAULT_EXPAND_MODE
    budget: int = DEFAULT_EXPAND_BUDGET
    only_ready: bool = False
    only_retrieval_eligible: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def to_safe_dict(self) -> dict[str, Any]:
        """导出可持久化配置，自动剥离线上 API Key。"""
        data = asdict(self)
        data["rerank_api_key"] = ""
        return data

    @classmethod
    def production_default(cls, top_k: int = PRODUCTION_TOP_K) -> RetrievalConfig:
        """返回已冻结的生产级最优检索配置（供 retrieval_mcp 直接调用）。"""
        return cls(
            embedding_model=PRODUCTION_EMBEDDING_MODEL,
            enable_dense=True,
            dense_top_n=PRODUCTION_DENSE_TOP_N,
            enable_bm25=True,
            bm25_top_n=PRODUCTION_BM25_TOP_N,
            bm25_k1=DEFAULT_BM25_K1,
            bm25_b=DEFAULT_BM25_B,
            use_game_dict=False,
            enable_rrf=True,
            rrf_k=PRODUCTION_RRF_K,
            dense_weight=DEFAULT_DENSE_WEIGHT,
            bm25_weight=DEFAULT_BM25_WEIGHT,
            enable_rerank=True,
            rerank_mode=API_RERANK_MODE,
            rerank_api_provider=DEFAULT_RERANK_PROVIDER,
            rerank_model=PRODUCTION_API_RERANK_MODEL,
            rerank_top_n=PRODUCTION_RERANK_TOP_N,
            top_k=top_k,
            min_score=PRODUCTION_MIN_SCORE,
            dedup_parent=True,
            max_chunks_per_doc=PRODUCTION_MAX_CHUNKS_PER_DOC,
            expand=DEFAULT_EXPAND_MODE,
            budget=DEFAULT_EXPAND_BUDGET,
        )

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> RetrievalConfig:
        """容错反序列化（兼容旧历史报告中的 model 字段与缺失新字段）。"""
        src = dict(raw or {})
        if "embedding_model" not in src and "model" in src:
            src["embedding_model"] = src["model"]
        defaults = asdict(cls())
        merged: dict[str, Any] = {}
        for key, default_val in defaults.items():
            val = src.get(key)
            if val is None:
                merged[key] = default_val
            elif isinstance(default_val, bool):
                merged[key] = bool(val)
            elif isinstance(default_val, int):
                merged[key] = int(val)
            elif isinstance(default_val, float):
                merged[key] = float(val)
            else:
                merged[key] = str(val)
        return cls(**merged)


def _diff_keys(a: dict[str, Any], b: dict[str, Any], keys: tuple[str, ...]) -> list[str]:
    return [k for k in keys if a[k] != b[k]]


def diff_configs(base_cfg: dict[str, Any], target_cfg: dict[str, Any]) -> list[str]:
    """计算两份配置的有效变更参数（自动忽略休眠模块的子参数）。"""
    a = RetrievalConfig.from_dict(base_cfg).to_dict()
    b = RetrievalConfig.from_dict(target_cfg).to_dict()
    diffs = _diff_keys(a, b, _ALWAYS_DIFF_KEYS)

    if a["enable_dense"] and b["enable_dense"]:
        diffs.extend(_diff_keys(a, b, _DENSE_DIFF_KEYS))
    if a["enable_bm25"] and b["enable_bm25"]:
        diffs.extend(_diff_keys(a, b, _BM25_DIFF_KEYS))
    if a["enable_dense"] and a["enable_bm25"] and b["enable_dense"] and b["enable_bm25"]:
        diffs.extend(_diff_keys(a, b, _FUSION_DIFF_KEYS))
        if a["enable_rrf"] and b["enable_rrf"] and a["rrf_k"] != b["rrf_k"]:
            diffs.append("rrf_k")
    if a["enable_rerank"] and b["enable_rerank"]:
        diffs.extend(_diff_keys(a, b, _RERANK_DIFF_KEYS))
        if a["rerank_mode"] == API_RERANK_MODE and b["rerank_mode"] == API_RERANK_MODE:
            diffs.extend(_diff_keys(a, b, _RERANK_API_DIFF_KEYS))
    return diffs
