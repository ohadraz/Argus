"""Handing the action the gate admitted to the Mitigator's attempt, and carrying
on with what it answers.

The node reports the verdict the attempt reached and never a status: where the
incident stands as a result is a conclusion drawn from it one place further
out, and drawing it here is how the same verdict came to mean two different
statuses in two places.

What the attempt does - planning, claiming, taking, recording, and picking up
an earlier worker's claim - is the Mitigator's, and tested in its own suite
(`mitigation_test/test_attempting.py`, `test_resuming.py`). What is the walk's
is said here: what the attempt is handed, the autonomy policy's answer asked
again, the walk's question bound to its incident, the incident's receipts -
and what the walk changes for each answer it can come back with.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import cast
from unittest.mock import MagicMock, create_autospec

import pytest
from argus_testkit import Assertion, Kept, Scenario, all_of, calling
from core.models import IncidentStatus
from core.replay import Recorder, ReplayEntry
from investigation_contract import EstablishedOnset
from mitigation import AttemptAnswer, AttemptFor, Course, HandedOver, Reached
from mitigation.autonomy import Admitted, admit
from mitigation_contract import (
    DEPLOYMENT_PLATFORM,
    FLAG_PROVIDER,
    Action,
    Platform,
    Refusal,
    RestartService,
    Verdict,
)
from orchestrator.walk.deltas import StateDelta
from orchestrator.walk.mitigating import mitigation_node, route_after_mitigation
from orchestrator.walk.routes import ESCALATED_ROUTE, FIXING_ROUTE, NEXT_CANDIDATE_ROUTE
from orchestrator.walk.state import Confirmed, Ending, Escalated, IncidentState

from orchestrator_test.framework.assertions import (
    it_was_handed_the_receipts_of,
    the_ending_reported_is,
    the_route_is,
    the_sentence_said_is,
    the_updates_carry,
)
from orchestrator_test.framework.builders import (
    a_mitigating_incident,
    a_mitigating_incident_dated_from,
    an_action_with_an_undo_descriptor,
    an_incident_in,
)

# A service other than the one that alerted, which nothing in the register
# vouches for - so the autonomy policy refuses an action aimed at it.
SOME_SERVICE_NOBODY_VOUCHED_FOR = "somebody-elses-service"
SOME_ONSET = datetime(2026, 9, 4, 21, 40, tzinfo=UTC)
SOME_MOMENT_IT_WAS_MADE = datetime(2026, 9, 4, 22, 16, tzinfo=UTC)
# What the wait judged of a change that did not help, in its words.
SOME_REASON_IT_DID_NOT_HELP = "the rule that fired was still firing when the time it allows ran out"
SOME_DETAIL = "the flag was put back and the service recovered"


@pytest.mark.unit
def test_the_attempt_is_handed_the_incident_s_candidate_and_action(
    attempts: MagicMock,
    still_wanted: MagicMock
) -> None:
    Scenario() \
        .given(
            calling(lambda: _the_attempt_answers(attempts, _a_verdict(Verdict.CONFIRMED))),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      attempts=attempts,
                                      still_wanted=still_wanted,
                                      recorder=_a_recorder_nobody_reads())) \
        .then(_the_attempt_was_for(_what_the_walk_knows_of(an_action_taking_incident,
                                                           incident_began=None),
                                   attempts))


@pytest.mark.unit
def test_the_attempt_is_handed_the_minute_the_incident_was_dated_from_and_how_it_is_known(
    attempts: MagicMock,
    still_wanted: MagicMock
) -> None:
    # What a resumed attempt asks the metrics to still reach back to, and what
    # the watch reads the service's calm from before. How the minute is known
    # goes with it, since only a measured one says a level moved.
    Scenario() \
        .given(
            calling(lambda: _the_attempt_answers(attempts, _a_verdict(Verdict.CONFIRMED))),
            a_dated_incident := a_mitigating_incident_dated_from(SOME_ONSET)
        ) \
        .when(lambda: mitigation_node(a_dated_incident,
                                      attempts=attempts,
                                      still_wanted=still_wanted,
                                      recorder=_a_recorder_nobody_reads())) \
        .then(_the_attempt_was_for(
            _what_the_walk_knows_of(a_dated_incident,
                                    incident_began=a_dated_incident.history.onset),
            attempts
        ))


@pytest.mark.unit
def test_the_attempt_is_handed_the_admission_the_autonomy_policy_gives(
    attempts: MagicMock,
    still_wanted: MagicMock
) -> None:
    # Asked again here rather than carried from the gate: an admission is never
    # in the walk's state, since a checkpoint is data and a proof that could be
    # read back from one could be written into one.
    Scenario() \
        .given(
            calling(lambda: _the_attempt_answers(attempts, _a_verdict(Verdict.CONFIRMED))),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      attempts=attempts,
                                      still_wanted=still_wanted,
                                      recorder=_a_recorder_nobody_reads())) \
        .then(_the_attempt_was_handed_the_admission_of(an_action_with_an_undo_descriptor(),
                                                       attempts))


@pytest.mark.unit
def test_the_attempt_is_handed_the_refusal_the_autonomy_policy_gives(
    attempts: MagicMock,
    still_wanted: MagicMock
) -> None:
    # The register narrowed while the walk was down: the policy refuses now,
    # and what a refusal does - nothing new, an earlier change still watched -
    # is the attempt's to decide.
    a_restart_out_of_reach = RestartService(service=SOME_SERVICE_NOBODY_VOUCHED_FOR)

    Scenario() \
        .given(
            calling(lambda: _the_attempt_answers(attempts, _handed_over(Course.REFUSED))),
            an_incident_whose_register_vouches_for_nothing := a_mitigating_incident(
                proposing=a_restart_out_of_reach, listing=[]
            )
        ) \
        .when(lambda: mitigation_node(an_incident_whose_register_vouches_for_nothing,
                                      attempts=attempts,
                                      still_wanted=still_wanted,
                                      recorder=_a_recorder_nobody_reads())) \
        .then(_the_attempt_was_handed_the_refusal(
            _the_refusal_for(an_incident_whose_register_vouches_for_nothing), attempts
        ))


@pytest.mark.unit
def test_the_attempt_asks_after_this_incident_when_it_asks_whether_it_is_still_wanted(
    attempts: MagicMock,
    still_wanted: MagicMock
) -> None:
    # Bound here because the attempt must not know which incident it acts for.
    Scenario() \
        .given(
            calling(lambda: _the_attempt_answers(attempts, _a_verdict(Verdict.CONFIRMED))),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      attempts=attempts,
                                      still_wanted=still_wanted,
                                      recorder=_a_recorder_nobody_reads())) \
        .then(_asking_the_attempt_s_question_asks_after(an_action_taking_incident,
                                                        attempts, still_wanted))


@pytest.mark.unit
def test_the_attempt_is_handed_the_incident_s_receipts(
    attempts: MagicMock,
    still_wanted: MagicMock
) -> None:
    receipts: Kept[ReplayEntry] = Kept()

    Scenario() \
        .given(
            calling(lambda: _the_attempt_answers(attempts, _a_verdict(Verdict.CONFIRMED))),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident, attempts=attempts,
                                      still_wanted=still_wanted, recorder=receipts.take)) \
        .then(it_was_handed_the_receipts_of(an_action_taking_incident,
                                            _the_attempts_asked(attempts), receipts))


@pytest.mark.unit
@pytest.mark.parametrize(("verdict", "ending"), [
    (Verdict.CONFIRMED, Confirmed()),
    (Verdict.ESCALATED, Escalated()),
    (Verdict.REFUTED, None),
    (Verdict.NOT_ATTEMPTED, None),
    (Verdict.PLATFORM_UNREACHABLE, None)
], ids=["confirmed", "escalated", "refuted", "not-attempted", "platform-unreachable"])
def test_a_verdict_reached_brings_the_walk_to_the_ending_it_brings(
    verdict: Verdict,
    ending: Ending | None,
    attempts: MagicMock,
    still_wanted: MagicMock
) -> None:
    # Two verdicts end the search: a change the service recovered after, and
    # one that settled nothing Argus can go on from. Every other leaves the walk
    # to its next candidate.
    Scenario() \
        .given(
            calling(lambda: _the_attempt_answers(attempts, _a_verdict(verdict))),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      attempts=attempts,
                                      still_wanted=still_wanted,
                                      recorder=_a_recorder_nobody_reads())) \
        .then(all_of(
            the_ending_reported_is(ending),
            the_updates_carry("ending", ending)
        ))


@pytest.mark.unit
def test_a_verdict_reached_tells_the_walk_why_it_did_not_help_and_when_it_was_made(
    attempts: MagicMock,
    still_wanted: MagicMock
) -> None:
    # Carried for the round that reads this attempt, which is told how it did
    # not help and nothing else about it.
    Scenario() \
        .given(
            calling(lambda: _the_attempt_answers(attempts, _a_verdict(
                Verdict.REFUTED, because=SOME_REASON_IT_DID_NOT_HELP,
                acted_at=SOME_MOMENT_IT_WAS_MADE
            ))),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      attempts=attempts,
                                      still_wanted=still_wanted,
                                      recorder=_a_recorder_nobody_reads())) \
        .then(all_of(
            the_updates_carry("action_because", SOME_REASON_IT_DID_NOT_HELP),
            the_updates_carry("acted_at", SOME_MOMENT_IT_WAS_MADE)
        ))


@pytest.mark.unit
def test_a_verdict_with_no_reason_and_no_change_says_so_outright(
    attempts: MagicMock,
    still_wanted: MagicMock
) -> None:
    # `None` told rather than left unset: a field a node leaves unset keeps
    # whatever an earlier round put there, and a later round would be told this
    # attempt failed the way, and was made at the moment, the last one was.
    Scenario() \
        .given(
            calling(lambda: _the_attempt_answers(attempts, _a_verdict(
                Verdict.NOT_ATTEMPTED, because=None, acted_at=None
            ))),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      attempts=attempts,
                                      still_wanted=still_wanted,
                                      recorder=_a_recorder_nobody_reads())) \
        .then(all_of(
            the_updates_carry("action_because", None),
            the_updates_carry("acted_at", None)
        ))


@pytest.mark.unit
def test_a_platform_the_attempt_found_unreachable_is_added_to_the_ones_the_walk_carries(
    attempts: MagicMock,
    still_wanted: MagicMock
) -> None:
    # Written down where it was learnt, since a verdict does not say which
    # platform failed to answer - and added, so a second platform failing does
    # not forget the first.
    Scenario() \
        .given(
            calling(lambda: _the_attempt_answers(attempts, _a_verdict(
                Verdict.PLATFORM_UNREACHABLE, unreachable=DEPLOYMENT_PLATFORM
            ))),
            an_incident_that_already_lost_a_platform := _with_unreachable(
                a_mitigating_incident(proposing=an_action_with_an_undo_descriptor()),
                FLAG_PROVIDER
            )
        ) \
        .when(lambda: mitigation_node(an_incident_that_already_lost_a_platform,
                                      attempts=attempts,
                                      still_wanted=still_wanted,
                                      recorder=_a_recorder_nobody_reads())) \
        .then(the_updates_carry("unreachable_platforms",
                                [FLAG_PROVIDER, DEPLOYMENT_PLATFORM]))


@pytest.mark.unit
def test_a_verdict_that_found_every_platform_answering_says_nothing_about_any(
    attempts: MagicMock,
    still_wanted: MagicMock
) -> None:
    # Unset rather than empty: a list written here would clear a platform an
    # earlier attempt found unreachable, and the walk would go back to trying
    # candidates it had passed over.
    Scenario() \
        .given(
            calling(lambda: _the_attempt_answers(attempts, _a_verdict(Verdict.REFUTED))),
            an_incident_that_already_lost_a_platform := _with_unreachable(
                a_mitigating_incident(proposing=an_action_with_an_undo_descriptor()),
                FLAG_PROVIDER
            )
        ) \
        .when(lambda: mitigation_node(an_incident_that_already_lost_a_platform,
                                      attempts=attempts,
                                      still_wanted=still_wanted,
                                      recorder=_a_recorder_nobody_reads())) \
        .then(_nothing_was_said_about_unreachable_platforms())


@pytest.mark.unit
def test_an_incident_handed_over_escalates_saying_why_and_nothing_else(
    attempts: MagicMock,
    still_wanted: MagicMock
) -> None:
    # Nothing was measured, or nothing can be: the walk is told the ending and
    # the reason, and no verdict's fields - there is none to carry.
    Scenario() \
        .given(
            calling(lambda: _the_attempt_answers(attempts, _handed_over(Course.ATTEMPTED))),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      attempts=attempts,
                                      still_wanted=still_wanted,
                                      recorder=_a_recorder_nobody_reads())) \
        .then(all_of(
            the_ending_reported_is(Escalated()),
            the_sentence_said_is(SOME_DETAIL),
            _the_updates_carry_only({"ending", "narration"})
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("course", "said_as"), [
    (Course.ATTEMPTED, "mitigation attempted"),
    (Course.RESUMED, "mitigation resumed"),
    (Course.REFUSED, "mitigation refused")
], ids=["attempted", "resumed", "refused"])
def test_the_step_says_what_it_did_by_the_course_the_attempt_took(
    course: Course,
    said_as: str,
    attempts: MagicMock,
    still_wanted: MagicMock
) -> None:
    Scenario() \
        .given(
            calling(lambda: _the_attempt_answers(attempts, _handed_over(course))),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      attempts=attempts,
                                      still_wanted=still_wanted,
                                      recorder=_a_recorder_nobody_reads())) \
        .then(_the_step_said_it_did(said_as))


@pytest.mark.unit
def test_a_step_with_no_action_to_act_on_escalates_without_attempting_anything(
    attempts: MagicMock,
    still_wanted: MagicMock
) -> None:
    # The gate escalates an unproposed action, so nothing should arrive here
    # without one; a step that indexed into `None` the day that stopped being
    # true would fail inside a state-changing step.
    Scenario() \
        .given(an_incident_with_nothing_proposed := a_mitigating_incident(proposing=None)) \
        .when(lambda: mitigation_node(an_incident_with_nothing_proposed,
                                      attempts=attempts,
                                      still_wanted=still_wanted,
                                      recorder=_a_recorder_nobody_reads())) \
        .then(all_of(
            the_ending_reported_is(Escalated()),
            the_sentence_said_is("no action reached the mitigation step"),
            _nothing_was_attempted(attempts)
        ))


@pytest.mark.unit
def test_an_action_that_stopped_the_symptom_goes_on_to_look_for_a_fix() -> None:
    # A mitigation that worked used to end the incident at the postmortem,
    # which meant the fault it exposed was never fixed - a flag left holding
    # back a bug nobody had written down.
    Scenario() \
        .given(a_mitigated_incident := an_incident_in(IncidentStatus.MITIGATED)) \
        .when(lambda: route_after_mitigation(a_mitigated_incident)) \
        .then(the_route_is(FIXING_ROUTE))


@pytest.mark.unit
def test_a_refuted_action_is_handed_to_the_walk() -> None:
    # A refuted action stays in `mitigating` - the same phase of the same
    # incident, with another explanation about to be tried. It asks the walk
    # whether there is one, and Code-Fix is what happens when there is not.
    Scenario() \
        .given(an_incident_being_mitigated := an_incident_in(IncidentStatus.MITIGATING)) \
        .when(lambda: route_after_mitigation(an_incident_being_mitigated)) \
        .then(the_route_is(NEXT_CANDIDATE_ROUTE))


@pytest.mark.unit
def test_an_action_that_could_not_be_answered_for_reaches_a_human() -> None:
    Scenario() \
        .given(an_escalated_incident := an_incident_in(IncidentStatus.ESCALATED)) \
        .when(lambda: route_after_mitigation(an_escalated_incident)) \
        .then(the_route_is(ESCALATED_ROUTE))


def _the_attempt_answers(attempts: MagicMock, answer: AttemptAnswer) -> None:
    attempts.attempt.return_value = answer


def _a_recorder_nobody_reads() -> MagicMock:
    """Where the incident's receipts go, in a case about something else."""
    return cast(MagicMock, create_autospec(Recorder, instance=True))


