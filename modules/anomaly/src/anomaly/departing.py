"""Whether a minute departs from the window's calm: which series are judged, the
bar each has to clear, and how long a run of departed minutes has to last to be
a state rather than noise.

Internal to `anomaly`. An onset and a recovery both read which minutes
departed off this module, so neither decides that for itself.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from statistics import median
from typing import Final, NamedTuple

from evidence_contract import (
    RULE_READING_FIELD,
    MetricBucket,
    RuleLine,
    RuleReading,
    memory_was_read_throughout,
)

from anomaly.chance import chance_of_at_most
from anomaly.rare_failures import how_high_chance_takes, the_highest_the_rule_let_pass

# Five of a bucket's series are judged here - the error rate, the median, the
# 95th, the 99th and the memory in use - and the rest are retrieved without being
# judged. That is a decision rather than an omission, and utilisation is the case
# that makes it worth writing down: CPU tracks traffic, so a departure test over
# it dates an onset at the minute the load arrived, which is minutes before
# anything was wrong and sometimes a busy stretch where nothing ever was. A heap
# that departs its baseline departs it for a reason no traffic pattern explains,
# which is why that gauge is judged and this one is not.
#
# What a saturated service does to its customers is latency, and the five below
# already see that. So `cpu_used_cores`, `cpu_limit_cores`, `request_volume` and
# `cache_hit_ratio` are read by whoever is diagnosing and are no part of the
# judgement that there is an incident at all - see `departure_threshold`, which
# refuses to derive a floor from the reported volume for a related reason.
#
# A sixth series is judged where a window carries it: the one the paging rule
# evaluates, read in the rule's own direction. It is there because a rule can
# page on something none of the five can show - a model's confident share, a
# refusal rate - and a window judged on the five alone would call that alarm
# false. A series worse below its line is judged negated, so that "above the
# bar departs" holds for it as it does for the other five, and a minute it does
# not cover is no reading rather than a low one.

# The smallest wobble a baseline is credited with, as a fraction of the
# baseline itself. A window of identical minutes has zero measured spread, so
# without this floor every minute after it would sit infinitely many
# deviations away and the first rounding artefact would read as an incident.
# Relative rather than absolute for the same reason the whole rule is
# relative: 10% of a 0.5% error rate and 10% of an 8% one are both "quiet".
_MINIMUM_SPREAD_AS_FRACTION_OF_BASELINE = 0.1

# Where in the quiet stretch the baseline's spread is read off. High enough to
# reach the calm window's own worst minutes, which is what the spread has to
# cover - the alternative, an average deviation, is dragged to zero by a
# metric that only takes a few distinct values. A sampled error rate is
# exactly that: 200 requests a minute quantises it into half-percent steps, so
# most quiet minutes report the identical figure and the average deviation
# between them is zero however much the rate actually moves.
_QUIET_SPREAD_QUANTILE = 0.9

# How much of the quiet stretch its lowest minutes are left out of its range and of its
# step. A restart leaves a minute or two far under the rest, and one of them would widen
# both for the whole window: a CPU that doubled for an hour did not depart where it had
# restarted three hours before. The step as well as the range, because in a series that is
# otherwise the same every minute the way down to that one is the only step there is.
_THE_LOWEST_LEFT_OUT: Final = 0.1

# How many of a series' own steps a reading may move before the move is
# evidence rather than quantisation. Two, because one is the smallest change
# the series can express at all: a rate over two hundred requests reports 1.0%
# and 1.5% and nothing between, so a single step apart is what two identical
# minutes look like when one of them caught one more failure.
_WITHIN_THE_NOISE_OF_ITS_OWN_STEPS = 2.0

# The one of the five that can go unreported (`MAY_GO_UNREPORTED`).
THE_MEMORY: Final = "memory_used_bytes"

# How often chance has to reach a count of failures for it to be noise.
_RARER_THAN_NOISE: Final = 1 / 1000

# One request in twenty: the failing most rules page on. The most the error rate's bar
# may stand above its calm in a window that is to be evidence of a well service, and how
# many more have to fail after a change than before it for the change to be blamed.
WHAT_MOST_RULES_PAGE_ON: Final = 0.05

# How much of a window its opening is taken to be. A tenth, bounded below at
# three minutes, and both bounds are load-bearing. Longer, and the opening
# reaches into a departure that really is visible - a window whose calm first
# fifth is followed by a step gets read as having no start at all. Shorter, and
# a climb older than the window clears the threshold too far in to be
# recognised as one. Below three minutes there are too few readings to say
# anything about a spread at all, which is what bites on the short windows a
# demo actually serves.
_OPENING_AS_FRACTION_OF_WINDOW = 0.1
_SHORTEST_OPENING = 3

# The smallest wobble the opening's baseline is credited with. Far above the
# figure the quiet half is held to, because the two stretches are measured with
# very different confidence: half a window has seen the metric's range, and
# three or four minutes have not. A sampled error rate quantised into
# half-percent steps can read 0.5% for the window's first minutes and 1.0% for
# the next ten without anything having happened, and a short stretch has no way
# to know that - so the floor stands in for the noise those minutes were too
# few to observe. Measured: below about 0.35 that drift reads as an onset;
# above about 0.5 a real climb is dated late.
_MINIMUM_OPENING_SPREAD_AS_FRACTION_OF_BASELINE = 0.4


# How many readings from before an incident a series needs for them to be its
# calm. The quietest half of fewer holds too few to have seen how far the
# series moves when nothing is wrong, and its bar then sits inside that
# movement (spec §16).
FEWEST_CALM_MINUTES: Final = 20


class JudgedSeries(NamedTuple):
    """One of a window's series that a departure can appear in, turned so that
    worse is higher, and what else its bar is drawn from."""

    # A reading for each minute, `None` where the minute has none - as the memory in
    # use and the rule's series can, and no other.
    values: Sequence[float | None]
    # How many requests each reading is a share of, minute for minute: the error
    # rate's alone, and `None` for a series that is no share of requests.
    requests: Sequence[int] | None = None
    # The line the paging rule compares its own series with, and `None` for every
    # other and for a rule whose line could not be read.
    line: RuleLine | None = None

    @property
    def readings(self) -> list[float]:
        """The readings the series actually has, in window order - what a
        baseline is drawn from. A minute with no reading has no place in one."""
        return [value for value in self.values if value is not None]

    def in_minutes(self, minutes: Sequence[int]) -> JudgedSeries:
        """The series in these of the window's minutes alone, side by side."""
        return self._replace(
            values=[self.values[minute] for minute in minutes],
            requests=([self.requests[minute] for minute in minutes]
                      if self.requests is not None else None)
        )

    def before(self, minute: int) -> JudgedSeries:
        """The series as it stood when the window's `minute` began."""
        return self._replace(
            values=self.values[:minute],
            requests=self.requests[:minute] if self.requests is not None else None
        )


