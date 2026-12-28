"""How bad it was: one card per figure, the figure first, and what the alert
found where the damage is not a rate - how long requests took and the series
its rule pages on among the figures, where those got worse.

A figure that could not be measured is said not to have been, never shown as a
zero: a reader must not have to guess whether nothing was lost or nothing was
known.
"""

from __future__ import annotations

from typing import Final

from core.models import AlarmClaim, Alert
from evidence_contract import Unit
from narration import (
    NOT_TOLD_APART,
    level_said_in,
    said_as_a_share,
    said_as_money,
    what_narrowed_reads_leave_out,
)
from postmortem_contract import Impact, ImpactExtent, LogsInTheGap, PostmortemDocument
from pydantic import BaseModel, ConfigDict
from wording import said_as_a_time

from postmortem_rendering.formatting import as_span
from postmortem_rendering.lines import Line, Role, Run

# Where a stretch starts, as the cards and the note say it: at the onset, or
# at the alert where no onset was measured - which the head says as "onset
# unknown", and a card saying "since onset" beside it names a start nobody saw.
_THE_ONSET: Final = "onset"
_THE_ALERT: Final = "the alert"


class Card(BaseModel):
    """One figure and what it is, the figure first.

    `note` is what supports the figure without being it - a worst minute, a
    rule's line - said quieter under the label, so the label stays a name for
    the figure rather than more figures. `None` where there is nothing to add.

    `loss_is` says whether a loss is measured or a lower bound, for a
    destination that marks which; `None` on every other card, and on a loss
    nobody estimated.
    """

    model_config = ConfigDict(frozen=True)

    value: str
    label: str
    note: str | None = None
    loss_is: str | None = None


class ImpactSection(BaseModel):
    """The cards, what the alert found, and what a duration the metrics carry
    nothing of measures - each of the last two `None` where there is nothing
    to say.

    `finding_label` is the label a citation of what the alert said goes by,
    where the finding is said here: this is then the one place the alert's
    words are, and a citation of them leads here.

    `duration_card`, `peak_card` and `loss_card` are three of `cards` by what
    they show, for a reader that asks for a figure rather than a tile - where
    a card's place would change with every card before it. The peak's `None`
    where no rise was measured and one card says so instead, and for a
    disproven alarm, which shows neither a peak nor a loss; the loss's `None`
    for a disproven alarm alone."""

    model_config = ConfigDict(frozen=True)

    cards: tuple[Card, ...]
    duration_card: Card
    peak_card: Card | None
    loss_card: Card | None
    finding: str | None
    metrics_missing: str | None
    finding_label: str | None = None
    # What the service's own logs show where the metrics stopped, beside the
    # note on what the duration measures; `None` where they never stopped.
    logs_in_the_gap: Line | None = None


def the_impact(postmortem: PostmortemDocument, alert: Alert) -> ImpactSection:
    """How long, how badly, how many and how much - and what the alert itself
    found, which is the one measurement there is where the damage is not a
    rate.

    Only from an alert reporting a finding of its own. A rule watching a series
    says what it pages on, not what it found, and under "found" its condition
    reads as a measurement of this incident: what it found is the series' own
    card, and its words are Detection's row of what the alert said.

    "At least" on the loss where the incident never ended: the takings were
    counted up to where the read stopped, with the incident still going there -
    whether the metrics showed it still broken, stopped, or resumed without
    showing it back. The duration's own floor is its card's.

    Every stretch from the alert where no onset was measured, since that is
    where it was measured from.
    """
    impact = postmortem.impact
    start = _THE_ALERT if _no_onset_was_measured(postmortem) else _THE_ONSET
    ended = postmortem.the_impact_ended()
    a_lower_bound = impact is not None and not ended
    found = the_alert_s_own_finding(alert)
    said = postmortem.detection.said if postmortem.detection else None
    # Of a disproven alarm, that there was none, and the minutes its claim was
    # judged on: a failure rate, a count and a loss of an incident that never
    # happened read as figures nobody measured.
    disproven = impact is not None and impact.extent is ImpactExtent.DISPROVEN
    duration = _the_duration(impact, start, ended=ended)
    no_rise = _no_rise_measured(impact, start)
    peak, failed = _the_peak_and_count(impact)
    loss = _the_loss(postmortem, a_lower_bound=a_lower_bound)

    return ImpactSection(
        cards=((duration, *_the_rules_series_before_the_alert(impact))
               if disproven else
               (duration,
                *((no_rise,) if no_rise is not None else (peak, failed)),
                *_the_latency(impact, start),
                *_the_rules_series(impact, start),
                loss)),
        duration_card=duration,
        peak_card=None if disproven or no_rise is not None else peak,
        loss_card=None if disproven else loss,
        finding=f"What the alert found: {found}" if found else None,
        metrics_missing=(_the_metrics_missing(start,
                                              resumed=impact.extent is ImpactExtent.METRICS_RESUMED,
                                              ended=ended)
                         if impact and impact.extent in (ImpactExtent.METRICS_MISSING,
                                                         ImpactExtent.METRICS_RESUMED)
                         else None),
        finding_label=said.label if found and said else None,
        logs_in_the_gap=_the_logs_in_the_gap(impact))