def _a_verdict(verdict: Verdict,
               *, because: str | None = None,
               acted_at: datetime | None = None,
               unreachable: Platform | None = None) -> Reached:
    return Reached(verdict=verdict, because=because, acted_at=acted_at,
                   unreachable=unreachable, course=Course.ATTEMPTED, detail=SOME_DETAIL)


def _handed_over(course: Course) -> HandedOver:
    return HandedOver(course=course, detail=SOME_DETAIL)


def _with_unreachable(state: IncidentState, platform: Platform) -> IncidentState:
    """`state`, its walk already carrying `platform` as one that does not
    answer."""
    return state.model_copy(update={"history": state.history.model_copy(update={
        "unreachable_platforms": [platform]
    })})


def _what_the_walk_knows_of(state: IncidentState, *,
                            incident_began: EstablishedOnset | None) -> AttemptFor:
    """The attempt `state` describes, dated from `incident_began`."""
    if state.action is None or state.cursor.hypothesis is None:
        raise AssertionError(f"Expected an incident with an action for a candidate, got "
                             f"[{state}].")

    return AttemptFor(incident_id=state.incident_id, alert=state.alert,
                      hypothesis=state.cursor.hypothesis,
                      action=state.action.proposed_action, incident_began=incident_began)


def _the_refusal_for(state: IncidentState) -> Refusal:
    """What the autonomy policy answers for `state`'s action, against its
    register - a refusal, which the case relies on."""
    if state.action is None:
        raise AssertionError(f"Expected an incident with an action, got [{state}].")

    refused = admit(state.action.proposed_action, alerting_service=state.alert.service,
                    dependencies=state.evidence.dependencies)
    if not isinstance(refused, Refusal):
        raise AssertionError(f"Expected the policy to refuse [{state.action}], it admitted it.")

    return refused


