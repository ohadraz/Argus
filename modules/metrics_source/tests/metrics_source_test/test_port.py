"""The metrics source's ports, as every adapter of them answers.

What the ports promise, asked of each adapter over one seed: the Prometheus
adapter against a Prometheus served in-process (`framework.prometheus_world`),
and the in-memory double (`metrics_source_double`). A promise one of them keeps
and the other does not fails here, so the double cannot drift from the ports,
and the ports name nothing only Prometheus's wire could answer.

The promises and nothing beyond them. Which PromQL a minute's fields are read
by, what a query measures and the unit its metric's name carries, and how a
sample that is no number is read, are the wire suites'
(`test_prometheus_adapter.py`, `test_prometheus_units.py`).
"""

from __future__ import annotations

import dataclasses
import math
from datetime import UTC, datetime, timedelta
from typing import Protocol

import pytest
from argus_testkit import (
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    the_answer_was,
    the_error_mentioned,
)
from evidence_contract import (
    MAY_GO_UNREPORTED,
    Measure,
    MetricBucket,
    RuleLine,
    RuleReading,
    RuleSeries,
    SeriesQuery,
)
from metrics_source import (
    MetricsSource,
    MetricsSourceUnavailable,
    SeriesClassifier,
    SeriesKind,
)
from metrics_source.prometheus_adapter import QUERIES, buckets_between, what_the_series_is
from metrics_source_double import HeldSeries, InMemoryMetrics, MetricsState

from metrics_source_test.framework import PrometheusWorld, prometheus_settings

_A_MINUTE = timedelta(minutes=1)
A_DAY = timedelta(days=1)

SOME_SERVICE = "kukibuki-service"
SOME_OTHER_SERVICE = "shuki-service"

# Five minutes in a row, each told apart by every figure it carries.
THE_FIRST_MINUTE = datetime(2026, 11, 28, 9, 30, tzinfo=UTC)
MINUTES = tuple(THE_FIRST_MINUTE + _A_MINUTE * at for at in range(5))
PART_OF_A_MINUTE = timedelta(seconds=20)

SOME_RULE_QUERY = SeriesQuery("avg(some_confident_ratio)")
A_QUERY_THE_SOURCE_CANNOT_READ = SeriesQuery("this is not a query (")
SOME_LINE = RuleLine(at=0.05, fires_on_it=False)
SOME_RULE_SERIES = RuleSeries(query=SOME_RULE_QUERY, worse_when="above", line=SOME_LINE)
A_RULE_SERIES_NOT_HELD = RuleSeries(query=A_QUERY_THE_SOURCE_CANNOT_READ, worse_when="below")


# The figures a minute cannot be made without, but the error rate, which a service that has
# not failed yet has none of.
FIGURES_A_SERVICE_HAS_HAD = [
    "p50_ms", "p95_ms", "p99_ms", "request_volume"
]


def _a_minute(at: int) -> MetricBucket:
    """The minute `at` minutes after the first, every figure its own - here
    rather than among the helpers below, since the cases' parameters are built
    from it. The odd minutes keep no cache, set no limit, and have a CPU use, a
    memory use and a start nobody reported: absent stays absent."""
    return MetricBucket(
        bucket_id=MINUTES[at],
        error_rate=0.0125 * (at + 1),
        p50_ms=40 + at,
        p95_ms=120 + at,
        p99_ms=300 + at,
        request_volume=1000 + at,
        memory_used_bytes=None if at % 2 else 200_000_000 + at,
        memory_limit_bytes=None if at % 2 else 512_000_000,
        process_start_time_seconds=None if at % 2 else 1_764_316_800.0 + at,
        cpu_used_cores=None if at % 2 else 0.25 + at / 100,
        cpu_limit_cores=None if at % 2 else 2.0,
        cache_hit_ratio=None if at % 2 else 0.875 - at / 100
    )


class _StandsUp(Protocol):
    def __call__(self, state: MetricsState, *, unreachable: bool = ...) -> MetricsSource:
        ...


