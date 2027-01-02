"""What the service's metrics did over an incident, at the levels worth
reporting.

The error rate, the paging rule's own series, the latency at each quantile and
the load - each measured over the stretch the service was broken against the
calm before it, to tell the model what happened. No figure rests on any of
them: what the incident cost is money, measured by the party that took it, and
is `incident_cost`'s.

Every window here is bounded by the signal and never by the workflow, for the reason
`incident_cost.loss` gives: the caller supplies both ends, read off the metrics.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import datetime, timedelta
from enum import StrEnum
from statistics import median, quantiles
from typing import Final, NamedTuple

from anomaly import failures_are_within_their_noise, is_within_its_own_noise
from evidence_contract import MetricBucket, Quantile, WorseWhen
from pydantic import BaseModel

# The hour before the incident the calm level of the error rate and the rule's
# series is measured over - how far back the metrics are read is
# `calm_to_read_for`'s, and is never less than this. An hour is long enough
# that a quiet minute does not become the baseline, and short enough to still be
# the same day's traffic. Not the revenue's: takings are compared over stretches
# as long as the incident, because an hour scaled to a week turns an ordinary
# hour's variation into six figures.
BASELINE_WINDOW: Final = timedelta(hours=1)

_A_WEEK: Final = timedelta(weeks=1)
_A_MINUTE: Final = timedelta(minutes=1)

# The furthest back the calm is read for how far the rate varies on its own.
_LONGEST_CALM: Final = _A_WEEK


def calm_to_read_for(span: timedelta) -> timedelta:
    """How far before an incident the metrics are read, for one that can be no
    longer than `span`: far enough for twenty stretches as long as it to share
    no minute, so how high the rate goes on its own can be read off them.

    Counted in the minutes a stretch that long can touch - its whole minutes
    and one more, since a read answers for both its ends and a stretch never
    seen to end runs to the read's. Never less than the hour the baseline is
    measured over, and never more than a week: incidents of most of a working
    day, inside the fortnight a metrics store keeps by default. Past it the
    calm is too short, and the variation says so.
    """
    stretch = timedelta(minutes=span // _A_MINUTE + 1)

    return min(_LONGEST_CALM, max(BASELINE_WINDOW, _FEWEST_STRETCHES * stretch))


def duration_in_hours(from_when: datetime, until: datetime) -> float:
    """How long two instants are apart, on whichever clock they came from.

    Named for neither clock, because it serves both: the stretch the service
    was broken for, and the time Argus held the incident. Parameters called
    `started_at` and `ended_at` were the administrative reading of the
    question smuggled into the one function that answers it for the other.
    """
    return (until - from_when).total_seconds() / 3600


class ErrorRates(BaseModel):
    """What the service's error rate was, at the three levels worth reporting.

    Three numbers rather than one, because two different questions were being
    asked of the same figure and only one of them could be answered. `rise` is
    attribution - how much of the traffic failed that would not have failed
    anyway - and the levels are severity: a service that idles at 30% and one
    that idles at nothing can rise by the same amount and be in very different
    trouble. Handed a single number labelled as the error rate, a model
    reached past it for the per-minute figures, which was the right instinct
    about a page that could not tell it what it needed.

    `rise` is derived rather than stored, so that the levels and the
    difference between them cannot come to disagree.
    """

    baseline: float
    while_broken: float
    at_its_worst: float
    # How high the rate goes on its own over a stretch as long as the broken
    # one: the 95th percentile, across every such stretch in the calm before
    # it began, of its average and of its worst minute. A service that idles
    # between one and two percent rises above its baseline in half its quiet
    # hours, and a write-up told every such stretch was a rise blames the
    # incident for noise. `None` where the calm holds too few stretches for a
    # 95th percentile to be one.
    usual_ceiling: float | None
    usual_worst: float | None
    # The worst minute of all the calm read, however few stretches it holds: no
    # stretch of it averaged, or peaked, above this. What a broken stretch is
    # held to where the calm is too short for the 95th percentile. `None` where
    # it was not read.
    calm_worst: float | None = None
    # How many requests failed over the broken stretch - each broken minute's
    # requests at that minute's rate. What a reader asks after how long and how
    # bad. `None` where it was not counted.
    failed_requests: int | None = None
    # Whether no more requests failed than chance alone explains
    # (`failures_are_within_their_noise`): over a few hundred requests one failure
    # more lifts a stretch's mean past the calm's ceiling, and on traffic that fell
    # away the same failures are a larger share of it. Told as a rise, it was noise.
    within_its_own_noise: bool = False

    @property
    def rose_beyond_its_variation(self) -> bool | None:
        """Whether the broken stretch's average went higher than stretches as
        long go on their own, with more requests failed than chance explains - `None`
        where nobody can say how high that is."""
        if self.passed_its_ceiling_within_its_noise:
            return False

        return self._beyond_the_calm(self.while_broken, self.usual_ceiling)

    @property
    def passed_its_ceiling_within_its_noise(self) -> bool:
        """Whether the broken stretch's average went higher than stretches as
        long go on their own, with no more requests failed than chance explains -
        the one case the count turns: a stretch no higher than the calm's stays
        that, and one nobody can say of stays unsaid."""
        return (self._beyond_the_calm(self.while_broken, self.usual_ceiling) is True
                and self.within_its_own_noise)

    @property
    def peaked_beyond_its_variation(self) -> bool | None:
        """Whether the broken stretch's worst minute went higher than the worst
        minutes of stretches as long go on their own - `None` where nobody can
        say how high that is."""
        return self._beyond_the_calm(self.at_its_worst, self.usual_worst)

    def _beyond_the_calm(self, level: float, usual: float | None) -> bool | None:
        """Whether `level` went higher than `usual`, by `_went_higher_than`, given this
        calm's worst minute."""
        return _went_higher_than(level, usual, self.calm_worst)

    @property
    def rose(self) -> bool | None:
        """Whether failed requests rose above the calm before, and beyond what
        the rate reaches on its own - `None` where they rose above the calm and
        nobody can say how far it reaches alone.

        "No rise" is a claim: a stretch no worse than the calm makes it, and so
        does one within the rate's own variation. An unmeasured variation does
        not."""
        if self.rise <= 0:
            return False

        return self.rose_beyond_its_variation

    @property
    def a_rise_was_measured(self) -> bool:
        """Whether failed requests rose above the calm before, and beyond what
        the rate reaches on its own - not where nobody can say how far that is.

        One answer for every reader of it: the brief and the impact cards each
        say whether there was a rise from `rose`, and two tests of it are two
        chances to disagree."""
        return self.rose is True

    @property
    def rise(self) -> float:
        """How much of the traffic failed that would not have failed anyway.

        Not clamped at zero, and deliberately. While the window ran to the
        moment the walk closed the incident a negative rise meant nothing but
        healthy minutes being averaged in, and suppressing it would have hidden
        that. Bounded by the signal instead, a negative says the calm stretch
        was worse than the broken one - which is a defect report about the
        baseline or the onset, and is worth seeing.
        """
        return self.while_broken - self.baseline


