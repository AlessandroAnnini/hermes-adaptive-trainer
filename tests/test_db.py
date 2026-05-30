"""Tests for the database layer: schema, migrations, idempotent writes."""

import pytest
from datetime import date

from hermes_trainer import db


@pytest.fixture
def tmp_db(tmp_path):
    path = str(tmp_path / "test.sqlite")
    db.init_db(path)
    return path


def test_schema_creates_all_tables(tmp_db):
    conn = db.get_connection(tmp_db)
    tables = {
        r[0]
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    conn.close()
    expected = {
        "schema_migrations", "calibration", "morning_hrv", "mesocycle",
        "weekly_plans", "daily_decisions", "user_events", "drift_state",
        "activity_log",
    }
    assert expected.issubset(tables)


def test_init_is_idempotent(tmp_db):
    db.init_db(tmp_db)  # second call
    conn = db.get_connection(tmp_db)
    version = conn.execute(
        "SELECT MAX(version) FROM schema_migrations"
    ).fetchone()[0]
    conn.close()
    assert version == db.SCHEMA_VERSION


def test_migration_versions_are_sequential(tmp_db):
    conn = db.get_connection(tmp_db)
    versions = [
        r[0]
        for r in conn.execute(
            "SELECT version FROM schema_migrations ORDER BY version"
        ).fetchall()
    ]
    conn.close()
    assert versions == sorted(versions)
    assert len(versions) == len(set(versions))


def test_calibration_round_trip(tmp_db):
    cal_data = {
        "calibrated_at": "2026-05-01",
        "next_due_at": "2026-06-05",
        "rmssd_baseline_mean": 52.0,
        "rmssd_baseline_sd": 8.0,
        "rhr_baseline": 56,
        "hr_max": 186,
        "hr_aet": 148,
        "zones": {
            "Z1_max": 125, "Z2_min": 126, "Z2_max": 148,
            "Z4_min": 167, "Z4_max": 176, "Z5_min": 177,
        },
    }
    cal_id = db.save_calibration(cal_data, tmp_db)
    assert cal_id > 0

    cal = db.get_active_calibration(tmp_db)
    assert cal is not None
    assert cal.hr_max == 186
    assert cal.zones["Z2_max"] == 148
    assert cal.calibrated_at == date(2026, 5, 1)


def test_superseded_calibration_not_returned(tmp_db):
    cal_data = {
        "calibrated_at": "2026-04-01", "next_due_at": "2026-05-06",
        "rmssd_baseline_mean": 50.0, "rmssd_baseline_sd": 7.0,
        "rhr_baseline": 58, "hr_max": 184, "hr_aet": 145,
        "zones": {"Z1_max": 123},
    }
    old_id = db.save_calibration(cal_data, tmp_db)
    db.supersede_calibration(old_id, tmp_db)

    cal_data["calibrated_at"] = "2026-05-10"
    cal_data["hr_max"] = 188
    db.save_calibration(cal_data, tmp_db)

    active = db.get_active_calibration(tmp_db)
    assert active is not None
    assert active.hr_max == 188


def test_daily_decision_insert_or_replace(tmp_db):
    decision = {
        "date": "2026-05-24",
        "prescribed_session": "Z2_treadmill_30",
        "readiness_score": 72.0,
        "components": {"hrv": {"points": 100}},
        "rule_triggered": "normal_execute",
    }
    db.save_daily_decision(decision, tmp_db)
    decision["readiness_score"] = 75.0
    db.save_daily_decision(decision, tmp_db)

    result = db.get_daily_decision(date(2026, 5, 24), tmp_db)
    assert result is not None
    assert result["readiness_score"] == 75.0


def test_morning_hrv_round_trip(tmp_db):
    db.save_morning_hrv("2026-05-24", 48.5, "h10", "good", tmp_db)
    hrvs = db.get_recent_morning_hrvs(date(2026, 5, 24), 7, tmp_db)
    assert len(hrvs) == 1
    assert hrvs[0].rmssd == 48.5
    assert hrvs[0].source == "h10"


def test_morning_hrv_replaces_same_date(tmp_db):
    db.save_morning_hrv("2026-05-24", 48.5, "h10", "good", tmp_db)
    db.save_morning_hrv("2026-05-24", 51.0, "h10", "good", tmp_db)
    hrvs = db.get_recent_morning_hrvs(date(2026, 5, 24), 7, tmp_db)
    assert len(hrvs) == 1
    assert hrvs[0].rmssd == 51.0


def test_user_event_round_trip(tmp_db):
    event = {
        "date": "2026-05-24",
        "event_type": "alcohol",
        "value": "wine, 2 glasses",
        "parsed_json": None,
    }
    eid = db.save_user_event(event, tmp_db)
    assert eid > 0

    events = db.get_recent_events(date(2026, 5, 24), 7, tmp_db)
    assert len(events) == 1
    assert events[0].event_type == "alcohol"
    assert events[0].value == "wine, 2 glasses"


def test_mesocycle_round_trip(tmp_db):
    meso_id = db.save_mesocycle(
        {"started_at": "2026-05-19", "current_week": 1, "week_type": "build"},
        tmp_db,
    )
    assert meso_id > 0

    meso = db.get_active_mesocycle(tmp_db)
    assert meso is not None
    assert meso.current_week == 1
    assert meso.week_type == "build"


def test_closed_mesocycle_not_returned(tmp_db):
    meso_id = db.save_mesocycle(
        {"started_at": "2026-04-21", "current_week": 4, "week_type": "deload"},
        tmp_db,
    )
    db.close_mesocycle(meso_id, tmp_db)
    assert db.get_active_mesocycle(tmp_db) is None


def test_weekly_plan_round_trip(tmp_db):
    sessions = {"mon": "Strength_A_upper", "tue": "Z2_treadmill_30"}
    db.save_weekly_plan("2026-05-19", sessions, db_path=tmp_db)
    plan = db.get_weekly_plan(date(2026, 5, 19), tmp_db)
    assert plan is not None
    assert plan["sessions"]["mon"] == "Strength_A_upper"


def test_replace_activities_idempotent(tmp_db):
    acts = [
        {"activity_type": "treadmill_running", "duration_sec": 1800,
         "avg_hr": 140, "max_hr": 150, "distance_m": 5000.0, "raw": {"x": 1}},
        {"activity_type": "strength_training", "duration_sec": 1500,
         "avg_hr": 120, "max_hr": 145, "distance_m": None, "raw": None},
    ]
    db.replace_activities_for_date("2026-05-29", acts, tmp_db)
    db.replace_activities_for_date("2026-05-29", acts, tmp_db)  # rerun same day

    rows = db.get_recent_activities(date(2026, 5, 30), 7, tmp_db)
    assert len(rows) == 2  # not duplicated to 4
    assert {r["activity_type"] for r in rows} == {
        "treadmill_running", "strength_training",
    }
    tr = next(r for r in rows if r["activity_type"] == "treadmill_running")
    assert tr["avg_hr"] == 140
    assert tr["distance_m"] == 5000.0


def test_replace_activities_empty_clears_day(tmp_db):
    acts = [{"activity_type": "running", "duration_sec": 600,
             "avg_hr": 130, "max_hr": 140, "distance_m": 2000.0, "raw": None}]
    db.replace_activities_for_date("2026-05-29", acts, tmp_db)
    db.replace_activities_for_date("2026-05-29", [], tmp_db)  # later: no activities
    rows = db.get_recent_activities(date(2026, 5, 30), 7, tmp_db)
    assert rows == []
