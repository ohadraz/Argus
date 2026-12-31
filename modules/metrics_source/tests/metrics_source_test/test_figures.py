"""What Argus asks of a service's figures: which minutes can be made of what was read, and
what a figure that was never there says."""

from __future__ import annotations

from collections.abc import Collection
from datetime import UTC, datetime, timedelta

import pytest
from argus_testkit import Assertion, Kept, Scenario, all_of, the_answer_was
from evidence_contract import Measure, MetricBucket, RuleReading
from metrics_source.figures import (
    Missing,
    NeverThere,
    WereThere,
    the_figures_never_there,
    the_measure_of,
    the_minutes_read,
)

A_MINUTE = timedelta(minutes=1)
SOME_MINUTE = datetime(2026, 11, 28, 9, 30, tzinfo=UTC)
THE_WINDOWS_END = SOME_MINUTE + A_MINUTE
MONTHS_LATER = THE_WINDOWS_END + timedelta(days=90)

# Written out rather than imported: a figure that comes to be needed, or stops, is a change
# to what Argus asks of a service, and this is what says so.
NEEDED = {
    "error_rate": 0.25, "p50_ms": 40.0, "p95_ms": 120.0, "p99_ms": 300.0,
    "request_volume": 1000.0
}
WHAT_NOBODY_MAY_REPORT = {"cpu_used_cores", "memory_used_bytes", "process_start_time_seconds"}
EVERY_SERVICE_HAS_HAD = (set(NEEDED) - {"error_rate"}) | WHAT_NOBODY_MAY_REPORT


@pytest.mark.unit
def test_a_minute_is_made_of_the_figures_it_needs_and_what_else_was_read() -> None:
    some_reading = RuleReading(value=0.5, worse_when="above")

    Scenario() \
        .when(lambda: the_minutes_read({SOME_MINUTE: {
            **NEEDED, "memory_used_bytes": 200_000_000.0,
            "process_start_time_seconds": 1_764_316_800.5, "cache_hit_ratio": 0.75
        }}, {SOME_MINUTE: some_reading})) \
        .then(the_answer_was([MetricBucket(
            bucket_id=SOME_MINUTE, error_rate=0.25, p50_ms=40, p95_ms=120, p99_ms=300,
            request_volume=1000, memory_used_bytes=200_000_000,
            process_start_time_seconds=1_764_316_800.5, cache_hit_ratio=0.75,
            rule_reading=some_reading
        )]))


@pytest.mark.unit
def test_the_minutes_come_in_order() -> None:
    Scenario() \
        .when(lambda: [minute.bucket_id for minute in the_minutes_read(
            {SOME_MINUTE + A_MINUTE: NEEDED, SOME_MINUTE: NEEDED}, {})]) \
        .then(the_answer_was([SOME_MINUTE, SOME_MINUTE + A_MINUTE]))


@pytest.mark.unit
@pytest.mark.parametrize("figure", NEEDED)
def test_a_minute_without_a_figure_it_needs_is_not_reported(figure: str) -> None:
    Scenario() \
        .when(lambda: the_minutes_read({SOME_MINUTE: _all_but(figure)}, {})) \
        .then(the_answer_was([]))


@pytest.mark.unit
@pytest.mark.parametrize("figure", [
    "p50_ms", "p95_ms", "p99_ms", "request_volume", "memory_used_bytes", "memory_limit_bytes"
])
def test_a_figure_counted_in_whole_numbers_is_rounded(figure: str) -> None:
    just_under_120 = 119.99999999999999

    Scenario() \
        .when(lambda: [getattr(minute, figure) for minute in the_minutes_read(
            {SOME_MINUTE: {**NEEDED, figure: just_under_120}}, {})]) \
        .then(the_answer_was([120]))


@pytest.mark.unit
@pytest.mark.parametrize(("figure", "measure"), [
    ("error_rate", Measure.ERROR_RATE),
    ("p50_ms", Measure.LATENCY),
    ("p95_ms", Measure.LATENCY),
    ("p99_ms", Measure.LATENCY),
    ("request_volume", Measure.OTHER),
    (None, Measure.OTHER)
])
def test_a_figure_measures_the_errors_the_latency_or_something_else(figure: str | None,
                                                                    measure: Measure) -> None:
    Scenario() \
        .when(lambda: the_measure_of(figure)) \
        .then(the_answer_was(measure))


