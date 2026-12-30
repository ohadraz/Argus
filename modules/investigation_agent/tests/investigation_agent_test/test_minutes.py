"""The per-minute metrics as a model is shown them, wherever it is.

Every minute is there and each reading is named once. That the opening and the tool
both show them this way is those modules' own suites'.
"""

from __future__ import annotations

import pytest
from argus_testkit import Assertion, Scenario, all_of, the_answer_was
from core import to_iso
from evidence_contract import MetricBucket, RuleReading, WorseWhen
from investigation_agent.minutes import (
    WHAT_AN_EMPTY_CELL_IS,
    the_minutes_as_rows,
    what_an_empty_cell_is,
    what_no_minute_means,
    what_the_rules_reading_is,
)

from investigation_agent_test.framework.builders.incident import CALM_ERROR_RATE, a_window_of

SOME_RULE = "kuki-rule"
SOME_SHARE = 0.4
# The columns the cases below read, by the names the model reads them under.
THE_MINUTE = "bucket_id"
THE_HIT_RATIO = "cache_hit_ratio"
THE_RULES_READING = "rule_reading"


@pytest.mark.unit
def test_every_minute_is_a_row_under_one_header() -> None:
    a_window = a_window_of([CALM_ERROR_RATE, 0.09, 0.18])

    Scenario() \
        .given(a_window) \
        .when(lambda: the_minutes_as_rows(a_window)) \
        .then(all_of(
            _the_column_reads(THE_MINUTE, [to_iso(bucket.bucket_id) for bucket in a_window]),
            _each_reading_is_named_once()
        ))


@pytest.mark.unit
def test_a_minute_is_the_row_a_model_has_always_been_shown() -> None:
    # Letter for letter, the minute above all: it is what the model writes back when it
    # asks for that minute's logs, and a moment written any other way is another request.
    a_minute = MetricBucket.model_validate({
        "bucket_id": "2026-12-14T20:24:00Z", "error_rate": 0.18, "p50_ms": 40, "p95_ms": 120,
        "p99_ms": 300, "request_volume": 900, "memory_used_bytes": 1000,
        "process_start_time_seconds": 1.5, "cpu_used_cores": 0.25
    })

    Scenario() \
        .given(a_minute) \
        .when(lambda: the_minutes_as_rows([a_minute])) \
        .then(the_answer_was(
            "bucket_id,error_rate,p50_ms,p95_ms,p99_ms,request_volume,memory_used_bytes,"
            "memory_limit_bytes,process_start_time_seconds,cpu_used_cores,cpu_limit_cores,"
            "cache_hit_ratio\n"
            "2026-12-14T20:24:00Z,0.18,40,120,300,900,1000,,1.5,0.25,,"
        ))


@pytest.mark.unit
def test_a_reading_there_is_none_of_is_an_empty_cell_and_a_zero_is_a_zero() -> None:
    # A service consulting no cache has no hit ratio, and a cache answering
    # nothing has one of zero: written alike, the second is diagnosed as the first.
    a_window = a_window_of([CALM_ERROR_RATE, CALM_ERROR_RATE], cache_hit_ratios=[None, 0.0])

    Scenario() \
        .given(a_window) \
        .when(lambda: the_minutes_as_rows(a_window)) \
        .then(_the_column_reads(THE_HIT_RATIO, ["", "0.0"]))


@pytest.mark.unit
def test_a_window_whose_cpu_was_read_throughout_is_told_of_empty_cells_as_it_always_was() -> None:
    a_window = a_window_of([CALM_ERROR_RATE, CALM_ERROR_RATE])

    Scenario() \
        .given(a_window) \
        .when(lambda: what_an_empty_cell_is(a_window)) \
        .then(the_answer_was(WHAT_AN_EMPTY_CELL_IS))


