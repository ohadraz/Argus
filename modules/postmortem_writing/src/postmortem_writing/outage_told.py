"""How long the service was broken, as the model is told it - or, where the
metrics stopped, the stretch they did not cover and the log lines that reach
into it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Final

from anomaly import the_end_of_the_onset
from evidence_contract import THE_MEMORY_WENT_UNREAD, ChangeEvent
from grounded_writing import Figure
from narration import what_narrowed_reads_leave_out
from postmortem_contract import ImpactExtent
from wording import as_a_sentence_goes_on, as_a_sentence_opens

from postmortem_writing.answer import LOGS_SHOW_SERVING_AS_BEFORE_FIELD
from postmortem_writing.evidence import ActionRecord, IncidentEvidence
from postmortem_writing.extent import the_extent
from postmortem_writing.figures import (
    ACTED_FIGURE,
    ARGUS_STOPPED_FIGURE,
    BACK_TO_NORMAL_FIGURE,
    BEGAN_FIGURE,
    DURATION_FIGURE,
    LOG_READING_ENDED_FIGURE,
    LOGS_REACH_UNTIL_FIGURE,
    METRICS_RESUMED_AT_FIGURE,
    METRICS_STOPPED_AT_FIGURE,
    figure_named,
    figures_of,
)
from postmortem_writing.log_groups import labels_reaching_into
from postmortem_writing.measuring import Measurements
from postmortem_writing.sections import labels_of_the_narration

# What the stretch is dated from where a change came inside the onset's minute.
# Told the onset as an instant, a model would read a flag switched on a few
# seconds into the minute it broke as a cause after its effect.
_THE_ONSET_WITH_A_CHANGE_INSIDE_ITS_MINUTE: Final = (
    "the onset, dated to its minute: a change came during that minute"
)

# Where a person's report is the end. A model told the end only as "back to
# normal" credits it to the metrics; one told nothing of how to take it called
# the report unverified, and asked for reports like it to be checked. And one
# whose report came before Argus had judged its own action said the incident
# was marked resolved before that action could be checked.
_A_REPORT_IS_NO_HYPOTHESIS: Final = (
    "their report is the end, as given. A report is not a hypothesis: do not test "
    "it against the rest of the record, and do not propose checking reports like it. "
    "Argus stopping at the report before it judged an action is the design: do not say "
    "it went wrong."
)


def the_outage_told(evidence: IncidentEvidence, measured: Measurements) -> list[str]:
    """When the service broke, when it came back, and how long that was.

    Both endpoints, and the figure between them. A duration printed beside one
    of its ends invites the subtraction and loses it: the alert is not the
    onset, they differ by however long the rule took to trip, and a reader
    taking the difference between the alert and the recovery gets a number
    Argus did not report. A stated endpoint that disagrees with a stated value
    is the same defect this whole measurement was corrected for, one field
    further on.

    The start is the onset where one was measured, and the alert where none
    was - said either way, because a stretch dated from the alert is dated
    from the wrong end and a reader has to be able to see that it was.

    Separately, whether the figure is a measurement or a floor. A duration
    ending at a recovery the metrics showed and one cut short by the metrics
    running out are different facts, and printed alike the second reads as the
    first.

    A floor ends at the end of the time Argus held the incident, said as the
    instant it was still not back by - not as when Argus stopped working on
    it, since a walk ending in a recommendation or a mitigation goes on to
    Code-Fix after it, and not as the incident closing or ending: an
    escalated incident has not closed, and a model told it had wrote that it
    had - over a blind stretch that was still running.

    None of it where the alarm was disproven, but that it was not broken: told
    it was broken from the alert for at least the seconds Argus held it, a
    model was told of a fault the window had just ruled out.
    """
    extent = the_extent(measured, disproven=evidence.disproven)
    if extent is ImpactExtent.DISPROVEN:
        return [
            "Not broken: the alarm was disproven - no minute of the window Argus read "
            "departed from the service's baseline, so there is no onset, duration or "
            "impact to report.",
            *([f"{as_a_sentence_opens(THE_MEMORY_WENT_UNREAD)}."] if measured.memory_unread else [])
        ]

    figures = figures_of(evidence, measured)
    dated_from = (
        "the alert, since no onset could be measured" if measured.onset_at is None
        else _THE_ONSET_WITH_A_CHANGE_INSIDE_ITS_MINUTE
        if _a_change_came_inside_the_minute_of(measured.onset_at, evidence.changes)
        else "the onset"
    )

    # The instant read beside the extent only so the type knows it is set: a
    # stretch the metrics did not cover always has one.
    if (extent in (ImpactExtent.METRICS_MISSING, ImpactExtent.METRICS_RESUMED)
            and (stopped := measured.metrics_stopped_at) is not None):
        # Not a stretch of trouble but a stretch the metrics did not cover. Said
        # as that, because "had not recovered" would describe a broken service,
        # and the window before the onset would read as though it were the
        # incident. And not as one nobody saw: told so, a model holding the
        # shop's own logs from inside it wrote that the record could not say how
        # the shop was doing - so the logs that reach into it are named.
        #
        # Where they resumed, said as when, and the stretch as ending there: told
        # it ran to the close, a model would be told of minutes the metrics did
        # cover. And where the rows they resumed with did not show the service
        # back to normal, that too - the stretch's end is not then the incident's.
        return [
            f"No metrics were collected from "
            f"{figure_named(METRICS_STOPPED_AT_FIGURE, figures)} ({dated_from}) "
            f"{_until_they_resumed(measured, evidence, figures)}. That "
            f"is {figure_named(DURATION_FIGURE, figures)} the metrics did not cover, not a "
            f"stretch the service is known to have spent in trouble.",
            _the_logs_reaching_into(evidence, stopped, measured.metrics_resumed_at, figures),
            # Where a line reaches in, the document says it from the answer named
            # here, which is asked for only then. Where none does, nothing is
            # known of it: told nothing either, a model is free to say the
            # service kept serving, unbounded. And how to cite them where the
            # chain says nobody saw anything wrong: those lines are what shows
            # it, so told only to say nothing of them elsewhere, a first step
            # citing them still said what they show.
            f"How the service did over that stretch is said by the document "
            f"itself, from your answer to {LOGS_SHOW_SERVING_AS_BEFORE_FIELD}: say "
            f"nothing of it anywhere else. Where the chain's first step says nobody "
            f"using the service saw anything wrong, cite those log lines for it "
            f"without saying what they show."
            if labels_reaching_into(evidence.log_entries, stopped,
                                    measured.metrics_resumed_at) else
            "Nothing is known of how the service did over that stretch: say nothing of it."
        ]

    if extent is ImpactExtent.AT_LEAST:
        return [
            f"Broken from {figure_named(BEGAN_FIGURE, figures)} ({dated_from}). The service "
            f"was not back to normal by {figure_named(ARGUS_STOPPED_FIGURE, figures)}, so it was "
            f"broken for at least "
            f"{figure_named(DURATION_FIGURE, figures)} - a lower bound, not a measurement, "
            f"and every impact figure below is bounded the same way."
        ]

    return [
        f"Broken from {figure_named(BEGAN_FIGURE, figures)} ({dated_from}) to "
        f"{figure_named(BACK_TO_NORMAL_FIGURE, figures)}, {_where_it_ended(measured, evidence)}",
        *_back_before(evidence.credited_action, measured, figures),
        f"That is {figure_named(DURATION_FIGURE, figures)}, and every impact figure below "
        f"is measured over that stretch."
    ]


def _until_they_resumed(measured: Measurements,
                        evidence: IncidentEvidence,
                        figures: Mapping[str, Figure]) -> str:
    """Where the metrics resumed, and whether the rows they resumed with
    showed the service back to normal - or, where they never did, the report
    that ended the stretch, or that they had not resumed by the close.

    Dated by the action where they came back in its minute, and said so: that
    minute holds only the seconds after it, and a look on the walk dates the
    rows by their minute - two instants for one return, unless each is named
    for what it is.

    A person's report while they were still missing ends the stretch, and
    every figure runs to it: told it ran to the close instead, the model was
    told of minutes nobody counted."""
    resumed = measured.metrics_resumed_at
    if resumed is None and measured.reported_by is not None:
        return (f"until {figure_named(BACK_TO_NORMAL_FIGURE, figures)}, the metrics still not "
                f"resumed then, {_where_it_ended(measured, evidence).removesuffix('.')}")

    if resumed is None:
        return (f"onwards: the metrics had still not resumed by "
                f"{figure_named(ARGUS_STOPPED_FIGURE, figures)}")

    acted = (" (in the minute Argus acted in, so dated to its action)"
             if resumed == evidence.first_acted_at else "")
    showed = ("showing the service back to normal" if measured.back_to_normal_at is not None
              else "not showing the service back to normal")

    return (f"until they resumed at {figure_named(METRICS_RESUMED_AT_FIGURE, figures)}{acted}, "
            f"{showed}")


def _a_change_came_inside_the_minute_of(onset_at: datetime,
                                        changes: Sequence[ChangeEvent]) -> bool:
    """Whether a change came after the onset and inside the minute it is dated
    to - which, told the onset as an instant, would read as a cause after its
    effect.

    A flag switched on a few seconds into a minute that it broke is after the
    onset's instant and before the end of its minute (`the_end_of_the_onset`).
    An onset dated to its second ends at itself, so no change is inside it."""
    return any(onset_at < change.occurred_at < the_end_of_the_onset(onset_at)
               for change in changes)


def _where_it_ended(measured: Measurements, evidence: IncidentEvidence) -> str:
    """What the end of a stretch that ended was: the metrics showing the
    service back, or a person's report - said as theirs and under the label of
    its line, never as back to normal, which is the metrics' word for it."""
    if measured.reported_by is None:
        return "when the metrics show it back to normal."

    line = evidence.resolution.line if evidence.resolution is not None else None
    cited = (f" [{labels_of_the_narration(evidence.timeline)[line]}]"
             if line is not None else "")

    return f"when {measured.reported_by} reported it resolved{cited} - {_A_REPORT_IS_NO_HYPOTHESIS}"


