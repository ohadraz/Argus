"""The steps of a mitigation attempt that the live walk and a resumed one both
take, said on their own.

Both callers go on testing through them (`test_mitigating.py`,
`test_resuming.py`), so what is said here is only what each step itself does:
what the verification wait is handed of the incident, what the claim is told
as the agent says its change was made or is owed back, or as a resumed walk
learns of it, and what the change is announced as.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock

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
from core import RunLost
from core.models import (
    Action,
    ActionProgress,
    AlarmClaim,
    EstablishedOnset,
    FlagUndo,
    HowTheMinuteIsKnown,
    Hypothesis,
    PinToAccelerator,
    RestartService,
)
from incident_events import ActionTaken, IncidentEvent, nobody
from orchestrator.walk.attempting import (
    the_change_was_made,
    the_claim_is_told,
    the_put_back_is_owed,
    what_the_wait_is_handed,
)
from orchestrator.walk.state import IncidentState, the_action_in_hand

from orchestrator_test.framework.assertions import the_claim_was_advanced_to
from orchestrator_test.framework.builders import (
    DONT_CARE_FLAG,
    SOME_APPLICATION,
    THE_SERVICE_THAT_ALERTED,
    a_determined_hypothesis,
    a_mitigating_incident,
    a_random_id,
    an_action_with_an_undo_descriptor,
    an_advance_nobody_checks,
    the_claim_cannot_be_written,
    the_claim_is_refused_for_a_lost_run,
    the_clock_at,
    the_put_back_cannot_be_owed,
    the_put_back_is_refused_for_a_lost_run,
)

# What would put the change back, as the tier said it while it made it.
SOME_WAY_BACK = FlagUndo(flag=DONT_CARE_FLAG, was_enabled=True)
# The walk's clock as it records the change made, and as it announces it
# after - two readings, in that order, as the announcement is dated.
SOME_MOMENT_IT_WAS_MADE = datetime(2026, 9, 4, 22, 15, 4, tzinfo=UTC)
SOME_MOMENT_IT_WAS_ANNOUNCED = SOME_MOMENT_IT_WAS_MADE + timedelta(milliseconds=3)
# The walk's clock, in the cases about something else.
DONT_CARE_NOW = SOME_MOMENT_IT_WAS_MADE
# What the watch found that left a change owing its put-back, in its words.
SOME_FINDING = "the rule that fired was still firing when the time it allows ran out"
SOME_ACCELERATOR = "Tesla-V100-SXM2-16GB"
SOME_ONSET_THE_ALERT_STATED = datetime(2026, 9, 4, 21, 48, tzinfo=UTC)
# The number of a candidate a later round put forward - any but the first.
SOME_LATER_CANDIDATE_S_NUMBER = 3


@pytest.mark.unit
def test_the_change_is_put_on_the_claim_the_moment_the_agent_says_it_was_made(
    advance_action: MagicMock
) -> None:
    # Before the wait, with what the tier said would put it back, on the row
    # this walk claimed - so a worker that dies while the service is watched
    # leaves a change a withdrawal can undo and a write-up can call tried.
    Scenario() \
        .given(
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            ),
            in_hand := the_action_in_hand(an_action_taking_incident)
        ) \
        .when(lambda: the_change_was_made(
            advance_action=advance_action,
            announced=[],
            publisher=nobody,
            now=the_clock_at(DONT_CARE_NOW),
            undo_descriptor=SOME_WAY_BACK,
            incident_id=an_action_taking_incident.incident_id,
            hypothesis_id=in_hand.hypothesis.id,
            candidate_number=in_hand.hypothesis.number,
            action=in_hand.action.proposed_action,
            alerting_service=an_action_taking_incident.alert.service
        )) \
        .then(
            the_claim_was_advanced_to(ActionProgress.PERFORMED, an_action_taking_incident,
                                      advance_action, undo_descriptor=SOME_WAY_BACK)
        )


@pytest.mark.unit
def test_a_change_that_could_not_be_put_on_the_claim_is_logged_and_announced_all_the_same(
    advance_action: MagicMock,
    caplog: pytest.LogCaptureFixture
) -> None:
    # The change is made by now, and the wait is what judges it. Abandoning
    # the attempt over an early copy of the record would leave the world
    # changed and unmeasured - so the failed write is logged, and the change is
    # told as made all the same.
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            calling(lambda: caplog.set_level(logging.WARNING)),
            calling(lambda: the_claim_cannot_be_written(advance_action)),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            ),
            in_hand := the_action_in_hand(an_action_taking_incident)
        ) \
        .when(lambda: the_change_was_made(
            advance_action=advance_action,
            announced=[],
            publisher=published.append,
            now=the_clock_at(DONT_CARE_NOW),
            undo_descriptor=SOME_WAY_BACK,
            incident_id=an_action_taking_incident.incident_id,
            hypothesis_id=in_hand.hypothesis.id,
            candidate_number=in_hand.hypothesis.number,
            action=in_hand.action.proposed_action,
            alerting_service=an_action_taking_incident.alert.service
        )) \
        .then(all_of(
            one_record_was_logged(caplog, "orchestrator.walk.attempting", logging.WARNING,
                                  "the change could not be recorded as made before the wait"),
            _the_actions_announced_were(1, published)
        ))


@pytest.mark.unit
def test_a_change_that_could_not_be_put_on_the_claim_of_a_lost_run_is_never_announced(
    advance_action: MagicMock,
    caplog: pytest.LogCaptureFixture
) -> None:
    # The one write before the wait that is not an early copy of anything: it
    # says the run is another claim's now. It reaches the walk that asked for
    # it, which stops there (`test_mitigating.py`), rather than being logged
    # past - and a change nobody's walk will watch is told to nobody.
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            calling(lambda: caplog.set_level(logging.WARNING)),
            calling(lambda: the_claim_is_refused_for_a_lost_run(advance_action)),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            ),
            in_hand := the_action_in_hand(an_action_taking_incident)
        ) \
        .when(attempting(lambda: the_change_was_made(
            advance_action=advance_action,
            announced=[],
            publisher=published.append,
            now=the_clock_at(DONT_CARE_NOW),
            undo_descriptor=SOME_WAY_BACK,
            incident_id=an_action_taking_incident.incident_id,
            hypothesis_id=in_hand.hypothesis.id,
            candidate_number=in_hand.hypothesis.number,
            action=in_hand.action.proposed_action,
            alerting_service=an_action_taking_incident.alert.service
        ))) \
        .then(all_of(
            an_error_was_raised(RunLost),
            _nothing_was_logged(caplog),
            _the_actions_announced_were(0, published)
        ))


@pytest.mark.unit
def test_the_change_made_is_put_on_the_claim_with_the_walk_s_clock_before_it_is_announced(
    advance_action: MagicMock
) -> None:
    # The row says when the change was made, on the clock the walk dates its
    # minutes by - read for the row, just before it is written; the
    # announcement keeps the reading it has always taken, after the row, so
    # the account a replay compares is dated as it was.
    published: list[IncidentEvent] = []
    readings = iter([SOME_MOMENT_IT_WAS_MADE, SOME_MOMENT_IT_WAS_ANNOUNCED])

    Scenario() \
        .given(
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            ),
            in_hand := the_action_in_hand(an_action_taking_incident)
        ) \
        .when(lambda: the_change_was_made(
            advance_action=advance_action,
            announced=[],
            publisher=published.append,
            now=lambda: next(readings),
            undo_descriptor=SOME_WAY_BACK,
            incident_id=an_action_taking_incident.incident_id,
            hypothesis_id=in_hand.hypothesis.id,
            candidate_number=in_hand.hypothesis.number,
            action=in_hand.action.proposed_action,
            alerting_service=an_action_taking_incident.alert.service
        )) \
        .then(all_of(
            the_claim_was_advanced_to(ActionProgress.PERFORMED, an_action_taking_incident,
                                      advance_action, undo_descriptor=SOME_WAY_BACK,
                                      performed_at=SOME_MOMENT_IT_WAS_MADE),
            _the_action_was_announced_at(SOME_MOMENT_IT_WAS_ANNOUNCED, published)
        ))


@pytest.mark.unit
def test_the_change_said_made_is_kept_for_the_walk_that_asked_as_it_was_announced(
    advance_action: MagicMock
) -> None:
    # The walk dates the attempt by the announcement it keeps - the line a
    # reader is told the change by - so what it keeps is what was published.
    published: list[IncidentEvent] = []
    announced: list[ActionTaken] = []

    Scenario() \
        .given(
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            ),
            in_hand := the_action_in_hand(an_action_taking_incident)
        ) \
        .when(lambda: the_change_was_made(
            advance_action=advance_action,
            announced=announced,
            publisher=published.append,
            now=the_clock_at(DONT_CARE_NOW),
            undo_descriptor=SOME_WAY_BACK,
            incident_id=an_action_taking_incident.incident_id,
            hypothesis_id=in_hand.hypothesis.id,
            candidate_number=in_hand.hypothesis.number,
            action=in_hand.action.proposed_action,
            alerting_service=an_action_taking_incident.alert.service
        )) \
        .then(_what_was_kept_is_what_was_published(announced, published))


@pytest.mark.unit
def test_a_change_owed_back_is_put_on_the_claim_with_what_the_watch_found(
    owe_a_put_back: MagicMock
) -> None:
    # Before the put-back, on the row this walk claimed: a worker that dies
    # putting it back leaves a claim saying the change is owed back and why.
    Scenario() \
        .given(
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            ),
            in_hand := the_action_in_hand(an_action_taking_incident)
        ) \
        .when(lambda: the_put_back_is_owed(owe_a_put_back, SOME_FINDING,
                                           incident_id=an_action_taking_incident.incident_id,
                                           hypothesis_id=in_hand.hypothesis.id)) \
        .then(
            _the_put_back_was_owed_on_the_claim(an_action_taking_incident, owe_a_put_back,
                                                SOME_FINDING)
        )


@pytest.mark.unit
def test_a_put_back_that_could_not_be_put_on_the_claim_as_owed_is_logged_and_goes_on(
    owe_a_put_back: MagicMock,
    caplog: pytest.LogCaptureFixture
) -> None:
    # The change made being recorded early is the reasoning here too: the
    # put-back is what the refutation is owed, and abandoning it over an early
    # copy would leave a refuted change standing - so the failed write is
    # logged, and nothing is raised to stop the put-back that follows.
    Scenario() \
        .given(
            calling(lambda: caplog.set_level(logging.WARNING)),
            calling(lambda: the_put_back_cannot_be_owed(owe_a_put_back)),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            ),
            in_hand := the_action_in_hand(an_action_taking_incident)
        ) \
        .when(attempting(lambda: the_put_back_is_owed(
            owe_a_put_back, SOME_FINDING,
            incident_id=an_action_taking_incident.incident_id,
            hypothesis_id=in_hand.hypothesis.id
        ))) \
        .then(all_of(
            _nothing_was_raised(),
            one_record_was_logged(caplog, "orchestrator.walk.attempting", logging.WARNING,
                                  "the put-back could not be recorded as owed before it was "
                                  "attempted")
        ))


@pytest.mark.unit
def test_a_put_back_that_could_not_be_put_on_the_claim_of_a_lost_run_is_raised_to_its_walk(
    owe_a_put_back: MagicMock,
    caplog: pytest.LogCaptureFixture
) -> None:
    # The run is another claim's now: the put-back is that walk's to make or
    # not. The refusal reaches the walk that asked, which stops there
    # (`test_mitigating.py`), rather than being logged past.
    Scenario() \
        .given(
            calling(lambda: caplog.set_level(logging.WARNING)),
            calling(lambda: the_put_back_is_refused_for_a_lost_run(owe_a_put_back)),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            ),
            in_hand := the_action_in_hand(an_action_taking_incident)
        ) \
        .when(attempting(lambda: the_put_back_is_owed(
            owe_a_put_back, SOME_FINDING,
            incident_id=an_action_taking_incident.incident_id,
            hypothesis_id=in_hand.hypothesis.id
        ))) \
        .then(all_of(
            an_error_was_raised(RunLost),
            _nothing_was_logged(caplog)
        ))


@pytest.mark.unit
def test_a_resumed_claim_that_could_not_be_moved_on_is_logged_and_the_walk_goes_on(
    advance_action: MagicMock,
    caplog: pytest.LogCaptureFixture
) -> None:
    # What a resumed walk learnt of a claim is put on it so the next walk to
    # find it reads the answer rather than asking again. A write that fails
    # loses only that: the walk carries on from what it learnt, so the failure
    # is logged - with the incident and how far the claim was to be moved on -
    # and nothing is raised to stop it.
    Scenario() \
        .given(
            calling(lambda: caplog.set_level(logging.WARNING)),
            calling(lambda: the_claim_cannot_be_written(advance_action)),
            an_incident_picked_up := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            )
        ) \
        .when(attempting(lambda: the_claim_is_told(an_incident_picked_up, advance_action,
                                                   ActionProgress.UNKNOWN))) \
        .then(all_of(
            _nothing_was_raised(),
            one_record_was_logged(caplog, "orchestrator.walk.attempting", logging.WARNING,
                                  "a resumed claim could not be moved on",
                                  values={"incident_id": an_incident_picked_up.incident_id,
                                          "to": ActionProgress.UNKNOWN},
                                  failure=RuntimeError)
        ))


@pytest.mark.unit
def test_the_graph_says_what_action_it_took_and_for_which_candidate() -> None:
    # The one moment production state changes. An account that omitted it
    # would describe an investigation rather than an intervention.
    published: list[IncidentEvent] = []
    some_candidate = a_determined_hypothesis(a_random_id())
    the_action = an_action_with_an_undo_descriptor()

    Scenario() \
        .given(
            an_action_taking_incident := a_mitigating_incident(
                proposing=the_action, about=some_candidate
            ),
            in_hand := the_action_in_hand(an_action_taking_incident)
        ) \
        .when(lambda: the_change_was_made(
            advance_action=an_advance_nobody_checks(),
            announced=[],
            publisher=published.append,
            now=the_clock_at(DONT_CARE_NOW),
            undo_descriptor=SOME_WAY_BACK,
            incident_id=an_action_taking_incident.incident_id,
            hypothesis_id=in_hand.hypothesis.id,
            candidate_number=in_hand.hypothesis.number,
            action=in_hand.action.proposed_action,
            alerting_service=an_action_taking_incident.alert.service
        )) \
        .then(_exactly_one_action_was_announced(some_candidate, the_action, published))


@pytest.mark.unit
def test_the_action_announced_says_the_number_of_the_candidate_it_was_for() -> None:
    # The number every telling says the candidate by. The move to mitigating
    # names no candidate, so this line is where a reader learns which cause the
    # action answered - and a reader told nothing takes it for the leader's.
    published: list[IncidentEvent] = []
    a_later_rounds_candidate = a_determined_hypothesis(a_random_id()).model_copy(
        update={"number": SOME_LATER_CANDIDATE_S_NUMBER})

    Scenario() \
        .given(
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor(),
                about=a_later_rounds_candidate
            ),
            in_hand := the_action_in_hand(an_action_taking_incident)
        ) \
        .when(lambda: the_change_was_made(
            advance_action=an_advance_nobody_checks(),
            announced=[],
            publisher=published.append,
            now=the_clock_at(DONT_CARE_NOW),
            undo_descriptor=SOME_WAY_BACK,
            incident_id=an_action_taking_incident.incident_id,
            hypothesis_id=in_hand.hypothesis.id,
            candidate_number=in_hand.hypothesis.number,
            action=in_hand.action.proposed_action,
            alerting_service=an_action_taking_incident.alert.service
        )) \
        .then(_the_action_announced_was_for_candidate(SOME_LATER_CANDIDATE_S_NUMBER, published))


@pytest.mark.unit
def test_the_graph_says_which_way_it_moved_the_flag() -> None:
    # "A flag was changed" is the half of the sentence nobody can act on.
    # Whether the service is now running with the feature on or off is the
    # whole point of the change.
    published: list[IncidentEvent] = []
    the_action = an_action_with_an_undo_descriptor()

    Scenario() \
        .given(
            an_action_taking_incident := a_mitigating_incident(proposing=the_action),
            in_hand := the_action_in_hand(an_action_taking_incident)
        ) \
        .when(lambda: the_change_was_made(
            advance_action=an_advance_nobody_checks(),
            announced=[],
            publisher=published.append,
            now=the_clock_at(DONT_CARE_NOW),
            undo_descriptor=SOME_WAY_BACK,
            incident_id=an_action_taking_incident.incident_id,
            hypothesis_id=in_hand.hypothesis.id,
            candidate_number=in_hand.hypothesis.number,
            action=in_hand.action.proposed_action,
            alerting_service=an_action_taking_incident.alert.service
        )) \
        .then(_the_announced_action_moved_the_flag(expected=the_action.enabled,
                                                   published=published))


@pytest.mark.unit
def test_the_graph_says_which_card_it_held_the_deployment_to() -> None:
    # "The deployment was held to a card" is the half a reader cannot check.
    # Which card is the half they hold against the placement recorded at the
    # onset, and the action is the only thing that knows it.
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            a_pinning_incident := a_mitigating_incident(
                proposing=PinToAccelerator(
                    application=SOME_APPLICATION, accelerator=SOME_ACCELERATOR
                )
            ),
            in_hand := the_action_in_hand(a_pinning_incident)
        ) \
        .when(lambda: the_change_was_made(
            advance_action=an_advance_nobody_checks(),
            announced=[],
            publisher=published.append,
            now=the_clock_at(DONT_CARE_NOW),
            undo_descriptor=None,
            incident_id=a_pinning_incident.incident_id,
            hypothesis_id=in_hand.hypothesis.id,
            candidate_number=in_hand.hypothesis.number,
            action=in_hand.action.proposed_action,
            alerting_service=a_pinning_incident.alert.service
        )) \
        .then(_the_announced_action_held_it_to(SOME_ACCELERATOR, published))


@pytest.mark.unit
def test_an_action_aimed_at_a_dependency_is_announced_as_one() -> None:
    # Argus restarted something it was never paged about, and the account has
    # to carry the reason it was allowed to. The walk is the only party that
    # holds both halves - the service that alerted and the service the action
    # is addressed to - so it is the only one that can say it.
    a_dependency_of_the_alerting_service = "kuki-pricing"
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            an_incident_acting_elsewhere := a_mitigating_incident(
                proposing=RestartService(service=a_dependency_of_the_alerting_service)
            ),
            in_hand := the_action_in_hand(an_incident_acting_elsewhere)
        ) \
        .when(lambda: the_change_was_made(
            advance_action=an_advance_nobody_checks(),
            announced=[],
            publisher=published.append,
            now=the_clock_at(DONT_CARE_NOW),
            undo_descriptor=None,
            incident_id=an_incident_acting_elsewhere.incident_id,
            hypothesis_id=in_hand.hypothesis.id,
            candidate_number=in_hand.hypothesis.number,
            action=in_hand.action.proposed_action,
            alerting_service=an_incident_acting_elsewhere.alert.service
        )) \
        .then(_the_action_was_announced_as_a_dependency_of(
            an_incident_acting_elsewhere.alert.service, published
        ))


@pytest.mark.unit
def test_an_action_on_the_service_that_alerted_is_announced_as_nobodys_dependency() -> None:
    # The ordinary incident, and the one that has to stay silent. Argus has
    # been restarting the service it was paged about since before there was a
    # register, and nothing about that needs explaining.
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            an_incident_acting_on_the_alerting_service := a_mitigating_incident(
                proposing=RestartService(service=THE_SERVICE_THAT_ALERTED)
            ),
            in_hand := the_action_in_hand(an_incident_acting_on_the_alerting_service)
        ) \
        .when(lambda: the_change_was_made(
            advance_action=an_advance_nobody_checks(),
            announced=[],
            publisher=published.append,
            now=the_clock_at(DONT_CARE_NOW),
            undo_descriptor=None,
            incident_id=an_incident_acting_on_the_alerting_service.incident_id,
            hypothesis_id=in_hand.hypothesis.id,
            candidate_number=in_hand.hypothesis.number,
            action=in_hand.action.proposed_action,
            alerting_service=an_incident_acting_on_the_alerting_service.alert.service
        )) \
        .then(_the_action_was_announced_as_a_dependency_of(None, published))


@pytest.mark.unit
def test_a_flag_reverted_is_announced_as_nobodys_dependency() -> None:
    # A flag is not an address. Its subject is the flag's own name, which is
    # never the service that alerted - so anything deciding this by comparing
    # the two announces every revert Argus makes as acting on a dependency,
    # and the clause that was meant to mark the unusual incident marks the
    # commonest one instead.
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            an_incident_reverting_a_flag := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            ),
            in_hand := the_action_in_hand(an_incident_reverting_a_flag)
        ) \
        .when(lambda: the_change_was_made(
            advance_action=an_advance_nobody_checks(),
            announced=[],
            publisher=published.append,
            now=the_clock_at(DONT_CARE_NOW),
            undo_descriptor=SOME_WAY_BACK,
            incident_id=an_incident_reverting_a_flag.incident_id,
            hypothesis_id=in_hand.hypothesis.id,
            candidate_number=in_hand.hypothesis.number,
            action=in_hand.action.proposed_action,
            alerting_service=an_incident_reverting_a_flag.alert.service
        )) \
        .then(_the_action_was_announced_as_a_dependency_of(None, published))


@pytest.mark.unit
def test_the_minute_the_alert_dated_the_incident_to_reaches_the_agent(
    still_wanted: MagicMock
) -> None:
    # Mitigation judges an incident whose minutes were never published by whether
    # readings come back rather than by whether a level does, and the minute it
    # asks that about is the one the alert dated the incident to. The agent cannot
    # derive it - nothing it is handed says when the incident began - so a walk
    # that keeps the minute to itself leaves the judgement keyed on `None` and the
    # blind case silently judged on levels it does not have.
    Scenario() \
        .given(
            an_incident_its_alert_dated := _a_mitigating_incident_dated_at(
                SOME_ONSET_THE_ALERT_STATED
            )
        ) \
        .when(lambda: what_the_wait_is_handed(an_incident_its_alert_dated, still_wanted,
                                              nobody)) \
        .then(_the_onset_handed_over_is(SOME_ONSET_THE_ALERT_STATED))


@pytest.mark.unit
def test_an_incident_no_alert_dated_hands_over_no_minute(
    still_wanted: MagicMock
) -> None:
    # Every incident whose onset was measured rather than stated, which is almost
    # all of them. `None` is what keeps the new judgement from reaching them: a
    # measured onset came from minutes that therefore exist, so the question the
    # minute selects does not arise.
    Scenario() \
        .given(
            an_incident_nothing_dated := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            )
        ) \
        .when(lambda: what_the_wait_is_handed(an_incident_nothing_dated, still_wanted,
                                              nobody)) \
        .then(_the_onset_handed_over_is(None))


@pytest.mark.unit
def test_the_minute_the_investigation_dated_the_incident_from_reaches_the_agent(
    still_wanted: MagicMock
) -> None:
    # Mitigation looks for the service's recovery after the incident began, or a
    # service that flapped before it is credited with a recovery from an incident
    # that had not yet begun. Where it began is the investigation's to say, and
    # nothing else the agent is handed says it.
    the_incident_began = "2026-09-04T21:48:00Z"

    Scenario() \
        .given(
            an_incident_the_investigation_dated := _a_mitigating_incident_begun_at(
                the_incident_began
            )
        ) \
        .when(lambda: what_the_wait_is_handed(an_incident_the_investigation_dated,
                                              still_wanted, nobody)) \
        .then(_the_beginning_handed_over_is(the_incident_began))


@pytest.mark.unit
def test_the_rule_a_series_alert_names_is_handed_to_the_agent(
    still_wanted: MagicMock
) -> None:
    # The rule that paged is what the action is judged by, where the alert is
    # about a series: it defines what is acceptable for the service. The agent
    # cannot find it - nothing else it is handed says which rule fired.
    some_rule = "some-rule"

    Scenario() \
        .given(
            an_incident_paged_by_a_rule := _a_mitigating_incident_paged_by(
                some_rule, AlarmClaim.A_SERIES_CONDITION
            )
        ) \
        .when(lambda: what_the_wait_is_handed(an_incident_paged_by_a_rule, still_wanted,
                                              nobody)) \
        .then(_the_rule_handed_over_is(some_rule))


@pytest.mark.unit
def test_a_finding_hands_the_agent_no_rule_to_wait_on(
    still_wanted: MagicMock
) -> None:
    # A check that runs weekly resolves when it next runs, so waiting on its rule
    # would hold the incident open for days. A finding keeps the confirmation it
    # has: the store's receipt, or readings returning.
    some_check = "io-shop-cached-spend-totals-are-stale"

    Scenario() \
        .given(
            an_incident_a_check_found := _a_mitigating_incident_paged_by(
                some_check, AlarmClaim.ITS_OWN_FINDING
            )
        ) \
        .when(lambda: what_the_wait_is_handed(an_incident_a_check_found, still_wanted,
                                              nobody)) \
        .then(_the_rule_handed_over_is(None))


def _a_mitigating_incident_dated_at(onset: datetime) -> IncidentState:
    """A mitigating incident whose alert states when the incident began.

    The alert is the only thing that ever states one, and it states one only where
    it knows something no series carries - so this is the shape of an incident
    found by a reconciliation or by an absence rather than by a rule watching a
    graph.
    """
    state = a_mitigating_incident(proposing=an_action_with_an_undo_descriptor())

    return state.model_copy(
        update={"alert": state.alert.model_copy(update={"stated_onset": onset})}
    )


def _a_mitigating_incident_begun_at(minute: str) -> IncidentState:
    """A mitigating incident whose investigation dated it from `minute`."""
    state = a_mitigating_incident(proposing=an_action_with_an_undo_descriptor())

    return state.model_copy(update={"history": state.history.model_copy(update={
        "onset": EstablishedOnset(minute=minute, how_known=HowTheMinuteIsKnown.MEASURED)
    })})


def _a_mitigating_incident_paged_by(rule: str, claim: AlarmClaim) -> IncidentState:
    """A mitigating incident whose alert names the rule that fired."""
    state = a_mitigating_incident(proposing=an_action_with_an_undo_descriptor())

    return state.model_copy(
        update={"alert": state.alert.model_copy(update={"rule": rule, "claim": claim})}
    )


def _the_onset_handed_over_is(expected: datetime | None) -> Assertion[dict[str, Any]]:
    """What minute the wait was handed to judge the incident from.

    Read off what the wait is handed rather than from anything it decides,
    because handing it over is the whole of what the walk does with it - the
    judgement itself belongs to the agent.
    """
    def assertion(handed: dict[str, Any]) -> bool:
        handed_over = handed.get("onset")

        if handed_over != expected:
            raise AssertionError(
                f"Expected the wait to be handed onset [{expected}], and it was "
                f"handed [{handed_over}] - so the minute the incident was dated to "
                f"never reaches the wait that has to judge it."
            )

        return True

    return assertion


def _the_beginning_handed_over_is(expected: str | None) -> Assertion[dict[str, Any]]:
    """Which minute the wait was told the incident began in, or none."""
    def assertion(handed: dict[str, Any]) -> bool:
        handed_over = handed.get("incident_began")

        if handed_over != expected:
            raise AssertionError(
                f"Expected the wait to be handed incident_began [{expected}], and "
                f"it was handed [{handed_over}] - so a recovery can be dated before "
                f"the incident it ends began."
            )

        return True

    return assertion


def _the_rule_handed_over_is(expected: str | None) -> Assertion[dict[str, Any]]:
    """Which rule the wait was handed to judge the action by, or none."""
    def assertion(handed: dict[str, Any]) -> bool:
        handed_over = handed.get("rule")

        if handed_over != expected:
            raise AssertionError(
                f"Expected the wait to be handed rule [{expected}], and it was "
                f"handed [{handed_over}]."
            )

        return True

    return assertion


def _the_put_back_was_owed_on_the_claim(state: IncidentState,
                                        owe_a_put_back: MagicMock,
                                        because: str) -> Assertion[object]:
    """The claim on this incident's candidate was told once that its change is
    owed back, because of `because`."""
    def assertion(dont_care_result: object) -> bool:
        hypothesis_id = the_action_in_hand(state).hypothesis.id
        made = [(call.args, call.kwargs) for call in owe_a_put_back.call_args_list]
        wanted = [((state.incident_id,), {"hypothesis_id": hypothesis_id,
                                          "because": because})]
        if made != wanted:
            raise AssertionError(f"Expected the claim told once its change is owed back "
                                 f"because [{because}], got {made}.")

        return True

    return assertion


def _the_actions_announced(published: list[IncidentEvent]) -> list[ActionTaken]:
    return [event for event in published if isinstance(event, ActionTaken)]


def _the_actions_announced_were(how_many: int,
                                published: list[IncidentEvent]) -> Assertion[object]:
    def assertion(dont_care_result: object) -> bool:
        announced = _the_actions_announced(published)

        if len(announced) != how_many:
            raise AssertionError(
                f"Expected {how_many} action(s) announced, got {len(announced)}: "
                f"{announced}"
            )

        return True

    return assertion


def _the_action_was_announced_at(expected: datetime,
                                 published: list[IncidentEvent]) -> Assertion[object]:
    def assertion(dont_care_result: object) -> bool:
        at = [event.at for event in _the_actions_announced(published)]

        if at != [expected]:
            raise AssertionError(
                f"Expected one action announced at [{expected}], got announcements at {at}"
            )

        return True

    return assertion


def _what_was_kept_is_what_was_published(announced: list[ActionTaken],
                                         published: list[IncidentEvent]) -> Assertion[object]:
    def assertion(dont_care_result: object) -> bool:
        told = _the_actions_announced(published)

        if len(told) != 1 or announced != told:
            raise AssertionError(
                f"Expected the one announcement published kept for the walk, got "
                f"{announced} kept and {told} published."
            )

        return True

    return assertion


def _exactly_one_action_was_announced(candidate: Hypothesis,
                                      action: Action,
                                      published: list[IncidentEvent]
                                      ) -> Assertion[object]:
    def assertion(dont_care_result: object) -> bool:
        taken = _the_actions_announced(published)
        if len(taken) != 1:
            raise AssertionError(f"Expected one action announced, got {len(taken)}.")

        announced = taken[0]
        if (announced.hypothesis_id, announced.action_type) != (candidate.id,
                                                                action.action_type):
            raise AssertionError(
                f"Expected [{action.action_type}] for candidate [{candidate.id}], "
                f"got [{announced.action_type}] for [{announced.hypothesis_id}]."
            )

        return True

    return assertion


def _the_action_announced_was_for_candidate(number: int,
                                            published: list[IncidentEvent]
                                            ) -> Assertion[object]:
    def assertion(dont_care_result: object) -> bool:
        said = [event.candidate_number for event in _the_actions_announced(published)]
        if said != [number]:
            raise AssertionError(
                f"Expected the action announced for candidate {number}, and it was "
                f"announced for {said}."
            )

        return True

    return assertion


def _the_announced_action_moved_the_flag(*, expected: bool,
                                         published: list[IncidentEvent]
                                         ) -> Assertion[object]:
    def assertion(dont_care_result: object) -> bool:
        moved_to = [event.enabled for event in _the_actions_announced(published)]
        if moved_to != [expected]:
            raise AssertionError(
                f"Expected the flag to be announced as [{expected}], got {moved_to}."
            )

        return True

    return assertion


def _the_announced_action_held_it_to(expected: str,
                                     published: list[IncidentEvent]
                                     ) -> Assertion[object]:
    def assertion(dont_care_result: object) -> bool:
        held_to = [event.accelerator for event in _the_actions_announced(published)]
        if held_to != [expected]:
            raise AssertionError(
                f"Expected one action announced as holding the deployment to "
                f"[{expected}], got {held_to}."
            )

        return True

    return assertion


def _the_action_was_announced_as_a_dependency_of(expected: str | None,
                                                 published: list[IncidentEvent]
                                                 ) -> Assertion[object]:
    """Whose dependency the thing acted on was, as the announcement carries it.

    `None` is the ordinary incident and is asserted as firmly as a name: a
    clause said of every restart distinguishes nothing, and the line a
    responder reads under pressure would carry a sentence explaining the
    unremarkable.
    """
    def assertion(dont_care_result: object) -> bool:
        announced = [event.a_dependency_of for event in _the_actions_announced(published)]

        if announced != [expected]:
            raise AssertionError(
                f"Expected one action announced as a dependency of [{expected}], "
                f"got {announced}."
            )

        return True

    return assertion


def _nothing_was_raised() -> Assertion[Exception | None]:
    def assertion(error: Exception | None) -> bool:
        if error is not None:
            raise AssertionError(f"Expected the step to go on, it raised [{error!r}].")

        return True

    return assertion


def _nothing_was_logged(caplog: pytest.LogCaptureFixture) -> Assertion[object]:
    def assertion(dont_care_result: object) -> bool:
        said = [record.getMessage() for record in caplog.records]

        if said:
            raise AssertionError(f"Expected nothing logged, got {said}")

        return True

    return assertion
