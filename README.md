# Adaptive Training Agent

Deterministic daily training prescriptions driven by Garmin Venu 3 + Polar H10/Verity Sense biometric data. Built as a Hermes Agent skill.

## What it does

Every morning, the system:

1. Syncs the latest Garmin data (sleep, HRV, Body Battery, RHR, recovery time)
2. Computes a readiness score (0-100) from 5 weighted biometric signals
3. Checks hard override conditions (illness, alcohol, travel, chronic low HRV)
4. Selects a training prescription from the session library, adjusting for readiness
5. Applies mesocycle/deload modifiers and timing constraints
6. Delivers a brief Telegram message via Hermes cron

The decision engine is a pure deterministic function. Same inputs always produce the same output. The LLM (Hermes agent) only renders the result as natural language.

## Setup

### Prerequisites

- Hermes Agent installed on a Linux mini PC
- Garmin Venu 3 syncing to Garmin Connect
- Polar H10 or Verity Sense for morning HRV (optional but recommended)
- [garmin-sync](https://github.com/AlessandroAnnini/garmin-sync) installed at `/projects/garmin-sync/`

### Install

```bash
git clone <repo> /projects/hermes-trainer
cd /projects/hermes-trainer
uv sync
```

### Configure

```bash
cp config.yaml.example config.yaml
# Edit config.yaml with your values (paths, timezone, aggressiveness, etc.)
```

Garmin credentials go in `~/.hermes/.env` (shared with garmin-sync). Any `config.yaml` value can be overridden via env vars (see `.env.example` for the mapping).

### Initialize

```bash
uv run hermes-trainer status
```

### Install the Hermes skill

```bash
mkdir -p ~/.hermes/skills/health/adaptive-training
cp hermes/skill/SKILL.md ~/.hermes/skills/health/adaptive-training/
```

## Usage

```bash
uv run hermes-trainer morning              # today's prescription
uv run hermes-trainer morning 2026-05-24   # specific date
uv run hermes-trainer log-hrv 48.5         # log morning HRV
uv run hermes-trainer log-event --type alcohol --value "wine"
uv run hermes-trainer weekly               # weekly plan
uv run hermes-trainer calibrate --start    # start calibration
uv run hermes-trainer status               # current state
uv run hermes-trainer drift                # drift detection
```

## Architecture

```
garmin-sync                      hermes-trainer
+-----------------+              +------------------+
| Garmin API      |              | garmin_adapter   |
| -> garmin.db    |--read-only-->| morning_decision |
+-----------------+              | engine (pure fn) |
                                 | -> SQLite DB     |
                                 +------------------+
                                        |
                                 hermes-trainer-cron
                                        |
                                 Hermes Agent -> Telegram
```

## Calibration

Three-stage process:

1. **Session A:** 7 mornings of rMSSD readings (Polar H10 + HRV4Training)
2. **Session B:** Max HR test on treadmill
3. **Session C:** Aerobic threshold via DFA-a1

See `references/calibration_protocol.md` for the full protocol.

## Session library

| ID                 | Name                      | Duration | Category |
| ------------------ | ------------------------- | -------- | -------- |
| Z2_treadmill_30    | Zone 2 treadmill          | 30 min   | z2       |
| Z2_treadmill_20    | Zone 2 short              | 20 min   | z2       |
| HIIT_4x4_short     | 4x4 short HIIT            | 23 min   | hiit     |
| HIIT_tabata_2cycle | Tabata 2-cycle (floor)    | 20 min   | hiit     |
| HIIT_40_20         | 40/20 intervals (floor)   | 22 min   | hiit     |
| Strength_A_upper   | Strength A (upper + core) | 25 min   | strength |
| Strength_B_lower   | Strength B (lower + core) | 25 min   | strength |
| SUP_long_Z2        | SUP long Zone 2           | 75 min   | z2       |
| Recovery_walk      | Recovery walk             | 25 min   | recovery |
| Rest               | Rest day                  | 0 min    | rest     |

## Project Structure

```
hermes-trainer/
├── pyproject.toml
├── config.yaml.example
├── .env.example
├── README.md
├── hermes/
│   └── skill/
│       └── SKILL.md
├── src/
│   └── hermes_trainer/
│       ├── __init__.py
│       ├── _shared.py          # types, config, utilities
│       ├── cli.py              # CLI entry point (hermes-trainer command)
│       ├── cron_morning.py     # cron entry point (hermes-trainer-cron command)
│       ├── db.py               # SQLite schema + queries
│       ├── engine.py           # pure deterministic decision engine
│       ├── garmin_adapter.py   # reads garmin-sync DB (read-only)
│       ├── morning_decision.py # orchestrator
│       ├── log_event.py        # user event logging
│       ├── log_hrv.py          # morning HRV entry
│       ├── calibration.py      # multi-day calibration flow
│       ├── weekly_intent.py    # weekly plan generator
│       ├── drift_check.py      # drift detection signals
│       ├── status.py           # system status snapshot
│       └── references/
│           ├── session_library.json
│           ├── engine_output.schema.json
│           ├── calibration_protocol.md
│           ├── decision_rules.md
│           ├── garmin_field_mapping.md
│           └── telegram_rendering.md
├── tests/
│   ├── test_db.py
│   └── test_engine.py
└── data/
    └── adaptive-training.sqlite
```

## Tests

```bash
uv run pytest tests/ -v
```

## License

MIT
