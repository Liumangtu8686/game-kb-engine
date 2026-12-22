"""多模型 Chroma 向量索引隔离管理、文档增量同步与运行时缓存注册表。"""
from __future__ import annotations

import json
import logging
from pathlib import Path
import threading
from typing import Any, Callable

import chromadb

import indexer as indexer_mod
from engine.retrieval.rag_core.bm25_engine import BM25Engine
from engine.retrieval.rag_core.constants import (
    BASE_DIR,
    CHROMA_ADD_BATCH_SIZE,
    COLLECTION_NAME,
    EMBEDDING_PRESETS,
    INDICES_ROOT,
    LEGACY_CHROMA_DIR,
    PARENTS_PATH,
    PROGRESS_ENCODE_FULL,
    PROGRESS_ENCODE_INC,
    PROGRESS_LOAD_FULL,
    PROGRESS_LOAD_INC,
    PROGRESS_SCAN,
    PROGRESS_TOTAL,
    PROGRESS_WRITE_FULL,
    PROGRESS_WRITE_INC,
    ROOT_MANIFEST_PATH,
)
from engine.retrieval.rag_core.corpus_scanner import (
    index_dir_for_model,
    index_manifest_path,
    load_bm25_corpus,
    read_json_safe,
    scan_data_doc_hashes,
    scan_data_documents,
)
from engine.retrieval.rag_core.exceptions import IndexNotBuiltError
from engine.retrieval.rag_core.interfaces import BaseSparseRetriever

logger = logging.getLogger(__name__)
ProgressCallback = Callable[[str, str, int, int], None]


def _notify(cb: ProgressCallback | None, step: str, message: str, done: int) -> None:
    if cb is not None:
        cb(step, message, done, PROGRESS_TOTAL)


def _flatten_doc_chunks(docs_map: dict[str, Any], doc_ids: list[str]) -> tuple[list[str], list[str], list[str], list[dict[str, Any]]]:
    ids, texts, embed_texts, metas = [], [], [], []
    for did in doc_ids:
        entry = docs_map[did]
        ids.extend(entry["ids"])
        texts.extend(entry["texts"])
        embed_texts.extend(entry["embed_texts"])
        metas.extend(entry["metadatas"])
    return ids, texts, embed_texts, metas


