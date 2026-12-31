"""Everything about an incident that is a number, read before anything is asked
of a model.

One function, because the figures are not independent: the loss is the
incident's hours against the same hours whole weeks earlier, beyond how far
those differ from the same hours as far back again; every window is dated from
the same instant,
and the currency the answer is published in is a property of the table that
converted them. Measured separately they could disagree with each other, and a
document whose duration and whose loss describe different incidents is worse
than one carrying neither.

Which is why recovery is found here, once, and every window below is bounded by what it
says, never by the close, for the reason `incident_cost.loss` gives. It is a property of
the incident like the onset beside it, and a fact about the service rather than about
Argus. A duration measured to recovery beside a rise measured to the close would be the
two-incidents-on-one-page failure this function exists to prevent.

Two clocks leave here, named as two. How long the service was broken is a fact
about the fault; how long Argus held the incident is a fact about the
response, and the second never stands in for the first.

One cost in money: what the outage cost customers. What the response cost is
measured here in people and minutes, and priced only by the executive synopsis,
since the postmortem's readers are the people it would price.

Every source is asked once and what it answered is kept, for the reason
`incident_cost.loss` gives.

`None` is never zero here. A source that could not be read leaves its figure
absent, and the absence carries as far as the page - an unreadable payment
provider must not become a postmortem reporting that the incident cost nothing.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from typing import NamedTuple

from anomaly import AnomalyThresholds, find_back_to_normal, find_recovery
from core import the_second
from evidence_contract import (
    AlertRuleStanding,
    Measure,
    MetricBucket,
    SeriesQuery,
    Unit,
    Window,
    memory_was_read_throughout,
)
from incident_cost import RateTable, estimate_loss
from pydantic import BaseModel, Field

from postmortem_writing.estimate import (
    BASELINE_WINDOW,
    DemandLevels,
    ErrorRates,
    LatencyLevels,
    RuleSeriesLevels,
    RuleSeriesSpan,
    Unmeasured,
    a_line_was_read,
    calm_to_read_for,
    demand_over,
    duration_in_hours,
    error_rates_over,
    first_minute_past_its_line,
    latency_over,
    rule_held_before_the_onset,
    rule_series_before,
    rule_series_over,
    why_no_error_rates,
)
from postmortem_writing.evidence import IncidentEvidence
from postmortem_writing.sources import EngagementAnswer, NotPaged, Sources


class WatchedSeries(BaseModel):
    """The series an alert rule's condition is evaluated over."""

    # The query is what names it: the alert's words are its condition. `None`
    # where no one series could be followed in the rule.
    query: SeriesQuery | None = None
    # Read off the rule's panel or its metric's name, and `None` where neither
    # said one.
    unit: Unit | None = None
    # Whether it is the very query the error rate is read by: then what the rule
    # watched is the error rate, already said as one.
    is_the_error_rate: bool = False
    # Whether it is one of the queries a latency is read by: then what the rule
    # watched is how long requests took, already said at its levels.
    is_a_latency: bool = False


class PagingRule(BaseModel):
    """The rule that paged, as it is defined: when it fires, and what it watches.
    What its series did is read off the minutes, and is the incident's."""

    # How long it waits with its condition holding before it fires - part of the
    # time from the onset to the alert.
    waits: timedelta
    # How far back its condition looks - "no sample for 5m" holds only once five
    # minutes have passed with none - which is part of the time from an onset to
    # its alert, as the wait is. Nothing for a check that looks back over no
    # range.
    looks_back: timedelta
    # How often it is evaluated: a condition that comes to hold between two
    # evaluations is seen at the second, so up to this much of the time to the
    # alert is the rule not having looked yet.
    evaluated_every: timedelta
    # Always said, and empty where the rule names no series that could be
    # followed: a rule watches something, known or not.
    watches: WatchedSeries


