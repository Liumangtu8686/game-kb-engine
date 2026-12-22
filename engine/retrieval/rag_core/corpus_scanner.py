"""语料扫描、模型索引路径映射与 JSON Manifest 读写辅助。"""
from __future__ import annotations

import json
import logging
from pathlib import Path
import re
from typing import Any

from chunker import content_hash, parse_document
import indexer as indexer_mod
from engine.retrieval.rag_core.constants import DATA_DIR, INDICES_ROOT, LEGACY_CHROMA_DIR

logger = logging.getLogger(__name__)
_IMAGE_REF_RE = re.compile(r"!\[[^\]]*\]\(([^)]+)\)")


def model_slug(model_name: str) -> str:
    """将模型名转换为安全的目录名（如 BAAI/bge-m3 -> BAAI__bge-m3）。"""
    return re.sub(r"[^A-Za-z0-9._-]+", "__", model_name.strip())


def index_dir_for_model(model_name: str) -> Path:
    if model_name.strip() == indexer_mod.MODEL_NAME:
        return LEGACY_CHROMA_DIR
    return INDICES_ROOT / model_slug(model_name)


def index_manifest_path(model_name: str) -> Path:
    return index_dir_for_model(model_name) / "manifest.json"


def read_json_safe(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("Failed to read JSON file %s: %s", path, exc)
        return None


def _build_child_metadata(doc_id: str, doc_hash: str, idx: int, child: dict[str, Any], heading: str) -> dict[str, Any]:
    text = child["text"]
    return {
        "doc_id": doc_id,
        "doc_hash": doc_hash,
        "chunk_index": idx,
        "heading_path": heading,
        "parent_id": child["parent_id"],
        "chapter_id": child["chapter_id"],
        "doc_parent_id": f"{doc_id}#DOC",
        "section_ids": ",".join(child["section_ids"]),
        "chunk_level": "child",
        "content_hash": content_hash(text),
        "has_table": "|" in text,
        "incomplete": "待补充" in text or "TBD" in text,
        "images": ",".join(_IMAGE_REF_RE.findall(text)),
    }


def _build_doc_entry(path: Path) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any]]:
    doc_id = path.name
    raw = path.read_text(encoding="utf-8")
    doc_hash = content_hash(raw)
    doc = parse_document(doc_id, raw, **indexer_mod.CHUNK_CONFIG)

    ids, texts, embed_texts, metadatas = [], [], [], []
    for idx, child in enumerate(doc["children"]):
        heading = " > ".join(child["heading_path"])
        crumb = f"[文档: {path.stem} | 路径: {heading}]"
        ids.append(f"{doc_id}#{idx}")
        texts.append(child["text"])
        embed_texts.append(f"{crumb}\n{child['text']}")
        metadatas.append(_build_child_metadata(doc_id, doc_hash, idx, child, heading))

    doc_entry = {
        "doc_id": doc_id,
        "doc_hash": doc_hash,
        "ids": ids,
        "texts": texts,
        "embed_texts": embed_texts,
        "metadatas": metadatas,
        "children_count": len(doc["children"]),
        "parents_count": len(doc["parents"]),
    }
    manifest_item = {
        "doc_id": doc_id,
        "content_hash": doc_hash,
        "children": len(doc["children"]),
        "parents": len(doc["parents"]),
    }
    return doc_entry, doc["parents"], manifest_item


def scan_data_documents() -> dict[str, Any]:
    """扫描 data/ 下全部 .md 文档并执行父子切块。"""
    docs_data: dict[str, Any] = {}
    all_parents: dict[str, Any] = {}
    manifest_docs: list[dict[str, Any]] = []
    if not DATA_DIR.exists():
        return {"docs": docs_data, "parents": all_parents, "manifest_docs": manifest_docs}

    for path in sorted(DATA_DIR.rglob("*.md")):
        entry, parents, m_item = _build_doc_entry(path)
        docs_data[entry["doc_id"]] = entry
        for parent in parents:
            all_parents[parent["parent_id"]] = parent
        manifest_docs.append(m_item)
    return {"docs": docs_data, "parents": all_parents, "manifest_docs": manifest_docs}


def scan_data_doc_hashes() -> dict[str, str]:
    if not DATA_DIR.exists():
        return {}
    return {
        path.name: content_hash(path.read_text(encoding="utf-8"))
        for path in sorted(DATA_DIR.rglob("*.md"))
    }


def load_bm25_corpus() -> list[dict[str, Any]]:
    scanned = scan_data_documents()
    corpus: list[dict[str, Any]] = []
    for entry in scanned["docs"].values():
        for i in range(len(entry["ids"])):
            corpus.append({
                "id": entry["ids"][i],
                "text": entry["texts"][i],
                "embed_text": entry["embed_texts"][i],
                "meta": entry["metadatas"][i],
            })
    return corpus
