"""The minute an investigation works from, or the investigation's ending
where there is none.

The onset an earlier round established, wherever a later round is handed one, but
for a minute that only stood in for metrics nobody could read; otherwise measured
from the metrics read before the model's first turn wherever they show a departure;
stated by the alert where they show none; and the alarm's own minute where nothing
dates the incident at all - an anchor, never an onset. Where the window disproves
the alarm, or nothing gives a minute to look from, the judgement is the
investigation's ending, returned as one.

Apart from the loop because none of it is the model's: it is decided before the
model is asked anything, and two runs of one incident have to decide it alike.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import NamedTuple

from anomaly import (
    AnomalyThresholds,
    could_hide_an_incident,
    earliest_bucket_is_anomalous,
    find_onset,
    has_a_reading_since,
    signals_judged_in,
    where_a_line_seldom_passed_was_passed,
    where_the_level_was_left,
    where_the_rules_line_was_passed,
)
from core import the_minute, the_second, to_iso
from core.models import AlarmClaim, Alert
from evidence_contract import (
    THE_MEMORY_WENT_UNREAD,
    MetricBucket,
    WorseWhen,
    memory_was_read_throughout,
)
from incident_events import AnchoredOnTheAlarm, Narrator, OnsetDetected
from investigation_contract import (
    Disproof,
    EstablishedOnset,
    Findings,
    HowTheMinuteIsKnown,
    MinutesSinceTheOnset,
)

from investigation_agent.candidates import say_formed, undetermined_hypothesis


class TheOnset(NamedTuple):
    """The minute the investigation works from, and its grade, beside the
    minute the alert states, which is what the incident's reading is asked of."""

    established: EstablishedOnset
    stated: datetime | None