class Measurements(BaseModel):
    """One incident, as far as it can be counted.

    Both the figures and what they were read from. The reads are here because
    nothing downstream may go back to a source: a document is written after the
    incident, sources move, and a second read is a second answer.

    The instant it was dated from travels too. A duration means nothing without
    it - an incident measured from its onset and one measured from its alert
    are different measurements, and only one of them can be compared with
    another incident's.
    """

    # How long the service was broken - onset to back to normal, both read off
    # the metrics. Not how long the walk stayed open.
    duration_in_hours: float
    # Where the service was back inside the range it keeps when nothing is
    # wrong - which is not where Mitigation saw it fall off the incident's
    # level, its recovery - and `None` where it was not back by the last minute
    # of metrics read. `None` is an answer rather than a
    # missing one: every figure above is then a lower bound, and whatever
    # renders them has to say so rather than quietly presenting a bound read
    # as a measurement.
    back_to_normal_at: datetime | None
    # Who reported the incident resolved, where that report is the end above -
    # an end a person's word set rather than one the metrics showed, and said as
    # theirs wherever it is said. `None` wherever anything else ended it.
    reported_by: str | None = None
    # How long Argus held the incident - the alert to the close. The one
    # figure on the page measuring the responder rather than the fault, which
    # is why it is kept and why it never stands in for the duration above. One
    # field answering both questions is the defect all of this came from.
    time_to_close_in_hours: float
    # What the error rate did, at the three levels worth reporting, or `None`
    # where it could not be measured - `error_rates_unmeasured` says why.
    # Nothing rests on it: it is what the
    # model is told about what happened, and no figure is computed from it.
    error_rates: ErrorRates | None
    # The loss and what it was worked out from, each as `incident_cost.LossEstimate`
    # says it: what it is, and where it is `None`.
    loss: Decimal | None
    currency: str | None
    baseline_revenue: Decimal | None
    variation: Decimal | None = None
    shortfall: Decimal | None = None
    rates: RateTable | None
    # Every currency converted into the loss at one of those rates, each once and
    # in the order the document discloses them.
    currencies_converted: list[str]
    currencies_left_out: list[str]
    onset_at: datetime | None
    engaged: EngagementAnswer | NotPaged | None
    # The instant from which the metrics carry no minute at all, where the read
    # answered and its rows stop before the incident began. A different fact from
    # `back_to_normal_at` being `None`: that one measured a service still in trouble at
    # the end of the window, and this one measured nothing after the onset - so
    # the duration above is how long the metrics had been missing by the close,
    # not a stretch of trouble.
    #
    # Also where the rows come back, but only once Argus acted: an action that
    # restores the sight puts rows after the onset, and counted as sight, they
    # answer the question with what the action did about it.
    metrics_stopped_at: datetime | None = None
    # Where the metrics came back after they stopped - the minute their rows
    # resume, or the action that brought them back where they resume in its
    # minute, which describes only the seconds after it - and `None` where they
    # stopped and never resumed, or never stopped. The stretch the metrics did
    # not cover ends here, and so does every figure measured over it.
    metrics_resumed_at: datetime | None = None
    # What the paging rule's own series did, at the error rate's levels, or
    # `None` where the metrics carry no such series. Told to the model beside
    # the error rate and resting no figure, as that does.
    rule_series: RuleSeriesLevels | None = None
    # Why `error_rates` is `None`, and `None` itself wherever they were
    # measured. An absent figure alone was told to the model as metrics that
    # could not be read, about a read that had returned six hours of them.
    error_rates_unmeasured: Unmeasured | None = None
    # That the service was back to normal a whole minute before the action
    # credited with bringing it back - so the action did not. Attribution, said
    # rather than hidden by ending the incident at the action.
    back_before_the_action: bool = False
    # The rule that paged, and `None` where none did or it could not be read,
    # which `rule_unread` says: a rule nobody could read is not one that fires
    # at once.
    rule: PagingRule | None = None
    rule_unread: bool = False
    # Whether the rule's series was past its line in every minute its wait
    # reaches back to before the onset (`rule_held_before_the_onset`), and
    # `None` where that could not be read - or there was no onset or rule to
    # read it for.
    rule_held_before_the_onset: bool | None = None
    # How long requests took at each quantile, over the same stretch as the
    # error rate - empty where either side of it carried no minute. Told to the
    # model where nothing else it is given says what the people using the
    # service felt.
    latency: list[LatencyLevels] = Field(default_factory=list)
    # The load - requests a minute, and the CPU in use against its limit - over
    # the same stretch, and `None` where either side of it carried no minute.
    # Told to the model where the cause confirmed is the load.
    demand: DemandLevels | None = None
    # The first minute from the onset to the alert in which the rule's series
    # was past its line - where the time to the alert is weighed from, since a
    # fault that grows reaches the line after the onset - and whether any minute
    # there carried the line at all (`rule_line_read`), which tells a line never
    # passed from one never read. `None` and `False` without an onset. Read off
    # the minutes, as `rule_series` is, so said of a rule that went unread too.
    rule_past_its_line_at: datetime | None = None
    rule_line_read: bool = False
    # What the paging rule's series read over the minutes the rule looked at
    # before it fired - its wait and how far its condition looks back - on a
    # disproven alarm: the disproof's grounds in figures. `None` on any other
    # ending, where no rule paged or it went unread, or where no minute there
    # carried the series.
    rule_series_before_the_alert: RuleSeriesSpan | None = None
    # Whether a minute that was read lacked the memory in use: where no minute departed,
    # that is said of the rest alone. Of a disproven alarm, a minute it was disproven on
    # rather than one of this window's.
    memory_unread: bool = False

    @property
    def rule_watches(self) -> WatchedSeries:
        """The series the paging rule watches - nothing known of it where the
        rule went unread, though the minutes may carry its readings."""
        return self.rule.watches if self.rule is not None else WatchedSeries()


