"""A level said in its unit, where the rule's panel or its metric's name says one
- the one way the postmortem's prose and its impact cards both say it, a share of
one as the percentage a reader reads. How the number itself is said is
`wording_test`'s.
"""

from __future__ import annotations

import pytest
from argus_testkit import Scenario, the_answer_was
from evidence_contract import Unit
from narration import level_given_in, level_said_in, said_as_a_confidence, said_as_a_share
from wording import said_as_a_level


@pytest.mark.unit
@pytest.mark.parametrize(("level", "unit", "said"), [
    (600.0, Unit.MILLISECONDS, "600 ms"),
    (0.6, Unit.SECONDS, "0.6 s"),
    (0.899, Unit.SHARE_OF_ONE, "89.9%"),
    (0.4456789, Unit.SHARE_OF_ONE, "44.6%"),
    (12.5, Unit.PERCENT, "12.5%"),
    (2048.0, Unit.BYTES, "2048 bytes"),
    (600.0, None, "600")
], ids=["milliseconds", "seconds", "a-share-of-one", "a-share-to-three-figures",
        "already-a-percentage", "bytes", "no-unit"])
def test_a_level_is_said_in_its_unit(level: float, unit: Unit | None, said: str) -> None:
    # A bare number beside an alert that says "80%" is two scales on one page.
    # A share of one is said as the percentage, scaled exactly before it is cut
    # to three figures; a unit nothing named is no unit, rather than a guess.
    Scenario() \
        .when(
            lambda: level_said_in(level, unit)
        ) \
        .then(
            the_answer_was(said)
        )


@pytest.mark.unit
@pytest.mark.parametrize("unit", list(Unit), ids=[unit.value for unit in Unit])
def test_every_unit_is_said_in_its_own_way(unit: Unit) -> None:
    # A unit added to the vocabulary with no way to be written would raise the
    # first time a postmortem tried to say a level in it - and a unit missing
    # from the table here fails this case first, asking how it is said.
    some_level = 0.6
    the_figures = said_as_a_level(some_level)
    the_percentage = said_as_a_level(some_level * 100)
    how_it_is_said = {
        Unit.SHARE_OF_ONE: f"{the_percentage}%",
        Unit.PERCENT: f"{the_figures}%",
        Unit.MILLISECONDS: f"{the_figures} ms",
        Unit.SECONDS: f"{the_figures} s",
        Unit.BYTES: f"{the_figures} bytes"
    }

    Scenario() \
        .when(
            lambda: level_said_in(some_level, unit)
        ) \
        .then(
            the_answer_was(how_it_is_said[unit])
        )


@pytest.mark.unit
@pytest.mark.parametrize(("rate", "said"), [
    (0.0102, "1.0%"),
    (0.284, "28.4%"),
    (0.0, "0.0%")
], ids=["a-baseline", "while-broken", "nothing"])
def test_a_share_of_requests_is_said_as_a_percentage_to_one_place(rate: float, said: str) -> None:
    # The error rate before the onset read 1.0% in the summary and 1.02% in the
    # card and the cause beside it, where the rule's series was the error rate
    # itself: one figure written two ways. A share is said one way, here.
    Scenario() \
        .when(
            lambda: said_as_a_share(rate)
        ) \
        .then(
            the_answer_was(said)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("confidence", "said"), [
    (0.88, "0.88"),
    (0.876, "0.88"),
    (0.9, "0.90")
], ids=["two-places", "cut-to-two", "padded-to-two"])
def test_a_confidence_is_said_to_two_places(confidence: float, said: str) -> None:
    # The dashboard's walk said 88%, its timeline the bare float, and the
    # postmortem's table 0.88: one ranking written three ways. Said one way,
    # here.
    Scenario() \
        .when(
            lambda: said_as_a_confidence(confidence)
        ) \
        .then(
            the_answer_was(said)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("level", "unit", "said"), [
    (float("inf"), Unit.MILLISECONDS, "+Inf ms"),
    (float("nan"), Unit.SHARE_OF_ONE, "NaN%")
], ids=["in-its-unit", "as-a-share-of-one"])
def test_a_level_that_is_no_number_is_said_in_its_unit(level: float, unit: Unit,
                                                       said: str) -> None:
    Scenario() \
        .when(
            lambda: level_said_in(level, unit)
        ) \
        .then(
            the_answer_was(said)
        )


@pytest.mark.unit
def test_a_level_that_is_no_number_is_given_to_the_model_as_prometheus_writes_it() -> None:
    # Not `Infinity`, a spelling the model has seen nowhere in what it reads.
    Scenario() \
        .when(
            lambda: level_given_in(float("inf"), Unit.MILLISECONDS)
        ) \
        .then(
            the_answer_was("+Inf ms")
        )


@pytest.mark.unit
def test_a_share_that_is_no_number_is_said_as_prometheus_writes_it() -> None:
    # Not `nan%`, and as a level that is a share of one says it: one share
    # written two ways is two to a reader.
    Scenario() \
        .when(
            lambda: said_as_a_share(float("nan"))
        ) \
        .then(
            the_answer_was("NaN%")
        )


@pytest.mark.unit
@pytest.mark.parametrize(("level", "unit", "given"), [
    (0.4456789, Unit.SHARE_OF_ONE, "44.56789%"),
    (600.0, Unit.MILLISECONDS, "600 ms"),
    (0.1 + 0.2, Unit.SECONDS, "0.30000000000000004 s"),
    (12.5, Unit.PERCENT, "12.5%"),
    (2048.0, Unit.BYTES, "2048 bytes"),
    (600.0, None, "600")
], ids=["a-share-of-one", "milliseconds", "as-measured", "already-a-percentage", "bytes",
        "no-unit"])
def test_a_level_is_given_to_the_model_exactly_in_its_unit(level: float,
                                                           unit: Unit | None,
                                                           given: str) -> None:
    # What the model is handed is reformatted, never rounded: a share of one
    # moves its point two places and loses no digit of what was measured.
    Scenario() \
        .when(
            lambda: level_given_in(level, unit)
        ) \
        .then(
            the_answer_was(given)
        )
