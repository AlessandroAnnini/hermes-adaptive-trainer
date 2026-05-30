"""Pure deterministic decision engine. No I/O, no randomness.

Same inputs always produce same outputs. All thresholds from NOTEBOOK S6.
"""

from __future__ import annotations

import json
import os
from datetime import date, timedelta

from ._shared import (
    VERSION,
    Calibration,
    EngineInput,
    GarminDaily,
    MorningHRV,
    Override,
    Prescription,
    ReadinessBreakdown,
    UserEvent,
)

_SESSION_LIBRARY: dict | None = None


def _load_session_library() -> dict:
    global _SESSION_LIBRARY
    if _SESSION_LIBRARY is None:
        path = os.path.join(
            os.path.dirname(os.path.abspath(__file__)),
            "references", "session_library.json",
        )
        with open(path) as f:
            _SESSION_LIBRARY = json.load(f)
    return _SESSION_LIBRARY


# --- Readiness computation (S6.3) ---


def compute_readiness(inp: EngineInput) -> ReadinessBreakdown:
    cal = inp.calibration

    # Signal 1: HRV vs baseline (weight 30%)
    rmssd = inp.morning_hrv.rmssd if inp.morning_hrv else inp.garmin_today.hrv_last_night
    baseline_7d = _compute_rmssd_7day_avg(inp)

    if rmssd is None or baseline_7d is None:
        hrv_points = 60.0
        hrv_pct = None
    else:
        hrv_pct = (baseline_7d / cal.rmssd_baseline_mean) * 100
        if hrv_pct < 85:
            hrv_points = 30.0
        elif hrv_pct < 95:
            hrv_points = 60.0
        elif hrv_pct <= 105:
            hrv_points = 100.0
        else:
            hrv_points = 110.0

    hrv_source = "missing"
    if inp.morning_hrv:
        hrv_source = inp.morning_hrv.source
    elif inp.garmin_today.hrv_last_night is not None:
        hrv_source = "garmin_overnight"

    # Signal 2: Sleep quality (weight 25%)
    sleep = inp.garmin_today.sleep_score or 60
    sleep_points = float(sleep)
    if sleep < 60:
        sleep_points = sleep * 0.7

    # Signal 3: Body Battery on wake (weight 20%)
    bb = inp.garmin_today.body_battery_highest or 60
    if bb < 40:
        bb_points = 20.0
    elif bb < 60:
        bb_points = 50.0
    elif bb < 75:
        bb_points = 80.0
    else:
        bb_points = 100.0

    # Signal 4: Recovery time (weight 15%)
    rt = inp.garmin_today.recovery_time_remaining_hours or 0
    rt_points = max(20.0, 100.0 - (rt * 4))

    # Signal 5: RHR vs baseline (weight 10%)
    rhr = inp.garmin_today.resting_hr or cal.rhr_baseline
    rhr_delta = rhr - cal.rhr_baseline
    if rhr_delta > 7:
        rhr_points = 30.0
    elif rhr_delta > 4:
        rhr_points = 60.0
    else:
        rhr_points = 100.0

    biometric_readiness = (
        0.30 * hrv_points
        + 0.25 * sleep_points
        + 0.20 * bb_points
        + 0.15 * rt_points
        + 0.10 * rhr_points
    )

    # Subjective override
    subj = _find_subjective_event_today(inp.recent_events, inp.today)
    if subj is not None:
        final_score = 0.5 * biometric_readiness + 0.5 * subj
    else:
        final_score = biometric_readiness

    return ReadinessBreakdown(
        score=round(final_score, 1),
        biometric_score=round(biometric_readiness, 1),
        subjective_score=subj,
        components={
            "hrv": {
                "value": rmssd, "baseline_7d": baseline_7d,
                "baseline_cal": cal.rmssd_baseline_mean,
                "pct": round(hrv_pct, 1) if hrv_pct is not None else None,
                "points": hrv_points, "source": hrv_source,
            },
            "sleep": {"score": sleep, "points": sleep_points},
            "body_battery": {"value": bb, "points": bb_points},
            "recovery_time": {"hours": rt, "points": rt_points},
            "rhr": {
                "value": rhr, "baseline": cal.rhr_baseline,
                "delta": rhr_delta, "points": rhr_points,
            },
        },
    )