def measure(evidence: IncidentEvidence, sources: Sources) -> Measurements:
    """Read every source once, and count what they said.

    The incident is dated from its onset rather than from the alert. Those two
    differ by however long the alert took to fire, and counting those minutes
    as calm trade would raise the baseline using the very minutes the service
    was already failing in.
    """
    # The alert's own time where nothing measured an onset, as its sender dated
    # it - the instant the brief and the page date such an incident from. It is
    # the wrong instant to cost an incident from - which is why no loss is
    # published without an onset, below - but it is the right one to describe
    # it from, and the duration is the model's context rather than a published
    # figure.
    began = evidence.onset_at or evidence.alerted_at
    # Read once, and every window below bounded by what it says. Computed here
    # rather than per figure because it is a property of the incident, like
    # the onset beside it: a duration measured to recovery and a rise measured
    # to the close would be two incidents on one page, which is the failure
    # this function exists to prevent.
    # Back as far as the error rate's own variation needs, for an incident as
    # long as it can have been - bounded by its close, since how long it was
    # broken is only known once the read is in. Never from after that close, which is
    # where an alert its sender dated ahead of it can put the start: no minute is read
    # then, and the write-up says so.
    read_from = min(began - calm_to_read_for(evidence.ended_at - began), evidence.ended_at)
    metrics = sources.metrics(evidence.service,
                              Window(start=read_from, end=evidence.ended_at),
                              evidence.rule)
    # Up to the action only from an onset: an incident with none is dated from
    # its alert, and the walk asks this of no window but one from an onset.
    acted_from, acted_at = ((evidence.first_acted_from, evidence.first_acted_at)
                            if evidence.onset_at is not None else (None, None))
    sight = _the_sight_lost(metrics, began, acted_from, acted_at, evidence.ended_at,
                            sources.metrics_reporting_lag_minutes)
    resumed = sight.resumed if sight is not None else None
    harm = _the_end_of_the_harm(evidence, resumed, metrics, began, sources.thresholds)
    duration = duration_in_hours(began, harm.measured_until)
    # Over the same stretch, from the onset alone: no loss is counted from the
    # alert, so an incident with none reads no takings at all.
    lost = estimate_loss(evidence.service, evidence.onset_at, harm.measured_until, sources.money)
    engaged = sources.engagement(evidence.incident_id)
    alert_rule = (sources.alert_rule(evidence.rule, service=evidence.service)
                  if evidence.rule is not None else None)

    return Measurements(
        duration_in_hours=duration,
        back_to_normal_at=harm.back_to_normal_at,
        # Only where the report is what ended it: metrics that resumed end the
        # stretch themselves, whatever a person reported at the same instant.
        reported_by=(evidence.resolution.by
                     if resumed is None and evidence.resolution is not None
                     and harm.back_to_normal_at == evidence.resolution.at else None),
        back_before_the_action=harm.back_before_the_action,
        # From the incident's opening rather than from the onset or the
        # alert. The minutes before Argus had the incident are the fault's, not
        # the responder's - nobody had been told yet - and charging them to the
        # response would price Argus for a delay in somebody else's monitoring.
        time_to_close_in_hours=duration_in_hours(
            evidence.started_at, evidence.ended_at),
        # The end of the harm itself, not the bound the read fell back to. Where
        # the service never came back there is no first well minute to stop at,
        # and every minute read is part of the incident.
        #
        # The first well minute as found, not the end moved to an action inside
        # it: that minute read normal, and stopping at the action counted it as
        # broken - a healthy minute inside the stretch, pulling it towards the
        # baseline.
        error_rates=error_rates_over(metrics, began, harm.found_back),
        loss=lost.loss,
        currency=lost.currency,
        baseline_revenue=lost.baseline_revenue,
        variation=lost.variation,
        shortfall=lost.shortfall,
        rates=lost.rates,
        currencies_converted=lost.currencies_converted,
        currencies_left_out=lost.currencies_left_out,
        onset_at=evidence.onset_at,
        engaged=engaged,
        metrics_stopped_at=sight.stopped_at if sight is not None else None,
        metrics_resumed_at=resumed.at if resumed is not None else None,
        # Over the same stretch as the error rate, for the same reason.
        rule_series=rule_series_over(metrics, began, harm.found_back),
        error_rates_unmeasured=why_no_error_rates(metrics, began, harm.found_back),
        rule=_the_paging_rule(alert_rule) if alert_rule is not None else None,
        rule_unread=evidence.rule is not None and alert_rule is None,
        # Over the same stretch as the error rate, for the same reason.
        latency=latency_over(metrics, began, harm.found_back),
        demand=demand_over(metrics, began, harm.found_back),
        rule_held_before_the_onset=(
            rule_held_before_the_onset(metrics, evidence.onset_at, evidence.alerted_at,
                                       timedelta(seconds=alert_rule.pending_seconds))
            if evidence.onset_at is not None and alert_rule is not None else None),
        rule_past_its_line_at=(
            first_minute_past_its_line(metrics, evidence.onset_at, evidence.alerted_at)
            if evidence.onset_at is not None else None),
        rule_line_read=(evidence.onset_at is not None
                        and a_line_was_read(metrics, evidence.onset_at, evidence.alerted_at)),
        rule_series_before_the_alert=(
            rule_series_before(metrics, evidence.alerted_at,
                               timedelta(seconds=alert_rule.pending_seconds
                                         + alert_rule.range_seconds))
            if evidence.disproven and alert_rule is not None else None),
        memory_unread=(evidence.disproof_lacked_the_memory
                       if evidence.disproof_lacked_the_memory is not None
                       else not memory_was_read_throughout(metrics))
    )


