"""The change channel: what changed on the service, over its own wide window.

No ceiling, deliberately. The log ceiling exists because log lines are
millions where changes are a handful, and applying it here would silence the
one channel that exists to reach past it - the lag between a change and the
symptoms it produces is unbounded.

A source that cannot be reached raises, and is meant to - it is answered here
rather than passed on. What the raising is for is a distinction, not an exit:
"nothing changed" is a conclusion something acts on, so a source that was never
read must not arrive looking like one that was read and found empty. A result
saying which of the two it is keeps that whole, and keeps the turns the model
has left to spend on another channel.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Final

from agent_runtime import ToolCall, ToolDefinition
from anomaly import the_end_of_the_onset
from core import the_second, to_iso
from evidence_contract import EvidenceWindows
from incident_events import ChangesRetrieved, Narrator, RetrievalRequested
from investigation_contract import MinutesSinceTheOnset, Reading, RetrievalChannel

from investigation_agent.retrieval import ChangeFetcher
from investigation_agent.tools.results import (
    Served,
    could_not_be_read,
    could_not_serve,
    served,
    was_already_read,
)
from investigation_agent.tools.windows import window_of, window_properties

CHANGES_TOOL: Final = "get_changes"

_NOTHING_IN_THIS_WINDOW = "(nothing changed in this window)"


def changes_tool() -> ToolDefinition:
    """The offer: read what changed, over a window the logs could not afford."""
    return ToolDefinition(
        name=CHANGES_TOOL,
        description=(
            "What changed on the service over one window - deploys and other "
            "recorded changes. Sparse where the logs are dense, so the window can be "
            "far wider. Defaults to a long lookback ending with the onset, because a "
            "change made after the incident began did not begin it - or at the alert "
            "where no reading covers the incident's minutes, since what ended the "
            "readings lies at or after the last one."
        ),
        properties=window_properties(),
        required=[]
    )


def read_changes(call: ToolCall,
                 service: str,
                 onset: datetime,
                 alert_time: datetime | None,
                 *,
                 minutes_since_the_onset: MinutesSinceTheOnset,
                 fetch_change_events: ChangeFetcher,
                 already_read: Sequence[Reading],
                 narrator: Narrator,
                 windows: EvidenceWindows) -> Served:
    """The changes on the service over the window the model named, or the
    default one.

    The default ends with the onset (`the_end_of_the_onset`): a change made
    after the incident began did not begin it, and offering later ones invites
    attribution by mere proximity - which is the one mistake this channel is
    most likely to produce. With its minute where the onset is dated to one,
    because a flag switched on a few seconds into a minute breaks that minute,
    and a window ended at the minute's start would leave out the change that
    began it. It reaches back by the configured lookback rather than by
    anything the log window uses, because how far back a cause may plausibly
    lie is the operator's judgement, not something inferable from the metrics.

    Where the service published none of the incident's own minutes it ends at the
    alert instead. An onset dated off a window that stops is the last reading
    before the evidence ran out, which bounds when the incident began from
    below rather than naming it - and what ended the readings is the change, so
    the change lies at or after that reading. Ending at the onset there would
    exclude, by construction, the only change that could explain the incident,
    and this channel would come back empty on the one incident whose whole
    evidence is that the readings stop. The alert is the bound that still
    holds: nothing after it began something it already reports.

    Asked of what the metrics answered rather than of whether the onset was
    measured, because those differ on two incidents. Where nobody could read
    the metrics nothing is known to have stopped, so the onset stands. And a
    weekly integrity check states an onset nothing measured either, and states
    it about minutes the window covers perfectly well - so its onset is
    testimony about when the fault began, the window it names is an hour rather
    than a week, and moving its end to the alert would ask what changed during
    the discovery instead of during the fault.
    """
    # The alert is the ceiling only where there is one to use. An alert that
    # never said when it fired leaves the onset as the only instant there is,
    # and a window ending nowhere is not an improvement on one ending early.
    the_incident_could_have_begun_until = (
        alert_time
        if (minutes_since_the_onset is MinutesSinceTheOnset.NONE_PUBLISHED
            and alert_time is not None)
        else the_end_of_the_onset(onset)
    )
    window = window_of(
        call,
        default_start=onset - timedelta(minutes=windows.change_lookback_minutes),
        default_end=the_incident_could_have_begun_until
    )

    if isinstance(window, str):
        return could_not_serve(call, window)

    start, end = window
    reading = Reading(RetrievalChannel.CHANGES, the_second(start), the_second(end))
    if was_already_read(reading, already_read):
        return could_not_serve(call, (
            f"you already read the changes for {reading} in this investigation, and "
            f"nothing further would come back. Ask for a window you have not read, or "
            f"answer from what you have."
        ))

    narrator.say(
        RetrievalRequested,
        incident_id=narrator.incident_id,
        channel=RetrievalChannel.CHANGES,
        window_start=to_iso(start),
        window_end=to_iso(end)
    )
    try:
        changes = fetch_change_events(service, to_iso(start), to_iso(end))
    except Exception as error:
        # The source raises rather than answering emptily, and this is where that
        # lands. What the raising is for is the distinction below: "nothing
        # changed" is a conclusion something acts on, so a window nobody could
        # ask about must never arrive looking like a window with nothing in it -
        # and the text says which of the two this is, in as many words.
        #
        # Reported rather than passed on, though. Letting it through was a
        # stronger claim than the one the raising makes: it ended the
        # investigation, threw away every minute already paid for, and left
        # nothing on the page saying why. The distinction survives a failed
        # result; the investigation does not survive an exception.
        return could_not_be_read(
            call,
            (f"the changes to {service} from {to_iso(start)} to {to_iso(end)} "
             f"could not be read, so nothing here says what changed over that "
             f"window - it is not that nothing did"),
            what_was_asked=f"what changed on {service}",
            failure=error
        )

    narrator.say(
        ChangesRetrieved,
        incident_id=narrator.incident_id,
        window_start=to_iso(start),
        window_end=to_iso(end),
        changes=list(changes)
    )

    header = f"Every recorded change to {service} from {to_iso(start)} to {to_iso(end)}."
    if not changes:
        return served(call, None, reading, said_first=[header, _NOTHING_IN_THIS_WINDOW])

    # Less where a person opens each change: that is for a reader of the
    # document, and bears on no cause.
    return served(call,
                  json.dumps([change.model_dump(exclude={"revision_source"})
                              for change in changes], indent=2),
                  reading,
                  said_first=[header])
