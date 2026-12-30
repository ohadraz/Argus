"""What a line has to be told before it is one, and what it keeps out of its dump."""

from __future__ import annotations

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    the_error_mentioned,
)
from conversation_contract import Report, ReportChannel
from core import new_id
from core.models import IncidentStatus
from incident_events import StatusChanged
from narration.lines import NarrationLine
from narration.narrating import a_narration_line
from pydantic import ValidationError

from narration_test.framework.builders import a_person_writing

WHETHER_IT_IS_OUTSIDE_THE_WALK = "outside_the_walk"
WHETHER_IT_MAY_RULE_OUT = "may_rule_out"
WHICH_EVENTS_IT_TELLS = "tells"
THE_NOTE_IT_ENDS_IN = "note"


@pytest.mark.unit
@pytest.mark.parametrize("left_unsaid", [WHETHER_IT_IS_OUTSIDE_THE_WALK,
                                         WHETHER_IT_MAY_RULE_OUT,
                                         WHICH_EVENTS_IT_TELLS])
def test_a_line_that_leaves_unsaid_what_nobody_can_guess_is_refused(left_unsaid: str) -> None:
    # A person's line taken for the walk's renumbers every line of the walk
    # after it, and one taken for what a rule-out may rest on supports a claim
    # nothing supports. One that names no event is a line nothing can be joined
    # to. Guessed, any of them is wrong with nothing said.
    some_event = a_person_writing()
    some_line = {**a_narration_line(some_event).model_dump(),
                 WHICH_EVENTS_IT_TELLS: [some_event.id]}

    Scenario() \
        .given(
            a_line_leaving_it_unsaid := {field: value for field, value in some_line.items()
                                         if field != left_unsaid}
        ) \
        .when(
            attempting(lambda: NarrationLine.model_validate(a_line_leaving_it_unsaid))
        ) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            the_error_mentioned(left_unsaid)
        ))


@pytest.mark.unit
def test_which_events_a_line_tells_is_in_no_dump_of_it() -> None:
    # An address within Argus and nothing a reader is told: in a dump it would
    # reach whatever the dump does, a model's request or a stored document.
    Scenario() \
        .given(some_event := a_person_writing()) \
        .when(lambda: a_narration_line(some_event).model_dump_json()) \
        .then(_it_does_not_hold(some_event.id))


@pytest.mark.unit
def test_the_note_a_line_ends_in_is_no_field_of_its_dump() -> None:
    # The line's own sentence says it already, so whatever the dump reaches would
    # be told it twice.
    a_report_with_a_note = StatusChanged(
        incident_id=new_id(), to_status=IncidentStatus.RESOLVED,
        reported=Report(by="dont care who", channel=ReportChannel.ARGUS_UI, note="some note"))

    Scenario() \
        .given(a_report_with_a_note) \
        .when(lambda: a_narration_line(a_report_with_a_note).model_dump()) \
        .then(_it_has_no_field(THE_NOTE_IT_ENDS_IN))


def _it_has_no_field(left_out: str) -> Assertion[dict[str, object]]:
    def assertion(dumped: dict[str, object]) -> bool:
        if left_out in dumped:
            raise AssertionError(f"Expected a dump with no [{left_out}], got one saying "
                                 f"[{dumped[left_out]}].")

        return True

    return assertion


def _it_does_not_hold(left_out: str) -> Assertion[str]:
    def assertion(dumped: str) -> bool:
        if left_out in dumped:
            raise AssertionError(f"Expected a dump without [{left_out}], got [{dumped}].")

        return True

    return assertion