def _the_logs_reaching_into(evidence: IncidentEvidence,
                            metrics_stopped_at: datetime,
                            metrics_resumed_at: datetime | None,
                            figures: Mapping[str, Figure]) -> str:
    """Which log lines read reach into the stretch the metrics did not cover,
    and how far - or that none do, said rather than left out, since an absent
    list reads the same as one nobody looked for. And where no logs were read,
    that: told none reached in, a model is told logs were looked at and said
    nothing of it. A read that came back empty is a read, not that: where the
    metrics stopped, the service gone quiet in its logs too is not nobody
    having looked.

    How far as a figure: told only which lines reached in, a model wrote that
    nothing was known after the onset. And what they are: told which and how
    far, one still wrote that the service could not be seen through the
    stretch, and quoted what the lines said of it in its next sentence.

    Then where the reading ended, since where the lines stop is as often where
    the reading did as where the service did: told only how far they reach, a
    model wrote that nothing was known of the shop after them.

    And that the service was seen through them: told they are its account, a
    write-up still said it kept serving while it went unobserved, citing them.
    Up to where they reach and no further - where they end before the reading
    did, the service may have stopped with its metrics.
    """
    if (not evidence.log_entries and evidence.log_reading_ended is None
            and not evidence.logs_narrowed_to):
        return "No logs were read."

    labels = labels_reaching_into(evidence.log_entries, metrics_stopped_at, metrics_resumed_at)
    reached = (
        f"Log lines read reach into it until {figure_named(LOGS_REACH_UNTIL_FIGURE, figures)}: "
        f"{', '.join(f'[{label}]' for label in labels)}. They are the service's own account "
        f"of that stretch: what they report there is what is known of how it was doing, "
        f"and up to then the service was seen through them."
        if labels else "No log line read reaches into it."
    )

    narrowed = (f" {what_narrowed_reads_leave_out(evidence.logs_narrowed_to)}"
                if evidence.logs_narrowed_to else "")

    return f"{reached}{_where_the_reading_ended(evidence, figures)}{narrowed}"


