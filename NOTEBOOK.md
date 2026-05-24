# Adaptive Training Agent — Hermes Skill Implementation Spec

**Target implementer:** Claude Opus 4.7 building a Hermes Agent skill
**Owner:** Alessandro
**Goal:** A skill that prescribes daily training adapted to biometric data from Garmin Venu 3, supplemented by Polar H10/Verity Sense morning HRV when present, delivered via Telegram.
**Primary training goal:** General health + body composition.
**Session length budget:** 20–30 min weekday, longer SUP/walk on weekends.
**Decision aggressiveness:** Balanced (default; tunable via `config.yaml`).

---

## 0. How to read this spec

This document is the complete buildable specification. Implement it top-to-bottom. Every numeric threshold, decision rule, schema, and file path here is normative — do not invent alternatives without flagging them.

**Critical implementation principle:** The decision engine is a pure deterministic Python function. Claude (the agent) reads its JSON output and renders communication. Claude does not interpret raw biometric numbers or invent training prescriptions. The rules are reproducible; the rendering is human.

When you are unsure: read the referenced Hermes docs (linked inline), then ask the user. Do not silently change rule thresholds.

---

## 1. Hermes architecture mapping

This system uses three Hermes mechanisms in concert. Read these docs before writing code:

- **[Hermes Architecture overview](https://hermes-agent.nousresearch.com/docs/developer-guide/architecture)** — overall structure, data flow, design principles.
- **[Creating Skills](https://hermes-agent.nousresearch.com/docs/developer-guide/creating-skills)** — SKILL.md format, directory layout, helper scripts, env vars, config keys, `${HERMES_SKILL_DIR}` substitution.
- **[Cron Internals](https://hermes-agent.nousresearch.com/docs/developer-guide/cron-internals)** — schedule formats, skill-backed jobs, **script-backed jobs (the key mechanism)**, delivery targets including Telegram, recursion guard.
- **[Cron Feature Guide](https://hermes-agent.nousresearch.com/docs/user-guide/features/cron)** — user-facing cron setup.
- **[Agent Loop Internals](https://hermes-agent.nousresearch.com/docs/developer-guide/agent-loop)** — how AIAgent runs prompts.
- **[Prompt Assembly](https://hermes-agent.nousresearch.com/docs/developer-guide/prompt-assembly)** — how SKILL.md content is injected.
- **[Session Storage](https://hermes-agent.nousresearch.com/docs/developer-guide/session-storage)** — SQLite session DB (separate from our app DB).
- **[Tools Runtime](https://hermes-agent.nousresearch.com/docs/developer-guide/tools-runtime)** — how `terminal` and `execute_code` tools dispatch.
- **[Telegram messaging adapter](https://hermes-agent.nousresearch.com/docs/user-guide/messaging/)** — Telegram delivery format and MarkdownV2 rendering.

### 1.1 Mechanism mapping

| Need | Hermes mechanism | Where defined |
|---|---|---|
| Trigger morning decision automatically | **Cron job with script + skill** | `cron/jobs.json` + this skill |
| Sync Garmin data before deciding | **Cron job's `script` field** runs Python pre-agent, stdout into prompt | [Script-Backed Jobs](https://hermes-agent.nousresearch.com/docs/developer-guide/cron-internals#script-backed-jobs) |
| Run deterministic rule engine | **`scripts/morning_decision.py`** invoked via `terminal` tool | [Tools Runtime](https://hermes-agent.nousresearch.com/docs/developer-guide/tools-runtime) |
| Persist state across runs | **SQLite DB on minipc**, accessed via skill scripts | Our app, not Hermes session storage |
| Reply via Telegram | Cron `deliver: telegram:<chat_id>` or `origin` | [Cron Delivery Model](https://hermes-agent.nousresearch.com/docs/developer-guide/cron-internals#delivery-model) |
| Handle ad-hoc messages ("I had wine last night") | Skill loaded into normal Telegram chat session, agent calls `log_event.py` | [Creating Skills](https://hermes-agent.nousresearch.com/docs/developer-guide/creating-skills) |
| Reproducibility & audit | Decisions written to SQLite, prompts kept stable | [Design Principles: Prompt stability](https://hermes-agent.nousresearch.com/docs/developer-guide/architecture#design-principles) |

### 1.2 Why script-backed cron is the right primitive

From [Cron Internals → Script-Backed Jobs](https://hermes-agent.nousresearch.com/docs/developer-guide/cron-internals#script-backed-jobs):
> "Jobs can also attach a Python script via the `script` field. The script runs *before* each agent turn, and its stdout is injected into the prompt as context."

This is the cleanest separation: the script computes the prescription deterministically, the agent renders it conversationally. Recursion guard prevents the cron-run agent from creating more cron jobs. Each cron run is a fresh session, so the agent must rely entirely on the injected context — exactly what we want for reproducibility.

---

## 2. Skill directory structure

Place at `~/.hermes/skills/adaptive-training/` (user-local) per [Skill Directory Structure](https://hermes-agent.nousresearch.com/docs/developer-guide/creating-skills#skill-directory-structure):

```
adaptive-training/
├── SKILL.md                       # Master skill — routing + communication template
├── scripts/
│   ├── engine.py                  # Pure deterministic decision engine
│   ├── db.py                      # SQLite access layer
│   ├── garmin_sync.py             # Wraps existing Garmin code; called by cron script
│   ├── morning_decision.py        # Orchestrator: sync + engine + persist + emit JSON
│   ├── cron_morning_script.py     # Script-backed cron entrypoint (stdout → agent context)
│   ├── log_event.py               # User-reported events (alcohol, illness, travel, subjective)
│   ├── log_hrv.py                 # Morning H10 rMSSD entry
│   ├── calibration.py             # Multi-day calibration workflow
│   ├── weekly_intent.py           # Sunday weekly plan generation
│   ├── drift_check.py             # Weekly drift detection
│   ├── status.py                  # On-demand status query
│   └── _shared.py                 # Shared constants, types, validators
├── references/
│   ├── session_library.json       # All session definitions (single source of truth)
│   ├── decision_rules.md          # Human-readable rule documentation (verbatim from §6)
│   ├── calibration_protocol.md    # Step-by-step calibration protocol (verbatim from §5)
│   ├── telegram_rendering.md      # Markdown/voice rendering examples
│   └── garmin_field_mapping.md    # How Garmin JSON fields map to engine inputs
├── tests/
│   ├── test_engine.py             # All rule branches with synthetic inputs
│   ├── test_db.py                 # Schema migrations, idempotent writes
│   └── fixtures/                  # Sample Garmin JSON, sample HRV readings
└── README.md                      # Operator notes (you, future-you)
```

---

## 3. SKILL.md — the master file

Per [SKILL.md Format](https://hermes-agent.nousresearch.com/docs/developer-guide/creating-skills#skillmd-format):

```yaml
---
name: adaptive-training
description: Adaptive daily training prescriptions from Garmin + Polar biometrics. Triggers each morning, hands back today's session calibrated to readiness.
version: 0.1.0
author: Alessandro
license: MIT
platforms: [linux]
metadata:
  hermes:
    tags: [Health, Training, Biometrics, Garmin, Polar, HRV]
    requires_tools: [terminal]
    config:
      - key: adaptive_training.db_path
        description: Absolute path to the SQLite database
        default: "~/.hermes/data/adaptive-training.sqlite"
        prompt: "SQLite DB path for adaptive training"
      - key: adaptive_training.aggressiveness
        description: How to break ties on borderline biometrics (cautious|balanced|aggressive)
        default: "balanced"
        prompt: "Tie-break style (cautious/balanced/aggressive)"
      - key: adaptive_training.telegram_chat_id
        description: Telegram chat ID for morning deliveries
        default: ""
        prompt: "Telegram chat ID (or leave empty to deliver to origin)"
      - key: adaptive_training.timezone
        description: User timezone (IANA)
        default: "Europe/Rome"
        prompt: "Your timezone"
      - key: adaptive_training.morning_cron
        description: Cron expression for morning trigger (default 07:30 daily)
        default: "30 7 * * *"
        prompt: "Morning cron schedule"
required_environment_variables:
  - name: GARMIN_USERNAME
    prompt: "Garmin Connect email"
    required_for: "Garmin data sync"
  - name: GARMIN_PASSWORD
    prompt: "Garmin Connect password"
    help: "Stored in ~/.hermes/.env, never shown to model"
    required_for: "Garmin data sync"
---
```

**Body of SKILL.md** (the routing logic the LLM follows; keep tight, push detail to scripts):

```markdown
# Adaptive Training

A deterministic daily training prescriber driven by Garmin Venu 3 + Polar H10/Verity Sense data.

## When to Use

Load this skill when:

1. **Morning briefing** — cron triggers with morning script (the engine emits JSON in stdout). Render that JSON as a Telegram message per `references/telegram_rendering.md`. **Do not recompute or override** the prescription.
2. **User asks "what should I do today" / "today's session" / "morning"** outside of cron — run `${HERMES_SKILL_DIR}/scripts/morning_decision.py` and render.
3. **User reports an event** — alcohol, illness, travel, subjective state, missed measurement — run `${HERMES_SKILL_DIR}/scripts/log_event.py` with the parsed event, then re-run `morning_decision.py` and re-render.
4. **User reports a morning H10 rMSSD** — run `${HERMES_SKILL_DIR}/scripts/log_hrv.py <value>` then re-run `morning_decision.py`.
5. **User asks "why"** — read `daily_decisions.components_json` for today's date and render the breakdown.
6. **User asks "this week" / "weekly plan"** — run `${HERMES_SKILL_DIR}/scripts/weekly_intent.py` (read-only by default).
7. **Calibration time** — engine flags `calibration_due=true` OR user says "calibrate" — run `${HERMES_SKILL_DIR}/scripts/calibration.py --start` and follow its guided prompts.

## Quick Reference

| Trigger | Script | Notes |
|---|---|---|
| Morning cron | `cron_morning_script.py` | Already runs as cron script; agent only renders |
| Manual "today" | `morning_decision.py` | Outputs JSON; render as markdown/voice |
| Log alcohol/illness/travel | `log_event.py --type <t> --value "<text>"` | Then re-run morning_decision |
| Log subjective state | `log_event.py --type subjective --value "<text>"` | Maps to score 15–95 |
| Log morning HRV | `log_hrv.py <rmssd_ms>` | From H10 + HRV4Training |
| Weekly plan | `weekly_intent.py` | Read-only unless `--regenerate` |
| Drift check | `drift_check.py` | Reports drift signals |
| Status query | `status.py` | Snapshot of current state |
| Calibration | `calibration.py --start | --record | --finalize` | Multi-day flow |

## Procedure

### Morning rendering procedure

When invoked with morning context (cron stdout already injected, or you ran `morning_decision.py`):

1. Parse the JSON output from the script. Schema in §7.2 below.
2. Render per `references/telegram_rendering.md`. Default style:
   - One short paragraph (2–3 sentences).
   - **Bold** the session name.
   - State readiness score and the dominant signal.
   - Include timing constraint if present.
3. If `warnings[]` is non-empty, append warnings as a short bulleted line.
4. If user sent voice, reply with voice (shorter, no markdown).
5. **Do not** add nutrition/sleep/supplement advice unless asked.
6. **Do not** override the prescription. If the user pushes back, log a subjective event and re-run the engine.

### Event handling procedure

If user says something like:
- "I had wine last night" → `log_event.py --type alcohol --value "wine, last night"`
- "I'm sick" / "I have a fever" → `log_event.py --type illness --value "<details>"`
- "I'm traveling to Tokyo" → `log_event.py --type travel --value "<destination>, timezone delta"`
- "feeling drained" → `log_event.py --type subjective --value "drained"`
- "feeling great" → `log_event.py --type subjective --value "great"`

After logging, always re-run `morning_decision.py` and inform the user briefly of the new prescription.

### Calibration procedure

See `references/calibration_protocol.md`. Multi-day flow:
1. Day 0: `calibration.py --start` (initializes 7-day baseline window).
2. Days 0–6: each morning `log_hrv.py <rmssd>` (Polar H10 + HRV4Training).
3. Day 7: `calibration.py --record-hr-max <hr_max>` after the max HR test.
4. Day 8: `calibration.py --record-hr-aet <hr_aet>` after the DFA-α1 treadmill session.
5. `calibration.py --finalize` writes the new `calibration` row, computes zones, sets `next_due_at = today + 35 days`.

## Pitfalls

- **Never** invent a session not in `session_library.json`. The engine selects; you render.
- **Never** rewrite the readiness score. If the user disputes it, log a subjective event.
- The `hrv_weekly_avg` Garmin field is mislabeled (mapped from `avgSpO2Value`). Engine ignores it; you should too.
- If morning H10 reading absent, the engine falls back to Garmin overnight HRV. Don't ask the user to take a reading — they may have skipped intentionally.
- Telegram MarkdownV2 escapes: `.`, `-`, `(`, `)`, `!` must be escaped. The skill output script handles this; don't double-escape.
- The cron run is a fresh session with no history. The injected stdout from `cron_morning_script.py` is all you have.

## Verification

- Engine JSON validates against `references/engine_output.schema.json`.
- After rendering, the message should be ≤ 3 sentences for the default case.
- For "why" queries, the components table should sum (weighted) to the reported readiness score ±1.
```

---

## 4. Data layer — SQLite schema

DB path from `config.yaml` (`adaptive_training.db_path`), default `~/.hermes/data/adaptive-training.sqlite`. All writes idempotent; use `INSERT OR REPLACE` keyed on natural keys (dates).

```sql
PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS calibration (
  id                    INTEGER PRIMARY KEY AUTOINCREMENT,
  calibrated_at         DATE NOT NULL,
  next_due_at           DATE NOT NULL,
  rmssd_baseline_mean   REAL NOT NULL,
  rmssd_baseline_sd     REAL NOT NULL,
  rhr_baseline          INTEGER NOT NULL,
  hr_max                INTEGER NOT NULL,
  hr_aet                INTEGER NOT NULL,    -- aerobic threshold HR from DFA-α1 session
  zones_json            TEXT NOT NULL,        -- {Z1_max, Z2_min, Z2_max, Z4_min, Z4_max, Z5_min}
  source_notes          TEXT,
  superseded_at         TIMESTAMP DEFAULT NULL
);
CREATE INDEX IF NOT EXISTS idx_calibration_active ON calibration(superseded_at, calibrated_at);

CREATE TABLE IF NOT EXISTS garmin_daily (
  date         DATE PRIMARY KEY,
  raw_json     TEXT NOT NULL,
  synced_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS morning_hrv (
  date         DATE PRIMARY KEY,
  rmssd        REAL NOT NULL,
  source       TEXT NOT NULL CHECK(source IN ('h10','verity_sense','garmin_overnight','manual')),
  quality      TEXT CHECK(quality IN ('good','fair','poor')),
  recorded_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS mesocycle (
  id                INTEGER PRIMARY KEY AUTOINCREMENT,
  started_at        DATE NOT NULL,
  current_week      INTEGER NOT NULL CHECK(current_week BETWEEN 1 AND 4),
  week_type         TEXT NOT NULL CHECK(week_type IN ('build','build','push','deload')),
  closed_at         TIMESTAMP DEFAULT NULL
);

CREATE TABLE IF NOT EXISTS weekly_plans (
  week_start        DATE PRIMARY KEY,
  sessions_json     TEXT NOT NULL,  -- {mon:..., tue:..., wed:..., thu:..., fri:..., sat:..., sun:...}
  mesocycle_id      INTEGER REFERENCES mesocycle(id),
  generated_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS daily_decisions (
  date                  DATE PRIMARY KEY,
  planned_session       TEXT,
  prescribed_session    TEXT NOT NULL,
  readiness_score       REAL NOT NULL,
  components_json       TEXT NOT NULL,
  rule_triggered        TEXT NOT NULL,
  warnings_json         TEXT,           -- []
  executed              BOOLEAN DEFAULT NULL,   -- filled later when activity detected
  next_morning_delta    REAL DEFAULT NULL,      -- HRV delta the day after (drift signal)
  notes                 TEXT,
  decided_at            TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS user_events (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  date          DATE NOT NULL,
  event_type    TEXT NOT NULL CHECK(event_type IN
                   ('alcohol','illness','travel','subjective','missed_measurement','injury','other')),
  value         TEXT,        -- free text
  parsed_json   TEXT,        -- structured parse (e.g. {subjective_score:30})
  effective_until DATE,      -- e.g. illness until normal mornings return
  created_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_events_date ON user_events(date, event_type);

CREATE TABLE IF NOT EXISTS drift_state (
  id                INTEGER PRIMARY KEY AUTOINCREMENT,
  checked_at        TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  signal_name       TEXT NOT NULL,    -- 'hrv_response_excess'|'z2_hr_drift'|'bb_recovery_slope'
  window_days       INTEGER NOT NULL,
  value             REAL NOT NULL,
  threshold         REAL NOT NULL,
  breached          BOOLEAN NOT NULL,
  action_suggested  TEXT
);

CREATE TABLE IF NOT EXISTS activity_log (
  -- mirror of Garmin activities[] for sessions completed; used by drift detection
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  date          DATE NOT NULL,
  activity_type TEXT,
  duration_sec  INTEGER,
  avg_hr        INTEGER,
  max_hr        INTEGER,
  distance_m    REAL,
  raw_json      TEXT
);
CREATE INDEX IF NOT EXISTS idx_activity_date ON activity_log(date);
```

**Migrations:** Use a `schema_migrations` table with integer version; `db.py` runs forward-only migrations on startup. Never destructive in v1.

---

## 5. Calibration protocol — exact procedure

This belongs in `references/calibration_protocol.md` verbatim. Implemented by `calibration.py`.

### 5.1 Session A — Resting baseline (7 consecutive mornings)

**Equipment:** Polar H10 (preferred) or Polar Verity Sense + HRV4Training app on phone.
**When:** First thing on waking. Before phone, coffee, bathroom, movement. Same posture every day (seated upright, feet flat).
**How:**
1. Strap on H10 (wet electrodes lightly).
2. Open HRV4Training → Measure → 2 minutes.
3. Record rMSSD and signal quality (good/fair/poor).
4. Run `log_hrv.py <rmssd> --quality <q> --source h10`.

**Acceptance:** ≥5 of 7 readings flagged "good". If <5, extend to 10 days. If still <5, suspect strap fit issue.

**Outputs:** `rmssd_baseline_mean` = mean of good readings; `rmssd_baseline_sd` = sd; `rhr_baseline` = mean of those 7 mornings' Garmin `resting_hr`.

### 5.2 Session B — Max HR test (one session)

**Equipment:** Treadmill (flat, no incline available), Polar Verity Sense paired to Venu 3.

**Protocol (speed-only variant — adapted to flat treadmill):**
1. 5 min easy walk warm-up (~5 km/h).
2. 5 min progressive jog: start at a comfortable easy jog and add +0.5 km/h each minute.
3. 3 min hard sustained run at the fastest pace you can hold (RPE 9/10).
4. 30 s all-out finish — push to the highest speed you can stay safe at.
5. Record peak HR shown on Venu 3 AND from Polar.

**Output:** `HR_max` = max(peak_test, 208 − 0.7×age). Use higher value; the formula is a floor.

**Safety:**
- If you cannot safely sprint on the treadmill (handrails too close, belt too slow to ramp, joint pain), skip the 30s sprint and use `208 − 0.7×age`. The system will be slightly conservative.
- If you have any cardiovascular condition or are >50 with no recent activity, use the formula. The cost of underestimating HR_max is small (your Z4/Z5 will be slightly low); the cost of pushing too hard once is large.
- Without incline, joint-friendly all-out testing is harder. **Outdoor hill sprints or stairs** are a better alternative if available — record peak HR from the Polar on either.

### 5.3 Session C — Aerobic threshold (DFA-α1)

**Equipment:** Treadmill, Polar H10 (ECG required for DFA-α1, Verity Sense not sufficient), HRV Logger app.

**Background reading** (cite in your implementation comments):
- [HRV-based aerobic threshold estimation guide — Marco Altini](https://medium.com/@altini_marco/hrv-based-aerobic-threshold-estimation-for-endurance-athletes-a-practical-guide-8c1d744beae8)
- [Frontiers paper — Real-Time DFA-α1 estimation of AeT](https://www.frontiersin.org/journals/sports-and-active-living/articles/10.3389/fspor.2021.668812/full)
- [Validation against lactate threshold in elite triathletes](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC8875480/)

**Protocol (speed-only, flat treadmill):**
1. Pair H10 to HRV Logger. Settings: artifact correction = "Workout"; computation window = 2 minutes.
2. 5 min Z1 warm-up walk (~5 km/h).
3. 5-minute stages, each at progressively higher speed. **Smaller speed increments are better here than HR-max testing — aim for +0.3–0.5 km/h per stage** so you have 5–7 usable stages spanning the AeT crossover. Example progression: 6.0 → 6.5 → 7.0 → 7.5 → 8.0 → 8.5 → 9.0 km/h.
4. Watch DFA-α1 on phone. Continue until α1 drops stably below 0.5 OR you cannot sustain conversation in full sentences.
5. Identify the stage where α1 was in the band **0.75–0.85**. Record the average HR during that stage as `HR_AeT`.

**Note on no-incline limitation:** Without incline, you progress purely by speed. This means the AeT crossover happens at a specific running pace rather than a walk-pace + grade combination. Be honest about your running form — if your speed is approaching a pace where form breaks down, that's a separate ceiling unrelated to aerobic threshold. Stop and use the highest stage where form was still clean.

**Output:** `HR_AeT` = HR at the AeT crossover. This is your true Zone 2 ceiling.

**Sanity check:** `HR_AeT` should fall roughly in 70–82% of `HR_max`. Outside that range, suspect bad DFA reading — re-test.

### 5.4 Zone derivation (computed)

```python
zones = {
    "Z1_max":  round(HR_AeT * 0.85),                # recovery / cool-down
    "Z2_min":  round(HR_AeT * 0.85) + 1,
    "Z2_max":  HR_AeT,                              # aerobic; 80% target
    # gap (Z3, "the dead zone") deliberately unused
    "Z4_min":  round(HR_max * 0.90),                # threshold / 4×4 work
    "Z4_max":  round(HR_max * 0.95),
    "Z5_min":  round(HR_max * 0.95) + 1,            # VO2max / Tabata work
}
```

### 5.5 Re-calibration cadence

- **Scheduled:** every 35 days (5 weeks).
- **Early triggers** (any one):
  - Average HR during Z2 sessions > Z2_max for 7 consecutive sessions → fitness improved.
  - Average HR during Z2 sessions < Z2_min − 5 for 7 sessions → de-conditioning.
  - 14-day rolling rMSSD baseline shifts >15% from `rmssd_baseline_mean`.
  - Coming off a deload week is an ideal time (low load, accurate baseline).
- **Engine emits `calibration_due: true` when triggered.** Agent reminds, doesn't force.

---

## 6. Decision engine — complete rule set

Pure function in `engine.py`. **No I/O. No randomness. Same inputs → same outputs.**

### 6.1 Input contract

```python
@dataclass
class EngineInput:
    today: date
    calibration: Calibration              # see §4 schema
    weekly_plan_today: str | None         # session_id from weekly_plans.sessions_json
    garmin_today: GarminDaily             # from §7.1
    garmin_yesterday: GarminDaily | None
    morning_hrv: MorningHRV | None        # H10 reading if present
    recent_events: list[UserEvent]        # last 7 days
    aggressiveness: Literal['cautious','balanced','aggressive']
    now_local: datetime                   # for timing constraints
    bedtime_local: time                   # default 23:00, configurable
```

### 6.2 Garmin field mapping (input adapter)

From the user's Garmin JSON schema:

| Engine input | Garmin field | Notes |
|---|---|---|
| `rmssd_today` | `morning_hrv.rmssd` (preferred) OR `hrv_last_night` (fallback) | Source preference: h10 > verity_sense > garmin_overnight |
| `rmssd_7day` | rolling mean of last 7 `morning_hrv.rmssd` OR `hrv_last_5_nights` | Use whichever has data |
| `sleep_score` | `sleep_score` | Direct |
| `sleep_hours` | `sleep_seconds / 3600` | |
| `body_battery_wake` | `body_battery_highest` (proxy for wake value) | Best available proxy |
| `rhr_today` | `resting_hr` | |
| `garmin_hrv_status` | `hrv_status` | Categorical sanity check only |
| `recovery_time_remaining_hours` | derived from `training_readiness_score` if present, else 0 | |
| `acute_load` | from Garmin (not in current schema — leave nullable) | |
| **IGNORE** | `hrv_weekly_avg` | Mislabeled (avgSpO2Value), do not use |

### 6.3 Readiness score computation

5 weighted signals → 0–100 score.

```python
def compute_readiness(inp: EngineInput) -> ReadinessBreakdown:
    cal = inp.calibration

    # --- Signal 1: HRV vs baseline (weight 30) ---
    rmssd = inp.morning_hrv.rmssd if inp.morning_hrv else inp.garmin_today.hrv_last_night
    baseline_7d = compute_rmssd_7day_avg(inp)  # see §6.4
    if rmssd is None or baseline_7d is None:
        hrv_points = 60  # neutral default when missing
        hrv_pct = None
    else:
        hrv_pct = (baseline_7d / cal.rmssd_baseline_mean) * 100
        if hrv_pct < 85:   hrv_points = 30
        elif hrv_pct < 95: hrv_points = 60
        elif hrv_pct <= 105: hrv_points = 100
        else: hrv_points = 110  # supercompensation

    # --- Signal 2: Sleep quality (weight 25) ---
    sleep = inp.garmin_today.sleep_score or 60
    sleep_points = sleep
    if sleep < 60:
        sleep_points = sleep * 0.7  # penalty for very poor sleep

    # --- Signal 3: Body Battery on wake (weight 20) ---
    bb = inp.garmin_today.body_battery_highest or 60
    if bb < 40:    bb_points = 20
    elif bb < 60:  bb_points = 50
    elif bb < 75:  bb_points = 80
    else:          bb_points = 100

    # --- Signal 4: Recovery time (weight 15) ---
    rt = inp.garmin_today.recovery_time_remaining_hours or 0
    rt_points = max(20, 100 - (rt * 4))

    # --- Signal 5: RHR vs baseline (weight 10) ---
    rhr = inp.garmin_today.resting_hr or cal.rhr_baseline
    rhr_delta = rhr - cal.rhr_baseline
    if rhr_delta > 7:    rhr_points = 30
    elif rhr_delta > 4:  rhr_points = 60
    else:                rhr_points = 100

    biometric_readiness = (
        0.30 * hrv_points +
        0.25 * sleep_points +
        0.20 * bb_points +
        0.15 * rt_points +
        0.10 * rhr_points
    )

    # --- Subjective override (if user logged one today) ---
    subj = find_subjective_event_today(inp.recent_events, inp.today)
    if subj is not None:
        final_score = 0.5 * biometric_readiness + 0.5 * subj.score
    else:
        final_score = biometric_readiness

    return ReadinessBreakdown(
        score=round(final_score, 1),
        biometric_score=round(biometric_readiness, 1),
        subjective_score=subj.score if subj else None,
        components={
            "hrv": {"value": rmssd, "baseline_7d": baseline_7d, "pct": hrv_pct, "points": hrv_points},
            "sleep": {"score": sleep, "points": sleep_points},
            "body_battery": {"value": bb, "points": bb_points},
            "recovery_time": {"hours": rt, "points": rt_points},
            "rhr": {"value": rhr, "baseline": cal.rhr_baseline, "delta": rhr_delta, "points": rhr_points},
        }
    )
```

### 6.4 rMSSD 7-day average computation

Prefer H10 readings when present (>4 of last 7 days). Otherwise fall back to Garmin `hrv_last_5_nights`. Document choice in `components_json` under `hrv.source`.

### 6.5 Subjective input mapping

```python
SUBJECTIVE_MAP = [
    # (regex pattern, score, label)
    (r"\b(great|amazing|strong|energized)\b", 95, "feeling great"),
    (r"\b(fine|normal|ok|okay|good)\b", 75, "feeling normal"),
    (r"\b(tired|sluggish|meh)\b", 55, "tired but okay"),
    (r"\b(drained|exhausted|sick|stressed|burnt)\b", 30, "drained"),
    (r"\b(hangover|terrible|awful|wrecked)\b", 15, "very poor"),
]
```

The `log_event.py --type subjective` script runs this matcher and writes the score to `parsed_json`.

### 6.6 Hard overrides (bypass readiness score)

Check in this order. First match wins.

```python
def hard_overrides(inp: EngineInput) -> Override | None:
    cal = inp.calibration

    # 1. Illness — active until 2 consecutive normal mornings
    if has_active_illness(inp.recent_events, inp.today):
        return Override("rest", rule="hard_override_illness",
                        message="Active illness logged. Rest until two normal mornings.")

    # 2. Alcohol last night
    if logged_alcohol_yesterday(inp.recent_events, inp.today):
        return Override("z2_capped", rule="hard_override_alcohol",
                        hr_cap=int(cal.hr_aet * 0.90),
                        message="Alcohol last night — Z2 only, capped HR.")

    # 3. Travel day 1 in new timezone
    if is_first_day_in_new_tz(inp.recent_events, inp.today):
        return Override("recovery_walk", rule="hard_override_travel_day1")

    # 4. Two consecutive days HRV < 85% baseline
    if hrv_below_85_for_n_days(inp, n=2):
        return Override("rest", rule="hard_override_hrv_chronic_low")

    # 5. RHR > baseline + 10 for 2 days
    if rhr_elevated_for_n_days(inp, threshold=10, n=2):
        return Override("rest", rule="hard_override_rhr_elevated",
                        message="RHR elevated 2 days. Check for illness.")

    # 6. Sleep < 5h
    if (inp.garmin_today.sleep_seconds or 0) < 5 * 3600:
        return Override("z2_only", rule="hard_override_severe_sleep_deficit")

    # 7. Missed morning measurement AND Garmin HRV not balanced
    if inp.morning_hrv is None and inp.garmin_today.hrv_status not in ("BALANCED", None):
        return Override("z2_only", rule="hard_override_unverifiable_recovery")

    return None
```

### 6.7 Decision matrix (when no hard override)

```python
def select_prescription(planned: str, readiness: float, inp: EngineInput) -> Prescription:
    threshold_adjust = {"cautious": +5, "balanced": 0, "aggressive": -5}[inp.aggressiveness]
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
            return Prescription(planned, modifier="reduce_intervals",
                                rule="moderate_readiness_hiit_capped")
        return Prescription(planned, rule="normal_execute")

    if readiness >= t50:
        if is_hiit:
            return Prescription("Z2_treadmill_30", rule="downgrade_hiit_to_z2")
        if is_strength:
            return Prescription(planned, modifier="reduce_load_20pct",
                                rule="reduce_strength_load")
        if is_z2:
            return Prescription(planned, modifier="cap_low_z2",
                                rule="cap_z2_intensity")
        return Prescription(planned, rule="normal_execute")

    if readiness >= t35:
        return Prescription("Recovery_walk", rule="downgrade_to_walk")

    return Prescription("Rest", rule="rest_low_readiness")
```

### 6.8 Calibration drift flag

```python
def needs_calibration(inp: EngineInput) -> bool:
    cal = inp.calibration
    # Scheduled
    if inp.today >= cal.next_due_at:
        return True
    # 14-day rMSSD shift > 15%
    rmssd_14d = compute_rmssd_window_avg(inp, days=14)
    if rmssd_14d and abs(rmssd_14d - cal.rmssd_baseline_mean) / cal.rmssd_baseline_mean > 0.15:
        return True
    # Z2 HR drift signal triggered
    if drift_check_z2_hr_outside_zone(inp, sessions=7):
        return True
    return False
```

### 6.9 Mesocycle modifier (week 4 = deload)

If `mesocycle.current_week == 4`, **after** selecting the session, the engine downgrades:
- HIIT → Z2 (same duration)
- Strength → strength at −30% load
- Z2 → Z2 at lower duration (cap 20 min)
- Recovery_walk → unchanged
- Rest → unchanged

This is applied **after** the readiness matrix, never overriding a hard override.

### 6.10 Timing constraint

If `inp.now_local.hour >= bedtime_local.hour - 3` AND prescription includes HIIT/strength:
- Add warning: `"Late in the day for HIIT — finish 3h before bed or swap to Z2."`
- Do not auto-swap. Let the user decide.

---

## 7. Engine I/O contract

### 7.1 Input — Garmin daily (subset of user's schema)

The engine consumes the user's existing JSON schema (full version stored verbatim in `references/garmin_field_mapping.md`). Critical fields:

```typescript
{
  date: string,                    // YYYY-MM-DD
  resting_hr: number | null,
  sleep_score: number | null,
  sleep_seconds: number | null,
  body_battery_highest: number | null,
  body_battery_lowest: number | null,
  hrv_last_night: number | null,
  hrv_last_5_nights: number | null,
  hrv_status: "BALANCED" | "LOW" | "UNBALANCED" | null,
  training_readiness_score: number | null,    // Garmin's own composite (cross-check)
  activities: Activity[]
  // hrv_weekly_avg — IGNORE, mislabeled
}
```

### 7.2 Output — Engine JSON (the contract)

Persisted to `daily_decisions` AND emitted on stdout for the cron agent.

```json
{
  "date": "2026-05-24",
  "prescription": {
    "session_id": "HIIT_4x4_short",
    "name": "4×4 short HIIT",
    "duration_min": 23,
    "structure": "5min Z1 → 3×[4min Z4 / 2min Z1] → 4min Z1",
    "target_zones": {
      "Z1": [60, 120],
      "Z4": [169, 178]
    },
    "equipment": ["tapis_roulant", "polar_verity_sense"],
    "modifier": null,
    "timing_constraint": "Finish before 20:00"
  },
  "readiness": {
    "score": 78.0,
    "biometric_score": 78.0,
    "subjective_score": null,
    "components": {
      "hrv": {"value": 49, "baseline_7d": 51, "baseline_cal": 52, "pct": 98.1, "points": 100, "source": "h10"},
      "sleep": {"score": 82, "points": 82},
      "body_battery": {"value": 80, "points": 100},
      "recovery_time": {"hours": 6, "points": 76},
      "rhr": {"value": 55, "baseline": 56, "delta": -1, "points": 100}
    }
  },
  "rule_triggered": "normal_execute",
  "deviations_from_plan": null,
  "communication_hints": {
    "tone": "neutral_confident",
    "lead_signal": "all_systems_normal",
    "warnings": []
  },
  "warnings": [],
  "mesocycle": {"week": 2, "type": "build"},
  "calibration_due": false,
  "next_calibration_at": "2026-06-28",
  "engine_version": "0.1.0"
}
```

### 7.3 JSON Schema file

Store as `references/engine_output.schema.json` (Draft-07). The skill should validate engine output against this in tests.

---

## 8. Session library

Single source of truth: `references/session_library.json`. Engine loads this on init.

```json
{
  "Z2_treadmill_30": {
    "name": "Zone 2 treadmill",
    "duration_min": 30,
    "structure": "5min Z1 → 20min Z2 → 5min Z1",
    "target_zones_from_calibration": ["Z1", "Z2"],
    "equipment": ["tapis_roulant", "polar_verity_sense"],
    "category": "z2",
    "stimulus": "aerobic_base"
  },
  "Z2_treadmill_20": {
    "name": "Zone 2 short",
    "duration_min": 20,
    "structure": "3min Z1 → 14min Z2 → 3min Z1",
    "target_zones_from_calibration": ["Z1", "Z2"],
    "equipment": ["tapis_roulant", "polar_verity_sense"],
    "category": "z2",
    "stimulus": "aerobic_base_short"
  },
  "HIIT_4x4_short": {
    "name": "4×4 short HIIT",
    "duration_min": 23,
    "structure": "5min Z1 warm-up → 3×[4min Z4 / 2min Z1] → 4min Z1 cool-down",
    "execution_notes": "Treadmill-friendly because 4-minute work and 2-minute recovery give the belt time to change speed safely. Find your Z4 pace empirically — start at the pace where your HR hits Z4_min within ~60s of the work interval and adjust.",
    "target_zones_from_calibration": ["Z1", "Z4"],
    "equipment": ["tapis_roulant", "polar_verity_sense"],
    "category": "hiit",
    "stimulus": "vo2max",
    "evidence_refs": [
      "https://peakvo2trainer.com/blog/norwegian-4x4-protocol/",
      "https://link.springer.com/article/10.1007/s12576-019-00676-7"
    ]
  },
  "HIIT_tabata_2cycle": {
    "name": "Tabata 2-cycle (floor)",
    "duration_min": 20,
    "structure": "5min Z1 warm-up → [8×(20s all-out / 10s rest)] → 90s rest → [8×(20s all-out / 10s rest)] → 5min cool-down",
    "movement_options": [
      "rope skipping (preferred — rope already owned)",
      "burpees",
      "jumping jacks + high knees alternating rounds",
      "kettlebell swings if 10kg available"
    ],
    "movement_selection_rule": "Pick ONE movement, do it for both cycles. Alternate weekly across the list.",
    "target_zones_from_calibration": ["Z5"],
    "equipment": ["rope", "polar_verity_sense"],
    "category": "hiit",
    "stimulus": "anaerobic_aerobic",
    "treadmill_note": "Not done on treadmill — belt cannot accelerate/decelerate in 10s windows safely.",
    "evidence_refs": [
      "https://www.nature.com/articles/s41598-025-13526-x"
    ]
  },
  "HIIT_40_20": {
    "name": "40/20 intervals (floor)",
    "duration_min": 22,
    "structure": "5min Z1 warm-up → [12×(40s hard / 20s easy)] → 5min cool-down",
    "movement_options": [
      "rope skipping fast / slow alternation",
      "high knees / march in place",
      "kettlebell swings / breath reset"
    ],
    "movement_selection_rule": "Pick ONE movement for the whole session.",
    "target_zones_from_calibration": ["Z5"],
    "equipment": ["rope", "polar_verity_sense"],
    "category": "hiit",
    "stimulus": "vo2max",
    "treadmill_note": "Not done on treadmill — belt cannot accelerate/decelerate in the 20s recovery windows."
  },
  "Strength_A_upper": {
    "name": "Strength A (upper + core)",
    "duration_min": 25,
    "structure": "5min mobility → 3 rounds of [push-ups ×10, bar row ×10, KB press ×8 each side, plank 30s] → 2min stretch",
    "equipment": ["bar_6kg", "dumbbells_1_10kg", "rope"],
    "category": "strength",
    "stimulus": "upper_body"
  },
  "Strength_B_lower": {
    "name": "Strength B (lower + core)",
    "duration_min": 25,
    "structure": "5min mobility → 3 rounds of [goblet squat ×12, Romanian deadlift bar ×10, lunge ×10 each, glute bridge ×15] → 2min stretch",
    "equipment": ["bar_6kg", "dumbbells_1_10kg"],
    "category": "strength",
    "stimulus": "lower_body"
  },
  "SUP_long_Z2": {
    "name": "SUP long Zone 2",
    "duration_min": 75,
    "structure": "Free paddle, target avg HR in Z2",
    "target_zones_from_calibration": ["Z2"],
    "equipment": ["sup", "polar_verity_sense"],
    "category": "z2",
    "stimulus": "long_aerobic"
  },
  "Recovery_walk": {
    "name": "Recovery walk",
    "duration_min": 25,
    "structure": "Easy walk, HR in Z1",
    "target_zones_from_calibration": ["Z1"],
    "equipment": [],
    "category": "recovery",
    "stimulus": "recovery"
  },
  "Rest": {
    "name": "Rest day",
    "duration_min": 0,
    "structure": "Mobility / stretching if desired",
    "equipment": [],
    "category": "rest",
    "stimulus": "rest"
  }
}
```

---

## 9. Weekly intent generator

`weekly_intent.py` runs each Sunday (cron) or on demand.

### 9.1 Default template (build week)

```
Mon: Strength_A_upper
Tue: Z2_treadmill_30
Wed: Rest             (acts as buffer; engine may upgrade to Z2 if readiness high)
Thu: HIIT_4x4_short  (alternate weekly with HIIT_tabata_2cycle and HIIT_40_20)
Fri: Strength_B_lower
Sat: SUP_long_Z2     (weather permitting; fall back to Z2_treadmill_30)
Sun: Rest
```

### 9.2 Mesocycle progression

```
Week 1: build      (default template)
Week 2: build      (engine allowed to add +5 min to Z2 if readiness ≥80 trending)
Week 3: push       (HIIT rotation switches to harder variant: Tabata or 40/20)
Week 4: deload     (all HIIT → Z2, strength −30%, Sat session capped at 45 min)
```

Then re-calibration window opens (next Monday or whenever user can do Session C).

### 9.3 HIIT rotation logic

Sequential across weeks: `HIIT_4x4_short` → `HIIT_40_20` → `HIIT_tabata_2cycle` → repeat.

### 9.4 Saturday weather/SUP guard

If weather data not available, engine doesn't try to fetch it. The Saturday session in the plan is `SUP_long_Z2`; user can manually swap by saying "no SUP today" → engine substitutes `Z2_treadmill_30`.

---

## 10. Drift detection

`drift_check.py` runs every Sunday before `weekly_intent.py`, writes to `drift_state`.

### 10.1 Signals

```python
def check_hrv_response_excess(window_days=14) -> DriftSignal:
    # For each HIIT/strength session in window, find next-morning rMSSD delta
    # Expected drop: HIIT 10–20%, strength 5–10%, Z2 ≤5%
    # If observed drop exceeds expected by >5 pp on average → flag
    ...

def check_z2_hr_drift(sessions=7) -> DriftSignal:
    # Average HR during Z2 sessions vs Z2_max
    # Below Z2_max by >5 bpm AND duration sustained → fitness improved
    # Above Z2_max consistently → de-conditioning or sick
    ...

def check_body_battery_recovery_slope(window_days=14) -> DriftSignal:
    # Overnight Body Battery delta (lowest yesterday → highest today) after HIIT days
    # Compute slope of slope over time
    # Negative trend → accumulating fatigue
    ...
```

### 10.2 Action

If any signal breaches:
- Write to `drift_state` with `action_suggested`.
- On next morning brief, agent appends a one-line note: *"Z2 HR running 6 bpm low for 2 weeks — recalibration suggested."*
- Agent does **not** auto-trigger calibration; user decides.

---

## 11. Cron configuration

### 11.1 Morning brief — recurring cron

Created via `hermes cron create`:

```yaml
name: "Adaptive training morning brief"
schedule:
  kind: cron
  expr: "30 7 * * *"            # 07:30 daily local time
skills: ["adaptive-training"]
script: "${HERMES_SKILL_DIR}/scripts/cron_morning_script.py"
deliver: "telegram:<chat_id>"   # or "origin"
prompt: |
  The script above has just emitted today's training prescription as JSON.
  Render it for the user as a brief Telegram message per references/telegram_rendering.md.
  Be concise: 2-3 sentences. Bold the session name. State the readiness score and the dominant signal.
  Do not recompute. Do not add nutrition or sleep advice. Do not invent sessions.
```

Reference: [Cron Internals — Job Storage](https://hermes-agent.nousresearch.com/docs/developer-guide/cron-internals#job-storage) for the full JSON shape; [Skill-Backed Jobs](https://hermes-agent.nousresearch.com/docs/developer-guide/cron-internals#skill-backed-jobs) and [Script-Backed Jobs](https://hermes-agent.nousresearch.com/docs/developer-guide/cron-internals#script-backed-jobs) for the script+skill pattern.

### 11.2 What `cron_morning_script.py` does (stdout → agent context)

```python
#!/usr/bin/env python3
"""
Runs BEFORE the agent. Its stdout is injected into the agent's prompt as context.
See https://hermes-agent.nousresearch.com/docs/developer-guide/cron-internals#script-backed-jobs
"""
import sys, json
from pathlib import Path

# Add skill scripts to path
SKILL_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL_DIR / "scripts"))

from garmin_sync import sync_today
from morning_decision import decide

def main():
    # 1. Pull latest Garmin data into SQLite
    sync_today()  # idempotent, logs sync_at

    # 2. Compute today's decision (writes to daily_decisions)
    result = decide()  # returns dict matching §7.2

    # 3. Emit as a structured block the agent can find
    print("=== ENGINE_OUTPUT_BEGIN ===")
    print(json.dumps(result, indent=2, default=str))
    print("=== ENGINE_OUTPUT_END ===")

if __name__ == "__main__":
    main()
```

The agent prompt then instructs Claude to find the block between markers and render it.

### 11.3 Sunday weekly planner — recurring cron

```yaml
name: "Adaptive training weekly intent"
schedule:
  kind: cron
  expr: "0 19 * * 0"   # Sunday 19:00 — recap day, plan next week
skills: ["adaptive-training"]
script: "${HERMES_SKILL_DIR}/scripts/cron_weekly_script.py"
deliver: "telegram:<chat_id>"
prompt: |
  The script has computed next week's intent and run drift checks.
  Summarize for the user: each day's planned session, deload status if applicable,
  and any drift signals.
```

### 11.4 Manual triggers

User says any of:
- "what should I do today" / "morning" / "today" → agent runs `morning_decision.py`, renders.
- "weekly plan" / "this week" → agent runs `weekly_intent.py`, renders.
- "calibrate" / "let's calibrate" → agent runs `calibration.py --start`.
- "I had wine" / "I'm sick" / "feeling drained" → agent runs `log_event.py`, re-runs morning decision.
- "rMSSD 48" / "morning HRV 48" → agent runs `log_hrv.py 48`, re-runs morning decision.

---

## 12. Telegram rendering rules

Store full examples in `references/telegram_rendering.md`. Summary:

### 12.1 Default morning message (text)

```
Today: **HIIT 4×4 short**, ~23 min on the treadmill.
Readiness 78 — sleep solid (82), HRV at baseline. Finish before 20:00.
```

### 12.2 Downgrade message

```
Pulling back today: **Zone 2 30 min** instead of the planned HIIT.
Readiness 58 — HRV dropped 12% below baseline, that's the main reason.
```

### 12.3 Rest day

```
**Rest day**. Readiness 32 — two days of low HRV plus sleep under 6h.
Mobility/stretching if you want, but no training today.
```

### 12.4 "Why" expansion

```
Readiness 78 breakdown:
• HRV 49ms (baseline 52, 98%) → 100 pts × 30% = 30
• Sleep score 82 → 82 pts × 25% = 20.5
• Body Battery 80 → 100 pts × 20% = 20
• Recovery time 6h → 76 pts × 15% = 11.4
• RHR 55 (baseline 56) → 100 pts × 10% = 10
**Total: 78.0**
```

### 12.5 Voice mode

When user sent voice, agent replies with voice:
- 1 short sentence with the prescription.
- 1 sentence with readiness + dominant signal.
- 1 sentence with timing constraint if present.
- No tables, no bullets, no markdown.

### 12.6 MarkdownV2 escaping

Telegram MarkdownV2 requires escaping `_`, `*`, `[`, `]`, `(`, `)`, `~`, `` ` ``, `>`, `#`, `+`, `-`, `=`, `|`, `{`, `}`, `.`, `!`. The rendering helper in `scripts/_shared.py` should provide `tg_escape(s: str) -> str`. Agent does **not** double-escape.

Reference: [Telegram messaging adapter docs](https://hermes-agent.nousresearch.com/docs/user-guide/messaging/).

---

## 13. Build order (concrete milestones)

**Milestone 0 — Bootstrap (1 session)**
- Create directory structure
- `db.py` with schema and migrations
- `_shared.py` with types, constants, telegram escaping
- Stub `engine.py` with input/output types
- `tests/test_db.py` passing

**Milestone 1 — Engine MVP (1 session)**
- Implement `engine.compute_readiness()` per §6.3
- Implement `engine.select_prescription()` per §6.7
- Implement `engine.hard_overrides()` per §6.6
- `session_library.json` complete
- `tests/test_engine.py` covering every rule branch with synthetic inputs
- Output validates against `engine_output.schema.json`

**Milestone 2 — Garmin adapter + manual orchestrator (1 session)**
- `garmin_sync.py` wraps user's existing code; writes `garmin_daily`
- `morning_decision.py` orchestrator: load calibration, load events, build EngineInput, call engine, persist, return JSON
- CLI: `python scripts/morning_decision.py` should produce valid JSON

**Milestone 3 — Skill wiring (1 session)**
- `SKILL.md` per §3
- `cron_morning_script.py` per §11.2
- Register cron job per §11.1
- First end-to-end run: cron fires, agent posts Telegram message

**Milestone 4 — Events + manual triggers (1 session)**
- `log_event.py` with parsers for alcohol/illness/travel/subjective
- `log_hrv.py` for morning rMSSD
- Test conversational flow: "I had wine" → event logged → decision adjusted

**Milestone 5 — Calibration flow (1–2 sessions)**
- `calibration.py --start | --record-hr-max | --record-hr-aet | --finalize`
- 7-day baseline collection workflow
- Updates `calibration` table
- Engine consumes new constants

**Milestone 6 — Weekly intent + mesocycle (1 session)**
- `weekly_intent.py` generates 7-session plan
- `mesocycle` tracking + deload week logic
- Sunday cron job

**Milestone 7 — Drift detection (1 session)**
- `drift_check.py` with 3 signals
- Sunday integration
- Agent surfaces drift signals in weekly recap

**Milestone 8 — Hardening (ongoing)**
- Robust error handling around Garmin sync failures (offline days)
- Schema migration discipline
- Logs and audit trail in `~/.hermes/data/adaptive-training.log`

---

## 14. Testing strategy

### 14.1 Engine unit tests

Every branch of §6 must have a synthetic fixture. Suggested table-driven tests:

```python
@pytest.mark.parametrize("fixture", [
    "fixtures/normal_morning_hiit_green.json",
    "fixtures/borderline_readiness_64_hiit.json",
    "fixtures/low_hrv_2_days_rest.json",
    "fixtures/alcohol_last_night.json",
    "fixtures/illness_active.json",
    "fixtures/travel_day_1.json",
    "fixtures/missed_h10_garmin_balanced.json",
    "fixtures/missed_h10_garmin_low.json",
    "fixtures/deload_week_hiit_planned.json",
    "fixtures/calibration_overdue.json",
    "fixtures/supercompensation_hrv_110pct.json",
    # ...
])
def test_engine_branches(fixture):
    inp = load_fixture(fixture)
    out = engine.decide(inp)
    validate_against_schema(out)
    assert out["rule_triggered"] == fixture_expected_rule(fixture)
```

### 14.2 Determinism test

Same input → byte-identical output JSON (modulo timestamps). Run twice, diff.

### 14.3 Schema validation

Every emitted JSON validates against `engine_output.schema.json`.

### 14.4 Skill activation test

Per [Creating Skills → Test It](https://hermes-agent.nousresearch.com/docs/developer-guide/creating-skills#test-it):
```bash
hermes chat --toolsets skills -q "Use the adaptive-training skill to tell me what to do today"
```

---

## 15. Operational notes

### 15.1 Profile isolation

Per [Architecture → Design Principles](https://hermes-agent.nousresearch.com/docs/developer-guide/architecture#design-principles): each Hermes profile has its own `HERMES_HOME`. If you run multiple profiles (e.g., personal vs experimental), the DB path in `config.yaml` must be profile-specific or shared deliberately.

### 15.2 Env vars and secrets

`GARMIN_USERNAME` / `GARMIN_PASSWORD` declared in SKILL.md `required_environment_variables`. They're stored in `~/.hermes/.env` and auto-passed to sandboxed `terminal` calls. Per [Secure Setup on Load](https://hermes-agent.nousresearch.com/docs/developer-guide/creating-skills#secure-setup-on-load), Hermes never exposes the raw secret to the model.

### 15.3 Database location

`adaptive_training.db_path` defaults to `~/.hermes/data/adaptive-training.sqlite`. Backup nightly via a separate cron job or cron-script. WAL mode means safe concurrent reads while a sync writes.

### 15.4 Time zones

All `date` columns store local date (user's timezone from `adaptive_training.timezone`). Timestamps stored UTC. Conversion in `_shared.py`.

### 15.5 Failure modes

| Failure | Behavior |
|---|---|
| Garmin sync fails (network/auth) | Use yesterday's data + warning; if also unavailable, default to Z2 |
| No calibration row | Skill responds: "Need to calibrate first — say 'calibrate' to start" |
| DB locked | Retry with backoff; if still locked after 3 attempts, log and skip silently in cron |
| Invalid engine output (schema fail) | Don't deliver to Telegram; log error; surface on next CLI interaction |
| Cron tick missed | Hermes scheduler catches up on next tick per [Scheduler Runtime](https://hermes-agent.nousresearch.com/docs/developer-guide/cron-internals#scheduler-runtime) |

### 15.6 Recursion guard

Per [Cron Internals — Recursion Guard](https://hermes-agent.nousresearch.com/docs/developer-guide/cron-internals#recursion-guard): the `cronjob` toolset is disabled inside cron runs. Our morning rendering does not need to create more cron jobs, so this is irrelevant for the morning flow but worth knowing if you add admin commands later.

### 15.7 Treadmill limitations (Alessandro's setup)

The user's treadmill has **no incline adjustment**. The session library and calibration protocol reflect this:

- **Z2 / Z4 work** (Norwegian 4×4, Z2 sessions): treadmill is fine. Pace is the only variable. Find Z4 pace empirically once, store it as a per-session note in `daily_decisions.notes`.
- **Tabata / 40-20** (sub-30s intervals): **never on the treadmill** — belt acceleration/deceleration cannot match the work/rest windows safely. Use floor movements (rope, burpees, jumping jacks, KB swings).
- **HR_max test**: speed-only progression with running, not steep walking. If the user can't safely sprint on the belt, use the age formula floor.
- **DFA-α1 session**: speed-only stages with smaller increments (+0.3–0.5 km/h per stage) to capture the AeT crossover with enough resolution.

If the equipment changes (stepper, hill access, new treadmill with incline), revisit §5.2, §5.3, and the affected session library entries in §8.

---

## 16. Scope boundaries — do not add in v1

These are deliberately excluded to keep the signal clean. Resist scope creep.

- Nutrition tracking, protein targets, meal logging
- Sleep coaching (hygiene tips, wind-down routines)
- Supplements
- Mental-health journaling
- Weight loss goal tracking
- Long-term periodization beyond mesocycles
- Calendar integration / auto-scheduling sessions in time slots
- Workout export to Garmin Connect (could be v2)
- Multi-user support

If you build these, build them as separate skills sharing the DB.

---

## 17. External references (consolidated)

### 17.1 Hermes Agent docs

- [Hermes Architecture](https://hermes-agent.nousresearch.com/docs/developer-guide/architecture) — system overview, data flow, design principles
- [Creating Skills](https://hermes-agent.nousresearch.com/docs/developer-guide/creating-skills) — SKILL.md format, directory structure, env vars, config, scripts
- [Cron Internals](https://hermes-agent.nousresearch.com/docs/developer-guide/cron-internals) — job storage, scheduler, skill-backed, script-backed, delivery
- [Cron Feature Guide](https://hermes-agent.nousresearch.com/docs/user-guide/features/cron) — user-facing cron usage
- [Agent Loop Internals](https://hermes-agent.nousresearch.com/docs/developer-guide/agent-loop) — AIAgent execution loop
- [Prompt Assembly](https://hermes-agent.nousresearch.com/docs/developer-guide/prompt-assembly) — system prompt construction
- [Tools Runtime](https://hermes-agent.nousresearch.com/docs/developer-guide/tools-runtime) — tool registry, dispatch, environments
- [Session Storage](https://hermes-agent.nousresearch.com/docs/developer-guide/session-storage) — SQLite session storage
- [Adding Tools](https://hermes-agent.nousresearch.com/docs/developer-guide/adding-tools) — when to write a tool instead of a skill
- [Plugin LLM Access](https://hermes-agent.nousresearch.com/docs/developer-guide/plugin-llm-access) — calling LLM from inside scripts if needed
- [Reference: CLI commands](https://hermes-agent.nousresearch.com/docs/reference/cli-commands) — `hermes cron`, `hermes skills`, `hermes config`
- [Messaging platforms overview](https://hermes-agent.nousresearch.com/docs/user-guide/messaging/) — Telegram adapter
- [GitHub repo](https://github.com/NousResearch/hermes-agent) — source code
- [Skills Hub](https://agentskills.io) — published skill examples

### 17.2 Training science evidence base

**Tabata protocol & volume**
- [Tabata training: one of the most energetically effective HIIT methods (Tabata, J Physiol Sci 2019)](https://link.springer.com/article/10.1007/s12576-019-00676-7)
- [Two Tabata cycles per session maximize fat oxidation (Cheng et al., Sci Rep 2025)](https://www.nature.com/articles/s41598-025-13526-x)
- [Tabata-style HIIT cardiometabolic health (PMC 2023)](https://pmc.ncbi.nlm.nih.gov/articles/PMC10008870/)
- [Running vs calisthenics Tabata (J Strength Cond Res 2025)](https://www.researchgate.net/publication/392205791)

**Norwegian 4×4 & VO2max**
- [Norwegian 4×4 protocol guide (peakvo2trainer)](https://peakvo2trainer.com/blog/norwegian-4x4-protocol/)
- [VLamax & polarized vs HIIT (INSCYD)](https://inscyd.com/article/hiit-vs-norwegian-4x4/)
- [Norwegian 4×4 vs Tabata comparison (norwegian4x4.com)](https://norwegian4x4.com/posts/comparative-analysis-hiit-protocols-norwegian-4x4-vs-tabata)

**Polarized 80/20 training**
- [Polarized training intensity distribution systematic review (PMC 2024)](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC11679080/)
- [Stöggl & Sperlich — polarized vs threshold (Front Physiol 2014)](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC3912323/)
- [Training distribution meta-analysis cyclists (ScienceDirect 2024)](https://www.sciencedirect.com/science/article/pii/S1440244024005966)

**HRV & DFA-α1**
- [HRV-based AeT estimation guide — Marco Altini](https://medium.com/@altini_marco/hrv-based-aerobic-threshold-estimation-for-endurance-athletes-a-practical-guide-8c1d744beae8)
- [DFA-α1 real-time field application (Frontiers 2021)](https://www.frontiersin.org/journals/sports-and-active-living/articles/10.3389/fspor.2021.668812/full)
- [DFA-α1 vs lactate threshold in elite triathletes (PMC)](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC8875480/)
- [HRV during training (PezCycling)](https://pezcyclingnews.com/toolbox/how-to-use-heart-rate-variability-during-training/)
- [Polar H10 review for HRV (myhrv.com)](https://www.myhrv.com/posts/polar-h10-review)
- [HRV sensor validation — Altini](https://marcoaltini.substack.com/p/recommended-sensors-for-heart-rate)
- [HRV for daily training decisions (Roadman Cycling)](https://roadmancycling.com/blog/cycling-hrv-training-guide)

**HRV & HIIT interactions**
- [Whole-body HIIT effects on HRV (PMC 2021)](https://pmc.ncbi.nlm.nih.gov/articles/PMC8689198/)
- [HIIT vs MICT on HRV (PMC)](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC6069078/)
- [Sex differences in HRV after HIIT (PMC 2024)](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC10875700/)

**HIIT & sleep**
- [Exercise and sleep narrative review (Int J Sport Studies Health 2024)](https://journals.kmanpub.com/index.php/Intjssh/article/download/2747/3900/10485)
- [MICT vs HIIT on sleep quality (IJERPH 2026)](https://www.mdpi.com/1660-4601/23/2/202)
- [HIIT in OSA — sleep quality (ScienceDirect 2024)](https://www.sciencedirect.com/science/article/abs/pii/S1389945724003241)
- [Optimal exercise dose for sleep — meta-analysis (Front Psychol 2024)](https://www.frontiersin.org/journals/psychology/articles/10.3389/fpsyg.2024.1466277/full)

**Recovery between HIIT sessions**
- [24h vs 48h recovery from Tabata bodyweight HIIT (WKU)](https://digitalcommons.wku.edu/ijesab/vol2/iss14/82)

**Nutrient timing (for context, not in v1 scope)**
- [Peri-exercise protein timing (Front Nutr 2024)](https://www.frontiersin.org/journals/nutrition/articles/10.3389/fnut.2024.1397090/full)
- [Pre/post supplementation HIRT + HIIT (Front Nutr 2022)](https://www.frontiersin.org/journals/nutrition/articles/10.3389/fnut.2022.1016310/full)

**Garmin metric interpretation**
- [Garmin Body Battery interpretation (Data Driven Athlete)](https://www.datadrivenathlete.org/blog/garmin-body-battery-guide)
- [Garmin Training Readiness score (the5krunner)](https://the5krunner.com/garmin-features/training/training-readiness/)
- [Garmin training load explained (shoulditrain.com)](https://www.shoulditrain.com/blog/garmin-training-load-explained)
- [Recovery Time on Garmin (Garmin Wiki)](https://wiki.garminrumors.com/index.php?title=Recovery_Time)

---

## 18. Open implementation questions (answer before milestone 0)

1. **Garmin sync code already exists** — confirm its function signatures and that it returns the schema in §1. If different fields are produced, update the field mapping in §6.2.
2. **HRV4Training export path** — does the app export to CSV/JSON the skill can read, or will rMSSD always be input manually via `log_hrv.py`? The latter is simpler for v1.
3. **Telegram chat ID** — get it once via `@userinfobot`, set in `adaptive_training.telegram_chat_id`.
4. **Mesocycle start date** — the first calibration finalize sets `mesocycle.started_at = today`. Confirm this is acceptable.
5. **Bedtime** — needed for timing constraint. Default 23:00 — confirm or override in `adaptive_training.bedtime`.
6. **HR_max safety variant** — confirm whether you want to do the all-out sprint or use the formula floor.

Resolve these in a short pre-build conversation, then proceed to Milestone 0.

---

## 19. Versioning & changelog

This spec is **v0.2.0**. The implementation should track its own version in `_shared.py::VERSION` and stamp `engine_version` in every output.

**v0.2.0 changelog (from v0.1.0):**
- Session library: Tabata and 40/20 moved off the treadmill to floor-based movements (rope, burpees, KB swings). Reason: user's treadmill cannot change incline AND cannot accelerate/decelerate fast enough for sub-30s intervals.
- Calibration §5.2 and §5.3: switched to speed-only progressions for HR_max test and DFA-α1 session.
- Added §15.7 documenting equipment constraints.

Any change to thresholds in §6, signal weights in §6.3, or override priority in §6.6 is a minor-version bump. Any schema change in §4 is a major-version bump and requires a forward migration.

---

*End of spec. Build top-down. When in doubt, read the linked Hermes doc, then ask.*