def the_onset_or_an_ending(alert: Alert,
                           incident_id: str,
                           earlier_candidates: int,
                           metric_buckets: list[MetricBucket] | None,
                           *,
                           thresholds: AnomalyThresholds,
                           established_onset: EstablishedOnset | None,
                           narrator: Narrator) -> TheOnset | Findings:
    """The minute the investigation works from, said where this round found it
    - or the investigation's ending, where the window disproves the alarm or
    nothing dates the incident, not even the minute the alarm fired in.
    `metric_buckets` is `None` where the read of the metrics went unanswered."""
    minutes = metric_buckets or []

    # Measured first, and preferred wherever there is one. A measured onset is
    # evidence - derived from buckets Argus retrieved and re-derivable by anyone
    # reading the incident - where a stated one is testimony from whatever fired
    # the alert. Where both exist they should agree; where they do not, the one
    # that can be checked is the one to keep.
    #
    # Neither, where an earlier round established one that stands: this window is
    # one Argus has since acted on, and the minute the incident began is not in
    # question. Nothing below that asks whether there is an onset at all can fire then.
    measured_onset = _the_onset_this_round_measures(alert, minutes, thresholds,
                                                    established_onset)
    standing = established_onset if measured_onset is None else None
    stated_onset = _the_onset_the_alert_states(alert)
    onset = (
        standing.minute if standing is not None
        else measured_onset.minute if measured_onset is not None
        else stated_onset
    )
    # Still short of the alarm's minute only where the loop's reads of the
    # metrics (`investigation._the_metrics_read`) gave up on it.
    # Its minute was never read, so the window says nothing about it either. Nor
    # does one whose error rate moves too far by itself for a fault to show in,
    # which is not asked before those reads give up: a later minute could date it.
    the_window_cannot_contradict_it = (
        _a_flat_window_says_nothing_about(alert, minutes)
        or (bool(minutes) and where_the_rows_stop(minutes, alert) is not None)
        or could_hide_an_incident(minutes, thresholds)
    )

    if onset is None:
        if not the_window_cannot_contradict_it and minutes:
            # The window was read, it holds no departure in any judged signal,
            # and those signals include whatever the rule that fired was
            # watching - the five, or its own series where it named one - and it
            # reaches the minute the alarm fired in. So the window is not short
            # of evidence about this alarm - it is evidence against it.
            #
            # A window with no minutes in it is not that, and falls through. The
            # retrieval answered and had nothing to say, which is nearer to not
            # having been able to see than to having seen a well service - and an
            # alarm closed on an empty window would be closed on no evidence.
            return _the_alarm_was_disproven(
                alert, incident_id, earlier_candidates, minutes
            )

        # Nothing here contradicts the alarm and nothing dates it: a rule whose
        # subject this window does not carry, a service whose error rate moves too
        # far by itself for a fault to show in it, or a window with no minutes in it at
        # all - read and empty, or never answered. So the investigation goes
        # on, but it has to be anchored on something, and the only minute anybody
        # knows is the one the alarm fired in. That is where to look from and not
        # when this began.
        #
        # The window with no minutes is here on purpose. It disproves nothing,
        # and ending on it left a service nobody could see in its metrics with
        # its deploys and its logs unread - the two reads a person picking it up
        # would make first.
        onset = _the_minute_the_alarm_fired_in(alert)

    if onset is None:
        # Nothing was read beyond the metrics, and nothing was spent. There is
        # also nothing to converse about: every window the model could ask for
        # is anchored on a minute, the metrics offered none, and nothing else
        # has - not even the minute the alarm fired in, which this alert did not
        # say. Told as what the metrics did: a read nobody could take is the
        # opposite claim to one that answered with nothing.
        if metric_buckets is None:
            return _nothing_could_be_read(alert, incident_id, earlier_candidates, narrator)

        return _nothing_to_say(alert, incident_id, earlier_candidates, minutes, narrator)

    # The minute and its grade as one value, so a later round is handed both and
    # never grades a minute it was given by a window it read itself.
    established = standing or measured_onset or EstablishedOnset(
        minute=onset,
        how_known=(HowTheMinuteIsKnown.STATED_BY_THE_ALERT if stated_onset is not None
                   else HowTheMinuteIsKnown.THE_METRICS_WENT_UNREAD if metric_buckets is None
                   else HowTheMinuteIsKnown.NOTHING_DATES_IT)
    )
    how_the_minute_is_known = established.how_known

    # Announced by the round that found it and by no other: nothing was detected
    # by a round handed its onset, and an incident's record says once when it
    # began. The alarm's own minute is announced as what it is - where the
    # investigation looked from - and never as a start, which nothing dated.
    if standing is None:
        if how_the_minute_is_known.dates_nothing:
            narrator.say(AnchoredOnTheAlarm, incident_id=narrator.incident_id,
                         minute=to_iso(onset))
        else:
            narrator.say(OnsetDetected, incident_id=narrator.incident_id, onset=to_iso(onset))

    return TheOnset(established, stated_onset)


def what_is_known_since(moment: datetime,
                        minutes: Sequence[MetricBucket] | None) -> MinutesSinceTheOnset:
    """What a read of the metrics says of the minutes from `moment` on, where
    `minutes` is what it answered with, and `None` where it did not answer."""
    if minutes is None:
        return MinutesSinceTheOnset.NOT_READ

    return (MinutesSinceTheOnset.READ if has_a_reading_since(minutes, moment)
            else MinutesSinceTheOnset.NONE_PUBLISHED)


def a_flat_window_short_of_the_alarms_minute(alert: Alert,
                                             metric_buckets: list[MetricBucket],
                                             thresholds: AnomalyThresholds,
                                             established_onset: EstablishedOnset | None
                                             ) -> bool:
    """Whether this window would call the alarm false, were it not short of the
    minute the alarm fired in.

    Only that verdict waits for the minute. A window that dates the incident, an
    alert that dates it, or a rule no window could contradict has nothing a
    later minute could change.
    """
    return (
        established_onset is None
        and bool(metric_buckets)
        and where_the_rows_stop(metric_buckets, alert) is not None
        and _the_onset_the_metrics_show(alert, metric_buckets, thresholds) is None
        and _the_onset_the_alert_states(alert) is None
        and not _a_flat_window_says_nothing_about(alert, metric_buckets)
    )


