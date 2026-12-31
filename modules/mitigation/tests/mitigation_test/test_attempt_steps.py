"""The steps of a mitigation attempt that the live attempt and a resumed one
both take, said on their own.

Both callers go on testing through them (`test_attempting.py`,
`test_resuming.py`), so what is said here is only what each step itself does:
what the verification wait is handed of the incident, what the claim is told
as the agent says its change was made or is owed back, or as a resumed attempt
learns of it, and what the change is announced as.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from functools import partial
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
from core.models import AlarmClaim
from investigation_contract import EstablishedOnset, Hypothesis
from mitigation import AttemptFor, AttemptLedger, IncidentWaitedOn
from mitigation.attempt_steps import (
    Announced,
    Announcement,
    the_change_was_made,
    the_claim_is_told_made,
    the_claim_is_told_nobody_can_say,
    the_put_back_is_owed,
    what_the_wait_is_handed,
)
from mitigation_contract import Action, ActionProgress, FlagUndo, PinToAccelerator, RestartService

from mitigation_test.framework.assertions import (
    the_actions_announced,
    the_claim_was_advanced_to,
)
from mitigation_test.framework.attempts import (
    DONT_CARE_FLAG,
    SOME_SERVICE,
    THE_SERVICE_THAT_ALERTED,
    a_determined_hypothesis,
    a_measured_onset,
    a_new_id,
    an_action_with_an_undo_descriptor,
    an_attempt_at,
    the_claim_cannot_be_written,
    the_claim_is_refused_for_a_lost_run,
    the_put_back_cannot_be_owed,
    the_put_back_is_refused_for_a_lost_run,
)
from mitigation_test.framework.builders import a_clock_frozen_at, an_action_setting

# What would put the change back, as the tier said it while it made it.
SOME_WAY_BACK = FlagUndo(flag=DONT_CARE_FLAG, was_enabled=True)
# The attempt's clock as it records the change made, and as it announces it
# after - two readings, in that order, as the announcement is dated.
SOME_MOMENT_IT_WAS_MADE = datetime(2026, 9, 4, 22, 15, 4, tzinfo=UTC)
SOME_MOMENT_IT_WAS_ANNOUNCED = SOME_MOMENT_IT_WAS_MADE + timedelta(milliseconds=3)
# The attempt's clock, in the cases about something else.
DONT_CARE_NOW = SOME_MOMENT_IT_WAS_MADE
# What the watch found that left a change owing its put-back, in its words.
SOME_FINDING = "the rule that fired was still firing when the time it allows ran out"
SOME_ACCELERATOR = "Tesla-V100-SXM2-16GB"
SOME_ONSET_THE_ALERT_STATED = datetime(2026, 9, 4, 21, 48, tzinfo=UTC)
# The number of a candidate a later round put forward - any but the first.
SOME_LATER_CANDIDATE_S_NUMBER = 3


@pytest.mark.unit
def test_the_change_is_put_on_the_claim_the_moment_the_agent_says_it_was_made(
    ledger: MagicMock
) -> None:
    # Before the wait, with what the tier said would put it back, on the row
    # this attempt claimed - so a worker that dies while the service is watched
    # leaves a change a withdrawal can undo and a write-up can call tried.
    Scenario() \
        .given(
            an_attempt := an_attempt_at(proposing=an_action_with_an_undo_descriptor())
        ) \
        .when(lambda: the_change_was_made(
            ledger=ledger,
            announcement=Announcement(),
            now=a_clock_frozen_at(DONT_CARE_NOW),
            undo_descriptor=SOME_WAY_BACK,
            incident_id=an_attempt.incident_id,
            hypothesis_id=an_attempt.hypothesis.id,
            candidate_number=an_attempt.hypothesis.number,
            action=an_attempt.action,
            alerting_service=an_attempt.alert.service
        )) \
        .then(
            the_claim_was_advanced_to(ActionProgress.PERFORMED, an_attempt.incident_id,
                                      an_attempt.hypothesis, ledger,
                                      undo_descriptor=SOME_WAY_BACK)
        )


@pytest.mark.unit
def test_a_change_that_could_not_be_put_on_the_claim_is_logged_and_left_for_the_attempt_to_tell(
    ledger: MagicMock,
    caplog: pytest.LogCaptureFixture
) -> None:
    # The change is made by now, and the wait is what judges it. Abandoning
    # the attempt over an early copy of the record would leave the world
    # changed and unmeasured - so the failed write is logged. Its line went with
    # it, so the attempt is left the very one, as one nobody was told.
    announcement = Announcement()

    Scenario() \
        .given(
            calling(lambda: caplog.set_level(logging.WARNING)),
            calling(lambda: the_claim_cannot_be_written(ledger)),
            an_attempt := an_attempt_at(proposing=an_action_with_an_undo_descriptor())
        ) \
        .when(lambda: the_change_was_made(
            ledger=ledger,
            announcement=announcement,
            now=a_clock_frozen_at(DONT_CARE_NOW),
            undo_descriptor=SOME_WAY_BACK,
            incident_id=an_attempt.incident_id,
            hypothesis_id=an_attempt.hypothesis.id,
            candidate_number=an_attempt.hypothesis.number,
            action=an_attempt.action,
            alerting_service=an_attempt.alert.service
        )) \
        .then(all_of(
            one_record_was_logged(caplog, "mitigation.attempt_steps", logging.WARNING,
                                  "the change could not be recorded as made before the wait"),
            _the_attempt_is_left_the_line_it_handed_over(announcement, ledger, told=False)
        ))


@pytest.mark.unit
def test_a_change_that_could_not_be_put_on_the_claim_of_a_lost_run_is_never_announced(
    ledger: MagicMock,
    caplog: pytest.LogCaptureFixture
) -> None:
    # The one write before the wait that is not an early copy of anything: it
    # says the run is another claim's now. It reaches the attempt that asked
    # for it, which stops there (`test_attempting.py`), rather than being
    # logged past - and a change nobody's walk will watch is left for nobody to
    # tell.
    announcement = Announcement()

    Scenario() \
        .given(
            calling(lambda: caplog.set_level(logging.WARNING)),
            calling(lambda: the_claim_is_refused_for_a_lost_run(ledger)),
            an_attempt := an_attempt_at(proposing=an_action_with_an_undo_descriptor())
        ) \
        .when(attempting(lambda: the_change_was_made(
            ledger=ledger,
            announcement=announcement,
            now=a_clock_frozen_at(DONT_CARE_NOW),
            undo_descriptor=SOME_WAY_BACK,
            incident_id=an_attempt.incident_id,
            hypothesis_id=an_attempt.hypothesis.id,
            candidate_number=an_attempt.hypothesis.number,
            action=an_attempt.action,
            alerting_service=an_attempt.alert.service
        ), even=RunLost)) \
        .then(all_of(
            an_error_was_raised(RunLost),
            _nothing_was_logged(caplog),
            _the_attempt_is_left_no_line(announcement)
        ))


@pytest.mark.unit
def test_the_change_made_is_put_on_the_claim_as_the_attempt_s_clock_read_before_its_line(
    ledger: MagicMock
) -> None:
    # The row says when the change was made, on the clock the attempt dates its
    # minutes by, and the line is dated by the reading after it - two readings
    # in that order, whatever they are written in, so the account a replay
    # compares is dated the same every time.
    announcement = Announcement()
    readings = iter([SOME_MOMENT_IT_WAS_MADE, SOME_MOMENT_IT_WAS_ANNOUNCED])

    Scenario() \
        .given(
            an_attempt := an_attempt_at(proposing=an_action_with_an_undo_descriptor())
        ) \
        .when(lambda: the_change_was_made(
            ledger=ledger,
            announcement=announcement,
            now=lambda: next(readings),
            undo_descriptor=SOME_WAY_BACK,
            incident_id=an_attempt.incident_id,
            hypothesis_id=an_attempt.hypothesis.id,
            candidate_number=an_attempt.hypothesis.number,
            action=an_attempt.action,
            alerting_service=an_attempt.alert.service
        )) \
        .then(all_of(
            the_claim_was_advanced_to(ActionProgress.PERFORMED, an_attempt.incident_id,
                                      an_attempt.hypothesis, ledger,
                                      undo_descriptor=SOME_WAY_BACK,
                                      performed_at=SOME_MOMENT_IT_WAS_MADE),
            _the_action_was_announced_at(SOME_MOMENT_IT_WAS_ANNOUNCED, ledger)
        ))


@pytest.mark.unit
def test_the_change_said_made_is_kept_for_the_attempt_that_asked_as_it_was_announced(
    ledger: MagicMock
) -> None:
    # The attempt dates itself by the announcement it keeps - the line a
    # reader is told the change by - so what it keeps is what the ledger wrote.
    announcement = Announcement()

    Scenario() \
        .given(
            an_attempt := an_attempt_at(proposing=an_action_with_an_undo_descriptor())
        ) \
        .when(lambda: the_change_was_made(
            ledger=ledger,
            announcement=announcement,
            now=a_clock_frozen_at(DONT_CARE_NOW),
            undo_descriptor=SOME_WAY_BACK,
            incident_id=an_attempt.incident_id,
            hypothesis_id=an_attempt.hypothesis.id,
            candidate_number=an_attempt.hypothesis.number,
            action=an_attempt.action,
            alerting_service=an_attempt.alert.service
        )) \
        .then(_the_attempt_is_left_the_line_it_handed_over(announcement, ledger, told=True))


@pytest.mark.unit
def test_a_change_owed_back_is_put_on_the_claim_with_what_the_watch_found(
    ledger: MagicMock
) -> None:
    # Before the put-back, on the row this attempt claimed: a worker that dies
    # putting it back leaves a claim saying the change is owed back and why.
    Scenario() \
        .given(
            an_attempt := an_attempt_at(proposing=an_action_with_an_undo_descriptor())
        ) \
        .when(lambda: the_put_back_is_owed(ledger, SOME_FINDING,
                                           incident_id=an_attempt.incident_id,
                                           hypothesis_id=an_attempt.hypothesis.id)) \
        .then(_the_put_back_was_owed_on_the_claim(an_attempt, ledger, SOME_FINDING))


@pytest.mark.unit
def test_a_put_back_that_could_not_be_put_on_the_claim_as_owed_is_logged_and_goes_on(
    ledger: MagicMock,
    caplog: pytest.LogCaptureFixture
) -> None:
    # The change made being recorded early is the reasoning here too: the
    # put-back is what the refutation is owed, and abandoning it over an early
    # copy would leave a refuted change standing - so the failed write is
    # logged, and nothing is raised to stop the put-back that follows.
    Scenario() \
        .given(
            calling(lambda: caplog.set_level(logging.WARNING)),
            calling(lambda: the_put_back_cannot_be_owed(ledger)),
            an_attempt := an_attempt_at(proposing=an_action_with_an_undo_descriptor())
        ) \
        .when(attempting(lambda: the_put_back_is_owed(
            ledger, SOME_FINDING,
            incident_id=an_attempt.incident_id,
            hypothesis_id=an_attempt.hypothesis.id
        ))) \
        .then(all_of(
            _nothing_was_raised(),
            one_record_was_logged(caplog, "mitigation.attempt_steps", logging.WARNING,
                                  "the put-back could not be recorded as owed before it was "
                                  "attempted")
        ))


@pytest.mark.unit
def test_a_put_back_that_could_not_be_put_on_the_claim_of_a_lost_run_is_raised_to_its_attempt(
    ledger: MagicMock,
    caplog: pytest.LogCaptureFixture
) -> None:
    # The run is another claim's now: the put-back is that walk's to make or
    # not. The refusal reaches the attempt that asked, which stops there
    # (`test_attempting.py`), rather than being logged past.
    Scenario() \
        .given(
            calling(lambda: caplog.set_level(logging.WARNING)),
            calling(lambda: the_put_back_is_refused_for_a_lost_run(ledger)),
            an_attempt := an_attempt_at(proposing=an_action_with_an_undo_descriptor())
        ) \
        .when(attempting(lambda: the_put_back_is_owed(
            ledger, SOME_FINDING,
            incident_id=an_attempt.incident_id,
            hypothesis_id=an_attempt.hypothesis.id
        ), even=RunLost)) \
        .then(all_of(
            an_error_was_raised(RunLost),
            _nothing_was_logged(caplog)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("the_claim_is_told", "to"), [
    pytest.param(partial(the_claim_is_told_made, undo_descriptor=None, performed_at=None,
                         acted_at=DONT_CARE_NOW),
                 ActionProgress.PERFORMED, id="made"),
    pytest.param(partial(the_claim_is_told_nobody_can_say, undo_descriptor=None),
                 ActionProgress.UNKNOWN, id="nobody-can-say")
])
def test_a_resumed_claim_that_could_not_be_moved_on_is_logged_and_the_attempt_goes_on(
    the_claim_is_told: Callable[[AttemptFor, AttemptLedger], object],
    to: ActionProgress,
    ledger: MagicMock,
    caplog: pytest.LogCaptureFixture
) -> None:
    # What a resumed attempt learnt of a claim is put on it so the next walk
    # to find it reads the answer rather than asking again. A write that fails
    # loses only that: the attempt carries on from what it learnt, so the
    # failure is logged - with whose claim it was and how far it was to be
    # moved on - and nothing is raised to stop it.
    Scenario() \
        .given(
            calling(lambda: caplog.set_level(logging.WARNING)),
            calling(lambda: the_claim_cannot_be_written(ledger)),
            an_attempt_picked_up := an_attempt_at(
                proposing=an_action_with_an_undo_descriptor()
            )
        ) \
        .when(attempting(lambda: the_claim_is_told(an_attempt_picked_up, ledger))) \
        .then(all_of(
            _nothing_was_raised(),
            one_record_was_logged(caplog, "mitigation.attempt_steps", logging.WARNING,
                                  "a resumed claim could not be moved on",
                                  values={"hypothesis_id": an_attempt_picked_up.hypothesis.id,
                                          "progress_not_recorded": to},
                                  failure=RuntimeError)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("the_estate_says_when", [SOME_MOMENT_IT_WAS_MADE, None],
                         ids=["when-it-says", "at-no-moment"])
def test_a_claim_found_made_is_told_so_with_a_line_dated_by_the_nearest_moment_there_is(
    the_estate_says_when: datetime | None,
    ledger: MagicMock
) -> None:
    # A claim nobody moved on has no line, so it gets both, in the one write.
    # The row keeps what the estate says, no moment included; the line has to
    # stand somewhere in the account, and stands where its attempt places it.
    where_the_attempt_places_it = SOME_MOMENT_IT_WAS_ANNOUNCED

    Scenario() \
        .given(
            an_attempt := an_attempt_at(proposing=an_action_with_an_undo_descriptor())
        ) \
        .when(lambda: the_claim_is_told_made(an_attempt, ledger,
                                             undo_descriptor=SOME_WAY_BACK,
                                             performed_at=the_estate_says_when,
                                             acted_at=where_the_attempt_places_it)) \
        .then(all_of(
            _the_claim_was_told_it_was_made_at(the_estate_says_when, ledger),
            _the_action_was_announced_at(where_the_attempt_places_it, ledger),
            _what_is_left_to_tell_is_nothing()
        ))


@pytest.mark.unit
def test_a_claim_found_made_that_could_not_be_told_so_leaves_its_line_to_be_told(
    ledger: MagicMock
) -> None:
    Scenario() \
        .given(
            calling(lambda: the_claim_cannot_be_written(ledger)),
            an_attempt := an_attempt_at(proposing=an_action_with_an_undo_descriptor())
        ) \
        .when(lambda: the_claim_is_told_made(an_attempt, ledger,
                                             undo_descriptor=SOME_WAY_BACK,
                                             performed_at=None, acted_at=DONT_CARE_NOW)) \
        .then(_what_is_left_to_tell_is_the_line_handed_over(ledger))


@pytest.mark.unit
def test_the_attempt_says_what_action_it_took_and_for_which_candidate(
    ledger: MagicMock
) -> None:
    # The one moment production state changes. An account that omitted it
    # would describe an investigation rather than an intervention.
    some_candidate = a_determined_hypothesis(a_new_id())
    the_action = an_action_with_an_undo_descriptor()

    Scenario() \
        .given(
            an_attempt := an_attempt_at(proposing=the_action, about=some_candidate)
        ) \
        .when(lambda: the_change_was_made(
            ledger=ledger,
            announcement=Announcement(),
            now=a_clock_frozen_at(DONT_CARE_NOW),
            undo_descriptor=SOME_WAY_BACK,
            incident_id=an_attempt.incident_id,
            hypothesis_id=an_attempt.hypothesis.id,
            candidate_number=an_attempt.hypothesis.number,
            action=an_attempt.action,
            alerting_service=an_attempt.alert.service
        )) \
        .then(_exactly_one_action_was_announced(some_candidate, the_action, ledger))


@pytest.mark.unit
def test_the_action_announced_says_the_number_of_the_candidate_it_was_for(
    ledger: MagicMock
) -> None:
    # The number every telling says the candidate by. The move to mitigating
    # names no candidate, so this line is where a reader learns which cause the
    # action answered - and a reader told nothing takes it for the leader's.
    a_later_rounds_candidate = a_determined_hypothesis(a_new_id()).model_copy(
        update={"number": SOME_LATER_CANDIDATE_S_NUMBER})

    Scenario() \
        .given(
            an_attempt := an_attempt_at(proposing=an_action_with_an_undo_descriptor(),
                                        about=a_later_rounds_candidate)
        ) \
        .when(lambda: the_change_was_made(
            ledger=ledger,
            announcement=Announcement(),
            now=a_clock_frozen_at(DONT_CARE_NOW),
            undo_descriptor=SOME_WAY_BACK,
            incident_id=an_attempt.incident_id,
            hypothesis_id=an_attempt.hypothesis.id,
            candidate_number=an_attempt.hypothesis.number,
            action=an_attempt.action,
            alerting_service=an_attempt.alert.service
        )) \
        .then(_the_action_announced_was_for_candidate(SOME_LATER_CANDIDATE_S_NUMBER, ledger))


@pytest.mark.unit
def test_the_attempt_says_which_way_it_moved_the_flag(
    ledger: MagicMock
) -> None:
    # "A flag was changed" is the half of the sentence nobody can act on.
    # Whether the service is now running with the feature on or off is the
    # whole point of the change.
    the_action = an_action_with_an_undo_descriptor()

    Scenario() \
        .given(
            an_attempt := an_attempt_at(proposing=the_action)
        ) \
        .when(lambda: the_change_was_made(
            ledger=ledger,
            announcement=Announcement(),
            now=a_clock_frozen_at(DONT_CARE_NOW),
            undo_descriptor=SOME_WAY_BACK,
            incident_id=an_attempt.incident_id,
            hypothesis_id=an_attempt.hypothesis.id,
            candidate_number=an_attempt.hypothesis.number,
            action=an_attempt.action,
            alerting_service=an_attempt.alert.service
        )) \
        .then(_the_announced_action_moved_the_flag(expected=the_action.enabled,
                                                   ledger=ledger))


@pytest.mark.unit
def test_the_attempt_says_which_card_it_held_the_deployment_to(
    ledger: MagicMock
) -> None:
    # "The deployment was held to a card" is the half a reader cannot check.
    # Which card is the half they hold against the placement recorded at the
    # onset, and the action is the only thing that knows it.
    Scenario() \
        .given(
            a_pinning_attempt := an_attempt_at(
                proposing=PinToAccelerator(
                    service=SOME_SERVICE, accelerator=SOME_ACCELERATOR
                )
            )
        ) \
        .when(lambda: the_change_was_made(
            ledger=ledger,
            announcement=Announcement(),
            now=a_clock_frozen_at(DONT_CARE_NOW),
            undo_descriptor=None,
            incident_id=a_pinning_attempt.incident_id,
            hypothesis_id=a_pinning_attempt.hypothesis.id,
            candidate_number=a_pinning_attempt.hypothesis.number,
            action=a_pinning_attempt.action,
            alerting_service=a_pinning_attempt.alert.service
        )) \
        .then(_the_announced_action_held_it_to(SOME_ACCELERATOR, ledger))


@pytest.mark.unit
def test_an_action_aimed_at_a_dependency_is_announced_as_one(
    ledger: MagicMock
) -> None:
    # Argus restarted something it was never paged about, and the account has
    # to carry the reason it was allowed to. The attempt is the only party that
    # holds both halves - the service that alerted and the service the action
    # is addressed to - so it is the only one that can say it.
    a_dependency_of_the_alerting_service = "kuki-pricing"

    Scenario() \
        .given(
            an_attempt_acting_elsewhere := an_attempt_at(
                proposing=RestartService(service=a_dependency_of_the_alerting_service)
            )
        ) \
        .when(lambda: the_change_was_made(
            ledger=ledger,
            announcement=Announcement(),
            now=a_clock_frozen_at(DONT_CARE_NOW),
            undo_descriptor=None,
            incident_id=an_attempt_acting_elsewhere.incident_id,
            hypothesis_id=an_attempt_acting_elsewhere.hypothesis.id,
            candidate_number=an_attempt_acting_elsewhere.hypothesis.number,
            action=an_attempt_acting_elsewhere.action,
            alerting_service=an_attempt_acting_elsewhere.alert.service
        )) \
        .then(_the_action_was_announced_as_a_dependency_of(
            an_attempt_acting_elsewhere.alert.service, ledger
        ))


@pytest.mark.unit
def test_an_action_on_the_service_that_alerted_is_announced_as_nobodys_dependency(
    ledger: MagicMock
) -> None:
    # The ordinary incident, and the one that has to stay silent. Argus has
    # been restarting the service it was paged about since before there was a
    # register, and nothing about that needs explaining.
    Scenario() \
        .given(
            an_attempt_on_the_alerting_service := an_attempt_at(
                proposing=RestartService(service=THE_SERVICE_THAT_ALERTED)
            )
        ) \
        .when(lambda: the_change_was_made(
            ledger=ledger,
            announcement=Announcement(),
            now=a_clock_frozen_at(DONT_CARE_NOW),
            undo_descriptor=None,
            incident_id=an_attempt_on_the_alerting_service.incident_id,
            hypothesis_id=an_attempt_on_the_alerting_service.hypothesis.id,
            candidate_number=an_attempt_on_the_alerting_service.hypothesis.number,
            action=an_attempt_on_the_alerting_service.action,
            alerting_service=an_attempt_on_the_alerting_service.alert.service
        )) \
        .then(_the_action_was_announced_as_a_dependency_of(None, ledger))


@pytest.mark.unit
@pytest.mark.parametrize("whose", [
    pytest.param(THE_SERVICE_THAT_ALERTED, id="the-alerting-service-s"),
    # Proposed before a flag's service was recorded.
    pytest.param(None, id="nobody-said-whose")
])
def test_a_flag_reverted_is_announced_as_nobodys_dependency(
    whose: str | None,
    ledger: MagicMock
) -> None:
    # Whose the flag is, and not what it is called. Its subject is the flag's own
    # name, which is never the service that alerted - so anything deciding this by
    # comparing the two announces every revert Argus makes as acting on a
    # dependency, and the clause that was meant to mark the unusual incident marks
    # the commonest one instead.
    Scenario() \
        .given(
            an_attempt_reverting_a_flag := an_attempt_at(
                proposing=an_action_setting(DONT_CARE_FLAG, enabled=False, service=whose)
            )
        ) \
        .when(lambda: the_change_was_made(
            ledger=ledger,
            announcement=Announcement(),
            now=a_clock_frozen_at(DONT_CARE_NOW),
            undo_descriptor=SOME_WAY_BACK,
            incident_id=an_attempt_reverting_a_flag.incident_id,
            hypothesis_id=an_attempt_reverting_a_flag.hypothesis.id,
            candidate_number=an_attempt_reverting_a_flag.hypothesis.number,
            action=an_attempt_reverting_a_flag.action,
            alerting_service=an_attempt_reverting_a_flag.alert.service
        )) \
        .then(_the_action_was_announced_as_a_dependency_of(None, ledger))


@pytest.mark.unit
def test_the_minute_the_alert_dated_the_incident_to_reaches_the_agent(
    still_wanted: MagicMock
) -> None:
    # Mitigation judges an incident whose minutes were never published by whether
    # readings come back rather than by whether a level does, and the minute it
    # asks that about is the one the alert dated the incident to. The agent cannot
    # derive it - nothing it is handed says when the incident began - so an
    # attempt that keeps the minute to itself leaves the judgement keyed on `None`
    # and the blind case silently judged on levels it does not have.
    Scenario() \
        .given(
            an_attempt_its_alert_dated := _an_attempt_dated_at(SOME_ONSET_THE_ALERT_STATED)
        ) \
        .when(lambda: what_the_wait_is_handed(an_attempt_its_alert_dated, still_wanted)) \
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
            an_attempt_nothing_dated := an_attempt_at(
                proposing=an_action_with_an_undo_descriptor()
            )
        ) \
        .when(lambda: what_the_wait_is_handed(an_attempt_nothing_dated, still_wanted)) \
        .then(_the_onset_handed_over_is(None))


@pytest.mark.unit
def test_the_minute_the_investigation_dated_the_incident_from_reaches_the_agent(
    still_wanted: MagicMock
) -> None:
    # Mitigation looks for the service's recovery after the incident began, or a
    # service that flapped before it is credited with a recovery from an incident
    # that had not yet begun. Where it began, and how that is known, are the
    # investigation's to say, and nothing else the agent is handed says either.
    the_incident_began = a_measured_onset(datetime(2026, 9, 4, 21, 48, tzinfo=UTC))

    Scenario() \
        .given(
            an_attempt_the_investigation_dated := _an_attempt_begun_at(the_incident_began)
        ) \
        .when(lambda: what_the_wait_is_handed(an_attempt_the_investigation_dated, still_wanted)) \
        .then(_the_beginning_handed_over_is(the_incident_began))


@pytest.mark.unit
def test_the_service_the_alert_is_about_is_handed_to_the_agent(
    still_wanted: MagicMock
) -> None:
    # An action can be on a dependency, and what it is judged by is whether the
    # service the incident is on came back - so the alert's service, and never
    # the one acted on.
    some_alerts_service = "shuki-service"

    Scenario() \
        .given(
            an_attempt_on_another_service := _an_attempt_alerted_about(some_alerts_service)
        ) \
        .when(lambda: what_the_wait_is_handed(an_attempt_on_another_service, still_wanted)) \
        .then(_the_service_handed_over_is(some_alerts_service))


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
            an_attempt_paged_by_a_rule := _an_attempt_paged_by(
                some_rule, AlarmClaim.A_SERIES_CONDITION
            )
        ) \
        .when(lambda: what_the_wait_is_handed(an_attempt_paged_by_a_rule, still_wanted)) \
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
            an_attempt_a_check_found := _an_attempt_paged_by(
                some_check, AlarmClaim.ITS_OWN_FINDING
            )
        ) \
        .when(lambda: what_the_wait_is_handed(an_attempt_a_check_found, still_wanted)) \
        .then(_the_rule_handed_over_is(None))


def _an_attempt_dated_at(onset: datetime) -> AttemptFor:
    """An attempt for an incident whose alert states when the incident began.

    The alert is the only thing that ever states one, and it states one only where
    it knows something no series carries - so this is the shape of an incident
    found by a reconciliation or by an absence rather than by a rule watching a
    graph.
    """
    attempt = an_attempt_at(proposing=an_action_with_an_undo_descriptor())

    return replace(attempt, alert=attempt.alert.model_copy(update={"stated_onset": onset}))


def _an_attempt_begun_at(onset: EstablishedOnset) -> AttemptFor:
    """An attempt for an incident the investigation dated from `onset`."""
    return replace(an_attempt_at(proposing=an_action_with_an_undo_descriptor()),
                   incident_began=onset)


def _an_attempt_alerted_about(service: str) -> AttemptFor:
    """An attempt whose alert is about `service`, whatever its action is on."""
    attempt = an_attempt_at(proposing=an_action_with_an_undo_descriptor())

    return replace(attempt, alert=attempt.alert.model_copy(update={"service": service}))


def _an_attempt_paged_by(rule: str, claim: AlarmClaim) -> AttemptFor:
    """An attempt for an incident whose alert names the rule that fired."""
    attempt = an_attempt_at(proposing=an_action_with_an_undo_descriptor())

    return replace(attempt,
                   alert=attempt.alert.model_copy(update={"rule": rule, "claim": claim}))


def _the_onset_handed_over_is(expected: datetime | None) -> Assertion[IncidentWaitedOn]:
    """What minute the wait was handed to judge the incident from.

    Read off what the wait is handed rather than from anything it decides,
    because handing it over is the whole of what the attempt does with it - the
    judgement itself belongs to the agent.
    """
    def assertion(waiting_on: IncidentWaitedOn) -> bool:
        handed_over = waiting_on.onset

        if handed_over != expected:
            raise AssertionError(
                f"Expected the wait to be handed onset [{expected}], and it was "
                f"handed [{handed_over}] - so the minute the incident was dated to "
                f"never reaches the wait that has to judge it."
            )

        return True

    return assertion


def _the_beginning_handed_over_is(expected: EstablishedOnset | None) -> Assertion[IncidentWaitedOn]:
    """Which minute the wait was told the incident began in, or none."""
    def assertion(waiting_on: IncidentWaitedOn) -> bool:
        handed_over = waiting_on.incident_began

        if handed_over != expected:
            raise AssertionError(
                f"Expected the wait to be handed incident_began [{expected}], and "
                f"it was handed [{handed_over}] - so a recovery can be dated before "
                f"the incident it ends began."
            )

        return True

    return assertion


def _the_service_handed_over_is(expected: str) -> Assertion[IncidentWaitedOn]:
    """Which service's metrics the wait was handed to judge the action by."""
    def assertion(waiting_on: IncidentWaitedOn) -> bool:
        if waiting_on.service != expected:
            raise AssertionError(
                f"Expected the wait to be handed service [{expected}], got "
                f"[{waiting_on.service}]."
            )

        return True

    return assertion


