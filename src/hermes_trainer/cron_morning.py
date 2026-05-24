#!/usr/bin/env python3
"""Cron entrypoint for the morning brief.

Runs BEFORE the agent. Its stdout is injected into the agent's prompt as context.
See https://hermes-agent.nousresearch.com/docs/developer-guide/cron-internals#script-backed-jobs
"""

import json

from ._shared import load_env


def main():
    load_env()

    from .morning_decision import decide
    result = decide()

    print("=== ENGINE_OUTPUT_BEGIN ===")
    print(json.dumps(result, indent=2, default=str))
    print("=== ENGINE_OUTPUT_END ===")


if __name__ == "__main__":
    main()
