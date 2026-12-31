"""What a step asks of the world beside its own work: answered, or said to have gone
unanswered while the step goes on without it."""

from __future__ import annotations

import logging
from unittest.mock import MagicMock, create_autospec

import pytest
from argus_testkit import Assertion, Kept, Scenario, all_of, one_record_was_logged, the_answer_was
from core.models import Alert, IncidentStatus
from evidence_contract import ServiceScaling
from incident_events import IncidentEvent, RetrievalUnanswered
from orchestrator.walk import ports
from orchestrator.walk.asking import WHAT_SCALES_THE_SERVICE, asked, what_scales_it

from orchestrator_test.framework.builders import an_incident_state

SOME_SERVICE = "kuki-service"
SOME_REASON = "The source could not be reached."
AN_INCIDENT = an_incident_state(Alert(service=SOME_SERVICE, alert_name="HighErrorRate"),
                                IncidentStatus.MITIGATING)


@pytest.mark.unit
def test_what_a_source_answers_is_handed_back_and_nothing_is_said_of_it() -> None:
    published: Kept[IncidentEvent] = Kept()
    some_answer = ["some answer"]

    Scenario() \
        .given(some_answer) \
        .when(lambda: asked(lambda: some_answer, state=AN_INCIDENT, publisher=published.take,
                            unread="dont care", what_was_asked="dont care")) \
        .then(all_of(the_answer_was(some_answer), _was_published(published, [])))


@pytest.mark.unit
def test_a_source_that_does_not_answer_is_logged_and_said_in_the_account(
        caplog: pytest.LogCaptureFixture) -> None:
    # Unsaid, the gap reads as something nobody thought to ask.
    published: Kept[IncidentEvent] = Kept()
    a_source_that_is_down = _a_source_that_is_down()

    Scenario() \
        .given(a_source_that_is_down) \
        .when(lambda: asked(a_source_that_is_down, state=AN_INCIDENT, publisher=published.take,
                            unread="some source could not be read",
                            what_was_asked="what some source holds")) \
        .then(all_of(
            the_answer_was(None),
            one_record_was_logged(caplog, "orchestrator.walk.asking", logging.WARNING,
                                  "some source could not be read",
                                  values={"service": SOME_SERVICE}, failure=RuntimeError),
            _was_published(published, [RetrievalUnanswered(
                incident_id=AN_INCIDENT.incident_id,
                what_was_asked="what some source holds",
                because=SOME_REASON
            )])
        ))


@pytest.mark.unit
def test_what_scales_the_service_is_asked_of_the_service_named() -> None:
    published: Kept[IncidentEvent] = Kept()
    some_scaling = ServiceScaling(replicas_wanted=3, ceiling=5)
    what_scales: MagicMock = create_autospec(ports.ReadWhatScales, return_value=some_scaling)
    some_other_service = "some-other-service"

    Scenario() \
        .given(what_scales) \
        .when(lambda: (what_scales_it(some_other_service, what_scales, AN_INCIDENT,
                                      published.take),
                       what_scales.call_args.args)) \
        .then(all_of(the_answer_was((some_scaling, (some_other_service,))),
                     _was_published(published, [])))


@pytest.mark.unit
def test_a_platform_that_does_not_say_what_scales_the_service_is_said() -> None:
    published: Kept[IncidentEvent] = Kept()
    what_scales: MagicMock = create_autospec(ports.ReadWhatScales,
                                             side_effect=RuntimeError(SOME_REASON))

    Scenario() \
        .given(what_scales) \
        .when(lambda: what_scales_it(SOME_SERVICE, what_scales, AN_INCIDENT, published.take)) \
        .then(all_of(
            the_answer_was(None),
            _was_published(published, [RetrievalUnanswered(
                incident_id=AN_INCIDENT.incident_id,
                what_was_asked=WHAT_SCALES_THE_SERVICE,
                because=SOME_REASON
            )])
        ))


def _a_source_that_is_down() -> MagicMock:
    return MagicMock(side_effect=RuntimeError(SOME_REASON))


def _was_published(published: Kept[IncidentEvent],
                   expected: list[RetrievalUnanswered]) -> Assertion[object]:
    def assertion(_answer: object) -> bool:
        said = [(event.what_was_asked, event.because)
                if isinstance(event, RetrievalUnanswered) else event.kind
                for event in published.taken]
        owed = [(event.what_was_asked, event.because) for event in expected]

        if said != owed:
            raise AssertionError(f"Expected {owed} to be published, and {said} was.")

        return True

    return assertion
