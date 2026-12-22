-- 004_drafts_annotations_eval.sql
-- Phase 3 Stage B: Ingestion drafts workflow, content-hash anchored chunk annotations & offline eval runs

CREATE TABLE IF NOT EXISTS ingestion_drafts (
    draft_id              TEXT PRIMARY KEY,
    doc_id                TEXT NOT NULL,
    source_filename       TEXT NOT NULL,
    staging_dir           TEXT NOT NULL,
    status                TEXT NOT NULL, -- uploaded | script_cleaned | agent_reviewed | pending_review | approved | indexed | rejected
    risk_level            TEXT NOT NULL DEFAULT 'medium', -- low | medium | high
    qa_report             JSONB NOT NULL DEFAULT '{}'::jsonb,
    agent_audit_report    JSONB NOT NULL DEFAULT '{}'::jsonb,
    image_patches         JSONB NOT NULL DEFAULT '[]'::jsonb,
    chunk_preview_summary JSONB NOT NULL DEFAULT '{}'::jsonb,
    doc_metadata          JSONB NOT NULL DEFAULT '{}'::jsonb,
    error_message         TEXT NOT NULL DEFAULT '',
    created_at            TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at            TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_ingestion_drafts_status
    ON ingestion_drafts(status, updated_at DESC);

CREATE TABLE IF NOT EXISTS chunk_annotations (
    annotation_id     TEXT PRIMARY KEY,
    doc_id            TEXT NOT NULL,
    heading_path      TEXT NOT NULL,
    content_hash      TEXT NOT NULL,
    aliases           TEXT[] NOT NULL DEFAULT '{}',
    linked_db_tables  TEXT[] NOT NULL DEFAULT '{}',
    is_ignored        BOOLEAN NOT NULL DEFAULT FALSE,
    custom_notes      TEXT NOT NULL DEFAULT '',
    status            TEXT NOT NULL DEFAULT 'active', -- active | needs_reconfirm
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (doc_id, heading_path, content_hash)
);

CREATE INDEX IF NOT EXISTS idx_chunk_annotations_doc
    ON chunk_annotations(doc_id, heading_path);

CREATE TABLE IF NOT EXISTS eval_experiment_runs (
    run_id             TEXT PRIMARY KEY,
    eval_type          TEXT NOT NULL, -- retrieval | e2e | sweep
    experiment_group   TEXT NOT NULL DEFAULT '',
    tag                TEXT NOT NULL DEFAULT '',
    index_namespace    TEXT NOT NULL DEFAULT 'prod',
    embedding_model    TEXT NOT NULL,
    retrieval_params   JSONB NOT NULL DEFAULT '{}'::jsonb,
    metrics            JSONB NOT NULL DEFAULT '{}'::jsonb,
    badcases           JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_eval_runs_type_time
    ON eval_experiment_runs(eval_type, created_at DESC);

INSERT INTO schema_migrations (version, description)
VALUES (
    '004_drafts_annotations_eval',
    'Ingestion drafts workflow, content-hash anchored chunk annotations, and eval experiment runs'
)
ON CONFLICT (version) DO NOTHING;
