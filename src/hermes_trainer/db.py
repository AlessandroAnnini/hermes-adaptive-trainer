"""SQLite database layer for adaptive training state."""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import date, timedelta

from ._shared import Calibration, MorningHRV, UserEvent, Mesocycle, get_config

SCHEMA_VERSION = 1


# --- Connection ---


def get_connection(db_path: str | None = None) -> sqlite3.Connection:
    if db_path is None:
        db_path = get_config()["db_path"]
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


# --- Migrations ---


def init_db(db_path: str | None = None) -> None:
    """Initialize or migrate the database schema."""
    conn = get_connection(db_path)
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version INTEGER PRIMARY KEY,
                applied_at TIMESTAMP NOT NULL
            )
        """)
        current = conn.execute(
            "SELECT MAX(version) FROM schema_migrations"
        ).fetchone()[0] or 0

        for version, migrate_fn in _MIGRATIONS:
            if version > current:
                migrate_fn(conn)
                conn.execute(
                    "INSERT INTO schema_migrations (version, applied_at) "
                    "VALUES (?, datetime('now'))",
                    (version,),
                )
        conn.commit()
    finally:
        conn.close()


def _migration_001(conn: sqlite3.Connection):
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS calibration (
            id                    INTEGER PRIMARY KEY AUTOINCREMENT,
            calibrated_at         DATE NOT NULL,
            next_due_at           DATE NOT NULL,
            rmssd_baseline_mean   REAL NOT NULL,
            rmssd_baseline_sd     REAL NOT NULL,
            rhr_baseline          INTEGER NOT NULL,
            hr_max                INTEGER NOT NULL,
            hr_aet                INTEGER NOT NULL,
            zones_json            TEXT NOT NULL,
            source_notes          TEXT,
            superseded_at         TIMESTAMP DEFAULT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_calibration_active
            ON calibration(superseded_at, calibrated_at);

        CREATE TABLE IF NOT EXISTS morning_hrv (
            date         DATE PRIMARY KEY,
            rmssd        REAL NOT NULL,
            source       TEXT NOT NULL
                CHECK(source IN ('h10','verity_sense','garmin_overnight','manual')),
            quality      TEXT CHECK(quality IN ('good','fair','poor')),
            recorded_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS mesocycle (
            id                INTEGER PRIMARY KEY AUTOINCREMENT,
            started_at        DATE NOT NULL,
            current_week      INTEGER NOT NULL CHECK(current_week BETWEEN 1 AND 4),
            week_type         TEXT NOT NULL
                CHECK(week_type IN ('build','push','deload')),
            closed_at         TIMESTAMP DEFAULT NULL
        );

        CREATE TABLE IF NOT EXISTS weekly_plans (
            week_start        DATE PRIMARY KEY,
            sessions_json     TEXT NOT NULL,
            mesocycle_id      INTEGER REFERENCES mesocycle(id),
            generated_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS daily_decisions (
            date                  DATE PRIMARY KEY,
            planned_session       TEXT,
            prescribed_session    TEXT NOT NULL,
            readiness_score       REAL NOT NULL,
            components_json       TEXT NOT NULL,
            rule_triggered        TEXT NOT NULL,
            warnings_json         TEXT,
            executed              BOOLEAN DEFAULT NULL,
            next_morning_delta    REAL DEFAULT NULL,
            notes                 TEXT,
            decided_at            TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS user_events (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            date          DATE NOT NULL,
            event_type    TEXT NOT NULL
                CHECK(event_type IN (
                    'alcohol','illness','travel','subjective',
                    'missed_measurement','injury','other')),
            value         TEXT,
            parsed_json   TEXT,
            effective_until DATE,
            created_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS idx_events_date
            ON user_events(date, event_type);

        CREATE TABLE IF NOT EXISTS drift_state (
            id                INTEGER PRIMARY KEY AUTOINCREMENT,
            checked_at        TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            signal_name       TEXT NOT NULL,
            window_days       INTEGER NOT NULL,
            value             REAL NOT NULL,
            threshold         REAL NOT NULL,
            breached          BOOLEAN NOT NULL,
            action_suggested  TEXT
        );

        CREATE TABLE IF NOT EXISTS activity_log (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            date          DATE NOT NULL,
            activity_type TEXT,
            duration_sec  INTEGER,
            avg_hr        INTEGER,
            max_hr        INTEGER,
            distance_m    REAL,
            raw_json      TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_activity_date ON activity_log(date);
    """)


_MIGRATIONS = [
    (1, _migration_001),
]


# --- Calibration ---


