-- 003_pgvector_unified.sql
-- Unified pgvector child chunks & namespace-level monotonic revision state
-- Note: Base DDL avoids hardcoding a single vector dimension or 'prod'-only partial HNSW index.
-- Each Project Pack database may create a dimension-matched HNSW index matching retrieval.yaml embedding_dim.

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS child_chunks (
    chunk_id         TEXT NOT NULL,
    index_namespace  TEXT NOT NULL DEFAULT 'prod',
    doc_id           TEXT NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE,
    parent_id        TEXT NOT NULL,
    chunk_index      INTEGER NOT NULL,
    heading_path     TEXT NOT NULL DEFAULT '',
    content          TEXT NOT NULL,
    search_text      TEXT NOT NULL,
    content_hash     TEXT NOT NULL,
    embedding_model  TEXT NOT NULL,
    embedding        vector NOT NULL,
    metadata         JSONB NOT NULL DEFAULT '{}'::jsonb,
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (index_namespace, chunk_id)
);

CREATE INDEX IF NOT EXISTS idx_child_chunks_ns_doc
    ON child_chunks(index_namespace, doc_id);

CREATE INDEX IF NOT EXISTS idx_child_chunks_ns_parent
    ON child_chunks(index_namespace, parent_id);

CREATE TABLE IF NOT EXISTS kb_state (
    index_namespace  TEXT PRIMARY KEY,
    revision         BIGINT NOT NULL DEFAULT 0,
    embedding_model  TEXT NOT NULL DEFAULT '',
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

INSERT INTO schema_migrations (version, description)
VALUES (
    '003_pgvector_unified',
    'Unified pgvector child_chunks with composite namespace PK and model-agnostic kb_state revision'
)
ON CONFLICT (version) DO NOTHING;
