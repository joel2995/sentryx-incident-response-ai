"""Text embeddings with graceful degradation:
   1. sentence-transformers primary model (bge-small-en-v1.5)
   2. sentence-transformers fallback model (all-MiniLM-L6-v2)
   3. LSA (TF-IDF + TruncatedSVD) fitted on the KB - fully offline, no downloads
"""
from pathlib import Path

import joblib
import numpy as np

from app.core.logging import get_logger
from app.core.net import use_system_certificates

log = get_logger(__name__)

BGE_QUERY_PREFIX = "Represent this sentence for searching relevant passages: "


def _l2norm(x: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(x, axis=1, keepdims=True)
    n[n == 0] = 1
    return (x / n).astype(np.float32)


class Embedder:
    def __init__(self, model_names: list[str], lsa_path: Path):
        self.kind, self.name, self._st, self._lsa = None, None, None, None
        self.lsa_path = lsa_path
        use_system_certificates()
        for name in model_names:
            try:
                from sentence_transformers import SentenceTransformer

                self._st = SentenceTransformer(name, device="cpu")
                self.kind, self.name = "sentence-transformers", name
                log.info(f"Embedding model loaded: {name}")
                break
            except Exception as e:  # network / missing package / bad name
                log.warning(f"Could not load embedding model {name}: {e.__class__.__name__}: {str(e)[:160]}")
        if self._st is None:
            self.kind, self.name = "lsa", "tfidf-svd-256"
            if lsa_path.exists():
                self._lsa = joblib.load(lsa_path)
            log.warning("Falling back to LSA embeddings (offline mode)")

    @property
    def dim(self) -> int:
        if self._st is not None:
            fn = getattr(self._st, "get_embedding_dimension", None) or self._st.get_sentence_embedding_dimension
            return fn()
        return self._lsa[1].n_components if self._lsa else 256

    def fit_offline(self, corpus: list[str]) -> None:
        """Fit LSA on the corpus (only used by the offline fallback)."""
        if self.kind != "lsa":
            return
        from sklearn.decomposition import TruncatedSVD
        from sklearn.feature_extraction.text import TfidfVectorizer

        tfidf = TfidfVectorizer(ngram_range=(1, 2), min_df=2, sublinear_tf=True, stop_words="english")
        x = tfidf.fit_transform(corpus)
        svd = TruncatedSVD(n_components=min(256, x.shape[1] - 1), random_state=42).fit(x)
        self._lsa = (tfidf, svd)
        joblib.dump(self._lsa, self.lsa_path)

    def encode_docs(self, texts: list[str], batch_size: int = 64) -> np.ndarray:
        if self._st is not None:
            return self._st.encode(texts, batch_size=batch_size, normalize_embeddings=True,
                                   show_progress_bar=False).astype(np.float32)
        return _l2norm(self._lsa[1].transform(self._lsa[0].transform(texts)))

    def encode_query(self, text: str) -> np.ndarray:
        if self._st is not None:
            q = BGE_QUERY_PREFIX + text if "bge" in (self.name or "").lower() else text
            return self._st.encode([q], normalize_embeddings=True, show_progress_bar=False).astype(np.float32)[0]
        return _l2norm(self._lsa[1].transform(self._lsa[0].transform([text])))[0]