class CalmStretch(NamedTuple):
    """Which minutes of a window are taken to be calm, and how little spread
    they may be credited with.

    Two of these exist, each dating an onset of its own, and `find_onset`
    takes the earlier of the two - the minutes each finds departed are never
    joined. Ordered by value, the window's lowest half is the calm stretch -
    which is what keeps an older, already-resolved episode in the same window
    from being read as the current one. Ordered by time, the window's opening
    is the calm stretch - which is what makes a gradual climb visible at all,
    since the value-ordered calm half of a ramp *is* the early ramp and the
    spread derived from it is the slope rather than the noise.

    The floor travels with the stretch rather than being one number for the
    module, because it is a statement about how much the stretch has seen. So
    does `spread`, and for the same reason: the two stretches are different
    shapes of evidence and a spread read the same way from both is wrong about
    one of them.

    The value-ordered half is a sample of ordinary minutes with the incident
    removed, so what a bar has to clear is how far those minutes range - and
    reading a quantile *inside* the lowest half never looks at an ordinary
    minute at all. The opening is a stretch of consecutive time that may be
    rising, so its range is the slope rather than the noise, and a bar built
    from it would grow with the very climb it is there to date.
    """

    minutes: Callable[[Sequence[float]], list[float]]
    minimum_spread_as_fraction_of_baseline: float
    spread: Callable[[Sequence[float], float], float]