class _StandsUpAClassifier(Protocol):
    def __call__(self,
                 state: MetricsState,
                 *,
                 unreachable: bool = ...) -> SeriesClassifier:
        ...


def _in_memory(state: MetricsState, *, unreachable: bool = False) -> MetricsSource:
    return InMemoryMetrics(state, unreachable=unreachable)


def _prometheus(state: MetricsState, *, unreachable: bool = False) -> MetricsSource:
    world = PrometheusWorld(state, unreachable=unreachable)

    def source(service: str,
               started_at: datetime,
               ended_at: datetime,
               rule_series: RuleSeries | None) -> list[MetricBucket]:
        return buckets_between(service, started_at, ended_at, prometheus_settings(), world.get,
                               rule_series=rule_series, reported_by=state.service)

    return source


def _the_in_memory_classifier(state: MetricsState,
                              *,
                              unreachable: bool = False) -> SeriesClassifier:
    return InMemoryMetrics(state, unreachable=unreachable).classify


def _the_prometheus_classifier(state: MetricsState,
                               *,
                               unreachable: bool = False) -> SeriesClassifier:
    """Reads no source at all, so there is nothing for `unreachable` to stop."""
    def classify(service: str, query: SeriesQuery, /) -> SeriesKind:
        return what_the_series_is(service, query, prometheus_settings())

    return classify


EVERY_ADAPTER = pytest.mark.parametrize("stand_up", [
    pytest.param(_in_memory, id="in-memory"),
    pytest.param(_prometheus, id="prometheus")
])

EVERY_CLASSIFIER = pytest.mark.parametrize("stand_up", [
    pytest.param(_the_in_memory_classifier, id="in-memory"),
    pytest.param(_the_prometheus_classifier, id="prometheus")
])


@pytest.mark.unit
@EVERY_ADAPTER
def test_the_minutes_of_a_window_are_those_the_source_holds_in_it_in_order(
    stand_up: _StandsUp
) -> None:
    # Held out of order, so an adapter answering in the order it holds them
    # would be caught.
    Scenario() \
        .given(source := stand_up(_a_source_holding(2, 0, 1))) \
        .when(lambda: source(SOME_SERVICE, MINUTES[0], MINUTES[2] + PART_OF_A_MINUTE,
                              rule_series=None)) \
        .then(the_answer_was([_a_minute(0), _a_minute(1), _a_minute(2)]))


@pytest.mark.unit
@EVERY_ADAPTER
@pytest.mark.parametrize(("started_at", "ended_at", "minutes"), [
    pytest.param(MINUTES[1], MINUTES[3], [1, 2, 3], id="on-the-minutes"),
    pytest.param(MINUTES[1] + PART_OF_A_MINUTE, MINUTES[3] + PART_OF_A_MINUTE, [2, 3],
                 id="inside-the-minutes")
])
def test_a_window_runs_from_the_first_minute_begun_in_it_to_the_one_it_ends_in(
    stand_up: _StandsUp, started_at: datetime, ended_at: datetime, minutes: list[int]
) -> None:
    # A minute begun before the window starts is not in it; the one its end
    # falls in is, finished or not.
    Scenario() \
        .given(source := stand_up(_a_source_holding(0, 1, 2, 3, 4))) \
        .when(lambda: source(SOME_SERVICE, started_at, ended_at, rule_series=None)) \
        .then(the_answer_was([_a_minute(at) for at in minutes]))


@pytest.mark.unit
@EVERY_ADAPTER
@pytest.mark.parametrize("last_heard_from", [
    pytest.param(MINUTES[1], id="minutes-before-it"),
    pytest.param(MINUTES[4] - A_DAY, id="a-day-before-it-ended"),
    pytest.param(MINUTES[4] - A_DAY - _A_MINUTE, id="over-a-day-before-it-ended"),
    pytest.param(MINUTES[4] + A_DAY, id="only-since-it-ended")
])
def test_a_window_nobody_heard_from_is_empty(stand_up: _StandsUp,
                                             last_heard_from: datetime) -> None:
    Scenario() \
        .given(source := stand_up(_a_source_last_heard_from_at(last_heard_from))) \
        .when(lambda: source(SOME_SERVICE, MINUTES[3], MINUTES[4], rule_series=None)) \
        .then(the_answer_was([]))


