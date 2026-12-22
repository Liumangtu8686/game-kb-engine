"""pgvector 统一向量写入器、远程/本地混合编码器与单事务 ACID 入库辅助模块。"""
from __future__ import annotations

from contextlib import contextmanager
import logging
from pathlib import Path
import re
from typing import Any, Iterator, Sequence

import httpx
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from engine.ingestion import pg_sql, pgvector_sql
from engine.ingestion.chunk_directives import build_clean_search_text, strip_uncaptioned_placeholders
from engine.ingestion.config import (
    DEFAULT_EMBED_BATCH_SIZE,
    DEFAULT_EMBED_HTTP_TIMEOUT_SEC,
    DEFAULT_EMBEDDING_MODEL,
    DEFAULT_INDEX_NAMESPACE,
    DEFAULT_PG_CONNECT_TIMEOUT_SEC,
    DEFAULT_PG_POOL_MAX_SIZE,
    DEFAULT_PG_POOL_MIN_SIZE,
    DEFAULT_STALE_REASON,
    DOC_PARENT_SUFFIX,
    INGESTION_EMBED_REMOTE_ENABLED,
    RETRIEVAL_MCP_URL,
)
from engine.ingestion.exceptions import IngestionConfigError, VectorIndexWriteError
from engine.ingestion.interfaces import BaseEmbeddingProvider, BaseVectorIndexWriter
from engine.ingestion.pg_store import mask_dsn
from engine.ingestion.schemas import (
    AnnotationInheritanceResult,
    AnnotationStatus,
    ChildChunkRecord,
    ChunkAnnotationRecord,
    IngestionRunRecord,
    ParentChunkRecord,
    ParsedDocumentBundle,
)
from engine.ingestion.vector_writer import SentenceTransformerEmbeddingProvider

logger = logging.getLogger(__name__)
_IMAGE_REF_RE = re.compile(r"!\[[^\]]*\]\(([^)]+)\)")
_TBD_MARKER_ZH = "待补充"
_TBD_MARKER_EN = "TBD"


def format_pgvector(vec: Sequence[float]) -> str:
    """将 float 向量格式化为 pgvector 字面量字符串。"""
    return "[" + ",".join(f"{float(v):.8f}" for v in vec) + "]"


def build_child_search_text(
    doc_id: str,
    child: ChildChunkRecord,
    aliases: Sequence[str] = (),
) -> str:
    """构造剔除待看图占位符并注入策划别名后的检索文本。"""
    stem = Path(doc_id).stem
    crumb = f"[文档: {stem} | 路径: {child.heading_path}]"
    base_clean = build_clean_search_text(child.search_text or child.content)
    text = f"{crumb}\n{base_clean}" if base_clean else crumb
    cleaned_aliases = [a.strip() for a in aliases if a and a.strip()]
    if cleaned_aliases:
        text = f"{text}\n别名: {', '.join(cleaned_aliases)}"
    return text


def build_pg_child_metadata(
    doc_id: str,
    child: ChildChunkRecord,
    annotation: ChunkAnnotationRecord | None = None,
    doc_metadata: dict[str, Any] | None = None,
    doc_uncaptioned_count: int = 0,
) -> dict[str, Any]:
    """构建 child_chunks.metadata JSONB 负载。"""
    text = child.content
    _, child_uncaptioned = strip_uncaptioned_placeholders(text)
    effective_uncaptioned = max(child.uncaptioned_image_count, child_uncaptioned, doc_uncaptioned_count)
    aliases = list(annotation.aliases) if annotation else []
    linked_tables = list(annotation.linked_db_tables) if annotation else []
    return {
        "doc_id": doc_id,
        "chunk_index": child.chunk_index,
        "heading_path": child.heading_path,
        "parent_id": child.parent_id,
        "chapter_id": child.chapter_id,
        "doc_parent_id": f"{doc_id}{DOC_PARENT_SUFFIX}",
        "section_ids": list(child.section_ids),
        "chunk_level": "child",
        "content_hash": child.content_hash,
        "has_table": "|" in text,
        "incomplete": (_TBD_MARKER_ZH in text) or (_TBD_MARKER_EN in text),
        "images": _IMAGE_REF_RE.findall(text),
        "aliases": aliases,
        "linked_db_tables": linked_tables,
        "doc_metadata": dict(doc_metadata or {}),
        "uncaptioned_image_count": effective_uncaptioned,
    }