def _the_rule_handed_over_is(expected: str | None) -> Assertion[IncidentWaitedOn]:
    """Which rule the wait was handed to judge the action by, or none."""
    def assertion(waiting_on: IncidentWaitedOn) -> bool:
        handed_over = waiting_on.rule

        if handed_over != expected:
            raise AssertionError(
                f"Expected the wait to be handed rule [{expected}], and it was "
                f"handed [{handed_over}]."
            )

        return True

    return assertion


def _the_put_back_was_owed_on_the_claim(attempt: AttemptFor,
                                        ledger: MagicMock,
                                        because: str) -> Assertion[object]:
    """The claim on this attempt's candidate was told once that its change is
    owed back, because of `because`."""
    def assertion(dont_care_result: object) -> bool:
        made = [(call.args, call.kwargs) for call in ledger.owe_a_put_back.call_args_list]
        wanted = [((attempt.incident_id,), {"hypothesis_id": attempt.hypothesis.id,
                                            "because": because})]
        if made != wanted:
            raise AssertionError(f"Expected the claim told once its change is owed back "
                                 f"because [{because}], got {made}.")

        return True

    return assertion


def _the_action_was_announced_at(expected: datetime,
                                 ledger: MagicMock) -> Assertion[object]:
    def assertion(dont_care_result: object) -> bool:
        at = [event.at for event in the_actions_announced(ledger)]

        if at != [expected]:
            raise AssertionError(
                f"Expected one action announced at [{expected}], got announcements at {at}."
            )

        return True

    return assertion


