-- 005_sandbox_jobs.sql
-- Phase 3 Stage B2: sandbox (exp_*) index build job queue. llm_app INSERTs queued rows; ingestion worker updates status/progress.

CREATE TABLE IF NOT EXISTS sandbox_build_jobs (
    job_id           TEXT PRIMARY KEY,
    slug             TEXT NOT NULL,
    index_namespace  TEXT NOT NULL CHECK (index_namespace LIKE 'exp\_%'),
    embedding_model  TEXT NOT NULL,
    chunk_params     JSONB NOT NULL DEFAULT '{}'::jsonb,
    status           TEXT NOT NULL DEFAULT 'queued'
                     CHECK (status IN ('queued', 'running', 'completed', 'failed')),
    progress         JSONB NOT NULL DEFAULT '{}'::jsonb,
    error_message    TEXT NOT NULL DEFAULT '',
    job_type         TEXT NOT NULL DEFAULT 'build' CHECK (job_type IN ('build', 'drop')),
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_sandbox_build_jobs_status
    ON sandbox_build_jobs(status, created_at);

INSERT INTO schema_migrations (version, description)
VALUES ('005_sandbox_jobs', 'Sandbox exp_* index build job queue')
ON CONFLICT (version) DO NOTHING;
