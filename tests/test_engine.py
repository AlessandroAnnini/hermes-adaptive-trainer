"""Tests for the decision engine — every rule branch with synthetic inputs."""

import json
import os
import pytest
from datetime import date, datetime, time, timedelta

from hermes_trainer._shared import (
    Calibration, EngineInput, GarminDaily, MorningHRV,
    UserEvent, Mesocycle, Override, Prescription, ReadinessBreakdown,
)
from hermes_trainer import engine


# --- Shared fixtures ---

ZONES = {
    "Z1_max": 125, "Z2_min": 126, "Z2_max": 148,
    "Z4_min": 167, "Z4_max": 176, "Z5_min": 177,
}

CAL = Calibration(
    id=1, calibrated_at=date(2026, 5, 1), next_due_at=date(2026, 6, 5),
    rmssd_baseline_mean=52.0, rmssd_baseline_sd=8.0,
    rhr_baseline=56, hr_max=186, hr_aet=148, zones=ZONES,
)

TODAY = date(2026, 5, 24)
NOW = datetime(2026, 5, 24, 8, 0)
BEDTIME = time(23, 0)


def _garmin(
    sleep_score=80, sleep_seconds=7 * 3600, bb_highest=75,
    resting_hr=56, hrv_last_night=50.0, hrv_status="BALANCED",
    recovery_hours=0.0, training_readiness=None,
) -> GarminDaily:
    return GarminDaily(
        date=TODAY, resting_hr=resting_hr, sleep_score=sleep_score,
        sleep_seconds=sleep_seconds, body_battery_highest=bb_highest,
        hrv_last_night=hrv_last_night, hrv_status=hrv_status,
        training_readiness_score=training_readiness,
        recovery_time_remaining_hours=recovery_hours,
    )


def _hrv(rmssd=50.0, d=TODAY, source="h10", quality="good") -> MorningHRV:
    return MorningHRV(date=d, rmssd=rmssd, source=source, quality=quality)


def _input(
    garmin=None, morning_hrv=None, plan="HIIT_4x4_short",
    events=None, aggressiveness="balanced", mesocycle=None,
    recent_hrvs=None, recent_garmin=None, now=NOW,
    cal=CAL,
) -> EngineInput:
    if garmin is None:
        garmin = _garmin()
    if recent_hrvs is None:
        recent_hrvs = [_hrv(50 + i, d=TODAY - timedelta(days=i)) for i in range(7)]
    return EngineInput(
        today=TODAY, calibration=cal,
        weekly_plan_today=plan, garmin_today=garmin,
        morning_hrv=morning_hrv,
        recent_events=events or [],
        aggressiveness=aggressiveness,
        now_local=now, bedtime_local=BEDTIME,
        mesocycle=mesocycle, recent_morning_hrvs=recent_hrvs,
        recent_garmin_days=recent_garmin or [],
    )


# --- Schema validation ---

def _validate_output(output: dict):
    import hermes_trainer
    schema_path = os.path.join(
        os.path.dirname(hermes_trainer.__file__),
        "references", "engine_output.schema.json",
    )
    try:
        import jsonschema
        with open(schema_path) as f:
            schema = json.load(f)
        jsonschema.validate(output, schema)
    except ImportError:
        required = [
            "date", "prescription", "readiness", "rule_triggered",
            "warnings", "mesocycle", "calibration_due", "engine_version",
        ]
        for key in required:
            assert key in output, f"Missing key: {key}"


# ============================================================
# Readiness computation tests
# ============================================================

