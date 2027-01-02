"""The log channel: what the service itself said, over one window.

The expensive channel, and the only one with a ceiling. A window wider than
the maximum is served its end, because the tail is the half certainly inside the
incident - the read tier cuts it, and the model is told, since one that asked for
three hours, silently got one, and found nothing would read the absence of
evidence as evidence of absence.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Final, NamedTuple

from agent_runtime import ToolCall, ToolDefinition
from agent_runtime.json_schema import DESCRIPTION_KEY, STRING_TYPE, TYPE_KEY
from core import to_iso
from evidence_contract import DatedEntry, EvidenceWindows, LogsRead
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

_NOTHING_IN_THIS_WINDOW: Final = "(no log lines in this window)"

# What narrowing costs, said where it is offered: a read narrowed to an error's
# name leaves out the lines that are not errors, and the line deciding a cause
# is as often a warning or a notice of what changed.
_CONTAINING_DESCRIPTION: Final = (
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
            CONTAINING_ARG: {TYPE_KEY: STRING_TYPE, DESCRIPTION_KEY: _CONTAINING_DESCRIPTION}
        },
        required=[]
    )


def read_logs(call: ToolCall,
              service: str,
              onset: datetime,
              alert_time: datetime | None,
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

    window = window_of(
        call,
        default_start=onset - timedelta(minutes=windows.log_initial_lookback_minutes),
        default_end=alert_time if alert_time is not None
        else onset + timedelta(minutes=windows.log_initial_lookahead_minutes)
    )

    if isinstance(window, str):
        return could_not_serve(call, window)

    # What the read tier will serve of it, by the rule it serves by: a read is
    # announced, and told from one already made, by the minutes it brings back.
    to_be_served = windows.the_log_window_served(window)
    start, end = to_be_served.start, to_be_served.end
    announced = Reading(RetrievalChannel.LOGS, start, end, containing)
    if was_already_read(announced, already_read):
        return could_not_serve(call, (
            f"you already read the log lines for {announced} in this investigation, and "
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
        read = fetch_logs(service=service, window=window, containing=containing)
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

    # What the read tier says of the read is said before the fence, and never
    # published: only what the service logged is evidence.
    shown = _the_tail_within(read.entries, settings.log_most_characters)
    narrator.say(
        LogsRetrieved,
        incident_id=narrator.incident_id,
        window_start=to_iso(read.window.start),
        window_end=to_iso(read.window.end),
        entries=shown.entries,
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
        *read.remarks,
        f"Log lines from {to_iso(read.window.start)} to {to_iso(read.window.end)}{narrowed}.",
        *([] if shown.entries else [nothing])
    ]

    if shown.left_out or shown.last_line_cut:
        said.insert(0, _what_was_left_out(shown, settings.log_most_characters))

    if read.window.start > window.start:
        said.insert(0, _the_start_left_out(read))

    return served(
        call,
        "\n".join(str(entry) for entry in shown.entries) if shown.entries else None,
        Reading(RetrievalChannel.LOGS, read.window.start, read.window.end, containing),
        said_first=said
    )


def _the_start_left_out(read: LogsRead) -> str:
    """The model told, before anything else, that the window it asked for was not
    served whole - from the window that was, whichever ceiling cut it."""
    minutes = (read.window.end - read.window.start) // timedelta(minutes=1)

    return (f"The window you asked for was wider than the maximum of {minutes} minutes, so it "
            f"was clamped at its start. What follows is the last {minutes} minutes of it, and "
            f"nothing before that.")


class _Shown(NamedTuple):
    """What of a window's entries one read shows: its last ones, how many lines
    before them were left out, and whether the last entry itself was cut short.

    An entry may run over several lines, and `left_out` counts lines, as the
    sentence said of it does.
    """

    entries: list[DatedEntry]
    left_out: int
    last_line_cut: bool


def _the_tail_within(entries: Sequence[DatedEntry], most_characters: int) -> _Shown:
    """The window's last entries, as many whole ones as fit in `most_characters`,
    each counted as it is said: its time included.

    The tail rather than the head, for the reason a clamped window keeps its
    end: the end is the half certainly inside the incident. A last entry longer
    than the whole ceiling is shown cut to it, from its start, since showing
    nothing of the window would say less than showing that.
    """
    kept: list[DatedEntry] = []
    used = 0

    for entry in reversed(entries):
        if used + len(str(entry)) > most_characters:
            break

        kept.append(entry)
        used += len(str(entry))

    if not kept and entries:
        return _Shown(entries=[_cut_to(most_characters, entries[-1])],
                      left_out=_lines_in(entries[:-1]),
                      last_line_cut=True)

    return _Shown(entries=list(reversed(kept)),
                  left_out=_lines_in(entries[:len(entries) - len(kept)]),
                  last_line_cut=False)


def _cut_to(most_characters: int, entry: DatedEntry) -> DatedEntry:
    """`entry` with as much of its text as fits in `most_characters` beside its
    time, which is never cut."""
    its_time = len(str(entry)) - len(entry.text)

    return DatedEntry(at=entry.at, text=entry.text[:max(0, most_characters - its_time)])


def _lines_in(entries: Sequence[DatedEntry]) -> int:
    """How many lines the entries run over, all together."""
    return sum(entry.text.count("\n") + 1 for entry in entries)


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