def where_the_rows_stop(metric_buckets: list[MetricBucket],
                        alert: Alert) -> str | None:
    """The window's last minute, where the window ends before the alert fired.

    `None` for every window that runs on to the alert, which is every window a
    service still reporting produces - so the sentences this selects are reached
    only by a service that stopped, and no existing incident's message moves.

    Measured against the alert rather than against the onset, because what makes
    the stopping legible is the distance from something the model was given. The
    onset is the other end of the same gap and tells it nothing it does not
    already have.
    """
    if not metric_buckets or alert.started_at is None:
        return None

    last_minute = metric_buckets[-1].bucket_id

    return to_iso(last_minute) if last_minute < the_minute(alert.started_at) else None


def which_way_the_rules_series_is_worse(metric_buckets: list[MetricBucket]
                                        ) -> WorseWhen | None:
    """The paging rule's direction, as the window's readings of it carry it.

    `None` where no minute carries a reading, which is a window that was read
    for no rule, or for one whose series the read tier could not follow or the
    metrics backend answered nothing for.
    """
    return next(
        (
            bucket.rule_reading.worse_when
            for bucket in metric_buckets
            if bucket.rule_reading is not None
        ),
        None
    )


def _a_flat_window_says_nothing_about(alert: Alert,
                                      metric_buckets: list[MetricBucket]) -> bool:
    """Whether this window, flat, would be no evidence about the alarm.

    Two ways it can be. The rule reported a finding of its own, which no series
    carries, so no window could contradict it. Or the rule watches a series of
    its own and the window was read without it - the read tier could not follow
    the rule's query, or the metrics backend answered nothing for it - so the
    window was never shown what the rule saw, and five flat signals say nothing
    about a sixth.

    A window with no minutes in it is not the second case. Nothing was read at
    all, which disproves nothing and dates nothing, and the caller tells it apart
    from both - and then anchors it where it anchors them.
    """
    if alert.claim is AlarmClaim.ITS_OWN_FINDING:
        return True

    return (
        alert.rule is not None
        and bool(metric_buckets)
        and which_way_the_rules_series_is_worse(metric_buckets) is None
    )


def _the_minute_the_alarm_fired_in(alert: Alert) -> datetime | None:
    """The minute the alert went off, where it says.

    An anchor rather than an onset, and the only thing standing in for one where
    nothing dates the incident at all. A minute is what every window here is
    anchored on, so an investigation with no minute cannot ask for anything -
    and the alarm's own firing is the one minute somebody actually recorded.

    `None` where the alert did not say when it fired, which leaves an
    investigation with nothing to work from and ends it where the ordinary
    undated incident ends.
    """
    return the_minute(alert.started_at) if alert.started_at is not None else None


def _the_onset_this_round_measures(alert: Alert,
                                   metric_buckets: list[MetricBucket],
                                   thresholds: AnomalyThresholds,
                                   established_onset: EstablishedOnset | None
                                   ) -> EstablishedOnset | None:
    """The minute this round's window dates the incident from, or `None` where it
    dates none, or an earlier round's stands.

    One an earlier round established stands, unless it is the alarm's own minute in
    place of metrics nobody could read. That one gives way to a measured minute no
    later than it. Argus acts only after the alarm, so a departure by then is none that
    an action left behind, and a later one may be.
    """
    if (established_onset is not None
            and established_onset.how_known is not HowTheMinuteIsKnown.THE_METRICS_WENT_UNREAD):
        return None

    measured = _the_onset_the_metrics_show(alert, metric_buckets, thresholds)

    if (measured is not None and established_onset is not None
            and measured.minute > established_onset.minute):
        return None

    return measured


