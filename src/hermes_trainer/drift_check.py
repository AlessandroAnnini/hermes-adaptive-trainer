"""Drift detection: 3 signals for calibration re-assessment (NOTEBOOK S10)."""

from __future__ import annotations

import json
from datetime import date, timedelta

from . import db
from ._shared import get_config, get_today_local


def check_all_signals(target_date: date | None = None) -> list[dict]:
    """Run all drift checks and persist results."""
    config = get_config()
    db.init_db()

    if target_date is None:
        target_date = get_today_local(config["timezone"])

    cal = db.get_active_calibration()
    if cal is None:
        return [{"error": "no_calibration"}]

    signals = []
    signals.append(check_hrv_response_excess(target_date, cal))
    signals.append(check_z2_hr_drift(target_date, cal))
    signals.append(check_body_battery_recovery_slope(target_date))

    for s in signals:
        if "error" not in s:
            db.save_drift_signal(s)

    return signals


def check_hrv_response_excess(
    target_date: date, cal=None, window_days: int = 14,
) -> dict:
    """Check if HRV drops after hard sessions exceed expected ranges.

    Expected next-morning rMSSD drop: HIIT 10-20%, strength 5-10%, Z2 <= 5%.
    Flag if observed drop exceeds expected by >5 pp on average.
    """
    db.init_db()
    if cal is None:
        cal = db.get_active_calibration()
        if cal is None:
            return {"error": "no_calibration"}

    activities = db.get_recent_activities(target_date, days=window_days)
    hrvs = db.get_recent_morning_hrvs(target_date, days=window_days + 1)

    if len(activities) < 3 or len(hrvs) < 3:
        return {
            "signal_name": "hrv_response_excess",
            "window_days": window_days,
            "value": 0.0,
            "threshold": 5.0,
            "breached": False,
            "action_suggested": None,
        }

    hrv_by_date = {h.date: h.rmssd for h in hrvs}
    excess_deltas = []

    for act in activities:
        act_date = date.fromisoformat(act["date"]) if isinstance(act["date"], str) else act["date"]
        next_day = act_date + timedelta(days=1)

        pre = hrv_by_date.get(act_date)
        post = hrv_by_date.get(next_day)
        if pre is None or post is None or pre == 0:
            continue

        observed_drop_pct = ((pre - post) / pre) * 100

        atype = (act.get("activity_type") or "").lower()
        if "hiit" in atype or "interval" in atype:
            expected_max = 20.0
        elif "strength" in atype:
            expected_max = 10.0
        else:
            expected_max = 5.0

        excess = max(0, observed_drop_pct - expected_max)
        excess_deltas.append(excess)

    avg_excess = sum(excess_deltas) / len(excess_deltas) if excess_deltas else 0.0
    threshold = 5.0
    breached = avg_excess > threshold

    return {
        "signal_name": "hrv_response_excess",
        "window_days": window_days,
        "value": round(avg_excess, 2),
        "threshold": threshold,
        "breached": breached,
        "action_suggested": (
            "HRV recovery exceeding norms -- consider lighter training or recalibration."
            if breached else None
        ),
    }


def check_z2_hr_drift(
    target_date: date, cal=None, sessions: int = 7,
) -> dict:
    """Check if Z2 session HR is drifting outside zone boundaries.

    Below Z2_max by >5 bpm sustained: fitness improved.
    Above Z2_max consistently: de-conditioning or illness.
    """
    db.init_db()
    if cal is None:
        cal = db.get_active_calibration()
        if cal is None:
            return {"error": "no_calibration"}

    activities = db.get_recent_activities(target_date, days=30)
    z2_activities = [
        a for a in activities
        if a.get("avg_hr") is not None
        and _is_z2_activity(a)
    ]

    recent_z2 = z2_activities[:sessions]
    if len(recent_z2) < 3:
        return {
            "signal_name": "z2_hr_drift",
            "window_days": 30,
            "value": 0.0,
            "threshold": 5.0,
            "breached": False,
            "action_suggested": None,
        }

    z2_max = cal.zones.get("Z2_max", 148)
    avg_hr_values = [a["avg_hr"] for a in recent_z2]
    mean_hr = sum(avg_hr_values) / len(avg_hr_values)
    delta = mean_hr - z2_max

    threshold = 5.0
    breached = abs(delta) > threshold

    action = None
    if breached:
        if delta < 0:
            action = (
                f"Z2 HR running {abs(delta):.0f} bpm below zone ceiling "
                f"for {len(recent_z2)} sessions -- fitness may have improved. "
                f"Recalibration suggested."
            )
        else:
            action = (
                f"Z2 HR running {delta:.0f} bpm above zone ceiling "
                f"for {len(recent_z2)} sessions -- possible de-conditioning "
                f"or illness. Check other signals."
            )

    return {
        "signal_name": "z2_hr_drift",
        "window_days": 30,
        "value": round(delta, 2),
        "threshold": threshold,
        "breached": breached,
        "action_suggested": action,
    }


