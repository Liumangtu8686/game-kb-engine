"""pgvector 统一入库、草稿状态机与标注继承 SQL 语句集中定义。"""
from __future__ import annotations

SQL_SELECT_DOC_FRONTMATTER = """
SELECT frontmatter
FROM documents
WHERE doc_id = %s
"""

SQL_SELECT_ACTIVE_ANNOTATIONS = """
SELECT annotation_id, doc_id, heading_path, content_hash, aliases, linked_db_tables, is_ignored, custom_notes, status
FROM chunk_annotations
WHERE doc_id = %s AND status = 'active'
"""

SQL_SELECT_ALL_ANNOTATIONS = """
SELECT annotation_id, doc_id, heading_path, content_hash, aliases, linked_db_tables, is_ignored, custom_notes, status
FROM chunk_annotations
WHERE doc_id = %s
"""

SQL_UPDATE_ANNOTATION_STATUS = """
UPDATE chunk_annotations
SET status = %s,
    updated_at = NOW()
WHERE annotation_id = %s
"""

SQL_UPSERT_ANNOTATION = """
INSERT INTO chunk_annotations (
    annotation_id, doc_id, heading_path, content_hash,
    aliases, linked_db_tables, is_ignored, custom_notes, status, updated_at
)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
ON CONFLICT (doc_id, heading_path, content_hash) DO UPDATE SET
    aliases = EXCLUDED.aliases,
    linked_db_tables = EXCLUDED.linked_db_tables,
    is_ignored = EXCLUDED.is_ignored,
    custom_notes = EXCLUDED.custom_notes,
    status = EXCLUDED.status,
    updated_at = NOW()
"""

SQL_ENSURE_DOC_FK = """
INSERT INTO documents (
    doc_id, rel_path, doc_hash, status, version, system_module, frontmatter, updated_at
)
VALUES (%s, %s, %s, %s, %s, %s, %s, NOW())
ON CONFLICT (doc_id) DO NOTHING
"""

SQL_DELETE_CHILD_CHUNKS_NS_DOC = """
DELETE FROM child_chunks
WHERE index_namespace = %s AND doc_id = %s
"""

SQL_INSERT_CHILD_CHUNK = """
INSERT INTO child_chunks (
    chunk_id, index_namespace, doc_id, parent_id, chunk_index,
    heading_path, content, search_text, content_hash,
    embedding_model, embedding, metadata, updated_at
)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, CAST(%s AS vector), %s, NOW())
"""

SQL_ENSURE_KB_STATE = """
INSERT INTO kb_state (index_namespace, revision, embedding_model, updated_at)
VALUES (%s, 0, %s, NOW())
ON CONFLICT (index_namespace) DO NOTHING
"""

SQL_INCREMENT_KB_REVISION = """
UPDATE kb_state
SET revision = revision + 1,
    updated_at = NOW()
WHERE index_namespace = %s
"""

SQL_SELECT_DRAFTS_BY_STATUS = """
SELECT draft_id, doc_id, source_filename, staging_dir, status, risk_level,
       qa_report, agent_audit_report, image_patches, chunk_preview_summary,
       doc_metadata, error_message, created_at, updated_at
FROM ingestion_drafts
WHERE status = ANY(%s)
ORDER BY updated_at ASC
"""

SQL_SELECT_DRAFT_BY_ID = """
SELECT draft_id, doc_id, source_filename, staging_dir, status, risk_level,
       qa_report, agent_audit_report, image_patches, chunk_preview_summary,
       doc_metadata, error_message, created_at, updated_at
FROM ingestion_drafts
WHERE draft_id = %s
"""

SQL_UPSERT_DRAFT = """
INSERT INTO ingestion_drafts (
    draft_id, doc_id, source_filename, staging_dir, status, risk_level,
    qa_report, agent_audit_report, image_patches, chunk_preview_summary,
    doc_metadata, error_message, created_at, updated_at
)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW(), NOW())
ON CONFLICT (draft_id) DO UPDATE SET
    doc_id = EXCLUDED.doc_id,
    source_filename = EXCLUDED.source_filename,
    staging_dir = EXCLUDED.staging_dir,
    status = EXCLUDED.status,
    risk_level = EXCLUDED.risk_level,
    qa_report = EXCLUDED.qa_report,
    agent_audit_report = EXCLUDED.agent_audit_report,
    image_patches = EXCLUDED.image_patches,
    chunk_preview_summary = EXCLUDED.chunk_preview_summary,
    doc_metadata = EXCLUDED.doc_metadata,
    error_message = EXCLUDED.error_message,
    updated_at = NOW()
"""

SQL_UPDATE_DRAFT_STATE = """
UPDATE ingestion_drafts
SET status = %s,
    risk_level = %s,
    qa_report = %s,
    agent_audit_report = %s,
    image_patches = %s,
    chunk_preview_summary = %s,
    doc_metadata = %s,
    error_message = %s,
    updated_at = NOW()
WHERE draft_id = %s
"""
