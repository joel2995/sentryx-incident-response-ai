# Event streaming (Kafka) and warehouse analytics (SQLite)

## 1. Why Kafka fits, and why Spark does not
- **Kafka fits.** Incident management is event-driven: tickets are created, escalated and resolved; SLAs tick; bursts of similar tickets signal a major incident. Publishing these as events decouples the latency-critical API from the processes that watch them (alerts, analytics, audit), and new consumers can subscribe without API changes.
- **Spark does not fit here.** The real data is 46,606 tickets (~10 MB). The same analytics run in **~4 s** in SQLite, where a Spark job needed ~55 s plus a JVM and Hadoop binaries (streaming checkpoints didn't even run on Windows). Spark was therefore removed as over-engineering.
- **The SQL is standard** (CTEs, window functions), so it ports unchanged to Postgres, a cloud warehouse or Spark SQL if the data ever grows by orders of magnitude.

## 2. Kafka: producers
The API publishes an immutable event for everything important. Publishing never raises and never blocks a user request.

| Event types | Topic | Published from |
|---|---|---|
| `ticket.created / claimed / escalated / resolved / status / comment …` | `incident-kb.tickets` | `WorkspaceStore.create_ticket / update_ticket` |
| `kb.proposed / approved / rejected / published` | `incident-kb.knowledge` | the audit trail |
| `query.resolve / query.search / query.copilot / query.assistant` | `incident-kb.queries` | query log, Copilot |
| `feedback.given` | `incident-kb.feedback` | feedback store |
| `guardrail.blocked / masked / review_required` (never the attack text itself) | `incident-kb.guardrails` | guardrails |
| `audit.*` | `incident-kb.audit` | every audited action |
| `log.warning / log.error` (`STREAM_LOGS=true`) | `incident-kb.logs` | log handler |
| `alert.major_incident / sla_at_risk / sla_breached` | `incident-kb.alerts` | the consumers |

- **Envelope:** `{event_id, type, ts, source, key, data}`.
- **Key:** the ticket number, so all events of one ticket go to one partition and stay in order.
- **Producer settings:** `acks=1`, batching, retries. A failed delivery goes to the local log (dead letter).

**Backends (`EVENT_BUS`):**
- `kafka`: a real broker (`docker compose up -d kafka`).
- `file` (default): an append-only JSONL log per topic in `storage/events/` with consumer-group offsets. It has the same semantics, so everything runs without a broker.
- `off`: no events.

If Kafka is unreachable at startup the API degrades to the file log, and Admin → System shows it.

## 3. Kafka: consumers (`python -m app.streaming.consumers [--follow] [--clock event]`)
All processors are at-least-once: offsets are committed only after a batch is processed.

| Processor | What it does |
|---|---|
| `warehouse` | Every event goes into `warehouse.db → stream_events`. Idempotent on `event_id`, so redeliveries are harmless |
| `major` | Sliding 60-minute event-time window of new tickets per category. It alerts when the count reaches `max(10, 4 × normal rate)`, at most once per window |
| `sla` | Alerts once at 80% of the SLA used, and once at breach; resolved tickets stop being tracked |

The replay producer (`python -m app.streaming.replay --limit 3000`) streams real ServiceNow history as `ticket.created` and `ticket.resolved` events. On 3,000 tickets (5,835 events) the consumers raised 117 major-incident and 1,642 SLA alerts. Alerts appear on Admin → System, in the Copilot ("any alerts?") and on Insights.

## 4. Warehouse analytics (`python -m pipelines.analytics`, ~4 s)
1. **Model:** `itsm_fact` is an analytics-ready fact table with pre-computed month, hour, weekday and reassignment bucket, so queries group on plain indexed columns instead of evaluating `strftime()` per row.
2. **Tune:**
   - six **covering indexes** (one per access path);
   - `ANALYZE` planner statistics;
   - WAL mode, `synchronous=NORMAL`, an in-memory temp store, a 64 MB cache and memory-mapped I/O.
3. **Query:** CTEs and **window functions**:
   - exact median/P90 via `ROW_NUMBER() OVER (PARTITION BY …)`;
   - `LAG` for month-over-month growth, plus a rolling `AVG … ROWS BETWEEN 2 PRECEDING`;
   - `RANK() OVER (PARTITION BY ci_cat)` for CI hot-spots, and `SUM(COUNT(*)) OVER ()` for shares;
   - `json_extract` over the Kafka sink table.
4. **Prove:**
   - `EXPLAIN QUERY PLAN` for every query (the report shows *USING COVERING INDEX*);
   - raw table vs tuned fact table timings: **×11-17** on scans and **×211** on an indexed lookup, **×13 overall**;
   - SQL medians match pandas to within 0.1 h.
5. **Learn:** a scikit-learn model predicts at open time whether a ticket will run longer than the P75 for its priority. It compares logistic regression with gradient boosting on a time-based split; gradient boosting is selected with **ROC-AUC 0.663** (baseline 0.5; its accuracy 0.772 is only slightly above the always-negative 0.759, which the report states honestly).
6. **Load:** `an_*` tables, `data/processed/analytics.json` (served at `GET /api/v1/insights/analytics` → Insights page) and `reports/analytics_report.md`.

The operational databases are optimised too: `workspace.db` and `feedback.db` run in WAL mode with indexes on the hot paths (queue by tier/status, assignee, SLA due, ticket timeline, review queue, audit, query log).

## 5. Run it
```bash
python -m pipelines.itsm_etl                        # cleaned ServiceNow data -> warehouse
python -m app.streaming.replay --limit 3000         # producer: real history as events
python -m app.streaming.consumers --clock event     # consumers: sink + alerts
python -m pipelines.analytics                       # optimised SQL + ML -> Insights
```
With a real broker:
- start it with `docker compose up -d kafka`;
- set `EVENT_BUS=kafka` in `.env` and restart the API;
- run `python -m app.streaming.consumers --follow`;
- optionally, `docker compose --profile streaming up -d kafka-ui` gives a web view of topics at http://localhost:8080.
