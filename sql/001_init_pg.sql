-- doc-rag-workbench PostgreSQL Schema (Migration 001)
--
-- Table Ownership & Write Boundaries (Production Single-Writer Contract):
--   1. retrieval_mcp (Online Retrieval Service):
--        STRICTLY READ-ONLY across all tables (enforced via default_transaction_read_only=on).
--   2. llm_app (Workbench / Evaluation / Feedback App):
--        - Single Writer : retrieval_configs, badcases, eval_reports
--        - Primary Writer: golden_qa, golden_qa_doc_links (optimistic lock on version)
--   3. Ingestion Worker (Future Incremental Sync Pipeline):
--        - Single Writer : documents, parent_chunks
--        - Narrow-Column Update ONLY on golden_qa inside doc-change ACID txn:
--            UPDATE golden_qa
--            SET is_stale = TRUE,
--                status = CASE WHEN status = 'active' THEN 'stale' ELSE status END,
--                stale_reason = COALESCE(NULLIF(stale_reason, ''), 'source_doc_changed'),
--                version = version + 1,
--                updated_at = NOW()
--            WHERE ... AND is_stale = FALSE;

CREATE TABLE IF NOT EXISTS schema_migrations (
    version      TEXT PRIMARY KEY,
    description  TEXT NOT NULL,
    applied_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 1. Documents master table (Single Writer: Ingestion Worker / Migration)
CREATE TABLE IF NOT EXISTS documents (
    doc_id        TEXT PRIMARY KEY,
    rel_path      TEXT NOT NULL DEFAULT '',
    doc_hash      TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'active',
    version       TEXT NOT NULL DEFAULT '',
    system_module TEXT NOT NULL DEFAULT '',
    frontmatter   JSONB NOT NULL DEFAULT '{}'::jsonb,
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_documents_status ON documents(status);

-- 2. Parent chunks table (Single Writer: Ingestion Worker / Migration)
CREATE TABLE IF NOT EXISTS parent_chunks (
    parent_id     TEXT PRIMARY KEY,
    doc_id        TEXT NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE,
    level         SMALLINT NOT NULL,
    heading_path  TEXT NOT NULL,
    content       TEXT NOT NULL,
    char_len      INT NOT NULL,
    content_hash  TEXT NOT NULL,
    extra_meta    JSONB NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX IF NOT EXISTS idx_parent_chunks_doc_level ON parent_chunks(doc_id, level);

-- 3. Golden QA table (Primary Writer: llm_app with optimistic lock; Narrow-Column Stale Mark: Ingestion Worker)
CREATE TABLE IF NOT EXISTS golden_qa (
    qa_id             TEXT PRIMARY KEY,
    question          TEXT NOT NULL,
    verified_answer   TEXT NOT NULL,
    reasoning_note    TEXT NOT NULL DEFAULT '',
    source_doc_id     TEXT NOT NULL DEFAULT '',
    is_stale          BOOLEAN NOT NULL DEFAULT FALSE,
    status            TEXT NOT NULL DEFAULT 'active',
    stale_reason      TEXT NOT NULL DEFAULT '',
    source_badcase_id TEXT NOT NULL DEFAULT '',
    version           INT NOT NULL DEFAULT 1,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_golden_qa_version_positive CHECK (version >= 1)
);
CREATE INDEX IF NOT EXISTS idx_golden_qa_status ON golden_qa(status);
CREATE INDEX IF NOT EXISTS idx_golden_qa_source_doc_id ON golden_qa(source_doc_id);
CREATE INDEX IF NOT EXISTS idx_golden_qa_is_stale_status ON golden_qa(is_stale, status);

-- 3b. Golden QA multi-doc hash anchors (Primary Writer: llm_app)
CREATE TABLE IF NOT EXISTS golden_qa_doc_links (
    qa_id          TEXT NOT NULL REFERENCES golden_qa(qa_id) ON DELETE CASCADE,
    doc_id         TEXT NOT NULL,
    bound_doc_hash TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (qa_id, doc_id)
);
CREATE INDEX IF NOT EXISTS idx_golden_qa_links_doc_id ON golden_qa_doc_links(doc_id);

-- 4. Global retrieval configuration (Single Writer: llm_app)
CREATE TABLE IF NOT EXISTS retrieval_configs (
    config_key    TEXT PRIMARY KEY DEFAULT 'default',
    payload_json  JSONB NOT NULL,
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 5. Badcase triage queue (Single Writer: llm_app)
CREATE TABLE IF NOT EXISTS badcases (
    badcase_id             TEXT PRIMARY KEY,
    status                 TEXT NOT NULL DEFAULT 'pending',
    reason_tag             TEXT NOT NULL,
    user_note              TEXT NOT NULL DEFAULT '',
    question               TEXT NOT NULL DEFAULT '',
    answer                 TEXT NOT NULL DEFAULT '',
    trace_json             JSONB NOT NULL,
    graduated_eval_id      TEXT NOT NULL DEFAULT '',
    graduated_golden_qa_id TEXT NOT NULL DEFAULT '',
    created_at             TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at             TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    reviewed_at            TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_badcases_status_created ON badcases(status, created_at DESC);

-- 6. End-to-end evaluation reports (Single Writer: llm_app)
CREATE TABLE IF NOT EXISTS eval_reports (
    run_id        TEXT PRIMARY KEY,
    status        TEXT NOT NULL DEFAULT 'running',
    mode          TEXT NOT NULL DEFAULT 'fast',
    provider      TEXT NOT NULL DEFAULT '',
    model         TEXT NOT NULL DEFAULT '',
    summary_json  JSONB NOT NULL DEFAULT '{}'::jsonb,
    report_json   JSONB NOT NULL,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_eval_reports_created ON eval_reports(created_at DESC);

INSERT INTO schema_migrations (version, description)
VALUES (
    '001_init_pg',
    'Initial doc-rag-workbench schema with single-writer boundaries and golden_qa optimistic lock'
)
ON CONFLICT (version) DO NOTHING;
