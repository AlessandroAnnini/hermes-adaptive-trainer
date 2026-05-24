# Hermes Agent — Guida per sviluppare Skill + App

## Chi sei e cosa fai

Stai sviluppando un progetto Python che verrà usato da **Hermes Agent** — un agente AI autonomo che gira su un mini PC Linux. Il progetto sarà versionato su GitHub così Hermes potrà clonarlo, usarlo, e anche committare bugfix o miglioramenti.

Il progetto ha **due deliverable**:

1. **L'applicazione** — script Python che fa il lavoro vero
2. **La skill Hermes** — un file SKILL.md con istruzioni precise per l'agente su come installare, configurare e usare l'applicazione

---

## Struttura del repo

```
my-tool/
├── README.md                # documentazione per umani
├── requirements.txt         # dipendenze Python (una per riga)
├── .env.example             # template variabili d'ambiente (senza valori reali)
├── .gitignore               # include .env, __pycache__/, *.log, data/
├── main.py                  # entry point principale
├── config.py                # costanti, configurazione
├── client.py                # wrapper per API/servizi esterni
├── ...                      # altri moduli Python
├── data/                    # dati runtime (SQLite, cache) — gitignored
└── hermes/
    └── skill/
        ├── SKILL.md          # la skill Hermes (il file più importante)
        └── references/       # (opzionale) documentazione aggiuntiva
```

---

## SKILL.md — Formato e Regole

Questo è il file che Hermes legge per sapere come usare l'applicazione. Deve essere **preciso e operativo** — non documentazione generica, ma istruzioni eseguibili.

### Frontmatter YAML (obbligatorio)

```yaml
---
name: my-tool-name # lowercase, solo hyphens, max 64 caratteri
description: 'Use when <trigger condition>. <one-line di cosa fa>.'
version: 1.0.0
author: Alessandro Annini
license: MIT
metadata:
  hermes:
    tags: [tag1, tag2, tag3]
    related_skills: [] # nomi di altre skill Hermes correlate
---
```

**Regole frontmatter:**

- Il file DEVE iniziare con `---` come primi 3 bytes (nessuna riga vuota prima)
- Chiude con `\n---\n` prima del body markdown
- `name` e `description` sono obbligatori
- `description` ≤ 1024 caratteri, deve iniziare con "Use when..."
- File totale ≤ 100.000 caratteri (target ideale: 8-15K)

### Struttura del body

````markdown
# Nome Tool

## Overview

Cosa fa e perché esiste. 1-2 paragrafi.

## Setup

### Prerequisiti

- Dipendenze di sistema, API da abilitare, account necessari

### Installazione

Comandi ESATTI per installare. Esempio:

```bash
cd /projects/my-tool
uv pip install --python ~/.hermes/hermes-agent/venv/bin/python -r requirements.txt
```
````

### Configurazione

Variabili d'ambiente necessarie. Riferimento al .env.example.
Come ottenere le credenziali (link diretti alle console, passi precisi).

## Usage

Comandi esatti da terminale per ogni operazione supportata:

```bash
PYTHON=~/.hermes/hermes-agent/venv/bin/python

# Operazione base
$PYTHON /projects/my-tool/main.py

# Con opzioni
$PYTHON /projects/my-tool/main.py --dry-run
$PYTHON /projects/my-tool/main.py --date 2026-05-20
```

## Cron (se applicabile)

Schedule consigliato, formato crontab, e cosa fa ogni run.

## Output

Cosa si aspetta l'utente come output. Formato report, dove viene salvato.

## Common Pitfalls

1. **Problema specifico** — come risolverlo
2. **Altro problema** — workaround

## Project Structure

```
my-tool/
├── main.py          # entry: cosa fa
├── client.py        # API wrapper
├── config.py        # costanti
└── data/
    └── store.db     # SQLite (creato al primo run)
```

```

---

## Regole critiche

### Configurazione via .env
- **MAI hardcodare segreti** (API key, token, password) nel codice
- Ogni segreto va in `.env` (che è gitignored)
- Il repo include `.env.example` con le chiavi e commenti, senza valori:
```

# API key per il servizio X (ottieni da https://...)

SERVICE_API_KEY=

# Opzionale: override della porta

SERVICE_PORT=8080

