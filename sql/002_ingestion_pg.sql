-- doc-rag-workbench PostgreSQL Schema (Migration 002)
-- Incremental Ingestion Pipeline Tables: chunk_mappings & ingestion_runs
-- Strictly idempotent DDL (safe to re-run).

-- 1. Child-to-Parent chunk mapping table (Single Writer: Ingestion Worker)
CREATE TABLE IF NOT EXISTS chunk_mappings (
    child_id     TEXT PRIMARY KEY,
    parent_id    TEXT NOT NULL REFERENCES parent_chunks(parent_id) ON DELETE CASCADE,
    doc_id       TEXT NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE,
    chunk_index  INT NOT NULL,
    content_hash TEXT NOT NULL,
    version      TEXT NOT NULL DEFAULT '',
    extra_meta   JSONB NOT NULL DEFAULT '{}'::jsonb,
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_chunk_mappings_parent_idx ON chunk_mappings(parent_id, chunk_index);
CREATE INDEX IF NOT EXISTS idx_chunk_mappings_doc_id ON chunk_mappings(doc_id);

-- 2. Ingestion run audit table (Single Writer: Ingestion Worker)
CREATE TABLE IF NOT EXISTS ingestion_runs (
    run_id        TEXT PRIMARY KEY,
    status        TEXT NOT NULL,
    docs_added    INT NOT NULL DEFAULT 0,
    docs_updated  INT NOT NULL DEFAULT 0,
    docs_deleted  INT NOT NULL DEFAULT 0,
    qa_report_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    error_message TEXT NOT NULL DEFAULT '',
    started_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    finished_at   TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_ingestion_runs_started_at ON ingestion_runs(started_at DESC);

INSERT INTO schema_migrations (version, description)
VALUES (
    '002_ingestion_pg',
    'Add chunk_mappings and ingestion_runs tables for incremental ingestion pipeline'
)
ON CONFLICT (version) DO NOTHING;
