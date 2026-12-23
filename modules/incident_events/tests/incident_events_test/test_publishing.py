"""The one rule publishing is held to: it can never change what Argus decides.

Here that means it cannot fail a caller either - the account of the work is
never part of the work - with one exception: a run another claim now holds,
which the walk has to be told of as every other write would tell it.
"""

from __future__ import annotations

import logging
from datetime import datetime

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    calling,
    one_record_was_logged,
)
from core import RunLost, new_id, utc_now
from core.telemetry import ARGUS_INCIDENT_ID
from evidence_contract import DeploymentComparison
from incident_events import (
    Actor,
    AgentInvoked,
    DeploymentChangesRead,
    IncidentEvent,
    Narrator,
    Publisher,
    publish,
)


@pytest.mark.unit
def test_an_event_reaches_the_publisher_it_was_given() -> None:
    everything_published: list[IncidentEvent] = []
    an_event = AgentInvoked(incident_id=new_id(), agent=Actor.MITIGATION)

    Scenario() \
        .given(everything_published) \
        .when(lambda: publish(an_event, publisher=everything_published.append)) \
        .then(_what_was_published(everything_published, [an_event]))


@pytest.mark.unit
def test_a_publisher_that_fails_does_not_fail_the_work_it_was_describing() -> None:
    # The account of the work is never part of the work. An incident that
    # would have resolved must resolve even when nobody could write down that
    # it was resolving.
    Scenario() \
        .given(a_failing_publisher := _a_publisher_having_a_bad_day()) \
        .when(attempting(lambda: publish(
            AgentInvoked(incident_id=new_id(), agent=Actor.INVESTIGATOR),
            publisher=a_failing_publisher
        ))) \
        .then(_nothing_was_raised())


@pytest.mark.unit
def test_publishing_reaches_nobody_by_default() -> None:
    # A component publishes whether or not anything is listening, and nothing
    # about its behaviour changes either way. The default is where that is
    # true by construction.
    Scenario() \
        .given(dont_care_incident := new_id()) \
        .when(attempting(lambda: publish(
            AgentInvoked(incident_id=dont_care_incident, agent=Actor.INVESTIGATOR)
        ))) \
        .then(_nothing_was_raised())


@pytest.mark.unit
def test_an_event_its_own_rule_refuses_costs_the_account_a_line_and_not_the_work(
    caplog: pytest.LogCaptureFixture
) -> None:
    # A rule on an event is a promise to whoever reads the account. Breaking
    # one loses the line, as a publisher that fails does, and says so the same
    # way - so one search of the log finds both.
    everything_published: list[IncidentEvent] = []
    some_incident = new_id()
    narrator = Narrator(some_incident, everything_published.append)

    Scenario() \
        .given(everything_published) \
        .when(attempting(lambda: _say_what_its_own_rule_refuses(narrator))) \
        .then(all_of(
            _nothing_was_raised(),
            _what_was_published(everything_published, []),
            one_record_was_logged(caplog, "incident_events.publishing", logging.WARNING,
                                  "event could not be published",
                                  values={"event": "DeploymentChangesRead",
                                          ARGUS_INCIDENT_ID: some_incident},
                                  failure=ValueError)
        ))


@pytest.mark.unit
def test_an_event_naming_another_incident_is_published_nowhere(
    caplog: pytest.LogCaptureFixture
) -> None:
    # It would stand in the account of an incident it is not about, and
    # nothing between here and the row would refuse it.
    everything_published: list[IncidentEvent] = []
    the_incident_narrated, another_incident = new_id(), new_id()
    narrator = Narrator(the_incident_narrated, everything_published.append)

    Scenario() \
        .given(everything_published) \
        .when(attempting(lambda: narrator.say(
            AgentInvoked, incident_id=another_incident, agent=Actor.INVESTIGATOR
        ))) \
        .then(all_of(
            _nothing_was_raised(),
            _what_was_published(everything_published, []),
            one_record_was_logged(caplog, "incident_events.publishing", logging.WARNING,
                                  "event names another incident",
                                  values={"event": "AgentInvoked",
                                          ARGUS_INCIDENT_ID: the_incident_narrated,
                                          "incident_named": another_incident})
        ))


