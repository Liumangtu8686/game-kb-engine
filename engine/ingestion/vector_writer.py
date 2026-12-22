"""Chroma 向量索引增量写入适配器（兼容 rag_core 多模型目录隔离与元数据契约）。"""
from __future__ import annotations

import logging
from pathlib import Path
import re
from typing import Any, Sequence

from engine.ingestion.config import (
    DEFAULT_CHROMA_BATCH_SIZE,
    DEFAULT_CHROMA_INDICES_ROOT,
    DEFAULT_CHROMA_LEGACY_DIR,
    DEFAULT_COLLECTION_NAME,
    DOC_PARENT_SUFFIX,
    LEGACY_EMBEDDING_MODEL,
)
from engine.ingestion.exceptions import VectorIndexWriteError
from engine.ingestion.interfaces import BaseEmbeddingProvider, BaseVectorIndexWriter
from engine.ingestion.schemas import ChildChunkRecord

logger = logging.getLogger(__name__)
_MODEL_SLUG_RE = re.compile(r"[^A-Za-z0-9._-]+")
_IMAGE_REF_RE = re.compile(r"!\[[^\]]*\]\(([^)]+)\)")
_TBD_MARKER_ZH = "待补充"
_TBD_MARKER_EN = "TBD"


def model_slug(model_name: str) -> str:
    """将模型名转换为安全的目录名（如 BAAI/bge-m3 -> BAAI__bge-m3）。"""
    return _MODEL_SLUG_RE.sub("__", model_name.strip())


def resolve_chroma_dir(model_name: str, explicit_dir: Path | None = None) -> Path:
    """按模型名解析 Chroma 持久化目录，与 rag_core 索引目录规则保持一致。"""
    if explicit_dir is not None:
        return explicit_dir
    if model_name.strip() == LEGACY_EMBEDDING_MODEL:
        return DEFAULT_CHROMA_LEGACY_DIR
    return DEFAULT_CHROMA_INDICES_ROOT / model_slug(model_name)


def _build_embed_text(doc_id: str, child: ChildChunkRecord) -> str:
    stem = Path(doc_id).stem
    crumb = f"[文档: {stem} | 路径: {child.heading_path}]"
    return f"{crumb}\n{child.content}"


def _build_child_metadata(doc_id: str, child: ChildChunkRecord) -> dict[str, str | int | bool]:
    text = child.content
    return {
        "doc_id": doc_id,
        "chunk_index": child.chunk_index,
        "heading_path": child.heading_path,
        "parent_id": child.parent_id,
        "chapter_id": child.chapter_id,
        "doc_parent_id": f"{doc_id}{DOC_PARENT_SUFFIX}",
        "section_ids": ",".join(child.section_ids),
        "chunk_level": "child",
        "content_hash": child.content_hash,
        "has_table": "|" in text,
        "incomplete": (_TBD_MARKER_ZH in text) or (_TBD_MARKER_EN in text),
        "images": ",".join(_IMAGE_REF_RE.findall(text)),
    }


class SentenceTransformerEmbeddingProvider(BaseEmbeddingProvider):
    """基于 SentenceTransformer 的惰性本地向量编码器。"""

    def __init__(self, model_name: str) -> None:
        self._model_name = model_name
        self._model: Any | None = None

    def _get_model(self) -> Any:
        if self._model is None:
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(self._model_name, trust_remote_code=True)
        return self._model

    def encode(self, texts: Sequence[str]) -> list[list[float]]:
        """将输入文本编码为归一化 float 向量列表。"""
        if not texts:
            return []
        try:
            model = self._get_model()
            vectors = model.encode(list(texts), normalize_embeddings=True)
        except Exception as exc:
            raise VectorIndexWriteError(
                f"向量编码失败(model={self._model_name}): {exc}"
            ) from exc
        if hasattr(vectors, "tolist"):
            raw = vectors.tolist()
            return [[float(v) for v in row] for row in raw]
        return [[float(v) for v in row] for row in vectors]


class ChromaVectorIndexWriter(BaseVectorIndexWriter):
    """基于 Chroma PersistentClient 的按文档增量向量写入器。"""

    def __init__(
        self,
        persist_dir: Path,
        embedding_provider: BaseEmbeddingProvider,
        collection_name: str = DEFAULT_COLLECTION_NAME,
        batch_size: int = DEFAULT_CHROMA_BATCH_SIZE,
        client: Any | None = None,
    ) -> None:
        self._persist_dir = Path(persist_dir)
        self._embedding_provider = embedding_provider
        self._collection_name = collection_name
        self._batch_size = max(1, batch_size)
        self._client = client
        self._collection: Any | None = None

    def _get_collection(self) -> Any:
        if self._collection is not None:
            return self._collection
        try:
            if self._client is None:
                import chromadb

                self._persist_dir.mkdir(parents=True, exist_ok=True)
                self._client = chromadb.PersistentClient(path=str(self._persist_dir))
            self._collection = self._client.get_or_create_collection(
                name=self._collection_name,
                metadata={"hnsw:space": "cosine"},
            )
            return self._collection
        except Exception as exc:
            raise VectorIndexWriteError(
                f"打开 Chroma 集合失败(dir={self._persist_dir}, collection={self._collection_name}): {exc}"
            ) from exc

    def delete_doc_chunks(self, doc_id: str) -> None:
        """删除指定 doc_id 在 Chroma 中的全部旧子块。"""
        col = self._get_collection()
        try:
            col.delete(where={"doc_id": doc_id})
        except Exception as exc:
            raise VectorIndexWriteError(f"Chroma 删除文档失败(doc_id={doc_id}): {exc}") from exc

    def upsert_chunks(self, doc_id: str, children: Sequence[ChildChunkRecord]) -> None:
        """先清旧再按批写入指定文档的子块向量与元数据。"""
        self.delete_doc_chunks(doc_id)
        if not children:
            return

        ids = [c.child_id for c in children]
        documents = [c.content for c in children]
        embed_texts = [_build_embed_text(doc_id, c) for c in children]
        metadatas = [_build_child_metadata(doc_id, c) for c in children]
        try:
            embeddings = self._embedding_provider.encode(embed_texts)
        except VectorIndexWriteError:
            raise
        except Exception as exc:
            raise VectorIndexWriteError(f"向量编码调用失败(doc_id={doc_id}): {exc}") from exc

        if len(embeddings) != len(ids):
            raise VectorIndexWriteError(
                f"向量条数与切片数不一致(doc_id={doc_id}): {len(embeddings)} != {len(ids)}"
            )
        self._upsert_batches(doc_id, ids, documents, embeddings, metadatas)

    def _upsert_batches(
        self,
        doc_id: str,
        ids: list[str],
        documents: list[str],
        embeddings: list[list[float]],
        metadatas: list[dict[str, str | int | bool]],
    ) -> None:
        col = self._get_collection()
        try:
            for start in range(0, len(ids), self._batch_size):
                end = start + self._batch_size
                col.upsert(
                    ids=ids[start:end],
                    documents=documents[start:end],
                    embeddings=embeddings[start:end],
                    metadatas=metadatas[start:end],
                )
        except Exception as exc:
            raise VectorIndexWriteError(f"Chroma 写入切片失败(doc_id={doc_id}): {exc}") from exc
        logger.debug("chroma upsert ok doc_id=%s chunks=%d dir=%s", doc_id, len(ids), self._persist_dir)