def _where_the_reading_ended(evidence: IncidentEvidence, figures: Mapping[str, Figure]) -> str:
    """Where the furthest whole read of the logs ended, as a sentence to follow
    the lines' own - and at the alert, where it ended there, which is where it
    ends unless the investigation asked for more. Nothing where no whole read
    is recorded.

    Said of whole reads where any read was narrowed: a narrowed read past it
    read something after it, and "nothing after that was read" would not be
    true."""
    if evidence.log_reading_ended is None:
        return ""

    when = (", when the alert was raised" if evidence.log_reading_ended == evidence.alerted_at
            else "")
    whole = " whole" if evidence.logs_narrowed_to else ""

    return (f" The logs were read{whole} up to "
            f"{figure_named(LOG_READING_ENDED_FIGURE, figures)}{when} - "
            f"nothing after that was read{whole}.")


def _back_before(credited: ActionRecord | None,
                 measured: Measurements,
                 figures: Mapping[str, Figure]) -> list[str]:
    """That the service was back before the action credited with bringing it
    back - or nothing, where it was not.

    Said rather than left to the two times: a model shown an action credited
    with a recovery credits it, whatever order the times beside it are in.
    """
    if not measured.back_before_the_action or credited is None:
        return []

    return [
        f"It was back to normal by {figure_named(BACK_TO_NORMAL_FIGURE, figures)}, before "
        f"{figure_named(ACTED_FIGURE, figures)}, when Argus "
        f"{as_a_sentence_goes_on(credited.action)} - the action credited with ending it: "
        f"the metrics show the service back before that action, not because of it."
    ]