@pytest.mark.unit
def test_an_empty_cell_for_the_cpu_is_told_as_a_use_nobody_reported() -> None:
    # Told that the service does not have it, a model reads a service with no CPU in
    # use, which is an idle one, and rules out the load it may be drowning in.
    a_minute, a_minute_without_it = a_window_of([CALM_ERROR_RATE, CALM_ERROR_RATE])
    a_window = [a_minute, a_minute_without_it.model_copy(update={"cpu_used_cores": None})]

    Scenario() \
        .given(a_window) \
        .when(lambda: what_an_empty_cell_is(a_window)) \
        .then(all_of(
            _it_was_said(WHAT_AN_EMPTY_CELL_IS),
            _it_was_said("cpu_used_cores"),
            _it_was_said("a use nobody reported"),
            # Reported by what reports the use, so where that is missing so may they be.
            _it_was_said("memory_limit_bytes or cpu_limit_cores may be a limit nobody reported")
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("figure", "says"), [
    ("cpu_used_cores", "says neither that the service was busy nor that it was idle"),
    ("memory_used_bytes", "no sign that the memory held still"),
    ("process_start_time_seconds", "a restart in that minute would not show")
])
def test_an_empty_cell_is_told_as_unknown_only_where_a_minute_has_one(figure: str,
                                                                     says: str) -> None:
    a_minute, a_minute_without_it = a_window_of([CALM_ERROR_RATE, CALM_ERROR_RATE])
    a_window = [a_minute, a_minute_without_it.model_copy(update={figure: None})]
    the_others = {"cpu_used_cores column", "under memory_used_bytes",
                  "under process_start_time_seconds"}

    Scenario() \
        .given(a_window) \
        .when(lambda: what_an_empty_cell_is(a_window)) \
        .then(all_of(
            _it_was_said(WHAT_AN_EMPTY_CELL_IS),
            _it_was_said(says),
            *(_it_was_not_said(other) for other in the_others if figure not in other)
        ))


@pytest.mark.unit
def test_a_minute_that_lacks_its_cpu_alone_is_told_of_word_for_word_as_it_always_was() -> None:
    a_window = [bucket.model_copy(update={"cpu_used_cores": None})
                for bucket in a_window_of([CALM_ERROR_RATE])]

    Scenario() \
        .given(a_window) \
        .when(lambda: what_an_empty_cell_is(a_window)) \
        .then(the_answer_was(
            "An empty cell is a reading this service does not have at all, which is not the "
            "same as a reading of zero. The cpu_used_cores column is the exception: every "
            "service uses CPU, so an empty cell there is a use nobody reported, and says "
            "neither that the service was busy nor that it was idle. The limits are not the "
            "service's own to report either, so an empty cell under memory_limit_bytes or "
            "cpu_limit_cores may be a limit nobody reported rather than one the service does "
            "not have."
        ))


@pytest.mark.unit
def test_the_rules_reading_is_its_value_and_a_minute_without_one_is_empty() -> None:
    a_window = a_window_of(
        [CALM_ERROR_RATE, CALM_ERROR_RATE],
        rule_readings=[RuleReading(value=SOME_SHARE, worse_when="below"), None]
    )

    Scenario() \
        .given(a_window) \
        .when(lambda: the_minutes_as_rows(a_window)) \
        .then(_the_column_reads(THE_RULES_READING, [str(SOME_SHARE), ""]))


@pytest.mark.unit
def test_minutes_read_for_no_rule_have_no_column_for_one() -> None:
    # Not a measurement the service lacks: there was no rule to read.
    a_window = a_window_of([CALM_ERROR_RATE, CALM_ERROR_RATE])

    Scenario() \
        .given(a_window) \
        .when(lambda: the_minutes_as_rows(a_window)) \
        .then(_the_rows_have_no_column(THE_RULES_READING))


@pytest.mark.unit
@pytest.mark.parametrize("worse_when", ["below", "above"])
def test_the_rules_reading_is_said_with_its_rule_and_which_way_it_is_worse(
        worse_when: WorseWhen) -> None:
    a_window = a_window_of([CALM_ERROR_RATE],
                           rule_readings=[RuleReading(value=SOME_SHARE, worse_when=worse_when)])

    Scenario() \
        .given(a_window) \
        .when(lambda: what_the_rules_reading_is(SOME_RULE, a_window)) \
        .then(_it_says(f"the rule that fired ({SOME_RULE})", f"worse when {worse_when}"))


@pytest.mark.unit
@pytest.mark.parametrize("a_window", [[], a_window_of([CALM_ERROR_RATE])],
                         ids=["no-minutes", "minutes-without-one"])
def test_nothing_is_said_of_a_rules_reading_no_minute_carries(
        a_window: list[MetricBucket]) -> None:
    Scenario() \
        .given(a_window) \
        .when(lambda: what_the_rules_reading_is(SOME_RULE, a_window)) \
        .then(the_answer_was(None))


@pytest.mark.unit
@pytest.mark.parametrize(("metrics_answered", "why"), [
    pytest.param(True, "were read and came back with no minute in them", id="answered-with-none"),
    pytest.param(False, "could not be read", id="never-answered")
])
def test_no_minute_is_said_to_say_nothing_of_the_service_whichever_the_reason(
        *, metrics_answered: bool, why: str) -> None:
    # Two absences different people put right, and neither is a service that is well.
    Scenario() \
        .when(lambda: what_no_minute_means([], metrics_answered=metrics_answered)) \
        .then(_it_says(why, "nothing here says how the service is doing"))


@pytest.mark.unit
def test_nothing_is_said_of_no_minute_where_there_is_one() -> None:
    a_window = a_window_of([CALM_ERROR_RATE])

    Scenario() \
        .given(a_window) \
        .when(lambda: what_no_minute_means(a_window, metrics_answered=True)) \
        .then(the_answer_was(None))


def _the_column_reads(column: str, expected: list[str]) -> Assertion[str]:
    """What one column holds, a cell for each minute in the order shown."""
    def assertion(shown: str) -> bool:
        header, *rows = [line.split(",") for line in shown.splitlines()]

        if column not in header:
            raise AssertionError(f"Expected a column [{column}], and the header was {header}.")

        cells = [row[header.index(column)] for row in rows]

        if cells != expected:
            raise AssertionError(f"Expected [{column}] to read {expected}, got {cells}.")

        return True

    return assertion


def _each_reading_is_named_once() -> Assertion[str]:
    def assertion(shown: str) -> bool:
        repeated = [field for field in shown.splitlines()[0].split(",")
                    if shown.count(field) != 1]

        if repeated:
            raise AssertionError(f"Expected each reading named once, and {repeated} were "
                                 f"named again in [{shown}].")

        return True

    return assertion


def _the_rows_have_no_column(column: str) -> Assertion[str]:
    def assertion(shown: str) -> bool:
        header = shown.splitlines()[0].split(",")

        if column in header:
            raise AssertionError(f"Expected no column [{column}], and the header was {header}.")

        return True

    return assertion


def _it_says(*expected: str) -> Assertion[str | None]:
    def assertion(said: str | None) -> bool:
        missing = [words for words in expected if words not in (said or "")]

        if missing:
            raise AssertionError(f"Expected it to say {missing}, got [{said}].")

        return True

    return assertion


def _it_was_said(expected: str) -> Assertion[str]:
    def assertion(said: str) -> bool:
        if expected not in said:
            raise AssertionError(f"Expected [{expected}] to be said, got [{said}].")

        return True

    return assertion


def _it_was_not_said(unwanted: str) -> Assertion[str]:
    def assertion(said: str) -> bool:
        if unwanted in said:
            raise AssertionError(f"Expected nothing said of [{unwanted}], got [{said}].")

        return True

    return assertion