def the_alert_s_own_finding(alert: Alert) -> str | None:
    """What the alert found, where it reports a finding of its own - said
    under Impact, and so nowhere else - or `None` where it watched a series and
    said its condition, or said nothing."""
    return (alert.summary
            if alert.summary and alert.claim is AlarmClaim.ITS_OWN_FINDING else None)


def _no_onset_was_measured(postmortem: PostmortemDocument) -> bool:
    """Whether the incident is dated from its alert, as Detection records it -
    the same onset the head reads off the timeline."""
    return postmortem.detection is not None and postmortem.detection.onset_at is None


def _the_metrics_missing(start: str, *, resumed: bool, ended: bool) -> str:
    """What a duration the metrics carry no minute of measures, said under it:
    what was missing is the metrics, not sight of the service - its logs and
    its takings may well cover the stretch, and the cause and the loss say what
    they saw. How long they were missing where they `resumed`, until the report
    that `ended` it where they never did, and how long by the close where
    nothing ended it."""
    where = "the onset" if start == _THE_ONSET else start
    how_long = ("they were missing, until they resumed" if resumed
                else "they were missing, until it was reported resolved" if ended
                else "they had been missing by the close")

    return (f"The metrics stop at {where}, so the duration is how long {how_long} - not a "
            f"stretch the service is known to have spent broken.")


def _before_and_while_broken(start: str) -> str:
    """What a card's "this to that" compares, said once so the two cards that
    compare levels say it alike."""
    return f"before {start} and while broken on average"


def _the_duration(impact: Impact | None, start: str, *, ended: bool) -> Card:
    """How long, said by where it ends. Back to normal only where it got back:
    a failure still going when the metrics ran out, and metrics still missing
    when the incident closed, are each a floor - labelled as ending back
    to normal, they name an end the incident never had. And an end a person
    reported is said as their report: back to normal is what the metrics
    showing it means, and they showed nothing of this end - which holds for
    metrics still missing when a person reported it over, an end that
    `ended` says the stretch had. Metrics that resumed end the stretch they
    were missing for, which is no floor. Each from `start`."""
    until_back_to_normal = f"{start} until back to normal"

    if impact is None:
        return Card(value="not measured", label=until_back_to_normal)

    span = as_span(impact.duration)
    match impact.extent:
        case ImpactExtent.MEASURED:
            return Card(value=span, label=until_back_to_normal)
        case ImpactExtent.REPORTED:
            return Card(value=span, label=f"{start} until reported resolved")
        case ImpactExtent.AT_LEAST:
            return Card(value=f"at least {span}", label=f"since {start}, still not back to normal")
        case ImpactExtent.METRICS_MISSING if ended:
            return Card(value=span, label=f"{start} until reported resolved, metrics missing")
        case ImpactExtent.METRICS_MISSING:
            return Card(value=f"at least {span}", label=f"since {start}, metrics missing")
        case ImpactExtent.METRICS_RESUMED:
            return Card(value=span, label=f"{start} until the metrics resumed")
        case ImpactExtent.DISPROVEN:
            return Card(value="none", label="the alarm was disproven")


