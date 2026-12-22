"""建索引：父子切块 -> 子块向量化入 Chroma，父块落盘 parents.json。

默认执行增量更新（仅删除变更/删除文档的旧块，仅重新编码新增/修改文档）；
传入 --full 时执行全量重建。
每次建索引写 index_manifest.json 与向量库内 manifest.json：配置、文档哈希、块数、质检告警。
"""
import argparse
from pathlib import Path
import re

from chunker import parse_document

MODEL_NAME = "BAAI/bge-small-zh-v1.5"
DB_DIR = Path("chroma_db")
CHUNK_CONFIG = {"target": 500, "max_size": 800, "min_size": 250}


def qc_child(doc_id, i, text):
    """入库质检：返回告警列表，坏块不静默入库。"""
    warns = []
    if len(text.strip()) < 30:
        warns.append(f"{doc_id}#{i} 过短({len(text.strip())}字)")
    if "|" in text and not re.search(r"\|\s*:?-{3,}", text):
        warns.append(f"{doc_id}#{i} 含表格但无表头分隔行")
    if "~~" in text:
        warns.append(f"{doc_id}#{i} 含删除线残留，确认是否废案")
    return warns


def main():
    ap = argparse.ArgumentParser(description="构建或增量更新文档向量索引")
    ap.add_argument("--model", default=MODEL_NAME, help="Embedding 模型名称")
    ap.add_argument("--full", action="store_true", help="强制全量重建（默认按文档哈希增量更新）")
    args = ap.parse_args()

    # 延迟导入避免与 rag_core 形成循环依赖
    from engine.retrieval.rag_core import RuntimeRegistry

    registry = RuntimeRegistry()
    res = registry.build_index(
        args.model,
        force_rebuild=args.full,
        progress_cb=lambda step, msg, done, total: print(f"[{done:>3}%] {msg}"),
    )

    warnings = []
    for path in sorted(Path("data").rglob("*.md")):
        doc_id = path.name
        doc = parse_document(doc_id, path.read_text(encoding="utf-8"), **CHUNK_CONFIG)
        for i, c in enumerate(doc["children"]):
            warnings.extend(qc_child(doc_id, i, c["text"]))

    print(
        f"模式: {res.get('mode')} | 总子块: {res.get('children')} | "
        f"本次编码: {res.get('encoded_children', 0)} 块 | "
        f"+{res.get('added', 0)}/~{res.get('modified', 0)}/-{res.get('deleted', 0)} | "
        f"维度: {res.get('dim')}"
    )
    for w in warnings:
        print("质检告警:", w)


if __name__ == "__main__":
    main()
