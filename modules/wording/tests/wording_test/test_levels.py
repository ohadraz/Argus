"""A level said as a person says it: to three figures, and never fewer than
its whole part has - or exactly, where a figure must not be cut.

One rule in one place, because the postmortem's prose and its impact cards
each write the series a paging rule watches, and a level written two ways is
two figures to a reader comparing them.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from argus_testkit import Scenario, the_answer_was
from wording import said_as_a_level, said_exactly


@pytest.mark.unit
@pytest.mark.parametrize(("level", "said"), [
    (0.594083, "0.594"),
    (0.000123456, "0.000123"),
    (0.92, "0.92"),
    (1234.5, "1235"),
    (0.5943428571, "0.594"),
    (0.0, "0")
], ids=["a-ratio", "a-small-one", "already-short", "a-whole-number-and-a-half",
        "a-mean-of-several-minutes", "nothing"])
def test_a_level_is_said_to_three_figures_and_never_fewer_than_its_whole_part(
        level: float, said: str) -> None:
    # Six places of a ratio read as a precision nobody measured it to: three
    # figures are what a reader compares two levels by - and never fewer than
    # a whole number has, since "1230" reads as an exact count.
    Scenario() \
        .when(
            lambda: said_as_a_level(level)
        ) \
        .then(
            the_answer_was(said)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("level", "said"), [
    (float("inf"), "+Inf"),
    (float("-inf"), "-Inf"),
    (float("nan"), "NaN")
], ids=["infinity", "below-infinity", "not-a-number"])
def test_a_level_that_is_no_number_is_said_as_prometheus_writes_it(level: float,
                                                                   said: str) -> None:
    # Prometheus answers a ratio over nothing with NaN and one over nothing
    # but its numerator with +Inf, and a metrics page with such a minute on it
    # raised where it should have shown one. There are no figures to cut.
    Scenario() \
        .when(
            lambda: said_as_a_level(level)
        ) \
        .then(
            the_answer_was(said)
        )


@pytest.mark.unit
def test_a_level_already_exact_is_cut_as_a_measured_one_is() -> None:
    # A share scaled to a percentage before it is cut arrives as the decimal it was
    # scaled in, and is cut from that rather than from a float made of it.
    some_scaled_share = Decimal("44.56789")

    Scenario() \
        .when(lambda: said_as_a_level(some_scaled_share)) \
        .then(the_answer_was("44.6"))


@pytest.mark.unit
@pytest.mark.parametrize(("exact", "said"), [
    (Decimal("0.4456789"), "0.4456789"),
    (Decimal("12.500"), "12.5"),
    (Decimal("1E+3"), "1000"),
    (Decimal("Infinity"), "+Inf"),
    (Decimal("-Infinity"), "-Inf"),
    (Decimal("NaN"), "NaN")
], ids=["every-digit", "no-trailing-zeros", "never-an-exponent", "infinity", "below-infinity",
        "not-a-number"])
def test_a_number_said_exactly_keeps_every_digit_it_has(exact: Decimal, said: str) -> None:
    Scenario() \
        .when(lambda: said_exactly(exact)) \
        .then(the_answer_was(said))
