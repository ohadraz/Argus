"""The steps an event stored by an older release is brought up through.

What a step writes is asked of the event it brings a row up to, where the row is
read back (`test_stream`). Here is what every step does with a row it cannot
write to.
"""

from __future__ import annotations

from typing import get_args

import pytest
from argus_testkit import (
    Scenario,
    WrittenDown,
    the_answer_was,
    the_number_says_what_it_holds,
    what_it_holds,
)
from core.stored import FIRST_SHAPE, Shapes, Stored, up_to_date
from incident_events.event import Event
from incident_events.shapes import HELD_AT, STEPS_TAKEN
from incident_events.stream import EVENT_SHAPES, IncidentEvent

# A row holding no fields by name - nothing a step can write a field to.
SOME_ROW_THAT_IS_NO_MAPPING: Stored = ["said", "something"]

# Every kind of event there is, by the name it is stored under.
EVERY_EVENT: dict[str, type[Event]] = {
    event.model_fields["kind"].default: event
    for event in get_args(get_args(IncidentEvent.__value__)[0])
}


@pytest.mark.unit
@pytest.mark.parametrize("event", list(STEPS_TAKEN))
def test_a_row_that_is_no_mapping_is_passed_through_every_step_as_it_stands(
        event: type[Event]) -> None:
    # Not refused by the step: a step that raised over it would say so in its
    # own words, where the model the row is read as refuses it in the
    # validator's, as it refuses any row it cannot read.
    kind = event.model_fields["kind"].default

    Scenario() \
        .given(shapes := Shapes(upcasters={kind: STEPS_TAKEN[event]})) \
        .when(lambda: up_to_date(kind, FIRST_SHAPE, SOME_ROW_THAT_IS_NO_MAPPING, shapes)) \
        .then(the_answer_was(SOME_ROW_THAT_IS_NO_MAPPING))


@pytest.mark.unit
@pytest.mark.parametrize("kind", list(EVERY_EVENT))
def test_an_event_that_holds_something_new_has_taken_a_step(kind: str) -> None:
    # An older relay passes over for good a row it cannot read, unless the row says that
    # it is newer. Nothing else fails where a value is added to an enum two packages away.
    Scenario() \
        .given(event := EVERY_EVENT[kind]) \
        .when(lambda: what_it_holds(event)) \
        .then(the_number_says_what_it_holds(kind, EVENT_SHAPES.current(kind),
                                            WrittenDown(*HELD_AT[kind])))


@pytest.mark.unit
def test_nothing_is_written_down_for_an_event_that_is_gone() -> None:
    Scenario() \
        .when(lambda: sorted(HELD_AT)) \
        .then(the_answer_was(sorted(EVERY_EVENT)))
