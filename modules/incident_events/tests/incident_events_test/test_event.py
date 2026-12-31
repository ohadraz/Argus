"""What every event says of itself, whatever its kind.

An event is an account of something that happened - it names the incident, the
moment, and enough of the values involved that somebody reading it months later
needs nothing but the event.
"""

from __future__ import annotations

import pytest
from argus_testkit import Assertion, Scenario, the_answer_was
from core import new_id
from incident_events import Actor, AgentInvoked, IncidentEvent, stored_kind_of

from incident_events_test.framework.assertions import it_belongs_to


@pytest.mark.unit
def test_an_event_names_the_incident_it_belongs_to() -> None:
    # An event that cannot be attributed to an incident is a line in a log
    # file, which is what the system already had and could not read.
    some_incident_id = new_id()

    Scenario() \
        .given(some_incident_id) \
        .when(lambda: AgentInvoked(incident_id=some_incident_id,
                                   agent=Actor.INVESTIGATOR)) \
        .then(it_belongs_to(some_incident_id))


@pytest.mark.unit
def test_an_event_knows_when_it_happened_without_being_told() -> None:
    # The moment is the event's own, taken where it is built - a caller that
    # had to supply it could supply the wrong one, and a narration ordered by
    # when rows were written is a narration of the database's day.
    Scenario() \
        .given(dont_care_incident := new_id()) \
        .when(lambda: AgentInvoked(incident_id=dont_care_incident,
                                   agent=Actor.INVESTIGATOR)) \
        .then(_it_is_stamped())


@pytest.mark.unit
def test_a_kind_is_stored_under_the_word_its_events_carry() -> None:
    # Asked of the type, where there is no event yet to read it from: the two say one
    # word, or a line written under one is looked for under the other.
    an_event = AgentInvoked(incident_id=new_id(), agent=Actor.INVESTIGATOR)

    Scenario() \
        .given(an_event) \
        .when(lambda: stored_kind_of(AgentInvoked)) \
        .then(the_answer_was(an_event.kind))


def _it_is_stamped() -> Assertion[IncidentEvent]:
    def assertion(event: IncidentEvent) -> bool:
        if event.at is None:
            raise AssertionError("Expected the event to know when it happened, it has no moment.")

        return True

    return assertion