@pytest.mark.unit
@EVERY_ADAPTER
def test_a_window_of_a_service_that_was_never_heard_from_is_empty(stand_up: _StandsUp) -> None:
    # New, or down for as long as the source remembers: nobody heard from it, which is
    # what no minutes say.
    Scenario() \
        .given(source := stand_up(_a_source_holding())) \
        .when(lambda: source(SOME_SERVICE, MINUTES[3], MINUTES[4], rule_series=None)) \
        .then(the_answer_was([]))


@pytest.mark.unit
@EVERY_ADAPTER
def test_a_minute_of_a_window_longer_than_the_day_is_read_however_early_in_it(
    stand_up: _StandsUp
) -> None:
    # Nothing was held in the window's last day, and the window itself was answered.
    two_days_before = MINUTES[4] - 2 * A_DAY

    Scenario() \
        .given(source := stand_up(_a_source_last_heard_from_at(two_days_before))) \
        .when(lambda: source(SOME_SERVICE, two_days_before, MINUTES[4], rule_series=None)) \
        .then(the_answer_was([
            _a_minute(0).model_copy(update={"bucket_id": two_days_before})
        ]))


@pytest.mark.unit
@EVERY_ADAPTER
def test_a_window_with_no_whole_minute_is_empty_whatever_the_source_held(
    stand_up: _StandsUp
) -> None:
    # No minute was asked about, so nothing is missing from the answer.
    Scenario() \
        .given(source := stand_up(_a_source_holding())) \
        .when(lambda: source(SOME_SERVICE, MINUTES[2], MINUTES[0], rule_series=None)) \
        .then(the_answer_was([]))


@pytest.mark.unit
@EVERY_ADAPTER
@pytest.mark.parametrize(("started_at", "ended_at"), [
    pytest.param(MINUTES[1] + PART_OF_A_MINUTE, MINUTES[1] + 2 * PART_OF_A_MINUTE,
                 id="inside-one-minute"),
    pytest.param(MINUTES[2], MINUTES[0], id="ended-before-it-began")
])
def test_a_window_with_no_whole_minute_in_it_is_empty(
    stand_up: _StandsUp, started_at: datetime, ended_at: datetime
) -> None:
    # The first minute begun in the window comes after the one its end falls
    # in, so none is in it - an answer, not a source that could not give one.
    Scenario() \
        .given(source := stand_up(_a_source_holding(0, 1, 2))) \
        .when(lambda: source(SOME_SERVICE, started_at, ended_at, rule_series=None)) \
        .then(the_answer_was([]))


@pytest.mark.unit
@EVERY_ADAPTER
@pytest.mark.parametrize("figure", FIGURES_A_SERVICE_HAS_HAD)
@pytest.mark.parametrize("minutes", [
    pytest.param((MINUTES[0], MINUTES[2]), id="beside-others-in-the-window"),
    pytest.param((MINUTES[3], MINUTES[4]), id="beside-others-in-the-day-it-ends")
])
def test_a_figure_that_was_never_there_beside_others_that_were_is_an_error_naming_it(
    stand_up: _StandsUp, minutes: tuple[datetime, datetime], figure: str
) -> None:
    # Dropped in silence, every minute would say that nobody heard from a service that is up.
    held = (0, 1, 2)
    started_at, ended_at = minutes

    Scenario() \
        .given(source := stand_up(dataclasses.replace(
            _a_source_holding(*held), lacking=tuple((MINUTES[at], figure) for at in held)
        ))) \
        .when(attempting(lambda: source(SOME_SERVICE, started_at, ended_at, rule_series=None))) \
        .then(all_of(
            an_error_was_raised(MetricsSourceUnavailable),
            the_error_mentioned(figure)
        ))