@pytest.mark.unit
def test_what_a_holding_narrator_says_reaches_nobody_until_it_is_released() -> None:
    # For an account true only once something later is decided: a read the
    # model may yet not be shown says it was read only if it was shown.
    everything_published: list[IncidentEvent] = []
    held, dont_care_release = Narrator(new_id(), everything_published.append).holding()

    Scenario() \
        .given(everything_published) \
        .when(lambda: _say_invoked(held, Actor.INVESTIGATOR)) \
        .then(_the_agents_invoked_were(everything_published, []))


@pytest.mark.unit
def test_what_a_holding_narrator_said_is_published_in_order_once_released() -> None:
    # Where the narrator it was taken from would have published it, for the
    # incident that one narrates.
    everything_published: list[IncidentEvent] = []
    some_incident = new_id()
    held, release = Narrator(some_incident, everything_published.append).holding()

    Scenario() \
        .given(
            calling(lambda: _say_invoked(held, Actor.INVESTIGATOR)),
            calling(lambda: _say_invoked(held, Actor.MITIGATION))
        ) \
        .when(release) \
        .then(all_of(
            _the_agents_invoked_were(everything_published,
                                     [Actor.INVESTIGATOR, Actor.MITIGATION]),
            _every_event_is_about(everything_published, some_incident)
        ))


