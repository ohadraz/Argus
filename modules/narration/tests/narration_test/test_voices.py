"""Whom each line is credited to.

Asked through `build_narration`, since it is seen in a finished line alone.
"""

from __future__ import annotations

import pytest
from argus_testkit import Scenario
from core import new_id
from incident_events import Actor, AgentInvoked, IncidentEvent, OnsetDetected
from narration.narrating import build_narration

from narration_test.framework.assertions import the_lines_are_credited_to
from narration_test.framework.values import ARGUS, INVESTIGATOR_AGENT, SOME_MINUTE


@pytest.mark.unit
def test_the_orchestrator_narrates_as_argus_and_an_agent_as_itself() -> None:
    # From outside, "the orchestrator called in the Investigator" is one system
    # talking about its own internals. What happened is that Argus did - and a
    # story where every sentence has the same silent subject reads as one
    # program doing everything, which is the opposite of what this system is.
    some_incident = new_id()

    an_agent_called_in_that_then_acts: list[IncidentEvent] = [
        AgentInvoked(incident_id=some_incident, agent=Actor.INVESTIGATOR),
        OnsetDetected(incident_id=some_incident, onset=SOME_MINUTE)
    ]

    Scenario() \
        .given(an_agent_called_in_that_then_acts) \
        .when(lambda: build_narration(an_agent_called_in_that_then_acts)) \
        .then(the_lines_are_credited_to([ARGUS, INVESTIGATOR_AGENT]))