def _the_attempts_asked(attempts: MagicMock) -> MagicMock:
    return cast(MagicMock, attempts.attempt)


def _the_attempt_was_for(expected: AttemptFor, attempts: MagicMock) -> Assertion[StateDelta]:
    def assertion(dont_care_updates: StateDelta) -> bool:
        handed = [asked.args[0] for asked in attempts.attempt.call_args_list]
        if handed != [expected]:
            raise AssertionError(f"Expected one attempt for [{expected}], got {handed}.")

        return True

    return assertion


def _the_attempt_was_handed_the_admission_of(action: Action,
                                             attempts: MagicMock) -> Assertion[StateDelta]:
    def assertion(dont_care_updates: StateDelta) -> bool:
        if not attempts.attempt.called:
            raise AssertionError(f"Expected the admission of [{action}] handed over, "
                                 f"nothing was attempted.")

        handed = attempts.attempt.call_args.args[1]
        if not isinstance(handed, Admitted) or handed.action != action:
            raise AssertionError(
                f"Expected the attempt handed the admission of [{action}], it was handed "
                f"a [{type(handed).__name__}]: [{handed}]."
            )

        return True

    return assertion


def _the_attempt_was_handed_the_refusal(refusal: Refusal,
                                        attempts: MagicMock) -> Assertion[StateDelta]:
    def assertion(dont_care_updates: StateDelta) -> bool:
        if not attempts.attempt.called:
            raise AssertionError(f"Expected the refusal [{refusal}] handed over, nothing "
                                 f"was attempted.")

        handed = attempts.attempt.call_args.args[1]
        if handed != refusal:
            raise AssertionError(
                f"Expected the attempt handed the refusal [{refusal}], it was handed "
                f"[{handed}]."
            )

        return True

    return assertion