def inherit_annotations_in_tx(
    cur: Any,
    doc_id: str,
    sections: Sequence[tuple[str, str]],
) -> AnnotationInheritanceResult:
    """按 (doc_id, heading_path, content_hash) 继承历史标注，内容变化自动标为 needs_reconfirm。"""
    cur.execute(pgvector_sql.SQL_SELECT_ALL_ANNOTATIONS, (doc_id,))
    rows = cur.fetchall()
    exact_keys = {(hp, ch) for hp, ch in sections}
    heading_set = {hp for hp, _ in sections}
    inherited = 0
    reconfirm = 0
    active_list: list[ChunkAnnotationRecord] = []

    for row in rows:
        rec = _row_to_annotation(row)
        target_status = rec.status
        if (rec.heading_path, rec.content_hash) in exact_keys:
            target_status = AnnotationStatus.ACTIVE
            inherited += 1
        elif rec.heading_path in heading_set:
            target_status = AnnotationStatus.NEEDS_RECONFIRM
            reconfirm += 1
        if target_status != rec.status:
            cur.execute(pgvector_sql.SQL_UPDATE_ANNOTATION_STATUS, (target_status.value, rec.annotation_id))
            rec = rec.model_copy(update={"status": target_status})
        if rec.status == AnnotationStatus.ACTIVE:
            active_list.append(rec)

    return AnnotationInheritanceResult(
        inherited_count=inherited,
        reconfirm_count=reconfirm,
        active_annotations=active_list,
    )


def _row_to_annotation(row: tuple[Any, ...]) -> ChunkAnnotationRecord:
    aid, did, hp, ch, aliases, tables, ignored, notes, status_raw = row
    try:
        status_val = AnnotationStatus(str(status_raw or AnnotationStatus.ACTIVE.value))
    except ValueError:
        status_val = AnnotationStatus.ACTIVE
    return ChunkAnnotationRecord(
        annotation_id=str(aid),
        doc_id=str(did),
        heading_path=str(hp),
        content_hash=str(ch),
        aliases=list(aliases or []),
        linked_db_tables=list(tables or []),
        is_ignored=bool(ignored),
        custom_notes=str(notes or ""),
        status=status_val,
    )


class RemoteOrLocalEmbeddingProvider(BaseEmbeddingProvider):
    """优先调用 8790 /internal/embed，不可达或模型不一致时优雅回退本地模型。"""

    def __init__(
        self,
        model_name: str = DEFAULT_EMBEDDING_MODEL,
        retrieval_mcp_url: str = RETRIEVAL_MCP_URL,
        embed_remote_enabled: bool = INGESTION_EMBED_REMOTE_ENABLED,
        timeout_sec: float = DEFAULT_EMBED_HTTP_TIMEOUT_SEC,
        batch_size: int = DEFAULT_EMBED_BATCH_SIZE,
        local_provider: BaseEmbeddingProvider | None = None,
        http_client: httpx.Client | None = None,
    ) -> None:
        self._model_name = model_name
        self._retrieval_mcp_url = retrieval_mcp_url.rstrip("/")
        self._embed_remote_enabled = embed_remote_enabled
        self._timeout_sec = timeout_sec
        self._batch_size = max(1, batch_size)
        self._local_provider = local_provider
        self._http_client = http_client

    def _get_local_provider(self) -> BaseEmbeddingProvider:
        if self._local_provider is None:
            self._local_provider = SentenceTransformerEmbeddingProvider(self._model_name)
        return self._local_provider

    def encode(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        if self._embed_remote_enabled and self._retrieval_mcp_url:
            remote_vecs = self._try_remote_encode(texts)
            if remote_vecs is not None:
                return remote_vecs
        return self._get_local_provider().encode(texts)

    def _try_remote_encode(self, texts: Sequence[str]) -> list[list[float]] | None:
        endpoint = f"{self._retrieval_mcp_url}/internal/embed"
        try:
            if self._http_client is not None:
                return self._post_batches(self._http_client, endpoint, texts)
            with httpx.Client(trust_env=False, timeout=self._timeout_sec) as client:
                return self._post_batches(client, endpoint, texts)
        except Exception as exc:
            logger.warning("remote embed fallback to local endpoint=%s err=%s", endpoint, exc)
            return None

    def _post_batches(
        self,
        client: httpx.Client,
        endpoint: str,
        texts: Sequence[str],
    ) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), self._batch_size):
            batch = list(texts[start : start + self._batch_size])
            resp = client.post(endpoint, json={"texts": batch, "model": self._model_name})
            resp.raise_for_status()
            payload = resp.json()
            remote_model = str(payload.get("model", "") or "")
            if remote_model and remote_model != self._model_name:
                raise VectorIndexWriteError(
                    f"远端编码模型({remote_model})与目标({self._model_name})不一致"
                )
            batch_vecs = payload.get("vectors")
            if not isinstance(batch_vecs, list) or len(batch_vecs) != len(batch):
                raise VectorIndexWriteError("远端 /internal/embed 返回向量数量不匹配")
            vectors.extend([[float(x) for x in row] for row in batch_vecs])
        return vectors


