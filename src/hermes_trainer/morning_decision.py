"""Morning decision orchestrator.

Loads all inputs, calls the engine, persists the result.
Can be used from CLI, cron script, or Hermes skill.
"""

from __future__ import annotations

from datetime import date, timedelta

from . import db, engine, garmin_adapter
from ._shared import (
    EngineInput, get_config, get_now_local, get_today_local, parse_bedtime,
)


def decide(target_date: date | None = None) -> dict:
    """Run the full morning decision pipeline. Returns engine output dict."""
    config = get_config()
    tz = config["timezone"]

    if target_date is None:
        target_date = get_today_local(tz)

    db.init_db()

    # 1. Load calibration
    cal = db.get_active_calibration()
    if cal is None:
        return {
            "error": "no_calibration",
            "message": "No calibration data found. Say 'calibrate' to start.",
        }

    # 2. Fetch Garmin data
    garmin_today = garmin_adapter.fetch_garmin_day(target_date, auto_sync=True)
    garmin_data_status = "fresh"
    if garmin_today is None:
        garmin_today = garmin_adapter.fetch_garmin_day(
            target_date - timedelta(days=1), auto_sync=False,
        )
        if garmin_today is None:
            from ._shared import GarminDaily
            garmin_today = GarminDaily(date=target_date)
            garmin_data_status = "missing"
        else:
            garmin_data_status = "stale"

    # Persist activities for drift detection (idempotent per date)
    if garmin_data_status != "missing":
        db.replace_activities_for_date(
            garmin_today.date.isoformat(),
            garmin_adapter.normalize_activities(garmin_today),
        )

    # 3. Load morning HRV
    morning_hrvs = db.get_recent_morning_hrvs(target_date, days=7)
    today_hrv = next(
        (h for h in morning_hrvs if h.date == target_date), None,
    )

    # 4. Load recent events
    recent_events = db.get_recent_events(target_date, days=7)

    # 5. Load weekly plan for today
    week_start = target_date - timedelta(days=target_date.weekday())
    plan = db.get_weekly_plan(week_start)
    day_names = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
    weekly_plan_today = None
    if plan:
        weekly_plan_today = plan["sessions"].get(day_names[target_date.weekday()])

    # 6. Load mesocycle
    mesocycle = db.get_active_mesocycle()

    # 7. Recent garmin days for RHR checks
    recent_garmin = garmin_adapter.fetch_recent_garmin_days(target_date, days=3)

    # 8. Build engine input
    inp = EngineInput(
        today=target_date,
        calibration=cal,
        weekly_plan_today=weekly_plan_today,
        garmin_today=garmin_today,
        morning_hrv=today_hrv,
        recent_events=recent_events,
        aggressiveness=config["aggressiveness"],
        now_local=get_now_local(tz),
        bedtime_local=parse_bedtime(config["bedtime"]),
        mesocycle=mesocycle,
        recent_morning_hrvs=morning_hrvs,
        recent_garmin_days=recent_garmin,
        garmin_data_status=garmin_data_status,
    )

    # 9. Run engine
    result = engine.decide(inp)

    # 10. Persist decision
    db.save_daily_decision({
        "date": result["date"],
        "planned_session": weekly_plan_today,
        "prescribed_session": result["prescription"]["session_id"],
        "readiness_score": result["readiness"]["score"],
        "components": result["readiness"]["components"],
        "rule_triggered": result["rule_triggered"],
        "warnings": result.get("warnings", []),
        "notes": result.get("deviations_from_plan"),
    })

    return result