class AnomalyThresholds(NamedTuple):
    """Where the algorithm draws its three lines.

    A domain value, not settings: this package decides what counts as an
    incident starting and what counts as recovery, and a rule of that kind has
    no business knowing how Argus is configured - the root reads
    `AnomalySettings` and builds this from them. The caller already
    holds the numbers - the same arrangement `status_after(state, max_rounds)`
    has, and for the same reason.

    Required at every call, with no default. A default here would mean any
    caller left unwired silently gets these numbers instead of the deployment's,
    and the environment variable would stop taking effect without a single test
    going red - the test environment runs on these values anyway.
    """

    deviations_from_baseline: float
    persistence_minutes: int
    recovery_fraction_of_the_rise: float


def minutes_above(values: Sequence[float | None], ceiling: float) -> list[bool]:
    """Which of one series' minutes are above `ceiling`, in window order.

    The one place a reading is compared to a bar, and that is the point of it.
    Both questions this package asks about a signal - did it depart, and has it
    fallen back - are asked of the same comparison, and they were spelled
    separately: `minutes_departed` ored five inline comparisons and kept no record
    of which series departed, so the exclusion had to derive the fact again from
    a maximum. The two spellings then disagreed, and the disagreement was the bug.

    One series rather than five, because who wants the five ored together is the
    caller's question and not this one's. `minutes_departed` ors them; the
    exclusion in `recovery` asks about the single series it is being asked about.

    A minute with no reading is never above anything: one nobody read is not evidence
    of the incident. Of its end it is none either (`the_minutes_that_say`).
    """
    return [value is not None and value > ceiling for value in values]


def minutes_departed(buckets: Sequence[MetricBucket],
                     thresholds: AnomalyThresholds,
                     calm: CalmStretch) -> list[bool]:
    """Whether each minute, in window order, has left the baseline on error
    rate, any of the three latency quantiles, memory, or the paging rule's own
    series where the window carries it.

    All of them are checked because different failures move different metrics -
    a bad flag spikes errors, a slow dependency does not, and a leak moves
    neither until it has been climbing for hours. Memory is a leak's earliest
    and clearest signal, and it runs ahead of the latency and the errors it
    eventually causes: a detector reading only those would date every leak at
    the minute it became a user-visible failure.

    The three quantiles are three signals rather than one for the same reason.
    A fault that removes a fast path lives entirely in the median; a fault
    reaching a few requests in a hundred is below the p95 by arithmetic and
    lives entirely in the tail. Each is an incident the others cannot see.
    """
    if not buckets:
        return []

    each_series = [
        minutes_above(series.values, departure_threshold(series, thresholds, calm))
        for series in the_judged_series(buckets)
    ]

    return [any(minute) for minute in zip(*each_series, strict=True)]


# The five series a departure can appear in, each beside the name it is reported
# under. The memory's is one of a window that some minute reports it in.
#
# One declaration carrying both halves, because both are now read. The arithmetic
# below asks these five whether a signal moved; a consumer reporting that nothing
# moved has to say what it asked, and a claim that nothing departed is worth
# exactly as much as the signals behind it. Two lists - values here, names
# somewhere else - would be one fact said twice, and the copy that drifted would
# be the one nobody can check: a disproof naming a signal nobody judged reads
# exactly like one naming a signal that was.
_THE_SERIES_A_DEPARTURE_APPEARS_IN: tuple[
    tuple[str, Callable[[MetricBucket], float | None]], ...
] = (
    ("error_rate", lambda bucket: bucket.error_rate),
    ("p50_ms", lambda bucket: float(bucket.p50_ms)),
    ("p95_ms", lambda bucket: float(bucket.p95_ms)),
    ("p99_ms", lambda bucket: float(bucket.p99_ms)),
    (THE_MEMORY, lambda bucket: (float(bucket.memory_used_bytes)
                                 if bucket.memory_used_bytes is not None else None))
)

# What those five are called, for whoever has to say which signals were judged.
#
# Public where the pairs above are not: a caller reporting a judgement needs the
# names and has no business with the accessors, and a module reading a bucket for
# itself is a module not using this one's judgement at all.
THE_JUDGED_SIGNALS: tuple[str, ...] = tuple(
    name for name, _ in _THE_SERIES_A_DEPARTURE_APPEARS_IN
)