def error_rates_over(buckets: list[MetricBucket],
                     began: datetime,
                     until: datetime | None) -> ErrorRates | None:
    """What the error rate did over the stretch the service was broken.

    `began` and `until` are the onset and the recovery, both read off the
    metrics. Neither is an administrative moment: the walk stays open through
    the verification wait, the code-fix attempt and the write-up, so a window
    ending when the incident was closed is mostly healthy minutes, and the
    mean across them describes a service that was mostly fine.

    `until` is the first minute that is no longer the incident, and is
    excluded - a recovery minute is by definition a minute the service was
    well in, and counting it would put one healthy minute inside the broken
    stretch and leave the mean describing a span the duration does not. It is
    `None` where the metrics ran out with the service still broken, which
    means every minute read counts: there is no first well minute to stop at.

    The baseline is the hour before `began` (`BASELINE_WINDOW`), however far
    back the caller read: hours earlier is another part of the day. Every calm
    minute read is what says how high the rate goes on its own over a stretch
    as long as the broken one - the caller reads `calm_to_read_for` the
    incident's span for that. The other two levels come from the broken
    stretch - their mean, and the worst of them.

    `None` when either side is missing, because a measurement against nothing
    is not a small one - it is an unanswered question. Which side, and why, is
    `why_no_error_rates`.
    """
    sides = _either_side_of(buckets, began, until)
    while_broken = [bucket.error_rate for bucket in sides.broken]

    if not sides.the_hour or not while_broken:
        return None

    calm = [bucket.error_rate for bucket in sides.calm]
    usual = _how_high_alone(calm, len(while_broken))
    baseline = _mean([bucket.error_rate for bucket in sides.the_hour])

    return ErrorRates(
        baseline=baseline,
        while_broken=_mean(while_broken),
        within_its_own_noise=failures_are_within_their_noise(
            sides.broken, sides.the_hour, sides.calm
        ),
        at_its_worst=max(while_broken),
        usual_ceiling=usual.ceiling,
        usual_worst=usual.worst,
        calm_worst=max(calm),
        failed_requests=round(sum(bucket.request_volume * bucket.error_rate
                                  for bucket in sides.broken))
    )