class TestComputeReadiness:
    def test_all_signals_normal(self):
        inp = _input(morning_hrv=_hrv(52.0))
        r = engine.compute_readiness(inp)
        assert 70 <= r.score <= 100
        assert r.subjective_score is None

    def test_low_sleep_penalty(self):
        g = _garmin(sleep_score=40)
        inp = _input(garmin=g, morning_hrv=_hrv(52.0))
        r = engine.compute_readiness(inp)
        assert r.components["sleep"]["points"] == 40 * 0.7

    def test_low_body_battery(self):
        g = _garmin(bb_highest=30)
        inp = _input(garmin=g, morning_hrv=_hrv(52.0))
        r = engine.compute_readiness(inp)
        assert r.components["body_battery"]["points"] == 20.0

    def test_elevated_rhr(self):
        g = _garmin(resting_hr=64)  # delta = 8
        inp = _input(garmin=g, morning_hrv=_hrv(52.0))
        r = engine.compute_readiness(inp)
        assert r.components["rhr"]["points"] == 30.0

    def test_recovery_time_reduces_score(self):
        g = _garmin(recovery_hours=20)
        inp = _input(garmin=g, morning_hrv=_hrv(52.0))
        r = engine.compute_readiness(inp)
        assert r.components["recovery_time"]["points"] == 20.0

    def test_supercompensation_hrv(self):
        high_hrvs = [_hrv(60.0, d=TODAY - timedelta(days=i)) for i in range(7)]
        inp = _input(morning_hrv=_hrv(60.0), recent_hrvs=high_hrvs)
        r = engine.compute_readiness(inp)
        assert r.components["hrv"]["points"] == 110.0

    def test_subjective_override_blends(self):
        subj_event = UserEvent(
            id=1, date=TODAY, event_type="subjective",
            parsed_json={"subjective_score": 30.0},
        )
        inp = _input(morning_hrv=_hrv(52.0), events=[subj_event])
        r = engine.compute_readiness(inp)
        assert r.subjective_score == 30.0
        assert r.score < r.biometric_score

    def test_missing_hrv_uses_neutral_default(self):
        inp = _input(
            garmin=_garmin(hrv_last_night=None),
            morning_hrv=None, recent_hrvs=[],
        )
        r = engine.compute_readiness(inp)
        assert r.components["hrv"]["points"] == 60.0

    def test_garmin_fallback_for_hrv(self):
        inp = _input(
            garmin=_garmin(hrv_last_night=45.0),
            morning_hrv=None,
        )
        r = engine.compute_readiness(inp)
        assert r.components["hrv"]["value"] == 45.0
        assert r.components["hrv"]["source"] == "garmin_overnight"


# ============================================================
# Hard override tests
# ============================================================

class TestHardOverrides:
    def test_illness_forces_rest(self):
        illness = UserEvent(
            id=1, date=TODAY - timedelta(days=1), event_type="illness",
            effective_until=TODAY + timedelta(days=2),
        )
        inp = _input(events=[illness])
        ov = engine.hard_overrides(inp)
        assert ov is not None
        assert ov.rule == "hard_override_illness"
        assert ov.session_id == "Rest"

    def test_alcohol_yesterday_caps_z2(self):
        alcohol = UserEvent(
            id=1, date=TODAY - timedelta(days=1), event_type="alcohol",
            value="wine",
        )
        inp = _input(events=[alcohol])
        ov = engine.hard_overrides(inp)
        assert ov is not None
        assert ov.rule == "hard_override_alcohol"
        assert ov.hr_cap == int(CAL.hr_aet * 0.90)

    def test_travel_day1_recovery_walk(self):
        travel = UserEvent(id=1, date=TODAY, event_type="travel", value="Tokyo")
        inp = _input(events=[travel])
        ov = engine.hard_overrides(inp)
        assert ov is not None
        assert ov.rule == "hard_override_travel_day1"
        assert ov.session_id == "Recovery_walk"

    def test_two_days_low_hrv_forces_rest(self):
        low_hrvs = [
            _hrv(40.0, d=TODAY),
            _hrv(38.0, d=TODAY - timedelta(days=1)),
        ] + [_hrv(52.0, d=TODAY - timedelta(days=i)) for i in range(2, 7)]
        inp = _input(morning_hrv=_hrv(40.0), recent_hrvs=low_hrvs)
        ov = engine.hard_overrides(inp)
        assert ov is not None
        assert ov.rule == "hard_override_hrv_chronic_low"

    def test_rhr_elevated_2_days(self):
        recent_garmin = [
            _garmin(resting_hr=68),
            GarminDaily(date=TODAY - timedelta(days=1), resting_hr=69),
        ]
        inp = _input(
            garmin=_garmin(resting_hr=68),
            recent_garmin=recent_garmin,
        )
        ov = engine.hard_overrides(inp)
        assert ov is not None
        assert ov.rule == "hard_override_rhr_elevated"

    def test_sleep_under_5h(self):
        g = _garmin(sleep_seconds=4 * 3600)
        inp = _input(garmin=g)
        ov = engine.hard_overrides(inp)
        assert ov is not None
        assert ov.rule == "hard_override_severe_sleep_deficit"

    def test_missed_h10_garmin_low(self):
        g = _garmin(hrv_status="LOW")
        inp = _input(garmin=g, morning_hrv=None)
        ov = engine.hard_overrides(inp)
        assert ov is not None
        assert ov.rule == "hard_override_unverifiable_recovery"

    def test_missed_h10_garmin_balanced_no_override(self):
        g = _garmin(hrv_status="BALANCED")
        inp = _input(garmin=g, morning_hrv=None)
        ov = engine.hard_overrides(inp)
        assert ov is None

    def test_no_override_normal_day(self):
        inp = _input(morning_hrv=_hrv(52.0))
        ov = engine.hard_overrides(inp)
        assert ov is None

    def test_illness_priority_over_alcohol(self):
        illness = UserEvent(
            id=1, date=TODAY, event_type="illness",
            effective_until=TODAY + timedelta(days=3),
        )
        alcohol = UserEvent(
            id=2, date=TODAY - timedelta(days=1), event_type="alcohol",
        )
        inp = _input(events=[illness, alcohol])
        ov = engine.hard_overrides(inp)
        assert ov.rule == "hard_override_illness"


