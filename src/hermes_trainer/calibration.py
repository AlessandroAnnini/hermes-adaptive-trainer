"""Multi-day calibration workflow (NOTEBOOK S5).

Stages:
  --start           Initialize 7-day baseline window
  --record-hr-max   Record max HR test result
  --record-hr-aet   Record aerobic threshold HR from DFA-a1 session
  --finalize        Compute zones, write calibration row, start mesocycle
  --status          Check calibration progress
"""

from __future__ import annotations

import json
import math
import sys
from datetime import date, timedelta

from . import db
from ._shared import get_config, get_today_local


def start_calibration(target_date: date | None = None) -> dict:
    """Initialize a 7-day HRV baseline collection window."""
    config = get_config()
    db.init_db()

    baseline_days = config["calibration_baseline_days"]
    min_good = config["calibration_min_good_readings"]

    if target_date is None:
        target_date = get_today_local(config["timezone"])

    window_end = target_date + timedelta(days=baseline_days - 1)

    return {
        "status": "started",
        "message": (
            f"Calibration started. Collect morning HRV readings for "
            f"{baseline_days} days ({target_date.isoformat()} to "
            f"{window_end.isoformat()}). Use Polar H10 + HRV4Training, "
            f"first thing on waking, seated upright."
        ),
        "baseline_start": target_date.isoformat(),
        "baseline_end": window_end.isoformat(),
        "min_good_readings": min_good,
    }


def check_baseline_status(target_date: date | None = None) -> dict:
    """Check how many HRV readings have been collected."""
    config = get_config()
    db.init_db()

    baseline_days = config["calibration_baseline_days"]
    min_good = config["calibration_min_good_readings"]

    if target_date is None:
        target_date = get_today_local(config["timezone"])

    readings = db.get_recent_morning_hrvs(target_date, days=baseline_days + 3)
    good_readings = [r for r in readings if r.quality in ("good", None)]

    return {
        "total_readings": len(readings),
        "good_readings": len(good_readings),
        "min_required": min_good,
        "ready_for_next": len(good_readings) >= min_good,
        "readings": [
            {"date": r.date.isoformat(), "rmssd": r.rmssd,
             "source": r.source, "quality": r.quality}
            for r in readings
        ],
    }


def record_hr_max(hr_max_value: int, age: int | None = None) -> dict:
    """Record max HR test result. Uses age formula as floor if provided."""
    formula_hr = None
    if age is not None:
        formula_hr = round(208 - 0.7 * age)
        hr_max_value = max(hr_max_value, formula_hr)

    return {
        "status": "hr_max_recorded",
        "hr_max": hr_max_value,
        "formula_floor": formula_hr,
        "message": (
            f"HR max recorded: {hr_max_value}."
            + (f" (age formula floor: {formula_hr})" if formula_hr else "")
            + " Next: DFA-a1 treadmill session for aerobic threshold."
        ),
    }


def record_hr_aet(hr_aet_value: int, hr_max: int) -> dict:
    """Record aerobic threshold HR from DFA-a1 session."""
    pct = (hr_aet_value / hr_max) * 100 if hr_max else 0

    sanity_ok = 70 <= pct <= 82
    warning = None
    if not sanity_ok:
        warning = (
            f"HR_AeT is {pct:.0f}% of HR_max "
            f"(expected 70-82%). Consider re-testing."
        )

    return {
        "status": "hr_aet_recorded",
        "hr_aet": hr_aet_value,
        "pct_of_hr_max": round(pct, 1),
        "sanity_ok": sanity_ok,
        "warning": warning,
        "message": (
            f"Aerobic threshold recorded: {hr_aet_value} bpm "
            f"({pct:.0f}% of HR max {hr_max})."
            + (" Ready to finalize." if sanity_ok else f" WARNING: {warning}")
        ),
    }


def compute_zones(hr_max: int, hr_aet: int) -> dict:
    """Derive HR zones from calibration data (S5.4)."""
    return {
        "Z1_max": round(hr_aet * 0.85),
        "Z2_min": round(hr_aet * 0.85) + 1,
        "Z2_max": hr_aet,
        "Z4_min": round(hr_max * 0.90),
        "Z4_max": round(hr_max * 0.95),
        "Z5_min": round(hr_max * 0.95) + 1,
    }


