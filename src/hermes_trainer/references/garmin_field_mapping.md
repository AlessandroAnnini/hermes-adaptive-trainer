# Garmin Field Mapping

How [garmin-sync](https://github.com/AlessandroAnnini/garmin-sync)'s JSON fields map to engine inputs (NOTEBOOK S6.2).

garmin-sync is a separate project with its own venv. It syncs via `garmin-sync <date>` CLI
and stores data in SQLite at `data/garmin.db`.

## garmin-sync DB schema

```sql
daily_data (date TEXT PK, data_json TEXT, synced_at TEXT)
```

## Field mapping

| Engine input | garmin-sync JSON field | Notes |
|---|---|---|
| `resting_hr` | `resting_hr` | Direct |
| `sleep_score` | `sleep_score` | Direct |
| `sleep_seconds` | `sleep_seconds` | Direct |
| `body_battery_highest` | `body_battery_highest` | Proxy for wake value |
| `body_battery_lowest` | `body_battery_lowest` | Used by drift detection |
| `hrv_last_night` | `hrv_last_night` | Fallback when no H10 reading |
| `hrv_last_5_nights` | `hrv_last_5_nights` | Fallback for 7-day average |
| `hrv_status` | `hrv_status` | BALANCED, LOW, UNBALANCED |
| `training_readiness_score` | `training_readiness_score` | Used to derive recovery hours |
| `activities` | `activities` | Array of activity objects |
| `recovery_time_remaining_hours` | Derived from `training_readiness_score` | See garmin_adapter.py |

## Ignored fields

| Field | Reason |
|---|---|
| `hrv_weekly_avg` | Mislabeled (actually avgSpO2Value in Garmin API) |

## Recovery hours derivation

```python
if training_readiness >= 80: recovery = 0
elif training_readiness >= 60: recovery = (80 - score) * 0.5
else: recovery = (80 - score) * 0.75
```