def _no_rise_measured(impact: Impact | None, start: str) -> Card | None:
    """Where no rise in failed requests was measured, one card saying whether
    they did not rise or nobody can tell, as the brief says it - in place of
    the peak and the count; `None` where they rose.

    Failed requests that did not rise are no harm, and a count of them under
    Impact reads as one: the requests that failed at the rate they always do.
    Nor are ones that rose by no more than nobody can tell from the rate's own
    variation: a peak and a count there read as a rise the brief denies. Left
    off instead, the rate reads as one nobody measured. A document written
    before the levels were carried shows the two cards it always did. Said as
    the series' card says its levels: the one before, then the one while
    broken. Where the second is the higher and that was no rise, the note says why
    not, since "no rise" beside a figure that went up reads as a mistake.
    """
    levels = impact.error_rates if impact else None

    if levels is None or levels.rose is True:
        return None

    if levels.rose is None:
        note = NOT_TOLD_APART
    elif levels.while_broken > levels.before:
        note = "within its normal variation"
    else:
        note = "no rise"

    return Card(value=f"{said_as_a_share(levels.before)} to {said_as_a_share(levels.while_broken)}",
                label=f"error rate, {_before_and_while_broken(start)}",
                note=note)


def _the_peak_and_count(impact: Impact | None) -> tuple[Card, Card]:
    """The failed requests at their worst and in all."""
    peak = impact.peak_error_rate if impact else None
    failed = impact.requests_failed if impact else None

    return (Card(value=said_as_a_share(peak) if peak is not None else "not measured by the metrics",
                 label="peak error rate"),
            Card(value=f"{failed:,}" if failed is not None else "not counted by the metrics",
                 label="requests failed"))


def _the_logs_in_the_gap(impact: Impact | None) -> Line | None:
    """What the service's own logs show of the stretch its metrics missed,
    said beside the cards that say what the metrics did not measure - which
    rows reach in and how far, said once, and where the reading of them
    ended, since where the lines stop is as often where the reading did.
    `None` where the metrics never stopped.

    Each row by its label, leading to it: the rows are where a reader checks
    what the logs said there. And said where they show nothing: a note silent
    on the logs reads the same as one whose logs nobody looked at.

    Then whether they show the service serving as before, where that was
    asked - after where they reach and where the reading ended, so it is
    bounded by both without saying either again.
    """
    logs = impact.logs_in_the_gap if impact else None

    if logs is None:
        return None

    if not logs.read:
        return Line(runs=(Run(text="No logs were read."),))

    reached: tuple[Run, ...] = (Run(text="No log line read reaches into the stretch the metrics "
                                         "missed."),)
    if logs.labels and logs.reach_until is not None:
        cited = [run for label in logs.labels
                 for run in (Run(text=", "), Run(text=label, role=Role.CITATION, address=label))]
        reached = (Run(text="The service's own logs reach into the stretch the metrics missed "
                            "until "),
                   Run.a_moment(logs.reach_until),
                   Run(text=": "),
                   *cited[1:],
                   Run(text="."))

    serving = _whether_serving_as_before(logs)
    # Where any read was narrowed, what those reads cannot say, after where the
    # whole reads ended: a line they did not return may still have been logged.
    narrowed = ((Run(text=f" {what_narrowed_reads_leave_out(logs.narrowed_to)}"),)
                if logs.narrowed_to else ())

    if logs.read_until is None:
        return Line(runs=(*reached, *narrowed, *serving))

    who_read = "They were" if logs.labels else "The logs were"
    # Whole reads, where any was narrowed: a narrowed read may have run past
    # where they ended.
    whole = " whole" if logs.narrowed_to else ""
    when = ", when the alert was raised" if logs.read_until_the_alert else ""
    # Once where the reading ended where they reach: said twice, one instant
    # reads as two facts.
    read_until = (Run(text="then"),) if logs.read_until == logs.reach_until else (
        Run.a_moment(logs.read_until),)

    return Line(runs=(*reached,
                      Run(text=f" {who_read} read{whole} up to "),
                      *read_until,
                      Run(text=f"{when}."),
                      *narrowed,
                      *serving))


def _whether_serving_as_before(logs: LogsInTheGap) -> tuple[Run, ...]:
    """Whether the rows reaching in show the service serving as before - or
    nothing, where that was not asked."""
    if logs.serving_as_before is None:
        return ()

    return (Run(text=" As far as they show, the service went on serving as it had before "
                     "the metrics stopped."
                if logs.serving_as_before else
                " They do not show the service serving as it had before the metrics "
                "stopped."),)