# The one of the five that is a share of the requests a minute served.
_A_SHARE_OF_REQUESTS: Final = "error_rate"

# What the paging rule's own series is reported under, beside the five.
_THE_RULES_SERIES = RULE_READING_FIELD


def signals_judged_in(buckets: Sequence[MetricBucket]) -> tuple[str, ...]:
    """The signals this window can say nothing departed in: the five, and the paging
    rule's own series wherever a minute of the window carries it - without the memory
    where a minute lacks a reading of it, since the climb may be in that minute.

    Per window rather than a constant: a disproof naming a signal the window never
    held reads exactly like one naming a signal it judged.
    """
    return tuple(name for name in names_of_the_judged_series(buckets)
                 if name != THE_MEMORY or memory_was_read_throughout(buckets))


def names_of_the_judged_series(buckets: Sequence[MetricBucket]) -> tuple[str, ...]:
    """What each of `the_judged_series` is called, in their order."""
    the_rules = (_THE_RULES_SERIES,) if _carries_the_rules_series(buckets) else ()

    return (*(name for name in THE_JUDGED_SIGNALS if _is_judged_in(buckets, name)), *the_rules)


def the_judged_series(buckets: Sequence[MetricBucket]) -> list[JudgedSeries]:
    """One window read as the series a departure can appear in.

    Named once, because every question about whether a signal moved is asked of
    these same series and an answer derived from fewer of them would be a
    different rule wearing this one's name. The memory where some minute reports it, the
    other four always, and last the rule's series where the window carries it, turned so
    that worse is higher.
    """
    the_services_own = [
        JudgedSeries(
            [read(bucket) for bucket in buckets],
            requests=([bucket.request_volume for bucket in buckets]
                      if name == _A_SHARE_OF_REQUESTS else None)
        )
        for name, read in _the_series_read_in(buckets)
    ]
    the_rules = the_rules_series_in(buckets)

    return the_services_own if the_rules is None else [*the_services_own, the_rules]


def _the_series_read_in(
    buckets: Sequence[MetricBucket]
) -> list[tuple[str, Callable[[MetricBucket], float | None]]]:
    """The five, without the memory where no minute reports it: a series with no reading
    has no level to depart from or to come back to."""
    return [(name, read) for name, read in _THE_SERIES_A_DEPARTURE_APPEARS_IN
            if _is_judged_in(buckets, name)]


def _is_judged_in(buckets: Sequence[MetricBucket], name: str) -> bool:
    """Whether the signal called `name`, one of the five, is judged in this window."""
    return (name != THE_MEMORY
            or any(bucket.memory_used_bytes is not None for bucket in buckets))


def the_rules_series_in(buckets: Sequence[MetricBucket]) -> JudgedSeries | None:
    """The paging rule's own series, turned so that worse is higher, or `None` where
    no minute of the window carries it."""
    if not _carries_the_rules_series(buckets):
        return None

    return JudgedSeries(
        [_oriented(bucket.rule_reading) for bucket in buckets],
        line=next(bucket.rule_reading.line for bucket in buckets
                  if bucket.rule_reading is not None)
    )


def minutes_past_the_rules_line(buckets: Sequence[MetricBucket]) -> list[bool]:
    """Whether the paging rule's condition holds in each minute, `False` where its series
    was not read."""
    return [bucket.rule_reading is not None and bucket.rule_reading.is_past_its_line()
            for bucket in buckets]


def the_error_rate_in(buckets: Sequence[MetricBucket]) -> JudgedSeries:
    """The one judged series that is a share of requests, with how many each
    minute's is a share of."""
    return next(series for series in the_judged_series(buckets) if series.requests is not None)


def _carries_the_rules_series(buckets: Sequence[MetricBucket]) -> bool:
    return any(bucket.rule_reading is not None for bucket in buckets)


def _oriented(reading: RuleReading | None) -> float | None:
    """A rule reading turned so that higher is worse, or `None` where the minute
    carries none."""
    if reading is None:
        return None

    return reading.value if reading.worse_when == "above" else -reading.value


def run_length_from(departures: Sequence[bool], start: int) -> int:
    """How many consecutive minutes stay departed from `start` onwards."""
    length = 0

    while start + length < len(departures) and departures[start + length]:
        length += 1

    return length


