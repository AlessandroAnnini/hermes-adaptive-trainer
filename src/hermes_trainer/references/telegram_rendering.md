# Telegram Rendering Rules

## Default morning message (text)

```
Today: **HIIT 4x4 short**, ~23 min on the treadmill.
Readiness 78 -- sleep solid (82), HRV at baseline. Finish before 20:00.
```

## Downgrade message

```
Pulling back today: **Zone 2 30 min** instead of the planned HIIT.
Readiness 58 -- HRV dropped 12% below baseline, that's the main reason.
```

## Rest day

```
**Rest day**. Readiness 32 -- two days of low HRV plus sleep under 6h.
Mobility/stretching if you want, but no training today.
```

## "Why" expansion

```
Readiness 78 breakdown:
- HRV 49ms (baseline 52, 98%) -> 100 pts x 30% = 30
- Sleep score 82 -> 82 pts x 25% = 20.5
- Body Battery 80 -> 100 pts x 20% = 20
- Recovery time 6h -> 76 pts x 15% = 11.4
- RHR 55 (baseline 56) -> 100 pts x 10% = 10
**Total: 78.0**
```

## Voice mode

When user sent voice, reply with voice:
- 1 short sentence with the prescription
- 1 sentence with readiness + dominant signal
- 1 sentence with timing constraint if present
- No tables, no bullets, no markdown

## MarkdownV2 escaping

Telegram MarkdownV2 requires escaping: `_`, `*`, `[`, `]`, `(`, `)`, `~`, `` ` ``, `>`, `#`, `+`, `-`, `=`, `|`, `{`, `}`, `.`, `!`

Use `tg_escape()` from `_shared.py`. Do not double-escape.
