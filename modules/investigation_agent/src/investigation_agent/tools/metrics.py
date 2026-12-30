"""The metrics channel: the per-minute buckets the onset was located in.

The one channel that takes no window. The span is the metrics tool's own
(spec §16) and is already wider than any log window the model may ask for, so
there is nothing here for it to name - and nothing to get wrong, which is why
this channel's only refusal is of a second identical read.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Final

from agent_runtime import ToolCall, ToolDefinition
from core import the_second, to_iso
from incident_events import MetricsRetrieved, Narrator, RetrievalRequested
from investigation_contract import Reading, RetrievalChannel

from investigation_agent.minutes import (
    HOW_THE_ROWS_ARE_LAID_OUT,
    the_minutes_as_rows,
    what_an_empty_cell_is,
    what_no_minute_means,
    what_the_rules_reading_is,
)
from investigation_agent.retrieval import MetricsFetcher
from investigation_agent.tools.results import (
    Served,
    could_not_be_read,
    could_not_serve,
    served,
    was_already_read,
)

METRICS_TOOL: Final = "get_metrics"


def metrics_tool() -> ToolDefinition:
    """The offer: re-read the minutes the onset was measured from."""
    return ToolDefinition(
        name=METRICS_TOOL,
        description=(
            "Per-minute error rate, latency and request volume for the service, over "
            "the fixed span around the alert. The onset you were given was located "
            "from this. Where the alert rule that fired watches a series of its own, "
            "each minute also carries that series' value as rule_reading. Takes no "
            "window: the span is one the metrics source decides, and it is already "
            "wider than any log window you may ask for."
        ),
        properties={},
        required=[]
    )


def the_metrics_read_around(alert_time: datetime | None) -> Reading:
    """The metrics read as a reading: the span is the metrics source's, so what
    names it is the moment it was anchored on, to the second as a saved walk
    hands it back."""
    anchor = the_second(alert_time) if alert_time is not None else None

    return Reading(RetrievalChannel.METRICS, window_start=anchor)


def read_metrics(call: ToolCall,
                 service: str,
                 alert_time: datetime | None,
                 rule: str | None,
                 fetch_metrics: MetricsFetcher,
                 already_read: Sequence[Reading],
                 narrator: Narrator) -> Served:
    """The buckets of `service`, anchored on the alert as they always are, and read
    for the rule that paged as the loop's own read was - so the model's second look
    shows the same columns as its first.

    Rendered as the opening renders them, a row a minute, and not an object each: that
    is over three times the size, and the one time this read is needed, where the
    loop's own went unanswered, an answer too large to send cannot be asked for any
    narrower. What the rows cannot say of themselves is said before them, in Argus's
    own words.

    A second identical read is refused like any other: the span is fixed, so
    asking again returns the same row a minute at the same cost.
    """
    reading = the_metrics_read_around(alert_time)
    if was_already_read(reading, already_read):
        return could_not_serve(call, (
            "you already read the metrics in this investigation. The span is fixed, so "
            "asking again returns the same minutes. Read another channel, or answer "
            "from what you have."
        ))

    anchored_on = to_iso(alert_time) if alert_time is not None else None
    narrator.say(RetrievalRequested, incident_id=narrator.incident_id,
                 channel=RetrievalChannel.METRICS, window_start=anchored_on)

    try:
        buckets = fetch_metrics(service=service, alert_time=anchored_on, rule=rule)
    except Exception as error:
        # Reported rather than raised, exactly as the other channels report it,
        # and this one was the exception among them. A read that fails here
        # leaves the model mid-conversation with turns left and every minute it
        # has already retrieved still paid for - so letting it out ends the walk
        # over the one kind of failure that says nothing about the incident at
        # all. The same read failing before the conversation is already handled
        # this way, and treating it as fatal only once a model is listening is
        # the expensive way round.
        #
        # Said as a failure to read rather than as an empty window, because a
        # channel that answered with no minutes is one that works, and this is
        # one that does not: neither says how the service is doing, and they are
        # put right by different people.
        return could_not_be_read(
            call,
            ("the metrics could not be read, so nothing here says what the "
             "service's per-minute figures were - it is not that the window was "
             "empty"),
            what_was_asked="the service's metrics",
            failure=error
        )

    narrator.say(
        MetricsRetrieved,
        incident_id=narrator.incident_id,
        window_start=to_iso(buckets[0].bucket_id) if buckets else None,
        window_end=to_iso(buckets[-1].bucket_id) if buckets else None,
        buckets=list(buckets)
    )

    minutes = list(buckets)
    no_minute = what_no_minute_means(minutes, metrics_answered=True)

    if no_minute is not None:
        return served(call, None, reading, said_first=[no_minute])._replace(minutes_read=minutes)

    rules_reading = what_the_rules_reading_is(rule, minutes)

    return served(call, the_minutes_as_rows(minutes), reading, said_first=[
        f"{HOW_THE_ROWS_ARE_LAID_OUT} {what_an_empty_cell_is(minutes)}",
        *([rules_reading] if rules_reading is not None else [])
    ])._replace(minutes_read=minutes)