def _the_onset_the_metrics_show(alert: Alert,
                                metric_buckets: list[MetricBucket],
                                thresholds: AnomalyThresholds) -> EstablishedOnset | None:
    """The minute this window dates the incident from and how, or `None` where it
    dates none: where a series departs from its baseline; where none does, where one
    left the level it had kept and is still away from it; and where none did, where the
    rule that fired passed its line and stayed past it. That last is graded apart only
    where no calm before it says the line is one the service keeps off, since the model is
    then told that those minutes are the incident.

    All but the first only where they answer for the alarm. An alert that states an onset
    has the better date. A check's own finding is on no series, or passes its line when
    the check notices, which can be a week after what it found began. And where the
    window lacks the series of the rule that fired, another that moved hours ago says
    nothing of it.
    """
    departed_at = find_onset(metric_buckets, thresholds)
    if departed_at is not None:
        return EstablishedOnset(minute=departed_at, how_known=HowTheMinuteIsKnown.MEASURED)

    if alert.stated_onset is not None or _a_flat_window_says_nothing_about(alert, metric_buckets):
        return None

    after_a_calm_at = (where_the_level_was_left(metric_buckets, thresholds)
                       or where_a_line_seldom_passed_was_passed(metric_buckets, thresholds))
    if after_a_calm_at is not None:
        return EstablishedOnset(minute=after_a_calm_at, how_known=HowTheMinuteIsKnown.MEASURED)

    passed_at = where_the_rules_line_was_passed(metric_buckets, thresholds)
    if passed_at is None:
        return None

    return EstablishedOnset(minute=passed_at,
                            how_known=HowTheMinuteIsKnown.MEASURED_BY_THE_RULES_LINE)


def the_window_opens_inside_the_incident(established: EstablishedOnset,
                                         metric_buckets: list[MetricBucket],
                                         thresholds: AnomalyThresholds) -> bool:
    """Whether the incident is already under way in the window's first minute, so
    that the minute it is dated from is only the earliest one read.

    Asked of the minute itself where the rule's line dated it, since no series
    departs in such a window for `earliest_bucket_is_anomalous` to find.
    """
    if established.how_known is HowTheMinuteIsKnown.MEASURED_BY_THE_RULES_LINE:
        return bool(metric_buckets) and established.minute <= metric_buckets[0].bucket_id

    return earliest_bucket_is_anomalous(metric_buckets, thresholds)


def _the_onset_the_alert_states(alert: Alert) -> datetime | None:
    """When the alert says the incident began, where it says anything at all.

    Almost every alert says nothing, and that silence is the normal case rather
    than a gap: a rule watching a series is reporting a departure the loop
    measures for itself, in minutes it has in front of it.

    An alert speaks here only where it knows something no series carries. A
    check that reconciles stored values against the records behind them finds
    what went wrong long after the writing did, and dates it from the oldest
    record it found wrong - a minute nothing marks, because nothing failed and
    nothing slowed. Read rather than derived from `started_at` for exactly that
    reason: that is when somebody noticed, and the two can differ by a week.
    """
    return the_second(alert.stated_onset) if alert.stated_onset is not None else None


def _nothing_to_say(alert: Alert,
                    incident_id: str,
                    earlier_candidates: int,
                    metric_buckets: list[MetricBucket],
                    narrator: Narrator) -> Findings:
    """The outcome when nothing gives a minute to look from: the metrics date
    nothing, and the alert did not say when it fired."""
    undetermined = undetermined_hypothesis(
        alert, incident_id, earlier_candidates, _reason_nothing_was_found(metric_buckets)
    )
    say_formed(narrator, undetermined)

    return Findings(
        candidates=[undetermined],
        already_read=[],
        minutes_since_the_onset=(MinutesSinceTheOnset.READ if metric_buckets
                                 else MinutesSinceTheOnset.NONE_PUBLISHED)
    )