def finalize_calibration(
    hr_max: int, hr_aet: int,
    target_date: date | None = None,
) -> dict:
    """Compute zones, write calibration row, start mesocycle."""
    config = get_config()
    db.init_db()

    if target_date is None:
        target_date = get_today_local(config["timezone"])

    baseline_days = config["calibration_baseline_days"]
    min_good = config["calibration_min_good_readings"]
    recal_days = config["calibration_recalibration_interval_days"]

    # 1. Compute baseline from recent HRV readings
    readings = db.get_recent_morning_hrvs(target_date, days=baseline_days + 3)
    good_readings = [r for r in readings if r.quality in ("good", None)]

    if len(good_readings) < min_good:
        return {
            "error": "insufficient_readings",
            "message": (
                f"Need {min_good} good readings, "
                f"have {len(good_readings)}. Continue collecting."
            ),
        }

    rmssd_values = [r.rmssd for r in good_readings]
    rmssd_mean = sum(rmssd_values) / len(rmssd_values)
    rmssd_sd = math.sqrt(
        sum((v - rmssd_mean) ** 2 for v in rmssd_values) / len(rmssd_values)
    )

    # 2. Get RHR baseline from Garmin
    from . import garmin_adapter
    recent_garmin = garmin_adapter.fetch_recent_garmin_days(target_date, days=7)
    rhr_values = [g.resting_hr for g in recent_garmin if g.resting_hr is not None]
    rhr_baseline = round(sum(rhr_values) / len(rhr_values)) if rhr_values else 60

    # 3. Compute zones
    zones = compute_zones(hr_max, hr_aet)

    # 4. Supersede old calibration
    old_cal = db.get_active_calibration()
    if old_cal:
        db.supersede_calibration(old_cal.id)

    # 5. Save new calibration
    next_due = target_date + timedelta(days=recal_days)
    cal_id = db.save_calibration({
        "calibrated_at": target_date.isoformat(),
        "next_due_at": next_due.isoformat(),
        "rmssd_baseline_mean": round(rmssd_mean, 2),
        "rmssd_baseline_sd": round(rmssd_sd, 2),
        "rhr_baseline": rhr_baseline,
        "hr_max": hr_max,
        "hr_aet": hr_aet,
        "zones": zones,
        "source_notes": (
            f"Baseline from {len(good_readings)} readings, "
            f"RHR from {len(rhr_values)} days"
        ),
    })

    # 6. Start new mesocycle
    old_meso = db.get_active_mesocycle()
    if old_meso:
        db.close_mesocycle(old_meso.id)

    meso_id = db.save_mesocycle({
        "started_at": target_date.isoformat(),
        "current_week": 1,
        "week_type": "build",
    })

    return {
        "status": "finalized",
        "calibration_id": cal_id,
        "calibrated_at": target_date.isoformat(),
        "next_calibration": next_due.isoformat(),
        "rmssd_baseline_mean": round(rmssd_mean, 2),
        "rmssd_baseline_sd": round(rmssd_sd, 2),
        "rhr_baseline": rhr_baseline,
        "hr_max": hr_max,
        "hr_aet": hr_aet,
        "zones": zones,
        "mesocycle_id": meso_id,
        "message": (
            f"Calibration complete. Zones: Z2 {zones['Z2_min']}-{zones['Z2_max']}, "
            f"Z4 {zones['Z4_min']}-{zones['Z4_max']}, Z5 {zones['Z5_min']}+. "
            f"Mesocycle started (week 1/build). "
            f"Next calibration: {next_due.isoformat()}."
        ),
    }


def main(args: list[str] | None = None):
    import argparse

    parser = argparse.ArgumentParser(description="Calibration workflow")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--start", action="store_true")
    group.add_argument("--status", action="store_true")
    group.add_argument("--record-hr-max", type=int, metavar="HR")
    group.add_argument("--record-hr-aet", type=int, metavar="HR")
    group.add_argument("--finalize", action="store_true")
    parser.add_argument("--hr-max", type=int, help="HR max (for finalize)")
    parser.add_argument("--hr-aet", type=int, help="HR AeT (for finalize)")
    parser.add_argument("--age", type=int, help="Age (for HR max formula floor)")

    parsed = parser.parse_args(args)

    if parsed.start:
        result = start_calibration()
    elif parsed.status:
        result = check_baseline_status()
    elif parsed.record_hr_max is not None:
        result = record_hr_max(parsed.record_hr_max, parsed.age)
    elif parsed.record_hr_aet is not None:
        hr_max = parsed.hr_max
        if hr_max is None:
            print("Error: --hr-max required with --record-hr-aet")
            sys.exit(1)
        result = record_hr_aet(parsed.record_hr_aet, hr_max)
    elif parsed.finalize:
        if parsed.hr_max is None or parsed.hr_aet is None:
            print("Error: --hr-max and --hr-aet required with --finalize")
            sys.exit(1)
        result = finalize_calibration(parsed.hr_max, parsed.hr_aet)
    else:
        parser.print_help()
        sys.exit(1)

    print(json.dumps(result, indent=2))
    return result