````
- Nel codice Python, carica così:
```python
import os

# Carica .env globale Hermes (per chiavi condivise come ANTHROPIC_API_KEY)
def _load_env(path):
    if os.path.exists(path):
        with open(path) as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip())

_load_env(os.path.expanduser("~/.hermes/.env"))
# Carica .env locale del progetto (override per config specifica)
_proj_env = os.path.join(os.path.dirname(__file__), ".env")
if os.path.exists(_proj_env):
    with open(_proj_env) as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ[k.strip()] = v.strip()  # override, non setdefault
````

### Comandi nella skill

- **Sempre comandi esatti**, copia-incolla. Hermes li esegue letteralmente
- **Path assoluti** — il progetto sarà clonato in `/projects/<nome>/`
- **Python interpreter** — usa sempre `~/.hermes/hermes-agent/venv/bin/python`
- **Installazione pacchetti** — `uv pip install --python ~/.hermes/hermes-agent/venv/bin/python <pkg>`
- Non usare `pip install` diretto (non c'è pip nel venv, solo uv)

### Qualità del codice

- Ogni modulo ha un docstring che spiega cosa fa
- Gestione errori con messaggi chiari (non stack trace criptici)
- Logging con timestamp in un file `.log` nella directory del progetto
- Se usa SQLite, il DB va in `data/` (gitignored)
- `main.py` supporta `--dry-run` dove ha senso
- Output pensato per Telegram (markdown semplice, emoji, no tabelle pipe)

---

## Environment Hermes (per contesto)

L'agente Hermes gira su:

- **Host**: Intel N100, Ubuntu 26.04
- **Python**: 3.11.15 in `~/.hermes/hermes-agent/venv/`
- **System Python**: 3.14 (externally managed, NON usare)
- **Package manager**: `uv` (in `~/.local/bin/uv`)
- **Progetti**: clonati in `/projects/`
- **Config globale**: `~/.hermes/.env` (API key condivise)
- **Google OAuth**: token in `~/.hermes/google_token.json`
  - Scope disponibili: Gmail (read/send/modify), Calendar, Drive, Contacts, Sheets, Docs
- **Telegram**: canale primario di comunicazione — output formattato per Telegram
- **Cron**: Hermes ha un sistema cron interno per job schedulati

---

## Esempio di riferimento: Gmail Classifier

Progetto funzionante che segue questo pattern:

**Struttura app** (`/projects/gmail-classifier/`):

```
├── main.py            # entry: --bulk, --dry-run
├── config.py          # label taxonomy, costanti
├── gmail_client.py    # Google API wrapper (batch operations)
├── rules.py           # L2: classificazione keyword/regex
├── classifier.py      # L3: classificazione LLM (Claude Haiku)
└── classifier.log     # log di ogni run
```

**Skill** (`~/.hermes/skills/email/gmail-classifier/SKILL.md`):

- Documenta setup, usage, pitfalls
- Comandi esatti con path assoluti
- Riferimento a `.env` per API key

**Cron**: ogni domenica alle 9:30 CEST, processa email degli ultimi 8 giorni non ancora classificate.

**Pattern chiave**:

- Carica `~/.hermes/.env` per ANTHROPIC_API_KEY
- Carica `.env` locale per config progetto-specifica
- Output formattato per Telegram (emoji, bold, no tabelle)
- `--dry-run` per testare senza applicare modifiche
- Log su file locale + stdout per il report

---

## Checklist pre-commit

- [ ] `.env.example` presente con tutte le variabili documentate
- [ ] `.gitignore` include: `.env`, `__pycache__/`, `*.log`, `data/`
- [ ] `requirements.txt` con tutte le dipendenze
- [ ] `README.md` per umani
- [ ] `hermes/skill/SKILL.md` valido (frontmatter + body)
- [ ] Nessun segreto nel codice o nella history git
- [ ] `main.py` funziona standalone da terminale
- [ ] Output leggibile su Telegram (markdown, emoji, no pipe tables)

---

## Workflow post-sviluppo

Una volta pushato su GitHub, l'utente dirà a Hermes:

1. `git clone <repo>` → `/projects/<nome>/`
2. Installa dipendenze con uv
3. Configura `.env` con le credenziali necessarie
4. Copia `hermes/skill/SKILL.md` → `~/.hermes/skills/<category>/<nome>/`
5. (Opzionale) Crea cron job per esecuzione schedulata

Hermes può anche committare modifiche e pusharle — il repo deve avere il remote configurato via SSH (chiave ed25519 già registrata su GitHub).

---

## Esempio completo di riferimento: Garmin Sync

Questo è un progetto reale e funzionante che puoi usare come template. Sincronizza dati salute/fitness da Garmin Connect, li salva in SQLite, e genera report giornalieri per Telegram.

### Struttura progetto

```
garmin-sync/
├── main.py              # entry point: sync date, print report
├── garmin_client.py     # autenticazione + fetch dati da Garmin API
├── storage.py           # persistenza SQLite
├── report.py            # generazione report Telegram-friendly
├── setup_login.py       # helper per il primo login con MFA
├── requirements.txt     # garminconnect
├── .env.example         # GARMIN_EMAIL, GARMIN_PASSWORD
├── .gitignore           # .env, __pycache__/, *.log, data/
└── data/
    └── garmin.db        # SQLite store (gitignored, creato al primo run)
