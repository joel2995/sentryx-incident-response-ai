# Warehouse analytics report

Generated 2026-09-29T15:59:22+00:00 by `pipelines/analytics.py` (SQLite 3.40.1) in 3.8 s.

| Stage | Result |
|---|---|
| Data | 46,606 real ServiceNow tickets (`itsm_fact`, 6 covering indexes, ANALYZE statistics) |
| Optimisation | 4 dashboard queries: raw table 105.1 ms → tuned fact table 7.9 ms (×13.3 overall) |
| Cross-check | SQL window-function medians vs pandas: max difference 0.1 h |
| ML (gradient_boosting) | ROC-AUC **0.663** (baseline 0.5), PR-AUC 0.414 (positive rate 0.241), accuracy 0.772 vs always-negative 0.759; time-based 80/20 |

## Query performance (EXPLAIN QUERY PLAN)

| Query | ms | rows | index used | plan |
|---|---|---|---|---|
| priority_sla | 95.6 | 5 | yes | MATERIALIZE pct; CO-ROUTINE ranked |
| monthly_trend | 3.3 | 34 | yes | CO-ROUTINE (subquery-3); CO-ROUTINE (subquery-4) |
| ci_hotspots | 6.8 | 20 | yes | CO-ROUTINE r; CO-ROUTINE (subquery-4) |
| reassignment_impact | 113.9 | 5 | yes | CO-ROUTINE ranked; CO-ROUTINE (subquery-3) |
| closure_codes | 2.9 | 8 | yes | CO-ROUTINE (subquery-2); SCAN itsm_fact USING COVERING INDEX ix_fact_closure |
| load_heatmap | 3.0 | 164 | yes | SCAN itsm_fact USING COVERING INDEX ix_fact_load |
| kb_root_causes | 0.9 | 15 | yes | SCAN kb_incidents USING INDEX ix_kb_cat_rc; USE TEMP B-TREE FOR ORDER BY |
| stream_event_types | 0.7 | 5 | yes | SCAN stream_events USING COVERING INDEX ix_stream_events_type; USE TEMP B-TREE FOR ORDER BY |
| stream_alerts_by_category | 3.8 | 12 | yes | SCAN stream_events USING INDEX ix_stream_events_type; USE TEMP B-TREE FOR GROUP BY |
| stream_query_quality | 2.4 | 0 | no | SCAN stream_events; USE TEMP B-TREE FOR GROUP BY |

## Optimisation: raw table vs tuned fact table

| Query | raw ms | tuned ms | speed-up | tuned plan |
|---|---|---|---|---|
| monthly volume | 25.43 | 2.2 | ×11.6 | SCAN itsm_fact USING COVERING INDEX ix_fact_month |
| hour x weekday load | 42.23 | 2.45 | ×17.2 | SCAN itsm_fact USING COVERING INDEX ix_fact_load |
| slow P2 tickets (> 100 h) | 2.11 | 0.01 | ×211.0 | SEARCH itsm_fact USING COVERING INDEX ix_fact_priority_res (priority=? AND resolution_hrs>?) |
| CI hot-spot counts | 35.35 | 3.26 | ×10.8 | SCAN itsm_fact USING COVERING INDEX ix_fact_ci |

## Model candidates

| Model | ROC-AUC | PR-AUC | Accuracy |
|---|---|---|---|
| logistic_regression | 0.648 | 0.376 | 0.76 |
| gradient_boosting | 0.663 | 0.414 | 0.772 |

## Priority sla

| priority | tickets | median_resolution_hrs | p90_resolution_hrs | reopen_rate | avg_reassignments |
|---|---|---|---|---|---|
| 1 | 3 | 1466.7 | 1466.7 | 1.0 | 0.33 |
| 2 | 697 | 3.1 | 730.0 | 0.0172 | 0.57 |
| 3 | 6671 | 3.1 | 746.6 | 0.036 | 0.88 |
| 4 | 22749 | 5.2 | 1544.7 | 0.0437 | 1.03 |
| 5 | 16486 | 40.7 | 2328.3 | 0.0627 | 1.4 |

## Monthly trend

| month | tickets | mom_growth_pct | rolling_3m_avg |
|---|---|---|---|
| 2012-01 | 1 | nan | 1.0 |
| 2012-02 | 1 | 0.0 | 1.0 |
| 2012-03 | 2 | 100.0 | 1.3 |
| 2012-05 | 2 | 0.0 | 1.7 |
| 2012-07 | 2 | 0.0 | 2.0 |
| 2012-08 | 3 | 50.0 | 2.3 |
| 2012-09 | 1 | -66.7 | 2.0 |
| 2012-10 | 6 | 500.0 | 3.3 |
| 2012-11 | 1 | -83.3 | 2.7 |
| 2012-12 | 2 | 100.0 | 3.0 |
| 2013-01 | 764 | 38100.0 | 255.7 |
| 2013-02 | 828 | 8.4 | 531.3 |
| 2013-03 | 869 | 5.0 | 820.3 |
| 2013-04 | 1196 | 37.6 | 964.3 |
| 2013-05 | 825 | -31.0 | 963.3 |

## Ci hotspots

