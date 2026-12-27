"""The steps an event stored by an older release is brought up through.

What a step writes is asked of the event it brings a row up to, where the row is
read back (`test_stream`). Here is what every step does with a row it cannot
write to.
"""

from __future__ import annotations

import pytest
from argus_testkit import Scenario, the_answer_was
from core.stored import FIRST_SHAPE, Shapes, Stored, up_to_date
from incident_events.event import Event
from incident_events.shapes import STEPS_TAKEN

# A row holding no fields by name - nothing a step can write a field to.
SOME_ROW_THAT_IS_NO_MAPPING: Stored = ["said", "something"]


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