def persisted_runs(departures: Sequence[bool],
                   thresholds: AnomalyThresholds) -> Iterator[int]:
    """Where each run of departed minutes long enough to be a state begins, in
    window order - `anomaly_persistence_minutes` or more, and a run cut off by the
    window's end held to that like any other."""
    for start, departed in enumerate(departures):
        if (departed and (start == 0 or not departures[start - 1])
                and run_length_from(departures, start) >= thresholds.persistence_minutes):
            yield start


def departure_threshold(series: JudgedSeries,
                        thresholds: AnomalyThresholds,
                        calm: CalmStretch) -> float:
    """The value a minute has to exceed to count as the incident, derived
    from the stretch of the window `calm` takes to be quiet.

    The baseline is taken from part of the window rather than from all of it:
    the incident's own minutes are in there too, and they are exactly the ones
    that would drag a whole-window average up and hide the onset. A median
    rather than a mean for the same reason - one 30% minute moves a mean, and
    moves a median not at all.

    How the spread is read belongs to the stretch, because the two stretches are
    different shapes of evidence - see `CalmStretch`.

    The value-ordered half reads its range, and that is the correction to this
    function's history of being wrong. That stretch is the window's lowest half
    *by value*, so a quantile taken inside it is still below the middle of the
    series: the 90th percentile of the lowest half is about the 45th of the
    whole, and the distance from there to the 25th is not a measure of how far
    ordinary minutes reach. It cannot be, because it never looks at one. On a
    rate sampled over a couple of hundred requests and quantised into
    half-percent steps the two quantiles land on the identical figure, the
    measured spread is exactly zero, and the bar falls back on a floor of a
    tenth of the baseline - a few thousandths above a level calm minutes clear
    five times over.

    The cost was paid at both ends. Calm windows reported an onset in a little
    over half of all runs, and a deployment rollback that had genuinely
    ended an incident was refused, because the error rate - which never moves
    in that scenario at all - read as still elevated on every minute after it.

    Neither stretch reaches above the lowest half of the window, and that is
    deliberate. Taking the window's own upper quantile would measure the fault
    rather than the noise: a flag toggle putting a tenth of the window at thirty
    percent errors would set a bar no incident could ever clear.

    Floored twice over, and the second floor is the one that matters on a short
    window. A stretch of four quantised minutes has a range of one step or none,
    so the range degenerates exactly where the quantile did - and the fraction
    of the baseline that catches it is a tenth of one percent, which is nothing.
    A series only resolves differences the size of its own step, so a departure
    inside a couple of those is a departure the measurement cannot claim to have
    seen. Read from the series, and from its requests only where they make the
    step larger (`_what_the_series_resolves`), because the reported volume is not
    always the number of requests a rate was actually measured over, and a floor
    derived from an overstated one is no floor.

    Raised where that arithmetic has too little to say, and never lowered. Over a
    calm of noughts, to how high chance takes a series that fails now and then
    (`how_high_chance_takes`) - asked where both the stretch and the window's
    quietest half are nought, so a window that opens on a failure is judged as
    the rest of it is. Over any calm, to the highest the paging rule has let its
    own series go (`the_highest_the_rule_let_pass`).
    """
    deviations = thresholds.deviations_from_baseline

    readings = series.readings
    quiet = calm.minutes(readings)
    baseline = median(quiet)
    spread = max(
        calm.spread(quiet, baseline),
        abs(baseline) * calm.minimum_spread_as_fraction_of_baseline,
        _WITHIN_THE_NOISE_OF_ITS_OWN_STEPS * _what_the_series_resolves(quiet, series.requests)
    )
    bar = baseline + deviations * spread

    if baseline == 0 and is_nought_when_quiet(readings):
        bar = max(bar, how_high_chance_takes(
            readings, series.requests, persistence_minutes=thresholds.persistence_minutes
        ))

    if series.line is not None:
        bar = the_highest_the_rule_let_pass(readings, series.line, bar)

    return bar


