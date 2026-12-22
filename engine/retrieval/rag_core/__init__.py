"""游戏产品文档 RAG 模块化纯检索内核。"""
from engine.retrieval.rag_core.bm25_engine import BM25Engine
from engine.retrieval.rag_core.config import RetrievalConfig, diff_configs
from engine.retrieval.rag_core.constants import (
    BASE_DIR,
    DATA_DIR,
    EMBEDDING_PRESETS,
    INDICES_ROOT,
    LEGACY_CHROMA_DIR,
    PARENTS_PATH,
    RERANK_API_PROVIDERS,
    RERANK_PRESETS,
)
from engine.retrieval.rag_core.corpus_scanner import index_dir_for_model, index_manifest_path, model_slug
from engine.retrieval.rag_core.diagnostics import VectorRankDiagnostics
from engine.retrieval.rag_core.exceptions import IndexNotBuiltError, InvalidConfigError, RAGCoreError, RerankAPIError
from engine.retrieval.rag_core.expander import decide_expand, expand_hits_structured, expand_hits_with_budget
from engine.retrieval.rag_core.index_store import RuntimeRegistry
from engine.retrieval.rag_core.pipeline import HybridRetriever

__all__ = [
    "BASE_DIR",
    "BM25Engine",
    "DATA_DIR",
    "EMBEDDING_PRESETS",
    "HybridRetriever",
    "INDICES_ROOT",
    "IndexNotBuiltError",
    "InvalidConfigError",
    "LEGACY_CHROMA_DIR",
    "PARENTS_PATH",
    "RAGCoreError",
    "RERANK_API_PROVIDERS",
    "RERANK_PRESETS",
    "RerankAPIError",
    "RetrievalConfig",
    "RuntimeRegistry",
    "VectorRankDiagnostics",
    "decide_expand",
    "diff_configs",
    "expand_hits_structured",
    "expand_hits_with_budget",
    "index_dir_for_model",
    "index_manifest_path",
    "model_slug",
]