# ============================================================
# Decision matrix tests
# ============================================================

class TestSelectPrescription:
    def test_high_readiness_executes_plan(self):
        p = engine.select_prescription("HIIT_4x4_short", 85.0, _input())
        assert p.session_id == "HIIT_4x4_short"
        assert p.rule == "normal_execute"

    def test_moderate_readiness_caps_hiit(self):
        p = engine.select_prescription("HIIT_4x4_short", 70.0, _input())
        assert p.modifier == "reduce_intervals"
        assert p.rule == "moderate_readiness_hiit_capped"

    def test_moderate_readiness_strength_passes(self):
        p = engine.select_prescription("Strength_A_upper", 70.0, _input())
        assert p.session_id == "Strength_A_upper"
        assert p.rule == "normal_execute"

    def test_low_readiness_downgrades_hiit(self):
        p = engine.select_prescription("HIIT_4x4_short", 55.0, _input())
        assert p.session_id == "Z2_treadmill_30"
        assert p.rule == "downgrade_hiit_to_z2"

    def test_low_readiness_reduces_strength(self):
        p = engine.select_prescription("Strength_A_upper", 55.0, _input())
        assert p.modifier == "reduce_load_20pct"

    def test_low_readiness_caps_z2(self):
        p = engine.select_prescription("Z2_treadmill_30", 55.0, _input())
        assert p.modifier == "cap_low_z2"

    def test_very_low_readiness_walk(self):
        p = engine.select_prescription("HIIT_4x4_short", 40.0, _input())
        assert p.session_id == "Recovery_walk"
        assert p.rule == "downgrade_to_walk"

    def test_rest_readiness(self):
        p = engine.select_prescription("HIIT_4x4_short", 25.0, _input())
        assert p.session_id == "Rest"
        assert p.rule == "rest_low_readiness"

    def test_aggressive_raises_thresholds(self):
        # aggressive: threshold_adjust=-5, t80=85. Readiness 82 < 85 -> capped
        inp = _input(aggressiveness="aggressive")
        p = engine.select_prescription("HIIT_4x4_short", 82.0, inp)
        assert p.rule == "moderate_readiness_hiit_capped"

    def test_cautious_lowers_thresholds(self):
        # cautious: threshold_adjust=+5, t80=75. Readiness 76 >= 75 -> normal
        inp = _input(aggressiveness="cautious")
        p = engine.select_prescription("HIIT_4x4_short", 76.0, inp)
        assert p.rule == "normal_execute"

    def test_sup_treated_as_z2(self):
        p = engine.select_prescription("SUP_long_Z2", 55.0, _input())
        assert p.modifier == "cap_low_z2"
        assert p.rule == "cap_z2_intensity"

    def test_none_plan_defaults_to_rest(self):
        p = engine.select_prescription(None, 90.0, _input())
        assert p.session_id == "Rest"


# ============================================================
# Deload modifier tests
# ============================================================