def _the_attempt_is_left_the_line_it_handed_over(announcement: Announcement,
                                                 ledger: MagicMock,
                                                 *,
                                                 told: bool) -> Assertion[object]:
    """The very line the ledger was handed, and whether the account has it."""
    def assertion(dont_care_result: object) -> bool:
        expected = [Announced(line=line, told=told) for line in the_actions_announced(ledger)]

        if len(expected) != 1 or [announcement.left] != expected:
            raise AssertionError(
                f"Expected the attempt left the one line it handed over, {expected}, got "
                f"{announcement}."
            )

        return True

    return assertion


def _the_attempt_is_left_no_line(announcement: Announcement) -> Assertion[object]:
    def assertion(dont_care_result: object) -> bool:
        if announcement.left is not None:
            raise AssertionError(f"Expected the attempt left no line, got {announcement}.")

        return True

    return assertion


def _the_claim_was_told_it_was_made_at(expected: datetime | None,
                                       ledger: MagicMock) -> Assertion[object]:
    """Told outright: `None` is a change made at no moment the estate gives."""
    def assertion(dont_care_result: object) -> bool:
        told = [call.kwargs["performed_at"] for call in ledger.mark_performed.call_args_list]

        if told != [expected]:
            raise AssertionError(
                f"Expected the claim told once that it was made at [{expected}], got {told}."
            )

        return True

    return assertion


