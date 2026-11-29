"""BM25 tokenizer that keeps technical tokens intact (ORA-00060, x509, 502, OOMKilled, pg_locks)."""
import re

STOPWORDS = set("""a an and are as at be but by for from has have i in is it its of on or our so that the their
them then there these they this to was we were what when where which while who why will with you your can could
should would do does did not no yes after before some after all any been being into out up down over very just
also only more most than too how its it's i'm we're""".split())

_TOKEN = re.compile(r"[a-z]+-\d+|\d{3}|[a-z0-9_]+(?:\.[a-z0-9_]+)*", re.IGNORECASE)


def _stem(t: str) -> str:
    # light suffix stripping - avoids an NLTK dependency; good enough for BM25 recall
    for suf in ("ing", "ed", "es", "s"):
        if len(t) > 4 and t.endswith(suf) and not t.endswith("ss"):
            return t[: -len(suf)]
    return t


def tokenize(text: str) -> list[str]:
    toks = []
    for m in _TOKEN.findall((text or "").lower()):
        if m in STOPWORDS or len(m) < 2:
            continue
        toks.append(m if re.search(r"\d", m) else _stem(m))
    return toks