class TestDeload:
    def test_no_deload_outside_week4(self):
        meso = Mesocycle(id=1, started_at=date(2026, 5, 5), current_week=2, week_type="build")
        inp = _input(mesocycle=meso)
        p = Prescription("HIIT_4x4_short", rule="normal_execute")
        result = engine.apply_deload(p, inp)
        assert result.session_id == "HIIT_4x4_short"

    def test_deload_hiit_to_z2(self):
        meso = Mesocycle(id=1, started_at=date(2026, 5, 5), current_week=4, week_type="deload")
        inp = _input(mesocycle=meso)
        p = Prescription("HIIT_4x4_short", rule="normal_execute")
        result = engine.apply_deload(p, inp)
        assert result.session_id == "Z2_treadmill_30"
        assert result.rule == "deload_hiit_to_z2"

    def test_deload_strength_minus_30(self):
        meso = Mesocycle(id=1, started_at=date(2026, 5, 5), current_week=4, week_type="deload")
        inp = _input(mesocycle=meso)
        p = Prescription("Strength_A_upper", rule="normal_execute")
        result = engine.apply_deload(p, inp)
        assert result.modifier == "reduce_load_30pct"

    def test_deload_z2_capped(self):
        meso = Mesocycle(id=1, started_at=date(2026, 5, 5), current_week=4, week_type="deload")
        inp = _input(mesocycle=meso)
        p = Prescription("Z2_treadmill_30", rule="normal_execute")
        result = engine.apply_deload(p, inp)
        assert result.session_id == "Z2_treadmill_20"
        assert result.rule == "deload_z2_capped"

    def test_deload_rest_unchanged(self):
        meso = Mesocycle(id=1, started_at=date(2026, 5, 5), current_week=4, week_type="deload")
        inp = _input(mesocycle=meso)
        p = Prescription("Rest", rule="rest_low_readiness")
        result = engine.apply_deload(p, inp)
        assert result.session_id == "Rest"


# ============================================================
# Timing constraint tests
# ============================================================

class TestTimingConstraint:
    def test_no_constraint_morning(self):
        inp = _input(now=datetime(2026, 5, 24, 8, 0))
        p = Prescription("HIIT_4x4_short", rule="normal_execute")
        assert engine.check_timing_constraint(p, inp) is None

    def test_constraint_late_evening_hiit(self):
        inp = _input(now=datetime(2026, 5, 24, 21, 0))
        p = Prescription("HIIT_4x4_short", rule="normal_execute")
        result = engine.check_timing_constraint(p, inp)
        assert result is not None
        assert "Z2" in result

    def test_no_constraint_for_z2(self):
        inp = _input(now=datetime(2026, 5, 24, 21, 0))
        p = Prescription("Z2_treadmill_30", rule="normal_execute")
        assert engine.check_timing_constraint(p, inp) is None


# ============================================================
# Calibration check tests
# ============================================================

class TestCalibrationCheck:
    def test_due_when_past_date(self):
        cal = Calibration(
            id=1, calibrated_at=date(2026, 4, 1), next_due_at=date(2026, 5, 1),
            rmssd_baseline_mean=52.0, rmssd_baseline_sd=8.0,
            rhr_baseline=56, hr_max=186, hr_aet=148, zones=ZONES,
        )
        inp = _input(cal=cal)
        assert engine.needs_calibration(inp) is True

    def test_not_due_when_recent(self):
        inp = _input()
        assert engine.needs_calibration(inp) is False

    def test_due_on_large_rmssd_shift(self):
        drifted_hrvs = [_hrv(70.0, d=TODAY - timedelta(days=i)) for i in range(14)]
        inp = _input(recent_hrvs=drifted_hrvs)
        assert engine.needs_calibration(inp) is True


# ============================================================
# Full decide() integration tests
# ============================================================

