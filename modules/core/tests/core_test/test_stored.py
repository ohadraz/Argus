"""What a stored row is brought up to before it is read, and what a row that
cannot be read is said to be.

Every row holding a model's dump says which shape it was written in. A reader
brings an older one up to the shape its models have now, one step at a time,
before it validates anything - and a row written in a shape the reader does not
know was written by a newer Argus, and is said to be newer rather than guessed
at, because a reader that waits for the release that knows it loses nothing,
and one that passes over it loses the row.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    the_answer_was,
    the_error_mentioned,
)
from core.stored import (
    FIRST_SHAPE,
    LOGS_RETRIEVED,
    POSTMORTEM,
    RETRIEVAL_REQUESTED,
    ROLLOUT_READ,
    SHIPPED,
    NewerShape,
    Shapes,
    Stored,
    Unreadable,
    the_word,
    up_to_date,
)

SOME_KIND = "some-kind"
ANOTHER_KIND = "another-kind"
SOME_ROW: Stored = {"said": "something"}
# A row holding no fields by name - nothing a shipped step can write a field to.
SOME_ROW_THAT_IS_NO_MAPPING: Stored = ["said", "something"]
# The kinds a field was added to, each by the name the kernel ships its steps
# under. A log read narrowed to the lines containing a text added one to three:
# the request for the logs, the read that answered it, and the postmortem, whose
# gap in the logs says what the reads were narrowed to. A change the platform has
# yet to look at added one to the rollout read. That the events spell their own
# `kind` the same way is `incident_events`'s to hold.
THE_KINDS_A_FIELD_WAS_ADDED_TO = [
    pytest.param(RETRIEVAL_REQUESTED, id="the-request"),
    pytest.param(LOGS_RETRIEVED, id="the-read"),
    pytest.param(POSTMORTEM, id="the-postmortem"),
    pytest.param(ROLLOUT_READ, id="the-rollout")
]


@pytest.mark.unit
def test_a_kind_with_no_upcasters_is_at_its_first_shape() -> None:
    Scenario() \
        .given(shapes := Shapes()) \
        .when(lambda: shapes.current(SOME_KIND)) \
        .then(the_answer_was(FIRST_SHAPE))


@pytest.mark.unit
def test_a_kind_is_one_shape_on_for_each_upcaster_it_has() -> None:
    # Each upcaster takes a row one shape on, from the first, so the shape a
    # kind is at now cannot disagree with the steps that reach it.
    some_steps = [_marking("first"), _marking("second")]

    Scenario() \
        .given(shapes := Shapes(upcasters={SOME_KIND: some_steps})) \
        .when(lambda: shapes.current(SOME_KIND)) \
        .then(the_answer_was(FIRST_SHAPE + len(some_steps)))


@pytest.mark.unit
def test_a_row_at_the_current_shape_is_read_as_it_was_written() -> None:
    after_its_one_step = FIRST_SHAPE + 1

    Scenario() \
        .given(shapes := Shapes(upcasters={SOME_KIND: [_marking("first")]})) \
        .when(lambda: up_to_date(SOME_KIND, after_its_one_step, SOME_ROW, shapes)) \
        .then(the_answer_was(SOME_ROW))


@pytest.mark.unit
def test_a_row_at_an_older_shape_is_brought_up_through_every_step_in_order() -> None:
    Scenario() \
        .given(shapes := Shapes(upcasters={SOME_KIND: [_marking("first"), _marking("second")]})) \
        .when(lambda: up_to_date(SOME_KIND, FIRST_SHAPE, SOME_ROW, shapes)) \
        .then(_it_was_brought_up_through(["first", "second"]))


@pytest.mark.unit
def test_a_row_part_of_the_way_up_is_brought_up_only_through_the_steps_after_it() -> None:
    after_the_first_step = FIRST_SHAPE + 1

    Scenario() \
        .given(shapes := Shapes(upcasters={SOME_KIND: [_marking("first"), _marking("second")]})) \
        .when(lambda: up_to_date(SOME_KIND, after_the_first_step, SOME_ROW, shapes)) \
        .then(_it_was_brought_up_through(["second"]))


@pytest.mark.unit
def test_one_kind_s_upcasters_are_not_run_on_another_kind() -> None:
    Scenario() \
        .given(shapes := Shapes(upcasters={SOME_KIND: [_marking("first")]})) \
        .when(lambda: up_to_date(ANOTHER_KIND, FIRST_SHAPE, SOME_ROW, shapes)) \
        .then(the_answer_was(SOME_ROW))


@pytest.mark.unit
def test_a_row_at_a_shape_the_reader_does_not_know_is_newer() -> None:
    # Written by a newer Argus. Not guessed at: a reader that reads it as the
    # shape it knows reads whatever the newer one moved into the wrong field.
    Scenario() \
        .given(shapes := Shapes(upcasters={SOME_KIND: [_marking("first")]})) \
        .when(attempting(lambda: up_to_date(SOME_KIND, shapes.current(SOME_KIND) + 1,
                                            SOME_ROW, shapes))) \
        .then(an_error_was_raised(NewerShape))


@pytest.mark.unit
@pytest.mark.parametrize("shape", [FIRST_SHAPE - 1, FIRST_SHAPE - 2])
def test_a_shape_below_the_first_is_no_shape(shape: int) -> None:
    Scenario() \
        .when(attempting(lambda: up_to_date(SOME_KIND, shape, SOME_ROW, Shapes()))) \
        .then(an_error_was_raised(ValueError))


@pytest.mark.unit
def test_the_shapes_a_reader_is_given_by_default_are_the_shipped_ones() -> None:
    # A kind no shipped step names is at its first shape, and read as written.
    Scenario() \
        .when(lambda: up_to_date(SOME_KIND, FIRST_SHAPE, SOME_ROW)) \
        .then(the_answer_was(SOME_ROW))


@pytest.mark.unit
@pytest.mark.parametrize("kind", THE_KINDS_A_FIELD_WAS_ADDED_TO)
def test_a_kind_a_field_was_added_to_is_written_past_its_first_shape(kind: str) -> None:
    # A field added to a stored kind takes a step, defaulted or not: a row
    # written with it, read by a release that does not know it, is waited for
    # rather than read as though the field were not there. Past its first,
    # not one on from it: a field added later takes a step of its own.
    Scenario() \
        .given(kind) \
        .when(lambda: SHIPPED.current(kind)) \
        .then(_past_its_first_shape(kind))


@pytest.mark.unit
@pytest.mark.parametrize("kind", THE_KINDS_A_FIELD_WAS_ADDED_TO)
def test_a_row_that_is_no_mapping_is_passed_through_a_shipped_step_as_it_stands(kind: str) -> None:
    # Not refused by the step: a step that raised over it would say so in its
    # own words, where the model the row is read as refuses it in the
    # validator's, as it refuses any row it cannot read.
    Scenario() \
        .given(kind) \
        .when(lambda: up_to_date(kind, FIRST_SHAPE, SOME_ROW_THAT_IS_NO_MAPPING)) \
        .then(the_answer_was(SOME_ROW_THAT_IS_NO_MAPPING))


@pytest.mark.unit
def test_a_row_newer_than_its_reader_is_unreadable_as_newer() -> None:
    some_newer = NewerShape("shape 3 of [some-kind], and this reader knows up to 2")

    Scenario() \
        .when(lambda: Unreadable.of(some_newer)) \
        .then(the_answer_was(Unreadable(why=f"NewerShape: {some_newer}", newer=True)))


@pytest.mark.unit
def test_a_row_that_could_not_be_brought_up_is_unreadable_and_not_newer() -> None:
    # Said why by the failure's type and its own words.
    some_failure = ValueError("the field [said] is missing")

    Scenario() \
        .when(lambda: Unreadable.of(some_failure)) \
        .then(the_answer_was(Unreadable(why=f"ValueError: {some_failure}", newer=False)))


class _SomeWords(StrEnum):
    """A vocabulary only Argus writes, as this release knows it."""

    KUKI = "kuki"
    BUKI = "buki"


@pytest.mark.unit
@pytest.mark.parametrize("word", list(_SomeWords))
def test_a_word_the_reader_knows_is_read_as_that_word(word: _SomeWords) -> None:
    Scenario() \
        .when(lambda: the_word(_SomeWords, word.value, "a row's [column]")) \
        .then(the_answer_was(word))


@pytest.mark.unit
def test_a_word_the_reader_does_not_know_is_a_newer_releases() -> None:
    # Only Argus writes the column, so no release but a newer one can have.
    a_word_yet_to_come = "muki"

    Scenario() \
        .when(attempting(lambda: the_word(_SomeWords, a_word_yet_to_come, "a row's [column]"))) \
        .then(all_of(
            an_error_was_raised(NewerShape),
            the_error_mentioned(a_word_yet_to_come),
            the_error_mentioned("a row's [column]")
        ))


def _marking(step: str) -> Any:
    """An upcaster that adds `step` to the steps the row went through."""
    def upcast(raw: Any) -> Any:
        return {**raw, "steps": [*raw.get("steps", []), step]}

    return upcast


def _past_its_first_shape(kind: str) -> Assertion[int]:
    def assertion(shape: int) -> bool:
        if shape <= FIRST_SHAPE:
            raise AssertionError(f"Expected [{kind}] written past its first shape "
                                 f"[{FIRST_SHAPE}], and it is written in shape [{shape}].")

        return True

    return assertion


def _it_was_brought_up_through(expected: list[str]) -> Assertion[Any]:
    def assertion(raw: Any) -> bool:
        if raw.get("steps") != expected:
            raise AssertionError(f"Expected the row brought up through {expected}, in that "
                                 f"order, and it was brought up through {raw.get('steps')}.")

        return True

    return assertion
