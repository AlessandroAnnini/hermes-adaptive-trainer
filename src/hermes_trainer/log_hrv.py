"""Log a morning HRV reading from Polar H10/Verity Sense."""

from __future__ import annotations

from datetime import date

from . import db
from ._shared import get_today_local, get_config


def log_hrv(
    rmssd: float,
    source: str = "verity_sense",
    quality: str | None = None,
    hrv_date: date | None = None,
) -> dict:
    """Log a morning rMSSD reading."""
    config = get_config()
    db.init_db()

    if hrv_date is None:
        hrv_date = get_today_local(config["timezone"])

    db.save_morning_hrv(
        hrv_date=hrv_date.isoformat(),
        rmssd=rmssd,
        source=source,
        quality=quality,
    )

    return {
        "date": hrv_date.isoformat(),
        "rmssd": rmssd,
        "source": source,
        "quality": quality,
    }


def main(args: list[str] | None = None):
    import argparse

    parser = argparse.ArgumentParser(description="Log morning HRV reading")
    parser.add_argument("rmssd", type=float, help="rMSSD value in ms")
    parser.add_argument("--source", default="verity_sense",
                        choices=["h10", "verity_sense", "garmin_overnight", "manual"])
    parser.add_argument("--quality", default=None,
                        choices=["good", "fair", "poor"])
    parser.add_argument("--date", default=None, help="YYYY-MM-DD")

    parsed = parser.parse_args(args)

    hrv_date = date.fromisoformat(parsed.date) if parsed.date else None

    result = log_hrv(
        rmssd=parsed.rmssd,
        source=parsed.source,
        quality=parsed.quality,
        hrv_date=hrv_date,
    )

    import json
    print(json.dumps(result, indent=2))
    return result
