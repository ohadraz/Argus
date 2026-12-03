#!/usr/bin/env python3
"""Reads the divergence reports e2e replays write, and checks the model
doubles' question matching against them.

A replay serves every recorded answer whatever it is asked, and lists in the
double's state each recording served to a question other than its own, with the
parts that differed. The e2e teardown appends that list to
`.e2e-reports/divergence-<mode>.jsonl` - one line per case, each recording's
parts and the question asked, whole, beside every recording each double
served - and CI uploads the file. This reads one or more of them and applies
the mask of today, `anthropic_double.questions`, to the questions they carry,
loading each recording's own question at the commit the report was written at:

- timing is ignored: wherever one case ran more than once at one commit, each
  recording it was served must have been asked the same question by every run
  that served it, under the mask. A run that served it and does not list it
  asked its own question - which is one way two runs can differ by timing
  alone, so it is a difference like any other. A run that never served it is
  left out: a case's walks are withdrawn wherever they have got to when it
  ends, so how far they got differs between runs, and a recording not served
  was asked nothing.
- every part is reported: each part is compared on its own, here - every field
  but the conversation exactly, the conversation through the mask - and the
  double's list must name every part that differs and nothing else. Not by
  calling `the_parts_that_differ`, which is the function under check: an early
  return inside it is how a recording stale by both parts came to be reported
  stale by one.
- after a mask change: a report written under another mask than today's is not
  checked for its parts, since it was listed by a mask no longer in force.
  Instead each recording it lists that today's mask reports differently is said,
  for a person to read - which is how a mask that hides too much is found.

Not checked: that a real change is caught. A change the mask hides leaves no
line in any report.

A report from a tree that held changes its commit does not is refused, since
the recordings and briefs it was asked against are in no commit; one CI wrote
is always clean.

    uv run python scripts/check_question_matching.py .e2e-reports/divergence-both.jsonl
    uv run python scripts/check_question_matching.py shard-1.jsonl shard-2.jsonl nightly.jsonl

Exits 0 when every check held, 1 with each failure said when one did not, and 2
when a report could not be checked at all.
"""

from __future__ import annotations

import difflib
import json
import subprocess
import sys
from collections import defaultdict
from functools import cache
from pathlib import Path
from typing import Any

from anthropic_double import questions, recordings

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
THE_MASK = Path(questions.__file__).resolve().relative_to(REPOSITORY_ROOT)

# How many lines of a question's difference are said under a recording that
# today's mask reports differently from the mask the report was written under.
_LINES_SHOWN = 12

# What a recording asked its own question is said as, beside one asked another.
_ITS_OWN_QUESTION = "its own question"


def main(paths: list[str]) -> int:
    if not paths:
        print(__doc__)
        return 2

    lines: list[tuple[str, dict[str, Any]]] = []

    for path in paths:
        for number, text in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
            if not text.strip():
                continue
            line = json.loads(text)
            where = f"{path}:{number}"

            if line.get("commit") is None or not line.get("clean"):
                print(f"{where} was written from a tree its commit does not describe "
                      f"(commit {line.get('commit')}, clean {line.get('clean')}) - refused")
                return 2

            lines.append((where, line))

    failures = (_every_part_was_reported(lines) + _timing_was_ignored(lines))

    for failure in failures:
        print(f"FAILED {failure}")

    return 1 if failures else 0


def _every_part_was_reported(lines: list[tuple[str, dict[str, Any]]]) -> list[str]:
    """Each recording a report lists, checked part by part against its own
    question; under a mask other than today's, said for a person to read
    rather than checked."""
    failures = []
    checked = moved = 0

    for where, line in lines:
        commit = line["commit"]
        same_mask = _the_mask_is_todays(commit)

        for role, double in line["doubles"].items():
            for recording, entry in double["diverged"].items():
                recorded = _the_recorded_question(commit, recording)
                if recorded is None:
                    failures.append(f"{where}: {role}'s {recording} has no question of its "
                                    f"own at {commit[:12]} - nothing to check it against")
                    continue

                found = _the_parts_found(recorded, entry["asked"])
                reported = entry["parts"]

                if same_mask:
                    checked += 1
                    if reported != found:
                        failures.append(f"{where}: {role}'s {recording} was reported as "
                                        f"{reported}, and differs by {found}")
                elif reported != found:
                    moved += 1
                    print(f"{where}: {role}'s {recording} was reported as {reported} under "
                          f"the mask at {commit[:12]}, and today's finds {found}:")
                    for difference in _the_conversations_compared(recorded, entry["asked"]):
                        print(f"    {difference}")

    print(f"every part: {checked} listed recording(s) checked against today's mask; "
          f"{moved} listed under another mask that today's says differently")
    return failures


