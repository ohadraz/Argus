"""The log channel: what the service itself said, over one window.

The expensive channel, and the only one with a ceiling. A window wider than
the maximum is clamped at its start rather than its end, because the tail is
the half certainly inside the incident - and the clamp is said out loud, since
a model that asked for three hours, silently got one, and found nothing would
read the absence of evidence as evidence of absence.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import timedelta
from typing import Final, NamedTuple

from agent_runtime import ToolCall, ToolDefinition
from core import parse_iso, to_iso
from evidence_contract import READ_TIER_NOTICE, EvidenceWindows
from incident_events import LogsRetrieved, Narrator, RetrievalRequested
from investigation_contract import Reading, RetrievalChannel

from investigation_agent.budget import InvestigationSettings
from investigation_agent.retrieval import LogFetcher
from investigation_agent.tools.results import (
    Served,
    could_not_be_read,
    could_not_serve,
    served,
    was_already_read,
)
from investigation_agent.tools.windows import window_of, window_properties

LOGS_TOOL: Final = "get_logs"

# The argument a read is narrowed by. Named once because the schema offers it
# and the read takes it back.
CONTAINING_ARG: Final = "containing"

_NOTHING_IN_THIS_WINDOW = "(no log lines in this window)"

# What narrowing costs, said where it is offered: a read narrowed to an error's
# name leaves out the lines that are not errors, and the line deciding a cause
# is as often a warning or a notice of what changed.
_CONTAINING_DESCRIPTION = (
    "Only the lines containing this text, matched without regard to case - an error's "
    "name, a component, a flag. Every other line is left out, the service's own account "
    "of what changed among them, so read the window whole before narrowing it. Leave it "
    "out for every line."
)


def logs_tool() -> ToolDefinition:
    """The offer: read the service's own account of one window, whole or
    narrowed to the lines holding a text."""
    return ToolDefinition(
        name=LOGS_TOOL,
        description=(
            "The service's log lines over one window. This is the expensive channel "
            "and the one that says what the service actually did. Defaults to a "
            "window that starts shortly before the onset and ends at the alert. A "
            "window wider than the maximum is clamped at its start, and you are told "
            "when that happened."
        ),
        properties={
            **window_properties(),
            CONTAINING_ARG: {"type": "string", "description": _CONTAINING_DESCRIPTION}
        },
        required=[]
    )


def read_logs(call: ToolCall,
              service: str,
              onset: str,
              alert_time: str | None,
              fetch_logs: LogFetcher,
              already_read: Sequence[Reading],
              narrator: Narrator,
              settings: InvestigationSettings,
              windows: EvidenceWindows) -> Served:
    """What `service` logged over the window the model named, or the default one.

    The default starts before the onset because that is where a cause lands -
    a flag flips in a minute that still looks healthy - and ends at the alert,
    which is the one moment the service is known to have been unhealthy. With
    no alert time to end at it runs a short way past the onset instead, which
    is the same window the loop read before the model had any say.

    Narrowed where the call names a text, which is kept as written: the read
    tier matches it without regard to case, and the model is told back the
    text it asked for. A text of nothing narrows to nothing anybody meant, so
    it is refused rather than read.
    """
    containing = call.arguments.get(CONTAINING_ARG)

    if containing is not None and (not isinstance(containing, str) or not containing.strip()):
        return could_not_serve(call, (
            f"{CONTAINING_ARG} has to be some text to look for, and {containing!r} is none. "
            f"Leave it out to read every line."
        ))

    onset_at = parse_iso(onset)
    window = window_of(
        call,
        default_start=onset_at - timedelta(minutes=windows.log_initial_lookback_minutes),
        default_end=parse_iso(alert_time) if alert_time is not None
        else onset_at + timedelta(minutes=windows.log_initial_lookahead_minutes)
    )

    if isinstance(window, str):
        return could_not_serve(call, window)

    start, end = window
    earliest_affordable = end - timedelta(minutes=windows.log_max_window_minutes)
    was_clamped = start < earliest_affordable
    start = max(start, earliest_affordable)

    reading = Reading(RetrievalChannel.LOGS, to_iso(start), to_iso(end), containing)
    if was_already_read(reading, already_read):
        return could_not_serve(call, (
            f"you already read the log lines for {reading} in this investigation, and "
            f"nothing further would come back. Ask for a window you have not read, or "
            f"answer from what you have."
        ))

    narrator.say(
        RetrievalRequested,
        incident_id=narrator.incident_id,
        channel=RetrievalChannel.LOGS,
        window_start=to_iso(start),
        window_end=to_iso(end),
        containing=containing
    )
    try:
        returned = fetch_logs(service=service, window_start=to_iso(start),
                              window_end=to_iso(end), containing=containing)
    except Exception as error:
        # Reported rather than raised, for the reason an inverted window is:
        # everything already retrieved has been paid for, and the model has
        # turns left to spend on another channel. A tier that would not answer
        # is the *least* of the reasons to throw an investigation away - it says
        # nothing about the incident at all, where an inverted window at least
        # said the model had misread something.
        #
        # Never an empty window. A channel that answered with no lines is a
        # finding about the service, and the two are opposite claims that would
        # otherwise arrive identically - which is why this says which it is, to
        # the model in the result and to the page through `could_not_be_read`.
        return could_not_be_read(
            call,
            (f"the log lines from {to_iso(start)} to {to_iso(end)} could not be "
             f"read, so nothing here says what the service was reporting over "
             f"that window - it is not that there was nothing"),
            what_was_asked="the service's log lines",
            failure=error
        )

    # What the read tier says of the read is neither shown as the service's nor
    # published as it: only what the service logged is evidence.
    notices = [item.removeprefix(READ_TIER_NOTICE) for item in returned
               if item.startswith(READ_TIER_NOTICE)]
    lines = [item for item in returned if not item.startswith(READ_TIER_NOTICE)]
    shown = _the_tail_within(lines, settings.log_most_characters)
    narrator.say(
        LogsRetrieved,
        incident_id=narrator.incident_id,
        window_start=to_iso(start),
        window_end=to_iso(end),
        lines=shown.lines,
        containing=containing
    )
    # A narrowed read that found nothing says what it looked for: no line
    # holding a text is a finding about the text, not a service gone quiet.
    narrowed = f' containing "{containing}"' if containing is not None else ""
    nothing = (f'(no log lines in this window contain "{containing}")' if containing is not None
               else _NOTHING_IN_THIS_WINDOW)
    # Argus's own lines about the read before the fence, and only the service's
    # lines inside it - or, where it logged none, Argus's sentence saying so.
    said = [
        *(f"{notice}." for notice in notices),
        f"Log lines from {to_iso(start)} to {to_iso(end)}{narrowed}.",
        *([] if shown.lines else [nothing])
    ]

    if shown.left_out or shown.last_line_cut:
        said.insert(0, _what_was_left_out(shown, settings.log_most_characters))

    if was_clamped:
        said.insert(0, (
            f"The window you asked for was wider than the maximum of "
            f"{windows.log_max_window_minutes} minutes, so it was clamped at its "
            f"start. What follows is the last {windows.log_max_window_minutes} "
            f"minutes of it, and nothing before that."
        ))

    return served(call, "\n".join(shown.lines) if shown.lines else None, reading,
                  said_first=said)


class _Shown(NamedTuple):
    """What of a window's lines one read shows: its last lines, how many before
    them were left out, and whether the last line itself was cut short.

    An item of `lines` is an entry, which may run over several lines. `left_out`
    counts lines, as the sentence said of it does.
    """

    lines: list[str]
    left_out: int
    last_line_cut: bool


def _the_tail_within(lines: Sequence[str], most_characters: int) -> _Shown:
    """The window's last lines, as many whole ones as fit in `most_characters`.

    The tail rather than the head, for the reason a clamped window keeps its
    end: the end is the half certainly inside the incident. A last line longer
    than the whole ceiling is shown cut to it, from its start - which holds
    the instant it was written - since showing nothing of the window would say
    less than showing that.
    """
    kept: list[str] = []
    used = 0

    for line in reversed(lines):
        if used + len(line) > most_characters:
            break

        kept.append(line)
        used += len(line)

    if not kept and lines:
        return _Shown(lines=[lines[-1][:most_characters]],
                      left_out=_lines_in(lines[:-1]),
                      last_line_cut=True)

    return _Shown(lines=list(reversed(kept)),
                  left_out=_lines_in(lines[:len(lines) - len(kept)]),
                  last_line_cut=False)


def _lines_in(entries: Sequence[str]) -> int:
    """How many lines the entries run over, all together."""
    return sum(entry.count("\n") + 1 for entry in entries)


def _what_was_left_out(shown: _Shown, most_characters: int) -> str:
    """The model told, before any line, what this read did not show it - so a
    tail is never taken for the whole window, and the minutes left out for
    minutes the service said nothing."""
    said = [f"This window holds more than one read can show ({most_characters} "
            f"characters), so only its end is shown."]

    if shown.left_out:
        earlier = "line was" if shown.left_out == 1 else "lines were"
        said.append(f"{shown.left_out} earlier {earlier} left out; ask for a window "
                    f"ending before the first line shown to read them.")

    if shown.last_line_cut:
        said.append(f"Its last line is longer than that, and only its first "
                    f"{most_characters} characters are shown.")

    return " ".join(said)