class TestDecide:
    def test_normal_morning_hiit_green(self):
        inp = _input(morning_hrv=_hrv(52.0))
        out = engine.decide(inp)
        _validate_output(out)
        assert out["rule_triggered"] == "normal_execute"
        assert out["prescription"]["session_id"] == "HIIT_4x4_short"

    def test_alcohol_overrides_to_z2(self):
        alcohol = UserEvent(
            id=1, date=TODAY - timedelta(days=1), event_type="alcohol",
        )
        inp = _input(morning_hrv=_hrv(52.0), events=[alcohol])
        out = engine.decide(inp)
        _validate_output(out)
        assert out["rule_triggered"] == "hard_override_alcohol"
        assert out["prescription"]["session_id"] == "Z2_treadmill_30"

    def test_illness_overrides_to_rest(self):
        illness = UserEvent(
            id=1, date=TODAY, event_type="illness",
            effective_until=TODAY + timedelta(days=3),
        )
        inp = _input(events=[illness])
        out = engine.decide(inp)
        _validate_output(out)
        assert out["prescription"]["session_id"] == "Rest"

    def test_deload_week_hiit_becomes_z2(self):
        meso = Mesocycle(id=1, started_at=date(2026, 5, 5), current_week=4, week_type="deload")
        inp = _input(morning_hrv=_hrv(52.0), mesocycle=meso)
        out = engine.decide(inp)
        _validate_output(out)
        assert out["prescription"]["session_id"] in ("Z2_treadmill_30", "Z2_treadmill_20")
        assert out["mesocycle"]["week"] == 4

    def test_calibration_overdue_warning(self):
        cal = Calibration(
            id=1, calibrated_at=date(2026, 4, 1), next_due_at=date(2026, 5, 1),
            rmssd_baseline_mean=52.0, rmssd_baseline_sd=8.0,
            rhr_baseline=56, hr_max=186, hr_aet=148, zones=ZONES,
        )
        inp = _input(cal=cal, morning_hrv=_hrv(52.0))
        out = engine.decide(inp)
        _validate_output(out)
        assert out["calibration_due"] is True
        assert any("calibrat" in w.lower() for w in out["warnings"])

    def test_output_has_target_zones(self):
        inp = _input(morning_hrv=_hrv(52.0))
        out = engine.decide(inp)
        zones = out["prescription"]["target_zones"]
        assert "Z1" in zones
        assert "Z4" in zones

    def test_deviation_logged_when_plan_changes(self):
        low_hrvs = [_hrv(40.0, d=TODAY - timedelta(days=i)) for i in range(7)]
        g = _garmin(sleep_score=40, bb_highest=30, recovery_hours=15)
        inp = _input(
            garmin=g, morning_hrv=_hrv(40.0),
            plan="HIIT_4x4_short", recent_hrvs=low_hrvs,
        )
        out = engine.decide(inp)
        _validate_output(out)
        if out["prescription"]["session_id"] != "HIIT_4x4_short":
            assert out["deviations_from_plan"] is not None

    def test_determinism(self):
        inp = _input(morning_hrv=_hrv(52.0))
        out1 = engine.decide(inp)
        out2 = engine.decide(inp)
        assert json.dumps(out1, sort_keys=True) == json.dumps(out2, sort_keys=True)

    def test_engine_version_present(self):
        inp = _input(morning_hrv=_hrv(52.0))
        out = engine.decide(inp)
        assert out["engine_version"] == "0.1.0"

    def test_rest_day_plan(self):
        inp = _input(plan="Rest", morning_hrv=_hrv(52.0))
        out = engine.decide(inp)
        _validate_output(out)
        assert out["prescription"]["session_id"] == "Rest"

    def test_travel_day(self):
        travel = UserEvent(id=1, date=TODAY, event_type="travel", value="Tokyo")
        inp = _input(events=[travel])
        out = engine.decide(inp)
        _validate_output(out)
        assert out["prescription"]["session_id"] == "Recovery_walk"

    def test_missing_garmin_data_defaults_to_z2(self):
        import dataclasses
        inp = dataclasses.replace(
            _input(morning_hrv=_hrv(52.0)), garmin_data_status="missing",
        )
        out = engine.decide(inp)
        _validate_output(out)
        assert out["rule_triggered"] == "hard_override_no_garmin_data"
        assert out["prescription"]["session_id"] == "Z2_treadmill_30"

    def test_stale_garmin_data_adds_warning(self):
        import dataclasses
        inp = dataclasses.replace(
            _input(morning_hrv=_hrv(52.0)), garmin_data_status="stale",
        )
        out = engine.decide(inp)
        _validate_output(out)
        assert any("yesterday" in w.lower() for w in out["warnings"])

    def test_event_overrides_win_over_missing_data(self):
        import dataclasses
        illness = UserEvent(
            id=1, date=TODAY, event_type="illness",
            effective_until=TODAY + timedelta(days=3),
        )
        inp = dataclasses.replace(
            _input(events=[illness]), garmin_data_status="missing",
        )
        out = engine.decide(inp)
        _validate_output(out)
        assert out["prescription"]["session_id"] == "Rest"