def _compute_rmssd_7day_avg(inp: EngineInput) -> float | None:
    """Prefer H10 readings (>4 of last 7 days), else Garmin hrv_last_5_nights."""
    h10_readings = [
        h.rmssd for h in inp.recent_morning_hrvs
        if h.source in ("h10", "verity_sense")
    ]
    if len(h10_readings) > 4:
        return sum(h10_readings) / len(h10_readings)

    all_readings = [h.rmssd for h in inp.recent_morning_hrvs]
    if all_readings:
        return sum(all_readings) / len(all_readings)

    if inp.garmin_today.hrv_last_5_nights is not None:
        return inp.garmin_today.hrv_last_5_nights

    return None


def _find_subjective_event_today(
    events: list[UserEvent], today: date,
) -> float | None:
    for e in events:
        if e.date == today and e.event_type == "subjective" and e.parsed_json:
            return e.parsed_json.get("subjective_score")
    return None


# --- Hard overrides (S6.6) ---


def hard_overrides(inp: EngineInput) -> Override | None:
    """Check in priority order. First match wins."""
    cal = inp.calibration

    # 1. Active illness
    if _has_active_illness(inp.recent_events, inp.today):
        return Override(
            "Rest", rule="hard_override_illness",
            message="Active illness logged. Rest until two normal mornings.",
        )

    # 2. Alcohol last night
    if _logged_alcohol_yesterday(inp.recent_events, inp.today):
        return Override(
            "z2_capped", rule="hard_override_alcohol",
            hr_cap=int(cal.hr_aet * 0.90),
            message="Alcohol last night -- Z2 only, capped HR.",
        )

    # 3. Travel day 1 in new timezone
    if _is_first_day_in_new_tz(inp.recent_events, inp.today):
        return Override("Recovery_walk", rule="hard_override_travel_day1")

    # 3b. No Garmin data available -- conservative default (spec S15.5).
    # Must precede the biometric checks below, which misfire on null fields.
    if inp.garmin_data_status == "missing":
        return Override(
            "z2_only", rule="hard_override_no_garmin_data",
            message="No Garmin data available -- defaulting to a conservative Z2 session.",
        )

    # 4. Two consecutive days HRV < 85% baseline
    if _hrv_below_85_for_n_days(inp, n=2):
        return Override("Rest", rule="hard_override_hrv_chronic_low")

    # 5. RHR elevated > baseline + 10 for 2 days
    if _rhr_elevated_for_n_days(inp, threshold=10, n=2):
        return Override(
            "Rest", rule="hard_override_rhr_elevated",
            message="RHR elevated 2 days. Check for illness.",
        )

    # 6. Sleep < 5h
    if (inp.garmin_today.sleep_seconds or 0) < 5 * 3600:
        return Override("z2_only", rule="hard_override_severe_sleep_deficit")

    # 7. Missed morning measurement AND Garmin HRV not balanced
    if (
        inp.morning_hrv is None
        and inp.garmin_today.hrv_status not in ("BALANCED", None)
    ):
        return Override("z2_only", rule="hard_override_unverifiable_recovery")

    return None


def _has_active_illness(events: list[UserEvent], today: date) -> bool:
    for e in events:
        if e.event_type != "illness":
            continue
        if e.effective_until and e.effective_until >= today:
            return True
        if e.effective_until is None and (today - e.date).days <= 7:
            return True
    return False


def _logged_alcohol_yesterday(events: list[UserEvent], today: date) -> bool:
    yesterday = today - timedelta(days=1)
    return any(
        e.event_type == "alcohol" and e.date == yesterday
        for e in events
    )


def _is_first_day_in_new_tz(events: list[UserEvent], today: date) -> bool:
    return any(
        e.event_type == "travel" and e.date == today
        for e in events
    )


def _hrv_below_85_for_n_days(inp: EngineInput, n: int) -> bool:
    if len(inp.recent_morning_hrvs) < n:
        return False
    cal = inp.calibration
    threshold = cal.rmssd_baseline_mean * 0.85
    consecutive = 0
    for hrv in sorted(inp.recent_morning_hrvs, key=lambda h: h.date, reverse=True):
        if hrv.rmssd < threshold:
            consecutive += 1
            if consecutive >= n:
                return True
        else:
            break
    return False


def _rhr_elevated_for_n_days(inp: EngineInput, threshold: int, n: int) -> bool:
    cal = inp.calibration
    recent = sorted(inp.recent_garmin_days, key=lambda g: g.date, reverse=True)[:n]
    if len(recent) < n:
        return False
    return all(
        (g.resting_hr or cal.rhr_baseline) - cal.rhr_baseline > threshold
        for g in recent
    )