```

### .env.example

```
# Garmin Connect credentials
GARMIN_EMAIL=
GARMIN_PASSWORD=
```

### requirements.txt

```
garminconnect
```

### main.py — Entry point

```python
#!/usr/bin/env python3
"""
Garmin Daily Sync — Main entry point.

Usage:
  python main.py              # sync yesterday + print report
  python main.py 2026-05-20   # sync specific date
  python main.py --today      # sync today (dati potrebbero essere incompleti)
  python main.py --force      # force re-sync (ignore cache)
"""

import sys
import os
from datetime import date, timedelta

HERMES_HOME = os.environ.get("HERMES_HOME", os.path.expanduser("~/.hermes"))
os.environ.setdefault("HERMES_HOME", HERMES_HOME)

# Load .env
_env_file = os.path.join(HERMES_HOME, ".env")
if os.path.exists(_env_file):
    with open(_env_file) as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())

from garmin_client import GarminData
from storage import save, load
from report import generate_report


def sync_date(target_date: date) -> str:
    d = target_date.isoformat()

    # Check if already synced today
    existing = load(d)
    if existing and "--force" not in sys.argv:
        print(f"[cache] Data for {d} already in DB, using cached.")
        return generate_report(existing)

    print(f"[sync] Fetching Garmin data for {d}...")
    garmin = GarminData()
    data = garmin.get_all(target_date)
    save(d, data)
    print(f"[sync] Saved to DB.")
    return generate_report(data)


if __name__ == "__main__":
    if "--today" in sys.argv:
        target = date.today()
    elif len(sys.argv) > 1 and not sys.argv[1].startswith("--"):
        target = date.fromisoformat(sys.argv[1])
    else:
        target = date.today() - timedelta(days=1)

    report = sync_date(target)
    print(report)
```

### garmin_client.py — API wrapper con auth e token persistence

```python
"""
Garmin Connect client wrapper.
Handles authentication with token persistence (no re-login every run).
"""

import os
import json
import logging
from datetime import date, timedelta
from garminconnect import Garmin

HERMES_HOME = os.environ.get("HERMES_HOME", os.path.expanduser("~/.hermes"))
TOKEN_DIR = os.path.join(HERMES_HOME, "garmin_tokens")


def _load_env():
    env_file = os.path.join(HERMES_HOME, ".env")
    if os.path.exists(env_file):
        with open(env_file) as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip())


def get_client() -> Garmin:
    """Return authenticated Garmin client, reusing saved tokens when possible."""
    _load_env()
    email = os.environ.get("GARMIN_EMAIL")
    password = os.environ.get("GARMIN_PASSWORD")

    if not email or not password:
        raise ValueError("GARMIN_EMAIL and GARMIN_PASSWORD must be set in ~/.hermes/.env")

    os.makedirs(TOKEN_DIR, exist_ok=True)
    client = Garmin(email=email, password=password)

    token_dir_exists = os.path.isdir(TOKEN_DIR) and any(
        f.endswith(".json") for f in os.listdir(TOKEN_DIR)
    ) if os.path.isdir(TOKEN_DIR) else False

    if token_dir_exists:
        try:
            client.login(TOKEN_DIR)
            return client
        except Exception:
            pass  # token expired, do full login below

    client.login()

    # Save tokens — try different attribute paths for garminconnect 0.3.x
    for attr in ("garth", "_garth", "client"):
        obj = getattr(client, attr, None)
        if obj and hasattr(obj, "dump"):
            obj.dump(TOKEN_DIR)
            break

    return client


