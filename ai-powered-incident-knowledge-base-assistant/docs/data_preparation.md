# Data Preparation and Indexing (Task 1)

## 1. Inputs and findings
| Source | Rows | Has text? | Used for |
|---|---|---|---|
| `data/raw/seed_incident_response_150.xlsx` | 150 | Yes (6–8 word description, 1-line solution) | Seed KB (IDs and text preserved) |
| ITSM_data.csv (ITSM-Incident-Management repo) | 46,606 | No | Calibration of priority mix, resolution-time distribution, reopen/reassignment rates |
| UCI incident event log (ML-Incident-Management repo) | 141,712 events / 24,985 incidents | No | SLA behaviour (P1/P2 miss SLA most, reopened tickets miss 75%) |

Issues found in the seed:
- **143/150 rows are content duplicates**, leaving only 7 unique incidents.
- **Category labels are shifted.** Encoding Crash → *Security*, Unauthorized Access → *Performance*, High CPU → *Database*, Database Timeout → *Hardware*: 85 rows with clearly wrong labels. Two more types were refined (Slow Delivery → Performance, Streaming Failure → Media Pipeline), so **128 rows were recategorised**.
- There are no priority, timestamps, routing, or root cause, so triage, prediction and RCA cannot be built on it alone.

Issues found in ITSM_data.csv (reasons it isn't used directly):
- Mixed date formats.
- 3,811 negative durations.
- Corrupted `Handle_Time_hrs`.
- Impact `NS` with null priority.
- Dutch labels.
- No descriptions.

## 2. Building the 1,000-row knowledge base (`scripts/build_dataset.py`)
1. Clean the seed (trim, fix categories) and map each type to a failure pattern.
2. A pattern catalogue (`scripts/patterns.py`) defines **50 failure patterns in 10 categories**. Each has symptoms, exact error strings, 2–3 root causes with ordered resolution steps and a workaround, owning group, default tier, severity, and closure code.
3. Row slots:
   - 150 seed rows keep their IDs.
   - Each seed pattern gets 3 synthetic rows, which show its alternate root causes.
   - The remaining rows are spread evenly across the 43 new patterns, giving 19–25 rows per pattern.
4. Text is composed from sampled symptoms, error, scope, trigger and voice (45% user voice, 40% alert, 15% terse). Descriptions must be unique.
5. Metadata:
   - ITIL impact × urgency gives priority; non-production environments are capped at P3.
   - Resolution time is log-normal with median by priority × tier, inflated by reassignment and reopen.
   - SLA is met if resolution time ≤ target (P1 4 h, P2 8 h, P3 24 h, P4 72 h).
6. **Validation gates** fail the build on duplicate IDs, duplicate descriptions, nulls, bad time ordering, or a wrong row count.
7. Outputs: `incident_kb_1000.csv/.xlsx` (with a data dictionary and pattern catalogue), `eval_queries.csv` (64 hand-written queries), and `data_quality_report.json`.

Resulting distribution: P1 4.3% · P2 13.8% · P3 33.9% · P4 48.0%; SLA met 69.5%; reopen rate 5.2%; tiers L1 240 / L2 664 / L3 96.

## 3. Ingestion pipeline (`app/ingestion/pipeline.py`)
1. **Load and normalise:** Unicode NFKC, smart quotes, whitespace collapse.
2. **Validate:** every row goes through the `IncidentRecord` Pydantic schema (ranges, enums, required text). Invalid rows are **quarantined** and counted, never silently indexed.
3. **PII redaction:** emails, phone numbers, IPv4 addresses, card-like numbers and Aadhaar-like numbers are replaced with typed placeholders (`<IPV4>`). On this data it redacted the 7 firewall-log descriptions containing internal IPs.
4. **Document construction:** `title. description Error: … Category … CI … Root cause … Resolution … Steps … Tags`.
5. **Content hash** per document for incremental re-indexing.

## 4. Indexing (`app/retrieval/index.py`)
| Index | Details |
|---|---|
| Dense | `BAAI/bge-small-en-v1.5`, normalised 384-d vectors (query prefix *"Represent this sentence for searching relevant passages:"*), stored in `storage/index/embeddings.npy` and ChromaDB (cosine HNSW, metadata: category, subcategory, priority, environment, region, ci_type, tier, group, made_sla, opened_ts, pattern_id, root_cause_id) |
| Sparse | BM25Okapi (k1 = 1.4, b = 0.75), custom tokenizer that keeps `ora-00060`, `x509`, `502`, `pg_locks`, with light stemming and stop-words |
| Fallbacks | MiniLM embeddings if bge can't load; TF-IDF + SVD (LSA, 256-d) if no transformer model is available at all |
| Incremental | Only documents whose content hash or embedding model changed are re-embedded (`POST /admin/reindex`) |

Build: `python scripts/build_index.py` takes ~50 s on CPU for 1,000 docs, most of it model load and embedding.