# --- Decision matrix (S6.7) ---


def select_prescription(
    planned: str | None, readiness: float, inp: EngineInput,
) -> Prescription:
    if planned is None:
        planned = "Rest"

    threshold_adjust = {"cautious": 5, "balanced": 0, "aggressive": -5}[
        inp.aggressiveness
    ]
    t80 = 80 - threshold_adjust
    t65 = 65 - threshold_adjust
    t50 = 50 - threshold_adjust
    t35 = 35 - threshold_adjust

    is_hiit = planned in ("HIIT_4x4_short", "HIIT_tabata_2cycle", "HIIT_40_20")
    is_strength = planned.startswith("Strength_")
    is_z2 = planned.startswith("Z2_") or planned == "SUP_long_Z2"

    if readiness >= t80:
        return Prescription(planned, rule="normal_execute")

    if readiness >= t65:
        if is_hiit:
            return Prescription(
                planned, modifier="reduce_intervals",
                rule="moderate_readiness_hiit_capped",
            )
        return Prescription(planned, rule="normal_execute")

    if readiness >= t50:
        if is_hiit:
            return Prescription("Z2_treadmill_30", rule="downgrade_hiit_to_z2")
        if is_strength:
            return Prescription(
                planned, modifier="reduce_load_20pct",
                rule="reduce_strength_load",
            )
        if is_z2:
            return Prescription(
                planned, modifier="cap_low_z2",
                rule="cap_z2_intensity",
            )
        return Prescription(planned, rule="normal_execute")

    if readiness >= t35:
        return Prescription("Recovery_walk", rule="downgrade_to_walk")

    return Prescription("Rest", rule="rest_low_readiness")


# --- Mesocycle deload modifier (S6.9) ---


def apply_deload(prescription: Prescription, inp: EngineInput) -> Prescription:
    """If week 4 (deload), downgrade the session."""
    if inp.mesocycle is None or inp.mesocycle.current_week != 4:
        return prescription

    lib = _load_session_library()
    session = lib.get(prescription.session_id, {})
    cat = session.get("category", "")

    if cat == "hiit":
        return Prescription(
            "Z2_treadmill_30", rule="deload_hiit_to_z2",
            modifier=prescription.modifier,
        )
    if cat == "strength":
        return Prescription(
            prescription.session_id, rule="deload_strength_minus_30pct",
            modifier="reduce_load_30pct",
        )
    if cat == "z2":
        return Prescription(
            "Z2_treadmill_20", rule="deload_z2_capped",
            modifier=prescription.modifier,
        )

    return prescription


# --- Timing constraint (S6.10) ---


def check_timing_constraint(
    prescription: Prescription, inp: EngineInput,
) -> str | None:
    lib = _load_session_library()
    session = lib.get(prescription.session_id, {})
    cat = session.get("category", "")

    if cat not in ("hiit", "strength"):
        return None

    bedtime_hour = inp.bedtime_local.hour
    if inp.now_local.hour >= bedtime_hour - 3:
        return f"Late in the day for {cat.upper()} -- finish 3h before bed or swap to Z2."

    return None


# --- Calibration check (S6.8) ---


def needs_calibration(inp: EngineInput) -> bool:
    cal = inp.calibration

    if inp.today >= cal.next_due_at:
        return True

    rmssd_14d = _compute_rmssd_window_avg(inp, days=14)
    if rmssd_14d is not None:
        shift = abs(rmssd_14d - cal.rmssd_baseline_mean) / cal.rmssd_baseline_mean
        if shift > 0.15:
            return True

    return False


def _compute_rmssd_window_avg(inp: EngineInput, days: int) -> float | None:
    cutoff = inp.today - timedelta(days=days)
    readings = [
        h.rmssd for h in inp.recent_morning_hrvs
        if h.date > cutoff
    ]
    if not readings:
        return None
    return sum(readings) / len(readings)


# --- Communication hints ---


def _determine_tone(readiness: float) -> str:
    if readiness >= 80:
        return "neutral_confident"
    if readiness >= 65:
        return "encouraging"
    if readiness >= 50:
        return "supportive_pullback"
    return "rest_focused"


