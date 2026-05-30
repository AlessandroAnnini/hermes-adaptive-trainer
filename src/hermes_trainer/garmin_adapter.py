"""Read-only adapter for garmin-sync's SQLite database.

Reads /projects/garmin-sync/data/garmin.db without modifying it.
Can trigger a sync via subprocess if today's data is missing.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import subprocess
from datetime import date, timedelta

from ._shared import GarminDaily, get_config

log = logging.getLogger(__name__)


def fetch_garmin_day(
    target_date: date, *, auto_sync: bool = True,
) -> GarminDaily | None:
    """Fetch a single day's Garmin data from garmin-sync's DB.

    If auto_sync is True and the row is missing, triggers a subprocess sync
    then retries once.
    """
    config = get_config()
    row = _read_from_garmin_db(target_date, config["garmin_sync_db_path"])

    if row is not None:
        return _parse_garmin_row(target_date, row)

    if auto_sync:
        _trigger_sync(target_date, config)
        row = _read_from_garmin_db(target_date, config["garmin_sync_db_path"])
        if row is not None:
            return _parse_garmin_row(target_date, row)

    return None


def fetch_recent_garmin_days(
    target_date: date, days: int = 7,
) -> list[GarminDaily]:
    config = get_config()
    db_path = config["garmin_sync_db_path"]
    results = []
    for i in range(days):
        d = target_date - timedelta(days=i)
        row = _read_from_garmin_db(d, db_path)
        if row is not None:
            results.append(_parse_garmin_row(d, row))
    return results


def _read_from_garmin_db(target_date: date, db_path: str) -> dict | None:
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT data_json FROM daily_data WHERE date = ?",
            (target_date.isoformat(),),
        ).fetchone()
        conn.close()
        if row:
            return json.loads(row["data_json"])
    except (sqlite3.OperationalError, FileNotFoundError) as e:
        log.warning("Cannot read garmin-sync DB: %s", e)
    return None


def _trigger_sync(target_date: date, config: dict):
    command = config["garmin_sync_command"]
    log.info("Triggering garmin-sync for %s", target_date)
    try:
        subprocess.run(
            [command, target_date.isoformat()],
            timeout=120, capture_output=True, text=True, check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired) as e:
        log.warning("garmin-sync subprocess failed: %s", e)


def _parse_garmin_row(target_date: date, data: dict) -> GarminDaily:
    """Map garmin-sync's JSON blob to our GarminDaily type (S6.2 mapping)."""
    return GarminDaily(
        date=target_date,
        resting_hr=data.get("resting_hr"),
        sleep_score=data.get("sleep_score"),
        sleep_seconds=data.get("sleep_seconds"),
        body_battery_highest=data.get("body_battery_highest"),
        body_battery_lowest=data.get("body_battery_lowest"),
        hrv_last_night=data.get("hrv_last_night"),
        hrv_last_5_nights=data.get("hrv_last_5_nights"),
        hrv_status=data.get("hrv_status"),
        training_readiness_score=data.get("training_readiness_score"),
        activities=data.get("activities", []),
        recovery_time_remaining_hours=_derive_recovery_hours(data),
    )


def normalize_activities(garmin_day: GarminDaily) -> list[dict]:
    """Map garmin-sync activity entries to activity_log fields.

    garmin-sync stores each activity with keys: type, duration_seconds,
    distance_meters, avg_hr, max_hr (see garmin-sync client.py). The full
    entry is preserved under "raw".
    """
    normalized = []
    for act in garmin_day.activities:
        dur = act.get("duration_seconds")
        normalized.append({
            "activity_type": act.get("type"),
            "duration_sec": int(dur) if dur is not None else None,
            "avg_hr": act.get("avg_hr"),
            "max_hr": act.get("max_hr"),
            "distance_m": act.get("distance_meters"),
            "raw": act,
        })
    return normalized


def _derive_recovery_hours(data: dict) -> float:
    """Derive recovery time from training readiness if available, else 0."""
    tr = data.get("training_readiness_score")
    if tr is None:
        return 0.0
    if tr >= 80:
        return 0.0
    if tr >= 60:
        return (80 - tr) * 0.5
    return (80 - tr) * 0.75