class _HowHighAlone(NamedTuple):
    """How high a series goes on its own over a stretch as long as the broken
    one: the 95th percentile, across every such stretch in the calm, of its
    average and of its worst minute - each `None` where the calm holds too few
    stretches for a 95th percentile to be one."""

    ceiling: float | None
    worst: float | None


def _how_high_alone(calm: list[float], length: int) -> _HowHighAlone:
    """How high `calm` goes on its own over stretches `length` minutes long."""
    # Counted apart, though read overlapping: stretches sharing minutes are
    # mostly the same minutes, and say no more of how the rate varies than
    # the ones that share none. Asked before they are laid out, which for an
    # incident of days is hundreds of megabytes.
    if len(calm) // length < _FEWEST_STRETCHES:
        return _HowHighAlone(ceiling=None, worst=None)

    stretches = [calm[start:start + length] for start in range(len(calm) - length + 1)]

    return _HowHighAlone(
        ceiling=_the_95th_percentile([_mean(stretch) for stretch in stretches]),
        worst=_the_95th_percentile([max(stretch) for stretch in stretches])
    )


def _went_higher_than(level: float, usual: float | None, calm_worst: float | None) -> bool | None:
    """Whether `level` went higher than `usual`, the 95th percentile of
    stretches as long - or, where the calm held too few of those, than its
    worst minute, which none of them passed. At or below that, nobody can
    say: a calm that short says nothing of how high a series goes alone."""
    if usual is not None:
        return level > usual

    if calm_worst is not None and level > calm_worst:
        return True

    return None


# How many stretches that share no minute a 95th percentile needs: it is the
# value one stretch in twenty passes, and fewer than twenty have no such value.
_FEWEST_STRETCHES: Final = 20


def _the_95th_percentile(values: list[float]) -> float:
    """The value one in twenty of `values` passes, interpolated between the
    two it falls between."""
    return quantiles(values, n=20, method="inclusive")[-1]


class Unmeasured(StrEnum):
    """Why the error rates could not be measured.

    Three gaps that read alike as an absent figure and are not alike: a read
    that came back empty is an outage of the metrics, while a read holding no
    minute of the hour before a week-old onset is the metrics doing their job
    over a shorter memory than the fault's.
    """

    NOTHING_READ = "nothing-read"
    NO_MINUTE_IN_THE_HOUR_BEFORE_THE_ONSET = "no-minute-in-the-hour-before-the-onset"
    NO_MINUTE_WHILE_BROKEN = "no-minute-while-broken"


def why_no_error_rates(buckets: list[MetricBucket],
                       began: datetime,
                       until: datetime | None) -> Unmeasured | None:
    """Why `error_rates_over` measured nothing, over the same stretch and by
    the same rules - or `None` where it measured something."""
    if not buckets:
        return Unmeasured.NOTHING_READ

    sides = _either_side_of(buckets, began, until)

    if not sides.the_hour:
        return Unmeasured.NO_MINUTE_IN_THE_HOUR_BEFORE_THE_ONSET

    if not sides.broken:
        return Unmeasured.NO_MINUTE_WHILE_BROKEN

    return None


class _Sides(NamedTuple):
    """A read cut where the incident began and ended: the hour before it, every
    calm minute read before it, and the broken minutes up to `until`."""

    the_hour: list[MetricBucket]
    calm: list[MetricBucket]
    broken: list[MetricBucket]


