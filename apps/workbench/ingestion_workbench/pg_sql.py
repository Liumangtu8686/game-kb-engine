"""ingestion_workbench PostgreSQL SQL 语句集中定义。"""
from __future__ import annotations

SQL_INSERT_DRAFT = """
INSERT INTO ingestion_drafts (
    draft_id, doc_id, source_filename, staging_dir, status, risk_level,
    qa_report, agent_audit_report, image_patches, chunk_preview_summary,
    doc_metadata, error_message, created_at, updated_at
)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
"""

SQL_SELECT_DRAFT_BY_ID = """
SELECT draft_id, doc_id, source_filename, staging_dir, status, risk_level,
       qa_report, agent_audit_report, image_patches, chunk_preview_summary,
       doc_metadata, error_message, created_at, updated_at
FROM ingestion_drafts
WHERE draft_id = %s
"""

SQL_SELECT_DRAFTS = """
SELECT draft_id, doc_id, source_filename, staging_dir, status, risk_level,
       qa_report, agent_audit_report, image_patches, chunk_preview_summary,
       doc_metadata, error_message, created_at, updated_at
FROM ingestion_drafts
ORDER BY updated_at DESC, created_at DESC
"""

SQL_UPDATE_DRAFT = """
UPDATE ingestion_drafts
SET doc_id = %s,
    source_filename = %s,
    staging_dir = %s,
    status = %s,
    risk_level = %s,
    qa_report = %s,
    agent_audit_report = %s,
    image_patches = %s,
    chunk_preview_summary = %s,
    doc_metadata = %s,
    error_message = %s,
    updated_at = %s
WHERE draft_id = %s
"""

SQL_SELECT_ANNOTATIONS_BY_DOC = """
SELECT annotation_id, doc_id, heading_path, content_hash, aliases,
       linked_db_tables, is_ignored, custom_notes, status, updated_at
FROM chunk_annotations
WHERE doc_id = %s
ORDER BY updated_at DESC
"""

SQL_UPSERT_ANNOTATION = """
INSERT INTO chunk_annotations (
    annotation_id, doc_id, heading_path, content_hash, aliases,
    linked_db_tables, is_ignored, custom_notes, status, updated_at
)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (doc_id, heading_path, content_hash) DO UPDATE SET
    aliases = EXCLUDED.aliases,
    linked_db_tables = EXCLUDED.linked_db_tables,
    is_ignored = EXCLUDED.is_ignored,
    custom_notes = EXCLUDED.custom_notes,
    status = EXCLUDED.status,
    updated_at = EXCLUDED.updated_at
"""

SQL_SELECT_ONLINE_DOCS = """
SELECT d.doc_id, d.rel_path, d.doc_hash, d.status, d.version, d.system_module,
       d.frontmatter, d.updated_at,
       COALESCE(p.parent_count, 0) AS parent_count,
       COALESCE(c.child_count, 0) AS child_count
FROM documents d
LEFT JOIN (
    SELECT doc_id, COUNT(*)::int AS parent_count
    FROM parent_chunks
    GROUP BY doc_id
) p ON p.doc_id = d.doc_id
LEFT JOIN (
    SELECT doc_id, COUNT(*)::int AS child_count
    FROM child_chunks
    WHERE index_namespace = %s
    GROUP BY doc_id
) c ON c.doc_id = d.doc_id
ORDER BY d.updated_at DESC, d.doc_id
"""

SQL_SELECT_ONLINE_DOC_BY_ID = """
SELECT d.doc_id, d.rel_path, d.doc_hash, d.status, d.version, d.system_module,
       d.frontmatter, d.updated_at,
       COALESCE(p.parent_count, 0) AS parent_count,
       COALESCE(c.child_count, 0) AS child_count
FROM documents d
LEFT JOIN (
    SELECT doc_id, COUNT(*)::int AS parent_count
    FROM parent_chunks
    GROUP BY doc_id
) p ON p.doc_id = d.doc_id
LEFT JOIN (
    SELECT doc_id, COUNT(*)::int AS child_count
    FROM child_chunks
    WHERE index_namespace = %s
    GROUP BY doc_id
) c ON c.doc_id = d.doc_id
WHERE d.doc_id = %s
"""

SQL_SELECT_RUNS = """
SELECT run_id, status, docs_added, docs_updated, docs_deleted,
       qa_report_json, error_message, started_at, finished_at
FROM ingestion_runs
ORDER BY started_at DESC
LIMIT %s
"""

SQL_SELECT_KB_STATE = """
SELECT index_namespace, revision, embedding_model
FROM kb_state
WHERE index_namespace = %s
"""
