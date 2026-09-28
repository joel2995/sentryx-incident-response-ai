# Data Quality Report - ITSM ServiceNow export

Generated 2026-09-28 16:32 UTC by `pipelines/itsm_etl.py`.

## Cleaning log

| Step | Count |
|---|---|
| rows in | 46,606 |
| duplicate ids removed | 0 |
| unparsed open time | 0 |
| impact not set | 1,380 |
| priority imputed from urgency | 1,380 |
| handle time corrupted | 31,252 |
| close before open nulled | 3,897 |
| negative durations nulled | 3,811 |
| resolution outliers flagged gt p99 | 411 |
| dutch labels translated | 157 |
| rows out | 46,606 |

## Quality gates

| Check | Result |
|---|---|
| incident_id is unique | PASS |
| open_time parsed for 100% of rows | PASS |
| no negative resolution durations remain | PASS |
| priority in 1..5 where present | PASS |
| impact in 1..5 where present | PASS |
| reassignments >= 0 | PASS |
| closed_time >= open_time | PASS |
| >= 85% rows have a valid resolution time | PASS |

## Calibration statistics (used to shape the synthetic knowledge base)

```json
{
  "source": "ITSM_data.csv (ServiceNow export, cleaned)",
  "rows": 46606,
  "priority_mix": {
    "1.0": 0.0001,
    "2.0": 0.015,
    "3.0": 0.1431,
    "4.0": 0.4881,
    "5.0": 0.3537
  },
  "resolution_hrs_median_by_priority": {
    "1.0": 1466.72,
    "2.0": 3.07,
    "3.0": 3.05,
    "4.0": 5.15,
    "5.0": 40.71
  },
  "resolution_hrs_p90_by_priority": {
    "1.0": 3808.8,
    "2.0": 736.9,
    "3.0": 746.7,
    "4.0": 1546.3,
    "5.0": 2328.8
  },
  "resolution_hrs_mean_vs_median": {
    "mean": 556.1,
    "median": 10.3
  },
  "reopen_rate": 0.049,
  "reassignments": {
    "mean": 1.132,
    "p90": 3.0,
    "max": 46.0
  },
  "top_closure_codes": {
    "Other": 0.357,
    "Software": 0.282,
    "User error": 0.077,
    "No error - works as designed": 0.076,
    "Hardware": 0.065,
    "Data": 0.048
  },
  "open_hour_profile": {
    "0": 0.0011,
    "1": 0.0009,
    "2": 0.0005,
    "3": 0.0004,
    "4": 0.0005,
    "5": 0.0007,
    "6": 0.0012,
    "7": 0.0117,
    "8": 0.0649,
    "9": 0.1244,
    "10": 0.13,
    "11": 0.13,
    "12": 0.0908,
    "13": 0.0986,
    "14": 0.1126,
    "15": 0.1101,
    "16": 0.087,
    "17": 0.0251,
    "18": 0.0044,
    "19": 0.0023,
    "20": 0.0009,
    "21": 0.0009,
    "22": 0.0005,
    "23": 0.0005
  }
}
```

## Synthetic KB vs real data

```json
{
  "reopen_rate": {
    "real": 0.049,
    "kb": 0.052
  },
  "resolution_heavy_tail_mean_over_median": {
    "real": 54.0,
    "kb": 1.7
  },
  "low_priority_share": {
    "real_p4_p5": 0.842,
    "kb_p3_p4": 0.819
  }
}
```

## Column profile (raw)

| Column | Null % | Distinct | Example |
|---|---|---|---|
| CI_Name | 0.0 | 3019 | SUB000508 |
| CI_Cat | 0.24 | 12 | subapplication |
| CI_Subcat | 0.24 | 64 | Web Based Application |
| WBS | 0.0 | 274 | WBS000162 |
| Incident_ID | 0.0 | 46606 | IM0000004 |
| Status | 0.0 | 2 | Closed |
| Impact | 0.0 | 6 | 4 |
| Urgency | 0.0 | 6 | 4 |
| Priority | 2.96 | 5 | 4 |
| number_cnt | 0.0 | 46606 | 0.601292279 |
| Category | 0.0 | 4 | incident |
| KB_number | 0.0 | 1825 | KM0000553 |
| Alert_Status | 0.0 | 1 | closed |
| No_of_Reassignments | 0.0 | 41 | 26 |
| Open_Time | 0.0 | 34636 | 5/2/2012 13:32 |
| Reopen_Time | 95.1 | 2244 | 2/12/2013 12:31 |
| Resolved_Time | 3.82 | 33627 | 4/11/2013 13:50 |
| Close_Time | 0.0 | 34528 | 4/11/2013 13:51 |
| Handle_Time_hrs | 0.0 | 30638 | 3,87,16,91,111 |
| Closure_Code | 0.99 | 14 | Other |
| No_of_Related_Interactions | 0.24 | 49 | 1 |
| Related_Interaction | 0.0 | 43060 | SD0000007 |
| No_of_Related_Incidents | 97.38 | 24 | 2 |
| No_of_Related_Changes | 98.8 | 4 | 1 |
| Related_Change | 98.8 | 232 | C00000056 |
