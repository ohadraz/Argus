#!/usr/bin/env python3
"""Fails a replay whose model was asked something other than its recordings
answered, wherever a difference can only be a change in Argus.

A recording answers one request, in two parts: its instructions - the model,
its settings, the system prompt and the tools - and its conversation. The e2e
teardown lists, in `.e2e-reports/divergence-<mode>.jsonl`, every recording each
model double served in a case and the parts in which what it was asked differed
from the question it answered.

Instructions are what this repository sends, so a recording asked under others
answers a request Argus no longer makes, and a green replay of it proves a
pipeline that no longer exists. This fails on that, whoever was asked - and on a
served recording with no question beside it, which nothing could compare at all.

A conversation is what the model was shown. The postmortem's writer and the
judges are shown the run's own ids and minutes, so theirs differs by timing
alone and is only reported (`scripts/check_question_matching.py` reads it).
Code-Fix and the Investigator are shown the same evidence on every run, so a
difference there is evidence the recorded answer never saw, and this fails on it
too.

    uv run python scripts/check_instructions_held.py .e2e-reports/divergence-both.jsonl

Exits 0 when every served recording was asked what it answered, as far as that
is held, 1 with each that was not said, and 2 when there was no report to read,
or a case whose report leaves out one of the model doubles - a replay that wrote
none, or wrote part of one, is one nobody checked.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Final

from anthropic_double import questions, recordings
from codefix_agent import SUBMIT_FIX
from investigation_agent import ANSWER_TOOL

# The model doubles a replay starts, each reported under its role in every
# case's line: the walk's, the grounding judge's and the intent reader's. The
# writer leaves out a double it could not reach rather than failing the case,
# so a line without one says nothing about that double's recordings.
_THE_ROLES: Final = frozenset({"walk", "grounding_judge", "intent"})

# The tool each of the two agents shown the same evidence on every run answers
# through, and nobody else is offered: Code-Fix's and the Investigator's. A
# request says who asked it by the tools it offers.
_WHOSE_CONVERSATION_HOLDS: Final = frozenset({SUBMIT_FIX.name, ANSWER_TOOL})

# The one recording of theirs whose conversation timing alone does move: on some
# runs its metric rows sit a minute earlier against the alert.
_SHIFTED_BY_TIMING: Final = frozenset({"both-flag-revert-leaves-a-flap-4"})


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
          f"{len(failures)} asked something they do not answer, or with no question of their own")

    return 1 if failures else 0


def _what_did_not_hold(case: dict[str, Any]) -> list[str]:
    """Each recording the case was served with no question beside it, each it was
    served under instructions other than the ones it answered, and each answering
    an agent whose conversation holds that was shown another one."""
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

            if (questions.CONVERSATION in entry["parts"]
                    and _may_not_be_shown_another(recording, entry["asked"])):
                failures.append(f"{case['case']}: {role}'s {recording} was shown something "
                                f"other than it answered")

    return failures


def _may_not_be_shown_another(recording: str, asked: dict[str, Any]) -> bool:
    """Whether this request comes from an agent shown the same evidence on every
    run, so that a different conversation is a change in Argus."""
    offered = {tool.get("name") for tool in asked.get("tools", [])}

    return bool(offered & _WHOSE_CONVERSATION_HOLDS) and recording not in _SHIFTED_BY_TIMING


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
