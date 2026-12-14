#!/usr/bin/env python3
"""Fails a replay whose model was asked under other instructions than its
recordings answered.

A recording answers one request, in two parts: its instructions - the model,
its settings, the system prompt and the tools - and its conversation. The e2e
teardown lists, in `.e2e-reports/divergence-<mode>.jsonl`, every recording each
model double served in a case and the parts in which what it was asked differed
from the question it answered.

A conversation differs from run to run by timing alone - an id, a minute, the
order two things landed in one second - so it is reported and never failed on
(`scripts/check_question_matching.py` reads it). Instructions do not: they are
what this repository sends, so a recording asked under others answers a request
Argus no longer makes, and a green replay of it proves a pipeline that no longer
exists. That is what this fails on - and on a served recording with no question
beside it, which nothing could compare at all.

    uv run python scripts/check_instructions_held.py .e2e-reports/divergence-both.jsonl

Exits 0 when every served recording was asked under its own instructions, 1
with each that was not said, and 2 when there was no report to read, or a case
whose report leaves out one of the model doubles - a replay that wrote none, or
wrote part of one, is one nobody checked.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Final

from anthropic_double import questions, recordings

# The model doubles a replay starts, each reported under its role in every
# case's line: the walk's, the grounding judge's and the intent reader's. The
# writer leaves out a double it could not reach rather than failing the case,
# so a line without one says nothing about that double's recordings.
_THE_ROLES: Final = frozenset({"walk", "grounding_judge", "intent"})


def main(paths: list[str]) -> int:
    if not paths:
        print(__doc__)
        return 2

    cases: list[dict[str, Any]] = []

    for path in paths:
        try:
            text = Path(path).read_text(encoding="utf-8")
        except OSError as error:
            print(f"{path} could not be read: {error}")
            return 2

        cases.extend(json.loads(line) for line in text.splitlines() if line.strip())

    if not cases:
        print(f"{', '.join(paths)} reported no case - nothing was checked")
        return 2

    unreported = [f"{case['case']} reported no {', '.join(sorted(missing))}"
                  for case in cases if (missing := _THE_ROLES - case["doubles"].keys())]
    if unreported:
        for line in unreported:
            print(f"{line} - its recordings were not checked")
        return 2

    failures = [failure for case in cases for failure in _what_did_not_hold(case)]

    for failure in failures:
        print(f"FAILED {failure}")

    served = sum(len(double.get("served", []))
                 for case in cases for double in case["doubles"].values())
    print(f"{len(cases)} case(s), {served} recording(s) served, "
          f"{len(failures)} asked under other instructions or with no question of their own")

    return 1 if failures else 0


def _what_did_not_hold(case: dict[str, Any]) -> list[str]:
    """Each recording the case was served with no question beside it, and each
    it was served under instructions other than the ones it answered."""
    failures = []

    for role, double in case["doubles"].items():
        for recording in double.get("served", []):
            answer = recordings.RECORDINGS_DIR / f"{recording}.json"
            if not recordings.question_beside(answer).exists():
                failures.append(f"{case['case']}: {role}'s {recording} has no question "
                                f"of its own beside it")

        for recording, entry in double.get("diverged", {}).items():
            if questions.INSTRUCTIONS in entry["parts"]:
                failures.append(f"{case['case']}: {role}'s {recording} was asked under "
                                f"other instructions than it answered")

    return failures


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