def _the_alarm_was_disproven(alert: Alert,
                             incident_id: str,
                             earlier_candidates: int,
                             metric_buckets: list[MetricBucket]) -> Findings:
    """The outcome when the window contradicts what the alarm claimed.

    A third shape beside `_nothing_to_say` and `_nothing_could_be_read`, and the
    reason the three are separate is the reason those two are: they are different
    claims about the service. One says Argus could not work out what is wrong;
    one says Argus could not see; this says there is nothing wrong, and the rule
    that said otherwise was looking at a series that never moved.

    Reached only for a rule watching such a series. A rule reporting a finding no
    series carries is not contradicted by a flat window and never arrives here,
    and nor is a rule whose own series the window was read without.

    The signals named are the ones this window can speak for: the five, and the
    rule's own series wherever the window carries it - without the memory where a minute
    lacks it, which is said after them.

    It still carries an undetermined candidate, because `Findings.candidates` is
    never empty - and does not say it was formed. A candidate is an explanation
    of a fault, and what this round found is that there was none: the walk
    records no candidate on this path, so one narrated here would be a candidate
    every other account says was never formed, and its reason would repeat the
    disproof the walk says next. What makes this ending its own is the disproof
    beside it.
    """
    disproof = Disproof(
        signals_judged=signals_judged_in(metric_buckets),
        earliest_minute=metric_buckets[0].bucket_id,
        latest_minute=metric_buckets[-1].bucket_id,
        minutes_judged=len(metric_buckets)
    )
    undetermined = undetermined_hypothesis(
        alert,
        incident_id,
        earlier_candidates,
        (
            f"the alarm reported a condition on a series, and in the minutes read "
            f"from {to_iso(disproof.earliest_minute)} to {to_iso(disproof.latest_minute)} "
            f"({disproof.minutes_judged} in all) no departure from the service's baseline "
            f"lasted long enough to be an onset in any of "
            f"{', '.join(disproof.signals_judged)} - so what fired is the rule rather "
            f"than the service{_unless_the_memory_did(metric_buckets)}"
        )
    )

    return Findings(
        candidates=[undetermined],
        already_read=[],
        minutes_since_the_onset=MinutesSinceTheOnset.READ,
        disproof=disproof
    )


def _nothing_could_be_read(alert: Alert,
                           incident_id: str,
                           earlier_candidates: int,
                           narrator: Narrator) -> Findings:
    """The outcome when the metrics could not be read at all, and the alert did
    not say when it fired - so nothing gives a minute to look from.

    The same shape as `_nothing_to_say` above and deliberately not the same
    sentence. That one reports a window that was read and held no incident; this
    reports a window nobody could ask about, and the two are opposite claims
    about the service - one says it is well, the other says nothing about it. A
    reader handed "no metrics were retrieved" for this would go looking for a
    shop that turned out fine.

    No buckets, because there are none: the account carries what was read, and
    nothing was.
    """
    undetermined = undetermined_hypothesis(
        alert,
        incident_id,
        earlier_candidates,
        (
            "the service's metrics could not be read, so nothing here says "
            "whether any minute departed from its baseline - which is not the "
            "same as none having departed"
        )
    )
    say_formed(narrator, undetermined)

    return Findings(
        candidates=[undetermined],
        already_read=[],
        minutes_since_the_onset=MinutesSinceTheOnset.NOT_READ
    )


def _reason_nothing_was_found(metric_buckets: list[MetricBucket]) -> str:
    if not metric_buckets:
        return "no metrics were retrieved for the incident window"

    return (f"no departure from the service's baseline in the metrics window lasted "
            f"long enough to be an onset{_unless_the_memory_did(metric_buckets)}")


def _unless_the_memory_did(metric_buckets: list[MetricBucket]) -> str:
    """What goes after a claim that nothing departed in these minutes: that the memory
    was not read in all of them, and nothing where it was."""
    return "" if memory_was_read_throughout(metric_buckets) else f"; {THE_MEMORY_WENT_UNREAD}"
