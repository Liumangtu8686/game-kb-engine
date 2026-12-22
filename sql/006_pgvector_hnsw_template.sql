-- 006_pgvector_hnsw_template.sql
-- 动态按项目 Embedding 维度与命名空间创建 pgvector HNSW 索引模板（不修改 001~005 基础表 DDL）。
--
-- 说明：
--   `sql/003_pgvector_unified.sql` 中的 `child_chunks.embedding` 为无固定维度的 `vector` 类型，
--   因此不会在通用建表 DDL 中硬编码 `vector(1024)` 或 `'prod'` 局部索引。
--   每个 Project Pack 独立初始化 PostgreSQL 数据库后，请使用配套脚本生成并执行与
--   `retrieval.yaml` (`embedding_dim` / `prod_namespace`) 匹配的局部 HNSW 索引：
--
--   示例命令（仅打印 SQL）：
--     .venv\Scripts\python.exe scripts/init_pgvector_hnsw.py --pack packs/demo_starfield
--   示例命令（直接执行到 DATABASE_URL）：
--     .venv\Scripts\python.exe scripts/init_pgvector_hnsw.py --pack packs/demo_starfield --apply
--
-- 占位符模板（由 scripts/init_pgvector_hnsw.py 校验并渲染）：
--   :index_name  = idx_child_chunks_hnsw_<prod_namespace>_d<embedding_dim>
--   :embedding_dim = 64..8192（如 1024 / 1536 / 768）
--   :prod_namespace = 合法命名空间标识符（如 prod / starfield_prod）

CREATE INDEX IF NOT EXISTS idx_child_chunks_hnsw_{{PROD_NAMESPACE}}_d{{EMBEDDING_DIM}}
    ON child_chunks
    USING hnsw ((embedding::vector({{EMBEDDING_DIM}})) vector_cosine_ops)
    WITH (m = 16, ef_construction = 64)
    WHERE index_namespace = '{{PROD_NAMESPACE}}';