def _the_paging_rule(alert_rule: AlertRuleStanding) -> PagingRule:
    """The rule that paged, as whoever evaluates it defines it."""
    return PagingRule(
        waits=timedelta(seconds=alert_rule.pending_seconds),
        looks_back=timedelta(seconds=alert_rule.range_seconds),
        evaluated_every=timedelta(seconds=alert_rule.interval_seconds),
        watches=WatchedSeries(query=alert_rule.series_query,
                              unit=alert_rule.series_unit,
                              is_the_error_rate=alert_rule.series_measures is Measure.ERROR_RATE,
                              is_a_latency=alert_rule.series_measures is Measure.LATENCY)
    )


class _Resumed(NamedTuple):
    """Where the metrics came back: as an instant, and as the minute their
    first row back is, which is what a read is cut at."""
    at: datetime
    in_minute: datetime


class _Sight(NamedTuple):
    """Where the metrics stopped, and where they came back - `None` where they
    never did."""
    stopped_at: datetime
    resumed: _Resumed | None = None


class _TheEndOfTheHarm(NamedTuple):
    """Where an incident's harm ended, and how far its figures are measured."""
    # The first minute read as well - or, where the metrics had stopped, the first they
    # came back with - and `None` where none was.
    found_back: datetime | None
    # When the service was back to normal, `None` where nothing says it was: every figure
    # is then a lower bound.
    back_to_normal_at: datetime | None
    back_before_the_action: bool
    measured_until: datetime


