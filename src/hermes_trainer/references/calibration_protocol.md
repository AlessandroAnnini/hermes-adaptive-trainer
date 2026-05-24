# Calibration Protocol

## Session A: Resting baseline (7 consecutive mornings)

**Equipment:** Polar H10 (preferred) or Polar Verity Sense + HRV4Training app on phone.
**When:** First thing on waking. Before phone, coffee, bathroom, movement. Same posture every day (seated upright, feet flat).

**How:**
1. Strap on H10 (wet electrodes lightly).
2. Open HRV4Training -> Measure -> 2 minutes.
3. Record rMSSD and signal quality (good/fair/poor).
4. Run `hermes-trainer log-hrv <rmssd> --quality <q> --source h10`.

**Acceptance:** At least 5 of 7 readings flagged "good". If <5, extend to 10 days. If still <5, suspect strap fit issue.

**Outputs:** `rmssd_baseline_mean` = mean of good readings; `rmssd_baseline_sd` = sd; `rhr_baseline` = mean of those 7 mornings' Garmin `resting_hr`.

## Session B: Max HR test (one session)

**Equipment:** Treadmill (flat, no incline available), Polar Verity Sense paired to Venu 3.

**Protocol (speed-only variant, adapted to flat treadmill):**
1. 5 min easy walk warm-up (~5 km/h).
2. 5 min progressive jog: start at comfortable easy jog and add +0.5 km/h each minute.
3. 3 min hard sustained run at the fastest pace you can hold (RPE 9/10).
4. 30s all-out finish: push to the highest speed you can stay safe at.
5. Record peak HR from Venu 3 AND from Polar.

**Output:** `HR_max` = max(peak_test, 208 - 0.7 x age). Use higher value; the formula is a floor.

**Safety:**
- If you cannot safely sprint on the treadmill, skip the 30s sprint and use `208 - 0.7 x age`.
- If you have any cardiovascular condition or are >50 with no recent activity, use the formula.

## Session C: Aerobic threshold (DFA-a1)

**Equipment:** Treadmill, Polar H10 (ECG required for DFA-a1, Verity Sense not sufficient), HRV Logger app.

**Protocol (speed-only, flat treadmill):**
1. Pair H10 to HRV Logger. Settings: artifact correction = "Workout"; computation window = 2 minutes.
2. 5 min Z1 warm-up walk (~5 km/h).
3. 5-minute stages at progressively higher speed. Aim for +0.3-0.5 km/h per stage. Example: 6.0 -> 6.5 -> 7.0 -> 7.5 -> 8.0 -> 8.5 -> 9.0 km/h.
4. Watch DFA-a1 on phone. Continue until a1 drops stably below 0.5 OR you cannot sustain conversation.
5. Identify the stage where a1 was in the band 0.75-0.85. Record the average HR during that stage as `HR_AeT`.

**Output:** `HR_AeT` = HR at the AeT crossover. This is your true Zone 2 ceiling.

**Sanity check:** `HR_AeT` should fall roughly in 70-82% of `HR_max`. Outside that range, suspect bad DFA reading.

## Zone derivation (computed)

```
Z1_max  = round(HR_AeT * 0.85)
Z2_min  = round(HR_AeT * 0.85) + 1
Z2_max  = HR_AeT
Z4_min  = round(HR_max * 0.90)
Z4_max  = round(HR_max * 0.95)
Z5_min  = round(HR_max * 0.95) + 1
```

## Re-calibration cadence

- **Scheduled:** every 35 days (5 weeks).
- **Early triggers** (any one):
  - Average HR during Z2 sessions > Z2_max for 7 consecutive sessions -> fitness improved.
  - Average HR during Z2 sessions < Z2_min - 5 for 7 sessions -> de-conditioning.
  - 14-day rolling rMSSD baseline shifts >15% from `rmssd_baseline_mean`.
  - Coming off a deload week is an ideal time.
- Engine emits `calibration_due: true` when triggered. Agent reminds, doesn't force.
