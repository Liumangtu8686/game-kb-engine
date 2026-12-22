"""ingestion PostgreSQL SQL 语句集中定义。"""
from __future__ import annotations

SQL_LIST_DOCS = """
SELECT doc_id, rel_path, doc_hash, status, version
FROM documents
ORDER BY doc_id
"""

SQL_LIST_PARENT_HASHES = """
SELECT doc_id, parent_id, content_hash
FROM parent_chunks
ORDER BY doc_id, parent_id
"""

SQL_LIST_MAPPING_HASHES = """
SELECT doc_id, child_id, content_hash
FROM chunk_mappings
ORDER BY doc_id, chunk_index
"""

SQL_SELECT_DOCS_BY_IDS = """
SELECT doc_id, rel_path, doc_hash, status, version, system_module, frontmatter, updated_at
FROM documents
WHERE doc_id = ANY(%s)
"""

SQL_SELECT_PARENTS_BY_DOC_IDS = """
SELECT parent_id, doc_id, level, heading_path, content, char_len, content_hash, extra_meta
FROM parent_chunks
WHERE doc_id = ANY(%s)
ORDER BY doc_id, level, parent_id
"""

SQL_SELECT_MAPPINGS_BY_DOC_IDS = """
SELECT child_id, parent_id, doc_id, chunk_index, content_hash, version, extra_meta
FROM chunk_mappings
WHERE doc_id = ANY(%s)
ORDER BY doc_id, chunk_index
"""

SQL_SELECT_GOLDEN_QA_FOR_STALE = """
SELECT qa_id, is_stale, status, stale_reason, version
FROM golden_qa
WHERE is_stale = FALSE
  AND (
      source_doc_id = ANY(%s)
      OR EXISTS (
          SELECT 1
          FROM golden_qa_doc_links l
          WHERE l.qa_id = golden_qa.qa_id AND l.doc_id = ANY(%s)
      )
  )
FOR UPDATE
"""

SQL_MARK_GOLDEN_QA_STALE = """
UPDATE golden_qa
SET is_stale = TRUE,
    status = CASE WHEN status = 'active' THEN 'stale' ELSE status END,
    stale_reason = COALESCE(NULLIF(stale_reason, ''), %s),
    version = version + 1,
    updated_at = NOW()
WHERE is_stale = FALSE
  AND (
      source_doc_id = ANY(%s)
      OR EXISTS (
          SELECT 1
          FROM golden_qa_doc_links l
          WHERE l.qa_id = golden_qa.qa_id AND l.doc_id = ANY(%s)
      )
  )
RETURNING qa_id
"""

SQL_RESTORE_GOLDEN_QA = """
UPDATE golden_qa
SET is_stale = %s,
    status = %s,
    stale_reason = %s,
    version = %s,
    updated_at = NOW()
WHERE qa_id = %s
"""

SQL_UPSERT_DOC = """
INSERT INTO documents (
    doc_id, rel_path, doc_hash, status, version, system_module, frontmatter, updated_at
)
VALUES (%s, %s, %s, %s, %s, %s, %s, NOW())
ON CONFLICT (doc_id) DO UPDATE SET
    rel_path = EXCLUDED.rel_path,
    doc_hash = EXCLUDED.doc_hash,
    status = EXCLUDED.status,
    version = EXCLUDED.version,
    system_module = EXCLUDED.system_module,
    frontmatter = EXCLUDED.frontmatter,
    updated_at = NOW()
"""

SQL_DELETE_DOCS = "DELETE FROM documents WHERE doc_id = ANY(%s)"
SQL_DELETE_MAPPINGS_DOC = "DELETE FROM chunk_mappings WHERE doc_id = %s"
SQL_DELETE_PARENTS_DOC = "DELETE FROM parent_chunks WHERE doc_id = %s"

SQL_INSERT_PARENT = """
INSERT INTO parent_chunks (
    parent_id, doc_id, level, heading_path, content, char_len, content_hash, extra_meta
)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
"""

SQL_INSERT_MAPPING = """
INSERT INTO chunk_mappings (
    child_id, parent_id, doc_id, chunk_index, content_hash, version, extra_meta, updated_at
)
VALUES (%s, %s, %s, %s, %s, %s, %s, NOW())
"""

SQL_UPSERT_RUN = """
INSERT INTO ingestion_runs (
    run_id, status, docs_added, docs_updated, docs_deleted,
    qa_report_json, error_message, started_at, finished_at
)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (run_id) DO UPDATE SET
    status = EXCLUDED.status,
    docs_added = EXCLUDED.docs_added,
    docs_updated = EXCLUDED.docs_updated,
    docs_deleted = EXCLUDED.docs_deleted,
    qa_report_json = EXCLUDED.qa_report_json,
    error_message = EXCLUDED.error_message,
    finished_at = EXCLUDED.finished_at
"""

SQL_UPDATE_RUN_STATUS = """
UPDATE ingestion_runs
SET status = %s,
    error_message = %s,
    finished_at = %s
WHERE run_id = %s
"""

SQL_TRY_ADVISORY_LOCK = "SELECT pg_try_advisory_lock(%s)"
SQL_ADVISORY_UNLOCK = "SELECT pg_advisory_unlock(%s)"