class GarminData:
    def __init__(self):
        self.client = get_client()

    def get_all(self, target_date: date = None) -> dict:
        """Fetch all available data for the given date (default: yesterday)."""
        if target_date is None:
            target_date = date.today() - timedelta(days=1)

        d = target_date.isoformat()
        data = {"date": d}

        # Steps & daily summary
        try:
            summary = self.client.get_stats(d)
            data["steps"] = summary.get("totalSteps")
            data["steps_goal"] = summary.get("dailyStepGoal")
            data["calories_active"] = summary.get("activeKilocalories")
            data["calories_total"] = summary.get("totalKilocalories")
            data["floors"] = summary.get("floorsAscended")
            data["intensity_minutes_moderate"] = summary.get("moderateIntensityMinutes")
            data["intensity_minutes_vigorous"] = summary.get("vigorousIntensityMinutes")
            data["stress_avg"] = summary.get("averageStressLevel")
            data["stress_max"] = summary.get("maxStressLevel")
            data["resting_hr"] = summary.get("restingHeartRate")
            data["max_hr"] = summary.get("maxHeartRate")
            data["min_hr"] = summary.get("minHeartRate")
            data["body_battery_charged"] = summary.get("bodyBatteryChargedValue")
            data["body_battery_drained"] = summary.get("bodyBatteryDrainedValue")
            data["body_battery_highest"] = summary.get("bodyBatteryHighestValue")
            data["body_battery_lowest"] = summary.get("bodyBatteryLowestValue")
        except Exception as e:
            data["stats_error"] = str(e)

        # Sleep
        try:
            sleep = self.client.get_sleep_data(d)
            daily = sleep.get("dailySleepDTO", {})
            data["sleep_start"] = daily.get("sleepStartTimestampGMT")
            data["sleep_end"] = daily.get("sleepEndTimestampGMT")
            data["sleep_seconds"] = daily.get("sleepTimeSeconds")
            data["sleep_score"] = daily.get("sleepScores", {}).get("overall", {}).get("value")
            data["sleep_deep_seconds"] = daily.get("deepSleepSeconds")
            data["sleep_light_seconds"] = daily.get("lightSleepSeconds")
            data["sleep_rem_seconds"] = daily.get("remSleepSeconds")
            data["sleep_awake_seconds"] = daily.get("awakeSleepSeconds")
            data["sleep_avg_stress"] = daily.get("avgSleepStress")
        except Exception as e:
            data["sleep_error"] = str(e)

        # HRV
        try:
            hrv = self.client.get_hrv_data(d)
            hrv_summary = hrv.get("hrvSummary", {})
            data["hrv_last_night"] = hrv_summary.get("lastNight")
            data["hrv_last_5_nights"] = hrv_summary.get("lastNight5MinHigh")
            data["hrv_status"] = hrv_summary.get("status")
            data["hrv_feedback"] = hrv_summary.get("feedbackPhrase")
        except Exception as e:
            data["hrv_error"] = str(e)

        # Activities (with SUP-specific enrichment)
        try:
            activities = self.client.get_activities_by_date(d, d)
            data["activities"] = []
            SUP_TYPES = {"stand_up_paddleboarding", "stand_up_paddleboarding_v2"}
            for act in activities:
                atype = act.get("activityType", {}).get("typeKey")
                entry = {
                    "name": act.get("activityName"),
                    "type": atype,
                    "start": act.get("startTimeLocal"),
                    "duration_seconds": act.get("duration"),
                    "distance_meters": act.get("distance"),
                    "avg_hr": act.get("averageHR"),
                    "max_hr": act.get("maxHR"),
                    "min_hr": act.get("minHR"),
                    "calories": act.get("calories"),
                    "avg_speed": act.get("averageSpeed"),
                    "elevation_gain": act.get("elevationGain"),
                }

                # For SUP activities fetch full details for paddle-specific metrics
                if atype in SUP_TYPES:
                    try:
                        act_id = act.get("activityId")
                        details = self.client.get_activity(act_id)
                        summary = details.get("summaryDTO", {})
                        metadata = details.get("metadataDTO", {})

                        # Paddle metrics
                        entry["total_strokes"] = summary.get("totalNumberOfStrokes")
                        entry["avg_stroke_distance_m"] = summary.get("averageStrokeDistance")
                        entry["avg_stroke_cadence"] = summary.get("averageStrokeCadence")
                        entry["max_stroke_cadence"] = summary.get("maxStrokeCadence")
                        entry["water_estimated_ml"] = summary.get("waterEstimated")

                        # Respiration
                        entry["avg_respiration_rate"] = summary.get("avgRespirationRate")
                        entry["min_respiration_rate"] = summary.get("minRespirationRate")
                        entry["max_respiration_rate"] = summary.get("maxRespirationRate")

                        # Training effects
                        entry["training_effect_label"] = summary.get("trainingEffectLabel")
                        entry["recovery_hr"] = summary.get("recoveryHeartRate")
                        entry["body_battery_diff"] = summary.get("differenceBodyBattery")

                        # External HR sensor info (e.g. Polar Verity Sense)
                        sensors = metadata.get("sensors") or []
                        hr_sensor = next(
                            (s for s in sensors if s.get("antplusDeviceType") == "HEART_RATE"),
                            None
                        )
                        if hr_sensor:
                            entry["hr_sensor_type"] = hr_sensor.get("sourceType")
                            entry["hr_sensor_battery_level"] = hr_sensor.get("batteryLevel")

                    except Exception as e:
                        entry["sup_details_error"] = str(e)

                data["activities"].append(entry)
        except Exception as e:
            data["activities_error"] = str(e)

        # Body composition (weight) — requires Garmin Index scale
        try:
            weight = self.client.get_weigh_ins(d, d)
            daily_weight = weight.get("dailyWeightSummaries", [])
            if daily_weight:
                data["weight_kg"] = daily_weight[0].get(
                    "summaryToEvenMorningWeight", {}
                ).get("weight")
        except Exception as e:
            data["weight_error"] = str(e)

        # Training readiness
        try:
            training = self.client.get_training_readiness(d)
            if training:
                tr = training[0] if isinstance(training, list) else training
                data["training_readiness_score"] = tr.get("score")
                data["training_readiness_level"] = tr.get("level")
        except Exception as e:
            data["training_readiness_error"] = str(e)

        return data