def _either_side_of(buckets: list[MetricBucket],
                    began: datetime,
                    until: datetime | None) -> _Sides:
    """Every minute read, on its side of `began` and `until`."""
    calm = [bucket for bucket in buckets if bucket.bucket_id < began]

    return _Sides(
        the_hour=[bucket for bucket in calm
                  if bucket.bucket_id >= began - BASELINE_WINDOW],
        calm=calm,
        broken=[bucket for bucket in buckets
                if began <= bucket.bucket_id
                and (until is None or bucket.bucket_id < until)]
    )


class RuleSeriesLevels(BaseModel):
    """What the series the paging rule evaluates did, at the error rate's three
    levels, and which way its rule calls worse.

    The series a fault in what the service answers moves alone: every request
    succeeded, so the error rate says nothing happened, and this is what says
    what did. The direction travels with the levels because "at its worst" means
    the lowest of a share of confident answers and the highest of a latency, and
    a reader handed the number without it cannot tell which it was.

    No rise, unlike the error rate's. That one is attribution in a unit everyone
    shares - a share of traffic - and a difference between two levels of a
    series in whatever unit its rule watches is not.
    """

    baseline: float
    while_broken: float
    at_its_worst: float
    worse_when: WorseWhen
    # The threshold the rule pages past, in the series' own unit - what lets a
    # reader bridge the levels to the alert's words, which may say "80%" of a
    # series read as 0.8, without anything here guessing a unit. `None` where
    # the rule's threshold could not be read.
    line: float | None = None

    @property
    def got_worse(self) -> bool:
        """Whether the series sat on its rule's worse side of where it was before,
        on average while the service was broken.

        No band of usual variation, as the error rate has: the rule fired on this
        series, so it crossed a line its owner drew, and the levels carry no
        spread to draw one from."""
        if self.worse_when == "below":
            return self.while_broken < self.baseline

        return self.while_broken > self.baseline


def rule_series_over(buckets: list[MetricBucket],
                     began: datetime,
                     until: datetime | None) -> RuleSeriesLevels | None:
    """What the paging rule's series did over the stretch the service was broken.

    The same stretch and the same rules as `error_rates_over` - the hour before
    `began` for the baseline, `began` up to `until` for the other two - because
    a series measured over a different span would be a second incident on the
    same page. Only the minutes carrying a reading count, since a minute
    without one has no level of the series in it.

    `None` where no minute carries a reading - a window read for no rule, or for
    one whose series could not be followed - and where either side is empty,
    because a level against nothing is an unanswered question rather than a
    small answer.
    """
    sides = _either_side_of(buckets, began, until)
    before = [bucket.rule_reading for bucket in sides.the_hour
              if bucket.rule_reading is not None]
    while_broken = [bucket.rule_reading for bucket in sides.broken
                    if bucket.rule_reading is not None]

    if not before or not while_broken:
        return None

    worse_when = while_broken[0].worse_when
    values = [reading.value for reading in while_broken]
    line = next((reading.line for reading in while_broken if reading.line is not None), None)

    return RuleSeriesLevels(
        baseline=_mean([reading.value for reading in before]),
        while_broken=_mean(values),
        at_its_worst=min(values) if worse_when == "below" else max(values),
        worse_when=worse_when,
        line=line.at if line is not None else None
    )


# Each latency quantile, in the order a reader goes from the typical request to
# the slowest.
QUANTILES: Final[tuple[Quantile, ...]] = ("p50", "p95", "p99")

# A minute's reading of each.
_READINGS: Final[Mapping[Quantile, Callable[[MetricBucket], int]]] = {
    "p50": lambda bucket: bucket.p50_ms,
    "p95": lambda bucket: bucket.p95_ms,
    "p99": lambda bucket: bucket.p99_ms
}


class LatencyLevels(BaseModel):
    """How long requests took at one quantile, in milliseconds, at the error
    rate's three levels - and whether it departed.

    What the people using a service felt where nothing failed and the rule that
    paged watched something else: a heap, a share. Told only the rule's series
    and the failed requests, a write-up of a service six times slower said that
    nobody using it saw anything wrong.

    `departed` is the broken stretch's average going higher than stretches as
    long go on their own, by the error rate's own rule, higher than the calm's
    single minutes go by that same rule, and by more than two of the series'
    own steps: a quantile wobbles from minute to minute, and a stretch within
    that wobble is no slowdown.
    """

    quantile: Quantile
    baseline: float
    while_broken: float
    at_its_worst: float
    departed: bool


