"""What is said of the write-up: the postmortem written, and the executive
synopsis written from it or withheld.
"""

from __future__ import annotations

from typing import assert_never

from incident_events import ExecutiveSynopsisWithheld, ExecutiveSynopsisWritten, PostmortemWritten

from narration.lines import Said
from narration.voices import POSTMORTEM

# This context's events, by which `narrating` hands one here.
WriteUpEvent = (
    PostmortemWritten
    | ExecutiveSynopsisWritten
    | ExecutiveSynopsisWithheld
)


def said_of_write_up(event: WriteUpEvent) -> Said:
    """What is said of one event of this context, and by whom."""
    match event:
        case PostmortemWritten():
            return _said_of_postmortem_written(event)
        case ExecutiveSynopsisWritten():
            return _said_of_executive_synopsis_written(event)
        case ExecutiveSynopsisWithheld():
            return _said_of_executive_synopsis_withheld(event)
        case _:
            assert_never(event)


def _said_of_postmortem_written(event: PostmortemWritten) -> Said:
    who = POSTMORTEM
    # The cause is marked because it is what a reader scanning a list
    # of endings is looking for - inside the summary, which says it.
    # Where there is none the line still exists, and an empty mark
    # simply marks nothing.
    emphasis = event.cause_in_plain_words or ""
    text = _the_postmortem_in_short(event)

    return Said(who=who, text=text, emphasis=emphasis)


def _said_of_executive_synopsis_written(event: ExecutiveSynopsisWritten) -> Said:
    who = POSTMORTEM
    # No word of it: it shows pay, and is for the people it is sent to.
    text = "Wrote the executive synopsis"

    return Said(who=who, text=text)


def _said_of_executive_synopsis_withheld(event: ExecutiveSynopsisWithheld) -> Said:
    who = POSTMORTEM
    text = f"Withheld the executive synopsis - {event.reason}"

    return Said(who=who, text=text)


def _the_postmortem_in_short(event: PostmortemWritten) -> str:
    """The write-up in the few lines a reader stops at: its summary, and the
    minutes people spent on it.

    The summary and no more of the document: it already says the cause in
    plain words and what customers lost, as the page says it - and said again
    beside it, each was said twice, the loss the second time as a final
    figure where the summary says a floor. A postmortem with no summary is
    still a postmortem, and the line says it was written and nothing it did
    not say.
    """
    said = [
        f"Wrote the postmortem - {event.executive_summary}" if event.executive_summary
        else "Wrote the postmortem"
    ]

    # Not at zero: nobody paged, or nobody engaged, is no news in a channel.
    if event.engineer_minutes:
        said.append(f"{event.engineer_minutes} engineer minutes spent on it")

    return "\n".join(said)
