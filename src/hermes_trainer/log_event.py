"""Log user-reported events: alcohol, illness, travel, subjective state."""

from __future__ import annotations

import re
from datetime import date, timedelta

from . import db
from ._shared import get_today_local, get_config

SUBJECTIVE_MAP = [
    (re.compile(r"\b(great|amazing|strong|energized)\b", re.I), 95, "feeling great"),
    (re.compile(r"\b(fine|normal|ok|okay|good)\b", re.I), 75, "feeling normal"),
    (re.compile(r"\b(tired|sluggish|meh)\b", re.I), 55, "tired but okay"),
    (re.compile(r"\b(drained|exhausted|sick|stressed|burnt)\b", re.I), 30, "drained"),
    (re.compile(r"\b(hangover|terrible|awful|wrecked)\b", re.I), 15, "very poor"),
]


def parse_subjective(text: str) -> dict:
    """Match subjective text to a score using SUBJECTIVE_MAP."""
    for pattern, score, label in SUBJECTIVE_MAP:
        if pattern.search(text):
            return {"subjective_score": score, "label": label}
    return {"subjective_score": 55, "label": "unrecognized (default: tired)"}


def log_event(
    event_type: str,
    value: str | None = None,
    event_date: date | None = None,
    effective_days: int | None = None,
) -> dict:
    """Log a user event and return the saved record."""
    config = get_config()
    db.init_db()

    if event_date is None:
        event_date = get_today_local(config["timezone"])

    parsed = None
    effective_until = None

    if event_type == "subjective" and value:
        parsed = parse_subjective(value)

    if event_type == "illness":
        effective_until = (
            event_date + timedelta(days=effective_days)
            if effective_days
            else None
        )

    event = {
        "date": event_date.isoformat(),
        "event_type": event_type,
        "value": value,
        "parsed_json": parsed,
        "effective_until": effective_until.isoformat() if effective_until else None,
    }

    event_id = db.save_user_event(event)

    return {
        "id": event_id,
        "date": event_date.isoformat(),
        "event_type": event_type,
        "value": value,
        "parsed": parsed,
        "effective_until": effective_until.isoformat() if effective_until else None,
    }


def main(args: list[str] | None = None):
    import argparse

    parser = argparse.ArgumentParser(description="Log a user event")
    parser.add_argument("--type", required=True, dest="event_type",
                        choices=["alcohol", "illness", "travel", "subjective",
                                 "missed_measurement", "injury", "other"])
    parser.add_argument("--value", default=None)
    parser.add_argument("--date", default=None, help="YYYY-MM-DD")
    parser.add_argument("--effective-days", type=int, default=None,
                        help="Days until event expires (illness)")

    parsed = parser.parse_args(args)

    event_date = date.fromisoformat(parsed.date) if parsed.date else None

    result = log_event(
        event_type=parsed.event_type,
        value=parsed.value,
        event_date=event_date,
        effective_days=parsed.effective_days,
    )

    import json
    print(json.dumps(result, indent=2))
    return result