def latency_over(buckets: list[MetricBucket],
                 began: datetime,
                 until: datetime | None) -> list[LatencyLevels]:
    """How long requests took over the stretch the service was broken, at each
    quantile - over the same stretch and by the same rules as
    `error_rates_over`, and nothing where either side of it is empty.

    Departed only where it also rose by more than two of the series' own steps:
    a median read to the millisecond, swinging a millisecond either way, passes
    the calm's stretches whenever the broken minutes land on its slow ones, and
    told as a slowdown, that is noise.

    Held to the calm's single minutes too, since two steps is no floor for a
    quantile that swings by many: a p99 whose calm minutes ran from 365 ms to
    395 averaged 389 over six, past every calm stretch as long, with nothing
    slower. Held to their 95th percentile and not to the slowest, so one calm
    spike hides no slowdown. Over the 29 rises in the recorded incidents of
    2026-12-14 that stops the six that were noise and keeps the other 23."""
    sides = _either_side_of(buckets, began, until)

    if not sides.the_hour or not sides.broken:
        return []

    def levels(quantile: Quantile, reading: Callable[[MetricBucket], int]) -> LatencyLevels:
        while_broken = [float(reading(bucket)) for bucket in sides.broken]
        calm = [float(reading(bucket)) for bucket in sides.calm]
        baseline = _mean([float(reading(bucket)) for bucket in sides.the_hour])
        departed = (all(_went_higher_than(_mean(while_broken),
                                          _how_high_alone(calm, length).ceiling,
                                          max(calm)) is True
                        for length in (len(while_broken), 1))
                    and not is_within_its_own_noise(_mean(while_broken) - baseline, calm))

        return LatencyLevels(
            quantile=quantile,
            baseline=baseline,
            while_broken=_mean(while_broken),
            at_its_worst=max(while_broken),
            departed=departed
        )

    return [levels(quantile, _READINGS[quantile]) for quantile in QUANTILES]


class LoadLevels(BaseModel):
    """A load at three levels: before the incident began, on average while it
    was broken, and at its highest minute.

    Highest rather than worst: a load is no harm, and the error rate's word for
    its worst minute would call it one.
    """

    before: float
    while_broken: float
    at_its_highest: float


class DemandLevels(BaseModel):
    """What a confirmed demand-saturation rests on: the requests a minute, and
    the CPU in use as a share of its limit - `None` where, on either side, no
    minute read carried both, since a use with no limit is a share of nothing
    and a use nobody reported is no share at all.

    Nothing else the write-up is handed carries either. Told the volume only in
    the candidate's words, which it may not cite, a write-up rested the cause
    on Code-Fix's reading of a slow default instead.
    """

    requests: LoadLevels
    cpu_share: LoadLevels | None

    @property
    def reached_the_cpu_limit(self) -> bool:
        """Whether the CPU in use reached its limit in the stretch's highest
        minute, to the tenth of a percent its row says it to. False where no
        share was read: nothing says it did.

        As its row says it, since a use is a rate worked out over a minute: a
        CPU at its limit throughout can read 0.9998, which the row says as
        100.0%, and what is said beneath the row has to agree with it.
        """
        return self.cpu_share is not None and round(self.cpu_share.at_its_highest, 3) >= 1


def demand_over(buckets: list[MetricBucket],
                began: datetime,
                until: datetime | None) -> DemandLevels | None:
    """The load over the stretch the service was broken - over the same
    stretch and by the same rules as `error_rates_over`, and nothing where
    either side of it is empty.

    Before it began as the hour's median, not its mean: a load climbs for
    minutes before the latency departs from it, so the hour before the onset
    holds the start of the climb, and a mean over it reads higher than the calm
    the climb set off from.
    """
    sides = _either_side_of(buckets, began, until)

    if not sides.the_hour or not sides.broken:
        return None

    def levels(before: list[float], while_broken: list[float]) -> LoadLevels:
        return LoadLevels(before=median(before),
                          while_broken=_mean(while_broken),
                          at_its_highest=max(while_broken))

    def shares(minutes: list[MetricBucket]) -> list[float]:
        return [bucket.cpu_used_cores / bucket.cpu_limit_cores
                for bucket in minutes
                if bucket.cpu_used_cores is not None and bucket.cpu_limit_cores]

    shares_before, shares_while_broken = shares(sides.the_hour), shares(sides.broken)

    return DemandLevels(
        requests=levels([float(bucket.request_volume) for bucket in sides.the_hour],
                        [float(bucket.request_volume) for bucket in sides.broken]),
        cpu_share=(levels(shares_before, shares_while_broken)
                   if shares_before and shares_while_broken else None))


