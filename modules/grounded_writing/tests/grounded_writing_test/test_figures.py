"""What a figure is: how a word of prose is told from one, what one measures,
and how a reader is told an instant.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta, timezone

import pytest
from argus_testkit import Assertion, Scenario, the_answer_was
from grounded_writing.figures import (
    A_NUMBER_LOGGED,
    Figure,
    FigureKind,
    as_a_reader_says,
    is_a_figure,
    is_an_instant,
    kind_of,
    said_with_its_day,
    the_value_of,
)

SOME_NAME = "held"
SOME_INSTANT_GIVEN = "2026-09-02T12:00:00Z"
DONT_CARE_WRITTEN = "dont care"

# What a writer that says nothing of its names' kinds hands in, and one that
# measured nothing.
NO_KINDS: Mapping[str, FigureKind] = {}
NO_FIGURES: Mapping[str, Figure] = {}

# The day an incident began, a day after it, and a time on each.
SOME_DAY = date(2026, 9, 2)
THE_DAY_AFTER = date(2026, 9, 3)
SOME_HOUR = 0
SOME_MINUTE = 10
SOME_SECOND = 45


@pytest.mark.unit
@pytest.mark.parametrize("word", [
    "7", "33.8%", "$1,200,000", "1.5M", "21:45", "23h16", "5m", "2026-09-02T12:00:00Z",
    "120/min", "21:35–21:39", "2026-09-02T12:00Z/2026-09-02T12:10Z"
], ids=["a-count", "a-share", "money", "a-magnitude", "a-time", "a-clock-s-time", "a-span",
        "an-instant", "a-rate", "a-range", "an-interval"])
def test_a_number_with_whatever_marks_it_wears_is_a_figure(word: str) -> None:
    Scenario() \
        .when(
            lambda: is_a_figure(word)
        ) \
        .then(
            _it_was_one()
        )


@pytest.mark.unit
@pytest.mark.parametrize("word", ["T2", "AI-3", "26f1d7e2", "HTTP/2", "AI-3/AI-4", "minutes", "–"],
                         ids=["a-label", "an-item", "a-revision", "a-protocol", "two-items",
                              "a-word", "a-dash-alone"])
def test_a_word_that_is_a_name_is_no_figure_whatever_digits_are_in_it(word: str) -> None:
    # Refused as a figure, a revision was swapped for a label nobody outside
    # the prompt can read.
    Scenario() \
        .when(
            lambda: is_a_figure(word)
        ) \
        .then(
            _it_was_not_one()
        )


@pytest.mark.unit
@pytest.mark.parametrize("word", [SOME_INSTANT_GIVEN, "2026-09-02T12:00:00.250"],
                         ids=["in-utc", "with-no-zone"])
def test_a_day_and_a_time_as_a_wire_writes_them_are_an_instant(word: str) -> None:
    Scenario() \
        .when(
            lambda: is_an_instant(word)
        ) \
        .then(
            _it_was_one()
        )


@pytest.mark.unit
@pytest.mark.parametrize("word", [
    "12:00", "2026-09-02", f"{SOME_INSTANT_GIVEN}/{SOME_INSTANT_GIVEN}"
], ids=["a-time-alone", "a-day-alone", "two-of-them"])
def test_anything_less_or_more_than_one_instant_is_none(word: str) -> None:
    Scenario() \
        .when(
            lambda: is_an_instant(word)
        ) \
        .then(
            _it_was_not_one()
        )


@pytest.mark.unit
@pytest.mark.parametrize(("logged", "number"), [
    ("took 1,297 ms", "1,297"),
    ("total=1,297", "1,297"),
    ("charged $1,297.50 twice", "1,297.50"),
    ("(12,345,678 rows)", "12,345,678"),
    ("read 1,297, then stopped", "1,297"),
    ("36.50%", "36.50")
], ids=["after-a-space", "after-an-equals-sign", "after-a-currency", "in-brackets",
        "before-a-comma", "with-no-comma"])
def test_a_number_logged_with_its_thousands_set_apart_is_one_number(logged: str,
                                                                    number: str) -> None:
    Scenario() \
        .when(
            lambda: A_NUMBER_LOGGED.findall(logged)
        ) \
        .then(
            the_answer_was([number])
        )


@pytest.mark.unit
@pytest.mark.parametrize(("logged", "numbers"), [
    ("[1,200]", ["1", "200"]),
    ("a,1,200,b", ["1", "200"]),
    ("shards 1,2,3", ["1", "2", "3"]),
    ("took 1,2975 ms", ["1", "2975"]),
    ("09:00:00,123", ["09", "00", "00", "123"])
], ids=["a-list", "a-row-of-values", "single-digits", "four-digits-after-the-comma",
        "a-second-and-its-milliseconds"])
def test_a_comma_that_sets_no_thousands_apart_stands_between_two_numbers(
        logged: str, numbers: list[str]) -> None:
    Scenario() \
        .when(
            lambda: A_NUMBER_LOGGED.findall(logged)
        ) \
        .then(
            the_answer_was(numbers)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("logged", "worth"), [
    ("912", 912.0), ("36.50", 36.5), ("1,297", 1297.0), ("12,345,678.5", 12345678.5)
], ids=["a-count", "a-decimal", "thousands", "millions"])
def test_a_logged_number_is_worth_what_it_says_however_it_is_written(logged: str,
                                                                     worth: float) -> None:
    Scenario() \
        .when(
            lambda: the_value_of(logged)
        ) \
        .then(
            the_answer_was(worth)
        )


@pytest.mark.unit
@pytest.mark.parametrize("figures", [
    NO_FIGURES,
    {SOME_NAME: Figure(given=SOME_INSTANT_GIVEN, written=DONT_CARE_WRITTEN,
                       kind=FigureKind.LEVEL)}
], ids=["of-a-figure-nobody-measured", "of-one-that-says-another"])
def test_a_figure_measures_what_its_writer_says_its_name_does_before_all_else(
        figures: Mapping[str, Figure]) -> None:
    # Whether or not this run measured it: the fault about a working says what
    # its two names could be worked with either way.
    Scenario() \
        .when(
            lambda: kind_of(SOME_NAME, figures, {SOME_NAME: FigureKind.SPAN})
        ) \
        .then(
            the_answer_was(FigureKind.SPAN)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("figure", "kind"), [
    (Figure(given="28.4", written=DONT_CARE_WRITTEN, kind=FigureKind.LEVEL), FigureKind.LEVEL),
    (Figure(given=SOME_INSTANT_GIVEN, written=DONT_CARE_WRITTEN), FigureKind.INSTANT),
    (Figure(given="240", written=DONT_CARE_WRITTEN), None)
], ids=["what-its-row-says", "an-instant-shown-as-one", "nothing-anybody-said"])
def test_a_figure_whose_name_says_nothing_measures_what_it_was_shown_as(
        figure: Figure, kind: FigureKind | None) -> None:
    Scenario() \
        .when(
            lambda: kind_of(SOME_NAME, {SOME_NAME: figure}, NO_KINDS)
        ) \
        .then(
            the_answer_was(kind)
        )


@pytest.mark.unit
def test_a_name_nobody_gave_and_nobody_says_the_kind_of_has_none() -> None:
    no_kind: FigureKind | None = None

    Scenario() \
        .when(
            lambda: kind_of(SOME_NAME, NO_FIGURES, NO_KINDS)
        ) \
        .then(
            the_answer_was(no_kind)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("second", "day", "said"), [
    (0, SOME_DAY, "00:10 UTC"),
    (SOME_SECOND, SOME_DAY, "00:10:45 UTC"),
    (0, THE_DAY_AFTER, "Sep 02, 00:10 UTC"),
    (0, None, "Sep 02, 2026, 00:10 UTC")
], ids=["on-the-day", "with-a-second", "on-another-day", "against-no-day"])
def test_an_instant_is_said_with_as_much_of_its_date_as_its_reader_was_not_told(
        second: int, day: date | None, said: str) -> None:
    # The page dates an incident once, in its head: a time on that day says no
    # more, one off it says its day and never its year, and with no day told
    # there is nothing to leave unsaid.
    Scenario() \
        .given(
            an_instant := _at(SOME_DAY, second)
        ) \
        .when(
            lambda: as_a_reader_says(an_instant, day)
        ) \
        .then(
            the_answer_was(said)
        )


@pytest.mark.unit
def test_an_instant_given_in_another_zone_is_said_against_its_day_in_utc() -> None:
    # Ten past midnight in UTC, and still the evening before where it was given.
    the_same_instant_west_of_it = _at(THE_DAY_AFTER).astimezone(timezone(timedelta(hours=-4)))

    Scenario() \
        .when(
            lambda: as_a_reader_says(the_same_instant_west_of_it, THE_DAY_AFTER)
        ) \
        .then(
            the_answer_was("00:10 UTC")
        )


@pytest.mark.unit
def test_an_instant_said_with_its_day_says_the_one_it_is_on_in_utc() -> None:
    the_same_instant_west_of_it = _at(THE_DAY_AFTER).astimezone(timezone(timedelta(hours=-4)))

    Scenario() \
        .when(
            lambda: said_with_its_day(the_same_instant_west_of_it)
        ) \
        .then(
            the_answer_was("Sep 03, 00:10 UTC")
        )


def _at(day: date, second: int = 0) -> datetime:
    """The time each case says, on `day`."""
    return datetime(day.year, day.month, day.day, SOME_HOUR, SOME_MINUTE, second, tzinfo=UTC)


def _it_was_one() -> Assertion[bool]:
    return _taken_for_one(expected=True)


def _it_was_not_one() -> Assertion[bool]:
    return _taken_for_one(expected=False)


def _taken_for_one(*, expected: bool) -> Assertion[bool]:
    def assertion(taken: object) -> bool:
        if taken is not expected:
            raise AssertionError(f"Expected the word {'' if expected else 'not '}taken for one, "
                                 f"and the answer was [{taken}].")

        return True

    return assertion
