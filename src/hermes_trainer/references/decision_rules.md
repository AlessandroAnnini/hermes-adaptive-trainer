# Decision Rules Reference

## Readiness score (5 weighted signals, 0-100)

| Signal | Weight | Source | Scoring |
|---|---|---|---|
| HRV vs baseline | 30% | H10 > Verity Sense > Garmin overnight | <85%: 30, 85-95%: 60, 95-105%: 100, >105%: 110 |
| Sleep quality | 25% | Garmin sleep_score | Direct score. <60: penalty (x0.7) |
| Body Battery | 20% | Garmin body_battery_highest | <40: 20, 40-60: 50, 60-75: 80, 75+: 100 |
| Recovery time | 15% | Derived from training_readiness | max(20, 100 - hours x 4) |
| RHR vs baseline | 10% | Garmin resting_hr | delta >7: 30, >4: 60, else: 100 |

Subjective override: if logged today, final = 50% biometric + 50% subjective.

## Hard overrides (checked in order, first match wins)

1. **Illness** -> Rest (until 2 consecutive normal mornings)
2. **Alcohol yesterday** -> Z2 only, HR capped at 90% of AeT
3. **Travel day 1** -> Recovery walk
4. **HRV < 85% baseline for 2 consecutive days** -> Rest
5. **RHR > baseline + 10 for 2 days** -> Rest
6. **Sleep < 5h** -> Z2 only
7. **No H10 reading AND Garmin HRV not balanced** -> Z2 only

## Decision matrix (when no hard override)

| Readiness | HIIT | Strength | Z2 | Other |
|---|---|---|---|---|
| >= 80 (t80) | Execute | Execute | Execute | Execute |
| >= 65 (t65) | Reduce intervals | Execute | Execute | Execute |
| >= 50 (t50) | Downgrade to Z2 | -20% load | Cap low Z2 | Execute |
| >= 35 (t35) | Recovery walk | Recovery walk | Recovery walk | Recovery walk |
| < 35 | Rest | Rest | Rest | Rest |

Thresholds adjusted by aggressiveness: cautious +5, balanced 0, aggressive -5.

## Deload week (mesocycle week 4)

Applied after readiness matrix, never overriding hard overrides:
- HIIT -> Z2 (same duration)
- Strength -> -30% load
- Z2 -> Z2 capped 20 min
- Recovery/Rest -> unchanged

## Timing constraint

If current time >= bedtime - 3h AND prescription is HIIT/strength:
- Warning appended: "Late for HIIT -- finish 3h before bed or swap to Z2."
- No auto-swap; user decides.