def _what_is_left_to_tell_is_nothing() -> Assertion[Announced]:
    def assertion(announced: Announced) -> bool:
        if announced.untold is not None:
            raise AssertionError(f"Expected nothing left to tell, got [{announced.untold}].")

        return True

    return assertion


def _what_is_left_to_tell_is_the_line_handed_over(ledger: MagicMock) -> Assertion[Announced]:
    def assertion(announced: Announced) -> bool:
        handed_over = the_actions_announced(ledger)

        if [announced.untold] != handed_over:
            raise AssertionError(
                f"Expected the line the ledger could not write left to tell, {handed_over}, "
                f"got [{announced.untold}]."
            )

        return True

    return assertion


def _exactly_one_action_was_announced(candidate: Hypothesis,
                                      action: Action,
                                      ledger: MagicMock
                                      ) -> Assertion[object]:
    def assertion(dont_care_result: object) -> bool:
        taken = the_actions_announced(ledger)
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
                                            ledger: MagicMock
                                            ) -> Assertion[object]:
    def assertion(dont_care_result: object) -> bool:
        said = [event.candidate_number for event in the_actions_announced(ledger)]
        if said != [number]:
            raise AssertionError(
                f"Expected the action announced for candidate {number}, and it was "
                f"announced for {said}."
            )

        return True

    return assertion