def _timing_was_ignored(lines: list[tuple[str, dict[str, Any]]]) -> list[str]:
    """Every case run more than once at one commit and in one mode, with each
    recording any of its runs lists said as each run that served it asked it."""
    runs: dict[tuple[str, str, str], list[tuple[str, dict[str, Any]]]] = defaultdict(list)
    for where, line in lines:
        runs[(line["commit"], line["mode"], line["case"])].append((where, line))

    failures = []
    compared = 0

    for (commit, _, case), each in runs.items():
        if len(each) < 2:
            continue

        listed = {(role, recording)
                  for _, line in each
                  for role, double in line["doubles"].items()
                  for recording in double["diverged"]}

        for role, recording in sorted(listed):
            recorded = _the_recorded_question(commit, recording)
            if recorded is None:
                continue

            serving = [(where, line["doubles"][role]) for where, line in each
                       if recording in line["doubles"].get(role, {}).get("served", [])]
            if len(serving) < 2:
                continue

            compared += 1
            said = {where: _as_asked(recorded, double["diverged"].get(recording))
                    for where, double in serving}

            if len(set(said.values())) > 1:
                failures.append(
                    f"{case}: {role}'s {recording} was asked differently by runs of one "
                    f"commit, {commit[:12]} - "
                    + "; ".join(f"{where} asked "
                                f"{_ITS_OWN_QUESTION if asked == _ITS_OWN_QUESTION else 'another'}"
                                for where, asked in said.items())
                )

    print(f"timing: {compared} listed recording(s) served by more than one run of a case "
          f"at one commit, and compared"
          + ("" if compared else " - nothing to compare, so timing was not checked"))
    return failures


def _as_asked(recorded: dict[str, Any], entry: dict[str, Any] | None) -> str:
    """A run's question for one recording, under today's mask: its own where
    the run did not list it or today's mask finds no part differing, else every
    field but the conversation and the conversation masked, as one text."""
    if entry is None or not _the_parts_found(recorded, entry["asked"]):
        return _ITS_OWN_QUESTION

    asked = entry["asked"]
    return json.dumps([_all_but_the_conversation(asked),
                       questions.masked(asked.get(questions.THE_CONVERSATION))],
                      sort_keys=True)


def _the_parts_found(recorded: dict[str, Any], asked: dict[str, Any]) -> list[str]:
    """Each part of `asked` that differs from `recorded`, each compared on its
    own - in `the_parts_that_differ`'s order, so a list can be set against it."""
    instructions = _all_but_the_conversation(recorded) != _all_but_the_conversation(asked)
    conversation = (questions.masked(recorded.get(questions.THE_CONVERSATION))
                    != questions.masked(asked.get(questions.THE_CONVERSATION)))

    return [part for part, differs in ((questions.INSTRUCTIONS, instructions),
                                       (questions.CONVERSATION, conversation))
            if differs]


def _all_but_the_conversation(body: dict[str, Any]) -> dict[str, Any]:
    return {field: value for field, value in body.items()
            if field != questions.THE_CONVERSATION and field not in questions.HOW_IT_TRAVELS}


def _the_conversations_compared(recorded: dict[str, Any], asked: dict[str, Any]) -> list[str]:
    """The first lines in which the two conversations differ, unmasked."""
    def lines_of(body: dict[str, Any]) -> list[str]:
        return json.dumps(body.get(questions.THE_CONVERSATION), sort_keys=True).split("\\n")

    changed = [line for line in difflib.unified_diff(lines_of(recorded), lines_of(asked),
                                                     "recorded", "asked", n=0, lineterm="")
               if line[:1] in "+-" and line[:3] not in ("+++", "---")]
    return [line[:200] for line in changed[:_LINES_SHOWN]]


@cache
def _the_recorded_question(commit: str, recording: str) -> dict[str, Any] | None:
    """The question `recording` answered, as the commit holds it - or `None`
    where the commit holds none."""
    stored = recordings.question_beside(recordings.RECORDINGS_DIR / f"{recording}.json")
    shown = subprocess.run(
        ["git", "show", f"{commit}:{stored.relative_to(REPOSITORY_ROOT).as_posix()}"],
        cwd=REPOSITORY_ROOT, capture_output=True, text=True, encoding="utf-8"
    )
    if shown.returncode != 0:
        return None

    question: dict[str, Any] = json.loads(shown.stdout)
    return question


@cache
def _the_mask_is_todays(commit: str) -> bool:
    """Whether the mask at `commit` is the one in the tree now."""
    return subprocess.run(
        ["git", "diff", "--quiet", commit, "--", THE_MASK.as_posix()],
        cwd=REPOSITORY_ROOT, capture_output=True
    ).returncode == 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