def _the_latency(impact: Impact | None, start: str) -> tuple[Card, ...]:
    """How long requests took at each quantile carried, one card each - none
    where nothing was carried, since requests that took no longer are no harm.

    Said as the series' card says its levels: before, then while broken on
    average, the worst minute in the note - in milliseconds, which a latency is
    measured in. Before the series' card: what the people using the service
    felt, then what paged.
    """
    if impact is None:
        return ()

    def said(level: float) -> str:
        return level_said_in(level, Unit.MILLISECONDS)

    return tuple(Card(value=f"{said(latency.before)} to {said(latency.while_broken)}",
                      label=f"{latency.quantile} latency, {_before_and_while_broken(start)}",
                      note=f"worst minute {said(latency.at_its_worst)}")
                 for latency in impact.latency_harm)


def _the_rules_series(impact: Impact | None, start: str) -> tuple[Card, ...]:
    """The series the paging rule evaluates, where it got worse - none where it
    held, since nothing is not a harm.

    The figure is the level before and the level while broken, in that order:
    a level alone is no harm until it is set against the one before, and the
    order says which way it went, whichever way is worse. Said as what the
    alert watches, since only the rule knows what the series measures - the
    alert's name is the document's title, and in a card too narrow for it the
    PDF breaks it mid-word. In the unit the rule's panel or its metric's name
    says, and in plain numbers where neither says one; each written as the
    prose writes a level, so the card and the sentence beside it are one
    figure. On average while broken, as the error
    rate is, with the worst minute in the note: one minute alone overstates
    the stretch.

    And the line the rule pages past, in the same unit, where it was read: the
    alert's words may say "80%" of a series written as 0.459, and the line lets
    a reader bridge the two without the page guessing a unit.

    Without the worst minute where the series is the error rate itself: that is
    the peak error rate, on its own card already. And no card at all there where
    no rise was measured: the error rate's card says its levels already, and
    beside it as "got worse" they read as the harm it says they were not.
    """
    harm = impact.rule_series_harm if impact else None

    if harm is None:
        return ()

    levels = impact.error_rates if impact else None
    if harm.is_the_error_rate and levels is not None and levels.rose is not True:
        return ()

    def said(level: float) -> str:
        return level_said_in(level, harm.unit)

    def said_as_measured(level: float) -> str:
        return said_as_a_share(level) if harm.is_the_error_rate else said(level)

    worst = [] if harm.is_the_error_rate else [f"worst minute {said(harm.at_its_worst)}"]
    line = [f"the rule's line is {said(harm.line)}"] if harm.line is not None else []

    return (Card(value=f"{said_as_measured(harm.before)} to {said_as_measured(harm.while_broken)}",
                 label=f"what the alert watches, {_before_and_while_broken(start)}",
                 note="; ".join([*worst, *line]) or None),)


def _the_rules_series_before_the_alert(impact: Impact | None) -> tuple[Card, ...]:
    """What the paging rule's series read over the minutes it looked at before
    it fired - the grounds a disproof rests on, in figures - from its lowest to
    its highest, with the line it pages past. None where it went unread.

    Said as the series' card of harm says it: in its unit, as the error rate
    where it is the error rate, and as what the alert watches. The minutes by
    their times alone: the head says the day.
    """
    read = impact.before_the_alert if impact else None

    if read is None:
        return ()

    def said(level: float) -> str:
        return level_said_in(level, read.unit)

    def said_as_measured(level: float) -> str:
        return said_as_a_share(level) if read.is_the_error_rate else said(level)

    return (Card(value=f"{said_as_measured(read.lowest)} to {said_as_measured(read.highest)}",
                 label=(f"what the alert watches, {said_as_a_time(read.first_minute)} to "
                        f"{said_as_a_time(read.last_minute)}"),
                 note=f"the rule's line is {said(read.line)}" if read.line is not None else None),)


def _the_loss(postmortem: PostmortemDocument, *, a_lower_bound: bool) -> Card:
    """What customers' failures cost, to the cent, in its currency.

    No loss is said as none rather than as an amount: "at least 0.00" is true
    and reads as a figure nobody filled in. "So far" keeps what the "at least"
    says of an incident still going when the takings were counted.
    """
    label = "customer loss (estimated)"
    loss = postmortem.customer_loss_estimate

    if loss is None:
        return Card(value="not estimated", label=label)

    loss_is = "a lower bound" if a_lower_bound else "measured"

    if loss == 0:
        return Card(value="none so far" if a_lower_bound else "none", label=label, loss_is=loss_is)

    amount = said_as_money(loss, postmortem.estimate_currency)

    return Card(value=f"at least {amount}" if a_lower_bound else amount,
                label=label,
                loss_is=loss_is)