class PgVectorIndexWriter(BaseVectorIndexWriter):
    """基于 PostgreSQL pgvector 的单库原子向量索引写入器。"""

    def __init__(
        self,
        dsn: str = "",
        embedding_provider: BaseEmbeddingProvider | None = None,
        index_namespace: str = DEFAULT_INDEX_NAMESPACE,
        embedding_model: str = DEFAULT_EMBEDDING_MODEL,
        pg_pool: Any | None = None,
        batch_size: int = DEFAULT_EMBED_BATCH_SIZE,
        stale_reason: str = DEFAULT_STALE_REASON,
        prod_namespace: str = DEFAULT_INDEX_NAMESPACE,
        vector_dim: int | None = None,
    ) -> None:
        self._index_namespace = index_namespace
        self._prod_namespace = prod_namespace or DEFAULT_INDEX_NAMESPACE
        self._vector_dim = vector_dim
        self._embedding_model = embedding_model
        self._embedding_provider = embedding_provider or RemoteOrLocalEmbeddingProvider(
            model_name=embedding_model
        )
        self._batch_size = max(1, batch_size)
        self._stale_reason = stale_reason
        self._owns_pool = pg_pool is None
        if pg_pool is not None:
            self._pool = pg_pool
            self._masked_dsn = "<injected-pool>"
            return
        if not dsn.strip():
            raise IngestionConfigError("PgVectorIndexWriter 必须配置 DATABASE_URL 或注入 pg_pool")
        self._masked_dsn = mask_dsn(dsn)
        self._pool = ConnectionPool(
            conninfo=dsn,
            min_size=DEFAULT_PG_POOL_MIN_SIZE,
            max_size=DEFAULT_PG_POOL_MAX_SIZE,
            kwargs={"connect_timeout": DEFAULT_PG_CONNECT_TIMEOUT_SEC},
            open=True,
        )

    def close(self) -> None:
        if self._owns_pool and self._pool is not None:
            self._pool.close()

    @contextmanager
    def _ro_cursor(self) -> Iterator[Any]:
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                yield cur

    @contextmanager
    def _tx_cursor(self) -> Iterator[Any]:
        with self._pool.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    yield cur

    def delete_doc_chunks(self, doc_id: str) -> None:
        """在单事务中删除目标命名空间切片并递增 kb_state.revision。"""
        try:
            with self._tx_cursor() as cur:
                cur.execute(pgvector_sql.SQL_DELETE_CHILD_CHUNKS_NS_DOC, (self._index_namespace, doc_id))
                self._bump_kb_revision(cur)
        except Exception as exc:
            raise VectorIndexWriteError(f"pgvector 删除文档切片失败(doc_id={doc_id}): {exc}") from exc

    def upsert_chunks(self, doc_id: str, children: Sequence[ChildChunkRecord]) -> None:
        """过滤忽略切片、注入别名、编码并单事务写入 child_chunks + 递增 revision。"""
        try:
            annotations, doc_meta = self._load_annotations_and_meta(doc_id)
            active_rows = self._prepare_chunk_rows(doc_id, children, annotations, doc_meta, 0, {})
            with self._tx_cursor() as cur:
                cur.execute(pgvector_sql.SQL_DELETE_CHILD_CHUNKS_NS_DOC, (self._index_namespace, doc_id))
                if active_rows:
                    cur.executemany(pgvector_sql.SQL_INSERT_CHILD_CHUNK, active_rows)
                self._bump_kb_revision(cur)
        except VectorIndexWriteError:
            raise
        except Exception as exc:
            raise VectorIndexWriteError(f"pgvector 写入文档切片失败(doc_id={doc_id}): {exc}") from exc

    def upsert_bundle_acid(
        self,
        bundle: ParsedDocumentBundle,
        doc_metadata: dict[str, Any] | None = None,
        run: IngestionRunRecord | None = None,
    ) -> int:
        """单事务原子更新 documents / parents / mappings / child_chunks / golden_qa / kb_state.revision。"""
        doc = bundle.document
        merged_meta = dict(doc.frontmatter)
        if doc_metadata:
            merged_meta.update(doc_metadata)
        parent_lookup = {p.parent_id: p for p in bundle.parents}
        try:
            annotations, _ = self._load_annotations_and_meta(doc.doc_id)
            active_rows = self._prepare_chunk_rows(
                doc.doc_id,
                bundle.children,
                annotations,
                merged_meta,
                doc.uncaptioned_image_count,
                parent_lookup,
            )
            with self._tx_cursor() as cur:
                return self._commit_bundle_in_tx(cur, bundle, active_rows, run)
        except VectorIndexWriteError:
            raise
        except Exception as exc:
            raise VectorIndexWriteError(f"pgvector 单事务入库失败(doc_id={doc.doc_id}): {exc}") from exc

    def delete_doc_acid(self, doc_id: str) -> int:
        """单事务归档删除文档：标旧 golden_qa、删库表、递增 kb_state.revision。"""
        try:
            with self._tx_cursor() as cur:
                stale_count = 0
                if self._index_namespace == self._prod_namespace:
                    cur.execute(pg_sql.SQL_MARK_GOLDEN_QA_STALE, (self._stale_reason, [doc_id], [doc_id]))
                    stale_count = len(cur.fetchall())
                cur.execute(pgvector_sql.SQL_DELETE_CHILD_CHUNKS_NS_DOC, (self._index_namespace, doc_id))
                if self._index_namespace == self._prod_namespace:
                    cur.execute(pg_sql.SQL_DELETE_DOCS, ([doc_id],))
                self._bump_kb_revision(cur)
                return stale_count
        except Exception as exc:
            raise VectorIndexWriteError(f"pgvector 单事务删档失败(doc_id={doc_id}): {exc}") from exc

    def _commit_bundle_in_tx(
        self,
        cur: Any,
        bundle: ParsedDocumentBundle,
        active_rows: list[tuple[Any, ...]],
        run: IngestionRunRecord | None,
    ) -> int:
        doc = bundle.document
        stale_count = 0
        if run is not None:
            self._insert_run_in_tx(cur, run)
        if self._index_namespace == self._prod_namespace:
            self._upsert_prod_doc_tables(cur, bundle)
            cur.execute(pg_sql.SQL_MARK_GOLDEN_QA_STALE, (self._stale_reason, [doc.doc_id], [doc.doc_id]))
            stale_count = len(cur.fetchall())
        else:
            cur.execute(
                pgvector_sql.SQL_ENSURE_DOC_FK,
                (doc.doc_id, doc.rel_path, doc.doc_hash, doc.status.value, doc.version, doc.system_module, Jsonb(doc.frontmatter)),
            )
        cur.execute(pgvector_sql.SQL_DELETE_CHILD_CHUNKS_NS_DOC, (self._index_namespace, doc.doc_id))
        if active_rows:
            cur.executemany(pgvector_sql.SQL_INSERT_CHILD_CHUNK, active_rows)
        self._bump_kb_revision(cur)
        return stale_count

    def _upsert_prod_doc_tables(self, cur: Any, bundle: ParsedDocumentBundle) -> None:
        doc = bundle.document
        cur.execute(
            pg_sql.SQL_UPSERT_DOC,
            (doc.doc_id, doc.rel_path, doc.doc_hash, doc.status.value, doc.version, doc.system_module, Jsonb(doc.frontmatter)),
        )
        cur.execute(pg_sql.SQL_DELETE_MAPPINGS_DOC, (doc.doc_id,))
        cur.execute(pg_sql.SQL_DELETE_PARENTS_DOC, (doc.doc_id,))
        if bundle.parents:
            p_params = [
                (p.parent_id, p.doc_id, p.level, p.heading_path, p.content, p.char_len, p.content_hash, Jsonb(p.extra_meta))
                for p in bundle.parents
            ]
            cur.executemany(pg_sql.SQL_INSERT_PARENT, p_params)
        if bundle.mappings:
            m_params = [
                (m.child_id, m.parent_id, m.doc_id, m.chunk_index, m.content_hash, m.version, Jsonb(m.extra_meta))
                for m in bundle.mappings
            ]
            cur.executemany(pg_sql.SQL_INSERT_MAPPING, m_params)

    def _insert_run_in_tx(self, cur: Any, run: IngestionRunRecord) -> None:
        qa_payload = run.qa_report.model_dump(mode="json")
        if run.skipped_docs:
            qa_payload["skipped_docs"] = list(run.skipped_docs)
        cur.execute(
            pg_sql.SQL_UPSERT_RUN,
            (run.run_id, run.status.value, run.docs_added, run.docs_updated, run.docs_deleted, Jsonb(qa_payload), run.error_message, run.started_at, run.finished_at),
        )

    def _bump_kb_revision(self, cur: Any) -> None:
        cur.execute(pgvector_sql.SQL_ENSURE_KB_STATE, (self._index_namespace, self._embedding_model))
        cur.execute(pgvector_sql.SQL_INCREMENT_KB_REVISION, (self._index_namespace,))

    def _load_annotations_and_meta(
        self, doc_id: str
    ) -> tuple[dict[tuple[str, str], ChunkAnnotationRecord], dict[str, Any]]:
        with self._ro_cursor() as cur:
            cur.execute(pgvector_sql.SQL_SELECT_ACTIVE_ANNOTATIONS, (doc_id,))
            ann_rows = cur.fetchall()
            cur.execute(pgvector_sql.SQL_SELECT_DOC_FRONTMATTER, (doc_id,))
            fm_row = cur.fetchone()
        ann_map: dict[tuple[str, str], ChunkAnnotationRecord] = {}
        for row in ann_rows:
            rec = _row_to_annotation(row)
            ann_map[(rec.heading_path, rec.content_hash)] = rec
        doc_meta = dict(fm_row[0]) if fm_row and isinstance(fm_row[0], dict) else {}
        return ann_map, doc_meta

    def _match_annotation(
        self,
        child: ChildChunkRecord,
        annotations: dict[tuple[str, str], ChunkAnnotationRecord],
        parent_lookup: dict[str, ParentChunkRecord],
    ) -> ChunkAnnotationRecord | None:
        direct = annotations.get((child.heading_path, child.content_hash))
        if direct is not None:
            return direct
        parent = parent_lookup.get(child.parent_id)
        if parent is not None:
            return annotations.get((parent.heading_path, parent.content_hash))
        return None

    def _prepare_chunk_rows(
        self,
        doc_id: str,
        children: Sequence[ChildChunkRecord],
        annotations: dict[tuple[str, str], ChunkAnnotationRecord],
        doc_meta: dict[str, Any],
        doc_uncaptioned: int,
        parent_lookup: dict[str, ParentChunkRecord],
    ) -> list[tuple[Any, ...]]:
        active_items: list[tuple[ChildChunkRecord, ChunkAnnotationRecord | None, str, dict[str, Any]]] = []
        for child in children:
            if child.is_ignored:
                continue
            ann = self._match_annotation(child, annotations, parent_lookup)
            if ann is not None and ann.is_ignored:
                continue
            aliases = ann.aliases if ann else []
            s_text = build_child_search_text(doc_id, child, aliases=aliases)
            meta = build_pg_child_metadata(doc_id, child, ann, doc_meta, doc_uncaptioned)
            active_items.append((child, ann, s_text, meta))

        if not active_items:
            return []
        embeddings = self._encode_search_texts([item[2] for item in active_items])
        return [
            (
                child.child_id,
                self._index_namespace,
                doc_id,
                child.parent_id,
                child.chunk_index,
                child.heading_path,
                child.content,
                s_text,
                child.content_hash,
                self._embedding_model,
                format_pgvector(vec),
                Jsonb(meta),
            )
            for (child, _ann, s_text, meta), vec in zip(active_items, embeddings)
        ]

    def _encode_search_texts(self, texts: list[str]) -> list[list[float]]:
        vectors = self._embedding_provider.encode(texts)
        if len(vectors) != len(texts):
            raise VectorIndexWriteError(f"向量条数与切片数不一致: {len(vectors)} != {len(texts)}")
        if self._vector_dim is not None and any(len(v) != self._vector_dim for v in vectors):
            raise VectorIndexWriteError(f"向量维度与目标维度 {self._vector_dim} 不一致")
        return vectors
