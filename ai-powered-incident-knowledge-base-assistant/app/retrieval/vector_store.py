"""Dense vector store. ChromaDB (persistent, metadata filters) with an in-memory NumPy fallback.

Both backends are fed the same embeddings, so results are identical; NumPy is used if Chroma
is unavailable or fails, and for brute-force search over a pre-filtered candidate set.
"""
from pathlib import Path

import numpy as np
import pandas as pd

from app.core.logging import get_logger
from app.schemas.models import SearchFilters

log = get_logger(__name__)
COLLECTION = "incidents"
META_COLS = ["category", "subcategory", "priority", "environment", "region", "ci_type", "support_tier",
             "assignment_group", "made_sla", "opened_ts", "pattern_id", "root_cause_id"]


def chroma_where(f: SearchFilters) -> dict | None:
    conds = []
    for field in ("category", "subcategory", "priority", "environment", "region", "ci_type", "support_tier", "assignment_group"):
        vals = getattr(f, field)
        if vals:
            conds.append({field: {"$in": list(vals)}})
    if f.made_sla is not None:
        conds.append({"made_sla": {"$eq": bool(f.made_sla)}})
    if f.opened_from:
        conds.append({"opened_ts": {"$gte": int(pd.Timestamp(f.opened_from).timestamp())}})
    if f.opened_to:
        conds.append({"opened_ts": {"$lte": int(pd.Timestamp(f.opened_to).timestamp())}})
    if not conds:
        return None
    return conds[0] if len(conds) == 1 else {"$and": conds}


class VectorStore:
    def __init__(self, embeddings: np.ndarray, ids: list[str], backend: str = "numpy", chroma_dir: Path | None = None):
        self.emb = embeddings
        self.ids = ids
        self.id_to_row = {i: r for r, i in enumerate(ids)}
        self.backend = "numpy"
        self._col = None
        if backend == "chroma" and chroma_dir is not None:
            try:
                import chromadb

                client = chromadb.PersistentClient(path=str(chroma_dir))
                self._col = client.get_collection(COLLECTION)
                if self._col.count() == len(ids):
                    self.backend = "chroma"
                else:
                    log.warning("Chroma collection size mismatch - using NumPy backend")
            except Exception as e:
                log.warning(f"Chroma unavailable ({e.__class__.__name__}) - using NumPy backend")

    @staticmethod
    def build_chroma(chroma_dir: Path, df: pd.DataFrame, embeddings: np.ndarray) -> bool:
        try:
            import chromadb

            client = chromadb.PersistentClient(path=str(chroma_dir))
            try:
                client.delete_collection(COLLECTION)
            except Exception:
                pass
            col = client.create_collection(COLLECTION, metadata={"hnsw:space": "cosine"})
            metas = df[META_COLS].copy()
            metas["made_sla"] = metas["made_sla"].astype(bool)
            metas["opened_ts"] = metas["opened_ts"].astype(int)
            for s in range(0, len(df), 256):
                col.add(ids=df["incident_id"].iloc[s:s + 256].tolist(),
                        embeddings=embeddings[s:s + 256].tolist(),
                        documents=df["document"].iloc[s:s + 256].tolist(),
                        metadatas=metas.iloc[s:s + 256].to_dict("records"))
            return True
        except Exception as e:
            log.warning(f"Chroma build skipped: {e.__class__.__name__}: {e}")
            return False

    def search(self, qvec: np.ndarray, candidates: np.ndarray, k: int, filters: SearchFilters | None = None) -> list[tuple[int, float]]:
        if len(candidates) == 0:
            return []
        if self.backend == "chroma":
            try:
                res = self._col.query(query_embeddings=[qvec.tolist()], n_results=min(k, len(candidates)),
                                      where=chroma_where(filters) if filters else None)
                return [(self.id_to_row[i], 1.0 - float(d)) for i, d in zip(res["ids"][0], res["distances"][0])]
            except Exception as e:
                log.warning(f"Chroma query failed, NumPy fallback: {e}")
        sims = self.emb[candidates] @ qvec
        order = np.argsort(-sims)[:k]
        return [(int(candidates[i]), float(sims[i])) for i in order]
