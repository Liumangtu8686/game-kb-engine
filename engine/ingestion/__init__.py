"""Incremental Markdown ingestion pipeline package."""
from __future__ import annotations

from engine.ingestion.chunker import MarkdownDocChunker
from engine.ingestion.config import IngestionSettings
from engine.ingestion.draft_processor import DraftProcessor
from engine.ingestion.pg_store import PostgresIngestionStore
from engine.ingestion.pgvector_writer import PgVectorIndexWriter, RemoteOrLocalEmbeddingProvider
from engine.ingestion.qa_checker import MarkdownIngestionQAChecker
from engine.ingestion.review_agent import BaseDocumentReviewAgent, RestrictedDocumentReviewAgent
from engine.ingestion.sync_service import IncrementalSyncService
from engine.ingestion.vector_writer import (
    ChromaVectorIndexWriter,
    SentenceTransformerEmbeddingProvider,
)

__all__ = [
    "BaseDocumentReviewAgent",
    "ChromaVectorIndexWriter",
    "DraftProcessor",
    "IncrementalSyncService",
    "IngestionSettings",
    "MarkdownDocChunker",
    "MarkdownIngestionQAChecker",
    "PgVectorIndexWriter",
    "PostgresIngestionStore",
    "RemoteOrLocalEmbeddingProvider",
    "RestrictedDocumentReviewAgent",
    "SentenceTransformerEmbeddingProvider",
]
