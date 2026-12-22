"""基于独立 Jieba Tokenizer 实例 + BM25Okapi 的稀疏关键词检索引擎。"""
from __future__ import annotations

from pathlib import Path
import re
import threading
from typing import Any, Callable, Sequence

import jieba
from rank_bm25 import BM25Okapi

from engine.retrieval.rag_core.constants import (
    BM25_CACHE_KEY_DECIMALS,
    DEFAULT_BM25_B,
    DEFAULT_BM25_K1,
    DEFAULT_BM25_TOP_N,
    DOC_STEM_MAX_LEN,
    DOC_STEM_MIN_LEN,
    DOC_STEM_TERM_FREQ,
    GAME_DICT_TERM_FREQ,
    GAME_DOMAIN_TERMS,
    TOKEN_VALID_RE,
)
from engine.retrieval.rag_core.interfaces import BaseSparseRetriever


class BM25Engine(BaseSparseRetriever):
    """线程安全的内存 BM25 检索引擎，使用独立 jieba.Tokenizer 实例隔离项目词典。"""

    def __init__(
        self,
        corpus_loader: Callable[[], list[dict[str, Any]]],
        *,
        domain_terms: Sequence[str] = (),
        data_dir: Path | None = None,
    ) -> None:
        self._lock = threading.Lock()
        self._corpus_loader = corpus_loader
        self._domain_terms: tuple[str, ...] = tuple(
            t.strip() for t in (domain_terms or GAME_DOMAIN_TERMS) if t and t.strip()
        )
        self._data_dir: Path | None = data_dir
        self._corpus: list[dict[str, Any]] | None = None
        self._bm25_cache: dict[tuple[float, float, bool], BM25Okapi] = {}
        self._base_tokenizer: jieba.Tokenizer = jieba.Tokenizer()
        self._game_tokenizer: jieba.Tokenizer | None = None

    def configure(
        self,
        *,
        domain_terms: Sequence[str] | None = None,
        data_dir: Path | None = None,
    ) -> None:
        """更新项目专有词典与显式文档目录，并重置隔离分词器与缓存。"""
        with self._lock:
            if domain_terms is not None:
                self._domain_terms = tuple(t.strip() for t in domain_terms if t and t.strip())
            if data_dir is not None:
                self._data_dir = data_dir
            self._corpus = None
            self._bm25_cache.clear()
            self._game_tokenizer = None

    def invalidate_cache(self) -> None:
        with self._lock:
            self._corpus = None
            self._bm25_cache.clear()
            self._game_tokenizer = None

    def _ensure_corpus(self) -> None:
        if self._corpus is None:
            self._corpus = self._corpus_loader()

    def _ensure_game_tokenizer(self) -> jieba.Tokenizer:
        if self._game_tokenizer is not None:
            return self._game_tokenizer
        tok = jieba.Tokenizer()
        for term in self._domain_terms:
            tok.add_word(term, freq=GAME_DICT_TERM_FREQ)
        if self._data_dir is not None and self._data_dir.exists():
            for path in sorted(self._data_dir.rglob("*.md")):
                stem = re.sub(r"^\d+-", "", path.stem)
                if DOC_STEM_MIN_LEN <= len(stem) <= DOC_STEM_MAX_LEN:
                    tok.add_word(stem, freq=DOC_STEM_TERM_FREQ)
        self._game_tokenizer = tok
        return tok

    def tokenize(self, text: str, use_game_dict: bool = True) -> list[str]:
        tokenizer = self._ensure_game_tokenizer() if use_game_dict else self._base_tokenizer
        tokens: list[str] = []
        for raw_tok in tokenizer.cut_for_search(text.lower()):
            tok = raw_tok.strip()
            if tok and TOKEN_VALID_RE.match(tok):
                tokens.append(tok)
        return tokens

    def _get_index(self, k1: float, b: float, use_game_dict: bool) -> BM25Okapi:
        key = (round(k1, BM25_CACHE_KEY_DECIMALS), round(b, BM25_CACHE_KEY_DECIMALS), bool(use_game_dict))
        with self._lock:
            self._ensure_corpus()
            if key not in self._bm25_cache:
                assert self._corpus is not None
                tokenized = [self.tokenize(doc["embed_text"], use_game_dict) for doc in self._corpus]
                self._bm25_cache[key] = BM25Okapi(tokenized, k1=k1, b=b)
            return self._bm25_cache[key]

    def search(
        self,
        query: str,
        top_n: int = DEFAULT_BM25_TOP_N,
        k1: float = DEFAULT_BM25_K1,
        b: float = DEFAULT_BM25_B,
        use_game_dict: bool = True,
    ) -> list[dict[str, Any]]:
        bm25 = self._get_index(k1=k1, b=b, use_game_dict=use_game_dict)
        q_tokens = self.tokenize(query, use_game_dict=use_game_dict)
        if not q_tokens:
            return []
        scores = bm25.get_scores(q_tokens)
        ranked = sorted(
            ((idx, float(sc)) for idx, sc in enumerate(scores) if sc > 0),
            key=lambda x: x[1],
            reverse=True,
        )[:top_n]
        assert self._corpus is not None
        return [
            {
                "id": self._corpus[idx]["id"],
                "bm25_score": sc,
                "meta": self._corpus[idx]["meta"],
                "text": self._corpus[idx]["text"],
            }
            for idx, sc in ranked
        ]