def _asking_the_attempt_s_question_asks_after(state: IncidentState,
                                              attempts: MagicMock,
                                              still_wanted: MagicMock
                                              ) -> Assertion[StateDelta]:
    """The question the attempt was handed, asked once, asks the walk's own
    after this incident and answers as it does."""
    def assertion(dont_care_updates: StateDelta) -> bool:
        if not attempts.attempt.called:
            raise AssertionError("Expected the attempt handed a question, nothing was "
                                 "attempted.")

        answered = attempts.attempt.call_args.kwargs["still_wanted"]()
        asked = [call.args for call in still_wanted.call_args_list]

        if asked != [(state.incident_id,)] or answered is not True:
            raise AssertionError(
                f"Expected the attempt's question to ask after [{state.incident_id}] once "
                f"and answer [True], it asked {asked} and answered [{answered}]."
            )

        return True

    return assertion


def _nothing_was_said_about_unreachable_platforms() -> Assertion[StateDelta]:
    def assertion(updates: StateDelta) -> bool:
        if "unreachable_platforms" in updates.model_fields_set:
            raise AssertionError(
                f"Expected the step to say nothing about unreachable platforms, it set "
                f"{updates.unreachable_platforms}."
            )

        return True

    return assertion


def _the_updates_carry_only(expected: set[str]) -> Assertion[StateDelta]:
    def assertion(updates: StateDelta) -> bool:
        if updates.model_fields_set != expected:
            raise AssertionError(
                f"Expected the updates to carry {sorted(expected)} alone, they carry "
                f"{sorted(updates.model_fields_set)}."
            )

        return True

    return assertion


def _the_step_said_it_did(expected: str) -> Assertion[StateDelta]:
    def assertion(updates: StateDelta) -> bool:
        did = updates.narration.action if updates.narration is not None else None
        if did != expected:
            raise AssertionError(f"Expected the step to say it did [{expected}], it said "
                                 f"[{did}].")

        return True

    return assertion


def _nothing_was_attempted(attempts: MagicMock) -> Assertion[StateDelta]:
    def assertion(dont_care_updates: StateDelta) -> bool:
        if attempts.attempt.called:
            raise AssertionError(f"Expected nothing attempted, the attempt was asked with "
                                 f"{attempts.attempt.call_args}.")

        return True

    return assertion
