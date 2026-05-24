---
name: adaptive-training
description: "Use when the user asks about today's training, reports health events (alcohol, illness, travel, subjective state), logs morning HRV, asks for weekly plan, or needs calibration. Adaptive daily training prescriptions from Garmin + Polar biometrics."
version: 0.1.0
author: Alessandro Annini
license: MIT
metadata:
  hermes:
    tags: [Health, Training, Biometrics, Garmin, Polar, HRV, Body Battery]
    related_skills: [garmin-connect]
---

# Adaptive Training

Deterministic daily training prescriber driven by Garmin Venu 3 + Polar H10/Verity Sense data. Lives at `/projects/hermes-trainer/`.

## Setup

### Install

```bash
cd /projects/hermes-trainer
uv sync
```

### Configure

```bash
cd /projects/hermes-trainer
cp config.yaml.example config.yaml
# Edit config.yaml: paths, timezone, aggressiveness, bedtime, telegram_chat_id
```

Garmin credentials in `~/.hermes/.env` (shared with garmin-connect skill):

```
GARMIN_EMAIL=<garmin email>
GARMIN_PASSWORD=<garmin password>
```

### First run

Initialize the database:

```bash
cd /projects/hermes-trainer && uv run hermes-trainer status
```

## Usage

```bash
cd /projects/hermes-trainer

# Morning decision (today)
uv run hermes-trainer morning

# Morning decision (specific date)
uv run hermes-trainer morning 2026-05-24

# Log user event
uv run hermes-trainer log-event --type alcohol --value "wine, 2 glasses"
uv run hermes-trainer log-event --type illness --value "cold, fever"
uv run hermes-trainer log-event --type travel --value "Tokyo, +7h"
uv run hermes-trainer log-event --type subjective --value "drained"

# Log morning HRV (Polar H10 rMSSD)
uv run hermes-trainer log-hrv 48.5
uv run hermes-trainer log-hrv 48.5 --source h10 --quality good

# Weekly plan
uv run hermes-trainer weekly

# Status
uv run hermes-trainer status

# Calibration
uv run hermes-trainer calibrate --start
uv run hermes-trainer calibrate --status
uv run hermes-trainer calibrate --record-hr-max 186 --age 40
uv run hermes-trainer calibrate --record-hr-aet 148 --hr-max 186
uv run hermes-trainer calibrate --finalize --hr-max 186 --hr-aet 148

# Drift check
uv run hermes-trainer drift
```

## When to use this skill

1. **Morning briefing** -- cron triggers with morning script, or user asks "what should I do today" / "today's session" / "morning". Run `hermes-trainer morning` and render the JSON output as a Telegram message: one short paragraph (2-3 sentences), bold the session name, state readiness score and the dominant signal.

2. **User reports an event** -- alcohol, illness, travel, subjective state, missed measurement. Run `hermes-trainer log-event` with parsed args, then re-run `hermes-trainer morning` and inform the user of the new prescription.

3. **User reports morning HRV** -- "rMSSD 48" / "morning HRV 48". Run `hermes-trainer log-hrv <value>`, then re-run `hermes-trainer morning`.

4. **User asks "why"** -- read the components from the morning decision output and render the breakdown table.

5. **User asks "this week" / "weekly plan"** -- run `hermes-trainer weekly`.

6. **Calibration** -- engine flags `calibration_due=true` OR user says "calibrate". Run `hermes-trainer calibrate --start` and follow the guided prompts.

## Morning rendering rules

- One short paragraph (2-3 sentences)
- Bold the session name
- State readiness score and the dominant signal
- Include timing constraint if present
- If warnings[] is non-empty, append as a short bulleted line
- If user sent voice, reply with voice (shorter, no markdown)
- Do NOT add nutrition/sleep/supplement advice unless asked
- Do NOT override the prescription. If the user pushes back, log a subjective event and re-run

## Event handling

If user says something like:
- "I had wine last night" -> `hermes-trainer log-event --type alcohol --value "wine, last night"`
- "I'm sick" / "I have a fever" -> `hermes-trainer log-event --type illness --value "<details>"`
- "I'm traveling to Tokyo" -> `hermes-trainer log-event --type travel --value "<destination>"`
- "feeling drained" -> `hermes-trainer log-event --type subjective --value "drained"`
- "feeling great" -> `hermes-trainer log-event --type subjective --value "great"`

After logging, always re-run `hermes-trainer morning` and inform the user of the new prescription.

## Common Pitfalls

1. **No calibration** -- if the engine returns `error: no_calibration`, tell the user to calibrate first
2. **Garmin sync failures** -- the adapter retries via subprocess. If still missing, uses yesterday's data
3. **Never invent sessions** -- the engine selects from session_library.json. You render, not prescribe
4. **Never rewrite the readiness score** -- if the user disputes it, log a subjective event
5. **Telegram escaping** -- the output scripts handle MarkdownV2 escaping. Don't double-escape

## Cron

### Morning brief (daily 07:30)

```bash
cd /projects/hermes-trainer && uv run hermes-trainer-cron
```

### Sunday weekly plan (19:00)

```bash
cd /projects/hermes-trainer && uv run hermes-trainer weekly --regenerate
```

## Project Structure

```
hermes-trainer/
├── pyproject.toml
├── config.yaml.example
├── hermes/
│   └── skill/
│       └── SKILL.md
└── src/
    └── hermes_trainer/
        ├── cli.py              # CLI entry point (hermes-trainer command)
        ├── cron_morning.py     # cron entry point (hermes-trainer-cron)
        ├── engine.py           # pure deterministic decision engine
        ├── db.py               # SQLite schema + queries
        ├── garmin_adapter.py   # reads garmin-sync DB (read-only)
        ├── morning_decision.py # orchestrator
        ├── log_event.py        # user event logging
        ├── log_hrv.py          # morning HRV entry
        ├── calibration.py      # multi-day calibration flow
        ├── weekly_intent.py    # weekly plan generator
        ├── drift_check.py      # drift detection signals
        └── references/
            ├── session_library.json
            ├── engine_output.schema.json
            ├── calibration_protocol.md
            ├── decision_rules.md
            ├── garmin_field_mapping.md
            └── telegram_rendering.md
```