@pytest.mark.unit
@EVERY_ADAPTER
def test_a_service_nothing_was_ever_heard_of_is_an_empty_window(stand_up: _StandsUp) -> None:
    # The odd minutes have no CPU use either, so nothing says that a name is wrong: the
    # service is down, or new.
    held = (1, 3)

    Scenario() \
        .given(source := stand_up(dataclasses.replace(
            _a_source_holding(*held),
            lacking=tuple((MINUTES[at], figure)
                          for at in held for figure in FIGURES_A_SERVICE_HAS_HAD)
        ))) \
        .when(lambda: source(SOME_SERVICE, MINUTES[0], MINUTES[3], rule_series=None)) \
        .then(the_answer_was([]))


@pytest.mark.unit
@EVERY_ADAPTER
@pytest.mark.parametrize("figure", FIGURES_A_SERVICE_HAS_HAD)
def test_a_minute_lacking_a_figure_others_have_is_not_reported(stand_up: _StandsUp,
                                                               figure: str) -> None:
    # Reported as zero, it would be a minute the service served nothing in.
    Scenario() \
        .given(source := stand_up(dataclasses.replace(
            _a_source_holding(0, 1, 2), lacking=((MINUTES[1], figure),)
        ))) \
        .when(lambda: source(SOME_SERVICE, MINUTES[0], MINUTES[2], rule_series=None)) \
        .then(the_answer_was([_a_minute(0), _a_minute(2)]))


@pytest.mark.unit
@EVERY_ADAPTER
@pytest.mark.parametrize("figure", sorted(MAY_GO_UNREPORTED))
def test_a_figure_nobody_ever_reported_is_left_out_of_the_minutes(stand_up: _StandsUp,
                                                                  figure: str) -> None:
    # Refused, the service's errors and latencies would go unread with it.
    minutes = [_a_minute(at).model_copy(update={figure: None}) for at in range(3)]

    Scenario() \
        .given(source := stand_up(MetricsState(service=SOME_SERVICE, minutes=tuple(minutes)))) \
        .when(lambda: source(SOME_SERVICE, MINUTES[0], MINUTES[2], rule_series=None)) \
        .then(the_answer_was(minutes))


@pytest.mark.unit
@EVERY_ADAPTER
def test_a_source_nothing_reaches_is_unavailable_rather_than_empty(stand_up: _StandsUp) -> None:
    Scenario() \
        .given(source := stand_up(_a_source_holding(0, 1), unreachable=True)) \
        .when(attempting(lambda: source(SOME_SERVICE, MINUTES[0], MINUTES[1], rule_series=None))) \
        .then(an_error_was_raised(MetricsSourceUnavailable))


@pytest.mark.unit
@EVERY_ADAPTER
def test_a_source_holding_one_services_metrics_refuses_to_read_them_as_anothers(
    stand_up: _StandsUp
) -> None:
    # Read, it would answer an incident on one service with another one's
    # minutes, in exactly the shape a right answer has.
    Scenario() \
        .given(source := stand_up(_a_source_holding(0, 1))) \
        .when(attempting(lambda: source(SOME_OTHER_SERVICE, MINUTES[0], MINUTES[1],
                                        rule_series=None))) \
        .then(all_of(
            an_error_was_raised(MetricsSourceUnavailable),
            the_error_mentioned(SOME_SERVICE),
            the_error_mentioned(SOME_OTHER_SERVICE)
        ))


@pytest.mark.unit
@EVERY_ADAPTER
def test_a_rule_s_series_is_read_on_each_minute_it_answers_for(stand_up: _StandsUp) -> None:
    # Read on the second and third minutes, and not the first.
    some_readings = ((MINUTES[1], 0.0625), (MINUTES[2], 0.03125))

    Scenario() \
        .given(source := stand_up(MetricsState(
            SOME_SERVICE,
            minutes=tuple(_a_minute(at) for at in (0, 1, 2)),
            series=(HeldSeries(query=SOME_RULE_QUERY, readings=some_readings),)
        ))) \
        .when(lambda: source(SOME_SERVICE, MINUTES[0], MINUTES[2], SOME_RULE_SERIES)) \
        .then(the_answer_was([
            _a_minute(0),
            *(_a_minute(at).model_copy(update={"rule_reading": RuleReading(
                value=value, worse_when=SOME_RULE_SERIES.worse_when, line=SOME_LINE
            )}) for at, (_, value) in zip((1, 2), some_readings, strict=True))
        ]))


