"""On-demand status query: snapshot of current state."""

from __future__ import annotations

from datetime import date

from . import db
from ._shared import VERSION, get_config, get_today_local


def get_status(target_date: date | None = None) -> dict:
    config = get_config()
    db.init_db()

    if target_date is None:
        target_date = get_today_local(config["timezone"])

    cal = db.get_active_calibration()
    meso = db.get_active_mesocycle()
    today_decision = db.get_daily_decision(target_date)
    recent_hrvs = db.get_recent_morning_hrvs(target_date, days=7)
    recent_events = db.get_recent_events(target_date, days=7)

    return {
        "date": target_date.isoformat(),
        "engine_version": VERSION,
        "calibration": {
            "active": cal is not None,
            "calibrated_at": cal.calibrated_at.isoformat() if cal else None,
            "next_due_at": cal.next_due_at.isoformat() if cal else None,
            "hr_max": cal.hr_max if cal else None,
            "hr_aet": cal.hr_aet if cal else None,
        },
        "mesocycle": {
            "active": meso is not None,
            "week": meso.current_week if meso else None,
            "type": meso.week_type if meso else None,
        },
        "today_decision": {
            "prescribed": today_decision["prescribed_session"] if today_decision else None,
            "readiness": today_decision["readiness_score"] if today_decision else None,
            "rule": today_decision["rule_triggered"] if today_decision else None,
        },
        "recent_hrv_count": len(recent_hrvs),
        "recent_event_count": len(recent_events),
        "config": {
            "aggressiveness": config["aggressiveness"],
            "timezone": config["timezone"],
            "bedtime": config["bedtime"],
        },
    }
