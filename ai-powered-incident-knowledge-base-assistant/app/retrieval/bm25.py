"""Sparse keyword retrieval (BM25Okapi)."""
import pickle
from pathlib import Path

import numpy as np
from rank_bm25 import BM25Okapi

from app.retrieval.tokenizer import tokenize


class BM25Index:
    def __init__(self, bm25: BM25Okapi, doc_tokens: list[list[str]]):
        self.bm25 = bm25
        self.doc_tokens = doc_tokens
        self.doc_token_sets = [set(t) for t in doc_tokens]

    @classmethod
    def build(cls, documents: list[str]) -> "BM25Index":
        toks = [tokenize(d) for d in documents]
        return cls(BM25Okapi(toks, k1=1.4, b=0.75), toks)

    def save(self, path: Path) -> None:
        with open(path, "wb") as f:
            pickle.dump({"bm25": self.bm25, "tokens": self.doc_tokens}, f)

    @classmethod
    def load(cls, path: Path) -> "BM25Index":
        with open(path, "rb") as f:
            d = pickle.load(f)
        return cls(d["bm25"], d["tokens"])

    def search(self, query: str, candidates: np.ndarray, k: int) -> list[tuple[int, float]]:
        """Return (row_index, score) for the best k rows among `candidates`."""
        q = tokenize(query)
        if not q or len(candidates) == 0:
            return []
        scores = self.bm25.get_scores(q)[candidates]
        order = np.argsort(-scores)[:k]
        return [(int(candidates[i]), float(scores[i])) for i in order if scores[i] > 0]

    def matched_terms(self, query: str, row: int) -> list[str]:
        return sorted(set(tokenize(query)) & self.doc_token_sets[row])