@pytest.mark.unit
@EVERY_ADAPTER
def test_a_rule_s_series_the_source_cannot_read_leaves_the_window_served_without_it(
    stand_up: _StandsUp
) -> None:
    Scenario() \
        .given(source := stand_up(_a_source_holding(0, 1))) \
        .when(lambda: source(SOME_SERVICE, MINUTES[0], MINUTES[1], A_RULE_SERIES_NOT_HELD)) \
        .then(the_answer_was([_a_minute(0), _a_minute(1)]))


@pytest.mark.unit
@EVERY_CLASSIFIER
@pytest.mark.parametrize("unreachable", [
    pytest.param(False, id="reachable"),
    pytest.param(True, id="unreachable")
])
def test_a_query_the_source_cannot_read_measures_something_else_in_no_unit(
    stand_up: _StandsUpAClassifier, *, unreachable: bool
) -> None:
    # Never raised: whatever the source says, a query is classified.
    Scenario() \
        .given(classify := stand_up(_a_source_holding(0), unreachable=unreachable)) \
        .when(lambda: classify(SOME_SERVICE, A_QUERY_THE_SOURCE_CANNOT_READ)) \
        .then(the_answer_was(SeriesKind(measures=Measure.OTHER, unit=None)))


@pytest.mark.unit
@pytest.mark.parametrize(("stand_up", "state"), [
    pytest.param(_in_memory,
                 MetricsState(SOME_SERVICE,
                              minutes=(_a_minute(0).model_copy(update={"error_rate": math.nan}),)),
                 id="in-memory-a-figure-that-is-no-number"),
    pytest.param(_in_memory,
                 MetricsState(SOME_SERVICE, minutes=(), series=(
                     HeldSeries(query=SOME_RULE_QUERY, readings=((MINUTES[0], math.nan),)),
                 )),
                 id="in-memory-a-reading-that-is-no-number"),
    pytest.param(_in_memory,
                 MetricsState(SOME_SERVICE,
                              minutes=(_a_minute(0).model_copy(update={"rule_reading": RuleReading(
                     value=SOME_LINE.at, worse_when=SOME_RULE_SERIES.worse_when
                 )}),)),
                 id="in-memory-a-minute-carrying-a-rule-s-reading"),
    pytest.param(_in_memory,
                 MetricsState(SOME_SERVICE, minutes=(_a_minute(0),),
                              lacking=((MINUTES[0], "cache_hit_ratio"),)),
                 id="in-memory-a-figure-lacking-that-its-minute-may-be-without"),
    pytest.param(_prometheus,
                 MetricsState(SOME_SERVICE, minutes=(), series=(
                     HeldSeries(query=SeriesQuery(QUERIES["error_rate"]), readings=()),
                 )),
                 id="prometheus-a-series-held-under-a-field-s-own-query")
])
def test_a_seed_no_source_could_report_is_refused(stand_up: _StandsUp,
                                                  state: MetricsState) -> None:
    # Refused when built rather than answered: a stand-in answering it would
    # answer what the adapter never could, and a suite seeded so would pass
    # over a source that does not exist.
    Scenario() \
        .when(attempting(lambda: stand_up(state))) \
        .then(an_error_was_raised(ValueError))


def _a_source_holding(*minutes: int) -> MetricsState:
    """A source reporting these minutes, in this order, and no series beyond."""
    return MetricsState(SOME_SERVICE, minutes=tuple(_a_minute(at) for at in minutes))


def _a_source_last_heard_from_at(minute: datetime) -> MetricsState:
    """A source whose one minute began at `minute`."""
    return MetricsState(SOME_SERVICE, minutes=(
        _a_minute(0).model_copy(update={"bucket_id": minute}),
    ))