class RuleSeriesSpan(BaseModel):
    """What the series the paging rule evaluates read over a stretch of
    minutes: its lowest and its highest, the first and last minute carrying a
    reading, and the line the rule pages past - `None` where it went unread."""

    lowest: float
    highest: float
    first_minute: datetime
    last_minute: datetime
    line: float | None = None


def rule_series_before(buckets: list[MetricBucket],
                       alerted_at: datetime,
                       looked_over: timedelta) -> RuleSeriesSpan | None:
    """What the rule's series read over the `looked_over` before the alert -
    the minutes its condition is claimed to have held in.

    From the minute that stretch began inside, read whole, as a wait is read
    (`rule_held_before_the_onset`), to the last minute begun before the alert.
    `None` where no minute there carries a reading.
    """
    began = (alerted_at - looked_over).replace(second=0, microsecond=0)
    read = sorted(((bucket.bucket_id, bucket.rule_reading)
                   for bucket in buckets
                   if bucket.rule_reading is not None
                   and began <= bucket.bucket_id < alerted_at),
                  key=lambda minute: minute[0])

    if not read:
        return None

    values = [reading.value for _, reading in read]
    line = next((reading.line for _, reading in read if reading.line is not None), None)

    return RuleSeriesSpan(lowest=min(values),
                          highest=max(values),
                          first_minute=read[0][0],
                          last_minute=read[-1][0],
                          line=line.at if line is not None else None)


def rule_held_before_the_onset(buckets: list[MetricBucket],
                               onset_at: datetime,
                               alerted_at: datetime,
                               waits: timedelta) -> bool | None:
    """Whether the rule's series was past its line in every minute its wait
    reaches back to before the onset - what an alert sooner after the onset
    than the wait claims.

    From the minute the wait began inside, read whole: a minute is the finest
    the series comes in, and leaving out the one the wait began part-way
    through would leave nothing to weigh for an alert seconds short of the
    wait. `None` where no minute there carries a reading, or one carries no
    line to be past - nothing read is not a minute that failed to meet it.
    """
    began = (alerted_at - waits).replace(second=0, microsecond=0)
    readings = [bucket.rule_reading for bucket in buckets
                if bucket.rule_reading is not None
                and began <= bucket.bucket_id < onset_at]

    if not readings or any(reading.line is None for reading in readings):
        return None

    return all(reading.is_past_its_line() for reading in readings)


def first_minute_past_its_line(buckets: list[MetricBucket],
                               onset_at: datetime,
                               alerted_at: datetime) -> datetime | None:
    """The first minute from the onset to the alert in which the rule's series
    was past its line - where the time to the alert is measured from, since a
    fault that grows reaches the rule's line minutes after the onset, and the
    rule could not fire sooner. `None` where no minute there was past it.
    """
    return next((bucket.bucket_id
                 for bucket in sorted(buckets, key=lambda each: each.bucket_id)
                 if bucket.rule_reading is not None
                 and bucket.rule_reading.line is not None
                 and onset_at <= bucket.bucket_id < alerted_at
                 and bucket.rule_reading.is_past_its_line()),
                None)


def a_line_was_read(buckets: list[MetricBucket],
                    onset_at: datetime,
                    alerted_at: datetime) -> bool:
    """Whether any minute from the onset to the alert carries the rule's series
    with its line - what tells a line never passed from one never read.
    """
    return any(bucket.rule_reading is not None
               and bucket.rule_reading.line is not None
               and onset_at <= bucket.bucket_id < alerted_at
               for bucket in buckets)


def _mean(values: list[float]) -> float:
    return sum(values) / len(values)