```

### storage.py — SQLite persistence

```python
"""SQLite storage for Garmin daily data."""

import os
import json
import sqlite3
from datetime import date

DB_PATH = os.path.join(os.path.dirname(__file__), "data", "garmin.db")


def get_conn():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_conn()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS daily_data (
            date TEXT PRIMARY KEY,
            data_json TEXT NOT NULL,
            synced_at TEXT DEFAULT (datetime('now'))
        )
    """)
    conn.commit()
    conn.close()


def save(date_str: str, data: dict):
    init_db()
    conn = get_conn()
    conn.execute("""
        INSERT OR REPLACE INTO daily_data (date, data_json, synced_at)
        VALUES (?, ?, datetime('now'))
    """, (date_str, json.dumps(data)))
    conn.commit()
    conn.close()


def load(date_str: str) -> dict | None:
    init_db()
    conn = get_conn()
    row = conn.execute(
        "SELECT data_json FROM daily_data WHERE date = ?", (date_str,)
    ).fetchone()
    conn.close()
    return json.loads(row["data_json"]) if row else None
```

### report.py — Report Telegram-friendly con SUP enrichment

```python
"""Generates a human-readable daily report from Garmin data."""


def fmt_duration(seconds: int | None) -> str:
    if not seconds:
        return "—"
    h = seconds // 3600
    m = (seconds % 3600) // 60
    return f"{h}h {m:02d}min" if h > 0 else f"{m}min"


def fmt_distance(meters: float | None) -> str:
    if not meters:
        return "—"
    return f"{meters / 1000:.1f}km"


def fmt_pace(speed_ms: float | None) -> str:
    """Convert m/s to min/km pace."""
    if not speed_ms or speed_ms == 0:
        return "—"
    pace_secs = 1000 / speed_ms
    m = int(pace_secs // 60)
    s = int(pace_secs % 60)
    return f"{m}:{s:02d}/km"


ACTIVITY_EMOJI = {
    "running": "🏃", "cycling": "🚴", "swimming": "🏊",
    "stand_up_paddleboarding": "🏄", "stand_up_paddleboarding_v2": "🏄",
    "walking": "🚶", "hiking": "🥾", "strength_training": "🏋️",
    "yoga": "🧘", "open_water_swimming": "🌊",
}

SUP_TYPES = {"stand_up_paddleboarding", "stand_up_paddleboarding_v2"}


def generate_report(data: dict) -> str:
    lines = []
    d = data.get("date", "?")
    lines.append(f"📊 **Garmin — {d}**\n")

    # Body Battery
    bb_high = data.get("body_battery_highest")
    bb_low = data.get("body_battery_lowest")
    if bb_high is not None or bb_low is not None:
        lines.append(f"🔋 Body Battery: {bb_high or '?'} → {bb_low or '?'}")

    # HRV
    hrv = data.get("hrv_last_night")
    hrv_status = data.get("hrv_status", "")
    if hrv:
        status_emoji = {"BALANCED": "✅", "LOW": "⚠️", "UNBALANCED": "⚠️"}.get(hrv_status, "💓")
        lines.append(f"{status_emoji} HRV: {hrv}ms ({hrv_status.lower() if hrv_status else '—'})")

    # Sleep
    sleep_sec = data.get("sleep_seconds")
    sleep_score = data.get("sleep_score")
    deep = data.get("sleep_deep_seconds")
    rem = data.get("sleep_rem_seconds")
    if sleep_sec:
        score_str = f" — score {sleep_score}" if sleep_score else ""
        lines.append(f"😴 Sonno: {fmt_duration(sleep_sec)}{score_str}")
        if deep or rem:
            lines.append(f"   Deep: {fmt_duration(deep)} | REM: {fmt_duration(rem)}")

    # Resting HR, Stress, Training Readiness, Steps, Calories, Intensity...
    # (segue lo stesso pattern per tutti i campi)

    # Activities
    activities = data.get("activities", [])
    if activities:
        lines.append(f"\n🏅 **Attività ({len(activities)}):**")
        for act in activities:
            atype = act.get("type", "")
            emoji = ACTIVITY_EMOJI.get(atype, "🏋️")
            name = act.get("name") or atype.replace("_", " ").title()
            dur = fmt_duration(int(act.get("duration_seconds") or 0))
            dist = fmt_distance(act.get("distance_meters"))
            hr = act.get("avg_hr")

            parts = [f"{emoji} {name}: {dur}"]
            if dist != "—":
                parts.append(dist)
            if hr:
                parts.append(f"❤️ {hr}bpm")
            lines.append("   " + " · ".join(parts))

            # SUP-specific detail block
            if atype in SUP_TYPES:
                strokes = act.get("total_strokes")
                cadence = act.get("avg_stroke_cadence")
                if strokes or cadence:
                    lines.append(f"   🚣 Colpi: {strokes or '—'} · {cadence:.0f} str/min")
                resp = act.get("avg_respiration_rate")
                if resp:
                    lines.append(f"   🌬️ Respirazione: {resp:.0f} rpm")
                te = act.get("training_effect_label")
                bb = act.get("body_battery_diff")
                if te or bb is not None:
                    parts2 = []
                    if te: parts2.append(f"TE: {te}")
                    if bb is not None: parts2.append(f"BB: {bb:+d}")
                    lines.append("   📈 " + " · ".join(parts2))

    return "\n".join(lines)
```

### setup_login.py — First-time MFA login helper

```python
#!/usr/bin/env python3
"""
First-time Garmin login with MFA.
Usage: python setup_login.py <mfa_code>
"""

import os, sys

HERMES_HOME = os.environ.get("HERMES_HOME", os.path.expanduser("~/.hermes"))
_env_file = os.path.join(HERMES_HOME, ".env")
if os.path.exists(_env_file):
    with open(_env_file) as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())

from garminconnect import Garmin

TOKEN_DIR = os.path.join(HERMES_HOME, "garmin_tokens")
os.makedirs(TOKEN_DIR, exist_ok=True)

email    = os.environ["GARMIN_EMAIL"]
password = os.environ["GARMIN_PASSWORD"]
mfa_code = sys.argv[1] if len(sys.argv) > 1 else None

def prompt_mfa():
    if mfa_code:
        print(f"[mfa] Using code: {mfa_code}")
        return mfa_code
    return input("MFA code: ")

client = Garmin(email=email, password=password, prompt_mfa=prompt_mfa)
client.login()

# Save tokens — try different attribute paths for garminconnect 0.3.x
for attr in ("garth", "_garth", "client"):
    obj = getattr(client, attr, None)
    if obj and hasattr(obj, "dump"):
        obj.dump(TOKEN_DIR)
        print(f"✅ Token salvato via client.{attr}.dump()")
        break

print(f"Display name: {client.get_full_name()}")
print("✅ Login completato con successo!")
```

### SKILL.md corrispondente

````yaml
---
name: garmin-connect
description: "Use when fetching health and activity data from Garmin Connect. Daily sync via garminconnect Python library, SQLite storage, Telegram reports."
version: 1.2.0
author: Alessandro Annini
license: MIT
metadata:
  hermes:
    tags: [Garmin, health, fitness, activity, sleep, HRV, Body Battery, SUP, cron]
    related_skills: []
---

# Garmin Connect Integration

Sync health and activity data from Garmin Connect. Lives at `/projects/garmin-sync/`.

## Setup

### Install
```bash
uv pip install --python ~/.hermes/hermes-agent/venv/bin/python garminconnect
````

### Credentials

In `~/.hermes/.env`:

```
GARMIN_EMAIL=<garmin email>
GARMIN_PASSWORD=<garmin password>
```

### First-Time Login (MFA required)

```bash
~/.hermes/hermes-agent/venv/bin/python /projects/garmin-sync/setup_login.py <MFA_CODE>
```

MFA code arrives via email or Garmin Connect app. Expires in ~30 seconds.

## Usage

```bash
PYTHON=~/.hermes/hermes-agent/venv/bin/python
$PYTHON /projects/garmin-sync/main.py              # sync yesterday
$PYTHON /projects/garmin-sync/main.py 2026-05-20   # specific date
$PYTHON /projects/garmin-sync/main.py --force       # re-sync ignoring cache
```

## Cron Job

Daily at 08:00 UTC — fetches yesterday's data, sends report to Telegram.

## Common Pitfalls

1. **`auth_domain` argument removed** — use `Garmin(email, password)` without auth_domain
2. **IP rate-limiting (429)** — wait 5-10 min after failed login attempts
3. **MFA codes expire in ~30 seconds** — run setup_login.py immediately with the code
4. **`client.garth` may not exist** — use safe attribute probing pattern
5. **Data availability** — fetch yesterday, not today (data finalizes overnight)

```

### Report output di esempio

```

📊 **Garmin — 2026-05-22**

🔋 Body Battery: 72 → 45
✅ HRV: 41ms (balanced)
😴 Sonno: 7h 20min — score 78
Deep: 1h 12min | REM: 1h 45min
💓 FC riposo: 52 bpm
😌 Stress medio: 22/100
🎯 Training readiness: 74/100 (good)
👟 Passi: 8,420/10,000 (84%)
🔥 Calorie attive: 412 kcal (totali: 2100)
⚡ Intensità: 15min moderata + 32min vigorosa

🏅 **Attività (1):**
🏄 Falconara Stand Up Paddleboarding: 32min · 3.1km · ❤️ 142bpm
🚣 Colpi: 1369 · 42 str/min (max 56) · 2.33m/stroke
🌬️ Respirazione: 34 rpm (24–38)
📈 TE: TEMPO · BB: -11
💧 Acqua stimata: 392ml
📡 Sensore HR: ANTPLUS 🔋45%

```

### Lezioni chiave da questo progetto

1. **Token persistence** — salva i token OAuth dopo il primo login, riusali. Non fare login ogni run.
2. **Activity enrichment pattern** — il list endpoint dà campi base, il detail endpoint (`get_activity(id)`) dà tutto. Fetch dettagli solo per tipi specifici (SUP in questo caso).
3. **Graceful error handling** — ogni sezione (sleep, HRV, activities) è in un try/except separato. Se una API fallisce, le altre continuano.
4. **Cache con override** — salva in SQLite, ma supporta `--force` per re-sync.
5. **Report bilingue** — label in italiano per Telegram, ma nomi tecnici (HRV, Body Battery) invariati.
```
