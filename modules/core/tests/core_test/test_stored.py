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
    KindNotDeclared,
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


@pytest.mark.unit
def test_a_kind_named_with_no_upcasters_is_at_its_first_shape() -> None:
    Scenario() \
        .given(shapes := Shapes(upcasters={SOME_KIND: []})) \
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
        .given(shapes := Shapes(upcasters={SOME_KIND: [_marking("first")], ANOTHER_KIND: []})) \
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
        .given(shapes := Shapes(upcasters={SOME_KIND: []})) \
        .when(attempting(lambda: up_to_date(SOME_KIND, shape, SOME_ROW, shapes))) \
        .then(an_error_was_raised(ValueError))


@pytest.mark.unit
def test_a_kind_the_shapes_do_not_name_has_no_shape_to_be_written_in() -> None:
    # Not the first shape. Whoever asks holds another package's shapes, or
    # stores a kind it never named, and a row written as the first shape would
    # be brought up through steps it had already taken.
    Scenario() \
        .given(shapes := Shapes(upcasters={SOME_KIND: [_marking("first")]})) \
        .when(attempting(lambda: shapes.current(ANOTHER_KIND))) \
        .then(all_of(
            an_error_was_raised(KindNotDeclared),
            the_error_mentioned(ANOTHER_KIND)
        ))


@pytest.mark.unit
def test_a_row_of_a_kind_the_shapes_do_not_name_is_not_read_as_it_was_written() -> None:
    # Nor said to be newer, which a reader would wait for: no release will ever
    # come that reads it with these shapes.
    Scenario() \
        .given(shapes := Shapes(upcasters={SOME_KIND: [_marking("first")]})) \
        .when(attempting(lambda: up_to_date(ANOTHER_KIND, FIRST_SHAPE, SOME_ROW, shapes))) \
        .then(all_of(
            an_error_was_raised(KindNotDeclared),
            the_error_mentioned(ANOTHER_KIND)
        ))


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


def _it_was_brought_up_through(expected: list[str]) -> Assertion[Any]:
    def assertion(raw: Any) -> bool:
        if raw.get("steps") != expected:
            raise AssertionError(f"Expected the row brought up through {expected}, in that "
                                 f"order, and it was brought up through {raw.get('steps')}.")

        return True

    return assertion
