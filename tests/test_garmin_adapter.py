"""Tests for the garmin-sync adapter mapping (pure functions only)."""

from datetime import date

from hermes_trainer import garmin_adapter
from hermes_trainer._shared import GarminDaily


def test_normalize_activities_maps_garmin_sync_fields():
    day = GarminDaily(
        date=date(2026, 5, 29),
        activities=[
            {
                "type": "treadmill_running",
                "duration_seconds": 1800.0,
                "distance_meters": 5000.0,
                "avg_hr": 142,
                "max_hr": 168,
                "name": "Morning Run",
            },
            {
                "type": "strength_training",
                "duration_seconds": 1500.5,
                "distance_meters": None,
                "avg_hr": 118,
                "max_hr": 150,
            },
        ],
    )

    result = garmin_adapter.normalize_activities(day)

    assert len(result) == 2
    run = result[0]
    assert run["activity_type"] == "treadmill_running"
    assert run["duration_sec"] == 1800  # float coerced to int
    assert run["distance_m"] == 5000.0
    assert run["avg_hr"] == 142
    assert run["raw"]["name"] == "Morning Run"  # full entry preserved


def test_normalize_activities_handles_missing_duration():
    day = GarminDaily(
        date=date(2026, 5, 29),
        activities=[{"type": "walking", "avg_hr": 95}],
    )
    result = garmin_adapter.normalize_activities(day)
    assert result[0]["duration_sec"] is None
    assert result[0]["distance_m"] is None


def test_normalize_activities_empty():
    day = GarminDaily(date=date(2026, 5, 29))
    assert garmin_adapter.normalize_activities(day) == []
