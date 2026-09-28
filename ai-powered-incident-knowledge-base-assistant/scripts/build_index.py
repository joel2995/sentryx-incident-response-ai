"""Build BM25 + embedding (+ Chroma) indexes from the knowledge base.  Usage: python scripts/build_index.py [--force]"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings  # noqa: E402
from app.core.logging import setup_logging  # noqa: E402
from app.retrieval.index import build_index  # noqa: E402

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="re-embed every document")
    a = ap.parse_args()
    s = get_settings()
    setup_logging(s.log_level)
    print(json.dumps(build_index(s, force=a.force), indent=2))