| ci_cat | ci_subcat | tickets | reopen_rate | mean_resolution_hrs | rank_in_category |
|---|---|---|---|---|---|
| application | Server Based Application | 17478 | 0.0556 | 546.5 | 1 |
| application | Web Based Application | 9022 | 0.0387 | 628.1 | 2 |
| subapplication | Web Based Application | 6289 | 0.0469 | 409.1 | 1 |
| application | Desktop Application | 3876 | 0.0333 | 580.6 | 3 |
| computer | Laptop | 1921 | 0.0427 | 1000.7 | 1 |
| subapplication | Server Based Application | 1332 | 0.0353 | 181.8 | 2 |
| computer | Banking Device | 916 | 0.0087 | 488.6 | 2 |
| storage | SAN | 549 | 0.0164 | 644.2 | 1 |
| computer | Desktop | 423 | 0.0567 | 892.0 | 3 |
| hardware | DataCenterEquipment | 277 | 0.0253 | 534.3 | 1 |
| software | System Software | 272 | 0.0368 | 266.2 | 1 |
| displaydevice | Monitor | 212 | 0.0236 | 1097.0 | 1 |
| database | Database | 211 | 0.1137 | 110.1 | 1 |
| storage | Controller | 146 | 0.0205 | 147.9 | 2 |
| subapplication | Citrix | 133 | 0.0075 | 864.7 | 3 |

## Reassignment impact

| reassignments | tickets | median_resolution_hrs | reopen_rate |
|---|---|---|---|
| 0 | 25235 | 2.2 | 0.0215 |
| 1 | 6131 | 28.3 | 0.0377 |
| 2-3 | 6373 | 139.5 | 0.0681 |
| 4-7 | 2504 | 596.9 | 0.1681 |
| 8+ | 771 | 1053.0 | 0.2464 |

## Closure codes

| closure_code | tickets | share |
|---|---|---|
| Other | 16471 | 0.3534 |
| Software | 13027 | 0.2795 |
| User error | 3554 | 0.0763 |
| No error - works as designed | 3530 | 0.0757 |
| Hardware | 2999 | 0.0643 |
| Data | 2209 | 0.0474 |
| Unknown | 1590 | 0.0341 |
| Operator error | 1539 | 0.033 |

## Load heatmap

| weekday | hour | tickets |
|---|---|---|
| 0 | 0 | 8 |
| 0 | 1 | 5 |
| 0 | 2 | 2 |
| 0 | 3 | 3 |
| 0 | 4 | 1 |
| 0 | 5 | 5 |
| 0 | 6 | 5 |
| 0 | 7 | 26 |
| 0 | 8 | 201 |
| 0 | 9 | 399 |
| 0 | 10 | 416 |
| 0 | 11 | 449 |
| 0 | 12 | 261 |
| 0 | 13 | 308 |
| 0 | 14 | 339 |

## Kb root causes

| category | root_cause | incidents | sla_met_rate | mean_resolution_hrs |
|---|---|---|---|---|
| Media Pipeline | Outdated codec library cannot handle new source file profile | 22 | 0.682 | 45.3 |
| Performance | CDN cache purged/invalidated globally, causing cache misses | 22 | 0.864 | 22.9 |
| Storage | Old media assets and temporary transcode files were never archived, filling the primary volume | 22 | 0.818 | 24.2 |
| Database | Missing indexes cause full table scans on high-traffic queries | 21 | 0.524 | 24.9 |
| Media Pipeline | Streaming service hung and network interface stopped forwarding packets | 21 | 0.571 | 44.8 |
| Performance | Processing parameters (thread count/quality preset) set too aggressively for the host | 21 | 0.762 | 28.8 |
| Security | Credential-stuffing / brute-force attack against exposed login endpoint | 21 | 0.714 | 33.8 |
| Configuration | Flag targeting rule set to all users by mistake | 17 | 0.882 | 18.9 |
| Application | New release introduced a code defect in a common request path | 16 | 0.5 | 29.7 |
| Database | Each app instance opens its own large pool; scale-out exceeded DB max_connections | 16 | 0.75 | 24.9 |
| Media Pipeline | DRM provider credential/certificate expired | 16 | 0.625 | 30.9 |
| Storage | NFS server was restarted/failed over and clients kept stale file handles | 16 | 0.875 | 32.2 |
| Application | Liveness probe too aggressive - app needs longer warm-up than probe allows | 15 | 0.667 | 31.6 |
| Configuration | Deployment pipeline used the wrong environment variable file | 15 | 0.467 | 54.2 |
| Hardware | Failed chassis fan | 15 | 0.933 | 22.1 |

## Stream event types

| type | events |
|---|---|
| ticket.created | 3000 |
| ticket.resolved | 2835 |
| alert.sla_breached | 1592 |
| alert.major_incident | 117 |
| alert.sla_at_risk | 50 |

## Stream alerts by category

| type | category | alerts |
|---|---|---|
| alert.sla_breached | Server Based Application | 591 |
| alert.sla_breached | Web Based Application | 499 |
| alert.sla_breached | Desktop Application | 169 |
| alert.sla_breached | Laptop | 88 |
| alert.major_incident | Server Based Application | 62 |
| alert.sla_breached | SAP | 51 |
| alert.major_incident | Web Based Application | 49 |
| alert.sla_breached | Banking Device | 46 |
| alert.sla_breached | Client Based Application | 25 |
| alert.sla_at_risk | Server Based Application | 24 |
| alert.sla_breached | Desktop | 22 |
| alert.sla_breached | Citrix | 21 |

## Stream query quality

| mode | answers | in_scope_rate | mean_latency_ms |
|---|---|---|---|
