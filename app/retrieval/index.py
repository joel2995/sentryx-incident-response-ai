"""Offline index build (BM25 + embeddings + Chroma) with incremental re-embedding by content hash."""
import json
import time
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from app.core.config import Settings
from app.core.logging import get_logger
from app.ingestion.pipeline import load_kb
from app.retrieval.bm25 import BM25Index
from app.retrieval.embeddings import Embedder
from app.retrieval.vector_store import VectorStore

log = get_logger(__name__)


def paths(s: Settings) -> dict:
    d = s.index_dir
    return {"kb": d / "kb.pkl", "emb": d / "embeddings.npy", "bm25": d / "bm25.pkl", "meta": d / "meta.json",
            "lsa": d / "lsa.joblib", "chroma": d / "chroma"}


def build_index(s: Settings, force: bool = False, embedder: Embedder | None = None) -> dict:
    t0 = time.perf_counter()
    p = paths(s)
    ing = load_kb(s.kb_path, s.kb_additions_path)
    df = ing.df
    embedder = embedder or Embedder([s.embedding_model, s.embedding_fallback_model], p["lsa"])
    embedder.fit_offline(df["document"].tolist())

    # incremental: reuse vectors whose document hash + model are unchanged
    old_meta = json.loads(p["meta"].read_text()) if p["meta"].exists() and not force else {}
    reuse = {}
    if old_meta.get("embedding_model") == embedder.name and p["emb"].exists() and p["kb"].exists():
        old_df, old_emb = pd.read_pickle(p["kb"]), np.load(p["emb"])
        reuse = {h: old_emb[i] for i, h in enumerate(old_df["content_hash"])}
    todo = [i for i, h in enumerate(df["content_hash"]) if h not in reuse]
    emb = np.zeros((len(df), embedder.dim), dtype=np.float32)
    for i, h in enumerate(df["content_hash"]):
        if h in reuse:
            emb[i] = reuse[h]
    if todo:
        emb[todo] = embedder.encode_docs(df["document"].iloc[todo].tolist())
    log.info(f"Embedded {len(todo)} new/changed docs, reused {len(df) - len(todo)}")

    bm25 = BM25Index.build(df["document"].tolist())
    chroma_ok = VectorStore.build_chroma(p["chroma"], df, emb) if s.vector_backend == "chroma" else False

    df.to_pickle(p["kb"])
    np.save(p["emb"], emb)
    bm25.save(p["bm25"])
    meta = {"built_at": datetime.now(timezone.utc).isoformat(), "rows": len(df), "rejected_rows": len(ing.rejected),
            "pii_redacted_fields": ing.pii_rows, "embedding_kind": embedder.kind, "embedding_model": embedder.name,
            "dim": int(emb.shape[1]), "re_embedded": len(todo),
            "learned_incidents": int((df["source"] == "ticket_learned").sum()) if "source" in df else 0, "chroma": chroma_ok,
            "build_seconds": round(time.perf_counter() - t0, 1)}
    p["meta"].write_text(json.dumps(meta, indent=2))
    return meta