def get_active_calibration(db_path: str | None = None) -> Calibration | None:
    conn = get_connection(db_path)
    try:
        row = conn.execute("""
            SELECT * FROM calibration
            WHERE superseded_at IS NULL
            ORDER BY calibrated_at DESC LIMIT 1
        """).fetchone()
        if not row:
            return None
        return Calibration(
            id=row["id"],
            calibrated_at=date.fromisoformat(row["calibrated_at"]),
            next_due_at=date.fromisoformat(row["next_due_at"]),
            rmssd_baseline_mean=row["rmssd_baseline_mean"],
            rmssd_baseline_sd=row["rmssd_baseline_sd"],
            rhr_baseline=row["rhr_baseline"],
            hr_max=row["hr_max"],
            hr_aet=row["hr_aet"],
            zones=json.loads(row["zones_json"]),
        )
    finally:
        conn.close()


def save_calibration(cal: dict, db_path: str | None = None) -> int:
    conn = get_connection(db_path)
    try:
        cursor = conn.execute(
            "INSERT INTO calibration "
            "(calibrated_at, next_due_at, rmssd_baseline_mean, rmssd_baseline_sd, "
            " rhr_baseline, hr_max, hr_aet, zones_json, source_notes) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                cal["calibrated_at"], cal["next_due_at"],
                cal["rmssd_baseline_mean"], cal["rmssd_baseline_sd"],
                cal["rhr_baseline"], cal["hr_max"], cal["hr_aet"],
                json.dumps(cal["zones"]), cal.get("source_notes"),
            ),
        )
        conn.commit()
        return cursor.lastrowid
    finally:
        conn.close()


def supersede_calibration(cal_id: int, db_path: str | None = None) -> None:
    conn = get_connection(db_path)
    try:
        conn.execute(
            "UPDATE calibration SET superseded_at = datetime('now') WHERE id = ?",
            (cal_id,),
        )
        conn.commit()
    finally:
        conn.close()


# --- Morning HRV ---


def save_morning_hrv(
    hrv_date: str, rmssd: float, source: str,
    quality: str | None = None, db_path: str | None = None,
) -> None:
    conn = get_connection(db_path)
    try:
        conn.execute(
            "INSERT OR REPLACE INTO morning_hrv "
            "(date, rmssd, source, quality, recorded_at) "
            "VALUES (?, ?, ?, ?, datetime('now'))",
            (hrv_date, rmssd, source, quality),
        )
        conn.commit()
    finally:
        conn.close()


def get_recent_morning_hrvs(
    target_date: date, days: int = 7, db_path: str | None = None,
) -> list[MorningHRV]:
    start = (target_date - timedelta(days=days)).isoformat()
    end = target_date.isoformat()
    conn = get_connection(db_path)
    try:
        rows = conn.execute(
            "SELECT * FROM morning_hrv "
            "WHERE date > ? AND date <= ? ORDER BY date DESC",
            (start, end),
        ).fetchall()
        return [
            MorningHRV(
                date=date.fromisoformat(r["date"]),
                rmssd=r["rmssd"],
                source=r["source"],
                quality=r["quality"],
            )
            for r in rows
        ]
    finally:
        conn.close()


# --- Daily decisions ---


def save_daily_decision(decision: dict, db_path: str | None = None) -> None:
    conn = get_connection(db_path)
    try:
        conn.execute(
            "INSERT OR REPLACE INTO daily_decisions "
            "(date, planned_session, prescribed_session, readiness_score, "
            " components_json, rule_triggered, warnings_json, notes, decided_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))",
            (
                decision["date"], decision.get("planned_session"),
                decision["prescribed_session"], decision["readiness_score"],
                json.dumps(decision["components"]), decision["rule_triggered"],
                json.dumps(decision.get("warnings", [])), decision.get("notes"),
            ),
        )
        conn.commit()
    finally:
        conn.close()


