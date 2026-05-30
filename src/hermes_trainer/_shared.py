"""Shared types, constants, and utilities for the adaptive training engine."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time
from typing import Literal

VERSION = "0.1.0"

_PKG_DIR = os.path.dirname(os.path.abspath(__file__))
_PROJECT_DIR = os.path.normpath(os.path.join(_PKG_DIR, "..", ".."))

# --- Env loading ---


def load_env():
    """Load ~/.hermes/.env (setdefault) then project-root .env (override)."""
    hermes_home = os.environ.get("HERMES_HOME", os.path.expanduser("~/.hermes"))
    _load_env_file(os.path.join(hermes_home, ".env"), override=False)
    local_env = os.path.join(_PROJECT_DIR, ".env")
    _load_env_file(local_env, override=True)


def _load_env_file(path: str, *, override: bool):
    if not os.path.exists(path):
        return
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k, v = k.strip(), v.strip()
            if override:
                os.environ[k] = v
            else:
                os.environ.setdefault(k, v)


# --- Configuration ---


def _load_config_yaml() -> dict:
    """Load config.yaml from project root. Returns {} if missing."""
    config_path = os.path.join(_PROJECT_DIR, "config.yaml")
    if not os.path.exists(config_path):
        return {}
    import yaml

    with open(config_path) as f:
        return yaml.safe_load(f) or {}


def _pick(env_key: str | None, yaml_value, default):
    """Env var (if set) wins over YAML value, which wins over default."""
    if env_key is not None:
        env = os.environ.get(env_key)
        if env is not None:
            return env
    return yaml_value if yaml_value is not None else default


def _normalize_bedtime(raw) -> str:
    """Handle YAML sexagesimal: bare 23:00 parses as int 1380."""
    if isinstance(raw, int):
        return f"{raw // 60}:{raw % 60:02d}"
    return str(raw)


def get_config() -> dict:
    """Read configuration from config.yaml, with env var overrides."""
    raw = _load_config_yaml()
    garmin = raw.get("garmin_sync", {})
    cal = raw.get("calibration", {})
    cron = raw.get("cron", {})

    db_path = _pick(
        "ADAPTIVE_TRAINING_DB_PATH", raw.get("db_path"),
        "data/adaptive-training.sqlite",
    )
    if not os.path.isabs(db_path):
        db_path = os.path.join(_PROJECT_DIR, db_path)

    return {
        "garmin_sync_db_path": _pick(
            "GARMIN_SYNC_DB_PATH", garmin.get("db_path"),
            "/projects/garmin-sync/data/garmin.db",
        ),
        "garmin_sync_command": _pick(
            "GARMIN_SYNC_COMMAND", garmin.get("command"),
            "/projects/garmin-sync/.venv/bin/garmin-sync",
        ),
        "db_path": db_path,
        "aggressiveness": _pick(
            "AGGRESSIVENESS", raw.get("aggressiveness"), "balanced",
        ),
        "timezone": _pick("TIMEZONE", raw.get("timezone"), "Europe/Rome"),
        "bedtime": _normalize_bedtime(
            _pick("BEDTIME", raw.get("bedtime"), "23:00"),
        ),
        "telegram_chat_id": _pick(
            "TELEGRAM_CHAT_ID", raw.get("telegram_chat_id"), "",
        ),
        "calibration_baseline_days": cal.get("baseline_days", 7),
        "calibration_recalibration_interval_days": cal.get(
            "recalibration_interval_days", 35,
        ),
        "calibration_min_good_readings": cal.get("min_good_readings", 5),
        "cron_morning": cron.get("morning", "30 7 * * *"),
        "cron_weekly": cron.get("weekly", "0 19 * * 0"),
    }


# --- Timezone helpers ---


def get_now_local(tz_name: str = "Europe/Rome") -> datetime:
    from zoneinfo import ZoneInfo

    return datetime.now(ZoneInfo(tz_name))


def get_today_local(tz_name: str = "Europe/Rome") -> date:
    return get_now_local(tz_name).date()


def parse_bedtime(bedtime_str: str) -> time:
    h, m = bedtime_str.split(":")
    return time(int(h), int(m))


# --- Telegram escaping ---

_TG_ESCAPE_RE = re.compile(r"([_*\[\]()~`>#+\-=|{}.!])")


def tg_escape(s: str) -> str:
    """Escape special characters for Telegram MarkdownV2."""
    return _TG_ESCAPE_RE.sub(r"\\\1", s)


# --- Domain types ---

Aggressiveness = Literal["cautious", "balanced", "aggressive"]
HRVSource = Literal["h10", "verity_sense", "garmin_overnight", "manual"]
HRVQuality = Literal["good", "fair", "poor"]
EventType = Literal[
    "alcohol", "illness", "travel", "subjective",
    "missed_measurement", "injury", "other",
]
WeekType = Literal["build", "push", "deload"]
GarminDataStatus = Literal["fresh", "stale", "missing"]


@dataclass(frozen=True)
class Calibration:
    id: int
    calibrated_at: date
    next_due_at: date
    rmssd_baseline_mean: float
    rmssd_baseline_sd: float
    rhr_baseline: int
    hr_max: int
    hr_aet: int
    zones: dict  # {Z1_max, Z2_min, Z2_max, Z4_min, Z4_max, Z5_min}


@dataclass(frozen=True)
class GarminDaily:
    date: date
    resting_hr: int | None = None
    sleep_score: int | None = None
    sleep_seconds: int | None = None
    body_battery_highest: int | None = None
    body_battery_lowest: int | None = None
    hrv_last_night: float | None = None
    hrv_last_5_nights: float | None = None
    hrv_status: str | None = None
    training_readiness_score: int | None = None
    activities: list[dict] = field(default_factory=list)
    recovery_time_remaining_hours: float = 0.0


@dataclass(frozen=True)
class MorningHRV:
    date: date
    rmssd: float
    source: HRVSource
    quality: HRVQuality | None = None


@dataclass(frozen=True)
class UserEvent:
    id: int
    date: date
    event_type: EventType
    value: str | None = None
    parsed_json: dict | None = None
    effective_until: date | None = None


@dataclass(frozen=True)
class Mesocycle:
    id: int
    started_at: date
    current_week: int
    week_type: WeekType


@dataclass(frozen=True)
class EngineInput:
    today: date
    calibration: Calibration
    weekly_plan_today: str | None
    garmin_today: GarminDaily
    morning_hrv: MorningHRV | None
    recent_events: list[UserEvent]
    aggressiveness: Aggressiveness
    now_local: datetime
    bedtime_local: time
    mesocycle: Mesocycle | None = None
    recent_morning_hrvs: list[MorningHRV] = field(default_factory=list)
    recent_garmin_days: list[GarminDaily] = field(default_factory=list)
    garmin_data_status: GarminDataStatus = "fresh"


@dataclass(frozen=True)
class ReadinessBreakdown:
    score: float
    biometric_score: float
    subjective_score: float | None
    components: dict


@dataclass(frozen=True)
class Override:
    session_id: str
    rule: str
    hr_cap: int | None = None
    message: str | None = None


@dataclass(frozen=True)
class Prescription:
    session_id: str
    rule: str
    modifier: str | None = None