class RuntimeRegistry:
    """统一管理 Embedding 模型、CrossEncoder、Chroma 多模型索引与稀疏检索器。"""

    def __init__(self, bm25: BaseSparseRetriever | None = None) -> None:
        self._lock = threading.RLock()
        self._embed_models: dict[str, Any] = {}
        self._rerank_models: dict[str, Any] = {}
        self._collections: dict[str, Any] = {}
        self._parents: dict[str, dict[str, Any]] | None = None
        self.bm25: BaseSparseRetriever = bm25 or BM25Engine(corpus_loader=load_bm25_corpus)

    def get_parents(self) -> dict[str, dict[str, Any]]:
        if self._parents is None:
            self._parents = json.loads(PARENTS_PATH.read_text(encoding="utf-8"))
        return self._parents

    def invalidate_cache(self) -> None:
        with self._lock:
            self._parents = None
        self.bm25.invalidate_cache()

    def get_embed_model(self, model_name: str) -> Any:
        with self._lock:
            if model_name not in self._embed_models:
                from sentence_transformers import SentenceTransformer
                self._embed_models[model_name] = SentenceTransformer(model_name, trust_remote_code=True)
            return self._embed_models[model_name]

    def get_rerank_model(self, rerank_model: str) -> Any:
        with self._lock:
            if rerank_model not in self._rerank_models:
                from sentence_transformers import CrossEncoder
                self._rerank_models[rerank_model] = CrossEncoder(rerank_model, trust_remote_code=True)
            return self._rerank_models[rerank_model]

    def get_collection(self, model_name: str) -> Any:
        with self._lock:
            if model_name in self._collections:
                return self._collections[model_name]
            idir = index_dir_for_model(model_name)
            if not idir.exists():
                raise IndexNotBuiltError(f"模型 {model_name} 尚未构建向量索引，请先构建索引。")
            client = chromadb.PersistentClient(path=str(idir))
            col = client.get_collection(COLLECTION_NAME)
            self._collections[model_name] = col
            return col

    def _read_model_manifest(self, model_name: str) -> dict[str, Any] | None:
        manifest = read_json_safe(index_manifest_path(model_name))
        if manifest is not None:
            return manifest
        if model_name.strip() == indexer_mod.MODEL_NAME and LEGACY_CHROMA_DIR.exists():
            return read_json_safe(ROOT_MANIFEST_PATH)
        return None

    def _compute_doc_diff(self, manifest_obj: dict[str, Any] | None, current_hashes: dict[str, str]) -> dict[str, Any]:
        if not manifest_obj or manifest_obj.get("chunk_config") != indexer_mod.CHUNK_CONFIG:
            reason = "missing_manifest" if not manifest_obj else "chunk_config_changed"
            return {
                "need_full": True, "reason": reason,
                "added": sorted(current_hashes), "modified": [], "deleted": [], "unchanged": [],
            }
        old_hashes = {d["doc_id"]: d.get("content_hash", "") for d in manifest_obj.get("docs", []) if d.get("doc_id")}
        return {
            "need_full": False,
            "reason": "",
            "added": sorted(d for d in current_hashes if d not in old_hashes),
            "modified": sorted(d for d in current_hashes if d in old_hashes and current_hashes[d] != old_hashes[d]),
            "deleted": sorted(d for d in old_hashes if d not in current_hashes),
            "unchanged": sorted(d for d in current_hashes if d in old_hashes and current_hashes[d] == old_hashes[d]),
        }

    def _collect_known_models(self) -> dict[str, dict[str, Any]]:
        seen = {preset["id"]: dict(preset) for preset in EMBEDDING_PRESETS}
        if not INDICES_ROOT.exists():
            return seen
        for sub in sorted(INDICES_ROOT.iterdir()):
            manifest = read_json_safe(sub / "manifest.json") if sub.is_dir() else None
            if not manifest:
                continue
            mid = manifest.get("model", sub.name)
            if mid not in seen:
                seen[mid] = {
                    "id": mid, "label": f"{mid}（自定义模型）",
                    "max_tokens": manifest.get("max_tokens", "-"),
                    "dim": manifest.get("dim", "-"), "note": "已构建独立向量索引",
                }
        return seen

    def list_model_statuses(self) -> list[dict[str, Any]]:
        current_hashes = scan_data_doc_hashes()
        out: list[dict[str, Any]] = []
        for mid, info in self._collect_known_models().items():
            idir = index_dir_for_model(mid)
            is_legacy = mid.strip() == indexer_mod.MODEL_NAME
            indexed = (is_legacy and LEGACY_CHROMA_DIR.exists()) or (idir / "manifest.json").exists()
            manifest = self._read_model_manifest(mid) if indexed else None
            diff = self._compute_doc_diff(manifest, current_hashes) if indexed else None
            pa, pm, pd = (len(diff["added"]), len(diff["modified"]), len(diff["deleted"])) if diff else (0, 0, 0)
            out.append({
                **info, "indexed": indexed,
                "up_to_date": bool(diff and not diff["need_full"] and (pa + pm + pd) == 0),
                "pending_added": pa, "pending_modified": pm, "pending_deleted": pd,
                "children": manifest.get("children", 0) if manifest else 0,
                "dim": manifest.get("dim", info.get("dim", "-")) if manifest else info.get("dim", "-"),
                "index_dir": str(idir.relative_to(BASE_DIR)) if idir.is_relative_to(BASE_DIR) else str(idir),
            })
        return out

    def _batch_add_to_collection(
        self, col: Any, ids: list[str], vectors: Any, texts: list[str], metadatas: list[dict[str, Any]]
    ) -> None:
        emb_list = vectors.tolist() if hasattr(vectors, "tolist") else list(vectors)
        for start in range(0, len(ids), CHROMA_ADD_BATCH_SIZE):
            end = start + CHROMA_ADD_BATCH_SIZE
            col.add(ids=ids[start:end], embeddings=emb_list[start:end], documents=texts[start:end], metadatas=metadatas[start:end])

    def _write_manifests(
        self, model_name: str, dim: Any, max_tokens: Any, total_children: int,
        all_parents: dict[str, Any], manifest_docs: list[dict[str, Any]],
    ) -> None:
        mpath = index_manifest_path(model_name)
        mpath.parent.mkdir(parents=True, exist_ok=True)
        mpath.write_text(json.dumps({
            "model": model_name, "dim": dim, "max_tokens": max_tokens,
            "chunk_config": indexer_mod.CHUNK_CONFIG, "children": total_children,
            "parents": len(all_parents), "docs": manifest_docs,
        }, ensure_ascii=False, indent=1), encoding="utf-8")
        PARENTS_PATH.write_text(json.dumps(all_parents, ensure_ascii=False, indent=1), encoding="utf-8")
        if model_name.strip() == indexer_mod.MODEL_NAME:
            ROOT_MANIFEST_PATH.write_text(json.dumps({
                "model": model_name, "chunk_config": indexer_mod.CHUNK_CONFIG,
                "children": total_children, "parents": len(all_parents),
                "docs": manifest_docs, "qc_warnings": [],
            }, ensure_ascii=False, indent=1), encoding="utf-8")

    def _bootstrap_manifest_from_collection(self, model_name: str, col: Any) -> dict[str, Any] | None:
        manifest = read_json_safe(index_manifest_path(model_name))
        if manifest is not None:
            return manifest
        if not (model_name.strip() == indexer_mod.MODEL_NAME and LEGACY_CHROMA_DIR.exists()):
            return None
        col_metas = (col.get(include=["metadatas"]) or {}).get("metadatas") or []
        col_counts, col_hashes = {}, {}
        for meta in col_metas:
            did = (meta or {}).get("doc_id")
            if not did:
                continue
            col_counts[did] = col_counts.get(did, 0) + 1
            if (meta or {}).get("doc_hash"):
                col_hashes[did] = meta["doc_hash"]
        if col_counts and len(col_hashes) == len(col_counts):
            return {
                "model": model_name, "chunk_config": indexer_mod.CHUNK_CONFIG, "children": len(col_metas),
                "docs": [{"doc_id": d, "content_hash": col_hashes[d], "children": c} for d, c in sorted(col_counts.items())],
            }
        root_m = read_json_safe(ROOT_MANIFEST_PATH)
        if not root_m or root_m.get("chunk_config") != indexer_mod.CHUNK_CONFIG:
            return None
        root_docs = {d["doc_id"]: d for d in root_m.get("docs", [])}
        is_matched = (
            sum(col_counts.values()) == root_m.get("children")
            and set(col_counts) == set(root_docs)
            and all(col_counts.get(d) == info.get("children") for d, info in root_docs.items())
        )
        return root_m if is_matched else None

    def _run_incremental_update(
        self, model_name: str, idir: Path, col: Any, existing_manifest: dict[str, Any],
        diff: dict[str, Any], scanned: dict[str, Any], progress_cb: ProgressCallback | None,
    ) -> dict[str, Any]:
        added, modified, deleted, unchanged = diff["added"], diff["modified"], diff["deleted"], diff["unchanged"]
        dim, max_tokens = existing_manifest.get("dim", "-"), existing_manifest.get("max_tokens", "-")
        if not added and not modified and not deleted:
            self._write_manifests(model_name, dim, max_tokens, col.count(), scanned["parents"], scanned["manifest_docs"])
            _notify(progress_cb, "done", f"模型 {model_name} 索引已是最新（{len(unchanged)} 篇无需重算）", PROGRESS_TOTAL)
            return self._build_result(model_name, "noop", False, False, col.count(), 0, 0, 0, 0, len(unchanged), dim, idir)

        remove_docs = set(modified) | set(deleted)
        col_all = col.get(include=["metadatas"]) if remove_docs else {}
        ids_to_delete = [
            cid for cid, meta in zip(col_all.get("ids") or [], col_all.get("metadatas") or [])
            if (meta or {}).get("doc_id") in remove_docs
        ]
        inc_ids, inc_texts, inc_embeds, inc_metas = _flatten_doc_chunks(scanned["docs"], added + modified)
        vectors = None
        if inc_embeds:
            _notify(progress_cb, "loading_model", f"增量更新（+{len(added)}/~{len(modified)}/-{len(deleted)}），加载 {model_name}...", PROGRESS_LOAD_INC)
            model = self.get_embed_model(model_name)
            _notify(progress_cb, "encoding", f"增量编码 {len(inc_embeds)} 个子块（跳过 {len(unchanged)} 篇未变文档）...", PROGRESS_ENCODE_INC)
            vectors = model.encode(inc_embeds, normalize_embeddings=True, show_progress_bar=False)
            dim, max_tokens = int(vectors.shape[1]), getattr(model, "max_seq_length", max_tokens)

        _notify(progress_cb, "writing_db", f"正在增量写入向量库 {idir.name}...", PROGRESS_WRITE_INC)
        with self._lock:
            if ids_to_delete:
                col.delete(ids=ids_to_delete)
            if inc_ids and vectors is not None:
                self._batch_add_to_collection(col, inc_ids, vectors, inc_texts, inc_metas)

        total_children = col.count()
        self._write_manifests(model_name, dim, max_tokens, total_children, scanned["parents"], scanned["manifest_docs"])
        self.invalidate_cache()
        _notify(progress_cb, "done", f"增量更新完成：+{len(added)}/~{len(modified)}/-{len(deleted)}（总 {total_children} 块）", PROGRESS_TOTAL)
        return self._build_result(model_name, "incremental", True, True, total_children, len(inc_ids), len(added), len(modified), len(deleted), len(unchanged), dim, idir)

    def _run_full_build(
        self, model_name: str, idir: Path, mode: str, scanned: dict[str, Any], progress_cb: ProgressCallback | None,
    ) -> dict[str, Any]:
        _notify(progress_cb, "loading_model", f"正在加载 Embedding 模型：{model_name}", PROGRESS_LOAD_FULL)
        model = self.get_embed_model(model_name)
        ids, texts, embed_texts, metas = _flatten_doc_chunks(scanned["docs"], list(scanned["docs"].keys()))

        _notify(progress_cb, "encoding", f"正在全量编码 {len(embed_texts)} 个子块（模型: {model_name}）...", PROGRESS_ENCODE_FULL)
        vectors = model.encode(embed_texts, normalize_embeddings=True, show_progress_bar=False) if embed_texts else []
        dim = int(vectors.shape[1]) if embed_texts else 0

        _notify(progress_cb, "writing_db", f"正在写入独立向量库：{idir.name}...", PROGRESS_WRITE_FULL)
        with self._lock:
            self._collections.pop(model_name, None)
            idir.mkdir(parents=True, exist_ok=True)
            client = chromadb.PersistentClient(path=str(idir))
            try:
                client.delete_collection(COLLECTION_NAME)
            except Exception as exc:
                logger.debug("Collection %s not deleted before recreate: %s", COLLECTION_NAME, exc)
            col = client.create_collection(COLLECTION_NAME, metadata={"hnsw:space": "cosine"})
            if ids:
                self._batch_add_to_collection(col, ids, vectors, texts, metas)
            self._collections[model_name] = col

        self._write_manifests(model_name, dim, getattr(model, "max_seq_length", "-"), len(ids), scanned["parents"], scanned["manifest_docs"])
        self.invalidate_cache()
        _notify(progress_cb, "done", f"模型 {model_name} 索引构建完成（{len(ids)} 子块，{dim} 维）", PROGRESS_TOTAL)
        return self._build_result(model_name, mode, True, False, len(ids), len(ids), len(scanned["manifest_docs"]), 0, 0, 0, dim, idir)

    @staticmethod
    def _build_result(
        model_name: str, mode: str, rebuilt: bool, incremental: bool, children: int,
        encoded: int, added: int, modified: int, deleted: int, unchanged: int, dim: Any, idir: Path,
    ) -> dict[str, Any]:
        return {
            "model": model_name, "mode": mode, "rebuilt": rebuilt, "incremental": incremental,
            "up_to_date": True, "children": children, "encoded_children": encoded,
            "added": added, "modified": modified, "deleted": deleted, "unchanged": unchanged,
            "dim": dim, "index_dir": str(idir),
        }

    def build_index(
        self, model_name: str, force_rebuild: bool = False, progress_cb: ProgressCallback | None = None,
    ) -> dict[str, Any]:
        """构建或增量同步指定 Embedding 模型的向量索引。"""
        idir = index_dir_for_model(model_name)
        is_legacy = model_name.strip() == indexer_mod.MODEL_NAME
        _notify(progress_cb, "chunking", "正在扫描 data/ 文档并计算变更差异...", PROGRESS_SCAN)
        scanned = scan_data_documents()
        current_hashes = {did: d["doc_hash"] for did, d in scanned["docs"].items()}
        index_exists = (is_legacy and LEGACY_CHROMA_DIR.exists()) or (idir / "manifest.json").exists()

        if not force_rebuild and index_exists:
            try:
                col = self.get_collection(model_name)
                manifest = self._bootstrap_manifest_from_collection(model_name, col)
                diff = self._compute_doc_diff(manifest, current_hashes) if manifest else None
                if manifest and diff and not diff["need_full"]:
                    return self._run_incremental_update(model_name, idir, col, manifest, diff, scanned, progress_cb)
            except Exception as exc:
                logger.warning("Incremental index sync unavailable for %s, falling back to full build: %s", model_name, exc)

        mode = "full_rebuild" if (force_rebuild or index_exists) else "initial_build"
        return self._run_full_build(model_name, idir, mode, scanned, progress_cb)