def could_hide_an_incident(buckets: Sequence[MetricBucket],
                           thresholds: AnomalyThresholds) -> bool:
    """Whether the error rate moves so far by itself in this window that an incident
    worth a page could sit under its bar unseen - as it does where a minute has so
    few requests that one or two failures are a tenth of it.

    Asked of a window nothing departs in, which on such a service is no evidence
    that nothing is wrong. `False` of one that carries the paging rule's own series,
    which shows what the rule saw however far the error rate moves.
    """
    if not buckets or _carries_the_rules_series(buckets):
        return False

    rate = the_error_rate_in(buckets)
    calm = median(THE_QUIETEST_MINUTES.minutes(rate.readings))

    return (departure_threshold(rate, thresholds, THE_QUIETEST_MINUTES) - calm
            > WHAT_MOST_RULES_PAGE_ON)


def is_nought_when_quiet(readings: Sequence[float]) -> bool:
    """Whether a series' quietest half is all nought, in one that never goes
    below it: a calm with no level of its own to return to but nought."""
    return min(readings) >= 0 and max(_the_quietest_minutes(readings)) == 0


def is_within_its_own_noise(rise: float, quiet: Sequence[float]) -> bool:
    """Whether `rise` is no more than two of the steps `quiet` - a series'
    calm readings - moves in: a move the series cannot claim to have seen."""
    return rise <= (_WITHIN_THE_NOISE_OF_ITS_OWN_STEPS
                    * _what_the_series_resolves(quiet, requests=None))


def failures_are_within_their_noise(broken: Sequence[MetricBucket],
                                    the_hour: Sequence[MetricBucket],
                                    calm: Sequence[MetricBucket]) -> bool:
    """Whether chance alone, more than one time in a thousand, fails as many requests
    as failed over the `broken` minutes, at the rate of `the_hour` before them - or of
    all the `calm` read, where that says more (`_how_often_one_fails`).

    Counted, and not held to the steps the rate moves in as a latency is
    (`is_within_its_own_noise`). On steady traffic a step is a whole request of a
    minute, which an average over thirty minutes hides many failures under. Where
    traffic varies it is the gap between two volumes, which any rise at all is past.
    """
    step = _what_the_series_resolves([minute.error_rate for minute in calm], requests=None)
    counted = _failures_counted(broken, step)
    by_chance = 1 - chance_of_at_most(
        round(counted.failed) - 1, round(counted.of), _how_often_one_fails(the_hour, calm, step)
    )

    return by_chance > _RARER_THAN_NOISE


class _Counted(NamedTuple):
    """How many requests failed, of how many - neither whole, since a minute may
    count for fewer than it answered."""

    failed: float
    of: float

    def rate(self, failed_besides: int = 0) -> float:
        """The share that failed, had `failed_besides` more of them."""
        return (self.failed + failed_besides) / max(1, self.of)


def _failures_counted(minutes: Sequence[MetricBucket], step: float) -> _Counted:
    """The failures of `minutes`, each counted as as many requests as its rate
    resolves, never more than it answered and never fewer than one: a minute that has
    a rate answered something, though the volume beside it can be read as nought.

    A rate can be read over a fraction of the volume reported beside it, and a minute
    of a hundred requests is no evidence about a thousand. `step` is what the rate
    moves in, nought where it never moved.
    """
    of = [max(1, min(1 / step, minute.request_volume) if step else minute.request_volume)
          for minute in minutes]

    return _Counted(
        failed=sum(minute.error_rate * requests
                   for minute, requests in zip(minutes, of, strict=True)),
        of=sum(of)
    )


def _how_often_one_fails(the_hour: Sequence[MetricBucket],
                         calm: Sequence[MetricBucket],
                         step: float) -> float:
    """The rate chance is taken at: the hour's, or that of all the calm where it
    is higher, but no higher than one more failure in the hour would have made it.

    An hour in which none failed says little of how rarely one does, and a blip
    hours earlier says nothing of this incident.
    """
    in_the_hour = _failures_counted(the_hour, step)

    return max(in_the_hour.rate(),
               min(_failures_counted(calm, step).rate(), in_the_hour.rate(failed_besides=1)))


