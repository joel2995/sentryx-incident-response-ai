"""Domain query expansion: map colloquial IT-support phrasing to the vocabulary used in incident records.

Applied to the keyword (BM25) query only - the dense embedding already captures paraphrases, and the
cross-encoder reranker judges the original question, so expansion can widen recall without distorting relevance.
Motivated by evaluation misses such as "servers maxed out on CPU ... crawling" (see docs/evaluation.md).
"""
import re

# phrase (regex, lower-case) -> terms appended to the keyword query
EXPANSIONS: list[tuple[str, str]] = [
    (r"\bmaxed out\b|\bpegged\b|\bflat[- ]?out\b|\bat 100\s?%", "utilisation 100% saturated high cpu load"),
    (r"\bcrawl(ing)?\b|\bsluggish\b|\bdragging\b", "slow latency degraded response"),
    (r"\bhang(s|ing)?\b|\bfreez(e|es|ing)\b|\bstuck\b", "unresponsive timeout lock wait"),
    (r"\bcan'?t (log ?in|sign ?in)\b|\blocked out\b|\blogin (fails|failing)\b", "authentication login failed account locked"),
    (r"\bdown\b|\bnot reachable\b|\bunreachable\b|\bno response\b", "outage unavailable connection refused"),
    (r"\bstale\b|\bold data\b|\bout of date\b", "lag replication stale outdated"),
    (r"\bovernight\b|\bnightly\b", "batch job etl schedule"),
    (r"\bafter\b.{0,25}\b(maintenance|patch|change|upgrade|window)\b", "change firewall rule configuration deployment"),
    (r"\bcan'?t (talk|connect) to\b|\bconnection (drops|dropped)\b", "connectivity port blocked firewall timeout"),
    (r"\bfull\b|\bno space\b|\bout of space\b", "disk capacity storage exceeded"),
    (r"\bcert(ificate)?\b.*\b(expired|invalid)\b|\bnot private\b", "ssl tls certificate expired"),
    (r"\bvpn\b|\bremote(ly)?\b|\bfrom home\b", "vpn remote access gateway"),
    (r"\bbuffering\b|\bstream(ing)? (stopped|down)\b", "live stream ingest rtmp hls"),
    (r"\bmemory\b.*\b(grows|climbs|keeps increasing)\b|\bslows? down over time\b", "memory leak heap oom"),
]
_COMPILED = [(re.compile(p, re.IGNORECASE), terms) for p, terms in EXPANSIONS]


def expand_query(query: str) -> tuple[str, list[str]]:
    """Return (expanded_keyword_query, list_of_added_terms)."""
    added = [terms for rx, terms in _COMPILED if rx.search(query)]
    return (f"{query} {' '.join(added)}" if added else query), added
