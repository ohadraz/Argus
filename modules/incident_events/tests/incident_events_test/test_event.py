"""What every event says of itself, whatever its kind.

An event is an account of something that happened - it names the incident, the
moment, and enough of the values involved that somebody reading it months later
needs nothing but the event. And every kind says whether a line said from it
may support a cause being ruled out.
"""

from __future__ import annotations

from typing import get_args

import pytest
from argus_testkit import Assertion, Scenario, the_answer_was
from core import new_id
from incident_events import (
    Actor,
    AgentInvoked,
    IncidentEvent,
    LogsRetrieved,
    stored_kind_of,
)

from incident_events_test.framework.assertions import it_belongs_to
from incident_events_test.framework.events import SOME_WINDOW_END, SOME_WINDOW_START

# The kinds that say, without their line, that it supports no rule-out - what
# the service did, when the incident began, what Argus made of it, and a
# request, whose line decides by what it asked for - mirroring the events' own
# `kind`s. Every other kind says it may.
THE_KINDS_THAT_RULE_NOTHING_OUT = frozenset({
    "metrics-retrieved", "logs-retrieved", "onset-detected", "anchored-on-the-alarm",
    "hypothesis-formed", "candidate-selected", "candidates-reordered", "retrieval-requested",
    "step-run-again", "nobody-has-started"
})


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
def test_every_kind_says_whether_its_line_may_support_a_rule_out() -> None:
    # A document saying a cause was ruled out may rest that on a line only where
    # the line's kind says it can. Asserted as the set of kinds that say they
    # cannot, over every kind there is, so a kind added later that forgets to
    # say so is named here rather than quietly able to support nothing.
    Scenario() \
        .given(every_kind := get_args(get_args(IncidentEvent.__value__)[0])) \
        .when(lambda: {stored_kind_of(kind) for kind in every_kind
                       if not kind.MAY_RULE_OUT}) \
        .then(_they_are(THE_KINDS_THAT_RULE_NOTHING_OUT))


@pytest.mark.unit
@pytest.mark.parametrize(("an_event", "may_rule_out"), [
    (AgentInvoked(incident_id=new_id(), agent=Actor.INVESTIGATOR), True),
    (LogsRetrieved(incident_id=new_id(), window_start=SOME_WINDOW_START,
                   window_end=SOME_WINDOW_END, entries=[]), False)
], ids=["a-kind-that-may", "a-kind-that-never-does"])
def test_an_event_says_what_its_kind_says_of_a_rule_out(an_event: IncidentEvent,
                                                        *, may_rule_out: bool) -> None:
    Scenario() \
        .given(an_event) \
        .when(lambda: an_event.may_rule_out) \
        .then(the_answer_was(may_rule_out))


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


def _they_are(expected: frozenset[str]) -> Assertion[set[str]]:
    def assertion(kinds: set[str]) -> bool:
        if kinds != expected:
            raise AssertionError(
                f"Expected exactly these kinds to rule nothing out: {sorted(expected)}, got "
                f"{sorted(kinds)} - missing {sorted(expected - kinds)}, unexpected "
                f"{sorted(kinds - expected)}."
            )

        return True

    return assertion