def _what_the_series_resolves(quiet: Sequence[float], requests: Sequence[int] | None) -> float:
    """The finest difference these readings actually distinguish.

    The smallest gap between two distinct values. A rate sampled over two
    hundred requests moves in half-percent steps whatever it reports its volume
    as, and this is what says so. Continuous enough series answer with the
    millisecond they are rounded to, which floors nothing.

    Asked of the quiet stretch rather than of the whole window, because a
    smallest gap is only a quantisation step among readings that are all
    ordinary. Across a whole window the two nearest distinct values may be the
    calm level and the incident's, and a floor built from that measures the
    fault and then hides it.

    Zero where every reading is identical, its lowest tenth left out as it is of the
    range, which is right: a series that never moved offers no evidence about how far
    it moves, and the other two floors are what stand in for that.

    Never less than one request of a usual minute, where the stretch holds a
    failure at all. Traffic that varies makes the gap between two readings a gap
    between two volumes: one failure in 198 requests and one in 203 are a tenth of
    a thousandth apart, which nothing resolves.
    """
    distinct = sorted(set(_without_the_lowest(quiet)))
    gaps = [later - earlier for earlier, later in zip(distinct, distinct[1:], strict=False)]
    smallest = min(gaps) if gaps else 0.0

    if requests is None or not any(quiet):
        return smallest

    return max(smallest, 1 / max(1, median(requests)))


def _without_the_lowest(quiet: Sequence[float]) -> list[float]:
    """These readings in order, the lowest tenth of them left out."""
    return sorted(quiet)[int(len(quiet) * _THE_LOWEST_LEFT_OUT):]


def _the_quietest_minutes(values: Sequence[float]) -> list[float]:
    """The window's lowest half by value, in order."""
    return sorted(values)[: max(1, len(values) // 2)]


def _the_windows_opening(values: Sequence[float]) -> list[float]:
    """The window's earliest minutes, sorted so a spread can be read off them.

    Earliest among the minutes the series was read in, because the caller drops
    the unread ones first - and deliberately. A rule's series first read partway
    into the window is judged from its own first readings; cut by position
    instead, its opening is empty, and a climb after ten calm read minutes went
    undated where this order dates it.
    """
    return sorted(values[: opening_length(len(values))])


def opening_length(window_length: int) -> int:
    """How many of a window's earliest minutes are taken to be its opening."""
    return max(
        _SHORTEST_OPENING, round(window_length * _OPENING_AS_FRACTION_OF_WINDOW)
    )


def _how_far_the_quiet_minutes_range(quiet: Sequence[float],
                                     _baseline: float) -> float:
    """The distance from the quietest minute to the least quiet one, the lowest tenth of
    them left out.

    Two-sided, which a quantile taken inside the lowest half cannot be, and
    safe from the incident, which is not in that half by construction.
    """
    those_that_count = _without_the_lowest(quiet)

    return those_that_count[-1] - those_that_count[0]


def _how_far_the_opening_climbs(opening: Sequence[float],
                                baseline: float) -> float:
    """How far the opening's worst minutes sit above its median.

    Not its range, because these minutes are consecutive rather than selected:
    an opening that is already rising has a range equal to its own slope, and a
    bar built from that grows with the climb it exists to date - which is how a
    ramp filling the whole window came to report a confident start in the middle
    of itself.
    """
    return _quantile(opening, _QUIET_SPREAD_QUANTILE) - baseline


# What is unusual for this service, and what this window looked like when it
# began. Neither is discarded in favour of the other: the first is what tells an
# older resolved episode from the current one, the second is the only one that
# can see a climb.
THE_QUIETEST_MINUTES = CalmStretch(
    minutes=_the_quietest_minutes,
    minimum_spread_as_fraction_of_baseline=_MINIMUM_SPREAD_AS_FRACTION_OF_BASELINE,
    spread=_how_far_the_quiet_minutes_range
)
THE_WINDOWS_OPENING = CalmStretch(
    minutes=_the_windows_opening,
    minimum_spread_as_fraction_of_baseline=(
        _MINIMUM_OPENING_SPREAD_AS_FRACTION_OF_BASELINE
    ),
    spread=_how_far_the_opening_climbs
)


def _quantile(sorted_values: Sequence[float], quantile: float) -> float:
    """The value at `quantile` of an already-sorted sequence, by nearest rank.

    Nearest rank rather than an interpolating quantile because the values are
    a handful of quantised measurements: interpolating between two of them
    invents a rate the service never reported.
    """
    return sorted_values[round(quantile * (len(sorted_values) - 1))]
