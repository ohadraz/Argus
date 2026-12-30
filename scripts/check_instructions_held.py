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
too. One difference is timing even there: a read that closed at the present holds
as many whole minutes as had passed by then, so one may hold a minute more, or a
minute fewer, at its end. That is let by, and said.

    uv run python scripts/check_instructions_held.py .e2e-reports/divergence-both.jsonl

Exits 0 when every served recording was asked what it answered, as far as that
is held, 1 with each that was not said, and 2 when there was no report to read,
or a case whose report leaves out one of the model doubles - a replay that wrote
none, or wrote part of one, is one nobody checked.
"""

from __future__ import annotations

import copy
import json
import re
import sys
from datetime import datetime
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

# The one recording of theirs whose conversation timing moves by more than its
# end. The shop stages that world's flaps counting from the minute the flag went
# off, so a revert a minute later than the recorded one has every flap after it a
# minute later too, all through the read.
_SHIFTED_BY_TIMING: Final = frozenset({"both-flag-revert-leaves-a-flap-4"})

# How many whole minutes a read that closed at the present may differ by at its
# end. The stack's clock runs ten times as fast as the wall's, so whether Argus
# acts before a minute turns or after is a few real seconds: over 50 replays of
# the red-herring case, 41 of them CI's, its revert came between 42 seconds of the
# stack's clock before the turn and 7 after (2026-12-30). None was a second minute
# away, and a read a change made longer is not to pass for a late one.
_THE_MINUTES_LET_BY: Final = 1

# How a conversation says a call and what came back of it, and the bounds of a
# read that takes a window.
_CONTENT: Final = "content"
_TYPE: Final = "type"
_TOOL_USE_TYPE: Final = "tool_use"
_TOOL_RESULT_TYPE: Final = "tool_result"
_WINDOW_START: Final = "window_start"
_WINDOW_END: Final = "window_end"

# A line of a read that says when it was written, up to its minute.
_A_LINE_S_MINUTE: Final = re.compile(r"(\d{4}-\d\d-\d\dT\d\d:\d\d):\d\d\S*Z ")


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

    for case in cases:
        for let_by in _what_was_let_by(case):
            print(f"LET BY {let_by}")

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
                    and _may_not_be_shown_another(recording, entry["asked"])
                    and not _the_ends_that_differ(recording, entry["asked"], double["served"])):
                failures.append(f"{case['case']}: {role}'s {recording} was shown something "
                                f"other than it answered")

    return failures


def _what_was_let_by(case: dict[str, Any]) -> list[str]:
    """Each recording that answered an agent whose conversation holds and was let
    by, with the read whose end differed and by how much: said, so that a
    difference meant for the odd run is seen if it comes on every one."""
    return [f"{case['case']}: {role}'s {recording}, where {end}"
            for role, double in case["doubles"].items()
            for recording, entry in double.get("diverged", {}).items()
            if questions.CONVERSATION in entry["parts"]
            and _may_not_be_shown_another(recording, entry["asked"])
            for end in _the_ends_that_differ(recording, entry["asked"], double["served"])]


def _may_not_be_shown_another(recording: str, asked: dict[str, Any]) -> bool:
    """Whether this request comes from an agent shown the same evidence on every
    run, so that a different conversation is a change in Argus."""
    offered = {tool.get("name") for tool in asked.get("tools", [])}

    return bool(offered & _WHOSE_CONVERSATION_HOLDS) and recording not in _SHIFTED_BY_TIMING


def _the_ends_that_differ(recording: str,
                          asked: dict[str, Any],
                          served: list[str]) -> list[str]:
    """What each read that closed at the present holds more or fewer of at its
    end, where that is all this conversation and the recorded one differ in - and
    nothing where they differ in anything else.

    Decided by cutting the longer of the two reads to the length of the shorter
    and comparing the whole conversations again, so that every line the two have
    in common is held as it was.

    Asked only of what the double listed as different. A read with its first minute
    gone and one more at its end can say the same, line for line, once its figures
    are masked: the double lists no difference there, and nothing here sees it.
    """
    recorded = recordings.load_question(recording)

    if recorded is None:
        return []

    recorded, asked = copy.deepcopy(recorded), copy.deepcopy(asked)
    ends = [end for call in _the_reads_that_closed_at_the_present(served)
            if (end := _cut_to_one_length(call, recorded, asked)) is not None]

    if questions.CONVERSATION in questions.the_parts_that_differ(recorded, asked):
        return []

    return ends


def _the_reads_that_closed_at_the_present(served: list[str]) -> list[str]:
    """The id of each call, among the answers `served`, for a window that ended in
    the minute its question arrived or later. An answer whose question's arrival
    was not kept says nothing of what its present was, and none of its calls is one.
    """
    calls: list[str] = []

    for answer in served:
        arrived = recordings.load_arrival(answer)

        if arrived is None:
            continue

        calls.extend(
            block["id"] for block in recordings.load(answer).get(_CONTENT, [])
            if block.get(_TYPE) == _TOOL_USE_TYPE
            and (end := block["input"].get(_WINDOW_END)) is not None
            and datetime.fromisoformat(end) >= arrived.replace(second=0, microsecond=0)
        )

    return calls


def _cut_to_one_length(call: str,
                       recorded: dict[str, Any],
                       asked: dict[str, Any]) -> str | None:
    """Cuts the last minutes from what `call` was answered in whichever of the two
    conversations holds more of them, and says what was cut - or cuts nothing and
    answers `None`, where the two hold the same minutes, differ by more than
    `_THE_MINUTES_LET_BY`, or differ anywhere but at the end.

    A minute is counted from the start of its read, so one missing from the start
    or the middle is not taken for one missing from the end: the lines of two
    minutes can be the same but for their figures.
    """
    theirs, ours = _what_came_back(call, recorded), _what_came_back(call, asked)

    if theirs is None or ours is None:
        return None

    shorter, longer = sorted((_minutes_of(call, recorded), _minutes_of(call, asked)), key=len)
    over = longer[len(shorter):]

    if not 0 < len(over) <= _THE_MINUTES_LET_BY or longer[:len(shorter)] != shorter:
        return None

    more = len(_minutes_of(call, asked)) == len(longer)
    read, conversation = (ours, asked) if more else (theirs, recorded)
    start = _the_start_of(call, conversation)
    read[_CONTENT] = "\n".join(line for line in read[_CONTENT].split("\n")
                               if _the_minute_of(line, start) not in over)

    return (f"the read from {_the_call(call, asked)['input'][_WINDOW_START]} to the present "
            f"holds {len(over)} minute {'more' if more else 'fewer'} at its end")


def _minutes_of(call: str, conversation: dict[str, Any]) -> list[int]:
    """The minutes the lines `call` was answered with were written in, each once
    and in their order, counted from the one its window starts in."""
    start = _the_start_of(call, conversation)
    lines = (_what_came_back(call, conversation) or {_CONTENT: ""})[_CONTENT].split("\n")

    return list(dict.fromkeys(minute for line in lines
                              if (minute := _the_minute_of(line, start)) is not None))


def _the_minute_of(line: str, start: datetime) -> int | None:
    """How many minutes after `start` this line was written, or `None` for one that
    does not say when it was."""
    written = _A_LINE_S_MINUTE.match(line)

    if written is None:
        return None

    return int((datetime.fromisoformat(f"{written[1]}Z") - start).total_seconds() // 60)


def _the_start_of(call: str, conversation: dict[str, Any]) -> datetime:
    """The minute the window of `call` starts in."""
    start = datetime.fromisoformat(_the_call(call, conversation)["input"][_WINDOW_START])

    return start.replace(second=0, microsecond=0)


def _what_came_back(call: str, conversation: dict[str, Any]) -> dict[str, Any] | None:
    """The block `call` was answered with, or `None` where the conversation holds
    none, or one that is not a single text."""
    return next((block for block in _the_blocks_of(conversation)
                 if block.get(_TYPE) == _TOOL_RESULT_TYPE and block["tool_use_id"] == call
                 and isinstance(block.get(_CONTENT), str)), None)


def _the_call(call: str, conversation: dict[str, Any]) -> dict[str, Any]:
    """The block that made `call`, which an answered one always has."""
    return next(block for block in _the_blocks_of(conversation)
                if block.get(_TYPE) == _TOOL_USE_TYPE and block["id"] == call)


def _the_blocks_of(conversation: dict[str, Any]) -> list[dict[str, Any]]:
    """Every block of every message, in order. A message said as one text has none."""
    return [block for message in conversation[questions.THE_CONVERSATION]
            if isinstance(message[_CONTENT], list)
            for block in message[_CONTENT]]


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
