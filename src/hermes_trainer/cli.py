#!/usr/bin/env python3
"""CLI entry point for the adaptive training system.

Usage:
  hermes-trainer morning [YYYY-MM-DD]
  hermes-trainer log-event --type <type> --value "<text>"
  hermes-trainer log-hrv <rmssd> [--source h10] [--quality good]
  hermes-trainer status
  hermes-trainer weekly [--regenerate]
  hermes-trainer calibrate --start|--record-hr-max|--record-hr-aet|--finalize
  hermes-trainer drift
"""

import json
import sys

from ._shared import load_env

COMMANDS = {
    "morning", "log-event", "log-hrv", "status",
    "weekly", "calibrate", "drift",
}


def main():
    load_env()

    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        print(__doc__)
        sys.exit(0)

    command = sys.argv[1]
    rest = sys.argv[2:]

    if command == "morning":
        from datetime import date
        from .morning_decision import decide

        target = date.fromisoformat(rest[0]) if rest and not rest[0].startswith("-") else None
        result = decide(target)
        print(json.dumps(result, indent=2, default=str))

    elif command == "log-event":
        from .log_event import main as log_event_main
        log_event_main(rest)

    elif command == "log-hrv":
        from .log_hrv import main as log_hrv_main
        log_hrv_main(rest)

    elif command == "status":
        from .status import get_status
        print(json.dumps(get_status(), indent=2))

    elif command == "weekly":
        from .weekly_intent import main as weekly_main
        weekly_main(rest)

    elif command == "calibrate":
        from .calibration import main as cal_main
        cal_main(rest)

    elif command == "drift":
        from .drift_check import main as drift_main
        drift_main(rest)

    else:
        print(f"Unknown command: {command}")
        print(f"Available: {', '.join(sorted(COMMANDS))}")
        sys.exit(1)


if __name__ == "__main__":
    main()