def get_daily_decision(target_date: date, db_path: str | None = None) -> dict | None:
    conn = get_connection(db_path)
    try:
        row = conn.execute(
            "SELECT * FROM daily_decisions WHERE date = ?",
            (target_date.isoformat(),),
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


# --- User events ---


def save_user_event(event: dict, db_path: str | None = None) -> int:
    conn = get_connection(db_path)
    try:
        cursor = conn.execute(
            "INSERT INTO user_events "
            "(date, event_type, value, parsed_json, effective_until, created_at) "
            "VALUES (?, ?, ?, ?, ?, datetime('now'))",
            (
                event["date"], event["event_type"], event.get("value"),
                json.dumps(event["parsed_json"]) if event.get("parsed_json") else None,
                event.get("effective_until"),
            ),
        )
        conn.commit()
        return cursor.lastrowid
    finally:
        conn.close()


def get_recent_events(
    target_date: date, days: int = 7, db_path: str | None = None,
) -> list[UserEvent]:
    start = (target_date - timedelta(days=days)).isoformat()
    end = target_date.isoformat()
    conn = get_connection(db_path)
    try:
        rows = conn.execute(
            "SELECT * FROM user_events "
            "WHERE date > ? AND date <= ? "
            "ORDER BY date DESC, created_at DESC",
            (start, end),
        ).fetchall()
        return [
            UserEvent(
                id=r["id"],
                date=date.fromisoformat(r["date"]),
                event_type=r["event_type"],
                value=r["value"],
                parsed_json=json.loads(r["parsed_json"]) if r["parsed_json"] else None,
                effective_until=(
                    date.fromisoformat(r["effective_until"])
                    if r["effective_until"] else None
                ),
            )
            for r in rows
        ]
    finally:
        conn.close()


# --- Mesocycle ---


def save_mesocycle(mesocycle: dict, db_path: str | None = None) -> int:
    conn = get_connection(db_path)
    try:
        cursor = conn.execute(
            "INSERT INTO mesocycle (started_at, current_week, week_type) "
            "VALUES (?, ?, ?)",
            (mesocycle["started_at"], mesocycle["current_week"], mesocycle["week_type"]),
        )
        conn.commit()
        return cursor.lastrowid
    finally:
        conn.close()


def update_mesocycle_week(
    meso_id: int, week: int, week_type: str, db_path: str | None = None,
) -> None:
    conn = get_connection(db_path)
    try:
        conn.execute(
            "UPDATE mesocycle SET current_week = ?, week_type = ? WHERE id = ?",
            (week, week_type, meso_id),
        )
        conn.commit()
    finally:
        conn.close()


def close_mesocycle(meso_id: int, db_path: str | None = None) -> None:
    conn = get_connection(db_path)
    try:
        conn.execute(
            "UPDATE mesocycle SET closed_at = datetime('now') WHERE id = ?",
            (meso_id,),
        )
        conn.commit()
    finally:
        conn.close()


def get_active_mesocycle(db_path: str | None = None) -> Mesocycle | None:
    conn = get_connection(db_path)
    try:
        row = conn.execute(
            "SELECT * FROM mesocycle "
            "WHERE closed_at IS NULL ORDER BY started_at DESC LIMIT 1"
        ).fetchone()
        if not row:
            return None
        return Mesocycle(
            id=row["id"],
            started_at=date.fromisoformat(row["started_at"]),
            current_week=row["current_week"],
            week_type=row["week_type"],
        )
    finally:
        conn.close()


# --- Weekly plans ---


def save_weekly_plan(
    week_start: str, sessions: dict,
    mesocycle_id: int | None = None, db_path: str | None = None,
) -> None:
    conn = get_connection(db_path)
    try:
        conn.execute(
            "INSERT OR REPLACE INTO weekly_plans "
            "(week_start, sessions_json, mesocycle_id, generated_at) "
            "VALUES (?, ?, ?, datetime('now'))",
            (week_start, json.dumps(sessions), mesocycle_id),
        )
        conn.commit()
    finally:
        conn.close()


def get_weekly_plan(week_start: date, db_path: str | None = None) -> dict | None:
    conn = get_connection(db_path)
    try:
        row = conn.execute(
            "SELECT * FROM weekly_plans WHERE week_start = ?",
            (week_start.isoformat(),),
        ).fetchone()
        if not row:
            return None
        return {
            "week_start": row["week_start"],
            "sessions": json.loads(row["sessions_json"]),
            "mesocycle_id": row["mesocycle_id"],
        }
    finally:
        conn.close()


# --- Drift state ---


def save_drift_signal(signal: dict, db_path: str | None = None) -> None:
    conn = get_connection(db_path)
    try:
        conn.execute(
            "INSERT INTO drift_state "
            "(signal_name, window_days, value, threshold, breached, action_suggested) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                signal["signal_name"], signal["window_days"],
                signal["value"], signal["threshold"],
                signal["breached"], signal.get("action_suggested"),
            ),
        )
        conn.commit()
    finally:
        conn.close()


# --- Activity log ---


def replace_activities_for_date(
    date_str: str, activities: list[dict], db_path: str | None = None,
) -> None:
    """Store a day's activities idempotently (delete-then-insert by date).

    Safe to call on every morning run: re-running for the same date replaces
    that date's rows rather than duplicating them.
    """
    conn = get_connection(db_path)
    try:
        conn.execute("DELETE FROM activity_log WHERE date = ?", (date_str,))
        for a in activities:
            conn.execute(
                "INSERT INTO activity_log "
                "(date, activity_type, duration_sec, avg_hr, max_hr, distance_m, raw_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    date_str, a.get("activity_type"), a.get("duration_sec"),
                    a.get("avg_hr"), a.get("max_hr"), a.get("distance_m"),
                    json.dumps(a.get("raw")) if a.get("raw") else None,
                ),
            )
        conn.commit()
    finally:
        conn.close()


def get_recent_activities(
    target_date: date, days: int = 14, db_path: str | None = None,
) -> list[dict]:
    start = (target_date - timedelta(days=days)).isoformat()
    end = target_date.isoformat()
    conn = get_connection(db_path)
    try:
        rows = conn.execute(
            "SELECT * FROM activity_log "
            "WHERE date > ? AND date <= ? ORDER BY date DESC",
            (start, end),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()