@pytest.mark.unit
def test_an_event_refused_while_it_was_held_is_warned_of_when_it_is_said(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Said, and so built, at once: what waits is the publishing alone. A
    # refusal left to the release would be warned of away from what caused it,
    # and never at all for an account that is never released.
    held, dont_care_release = Narrator(some_incident := new_id()).holding()

    Scenario() \
        .given(held) \
        .when(attempting(lambda: _say_what_its_own_rule_refuses(held))) \
        .then(all_of(
            _nothing_was_raised(),
            one_record_was_logged(caplog, "incident_events.publishing", logging.WARNING,
                                  "event could not be published",
                                  values={"event": "DeploymentChangesRead",
                                          ARGUS_INCIDENT_ID: some_incident},
                                  failure=ValueError)
        ))


@pytest.mark.unit
def test_an_event_refused_while_it_was_held_costs_the_lines_round_it_nothing() -> None:
    everything_published: list[IncidentEvent] = []
    held, release = Narrator(new_id(), everything_published.append).holding()

    Scenario() \
        .given(
            calling(lambda: _say_invoked(held, Actor.INVESTIGATOR)),
            calling(lambda: _say_what_its_own_rule_refuses(held)),
            calling(lambda: _say_invoked(held, Actor.MITIGATION))
        ) \
        .when(release) \
        .then(_the_agents_invoked_were(everything_published,
                                       [Actor.INVESTIGATOR, Actor.MITIGATION]))


@pytest.mark.unit
def test_a_held_event_keeps_the_moment_it_was_said() -> None:
    # The account is ordered by when things happened, and a release is when
    # Argus decided to tell of them.
    everything_published: list[IncidentEvent] = []
    held, release = Narrator(new_id(), everything_published.append).holding()
    _say_invoked(held, Actor.INVESTIGATOR)

    Scenario() \
        .given(before_the_release := utc_now()) \
        .when(release) \
        .then(_one_event_happened_by(everything_published, before_the_release))


@pytest.mark.unit
def test_a_publisher_that_fails_is_logged_as_a_warning(caplog: pytest.LogCaptureFixture) -> None:
    # Swallowed so the work goes on, and said so the gap in the account is
    # found from the log rather than by somebody noticing a page with a line
    # missing. It names the incident itself: an alert being acknowledged is
    # published before any work on the incident has put it in the baggage.
    some_incident = new_id()

    Scenario() \
        .when(attempting(lambda: publish(
            AgentInvoked(incident_id=some_incident, agent=Actor.INVESTIGATOR),
            publisher=_a_publisher_having_a_bad_day()
        ))) \
        .then(
            one_record_was_logged(caplog, "incident_events.publishing", logging.WARNING,
                                  "event could not be published",
                                  values={"event": "AgentInvoked",
                                          ARGUS_INCIDENT_ID: some_incident},
                                  failure=RuntimeError)
        )


@pytest.mark.unit
def test_a_publisher_told_the_run_was_lost_is_not_swallowed() -> None:
    # Not a subscriber having a bad day: the run the event is about is another
    # claim's now, and a walk that published past it would go on writing an
    # account nobody will settle - so the walk is told, as every other write
    # would tell it.
    Scenario() \
        .when(attempting(lambda: publish(
            AgentInvoked(incident_id=new_id(), agent=Actor.INVESTIGATOR),
            publisher=_a_publisher_told_the_run_was_lost()
        ), even=RunLost)) \
        .then(
            an_error_was_raised(RunLost)
        )


def _say_invoked(narrator: Narrator, agent: Actor) -> None:
    """One event the account takes, about the incident narrated."""
    narrator.say(AgentInvoked, incident_id=narrator.incident_id, agent=agent)


def _say_what_its_own_rule_refuses(narrator: Narrator) -> None:
    """An answer that is no comparison and names no service: every field is of
    its own type, so the event's rule is what refuses it, and not mypy."""
    narrator.say(DeploymentChangesRead, incident_id=narrator.incident_id,
                 revision="dont-care-revision", said=[],
                 comparison=DeploymentComparison.NOT_DEPLOYED)


def _a_publisher_told_the_run_was_lost() -> Publisher:
    """A subscriber whose store refused the write for a lost run."""
    def refused(dont_care_event: IncidentEvent) -> None:
        raise RunLost("a newer claim holds this run")

    return refused


def _a_publisher_having_a_bad_day() -> Publisher:
    """A subscriber that throws on everything it is handed."""
    def raise_on_everything(dont_care_event: IncidentEvent) -> None:
        raise RuntimeError("the subscriber is having a bad day")

    return raise_on_everything


def _what_was_published(published: list[IncidentEvent],
                        expected: list[IncidentEvent]) -> Assertion[object]:
    def assertion(_: object) -> bool:
        if published != expected:
            raise AssertionError(f"Expected {expected} published, got {published}.")

        return True

    return assertion


def _the_agents_invoked_were(published: list[IncidentEvent],
                             agents: list[Actor]) -> Assertion[object]:
    """Which agents the published events say were invoked, in the order they
    were published - and that nothing else was."""
    def assertion(_: object) -> bool:
        invoked = [event.agent if isinstance(event, AgentInvoked) else event
                   for event in published]

        if invoked != agents:
            raise AssertionError(f"Expected {agents} invoked, in that order, got {invoked}.")

        return True

    return assertion


def _every_event_is_about(published: list[IncidentEvent], incident_id: str) -> Assertion[object]:
    def assertion(_: object) -> bool:
        about = {event.incident_id for event in published}

        if about != {incident_id}:
            raise AssertionError(f"Expected every event about [{incident_id}], got {about}.")

        return True

    return assertion


def _one_event_happened_by(published: list[IncidentEvent], moment: datetime) -> Assertion[object]:
    """That one event was published, and says it happened no later than `moment`."""
    def assertion(_: object) -> bool:
        happened = [event.at for event in published]

        if len(happened) != 1 or happened[0] > moment:
            raise AssertionError(
                f"Expected one event, at [{moment}] or before, got events at {happened}."
            )

        return True

    return assertion


def _nothing_was_raised() -> Assertion[Exception | None]:
    """Publishing answers rather than throwing, whatever the subscriber does."""
    def assertion(raised: Exception | None) -> bool:
        if raised is not None:
            raise AssertionError(
                f"Expected the work to survive, got [{type(raised).__name__}]: {raised}."
            )

        return True

    return assertion
