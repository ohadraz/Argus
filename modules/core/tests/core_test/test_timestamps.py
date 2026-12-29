"""The one spelling of an instant, and the one way back from it.

Every timestamp Argus writes down goes through here, and every one it reads
back off a log line or a bucket id comes back through here. So the questions
worth asking are the two a caller can get wrong without noticing: what happens
to an instant that is not already in UTC, and what happens to precision finer
than the format keeps.

A contract carries a moment as `Moment`: an instant in the code, and today's text
wherever it is written down.

Both answers are "converted, never rejected", which is why they are tested
rather than assumed. A function that quietly wrote a host's local hour would
raise nothing and be wrong everywhere downstream, in a field nobody reads twice.

The expected text is derived from the same parts the instant is built from
rather than written out. A test that restated the answer as a literal would
agree with a formatter that had been changed to match it.

The clock every instant is read from, as a process meets it, is
`component/test_timestamps.py`'s.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from typing import Final

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    an_error_was_raised,
    attempting,
    the_answer_was,
)
from core.timestamps import (
    Moment,
    parse_iso,
    the_minute,
    the_second,
    to_iso,
    to_iso_minute,
    utc_now,
)
from pydantic import BaseModel, ValidationError
from pydantic.json_schema import JsonSchemaMode

# What a client is told a tool takes, and what it answers with.
EVERY_SCHEMA: Final[tuple[JsonSchemaMode, ...]] = ("validation", "serialization")


@pytest.mark.unit
def test_to_iso_writes_a_utc_instant_with_a_trailing_z() -> None:
    some_year = 2026
    some_month = 8
    some_day = 20
    some_hour = 11
    some_minute = 45

    Scenario() \
        .given(
            some_instant_on_the_minute := datetime(
                some_year, some_month, some_day, some_hour, some_minute, 0, tzinfo=UTC
            )
        ) \
        .when(
            lambda: to_iso(some_instant_on_the_minute)
        ) \
        .then(
            _it_was_written_as(
                f"{some_year}-{some_month:02d}-{some_day:02d}"
                f"T{some_hour:02d}:{some_minute:02d}:00Z"
            )
        )


@pytest.mark.unit
def test_to_iso_converts_an_offset_instant_to_utc() -> None:
    some_year = 2026
    some_month = 8
    some_day = 20
    some_local_hour = 14
    some_minute = 45
    some_offset_hours = 3

    Scenario() \
        .given(
            some_instant_on_the_minute := datetime(
                some_year,
                some_month,
                some_day,
                some_local_hour,
                some_minute,
                0,
                tzinfo=timezone(timedelta(hours=some_offset_hours))
            )
        ) \
        .when(
            lambda: to_iso(some_instant_on_the_minute)
        ) \
        .then(
            _it_was_written_as(
                f"{some_year}-{some_month:02d}-{some_day:02d}"
                f"T{some_local_hour - some_offset_hours:02d}:{some_minute:02d}:00Z"
            )
        )


@pytest.mark.unit
def test_to_iso_treats_a_naive_instant_as_utc() -> None:
    # The rule `parse_iso` reads by, so that an instant written and read back is
    # the one it was. Read in this process's zone instead, it would move with the
    # machine - and fail only on one that is not set to UTC, which CI is.
    some_year = 2026
    some_month = 8
    some_day = 20
    some_hour = 11
    some_minute = 45

    Scenario() \
        .given(
            some_naive_instant := datetime(some_year, some_month, some_day, some_hour, some_minute)
        ) \
        .when(
            lambda: to_iso(some_naive_instant)
        ) \
        .then(
            _it_was_written_as(
                f"{some_year}-{some_month:02d}-{some_day:02d}"
                f"T{some_hour:02d}:{some_minute:02d}:00Z"
            )
        )


@pytest.mark.unit
def test_to_iso_writes_whole_seconds() -> None:
    some_year = 2026
    some_month = 8
    some_day = 20
    some_hour = 11
    some_minute = 45
    some_second = 37

    Scenario() \
        .given(
            some_instant_with_sub_second_precision := datetime(
                some_year,
                some_month,
                some_day,
                some_hour,
                some_minute,
                some_second,
                123456,
                tzinfo=UTC
            )
        ) \
        .when(
            lambda: to_iso(some_instant_with_sub_second_precision)
        ) \
        .then(
            _it_was_written_as(
                f"{some_year}-{some_month:02d}-{some_day:02d}"
                f"T{some_hour:02d}:{some_minute:02d}:{some_second:02d}Z"
            )
        )


@pytest.mark.unit
def test_parse_iso_reads_what_to_iso_wrote() -> None:
    # The round trip, which is the only claim that binds the two halves: either
    # alone can be self-consistently wrong about the zone.
    Scenario() \
        .given(
            some_instant := datetime(2026, 8, 20, 11, 45, 37, tzinfo=UTC)
        ) \
        .when(
            lambda: parse_iso(to_iso(some_instant))
        ) \
        .then(
            _the_instant_read_was(some_instant)
        )


@pytest.mark.unit
def test_parse_iso_treats_a_naive_instant_as_utc() -> None:
    some_year = 2026
    some_month = 8
    some_day = 20
    some_hour = 11
    some_minute = 45

    Scenario() \
        .given(
            some_naive_text := (
                f"{some_year}-{some_month:02d}-{some_day:02d}"
                f"T{some_hour:02d}:{some_minute:02d}:00"
            )
        ) \
        .when(
            lambda: parse_iso(some_naive_text)
        ) \
        .then(
            _the_instant_read_was(
                datetime(some_year, some_month, some_day, some_hour, some_minute, 0, tzinfo=UTC)
            )
        )


@pytest.mark.unit
def test_parse_iso_reads_an_offset_instant_as_the_same_moment() -> None:
    some_year = 2026
    some_month = 8
    some_day = 20
    some_local_hour = 14
    some_minute = 45
    some_offset_hours = 3

    Scenario() \
        .given(
            some_offset_text := (
                f"{some_year}-{some_month:02d}-{some_day:02d}"
                f"T{some_local_hour:02d}:{some_minute:02d}:00+{some_offset_hours:02d}:00"
            )
        ) \
        .when(
            lambda: parse_iso(some_offset_text)
        ) \
        .then(
            _the_instant_read_was(
                datetime(
                    some_year,
                    some_month,
                    some_day,
                    some_local_hour - some_offset_hours,
                    some_minute,
                    0,
                    tzinfo=UTC
                )
            )
        )


@pytest.mark.unit
def test_parse_iso_rejects_text_that_is_not_a_timestamp() -> None:
    Scenario() \
        .given(
            some_log_line_without_a_timestamp := "ERROR"
        ) \
        .when(
            attempting(lambda: parse_iso(some_log_line_without_a_timestamp))
        ) \
        .then(
            an_error_was_raised(ValueError)
        )


@pytest.mark.unit
def test_to_iso_minute_truncates_an_instant_to_its_minute() -> None:
    some_year = 2026
    some_month = 8
    some_day = 20
    some_hour = 11
    some_minute = 45

    Scenario() \
        .given(
            some_instant_with_sub_second_precision := datetime(
                some_year, some_month, some_day, some_hour, some_minute, 37, 123456, tzinfo=UTC
            )
        ) \
        .when(
            lambda: to_iso_minute(some_instant_with_sub_second_precision)
        ) \
        .then(
            _it_was_written_as(
                f"{some_year}-{some_month:02d}-{some_day:02d}"
                f"T{some_hour:02d}:{some_minute:02d}:00Z"
            )
        )


@pytest.mark.unit
def test_to_iso_minute_normalizes_to_utc() -> None:
    some_year = 2026
    some_month = 8
    some_day = 20
    some_local_hour = 14
    some_minute = 45
    some_offset_hours = 3

    Scenario() \
        .given(
            some_instant_on_the_minute := datetime(
                some_year,
                some_month,
                some_day,
                some_local_hour,
                some_minute,
                0,
                tzinfo=timezone(timedelta(hours=some_offset_hours))
            )
        ) \
        .when(
            lambda: to_iso_minute(some_instant_on_the_minute)
        ) \
        .then(
            _it_was_written_as(
                f"{some_year}-{some_month:02d}-{some_day:02d}"
                f"T{some_local_hour - some_offset_hours:02d}:{some_minute:02d}:00Z"
            )
        )


@pytest.mark.unit
def test_to_iso_minute_is_the_same_for_any_instant_within_that_minute() -> None:
    # What makes a minute usable as an id: every instant inside it has to name
    # the same one, or a log line and the bucket it belongs to would disagree
    # about which minute they were in.
    Scenario() \
        .given(
            some_instant_on_the_minute := datetime(2026, 8, 20, 11, 45, 0, tzinfo=UTC)
        ) \
        .when(
            lambda: (
                to_iso_minute(some_instant_on_the_minute),
                to_iso_minute(some_instant_on_the_minute + timedelta(seconds=59))
            )
        ) \
        .then(
            _both_named_the_same_minute()
        )


# One moment, as a writer may spell it or hold it, and as Argus writes it.
SOME_MOMENT = datetime(2026, 8, 20, 11, 45, 37, tzinfo=UTC)
SOME_MOMENT_WRITTEN = "2026-08-20T11:45:37Z"
EVERY_WAY_IT_ARRIVES = pytest.mark.parametrize("arriving", [
    pytest.param(SOME_MOMENT_WRITTEN, id="as-argus-writes-it"),
    pytest.param("2026-08-20T11:45:37+00:00", id="with-its-offset"),
    pytest.param("2026-08-20T14:45:37+03:00", id="in-another-zone"),
    pytest.param("2026-08-20T11:45:37", id="in-no-zone"),
    pytest.param("2026-08-20T11:45:37.654321Z", id="with-a-fraction"),
    pytest.param(SOME_MOMENT, id="an-instant"),
    pytest.param(SOME_MOMENT.replace(microsecond=654321), id="an-instant-with-a-fraction"),
    pytest.param(SOME_MOMENT.replace(tzinfo=None), id="an-instant-in-no-zone")
])


class _SomeContract(BaseModel):
    """A contract that carries a moment."""

    happened_at: Moment


@pytest.mark.unit
@EVERY_WAY_IT_ARRIVES
def test_a_contracts_moment_is_one_instant_to_the_second_however_it_arrives(
    arriving: str | datetime
) -> None:
    # A fraction kept until it is written would leave the value unequal to itself
    # read back.
    Scenario() \
        .given(handed := {"happened_at": arriving}) \
        .when(lambda: _SomeContract.model_validate(handed).happened_at) \
        .then(the_answer_was(SOME_MOMENT))


@pytest.mark.unit
@EVERY_WAY_IT_ARRIVES
def test_a_contracts_moment_is_written_as_every_timestamp_is(arriving: str | datetime) -> None:
    # As JSON, and as the plain values a saved walk and a tool's answer are made of.
    Scenario() \
        .given(a_contract := _SomeContract.model_validate({"happened_at": arriving})) \
        .when(lambda: (a_contract.model_dump(), a_contract.model_dump(mode="json"),
                       a_contract.model_dump_json())) \
        .then(the_answer_was((
            {"happened_at": SOME_MOMENT_WRITTEN},
            {"happened_at": SOME_MOMENT_WRITTEN},
            f'{{"happened_at":"{SOME_MOMENT_WRITTEN}"}}'
        )))


@pytest.mark.unit
@pytest.mark.parametrize("no_moment", ["", "ERROR", None, 1787226337])
def test_a_contracts_moment_that_is_no_timestamp_is_refused(no_moment: object) -> None:
    # A number too, which pydantic would read as seconds since the epoch.
    Scenario() \
        .given(handed := {"happened_at": no_moment}) \
        .when(attempting(lambda: _SomeContract.model_validate(handed))) \
        .then(an_error_was_raised(ValidationError))


@pytest.mark.unit
def test_a_contracts_moment_is_text_in_its_schema_and_nothing_more() -> None:
    # As it was before it was an instant: a tool's schema is what a client is told.
    Scenario() \
        .when(lambda: [_SomeContract.model_json_schema(mode=mode)["properties"]["happened_at"]
                       for mode in EVERY_SCHEMA]) \
        .then(the_answer_was([{"title": "Happened At", "type": "string"} for _ in EVERY_SCHEMA]))


@pytest.mark.unit
@EVERY_WAY_IT_ARRIVES
def test_the_second_is_the_value_a_moment_is_written_as(arriving: str | datetime) -> None:
    Scenario() \
        .given(
            an_instant := parse_iso(arriving) if isinstance(arriving, str) else arriving
        ) \
        .when(lambda: the_second(an_instant)) \
        .then(the_answer_was(SOME_MOMENT))


@pytest.mark.unit
def test_the_minute_is_the_start_of_the_minute_an_instant_falls_in() -> None:
    a_moment_in_another_zone = datetime(2026, 8, 20, 14, 45, 37, 654321,
                                        tzinfo=timezone(timedelta(hours=3)))

    Scenario() \
        .given(a_moment_in_another_zone) \
        .when(lambda: the_minute(a_moment_in_another_zone)) \
        .then(the_answer_was(datetime(2026, 8, 20, 11, 45, tzinfo=UTC)))


@pytest.mark.unit
def test_utc_now_answers_an_instant_that_knows_it_is_in_utc() -> None:
    # One assertion for both halves: a naive instant has no offset to compare,
    # so an answer that is not aware fails here rather than reading as some
    # other zone. Everything that writes a timestamp down goes through `to_iso`,
    # which converts rather than rejects - so a clock that answered naively
    # would not raise, it would quietly write whatever the host's zone made of
    # the number.
    Scenario() \
        .given(
            no_offset_at_all := timedelta(0)
        ) \
        .when(
            lambda: utc_now().utcoffset()
        ) \
        .then(
            _the_offset_was(no_offset_at_all)
        )


def _it_was_written_as(expected: str) -> Assertion[str]:
    def assertion(written: str) -> bool:
        if written != expected:
            raise AssertionError(f"Expected [{expected}], got [{written}].")

        return True

    return assertion


def _the_instant_read_was(expected: datetime) -> Assertion[datetime]:
    """The instant itself, compared as a moment rather than as text.

    Two aware datetimes are equal when they name the same moment, whatever
    zone each carries - which is the property being claimed here, and the one
    a comparison of their spellings would miss.
    """
    def assertion(read: datetime) -> bool:
        if read != expected:
            raise AssertionError(f"Expected [{expected!r}], got [{read!r}].")

        return True

    return assertion


def _both_named_the_same_minute() -> Assertion[tuple[str, str]]:
    def assertion(named: tuple[str, str]) -> bool:
        on_the_minute, later_in_it = named
        if on_the_minute != later_in_it:
            raise AssertionError(
                f"Expected both instants to name one minute, got [{on_the_minute}] "
                f"and [{later_in_it}]."
            )

        return True

    return assertion


def _the_offset_was(expected: timedelta) -> Assertion[timedelta | None]:
    """That the clock answered something that knows its own zone.

    `None` is the failure this is written for - a naive instant - and it is
    called out separately, because "no offset at all" and "an offset of zero"
    are the two answers this test exists to keep apart.
    """
    def assertion(offset: timedelta | None) -> bool:
        if offset is None:
            raise AssertionError("Expected an instant aware of its zone, got a naive one.")

        if offset != expected:
            raise AssertionError(f"Expected an offset of [{expected}], got [{offset}].")

        return True

    return assertion