def check_body_battery_recovery_slope(
    target_date: date, window_days: int = 14,
) -> dict:
    """Check overnight Body Battery recovery trend after hard sessions.

    Compute BB delta (lowest yesterday -> highest today) after HIIT days.
    Negative trend in the slope -> accumulating fatigue.
    """
    db.init_db()
    from . import garmin_adapter

    recent_garmin = garmin_adapter.fetch_recent_garmin_days(target_date, days=window_days)
    activities = db.get_recent_activities(target_date, days=window_days)

    if len(recent_garmin) < 4 or len(activities) < 2:
        return {
            "signal_name": "bb_recovery_slope",
            "window_days": window_days,
            "value": 0.0,
            "threshold": -2.0,
            "breached": False,
            "action_suggested": None,
        }

    garmin_by_date = {g.date: g for g in recent_garmin}
    hard_dates = set()
    for a in activities:
        atype = (a.get("activity_type") or "").lower()
        if "hiit" in atype or "interval" in atype or "strength" in atype:
            d = date.fromisoformat(a["date"]) if isinstance(a["date"], str) else a["date"]
            hard_dates.add(d)

    recovery_deltas = []
    for d in sorted(hard_dates):
        next_day = d + timedelta(days=1)
        today_g = garmin_by_date.get(d)
        tomorrow_g = garmin_by_date.get(next_day)
        if today_g is None or tomorrow_g is None:
            continue
        if today_g.body_battery_lowest is None or tomorrow_g.body_battery_highest is None:
            continue
        delta = tomorrow_g.body_battery_highest - today_g.body_battery_lowest
        recovery_deltas.append(delta)

    if len(recovery_deltas) < 2:
        return {
            "signal_name": "bb_recovery_slope",
            "window_days": window_days,
            "value": 0.0,
            "threshold": -2.0,
            "breached": False,
            "action_suggested": None,
        }

    # Simple slope: difference between first half avg and second half avg
    mid = len(recovery_deltas) // 2
    first_half = sum(recovery_deltas[:mid]) / mid
    second_half = sum(recovery_deltas[mid:]) / (len(recovery_deltas) - mid)
    slope = second_half - first_half

    threshold = -2.0
    breached = slope < threshold

    return {
        "signal_name": "bb_recovery_slope",
        "window_days": window_days,
        "value": round(slope, 2),
        "threshold": threshold,
        "breached": breached,
        "action_suggested": (
            "Body Battery recovery declining after hard sessions -- "
            "accumulating fatigue. Consider a deload."
            if breached else None
        ),
    }


def _is_z2_activity(activity: dict) -> bool:
    atype = (activity.get("activity_type") or "").lower()
    return any(kw in atype for kw in ("z2", "zone 2", "treadmill", "walk", "run", "paddle"))


def main(args: list[str] | None = None):
    import argparse

    parser = argparse.ArgumentParser(description="Drift detection")
    parser.add_argument("--date", default=None, help="Target date YYYY-MM-DD")

    parsed = parser.parse_args(args)
    target = date.fromisoformat(parsed.date) if parsed.date else None

    signals = check_all_signals(target)
    print(json.dumps(signals, indent=2))

    breached = [s for s in signals if s.get("breached")]
    if breached:
        print(f"\n{len(breached)} signal(s) breached:")
        for s in breached:
            print(f"  - {s['signal_name']}: {s.get('action_suggested', '')}")

    return signals