def _determine_lead_signal(components: dict) -> str:
    scored = [
        ("hrv", components["hrv"]["points"]),
        ("sleep", components["sleep"]["points"]),
        ("body_battery", components["body_battery"]["points"]),
        ("recovery_time", components["recovery_time"]["points"]),
        ("rhr", components["rhr"]["points"]),
    ]
    worst = min(scored, key=lambda x: x[1])
    best = max(scored, key=lambda x: x[1])

    if worst[1] < 50:
        return f"low_{worst[0]}"
    if best[1] >= 100 and worst[1] >= 80:
        return "all_systems_normal"
    return f"moderate_{worst[0]}"


# --- Main entry point ---


def decide(inp: EngineInput) -> dict:
    """Run the full decision pipeline. Returns dict matching S7.2 schema."""
    lib = _load_session_library()

    # 1. Compute readiness
    readiness = compute_readiness(inp)

    # 2. Check hard overrides
    override = hard_overrides(inp)

    if override:
        if override.session_id == "z2_capped":
            session_id = "Z2_treadmill_30"
            rule = override.rule
            modifier = f"hr_cap_{override.hr_cap}"
        elif override.session_id == "z2_only":
            session_id = "Z2_treadmill_30"
            rule = override.rule
            modifier = None
        else:
            session_id = override.session_id
            rule = override.rule
            modifier = None
        prescription = Prescription(session_id, rule=rule, modifier=modifier)
    else:
        # 3. Normal decision matrix
        prescription = select_prescription(
            inp.weekly_plan_today, readiness.score, inp,
        )
        # 4. Deload modifier
        prescription = apply_deload(prescription, inp)

    # 5. Timing constraint
    timing = check_timing_constraint(prescription, inp)

    # 6. Calibration check
    cal_due = needs_calibration(inp)

    # 7. Build warnings
    warnings: list[str] = []
    if override and override.message:
        warnings.append(override.message)
    if timing:
        warnings.append(timing)
    if cal_due:
        warnings.append("Calibration is due -- say 'calibrate' when ready.")
    if inp.garmin_data_status == "stale":
        warnings.append(
            "Using yesterday's Garmin data -- today's hasn't synced yet."
        )

    # 8. Deviation from plan
    deviation = None
    if inp.weekly_plan_today and prescription.session_id != inp.weekly_plan_today:
        deviation = (
            f"Planned {inp.weekly_plan_today}, "
            f"prescribed {prescription.session_id} ({prescription.rule})"
        )

    # 9. Build session output with zones
    session_def = lib.get(prescription.session_id, {})
    target_zones = _resolve_zones(session_def, inp.calibration)

    return {
        "date": inp.today.isoformat(),
        "prescription": {
            "session_id": prescription.session_id,
            "name": session_def.get("name", prescription.session_id),
            "duration_min": session_def.get("duration_min", 0),
            "structure": session_def.get("structure", ""),
            "target_zones": target_zones,
            "equipment": session_def.get("equipment", []),
            "modifier": prescription.modifier,
            "timing_constraint": timing,
        },
        "readiness": {
            "score": readiness.score,
            "biometric_score": readiness.biometric_score,
            "subjective_score": readiness.subjective_score,
            "components": readiness.components,
        },
        "rule_triggered": prescription.rule,
        "deviations_from_plan": deviation,
        "communication_hints": {
            "tone": _determine_tone(readiness.score),
            "lead_signal": _determine_lead_signal(readiness.components),
            "warnings": warnings,
        },
        "warnings": warnings,
        "mesocycle": (
            {"week": inp.mesocycle.current_week, "type": inp.mesocycle.week_type}
            if inp.mesocycle else None
        ),
        "calibration_due": cal_due,
        "next_calibration_at": inp.calibration.next_due_at.isoformat(),
        "engine_version": VERSION,
    }


def _resolve_zones(session_def: dict, cal: Calibration) -> dict:
    zone_keys = session_def.get("target_zones_from_calibration", [])
    zones = cal.zones
    result = {}
    for zk in zone_keys:
        if zk == "Z1":
            result["Z1"] = [0, zones.get("Z1_max", 0)]
        elif zk == "Z2":
            result["Z2"] = [zones.get("Z2_min", 0), zones.get("Z2_max", 0)]
        elif zk == "Z4":
            result["Z4"] = [zones.get("Z4_min", 0), zones.get("Z4_max", 0)]
        elif zk == "Z5":
            result["Z5"] = [zones.get("Z5_min", 0), 999]
    return result