def _the_end_of_the_harm(evidence: IncidentEvidence,
                         resumed: _Resumed | None,
                         metrics: list[MetricBucket],
                         began: datetime,
                         thresholds: AnomalyThresholds) -> _TheEndOfTheHarm:
    """Where the harm of an incident that began at `began` ended: where the metrics
    `resumed` after they stopped, or else where the record, a person's report or the
    minutes read say the service came back."""
    # Where the service came back is judged from the hour before the onset and no
    # further: the calm is the quietest half of the minutes before it that the
    # rule is handed, and a noisier stretch hours earlier would move the bar a
    # minute is told apart by.
    recent = [bucket for bucket in metrics
              if bucket.bucket_id >= began - BASELINE_WINDOW]

    if resumed is not None:
        # A stretch the metrics did not cover ends where they resume, whatever
        # the walk recorded later: nothing measured the service inside it, so no
        # figure is read from the minutes after it, and it is back to normal
        # there only where the rows it resumed with say so.
        is_well = _back_to_normal_from(resumed.in_minute, recent, thresholds,
                                       began) == resumed.in_minute

        return _TheEndOfTheHarm(
            found_back=resumed.in_minute,
            back_to_normal_at=resumed.at if is_well else None,
            back_before_the_action=False,
            measured_until=resumed.at
        )

    found_back = _when_the_service_came_back(
        evidence.recorded_recovery_at,
        evidence.resolution.at if evidence.resolution is not None else None,
        watched_and_never_recovered=evidence.watched_and_never_recovered,
        metrics=recent,
        thresholds=thresholds,
        began=began
    )
    back_to_normal_at, back_before_the_action = _found_back_before(found_back, evidence)

    return _TheEndOfTheHarm(
        found_back=found_back,
        back_to_normal_at=back_to_normal_at,
        back_before_the_action=back_before_the_action,
        # The read has to end somewhere even when nothing says the service came
        # back, so it ends at the close - the boundary a query needs. What must
        # not happen is the substitution going unmarked, and `back_to_normal_at` is
        # the mark: absent, and every figure measured to here is a lower bound.
        measured_until=back_to_normal_at or evidence.ended_at
    )


def _the_sight_lost(metrics: list[MetricBucket],
                    began: datetime,
                    first_acted_from: datetime | None,
                    first_acted_at: datetime | None,
                    closed_at: datetime,
                    reporting_lag_minutes: int) -> _Sight | None:
    """Where the read answered and holds no minute from `began` up to the
    minute Argus first acted in - or up to the close, where it never acted - and
    where the rows came back after it, if they did.

    Up to the action rather than the close, as the walk asks it of the window it
    judges an action on: an action that restores the sight puts rows after the
    onset, and counted as evidence the sight was there, they answer the question
    with the very thing the action did about it. The minute the action fell in
    is not asked about either: it is aggregated over seconds either side of the
    change, and where the action restores the sight it is the first minute the
    rows come back in. And where they come back in it, they came back after the
    action, which is when they are said to have resumed.

    That minute is `first_acted_from`'s - a moment known to come before the
    write was sent - and not `first_acted_at`'s, which is when the action was
    said: a write's answer can come back a minute after the service acted, and
    the service restores its rows from its own minute of the change. Where they
    resumed is still said by `first_acted_at`, the moment the walk recorded.

    An empty read is not this. It is a source that could not answer, and it
    says nothing about whether the service was being collected from - where a
    window whose rows simply stop says exactly that.

    Nor is a window that had not arrived. The newest minute a read can hold is
    the close's own minute less the source's lag, so an incident closed before
    its first minute was reported has no row after it however well it was
    watched. Dated from the close rather than from the read, so a postmortem
    written again says the same. Nor, for the same reason, rows back after an
    action taken inside the onset's own minute: there is no whole minute before
    it that a read could have held.
    """
    if not metrics:
        return None

    first_minute = _the_minute_starting_at_or_after(began)
    newest_reported = (closed_at.replace(second=0, microsecond=0)
                       - timedelta(minutes=reporting_lag_minutes))
    if first_minute > newest_reported:
        return None

    after = sorted(minute for bucket in metrics
                   if (minute := bucket.bucket_id) >= began)
    if not after:
        return _Sight(stopped_at=began)

    if first_acted_from is None or first_acted_at is None or first_acted_from < began:
        return None

    acted_in = first_acted_from.replace(second=0, microsecond=0)
    if first_minute >= acted_in or after[0] < acted_in:
        return None

    return _Sight(stopped_at=began,
                  resumed=_Resumed(at=max(after[0], first_acted_at), in_minute=after[0]))


def _the_minute_starting_at_or_after(instant: datetime) -> datetime:
    minute = instant.replace(second=0, microsecond=0)

    return minute if minute == instant else minute + timedelta(minutes=1)