@pytest.mark.unit
@pytest.mark.parametrize(("never_there", "says"), [
    pytest.param(set(), Missing.NOTHING, id="none"),
    pytest.param(EVERY_SERVICE_HAS_HAD, Missing.THE_SERVICE, id="every-one"),
    pytest.param(WHAT_NOBODY_MAY_REPORT, Missing.WHAT_NOBODY_REPORTS, id="one-nobody-reports"),
    pytest.param({"p95_ms"}, Missing.A_FIGURE_OF_ITS_OWN, id="one-of-its-own"),
    pytest.param({"p95_ms", *WHAT_NOBODY_MAY_REPORT}, Missing.A_FIGURE_OF_ITS_OWN,
                 id="one-of-its-own-beside-one-nobody-reports"),
    pytest.param(EVERY_SERVICE_HAS_HAD - WHAT_NOBODY_MAY_REPORT, Missing.A_FIGURE_OF_ITS_OWN,
                 id="everything-but-what-nobody-may-report")
])
def test_what_is_missing_is_said_by_which_figures_were_never_there(never_there: set[str],
                                                                   says: Missing) -> None:
    Scenario() \
        .when(lambda: the_figures_never_there(
            {}, _had_all_but(never_there), until=THE_WINDOWS_END, today=THE_WINDOWS_END)) \
        .then(all_of(
            the_answer_was(NeverThere(frozenset(never_there), (THE_WINDOWS_END,))),
            _it_says(says)
        ))


@pytest.mark.unit
def test_only_what_the_window_lacks_and_every_service_has_had_is_asked_after() -> None:
    # A limit, a cache or a failure is what a service may never have had.
    # All in one question: a source that is slow is waited for once.
    asked_after: Kept[tuple[frozenset[str], datetime]] = Kept()

    Scenario() \
        .when(lambda: the_figures_never_there({SOME_MINUTE: _all_but("p95_ms")},
                                              _had_everything(asked_after),
                                              until=THE_WINDOWS_END, today=MONTHS_LATER)) \
        .then(_these_were_asked_after({"p95_ms", *WHAT_NOBODY_MAY_REPORT}, THE_WINDOWS_END,
                                      asked_after))


@pytest.mark.unit
def test_where_the_windows_day_has_none_of_them_they_are_looked_for_today() -> None:
    def had_all_but_one_today(figures: Collection[str], until: datetime) -> frozenset[str]:
        return frozenset(figures) - {"p95_ms"} if until == MONTHS_LATER else frozenset()

    Scenario() \
        .when(lambda: the_figures_never_there({}, had_all_but_one_today,
                                              until=THE_WINDOWS_END, today=MONTHS_LATER)) \
        .then(the_answer_was(
            NeverThere(frozenset({"p95_ms"}), (THE_WINDOWS_END, MONTHS_LATER))
        ))


@pytest.mark.unit
def test_where_the_windows_day_has_some_of_them_today_is_not_asked() -> None:
    def had_only_the_requests_that_day(figures: Collection[str],
                                       until: datetime) -> frozenset[str]:
        return frozenset(figures) if until == MONTHS_LATER else frozenset({"request_volume"})

    Scenario() \
        .when(lambda: the_figures_never_there({}, had_only_the_requests_that_day,
                                              until=THE_WINDOWS_END, today=MONTHS_LATER)) \
        .then(the_answer_was(NeverThere(
            frozenset(EVERY_SERVICE_HAS_HAD - {"request_volume"}), (THE_WINDOWS_END,)
        )))


def _had_all_but(never_there: set[str]) -> WereThere:
    return lambda figures, until: frozenset(figures) - never_there


def _had_everything(asked_after: Kept[tuple[frozenset[str], datetime]]) -> WereThere:
    def were_there(figures: Collection[str], until: datetime) -> frozenset[str]:
        asked_after.take((frozenset(figures), until))

        return frozenset(figures)

    return were_there


def _all_but(figure: str) -> dict[str, float]:
    return {name: value for name, value in NEEDED.items() if name != figure}


def _it_says(expected: Missing) -> Assertion[NeverThere]:
    def assertion(never_there: NeverThere) -> bool:
        if never_there.says is not expected:
            raise AssertionError(
                f"Expected {never_there} to say {expected}, but it says {never_there.says}."
            )

        return True

    return assertion


def _these_were_asked_after(figures: set[str],
                            until: datetime,
                            asked_after: Kept[tuple[frozenset[str], datetime]]
                            ) -> Assertion[object]:
    def assertion(_: object) -> bool:
        expected = [(frozenset(figures), until)]

        if asked_after.taken != expected:
            raise AssertionError(f"Expected one question, {expected}, got {asked_after.taken}.")

        return True

    return assertion
