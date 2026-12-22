"""按 Project Pack 的 embedding_dim 与 prod_namespace 生成/执行 pgvector 动态 HNSW 索引 DDL。"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import sys

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from engine.pack_loader import load_required_project_context

_NS_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_]{0,47}$")
_MIN_DIM = 64
_MAX_DIM = 8192


def render_hnsw_ddl(
    *,
    embedding_dim: int,
    prod_namespace: str = "prod",
    hnsw_m: int = 16,
    ef_construction: int = 64,
) -> str:
    """安全校验参数并渲染局部 HNSW 向量索引 DDL。"""
    if not (_MIN_DIM <= int(embedding_dim) <= _MAX_DIM):
        raise ValueError(f"embedding_dim 超出合法范围 [{_MIN_DIM}, {_MAX_DIM}]: {embedding_dim}")
    ns = prod_namespace.strip()
    if not _NS_RE.match(ns):
        raise ValueError(f"非法 prod_namespace 标识符: {prod_namespace}")
    index_name = f"idx_child_chunks_hnsw_{ns.lower()}_d{int(embedding_dim)}"
    return (
        f"CREATE INDEX IF NOT EXISTS {index_name}\n"
        f"    ON child_chunks\n"
        f"    USING hnsw ((embedding::vector({int(embedding_dim)})) vector_cosine_ops)\n"
        f"    WITH (m = {int(hnsw_m)}, ef_construction = {int(ef_construction)})\n"
        f"    WHERE index_namespace = '{ns}';\n"
    )


def render_hnsw_ddl_for_pack(pack_spec: str) -> str:
    """直接读取 Project Pack 的 retrieval.yaml 渲染 HNSW 索引 DDL。"""
    ctx = load_required_project_context(pack_spec, base_dir=PROJECT_ROOT)
    return render_hnsw_ddl(
        embedding_dim=ctx.retrieval.embedding_dim,
        prod_namespace=ctx.retrieval.prod_namespace,
    )


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pack", default=os.getenv("PROJECT_PACK", ""), help="Project Pack 路径或名称")
    parser.add_argument("--dim", type=int, default=0, help="手动覆盖 embedding_dim（如 1024 / 1536）")
    parser.add_argument("--namespace", default="", help="手动覆盖 index_namespace（默认读取 Pack）")
    parser.add_argument("--apply", action="store_true", help="将生成的 DDL 执行至 DATABASE_URL 指向的 PG 库")
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    if args.pack:
        ctx = load_required_project_context(args.pack, base_dir=PROJECT_ROOT)
        dim = args.dim or ctx.retrieval.embedding_dim
        ns = args.namespace or ctx.retrieval.prod_namespace
    else:
        dim = args.dim or 1024
        ns = args.namespace or "prod"

    ddl = render_hnsw_ddl(embedding_dim=dim, prod_namespace=ns)
    sys.stdout.write(ddl)
    if args.apply:
        import psycopg

        dsn = os.getenv("DATABASE_URL", "").strip()
        if not dsn:
            raise SystemExit("缺少 DATABASE_URL 环境变量，无法执行 --apply")
        with psycopg.connect(dsn) as conn:
            with conn.cursor() as cur:
                cur.execute(ddl)
            conn.commit()
        sys.stdout.write("-- applied successfully\n")


if __name__ == "__main__":
    main()