def _the_announced_action_moved_the_flag(*, expected: bool,
                                         ledger: MagicMock
                                         ) -> Assertion[object]:
    def assertion(dont_care_result: object) -> bool:
        moved_to = [event.enabled for event in the_actions_announced(ledger)]
        if moved_to != [expected]:
            raise AssertionError(
                f"Expected the flag to be announced as [{expected}], got {moved_to}."
            )

        return True

    return assertion


def _the_announced_action_held_it_to(expected: str,
                                     ledger: MagicMock
                                     ) -> Assertion[object]:
    def assertion(dont_care_result: object) -> bool:
        held_to = [event.accelerator for event in the_actions_announced(ledger)]
        if held_to != [expected]:
            raise AssertionError(
                f"Expected one action announced as holding the deployment to "
                f"[{expected}], got {held_to}."
            )

        return True

    return assertion


def _the_action_was_announced_as_a_dependency_of(expected: str | None,
                                                 ledger: MagicMock
                                                 ) -> Assertion[object]:
    """Whose dependency the thing acted on was, as the announcement carries it.

    `None` is the ordinary incident and is asserted as firmly as a name: a
    clause said of every restart distinguishes nothing, and the line a
    responder reads under pressure would carry a sentence explaining the
    unremarkable.
    """
    def assertion(dont_care_result: object) -> bool:
        announced = [event.a_dependency_of for event in the_actions_announced(ledger)]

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
            raise AssertionError(f"Expected nothing logged, got {said}.")

        return True

    return assertion
