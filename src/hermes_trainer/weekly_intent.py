"""Weekly plan generator with mesocycle progression (NOTEBOOK S9)."""

from __future__ import annotations

import json
from datetime import date, timedelta

from . import db
from ._shared import get_config, get_today_local

# Default template (build week) -- S9.1
BUILD_TEMPLATE = {
    "mon": "Strength_A_upper",
    "tue": "Z2_treadmill_30",
    "wed": "Rest",
    "thu": "HIIT_4x4_short",
    "fri": "Strength_B_lower",
    "sat": "SUP_long_Z2",
    "sun": "Rest",
}

# HIIT rotation sequence -- S9.3
HIIT_ROTATION = ["HIIT_4x4_short", "HIIT_40_20", "HIIT_tabata_2cycle"]

# Mesocycle week types -- S9.2
WEEK_TYPES = ["build", "build", "push", "deload"]


def generate_weekly_plan(
    week_start: date | None = None,
    regenerate: bool = False,
) -> dict:
    """Generate the weekly intent for the given week."""
    config = get_config()
    db.init_db()

    if week_start is None:
        today = get_today_local(config["timezone"])
        week_start = today - timedelta(days=today.weekday())

    # Check if plan already exists
    if not regenerate:
        existing = db.get_weekly_plan(week_start)
        if existing:
            return {
                "status": "existing",
                "week_start": existing["week_start"],
                "sessions": existing["sessions"],
                "mesocycle_id": existing["mesocycle_id"],
            }

    # Load mesocycle
    meso = db.get_active_mesocycle()
    meso_week = meso.current_week if meso else 1
    week_type = meso.week_type if meso else "build"

    # Pick HIIT variant based on rotation
    hiit_index = _compute_hiit_rotation_index(week_start)
    hiit_session = HIIT_ROTATION[hiit_index % len(HIIT_ROTATION)]

    # Push week (week 3): use harder HIIT variant
    if week_type == "push":
        push_variants = [h for h in HIIT_ROTATION if h != "HIIT_4x4_short"]
        hiit_session = push_variants[hiit_index % len(push_variants)]

    # Build the session map
    sessions = dict(BUILD_TEMPLATE)
    sessions["thu"] = hiit_session

    # Deload week modifications -- S6.9 / S9.2
    if week_type == "deload":
        sessions = _apply_deload_to_plan(sessions)

    # Build week 2: engine allowed to extend Z2 (noted in plan, applied at runtime)
    notes = None
    if week_type == "build" and meso_week == 2:
        notes = "Week 2 build: Z2 sessions may extend +5min if readiness >= 80 trending."

    # Save plan
    db.save_weekly_plan(
        week_start.isoformat(), sessions,
        mesocycle_id=meso.id if meso else None,
    )

    return {
        "status": "generated",
        "week_start": week_start.isoformat(),
        "sessions": sessions,
        "mesocycle": {
            "week": meso_week,
            "type": week_type,
        } if meso else None,
        "hiit_variant": hiit_session,
        "notes": notes,
    }


def advance_mesocycle() -> dict | None:
    """Advance the mesocycle to the next week. Called by Sunday cron."""
    config = get_config()
    db.init_db()
    meso = db.get_active_mesocycle()
    if meso is None:
        return None

    if meso.current_week >= 4:
        db.close_mesocycle(meso.id)
        new_id = db.save_mesocycle({
            "started_at": get_today_local(config["timezone"]).isoformat(),
            "current_week": 1,
            "week_type": "build",
        })
        return {"action": "new_mesocycle", "mesocycle_id": new_id, "week": 1, "type": "build"}

    next_week = meso.current_week + 1
    next_type = WEEK_TYPES[next_week - 1]
    db.update_mesocycle_week(meso.id, next_week, next_type)
    return {"action": "advanced", "week": next_week, "type": next_type}


def _compute_hiit_rotation_index(week_start: date) -> int:
    epoch = date(2026, 1, 5)  # a known Monday
    weeks_since = (week_start - epoch).days // 7
    return weeks_since


def _apply_deload_to_plan(sessions: dict) -> dict:
    deloaded = {}
    for day, session_id in sessions.items():
        if session_id.startswith("HIIT_"):
            deloaded[day] = "Z2_treadmill_20"
        elif session_id.startswith("Strength_"):
            deloaded[day] = session_id  # engine applies -30% at runtime
        elif session_id == "SUP_long_Z2":
            deloaded[day] = "Z2_treadmill_30"  # capped duration
        else:
            deloaded[day] = session_id
    return deloaded


def main(args: list[str] | None = None):
    import argparse

    parser = argparse.ArgumentParser(description="Weekly plan generator")
    parser.add_argument("--regenerate", action="store_true",
                        help="Regenerate even if plan exists")
    parser.add_argument("--advance", action="store_true",
                        help="Advance mesocycle to next week")
    parser.add_argument("--date", default=None,
                        help="Week start date (YYYY-MM-DD, must be Monday)")

    parsed = parser.parse_args(args)

    if parsed.advance:
        result = advance_mesocycle()
        if result is None:
            result = {"status": "no_active_mesocycle"}
    else:
        week_start = None
        if parsed.date:
            week_start = date.fromisoformat(parsed.date)
        result = generate_weekly_plan(
            week_start=week_start,
            regenerate=parsed.regenerate,
        )

    print(json.dumps(result, indent=2))
    return result