def _when_the_service_came_back(recorded: datetime | None,
                                reported: datetime | None,
                                *,
                                watched_and_never_recovered: bool,
                                metrics: list[MetricBucket],
                                thresholds: AnomalyThresholds,
                                began: datetime) -> datetime | None:
    """The instant the incident ended, or `None` where nothing ever said.

    Looked for from the minute Mitigation recorded, where it recorded one: the
    first minute from there the service was back to normal
    (`_back_to_normal_from`), which is a different question from the
    recovery's and is asked here. The recovery itself is not checked against
    the series. That is the correction, and it is about *windows* rather than
    about rules: the rule was always one rule, but
    Mitigation asks it of the window it is polling and this asks it of a window
    bounded by the incident's close, so two evaluations of one rule over two
    spans of minutes could always disagree. They cannot disagree if the question
    is only asked once, and the answer belongs to the party that was watching at
    the time. The onset arrives the same way for the same reason (spec §16).

    Corroborating the recorded minute against the series would put the
    disagreement straight back, with the added defect of resolving it in favour
    of the window that was not there: a service that recovered, was confirmed,
    and relapsed afterwards would have its recovery withdrawn by minutes that
    came after Argus had stopped looking.

    Where a person reported the incident resolved, the report is the end, as
    said: it is the fact (spec §16), and searching the series from it would be
    Argus looking for a level falling to corroborate a claim it does not test.
    Second only to a recorded minute the service is found back to normal from,
    which is an earlier answer to when it was over; a recorded minute it never
    gets back from answers nothing, and the report stands. Over Mitigation
    never having seen the service come back, too - that is Argus's answer, and
    the report is the person's.

    The same holds where the answer was no. Mitigation watched, never saw the
    service come back, and said so on every look - and asking again of this
    window would resolve the same disagreement in favour of the window that was
    not watching. On a service that flaps it finds a lull in one run and none in
    the next, so the incident is not recovered, and every figure a lower bound.

    Falling back to the series where nothing was recorded, which is not a
    degenerate case but three ordinary ones: an incident that escalated before
    it acted, one nobody mitigated, and a recovery confirmed with nothing to
    date it by. None of them has a minute to give, and all get a postmortem.

    Never from the moment an action was applied, and never from the moment a
    verdict was reached. Those say when Argus acted and when it concluded, and a
    service does not recover because somebody acted on it.

    From `began` on, the instant the incident is dated from, for the reason
    Mitigation dates its own from the onset: a window re-read for where the
    incident started can open on an earlier episode and end that one instead.
    """
    if recorded is not None:
        back = _back_to_normal_from(recorded, metrics, thresholds, began)
        if back is not None or reported is None:
            return back

    if reported is not None:
        return reported

    if watched_and_never_recovered:
        return None

    recovered = find_recovery(metrics, thresholds, since=the_second(began))

    return (_back_to_normal_from(recovered, metrics, thresholds, began)
            if recovered is not None else None)


def _back_to_normal_from(recovered: datetime,
                         metrics: list[MetricBucket],
                         thresholds: AnomalyThresholds,
                         began: datetime) -> datetime | None:
    """Where the service was back inside the range it keeps when nothing is
    wrong, looking from the minute it fell off the incident's level - `None`
    where the minutes read from there never get back.

    A different question from the recovery's, asked once and here: the recovery
    is what a verdict on an action needs, and the end of the harm is what an
    impact needs, and a fix landing mid-minute leaves the minutes between the
    two still broken. The recovery is where looking starts and nothing before
    it is looked at, so a lull before Mitigation saw the service leave the
    incident is not the end of it. The range it keeps is read from the calm
    before `began`, the instant the incident is dated from: an incident longer
    than that calm would otherwise be most of what the range is read from.

    The recovery itself where the read holds no minute from it on: nothing
    read then says otherwise.
    """
    looking_from = recovered.replace(second=0, microsecond=0)
    if not any(bucket.bucket_id >= looking_from for bucket in metrics):
        return recovered

    return find_back_to_normal(metrics, thresholds, since=looking_from, onset=began)


def _found_back_before(back: datetime | None,
                       evidence: IncidentEvidence) -> tuple[datetime | None, bool]:
    """The end of the harm against the action credited with ending it, and
    whether the service was back before that action.

    A minute holding the action reads as normal for its seconds after the
    action, and says nothing of the seconds before - so there the end is the
    action. A whole normal minute ending at or before it says the service was
    back before Argus acted, which is a finding about attribution and is kept
    rather than tidied away by ending the incident at the action.
    """
    credited = evidence.credited_action
    if back is None or credited is None:
        return back, False

    if back <= credited.taken_at < back + timedelta(minutes=1):
        return credited.taken_at, False

    return back, back + timedelta(minutes=1) <= credited.taken_at
