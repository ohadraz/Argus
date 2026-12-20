"""Picking up the attempt of a worker that died inside the mitigation node.

The claim on an action is written before the action and outlives the worker that
wrote it, so a walk refused the claim is a walk that has been resumed inside the
node - and what it does next depends on how far the row says the earlier attempt
got: an outcome on file is reported; a claim and nothing more is asked of the
estate, on its own plan, whether its change was made, and carried on from
whatever that finds; a change told as made is asked whether it is still Argus's
and watched; one owed back is put back; one nobody could account for is handed
over.

Each case hands the resume what the node hands it: the claim the node read, the
collaborators it was handed, the autonomy policy's answer for the action, and
this walk's own plan or the refusal of it.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any
from unittest.mock import MagicMock

import pytest
from argus_testkit import (
    Assertion,
    Kept,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    calling,
)
from core import RunLost, utc_now
from core.autonomy import Admitted, admit
from core.events import ActionTaken, IncidentEvent, MitigationResumed, Publisher, nobody
from core.models import (
    Action,
    ActionProgress,
    Actor,
    AlarmClaim,
    ChangeFound,
    DiscardCacheEntries,
    EstablishedOnset,
    FlagUndo,
    HowTheMinuteIsKnown,
    Hypothesis,
    Made,
    NotMade,
    Outcome,
    PinAutoscaler,
    PinToAccelerator,
    Planned,
    Refusal,
    RestartService,
    RevertFeatureFlag,
    RollBackDeployment,
    ScaleOut,
    UndoDescriptor,
    Undone,
    UnreadVerdict,
    Verdict,
    why_it_was_refused,
)
from core.replay import Recorder, Replay, ReplayEntry
from core.replay import nobody as records_nothing
from incident_record import IsStillWanted
from mitigation import ChangeMade, NobodyCanSay, Performed
from orchestrator.walk import ports
from orchestrator.walk.attempting import AttemptCollaborators
from orchestrator.walk.deltas import StateDelta
from orchestrator.walk.resuming import the_earlier_attempt_resumed
from orchestrator.walk.state import (
    ActionInFlight,
    Confirmed,
    Escalated,
    IncidentState,
    the_action_in_hand,
)

from orchestrator_test.framework.assertions import (
    happened_in_order,
    it_was_handed_the_receipts_of,
    it_was_taken_as_the_admission_of,
    no_action_row_was_completed,
    no_action_was_announced,
    no_verdict_was_written,
    nothing_was_completed,
    nothing_was_read_of_the_estate,
    the_action_row_records_the_outcome,
    the_action_row_records_the_way_back,
    the_action_row_records_whether_it_was_performed,
    the_action_row_records_whether_what_it_left_is_known,
    the_action_was_dated_from,
    the_action_was_not_taken,
    the_action_was_taken_on,
    the_agents_invoked_were,
    the_candidate_was_left_untested_because,
    the_candidate_was_tested_and_settled,
    the_claim_was_advanced_to,
    the_ending_reported_is,
    the_incident_was_escalated,
    the_sentence_said_is,
    the_verdict_s_line_says_why_it_was_not_performed,
    the_walk_carries_no_moment_of_change,
    the_walk_goes_on,
    the_walk_says,
)
from orchestrator_test.framework.builders import (
    A_NEWER_CLAIM_HOLDS_THE_RUN,
    DONT_CARE_FLAG,
    SOME_APPLICATION,
    SOME_MOMENT_THE_CLAIM_WAS_WRITTEN,
    SOME_MOMENT_THE_PLAN_WAS_READ,
    SOME_NOW,
    SOME_RECENT_ONSET,
    THE_ACTION_AN_EARLIER_ATTEMPT_CLAIMED,
    THE_METRICS_KEPT,
    THE_WAY_BACK_THE_ROW_KEPT,
    Acting,
    a_candidate_blaming,
    a_determined_hypothesis,
    a_mitigating_incident,
    a_plan_of,
    a_plan_refused_as,
    a_random_id,
    a_resumed_incident,
    an_action_with_an_undo_descriptor,
    an_advance_nobody_checks,
    an_agent_whose_answer_was_lost,
    an_earlier_attempt_s_claim,
    an_outcome,
    an_owing_nobody_checks,
    mocked,
    nobody_wants_it_any_more,
    noting_when_it_is_taken,
    resuming_nobody_checks,
    the_action_came_back,
    the_clock_at,
    the_minute_stated,
)

SOME_FLAG_THE_CANDIDATE_BLAMES = "monthly-spend-feature"
SOME_ACCELERATOR = "Tesla-V100-SXM2-16GB"
# The walk's clock as it records the change made, and as it announces
# it after - two readings, in that order, as today's announcement is dated.
SOME_MOMENT_IT_WAS_MADE = SOME_MOMENT_THE_CLAIM_WAS_WRITTEN + timedelta(seconds=4)
# What the watch found that left a change owing its put-back, in its words.
SOME_FINDING = "the rule that fired was still firing when the time it allows ran out"

# How a resumed walk hands over a claim nobody can account for, in the words a
# person reads.
A_CHANGE_NOBODY_CAN_ACCOUNT_FOR = ("an earlier attempt claimed this action and nothing "
                                   "can say whether it was carried out")
# And a row that says its change was made and keeps nothing to go on with it.
A_CHANGE_MADE_AND_NEVER_RECORDED = ("an earlier attempt carried out this action and stopped "
                                    "before recording what came of it")
# And the way this walk hands one over when the tier was asked, never answered,
# and could not be asked again without doing the thing twice.
A_CHANGE_LOST_AFTER_IT_WAS_ASKED_FOR = ("this action was asked for and its answer never came "
                                        "back, so nothing can say whether it was carried out")


# A plan nothing in a case reads, for the cases about something else.
DONT_CARE_PLAN = Planned(descriptor=FlagUndo(flag=DONT_CARE_FLAG, was_enabled=True),
                         since=SOME_MOMENT_THE_PLAN_WAS_READ)


@pytest.mark.unit
@pytest.mark.parametrize(("this_walk_s_plan", "this_walk_s_refusal"), [
    pytest.param(lambda: Planned(
        descriptor=FlagUndo(flag=DONT_CARE_FLAG, was_enabled=True),
        since=SOME_MOMENT_THE_CLAIM_WAS_WRITTEN + timedelta(minutes=5)
    ), lambda: None, id="a-later-plan"),
    pytest.param(lambda: None, lambda: a_plan_refused_as(Verdict.NOT_ATTEMPTED),
                 id="a-refused-plan")
])
def test_a_resumed_walk_acting_again_acts_on_the_plan_the_earlier_claim_carries(
    this_walk_s_plan: Callable[[], Planned[Any] | None],
    this_walk_s_refusal: Callable[[], Outcome | None],
    take: MagicMock,
    complete_action: MagicMock,
    acting_for: ports.ActingFor,
    resuming: ports.Resuming,
    record_outcome: MagicMock,
    still_wanted: MagicMock
) -> None:
    # The claim is the earlier attempt's, and so is its plan: the write compares
    # the estate with what the claim recorded. This walk's own plan was made
    # from an estate read later - acted on, it would be compared against a state
    # no row wrote down, and refused, it would stop an attempt the claim's own
    # plan still holds.
    the_plan_the_claim_carries = Planned(
        descriptor=FlagUndo(flag=DONT_CARE_FLAG, was_enabled=True),
        since=SOME_MOMENT_THE_PLAN_WAS_READ
    )

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None,
                planned=the_plan_the_claim_carries),
            calling(lambda: _nothing_of_it_landed(resuming)),
            calling(lambda: the_action_came_back(take, Verdict.CONFIRMED)),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            )
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming,
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted),
            admission=_the_admission_of(an_action_taking_incident),
            planned=this_walk_s_plan(),
            refused=this_walk_s_refusal()
        )) \
        .then(
            the_action_was_taken_on(the_plan_the_claim_carries, take)
        )


@pytest.mark.unit
def test_a_resumed_walk_acting_again_dates_the_action_from_the_earlier_claim(
    take: MagicMock,
    complete_action: MagicMock,
    acting_for: ports.ActingFor,
    resuming: ports.Resuming,
    record_outcome: MagicMock,
    still_wanted: MagicMock
) -> None:
    # The claim is the earlier attempt's, and was written before this write as
    # it was before the one that was lost - so it is what the action is dated
    # from, and neither its plan's read nor this walk's own clock is.
    the_plan_the_claim_carries = Planned(
        descriptor=FlagUndo(flag=DONT_CARE_FLAG, was_enabled=True),
        since=SOME_MOMENT_THE_PLAN_WAS_READ
    )

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None,
                planned=the_plan_the_claim_carries),
            calling(lambda: _nothing_of_it_landed(resuming)),
            calling(lambda: the_action_came_back(take, Verdict.CONFIRMED)),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            )
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming,
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_action_taking_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(
            the_action_was_dated_from(SOME_MOMENT_THE_CLAIM_WAS_WRITTEN, take)
        )


@pytest.mark.unit
def test_a_resumed_walk_reports_the_earlier_outcome_whatever_its_own_plan_found(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    # The plan is made before the claim is asked for, so a walk resumed after the
    # attempt finished has planned too - and finds, as often as not, that there
    # is nothing left to do, because the earlier attempt did it. The claim is the
    # earlier attempt's and so is its row: completed with this walk's refusal, it
    # would overwrite the verdict that attempt measured.
    the_outcome_the_first_attempt_recorded = Verdict.CONFIRMED

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                the_outcome_the_first_attempt_recorded),
            an_action_taking_incident := a_mitigating_incident(
                proposing=ScaleOut(application=SOME_APPLICATION)
            )
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming_nobody_checks(),
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted),
            admission=_the_admission_of(an_action_taking_incident),
            planned=None,
            refused=a_plan_refused_as(Verdict.NOT_ATTEMPTED)
        )) \
        .then(all_of(
            the_action_was_not_taken(take),
            nothing_was_completed(complete_action),
            the_ending_reported_is(Confirmed())
        ))


@pytest.mark.unit
def test_a_walk_resumed_after_the_action_was_taken_does_not_take_it_again(
    take: MagicMock,
    complete_action: MagicMock,
    acting_for: ports.ActingFor,
    record_outcome: MagicMock,
    still_wanted: MagicMock
) -> None:
    # A worker died inside the node and another took the run up. The claim is
    # already in the database, so this walk is refused it - and refusing it is
    # the whole guard: acting again would set a flag that is already set and,
    # worse, write a second attempt into an incident that made one.
    the_outcome_the_first_attempt_recorded = Verdict.CONFIRMED

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                the_outcome_the_first_attempt_recorded),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            )
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming_nobody_checks(),
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               acting_for=acting_for,
                               record_outcome=record_outcome,
                               still_wanted=still_wanted),
            admission=_the_admission_of(an_action_taking_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(all_of(the_action_was_not_taken(take),
                     nothing_was_completed(complete_action),
                     the_ending_reported_is(Confirmed())))


@pytest.mark.unit
def test_a_resumed_claim_carries_no_reason_left_from_an_earlier_round(
    take: MagicMock,
    complete_action: MagicMock,
    acting_for: ports.ActingFor,
    record_outcome: MagicMock,
    still_wanted: MagicMock
) -> None:
    # The walk keeps every field a node leaves unset. A resumed claim records
    # the verdict and not the reason, so a reason left by an earlier round's
    # refuted action would be handed to the next round as this action's - a
    # wrong reason, given to the Investigator as evidence.
    some_earlier_reason = "the rule that fired was still firing"
    the_flag_revert = an_action_with_an_undo_descriptor()

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                Verdict.REFUTED),
            an_incident_past_a_refuted_round := a_mitigating_incident(
                proposing=the_flag_revert
            ).model_copy(update={"action": ActionInFlight(
                proposed_action=the_flag_revert,
                action_because=some_earlier_reason
            )})
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_incident_past_a_refuted_round,
            an_earlier_claim,
            _collaborators_for(an_incident_past_a_refuted_round,
                               take=take,
                               resuming=resuming_nobody_checks(),
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               acting_for=acting_for,
                               record_outcome=record_outcome,
                               still_wanted=still_wanted),
            admission=_the_admission_of(an_incident_past_a_refuted_round),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(_the_walk_is_told_no_reason())


@pytest.mark.unit
def test_a_resumed_walk_says_it_caught_up_rather_than_acting(
    take: MagicMock,
    complete_action: MagicMock,
    acting_for: ports.ActingFor,
    record_outcome: MagicMock,
    still_wanted: MagicMock
) -> None:
    # An incident whose story runs from a taken action straight to a conclusion
    # reads as one that lost a step - or as one that acted twice. This is the
    # only place that knows a second walk picked the incident up and read the
    # answer off the row, so it is the only place that can say so.
    the_outcome_the_first_attempt_recorded = Verdict.REFUTED
    some_candidate = a_candidate_blaming(a_random_id(), SOME_FLAG_THE_CANDIDATE_BLAMES)
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                the_outcome_the_first_attempt_recorded),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor(), about=some_candidate
            )
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming_nobody_checks(),
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               acting_for=acting_for,
                               record_outcome=record_outcome,
                               still_wanted=still_wanted,
                               publisher=published.append),
            admission=_the_admission_of(an_action_taking_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(_the_resumption_published_was(
            some_candidate, the_outcome_the_first_attempt_recorded, published))


@pytest.mark.unit
def test_a_resumed_walk_acting_again_acts_for_the_row_the_earlier_attempt_claimed(
    take: MagicMock,
    complete_action: MagicMock,
    resuming: ports.Resuming,
    advance_action: MagicMock,
    record_outcome: MagicMock,
    still_wanted: MagicMock
) -> None:
    # The row is the earlier attempt's, and this walk takes the action that row
    # was claimed for - so its writes are marked with that row, the one that
    # will say what came of them.
    happened: list[str] = []

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None,
                planned=DONT_CARE_PLAN),
            calling(lambda: _nothing_of_it_landed(resuming)),
            calling(lambda: the_action_came_back(take, Verdict.CONFIRMED)),
            calling(lambda: noting_when_it_is_taken(take, happened)),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor(),
                about=a_candidate_blaming(a_random_id(), SOME_FLAG_THE_CANDIDATE_BLAMES)
            )
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               complete_action=complete_action,
                               acting_for=Acting(happened),
                               resuming=resuming,
                               advance_action=advance_action,
                               owe_a_put_back=an_owing_nobody_checks(),
                               record_outcome=record_outcome,
                               still_wanted=still_wanted),
            admission=_the_admission_of(an_action_taking_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(
            happened_in_order(happened, [
                f"acting for {THE_ACTION_AN_EARLIER_ATTEMPT_CLAIMED}",
                "taken",
                f"no longer acting for {THE_ACTION_AN_EARLIER_ATTEMPT_CLAIMED}"
            ])
        )


@pytest.mark.unit
def test_a_claim_whose_verdict_this_version_cannot_read_escalates(
    take: MagicMock,
    complete_action: MagicMock,
    acting_for: ports.ActingFor,
    resuming: ports.Resuming,
    advance_action: MagicMock,
    record_outcome: MagicMock,
    still_wanted: MagicMock
) -> None:
    # A verdict was reached and this version cannot say which. The row comes
    # from a writer that is gone - a rename, an older deploy - and every
    # answer available here is wrong: reporting it hands a spelling to a walk
    # whose whole downstream reads verdicts, and acting again changes a
    # subject somebody already settled. So it stops, the way it stops for a
    # provider that will not answer.
    #
    # Not by asking whether the change landed, either. That question belongs
    # to a claim carrying nothing, and this one carries an outcome.
    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                UnreadVerdict("dissolved")
            ),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor(),
                about=a_candidate_blaming(a_random_id(), SOME_FLAG_THE_CANDIDATE_BLAMES)
            )
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               complete_action=complete_action,
                               acting_for=acting_for,
                               resuming=resuming,
                               advance_action=advance_action,
                               owe_a_put_back=an_owing_nobody_checks(),
                               record_outcome=record_outcome,
                               still_wanted=still_wanted),
            admission=_the_admission_of(an_action_taking_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(all_of(the_action_was_not_taken(take),
                     the_incident_was_escalated(),
                     nothing_was_read_of_the_estate(resuming),
                     _the_claim_was_not_advanced(advance_action)))


@pytest.mark.unit
def test_a_claim_nobody_could_account_for_escalates_without_asking_again(
    take: MagicMock,
    complete_action: MagicMock,
    acting_for: ports.ActingFor,
    resuming: ports.Resuming,
    advance_action: MagicMock,
    record_outcome: MagicMock,
    still_wanted: MagicMock
) -> None:
    # An earlier resume asked and nobody could say. Asking again could only
    # come back with a "no" - and a "no" here would have this walk act a
    # second time on a flag somebody may already have set.
    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None,
                progress=ActionProgress.UNKNOWN),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor(),
                about=a_candidate_blaming(a_random_id(), SOME_FLAG_THE_CANDIDATE_BLAMES)
            )
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               complete_action=complete_action,
                               acting_for=acting_for,
                               resuming=resuming,
                               advance_action=advance_action,
                               owe_a_put_back=an_owing_nobody_checks(),
                               record_outcome=record_outcome,
                               still_wanted=still_wanted),
            admission=_the_admission_of(an_action_taking_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(all_of(the_action_was_not_taken(take),
                     the_incident_was_escalated(),
                     the_walk_says(A_CHANGE_NOBODY_CAN_ACCOUNT_FOR),
                     nothing_was_read_of_the_estate(resuming),
                     _the_claim_was_not_advanced(advance_action),
                     nothing_was_completed(complete_action)))


@pytest.mark.unit
def test_a_resumed_claim_taken_again_whose_answer_was_lost_keeps_its_plan_and_escalates(
    complete_action: MagicMock,
    acting_for: ports.ActingFor,
    advance_action: MagicMock,
    record_outcome: MagicMock,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # A claim nothing of which landed, taken again on its plan as the live walk
    # takes it - and the rollback asked again got no answer either. As the
    # live walk's: the claim keeps that nobody can say, with the plan whose way
    # back it is, and the incident goes to a person with nothing completed.
    a_rollback = RollBackDeployment(application=SOME_APPLICATION)
    the_plan = a_plan_of(a_rollback)
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None, planned=the_plan),
            take := an_agent_whose_answer_was_lost(),
            an_action_taking_incident := a_resumed_incident(proposing=a_rollback)
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming,
                               advance_action=advance_action,
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               publisher=published.append,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_action_taking_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(all_of(
            the_claim_was_advanced_to(ActionProgress.UNKNOWN, an_action_taking_incident,
                                      advance_action, undo_descriptor=the_plan.descriptor),
            the_incident_was_escalated(),
            the_walk_says(A_CHANGE_LOST_AFTER_IT_WAS_ASKED_FOR),
            no_verdict_was_written(complete_action, record_outcome),
            no_action_was_announced(published)
        ))


def _collaborators_for(incident: IncidentState,
                       *,
                       take: ports.TakeAction,
                       resuming: ports.Resuming,
                       advance_action: ports.AdvanceAction,
                       owe_a_put_back: ports.OweAPutBack,
                       complete_action: ports.CompleteAction,
                       record_outcome: ports.RecordOutcome,
                       acting_for: ports.ActingFor,
                       still_wanted: IsStillWanted,
                       publisher: Publisher = nobody,
                       now: Callable[[], datetime] = utc_now,
                       recorder: Recorder = records_nothing) -> AttemptCollaborators:
    """Everything the node hands the resume of what it was handed, its
    receipts filing under `incident` into `recorder` - the node's own defaults
    where a case gives none."""
    return AttemptCollaborators(
        resuming=resuming, take=take, complete_action=complete_action,
        advance_action=advance_action, owe_a_put_back=owe_a_put_back,
        record_outcome=record_outcome, still_wanted=still_wanted, acting_for=acting_for,
        publisher=publisher, now=now, replay=Replay(incident.incident_id, recorder)
    )


def _the_admission_of(incident: IncidentState) -> Admitted[Action] | Refusal:
    """The autonomy policy's answer for the action in hand, asked as the node
    asks it."""
    return admit(the_action_in_hand(incident).action.proposed_action,
                 alerting_service=incident.alert.service,
                 dependencies=incident.evidence.dependencies)


# ---------------------------------------------------------------------------
# A resumed walk: as the autonomy policy answers for the action now
# ---------------------------------------------------------------------------


# Somewhere the register does not list, so the autonomy policy refuses an action
# aimed at it - and the sentence that refusal is said in.
SOME_SERVICE_NOBODY_LISTED = "kuki-billing"
WHY_IT_WAS_OUT_OF_REACH = why_it_was_refused(Refusal.OUTSIDE_WHAT_ARGUS_MAY_TOUCH)
# An action aimed there that has a plan, for the resumed cases: a claim's change
# is asked after on its plan, and one with none is never asked after at all.
A_ROLLBACK_NOBODY_LISTED = RollBackDeployment(application=SOME_SERVICE_NOBODY_LISTED)


@pytest.mark.unit
def test_a_resumed_walk_takes_the_claimed_action_as_the_autonomy_policy_admits_it_again(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # An admission is never kept in the walk's state - a checkpoint is data, and
    # a proof that could be read back from one could be written into one. So a
    # walk resumed after its worker died, finding the claim's change not made,
    # takes the action as the policy admits it now, asked of the same action,
    # alert and register the gate asked.
    the_plan_the_claim_carries = a_plan_of(an_action_with_an_undo_descriptor())

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None,
                planned=the_plan_the_claim_carries),
            calling(lambda: _nothing_of_it_landed(resuming)),
            calling(lambda: the_action_came_back(take, Verdict.CONFIRMED)),
            an_action_taking_incident := a_resumed_incident(
                proposing=(the_proposal := an_action_with_an_undo_descriptor())
            )
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming,
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=Acting(),
                               still_wanted=still_wanted,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_action_taking_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(it_was_taken_as_the_admission_of(the_proposal, take))


@pytest.mark.unit
def test_a_resumed_walk_the_autonomy_policy_now_refuses_does_not_take_the_claimed_action_again(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # Asked again on a resume and refused - the declared set or the register
    # narrowed while the walk was down. The claim is read and the estate asked
    # whether its change was made, as any resumed walk asks; found not made,
    # taking it now would be a new write nothing admitted. So it is not taken.
    # The claim is completed as not performed, saying why, rather than left
    # open to close its subject to every incident after this one, the
    # candidate is kept as untested with that reason, and the incident goes to
    # a person.
    some_candidate = a_determined_hypothesis(a_random_id())
    its_plan = a_plan_of(A_ROLLBACK_NOBODY_LISTED)

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None, planned=its_plan),
            calling(lambda: _nothing_of_it_landed(resuming)),
            calling(lambda: the_action_came_back(take, Verdict.CONFIRMED)),
            an_incident_aimed_outside_the_estate := a_resumed_incident(
                proposing=A_ROLLBACK_NOBODY_LISTED, about=some_candidate, listing=[])
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_incident_aimed_outside_the_estate,
            an_earlier_claim,
            _collaborators_for(an_incident_aimed_outside_the_estate,
                               take=take,
                               resuming=resuming,
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_incident_aimed_outside_the_estate),
            planned=None,
            refused=None
        )) \
        .then(all_of(
            _it_was_asked_whether_made_on(A_ROLLBACK_NOBODY_LISTED, its_plan, resuming),
            the_action_was_not_taken(take),
            the_action_row_records_whether_it_was_performed(expected=False,
                                                            complete_action=complete_action),
            the_verdict_s_line_says_why_it_was_not_performed(WHY_IT_WAS_OUT_OF_REACH,
                                                             complete_action),
            the_candidate_was_left_untested_because(some_candidate, WHY_IT_WAS_OUT_OF_REACH,
                                                    record_outcome),
            the_ending_reported_is(Escalated()),
            the_sentence_said_is(WHY_IT_WAS_OUT_OF_REACH)
        ))


@pytest.mark.unit
def test_a_claimed_change_found_made_is_still_watched_when_the_autonomy_policy_now_refuses_it(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # The policy refuses a new write, and watching a change the earlier worker
    # already made is not one. Left unwatched, a change Argus made would stand
    # with nobody judging whether it helped, and nobody putting it back if it
    # did not - the refusal would have made the incident worse, not safer.
    its_plan = a_plan_of(A_ROLLBACK_NOBODY_LISTED)

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None, planned=its_plan),
            calling(lambda: _it_was_found_made(resuming, Made(
                descriptor=its_plan.descriptor,
                made_at=SOME_MOMENT_THE_ESTATE_SAYS_IT_WAS_MADE))),
            calling(lambda: _the_watch_came_back(resuming, an_outcome(Verdict.CONFIRMED))),
            an_incident_aimed_outside_the_estate := a_resumed_incident(
                proposing=A_ROLLBACK_NOBODY_LISTED, listing=[])
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_incident_aimed_outside_the_estate,
            an_earlier_claim,
            _collaborators_for(an_incident_aimed_outside_the_estate,
                               take=take,
                               resuming=resuming,
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_incident_aimed_outside_the_estate),
            planned=None,
            refused=None
        )) \
        .then(all_of(
            _the_change_made_earlier_was_watched(A_ROLLBACK_NOBODY_LISTED, resuming),
            the_action_was_not_taken(take),
            the_action_row_records_the_outcome(Verdict.CONFIRMED, complete_action),
            the_ending_reported_is(Confirmed())
        ))


@pytest.mark.unit
def test_a_change_told_as_made_is_still_watched_when_the_autonomy_policy_now_refuses_it(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # The worker died in the wait: the change is out there, and watching it is
    # no new write. Refused or not, it is watched and recorded as any change
    # told as made is.
    its_plan = a_plan_of(A_ROLLBACK_NOBODY_LISTED)

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None, planned=its_plan,
                progress=ActionProgress.PERFORMED, undo_descriptor=its_plan.descriptor,
                performed_at=SOME_MOMENT_IT_WAS_MADE),
            calling(lambda: _it_was_found(resuming, ChangeFound(still_argus_s=True))),
            calling(lambda: _the_watch_came_back(resuming, an_outcome(Verdict.REFUTED))),
            an_incident_aimed_outside_the_estate := a_resumed_incident(
                proposing=A_ROLLBACK_NOBODY_LISTED, listing=[])
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_incident_aimed_outside_the_estate,
            an_earlier_claim,
            _collaborators_for(an_incident_aimed_outside_the_estate,
                               take=take,
                               resuming=resuming,
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_incident_aimed_outside_the_estate),
            planned=None,
            refused=None
        )) \
        .then(all_of(
            _the_change_made_earlier_was_watched(A_ROLLBACK_NOBODY_LISTED, resuming),
            the_action_was_not_taken(take),
            the_action_row_records_the_outcome(Verdict.REFUTED, complete_action),
            the_walk_goes_on()
        ))


@pytest.mark.unit
def test_a_change_owed_back_is_still_put_back_when_the_autonomy_policy_now_refuses_it(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # The watch refuted the change and the worker died before putting it back.
    # Putting back what Argus itself made is the one write the refusal must not
    # stop: refusing it would leave a refuted change standing on a service the
    # policy now says Argus may not touch.
    its_plan = a_plan_of(A_ROLLBACK_NOBODY_LISTED)

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None,
                progress=ActionProgress.PUTTING_BACK, undo_descriptor=its_plan.descriptor,
                performed_at=SOME_MOMENT_IT_WAS_MADE, put_back_because=SOME_FINDING),
            an_incident_aimed_outside_the_estate := a_resumed_incident(
                proposing=A_ROLLBACK_NOBODY_LISTED, listing=[])
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_incident_aimed_outside_the_estate,
            an_earlier_claim,
            _collaborators_for(an_incident_aimed_outside_the_estate,
                               take=take,
                               resuming=resuming,
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_incident_aimed_outside_the_estate),
            planned=None,
            refused=None
        )) \
        .then(all_of(
            _the_change_made_earlier_was_put_back(A_ROLLBACK_NOBODY_LISTED, resuming),
            _it_was_not_watched(resuming),
            the_action_was_not_taken(take)
        ))


def _the_change_made_earlier_was_watched(action: Action,
                                         resuming: ports.Resuming) -> Assertion[StateDelta]:
    """Watched once, as `action` - in whatever words its kind says it in, which
    the cases about the words assert on their own."""
    def assertion(dont_care_result: StateDelta) -> bool:
        watched = [call.args[0] for call in mocked(resuming.watch).call_args_list]

        if watched != [action]:
            raise AssertionError(f"Expected [{action}] watched once, got {watched}.")

        return True

    return assertion


def _the_change_made_earlier_was_put_back(action: Action,
                                          resuming: ports.Resuming) -> Assertion[StateDelta]:
    def assertion(dont_care_result: StateDelta) -> bool:
        settled = [call.args[0] for call in mocked(resuming.settle).call_args_list]

        if settled != [action.action_type]:
            raise AssertionError(
                f"Expected a [{action.action_type}] put back once, got {settled}."
            )

        return True

    return assertion


def _the_change_was_watched_from(moment: datetime,
                                 resuming: ports.Resuming) -> Assertion[StateDelta]:
    """A change an earlier worker made was watched dated from `moment`."""
    def assertion(dont_care_result: StateDelta) -> bool:
        watched = mocked(resuming.watch)

        if not watched.called:
            raise AssertionError(f"Expected the change watched from [{moment}], it was not "
                                 f"watched.")

        handed = watched.call_args.kwargs.get("acted_from")
        if handed != moment:
            raise AssertionError(
                f"Expected the change watched from [{moment}], it was watched from [{handed}]."
            )

        return True

    return assertion


def _the_walk_is_told_no_reason() -> Assertion[StateDelta]:
    """Told outright, rather than left unset: a field a node leaves unset keeps
    whatever an earlier node put there."""
    def assertion(updates: StateDelta) -> bool:
        told = updates.model_dump(exclude_unset=True)

        if "action_because" not in told or told["action_because"] is not None:
            raise AssertionError(
                f"Expected the resume to tell the walk there is no reason, it told it "
                f"[{told.get('action_because', 'nothing at all')}]."
            )

        return True

    return assertion


def _the_walk_carries(expected: datetime) -> Assertion[StateDelta]:
    def assertion(updates: StateDelta) -> bool:
        if updates.acted_at != expected:
            raise AssertionError(
                f"Expected the walk to carry the moment the action was taken, "
                f"[{expected}], got [{updates.acted_at}].")

        return True

    return assertion


def _the_claim_was_not_advanced(advance_action: MagicMock) -> Assertion[StateDelta]:
    def assertion(dont_care_result: StateDelta) -> bool:
        if advance_action.called:
            raise AssertionError(f"Expected the claim left as it was, it was moved on: "
                                 f"{advance_action.call_args_list}.")

        return True

    return assertion


def _the_resumption_published_was(candidate: Hypothesis,
                                  outcome: Verdict,
                                  published: list[IncidentEvent]) -> Assertion[StateDelta]:
    """The gap in the account, filled by the walk that found it.

    The verdict itself was published by the walk that reached it, in the same
    transaction that recorded it - so this is not the verdict being announced
    twice. It is the only account of a walk having stopped and another having
    picked the incident up, which is otherwise a story that jumps from a taken
    action to a conclusion with nothing in between.
    """
    def assertion(dont_care_updates: StateDelta) -> bool:
        resumptions = [event for event in published
                       if isinstance(event, MitigationResumed)]

        if not resumptions:
            raise AssertionError(
                f"Expected the resumption to be published, got "
                f"{[event.kind for event in published]}."
            )

        said = resumptions[0]
        if (said.hypothesis_id, said.outcome) != (candidate.id, outcome):
            raise AssertionError(
                f"Expected [{candidate.id}] read back as [{outcome}], got "
                f"[{said.hypothesis_id}] as [{said.outcome}]."
            )

        return True

    return assertion


# ---------------------------------------------------------------------------
# A resumed walk: what it reads, and what it carries on with
# ---------------------------------------------------------------------------

# The plan that row was claimed with, which the estate is read from.
THE_PLAN_THE_ROW_KEPT = Planned(descriptor=THE_WAY_BACK_THE_ROW_KEPT,
                                since=SOME_MOMENT_THE_PLAN_WAS_READ)
# The words that flag revert's kind says its change in - it turns the flag OFF.
WHAT_THE_REVERT_SAID = f"set flag [{DONT_CARE_FLAG}] OFF"
# When an earlier attempt's change was made, as the estate dates it.
SOME_MOMENT_THE_ESTATE_SAYS_IT_WAS_MADE = SOME_MOMENT_THE_CLAIM_WAS_WRITTEN + timedelta(
    seconds=3)
# And one in the minute after its claim: a write whose answer came back across a
# minute boundary.
SOME_MOMENT_IN_THE_MINUTE_AFTER_THE_CLAIM = SOME_MOMENT_THE_CLAIM_WAS_WRITTEN + timedelta(
    minutes=1, seconds=2)
# What a write-tier read found, in its words.
SOME_FINDING_ON_THE_ESTATE = "flag [dont-care-flag] was changed by [kuki] since Argus set it"

# How a resumed walk hands an incident over, in the words a person reads.
THE_METRICS_NO_LONGER_REACH_BACK = (
    "the metrics kept no longer reach back to when the incident began, so whether "
    "the change helped cannot be judged"
)
CHANGED_SINCE_IT_WAS_MADE = (
    "an earlier attempt carried out this action, and it has been changed since"
)
NOBODY_CAN_SAY_IT_STILL_STANDS = (
    "an earlier attempt carried out this action, and nothing can say whether it "
    "still stands as it was left"
)


def _nothing_of_it_landed(resuming: ports.Resuming,
                          left_behind: UndoDescriptor | None = None) -> None:
    """The claim's change not made - carrying `left_behind`, what of the claim's
    is out there all the same, where a case names it."""
    mocked(resuming.whether_it_was_made).return_value = NotMade(left_behind=left_behind)


def _it_was_found_made(resuming: ports.Resuming, made: Made[Any]) -> None:
    mocked(resuming.whether_it_was_made).return_value = made


def _the_read_answered(resuming: ports.Resuming, answer: Outcome | NobodyCanSay) -> None:
    mocked(resuming.whether_it_was_made).return_value = answer


def _it_was_found(resuming: ports.Resuming, found: ChangeFound) -> None:
    mocked(resuming.still_argus_s).return_value = found


def _an_announcement_is_on_file(resuming: ports.Resuming) -> None:
    mocked(resuming.announced).return_value = True


def _the_watch_came_back(resuming: ports.Resuming, outcome: Outcome) -> None:
    mocked(resuming.watch).return_value = outcome


def _the_put_back_came_back(resuming: ports.Resuming, outcome: Outcome) -> None:
    mocked(resuming.settle).return_value = outcome


def _noting_each_step_of(resuming: ports.Resuming, happened: list[str]) -> None:
    """Each read and step of the resumption noting into `happened` when it was
    asked, answering as the case set it."""
    for name, said in (("whether_it_was_made", "read whether made"),
                       ("still_argus_s", "checked"),
                       ("watch", "watched"),
                       ("settle", "put back")):
        port = mocked(getattr(resuming, name))
        answer = port.return_value

        def answering(*dont_care_args: object, _said: str = said, _answer: object = answer,
                      **dont_care_keywords: object) -> object:
            happened.append(_said)

            return _answer

        port.side_effect = answering


def _a_resumed_incident_paged_by(rule: str) -> IncidentState:
    """A resumed incident whose alert, about a series, names the rule that fired."""
    state = a_resumed_incident()

    return state.model_copy(update={"alert": state.alert.model_copy(
        update={"rule": rule, "claim": AlarmClaim.A_SERIES_CONDITION})})


def _it_was_asked_whether_made_on(action: Action,
                                  plan: Planned[Any],
                                  resuming: ports.Resuming) -> Assertion[StateDelta]:
    def assertion(dont_care_result: StateDelta) -> bool:
        asked = [call.args for call in mocked(resuming.whether_it_was_made).call_args_list]

        if asked != [(action, plan)]:
            raise AssertionError(
                f"Expected the estate asked once whether [{action}] was made on the plan "
                f"[{plan}], got {asked}."
            )

        return True

    return assertion


def _the_change_was_watched_as(action: Action,
                               performed: Performed,
                               resuming: ports.Resuming) -> Assertion[StateDelta]:
    def assertion(dont_care_result: StateDelta) -> bool:
        watched = [call.args for call in mocked(resuming.watch).call_args_list]

        if watched != [(action, performed)]:
            raise AssertionError(
                f"Expected [{action}] watched once as [{performed}], got {watched}."
            )

        return True

    return assertion


def _it_was_not_watched(resuming: ports.Resuming) -> Assertion[StateDelta]:
    def assertion(dont_care_result: StateDelta) -> bool:
        if mocked(resuming.watch).called:
            raise AssertionError(
                f"Expected nothing watched, got {mocked(resuming.watch).call_args_list}."
            )

        return True

    return assertion


def _it_was_put_back_as(action: Action,
                        performed: Performed,
                        because: str,
                        resuming: ports.Resuming) -> Assertion[StateDelta]:
    def assertion(dont_care_result: StateDelta) -> bool:
        settled = [call.args for call in mocked(resuming.settle).call_args_list]
        wanted = [(action.action_type, performed, because)]

        if settled != wanted:
            raise AssertionError(f"Expected the refutation settled as {wanted}, got {settled}.")

        return True

    return assertion


def _it_was_checked_whether_still_argus_s(plan: Planned[Any] | None,
                                          descriptor: UndoDescriptor,
                                          resuming: ports.Resuming) -> Assertion[StateDelta]:
    """Asked of the change the row says was made, and of the plan it was made
    from - the estate's own records are read from the plan's moment, as the
    write read them."""
    def assertion(dont_care_result: StateDelta) -> bool:
        asked = [call.args for call in mocked(resuming.still_argus_s).call_args_list]

        if asked != [(plan, descriptor)]:
            raise AssertionError(
                f"Expected the estate asked once whether [{descriptor}], made from the "
                f"plan [{plan}], is still Argus's, got {asked}."
            )

        return True

    return assertion


def _it_was_asked_whether_announced_for(state: IncidentState,
                                        resuming: ports.Resuming) -> Assertion[StateDelta]:
    def assertion(dont_care_result: StateDelta) -> bool:
        assert state.cursor.hypothesis is not None
        asked = [(call.args, call.kwargs)
                 for call in mocked(resuming.announced).call_args_list]
        flattened = [tuple(args) + tuple(keywords.values()) for args, keywords in asked]
        wanted = (state.incident_id, state.cursor.hypothesis.id)

        if flattened != [wanted]:
            raise AssertionError(
                f"Expected the account asked once whether {wanted} was announced, "
                f"got {flattened}."
            )

        return True

    return assertion


def _the_actions_announced_were_at(expected: list[datetime],
                                   published: list[IncidentEvent]) -> Assertion[StateDelta]:
    def assertion(dont_care_result: StateDelta) -> bool:
        announced = [event.at for event in published if isinstance(event, ActionTaken)]

        if announced != expected:
            raise AssertionError(f"Expected actions announced at {expected}, got {announced}.")

        return True

    return assertion


def _the_put_back_was_never_owed(owe_a_put_back: MagicMock) -> Assertion[StateDelta]:
    def assertion(dont_care_result: StateDelta) -> bool:
        if owe_a_put_back.called:
            raise AssertionError(
                f"Expected no put-back owed, got {owe_a_put_back.call_args_list}."
            )

        return True

    return assertion


# ---------------------------------------------------------------------------
# A resumed walk: an outcome on file
# ---------------------------------------------------------------------------


@pytest.mark.unit
@pytest.mark.parametrize("progress", [ActionProgress.PERFORMED, ActionProgress.PUTTING_BACK],
                         ids=["made", "owed-back"])
def test_a_resumed_outcome_of_a_change_made_carries_when_it_was_made(
    progress: ActionProgress,
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    # The round that remembers the attempt is told when the change was made,
    # which the row keeps once a change is - not when it was claimed, which is
    # before the write, and before the agent was even called in. A row the
    # walk completed owing its put-back is a change made all the same.
    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                Verdict.REFUTED, progress=progress,
                undo_descriptor=THE_WAY_BACK_THE_ROW_KEPT,
                performed_at=SOME_MOMENT_IT_WAS_MADE),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            )
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming_nobody_checks(),
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted),
            admission=_the_admission_of(an_action_taking_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(_the_walk_carries(SOME_MOMENT_IT_WAS_MADE))


@pytest.mark.unit
def test_a_resumed_outcome_of_a_change_made_at_no_recorded_moment_carries_when_it_was_claimed(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    # Made, and the row cannot say when - a rollback found made while its
    # operation was still pending has no moment to give. The claim is the
    # nearest the row has: written just before the change.
    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                Verdict.REFUTED,
                written_at=SOME_MOMENT_THE_CLAIM_WAS_WRITTEN,
                progress=ActionProgress.PERFORMED,
                undo_descriptor=THE_WAY_BACK_THE_ROW_KEPT, performed_at=None),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            )
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming_nobody_checks(),
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted),
            admission=_the_admission_of(an_action_taking_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(_the_walk_carries(SOME_MOMENT_THE_CLAIM_WAS_WRITTEN))


@pytest.mark.unit
def test_a_resumed_outcome_of_a_change_never_made_carries_no_moment_of_change(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    # As the live walk tells it: an action never performed is no attempt a
    # later round may be told was made at some moment.
    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                Verdict.NOT_ATTEMPTED,
                progress=ActionProgress.NOT_PERFORMED),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            )
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming_nobody_checks(),
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted),
            admission=_the_admission_of(an_action_taking_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(the_walk_carries_no_moment_of_change())


@pytest.mark.unit
def test_a_refutation_completed_owing_its_put_back_is_reported_as_the_outcome_on_file(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # A person ended the incident between the refutation and the put-back, and
    # the walk recorded the refutation with nothing put back. That is an
    # outcome on file like any other: reported, and not put back here - the
    # withdrawal's unwinding is what puts it back.
    some_candidate = a_candidate_blaming(a_random_id(), SOME_FLAG_THE_CANDIDATE_BLAMES)
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                Verdict.REFUTED,
                progress=ActionProgress.PUTTING_BACK,
                undo_descriptor=THE_WAY_BACK_THE_ROW_KEPT, put_back_because=SOME_FINDING),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor(), about=some_candidate
            )
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming,
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               publisher=published.append),
            admission=_the_admission_of(an_action_taking_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(all_of(the_walk_goes_on(),
                     _the_resumption_published_was(some_candidate, Verdict.REFUTED,
                                                   published),
                     the_action_was_not_taken(take),
                     nothing_was_read_of_the_estate(resuming),
                     nothing_was_completed(complete_action)))


# ---------------------------------------------------------------------------
# A resumed walk: a change owed back
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_a_change_owed_back_is_put_back_in_the_words_it_was_made_with(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # The watch refuted the change and the worker died before putting it back.
    # It is put back - not watched again, not made again - for what the watch
    # found, and said in the words the walk that made it used.
    an_action = an_action_with_an_undo_descriptor()

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None,
                progress=ActionProgress.PUTTING_BACK,
                undo_descriptor=THE_WAY_BACK_THE_ROW_KEPT,
                performed_at=SOME_MOMENT_IT_WAS_MADE, put_back_because=SOME_FINDING),
            an_action_taking_incident := a_resumed_incident(proposing=an_action)
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming,
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_action_taking_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(all_of(
            _it_was_put_back_as(an_action,
                                Performed(said=WHAT_THE_REVERT_SAID,
                                          undo_descriptor=THE_WAY_BACK_THE_ROW_KEPT),
                                SOME_FINDING, resuming),
            _it_was_not_watched(resuming),
            the_action_was_not_taken(take)
        ))


@pytest.mark.unit
def test_a_resumed_walk_putting_a_change_back_says_it_invoked_the_mitigator(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # The worker that made the change said so before it died. This one calls the
    # agent in again, to put the change back, and that is a call of its own.
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None,
                progress=ActionProgress.PUTTING_BACK,
                undo_descriptor=THE_WAY_BACK_THE_ROW_KEPT,
                performed_at=SOME_MOMENT_IT_WAS_MADE, put_back_because=SOME_FINDING),
            an_action_taking_incident := a_resumed_incident(
                proposing=an_action_with_an_undo_descriptor()
            )
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming,
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               publisher=published.append,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_action_taking_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(the_agents_invoked_were([Actor.MITIGATION], published))


@pytest.mark.unit
def test_a_change_owed_back_is_recorded_as_the_live_walk_records_its_put_back(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # The row is completed with what the put-back did, the candidate is tested
    # and settled, and the verdict reported - the same three things the walk
    # that died would have done.
    some_candidate = a_candidate_blaming(a_random_id(), SOME_FLAG_THE_CANDIDATE_BLAMES)

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None,
                progress=ActionProgress.PUTTING_BACK,
                undo_descriptor=THE_WAY_BACK_THE_ROW_KEPT, put_back_because=SOME_FINDING),
            calling(lambda: _the_put_back_came_back(
                resuming, an_outcome(Verdict.REFUTED, undone=Undone.RESTORED))),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor(), about=some_candidate
            )
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming,
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted),
            admission=_the_admission_of(an_action_taking_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(all_of(
            the_action_row_records_the_outcome(Verdict.REFUTED, complete_action),
            the_action_row_records_the_way_back(THE_WAY_BACK_THE_ROW_KEPT, complete_action),
            the_candidate_was_tested_and_settled(some_candidate, Verdict.REFUTED,
                                                 record_outcome),
            the_walk_goes_on()
        ))


@pytest.mark.unit
def test_a_change_owed_back_is_put_back_acting_for_the_row_that_owes_it(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # The put-back is a write, marked with the action it puts back.
    happened: list[str] = []

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None,
                progress=ActionProgress.PUTTING_BACK,
                undo_descriptor=THE_WAY_BACK_THE_ROW_KEPT, put_back_because=SOME_FINDING),
            calling(lambda: _noting_each_step_of(resuming, happened)),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            )
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming,
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=Acting(happened),
                               still_wanted=still_wanted),
            admission=_the_admission_of(an_action_taking_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(happened_in_order(happened, [
            f"acting for {THE_ACTION_AN_EARLIER_ATTEMPT_CLAIMED}",
            "put back",
            f"no longer acting for {THE_ACTION_AN_EARLIER_ATTEMPT_CLAIMED}"
        ]))


@pytest.mark.unit
def test_a_change_owed_back_asks_whether_its_own_incident_is_still_wanted(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # The put-back is a change to the world, and the walk asks before every
    # one - of this incident, bound before the question is handed over.
    def asking_the_put_back_s_question(dont_care_result: StateDelta) -> bool:
        handed = mocked(resuming.settle).call_args.kwargs["still_wanted"]
        handed()

        if still_wanted.call_args.args != (an_action_taking_incident.incident_id,):
            raise AssertionError(
                f"Expected the put-back's question asked of incident "
                f"[{an_action_taking_incident.incident_id}], got {still_wanted.call_args}."
            )

        return True

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None,
                progress=ActionProgress.PUTTING_BACK,
                undo_descriptor=THE_WAY_BACK_THE_ROW_KEPT, put_back_because=SOME_FINDING),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            )
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming,
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted),
            admission=_the_admission_of(an_action_taking_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(asking_the_put_back_s_question)


@pytest.mark.unit
def test_a_change_owed_back_carries_when_it_was_made_and_is_neither_owed_again_nor_moved_on(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    advance_action: MagicMock,
    owe_a_put_back: MagicMock,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # The row already says the change is owed back and why; the walk carries
    # the moment it was made on to the round that remembers it.
    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None,
                progress=ActionProgress.PUTTING_BACK,
                undo_descriptor=THE_WAY_BACK_THE_ROW_KEPT,
                performed_at=SOME_MOMENT_IT_WAS_MADE, put_back_because=SOME_FINDING),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            )
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming,
                               advance_action=advance_action,
                               owe_a_put_back=owe_a_put_back,
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted),
            admission=_the_admission_of(an_action_taking_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(all_of(_the_walk_carries(SOME_MOMENT_IT_WAS_MADE),
                     _the_put_back_was_never_owed(owe_a_put_back),
                     _the_claim_was_not_advanced(advance_action)))


# ---------------------------------------------------------------------------
# A resumed walk: a claim and nothing more
# ---------------------------------------------------------------------------

SOME_UNDOABLE_ACTIONS = [
    pytest.param(RevertFeatureFlag(flag=DONT_CARE_FLAG, enabled=False,
                                   undo_descriptor=FlagUndo(flag=DONT_CARE_FLAG,
                                                            was_enabled=True)),
                 id="flag-revert"),
    pytest.param(RollBackDeployment(application=SOME_APPLICATION), id="rollback"),
    pytest.param(ScaleOut(application=SOME_APPLICATION), id="scale-out"),
    pytest.param(PinAutoscaler(application=SOME_APPLICATION), id="autoscaler-pin"),
    pytest.param(PinToAccelerator(application=SOME_APPLICATION, accelerator=SOME_ACCELERATOR),
                 id="card-pin")
]


@pytest.mark.unit
@pytest.mark.parametrize("some_action", SOME_UNDOABLE_ACTIONS)
def test_a_claimed_change_is_asked_after_on_its_own_plan_before_it_is_taken(
    some_action: Action,
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # Every kind that plans has a record of whether its change was made - a
    # mark, an entry in a history - so a claim with nothing after it is asked
    # first, on the plan it was written with, and taken on that plan where
    # nothing of it landed. Nothing else is asked before the read.
    happened: list[str] = []
    the_plan_the_claim_carries = a_plan_of(some_action)

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None,
                planned=the_plan_the_claim_carries),
            calling(lambda: _nothing_of_it_landed(resuming)),
            calling(lambda: _noting_each_step_of(resuming, happened)),
            calling(lambda: the_action_came_back(take, Verdict.CONFIRMED)),
            calling(lambda: noting_when_it_is_taken(take, happened)),
            an_action_taking_incident := a_resumed_incident(proposing=some_action)
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming,
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=Acting(happened),
                               still_wanted=still_wanted,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_action_taking_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(all_of(
            _it_was_asked_whether_made_on(some_action, the_plan_the_claim_carries, resuming),
            the_action_was_taken_on(the_plan_the_claim_carries, take),
            happened_in_order(happened, [
                f"acting for {THE_ACTION_AN_EARLIER_ATTEMPT_CLAIMED}",
                "read whether made",
                "taken",
                f"no longer acting for {THE_ACTION_AN_EARLIER_ATTEMPT_CLAIMED}"
            ])
        ))


@pytest.mark.unit
def test_a_resumed_walk_taking_its_action_again_says_it_invoked_the_mitigator(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # Nothing of the earlier worker's change landed, so the agent is called in
    # to make it, as the live walk calls it.
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None,
                planned=THE_PLAN_THE_ROW_KEPT),
            calling(lambda: _nothing_of_it_landed(resuming)),
            calling(lambda: the_action_came_back(take, Verdict.CONFIRMED)),
            an_action_taking_incident := a_resumed_incident(
                proposing=an_action_with_an_undo_descriptor()
            )
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming,
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               publisher=published.append,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_action_taking_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(the_agents_invoked_were([Actor.MITIGATION], published))


@pytest.mark.unit
def test_a_claim_written_with_no_plan_is_asked_after_and_taken_on_this_walk_s_plan(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # A claim whose plan the tier refused was written with none, and its worker
    # died before recording the refusal. Nothing was written for it, so this
    # walk's own plan is the one there is - asked after and taken on.
    an_action = an_action_with_an_undo_descriptor()
    this_walk_s_plan = a_plan_of(an_action)

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None, planned=None),
            calling(lambda: _nothing_of_it_landed(resuming)),
            calling(lambda: the_action_came_back(take, Verdict.CONFIRMED)),
            an_action_taking_incident := a_resumed_incident(proposing=an_action)
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming,
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_action_taking_incident),
            planned=this_walk_s_plan,
            refused=None
        )) \
        .then(all_of(
            _it_was_asked_whether_made_on(an_action, this_walk_s_plan, resuming),
            the_action_was_taken_on(this_walk_s_plan, take)
        ))


@pytest.mark.unit
def test_a_claimed_change_found_made_is_moved_on_to_made_when_the_estate_says_it_was(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    advance_action: MagicMock,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # The dead worker's change landed. Recorded as made with what the estate
    # says puts it back, at the moment the estate says it was made - the only
    # record of when it happened - and not made a second time.
    an_action = an_action_with_an_undo_descriptor()
    what_the_estate_found = FlagUndo(flag=DONT_CARE_FLAG, was_enabled=True,
                                     written_at=SOME_MOMENT_THE_ESTATE_SAYS_IT_WAS_MADE)

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None,
                planned=a_plan_of(an_action)),
            calling(lambda: _it_was_found_made(resuming, Made(
                descriptor=what_the_estate_found,
                made_at=SOME_MOMENT_THE_ESTATE_SAYS_IT_WAS_MADE))),
            an_action_taking_incident := a_resumed_incident(proposing=an_action)
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming,
                               advance_action=advance_action,
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_action_taking_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(all_of(
            the_action_was_not_taken(take),
            the_claim_was_advanced_to(ActionProgress.PERFORMED, an_action_taking_incident,
                                      advance_action, undo_descriptor=what_the_estate_found,
                                      performed_at=SOME_MOMENT_THE_ESTATE_SAYS_IT_WAS_MADE)
        ))


@pytest.mark.unit
def test_a_claimed_change_found_made_is_watched_in_the_words_it_was_made_with(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # Then carried on as a change told as made: watched, judged, and recorded
    # as the live walk records it.
    an_action = an_action_with_an_undo_descriptor()

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None,
                planned=a_plan_of(an_action)),
            calling(lambda: _it_was_found_made(resuming, Made(
                descriptor=THE_WAY_BACK_THE_ROW_KEPT,
                made_at=SOME_MOMENT_THE_ESTATE_SAYS_IT_WAS_MADE))),
            calling(lambda: _the_watch_came_back(resuming, an_outcome(Verdict.CONFIRMED))),
            an_action_taking_incident := a_resumed_incident(proposing=an_action)
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming,
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_action_taking_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(all_of(
            _the_change_was_watched_as(an_action,
                                       Performed(said=WHAT_THE_REVERT_SAID,
                                                 undo_descriptor=THE_WAY_BACK_THE_ROW_KEPT),
                                       resuming),
            the_action_row_records_the_outcome(Verdict.CONFIRMED, complete_action),
            the_ending_reported_is(Confirmed())
        ))


@pytest.mark.unit
def test_a_claimed_change_found_made_and_announced_nowhere_is_announced_when_it_was_made(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # The dead worker died before it announced the change. The account gets
    # the line, dated when the change was made rather than when this walk found
    # it, and the round that remembers the attempt is told the same moment.
    an_action = an_action_with_an_undo_descriptor()
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None,
                planned=a_plan_of(an_action)),
            calling(lambda: _it_was_found_made(resuming, Made(
                descriptor=THE_WAY_BACK_THE_ROW_KEPT,
                made_at=SOME_MOMENT_THE_ESTATE_SAYS_IT_WAS_MADE))),
            an_action_taking_incident := a_resumed_incident(proposing=an_action)
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming,
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               publisher=published.append,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_action_taking_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(all_of(
            _it_was_asked_whether_announced_for(an_action_taking_incident, resuming),
            _the_actions_announced_were_at([SOME_MOMENT_THE_ESTATE_SAYS_IT_WAS_MADE],
                                           published),
            _the_walk_carries(SOME_MOMENT_THE_ESTATE_SAYS_IT_WAS_MADE)
        ))


@pytest.mark.unit
def test_a_claimed_change_found_made_and_already_announced_is_not_announced_again(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # The dead worker announced the change whether or not its advance landed,
    # so a claim with nothing after it can still have its line on file. Two
    # lines would read as Argus acting twice.
    an_action = an_action_with_an_undo_descriptor()
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None,
                planned=a_plan_of(an_action)),
            calling(lambda: _it_was_found_made(resuming, Made(
                descriptor=THE_WAY_BACK_THE_ROW_KEPT,
                made_at=SOME_MOMENT_THE_ESTATE_SAYS_IT_WAS_MADE))),
            calling(lambda: _an_announcement_is_on_file(resuming)),
            an_action_taking_incident := a_resumed_incident(proposing=an_action)
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming,
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               publisher=published.append,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_action_taking_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(all_of(
            _the_actions_announced_were_at([], published),
            _the_walk_carries(SOME_MOMENT_THE_ESTATE_SAYS_IT_WAS_MADE)
        ))


@pytest.mark.unit
def test_a_rollback_found_made_while_its_operation_is_pending_is_dated_by_its_claim(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    advance_action: MagicMock,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # Asked and not yet run, the platform's operation has no start to date it
    # by. The row is told it was made at no moment - never this walk's clock,
    # which would put it minutes after it happened - and the walk is told the
    # claim's, the nearest the row has.
    a_rollback = RollBackDeployment(application=SOME_APPLICATION)
    the_plan = a_plan_of(a_rollback)

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None,
                written_at=SOME_MOMENT_THE_CLAIM_WAS_WRITTEN, planned=the_plan),
            calling(lambda: _it_was_found_made(resuming, Made(descriptor=the_plan.descriptor,
                                                              made_at=None))),
            an_action_taking_incident := a_resumed_incident(proposing=a_rollback)
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming,
                               advance_action=advance_action,
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_action_taking_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(all_of(
            the_claim_was_advanced_to(ActionProgress.PERFORMED, an_action_taking_incident,
                                      advance_action, undo_descriptor=the_plan.descriptor),
            _the_claim_was_told_no_moment_it_was_made(advance_action),
            _the_walk_carries(SOME_MOMENT_THE_CLAIM_WAS_WRITTEN)
        ))


def _the_claim_was_told_no_moment_it_was_made(advance_action: MagicMock
                                              ) -> Assertion[StateDelta]:
    """Told outright, rather than left to a default: no moment, and never the
    walk's own clock."""
    def assertion(dont_care_result: StateDelta) -> bool:
        told = [call.kwargs.get("performed_at", "nothing at all")
                for call in advance_action.call_args_list]

        if told != [None]:
            raise AssertionError(
                f"Expected the claim told once that it was made at no moment, got {told}."
            )

        return True

    return assertion


@pytest.mark.unit
def test_a_claimed_change_found_changed_since_is_recorded_as_the_live_write_s_refusal_is(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # The read answers as the write would have: somebody changed it since the
    # plan, and this claim's change had landed first. What the live walk's
    # changed-since path made of that is the attempt, recorded on the claim
    # with what it left behind - and nothing taken, nothing watched.
    an_action = an_action_with_an_undo_descriptor()
    the_changed_since_outcome = Outcome(
        verdict=Verdict.ESCALATED, detail="dont care", left_behind_known=True,
        undo_descriptor=THE_WAY_BACK_THE_ROW_KEPT, performed=True, judged=False)

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None,
                planned=a_plan_of(an_action)),
            calling(lambda: _the_read_answered(resuming, the_changed_since_outcome)),
            an_action_taking_incident := a_resumed_incident(proposing=an_action)
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming,
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_action_taking_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(all_of(
            the_action_row_records_the_outcome(Verdict.ESCALATED, complete_action),
            the_action_row_records_the_way_back(THE_WAY_BACK_THE_ROW_KEPT, complete_action),
            the_action_row_records_whether_it_was_performed(expected=True,
                                                            complete_action=complete_action),
            the_ending_reported_is(Escalated()),
            the_action_was_not_taken(take),
            _it_was_not_watched(resuming)
        ))


def _the_read_tells_of_the_change(dont_care_action: Action,
                                  dont_care_plan: Planned[Any], /, *,
                                  change_made: ChangeMade,
                                  **dont_care_keywords: object) -> Outcome:
    """The changed-since path's read: this claim's change had landed before
    somebody overtook it, told through the walk's own hook."""
    change_made(THE_WAY_BACK_THE_ROW_KEPT)

    return an_outcome(Verdict.ESCALATED)


@pytest.mark.unit
@pytest.mark.parametrize(("on_file", "announced_at"), [
    pytest.param(False, [SOME_MOMENT_THE_CLAIM_WAS_WRITTEN], id="announced-nowhere"),
    pytest.param(True, [], id="already-announced")
])
def test_a_claimed_change_the_read_tells_of_is_put_on_the_claim_as_the_live_walk_puts_it(
    *, on_file: bool,
    announced_at: list[datetime],
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    advance_action: MagicMock,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # The changed-since path tells of a change that landed through the walk's
    # own hook, so the claim is moved on to made with what puts it back - at no
    # moment: the refusal says nothing of when, and this walk's clock is no
    # stand-in. Dated by its claim, the nearest the row has, and announced at it
    # only where no line for the claim is on file.
    an_action = an_action_with_an_undo_descriptor()
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None,
                written_at=SOME_MOMENT_THE_CLAIM_WAS_WRITTEN, planned=a_plan_of(an_action)),
            calling(lambda: setattr(mocked(resuming.whether_it_was_made), "side_effect",
                                    _the_read_tells_of_the_change)),
            calling(lambda: setattr(mocked(resuming.announced), "return_value", on_file)),
            an_action_taking_incident := a_resumed_incident(proposing=an_action)
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming,
                               advance_action=advance_action,
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               publisher=published.append,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_action_taking_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(all_of(
            the_claim_was_advanced_to(ActionProgress.PERFORMED, an_action_taking_incident,
                                      advance_action,
                                      undo_descriptor=THE_WAY_BACK_THE_ROW_KEPT),
            _the_claim_was_told_no_moment_it_was_made(advance_action),
            _the_actions_announced_were_at(announced_at, published),
            _the_walk_carries(SOME_MOMENT_THE_CLAIM_WAS_WRITTEN)
        ))


@pytest.mark.unit
def test_a_claimed_change_nobody_can_say_was_made_is_handed_over_as_unknown(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    advance_action: MagicMock,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # The estate could not be read, or could not say whose a change was. Not a
    # "no": acting on it would be acting on a guess about whether production
    # was already changed. Kept on the claim, which is final, and nothing is
    # completed - there is no attempt this walk can account for.
    an_action = an_action_with_an_undo_descriptor()

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None,
                planned=a_plan_of(an_action)),
            calling(lambda: _the_read_answered(
                resuming, NobodyCanSay(because=SOME_FINDING_ON_THE_ESTATE))),
            an_action_taking_incident := a_resumed_incident(proposing=an_action)
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming,
                               advance_action=advance_action,
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_action_taking_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(all_of(
            the_action_was_not_taken(take),
            the_incident_was_escalated(),
            the_walk_says(A_CHANGE_NOBODY_CAN_ACCOUNT_FOR),
            the_claim_was_advanced_to(ActionProgress.UNKNOWN, an_action_taking_incident,
                                      advance_action),
            nothing_was_completed(complete_action)
        ))


@pytest.mark.unit
def test_a_claimed_change_nobody_can_say_was_made_keeps_what_the_refusal_said_it_left(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    advance_action: MagicMock,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # The platform in a sync of its own: nobody can say whether the change was
    # made, and the refusal says this claim's suspension stands. Kept on the
    # claim as it goes to unknown, so whatever puts the incident's changes back
    # reaches the suspension.
    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None, planned=ITS_PLAN),
            calling(lambda: _the_read_answered(resuming, NobodyCanSay(
                because=SOME_FINDING_ON_THE_ESTATE, left_behind=ITS_PLAN.descriptor))),
            an_action_taking_incident := a_resumed_incident(
                proposing=A_CHANGE_THAT_SUSPENDS_FIRST)
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming,
                               advance_action=advance_action,
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_action_taking_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(all_of(
            the_action_was_not_taken(take),
            the_incident_was_escalated(),
            the_claim_was_advanced_to(ActionProgress.UNKNOWN, an_action_taking_incident,
                                      advance_action, undo_descriptor=ITS_PLAN.descriptor)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(
    "some_action",
    [
        pytest.param(RestartService(service="kuki-service"), id="restart"),
        pytest.param(DiscardCacheEntries(service="kuki-service", keys=("kuki:1",)),
                     id="discard")
    ]
)
def test_a_claimed_restart_or_discard_is_not_redone_and_is_handed_over_as_unknown(
    some_action: Action,
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    advance_action: MagicMock,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # Neither leaves a record of whether it ran - no mark, no history - and
    # neither may be done twice on a guess. Nothing is read, nothing is acted
    # for, and nobody can say is kept on the claim.
    happened: list[str] = []

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None, planned=None),
            an_action_taking_incident := a_resumed_incident(proposing=some_action)
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming,
                               advance_action=advance_action,
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=Acting(happened),
                               still_wanted=still_wanted,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_action_taking_incident),
            planned=None,
            refused=None
        )) \
        .then(all_of(
            the_action_was_not_taken(take),
            the_incident_was_escalated(),
            the_walk_says(A_CHANGE_NOBODY_CAN_ACCOUNT_FOR),
            nothing_was_read_of_the_estate(resuming),
            the_claim_was_advanced_to(ActionProgress.UNKNOWN, an_action_taking_incident,
                                      advance_action),
            happened_in_order(happened, [])
        ))


@pytest.mark.unit
def test_a_claimed_change_nothing_of_which_landed_is_not_taken_once_the_metrics_cannot_judge_it(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # Taken now, the change would be watched against metrics that no longer
    # reach back to when the incident began - so whether it helped could not
    # be judged, and a change nobody can judge is not made.
    an_action = an_action_with_an_undo_descriptor()
    an_onset_past_what_is_kept = SOME_NOW - THE_METRICS_KEPT - timedelta(minutes=1)

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None,
                planned=a_plan_of(an_action)),
            calling(lambda: _nothing_of_it_landed(resuming)),
            an_action_taking_incident := a_resumed_incident(
                began=an_onset_past_what_is_kept, proposing=an_action)
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming,
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_action_taking_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(all_of(
            the_action_was_not_taken(take),
            the_incident_was_escalated(),
            the_walk_says(THE_METRICS_NO_LONGER_REACH_BACK)
        ))


# A change whose kind suspends the platform's own sync before it writes - so a
# claim of it can leave the suspension out there with the change itself never
# made - and the plan its claim was written with.
A_CHANGE_THAT_SUSPENDS_FIRST = ScaleOut(application=SOME_APPLICATION)
ITS_PLAN = a_plan_of(A_CHANGE_THAT_SUSPENDS_FIRST)

# Every way taking a claimed change found not made ends before its change is
# made, as the agent answers: nobody wants it any more, the tier refused it,
# or it was handed over - each with nothing of its own to say it left.
EVERY_WAY_TAKING_IT_ENDS_UNMADE = [
    pytest.param(Verdict.STOPPED, False, id="nobody-wants-it-any-more"),
    pytest.param(Verdict.NOT_ATTEMPTED, True, id="refused"),
    pytest.param(Verdict.ESCALATED, True, id="escalated")
]


@pytest.mark.unit
def test_a_claim_s_suspension_left_out_there_is_recorded_when_the_metrics_cannot_judge_it(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # The change was not made, and the suspension before it was: the walk
    # stops before it writes, and the row records the suspension as left
    # behind - the one record of it a withdrawal can put back from.
    an_onset_past_what_is_kept = SOME_NOW - THE_METRICS_KEPT - timedelta(minutes=1)

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None, planned=ITS_PLAN),
            calling(lambda: _nothing_of_it_landed(resuming, left_behind=ITS_PLAN.descriptor)),
            an_action_taking_incident := a_resumed_incident(
                began=an_onset_past_what_is_kept, proposing=A_CHANGE_THAT_SUSPENDS_FIRST)
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming,
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_action_taking_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(all_of(
            the_action_was_not_taken(take),
            the_action_row_records_the_way_back(ITS_PLAN.descriptor, complete_action),
            the_action_row_records_whether_what_it_left_is_known(expected=True,
                                                                 complete_action=complete_action)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("verdict", "wanted"), EVERY_WAY_TAKING_IT_ENDS_UNMADE)
def test_a_claim_s_suspension_left_out_there_is_recorded_when_taking_it_ends_unmade(
    verdict: Verdict,
    *, wanted: bool,
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # Not made, and taken on the claim's plan as a live walk takes it - which
    # ends before the change, saying nothing of its own left behind. What the
    # read carried still stands out there, and the row records it.
    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None, planned=ITS_PLAN),
            calling(lambda: _nothing_of_it_landed(resuming, left_behind=ITS_PLAN.descriptor)),
            calling(lambda: setattr(still_wanted, "return_value", wanted)),
            calling(lambda: the_action_came_back(take, verdict, undo_descriptor=None,
                                                 judged=False, performed=False)),
            an_action_taking_incident := a_resumed_incident(
                proposing=A_CHANGE_THAT_SUSPENDS_FIRST)
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming,
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_action_taking_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(all_of(
            the_action_row_records_the_way_back(ITS_PLAN.descriptor, complete_action),
            the_action_row_records_whether_what_it_left_is_known(expected=True,
                                                                 complete_action=complete_action)
        ))


# The same kind of change aimed somewhere the register does not list, so the
# autonomy policy refuses to take it again - and the plan its claim was written
# with.
A_CHANGE_THAT_SUSPENDS_FIRST_NOBODY_LISTED = ScaleOut(application=SOME_SERVICE_NOBODY_LISTED)
ITS_CLAIM_S_PLAN = a_plan_of(A_CHANGE_THAT_SUSPENDS_FIRST_NOBODY_LISTED)


@pytest.mark.unit
def test_a_claim_s_suspension_left_out_there_is_recorded_when_taking_it_again_is_refused(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # Not made, and the autonomy policy now refuses to take it: the walk stops
    # before it writes, as it stops when the metrics cannot judge the change.
    # What the read carried still stands out there all the same, and the row
    # records it - the one record of it a withdrawal can put back from.
    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None,
                planned=ITS_CLAIM_S_PLAN),
            calling(lambda: _nothing_of_it_landed(resuming,
                                                  left_behind=ITS_CLAIM_S_PLAN.descriptor)),
            an_incident_aimed_outside_the_estate := a_resumed_incident(
                proposing=A_CHANGE_THAT_SUSPENDS_FIRST_NOBODY_LISTED, listing=[])
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_incident_aimed_outside_the_estate,
            an_earlier_claim,
            _collaborators_for(an_incident_aimed_outside_the_estate,
                               take=take,
                               resuming=resuming,
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_incident_aimed_outside_the_estate),
            planned=None,
            refused=None
        )) \
        .then(all_of(
            the_action_was_not_taken(take),
            the_action_row_records_the_way_back(ITS_CLAIM_S_PLAN.descriptor, complete_action),
            the_action_row_records_whether_what_it_left_is_known(expected=True,
                                                                 complete_action=complete_action)
        ))


@pytest.mark.unit
def test_a_claim_nothing_of_which_landed_records_nothing_left_when_nobody_wants_it(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # The same exit with nothing of the claim's out there: the row records
    # nothing left behind, and knows it - the plan is no change of anybody's.
    nothing_left = None

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None, planned=ITS_PLAN),
            calling(lambda: _nothing_of_it_landed(resuming, left_behind=nothing_left)),
            calling(lambda: nobody_wants_it_any_more(still_wanted)),
            calling(lambda: the_action_came_back(take, Verdict.STOPPED, undo_descriptor=None,
                                                 judged=False, performed=False)),
            an_action_taking_incident := a_resumed_incident(
                proposing=A_CHANGE_THAT_SUSPENDS_FIRST)
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming,
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_action_taking_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(all_of(
            the_action_row_records_the_way_back(nothing_left, complete_action),
            the_action_row_records_whether_what_it_left_is_known(expected=True,
                                                                 complete_action=complete_action)
        ))


@pytest.mark.unit
def test_a_claimed_change_found_made_is_never_recorded_untaken_when_nobody_wants_it(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    advance_action: MagicMock,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # The estate is read before anybody is asked whether the change is still
    # wanted: the dead worker's change landed, so it is recorded as made -
    # whatever a person decided since - and never as an action not taken.
    an_action = an_action_with_an_undo_descriptor()
    happened: list[str] = []

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None,
                planned=a_plan_of(an_action)),
            calling(lambda: _it_was_found_made(resuming, Made(
                descriptor=THE_WAY_BACK_THE_ROW_KEPT,
                made_at=SOME_MOMENT_THE_ESTATE_SAYS_IT_WAS_MADE))),
            calling(lambda: _noting_each_step_of(resuming, happened)),
            calling(lambda: _nobody_wants_it_noting(still_wanted, happened)),
            an_action_taking_incident := a_resumed_incident(proposing=an_action)
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming,
                               advance_action=advance_action,
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_action_taking_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(all_of(
            the_action_was_not_taken(take),
            _the_estate_was_read_before_anybody_was_asked(happened),
            the_claim_was_advanced_to(ActionProgress.PERFORMED, an_action_taking_incident,
                                      advance_action, undo_descriptor=THE_WAY_BACK_THE_ROW_KEPT,
                                      performed_at=SOME_MOMENT_THE_ESTATE_SAYS_IT_WAS_MADE),
            _never_recorded_untaken(complete_action)
        ))


# What a case notes when the walk asks whether anybody still wants the change.
ASKED_WHETHER_WANTED = "asked whether wanted"


def _nobody_wants_it_noting(still_wanted: MagicMock, happened: list[str]) -> None:
    """A person ended the incident, and each asking notes into `happened`."""
    def answering(*dont_care_args: object, **dont_care_keywords: object) -> bool:
        happened.append(ASKED_WHETHER_WANTED)

        return False

    still_wanted.side_effect = answering


def _the_estate_was_read_before_anybody_was_asked(happened: list[str]) -> Assertion[StateDelta]:
    """Whether the change was made is read first; any asking whether it is still
    wanted comes after it."""
    def assertion(dont_care_result: StateDelta) -> bool:
        read = "read whether made"

        if read not in happened or (
                ASKED_WHETHER_WANTED in happened
                and happened.index(ASKED_WHETHER_WANTED) < happened.index(read)):
            raise AssertionError(
                f"Expected the estate read whether made before anybody was asked whether "
                f"the change is wanted, got {happened}."
            )

        return True

    return assertion


def _never_recorded_untaken(complete_action: MagicMock) -> Assertion[StateDelta]:
    """No completion of the row says the change was not performed."""
    def assertion(dont_care_result: StateDelta) -> bool:
        untaken = [call.kwargs for call in complete_action.call_args_list
                   if call.kwargs.get("performed") is False]

        if untaken:
            raise AssertionError(
                f"Expected a change found made never recorded as not performed, got {untaken}."
            )

        return True

    return assertion


@pytest.mark.unit
def test_a_claimed_change_found_made_is_not_watched_once_the_metrics_cannot_judge_it(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    advance_action: MagicMock,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # Recorded as made - it was - and handed over rather than watched.
    an_action = an_action_with_an_undo_descriptor()
    an_onset_past_what_is_kept = SOME_NOW - THE_METRICS_KEPT - timedelta(minutes=1)

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None,
                planned=a_plan_of(an_action)),
            calling(lambda: _it_was_found_made(resuming, Made(
                descriptor=THE_WAY_BACK_THE_ROW_KEPT,
                made_at=SOME_MOMENT_THE_ESTATE_SAYS_IT_WAS_MADE))),
            an_action_taking_incident := a_resumed_incident(
                began=an_onset_past_what_is_kept, proposing=an_action)
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming,
                               advance_action=advance_action,
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_action_taking_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(all_of(
            _it_was_not_watched(resuming),
            the_incident_was_escalated(),
            the_walk_says(THE_METRICS_NO_LONGER_REACH_BACK),
            the_claim_was_advanced_to(ActionProgress.PERFORMED, an_action_taking_incident,
                                      advance_action, undo_descriptor=THE_WAY_BACK_THE_ROW_KEPT,
                                      performed_at=SOME_MOMENT_THE_ESTATE_SAYS_IT_WAS_MADE)
        ))


# ---------------------------------------------------------------------------
# A resumed walk: a change told as made
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_a_change_told_as_made_and_still_argus_s_is_watched_and_recorded(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # The worker died in the wait. The change is still as it left it, so it is
    # watched afresh - in the words it was made with - and what the watch
    # finds is recorded as the live walk records it. Not made again.
    an_action = an_action_with_an_undo_descriptor()

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None,
                planned=THE_PLAN_THE_ROW_KEPT, progress=ActionProgress.PERFORMED,
                undo_descriptor=THE_WAY_BACK_THE_ROW_KEPT, performed_at=SOME_MOMENT_IT_WAS_MADE),
            calling(lambda: _it_was_found(resuming, ChangeFound(still_argus_s=True))),
            calling(lambda: _the_watch_came_back(resuming, an_outcome(Verdict.REFUTED))),
            an_action_taking_incident := a_resumed_incident(proposing=an_action)
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming,
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_action_taking_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(all_of(
            _it_was_checked_whether_still_argus_s(THE_PLAN_THE_ROW_KEPT,
                                                  THE_WAY_BACK_THE_ROW_KEPT, resuming),
            _the_change_was_watched_as(an_action,
                                       Performed(said=WHAT_THE_REVERT_SAID,
                                                 undo_descriptor=THE_WAY_BACK_THE_ROW_KEPT),
                                       resuming),
            the_action_was_not_taken(take),
            the_action_row_records_the_outcome(Verdict.REFUTED, complete_action),
            the_walk_goes_on(),
            _the_walk_carries(SOME_MOMENT_IT_WAS_MADE)
        ))


@pytest.mark.unit
def test_a_resumed_walk_watching_a_change_already_made_says_it_invoked_the_mitigator(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # The change stands and nobody watched it out, so the agent is called in for
    # the watch alone.
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None,
                planned=THE_PLAN_THE_ROW_KEPT, progress=ActionProgress.PERFORMED,
                undo_descriptor=THE_WAY_BACK_THE_ROW_KEPT, performed_at=SOME_MOMENT_IT_WAS_MADE),
            calling(lambda: _it_was_found(resuming, ChangeFound(still_argus_s=True))),
            calling(lambda: _the_watch_came_back(resuming, an_outcome(Verdict.CONFIRMED))),
            an_action_taking_incident := a_resumed_incident(
                proposing=an_action_with_an_undo_descriptor()
            )
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming,
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               publisher=published.append,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_action_taking_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(the_agents_invoked_were([Actor.MITIGATION], published))


@pytest.mark.unit
def test_a_change_told_as_made_is_checked_and_watched_acting_for_its_own_row(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # Whose mark the estate carries is asked of this claim's, and a refutation
    # the watch puts back is a write marked as that action's.
    happened: list[str] = []

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None,
                progress=ActionProgress.PERFORMED, undo_descriptor=THE_WAY_BACK_THE_ROW_KEPT,
                performed_at=SOME_MOMENT_IT_WAS_MADE),
            calling(lambda: _noting_each_step_of(resuming, happened)),
            an_action_taking_incident := a_resumed_incident()
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming,
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=Acting(happened),
                               still_wanted=still_wanted,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_action_taking_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(happened_in_order(happened, [
            f"acting for {THE_ACTION_AN_EARLIER_ATTEMPT_CLAIMED}",
            "checked",
            "watched",
            f"no longer acting for {THE_ACTION_AN_EARLIER_ATTEMPT_CLAIMED}"
        ]))


@pytest.mark.unit
def test_a_change_told_as_made_is_watched_for_its_own_incident_and_owes_its_put_back_there(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    owe_a_put_back: MagicMock,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # The watch is handed what the live walk hands it - the incident, the
    # moments it began, the rule that paged - and a refutation it reaches is
    # put on this claim as owed back before it is put back.
    some_rule = "some-rule"

    def the_watch_was_handed_its_incident(dont_care_result: StateDelta) -> bool:
        assert an_incident.cursor.hypothesis is not None
        handed = mocked(resuming.watch).call_args.kwargs
        handed["put_back_owed"](SOME_FINDING)
        wanted = {"incident_id": an_incident.incident_id,
                  "onset": an_incident.alert.stated_onset,
                  "incident_began": the_minute_stated(SOME_RECENT_ONSET),
                  "rule": some_rule}
        got = {name: handed.get(name) for name in wanted}
        owed = [(call.args, call.kwargs) for call in owe_a_put_back.call_args_list]
        flattened = [tuple(args) + tuple(keywords.values()) for args, keywords in owed]

        if got != wanted or flattened != [(an_incident.incident_id,
                                           an_incident.cursor.hypothesis.id, SOME_FINDING)]:
            raise AssertionError(
                f"Expected the watch handed {wanted} and its put-back owed on this claim, "
                f"got {got} and owed {flattened}."
            )

        return True

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None,
                progress=ActionProgress.PERFORMED, undo_descriptor=THE_WAY_BACK_THE_ROW_KEPT,
                performed_at=SOME_MOMENT_IT_WAS_MADE),
            an_incident := _a_resumed_incident_paged_by(some_rule)
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_incident,
            an_earlier_claim,
            _collaborators_for(an_incident,
                               take=take,
                               resuming=resuming,
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=owe_a_put_back,
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(the_watch_was_handed_its_incident)


@pytest.mark.unit
def test_a_change_told_as_made_that_somebody_changed_since_is_handed_over_saying_what(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    advance_action: MagicMock,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # What the service does now is no longer Argus's change alone to answer
    # for, so it is not watched. The row keeps the way back it already holds,
    # so a withdrawal can still put back whatever of it is Argus's.
    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None,
                progress=ActionProgress.PERFORMED, undo_descriptor=THE_WAY_BACK_THE_ROW_KEPT,
                performed_at=SOME_MOMENT_IT_WAS_MADE),
            calling(lambda: _it_was_found(resuming, ChangeFound(
                still_argus_s=False, found=SOME_FINDING_ON_THE_ESTATE))),
            an_action_taking_incident := a_resumed_incident()
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming,
                               advance_action=advance_action,
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_action_taking_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(all_of(
            _it_was_not_watched(resuming),
            the_action_was_not_taken(take),
            the_incident_was_escalated(),
            the_walk_says(f"{CHANGED_SINCE_IT_WAS_MADE}: {SOME_FINDING_ON_THE_ESTATE}"),
            _the_claim_was_not_advanced(advance_action),
            nothing_was_completed(complete_action)
        ))


@pytest.mark.unit
def test_a_change_told_as_made_that_nobody_can_say_still_stands_is_handed_over(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    advance_action: MagicMock,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # A reading of a service whose state nobody can describe would judge a
    # change nobody can say is there.
    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None,
                progress=ActionProgress.PERFORMED, undo_descriptor=THE_WAY_BACK_THE_ROW_KEPT,
                performed_at=SOME_MOMENT_IT_WAS_MADE),
            calling(lambda: _it_was_found(resuming, ChangeFound(
                still_argus_s=None, found=SOME_FINDING_ON_THE_ESTATE))),
            an_action_taking_incident := a_resumed_incident()
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming,
                               advance_action=advance_action,
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_action_taking_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(all_of(
            _it_was_not_watched(resuming),
            the_incident_was_escalated(),
            the_walk_says(f"{NOBODY_CAN_SAY_IT_STILL_STANDS}: {SOME_FINDING_ON_THE_ESTATE}"),
            _the_claim_was_not_advanced(advance_action),
            nothing_was_completed(complete_action)
        ))


@pytest.mark.unit
def test_a_change_told_as_made_whose_read_failed_unexpectedly_is_handed_over_as_unsayable(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    advance_action: MagicMock,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # A read that raised anything at all, of any kind, found nothing: nobody
    # can say whether the change still stands, in the failure's own words -
    # not a walk that stops with the incident in nobody's hands.
    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None,
                progress=ActionProgress.PERFORMED, undo_descriptor=THE_WAY_BACK_THE_ROW_KEPT,
                performed_at=SOME_MOMENT_IT_WAS_MADE),
            calling(lambda: setattr(mocked(resuming.still_argus_s), "side_effect",
                                    RuntimeError(SOME_FINDING_ON_THE_ESTATE))),
            an_action_taking_incident := a_resumed_incident()
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming,
                               advance_action=advance_action,
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_action_taking_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(all_of(
            _it_was_not_watched(resuming),
            the_incident_was_escalated(),
            the_walk_says(f"{NOBODY_CAN_SAY_IT_STILL_STANDS}: {SOME_FINDING_ON_THE_ESTATE}"),
            _the_claim_was_not_advanced(advance_action),
            nothing_was_completed(complete_action)
        ))


@pytest.mark.unit
def test_a_change_told_as_made_whose_read_found_the_run_lost_stops_the_walk(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    advance_action: MagicMock,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # The incident is another claim's walk now: raised, with nothing recorded
    # and nothing said by this one.
    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None,
                progress=ActionProgress.PERFORMED, undo_descriptor=THE_WAY_BACK_THE_ROW_KEPT,
                performed_at=SOME_MOMENT_IT_WAS_MADE),
            calling(lambda: setattr(mocked(resuming.still_argus_s), "side_effect",
                                    RunLost(A_NEWER_CLAIM_HOLDS_THE_RUN))),
            an_action_taking_incident := a_resumed_incident()
        ) \
        .when(attempting(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming,
                               advance_action=advance_action,
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_action_taking_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        ))) \
        .then(all_of(
            an_error_was_raised(RunLost),
            no_action_row_was_completed(complete_action)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("change_found", "words"), [
    pytest.param(False, CHANGED_SINCE_IT_WAS_MADE, id="changed-since"),
    pytest.param(None, NOBODY_CAN_SAY_IT_STILL_STANDS, id="nobody-can-say")
])
def test_a_change_told_as_made_and_found_not_argus_s_is_announced_before_it_is_handed_over(
    *, change_found: bool | None,
    words: str,
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # Whatever the estate says now, the change was made: where the dead worker
    # died before announcing it, the line is on file, dated when it was made,
    # before the incident goes to a person.
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None,
                progress=ActionProgress.PERFORMED, undo_descriptor=THE_WAY_BACK_THE_ROW_KEPT,
                performed_at=SOME_MOMENT_IT_WAS_MADE),
            calling(lambda: _it_was_found(resuming, ChangeFound(
                still_argus_s=change_found, found=SOME_FINDING_ON_THE_ESTATE))),
            an_action_taking_incident := a_resumed_incident()
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming,
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               publisher=published.append,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_action_taking_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(all_of(
            _the_actions_announced_were_at([SOME_MOMENT_IT_WAS_MADE], published),
            the_incident_was_escalated(),
            the_walk_says(f"{words}: {SOME_FINDING_ON_THE_ESTATE}")
        ))


@pytest.mark.unit
def test_a_change_told_as_made_with_no_plan_is_asked_after_on_its_way_back_alone(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # Every kind but a flag asks of the change alone: a row that kept no plan
    # is asked after all the same, and watched where it still stands - not
    # handed over for a plan its read never needed.
    no_plan = None

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None, planned=no_plan,
                progress=ActionProgress.PERFORMED, undo_descriptor=ITS_PLAN.descriptor,
                performed_at=SOME_MOMENT_IT_WAS_MADE),
            an_action_taking_incident := a_resumed_incident(
                proposing=A_CHANGE_THAT_SUSPENDS_FIRST)
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming,
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_action_taking_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(all_of(
            _it_was_checked_whether_still_argus_s(no_plan, ITS_PLAN.descriptor, resuming),
            the_ending_reported_is(Confirmed())
        ))


@pytest.mark.unit
def test_a_change_told_as_made_is_watched_from_its_claim(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # The worker died in the wait, and this one watches minutes after the write.
    # Neither the moment it begins watching nor the one the row says the change
    # was made is known to come before the write was sent; the claim is, and is
    # later than its plan's read.
    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None,
                planned=THE_PLAN_THE_ROW_KEPT, progress=ActionProgress.PERFORMED,
                undo_descriptor=THE_WAY_BACK_THE_ROW_KEPT, performed_at=SOME_MOMENT_IT_WAS_MADE),
            calling(lambda: _it_was_found(resuming, ChangeFound(still_argus_s=True))),
            calling(lambda: _the_watch_came_back(resuming, an_outcome(Verdict.CONFIRMED))),
            an_action_taking_incident := a_resumed_incident()
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming,
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_action_taking_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(
            _the_change_was_watched_from(SOME_MOMENT_THE_CLAIM_WAS_WRITTEN, resuming)
        )


@pytest.mark.unit
def test_a_claim_found_made_is_watched_from_its_claim_not_from_when_the_estate_says_it_was_made(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # The worker died after its write and before the row said so; the estate
    # says the change was made, dated a minute after the claim - a write whose
    # answer came back across a minute. That date is when the change was said,
    # which is what the record keeps; the watch is dated from the claim, the
    # last moment known to come before the write was sent.
    its_plan = a_plan_of(an_action_with_an_undo_descriptor())

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None, planned=its_plan),
            calling(lambda: _it_was_found_made(resuming, Made(
                descriptor=its_plan.descriptor,
                made_at=SOME_MOMENT_IN_THE_MINUTE_AFTER_THE_CLAIM))),
            calling(lambda: _the_watch_came_back(resuming, an_outcome(Verdict.CONFIRMED))),
            an_action_taking_incident := a_resumed_incident()
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming,
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_action_taking_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(
            _the_change_was_watched_from(SOME_MOMENT_THE_CLAIM_WAS_WRITTEN, resuming)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("progress", "undo_descriptor", "put_back_because"), [
    pytest.param(ActionProgress.PERFORMED, None, None, id="made-with-no-way-back"),
    pytest.param(ActionProgress.PUTTING_BACK, None, SOME_FINDING,
                 id="owed-back-with-no-way-back"),
    pytest.param(ActionProgress.PUTTING_BACK, THE_WAY_BACK_THE_ROW_KEPT, None,
                 id="owed-back-with-no-reason")
])
def test_a_row_said_made_that_keeps_nothing_to_go_on_is_handed_over_as_never_recorded(
    progress: ActionProgress,
    undo_descriptor: UndoDescriptor | None,
    put_back_because: str | None,
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # A change made with nothing that puts it back, or owed back with no reason
    # the watch gave: nothing to ask after it with, nothing to put it back for.
    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None, progress=progress,
                undo_descriptor=undo_descriptor, performed_at=SOME_MOMENT_IT_WAS_MADE,
                put_back_because=put_back_because),
            an_action_taking_incident := a_resumed_incident()
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming,
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_action_taking_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(all_of(
            the_action_was_not_taken(take),
            the_incident_was_escalated(),
            the_walk_says(A_CHANGE_MADE_AND_NEVER_RECORDED),
            nothing_was_read_of_the_estate(resuming),
            nothing_was_completed(complete_action)
        ))


@pytest.mark.unit
def test_a_row_not_performed_with_no_outcome_is_handed_over_as_unaccountable(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # A row no walk writes: not performed, and nothing recorded against it.
    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None,
                progress=ActionProgress.NOT_PERFORMED),
            an_action_taking_incident := a_resumed_incident()
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming,
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_action_taking_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(all_of(
            the_action_was_not_taken(take),
            the_incident_was_escalated(),
            the_walk_says(A_CHANGE_NOBODY_CAN_ACCOUNT_FOR),
            nothing_was_read_of_the_estate(resuming),
            nothing_was_completed(complete_action)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("wanted", "recorded"), [
    pytest.param(True, Verdict.NOT_ATTEMPTED, id="still-wanted"),
    pytest.param(False, Verdict.STOPPED, id="nobody-wants-it-any-more")
])
def test_a_claim_with_no_plan_whose_fresh_plan_is_refused_records_the_refusal(
    *, wanted: bool,
    recorded: Verdict,
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # The dead worker's plan was refused and so is this walk's: nothing was
    # written, so nothing is asked of the estate, and the refusal is the
    # attempt - or the stop, where a person ended the incident since.
    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None, planned=None),
            calling(lambda: setattr(still_wanted, "return_value", wanted)),
            an_action_taking_incident := a_resumed_incident(
                proposing=A_CHANGE_THAT_SUSPENDS_FIRST)
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming,
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_action_taking_incident),
            planned=None,
            refused=a_plan_refused_as(Verdict.NOT_ATTEMPTED)
        )) \
        .then(all_of(
            the_action_was_not_taken(take),
            nothing_was_read_of_the_estate(resuming),
            the_action_row_records_the_outcome(recorded, complete_action),
            the_action_row_records_whether_it_was_performed(expected=False,
                                                            complete_action=complete_action)
        ))


@pytest.mark.unit
def test_a_claim_with_no_plan_has_this_walk_s_plan_written_onto_it_before_the_write(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # The plan lives on the claim, and the write compares with it: a walk
    # resumed after this one dies asks after the change on the plan it was
    # taken on, so the plan is on the claim before anything is asked or written.
    happened: list[str] = []

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None, planned=None),
            calling(lambda: _noting_each_step_of(resuming, happened)),
            calling(lambda: _noting_the_plan_put_on_the_claim(resuming, happened)),
            calling(lambda: the_action_came_back(take, Verdict.CONFIRMED)),
            calling(lambda: noting_when_it_is_taken(take, happened)),
            an_action_taking_incident := a_resumed_incident(
                proposing=A_CHANGE_THAT_SUSPENDS_FIRST)
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming,
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_action_taking_incident),
            planned=ITS_PLAN,
            refused=None
        )) \
        .then(all_of(
            _the_claim_was_planned_as(an_action_taking_incident, ITS_PLAN, resuming),
            happened_in_order(happened, [PLANNED_THE_CLAIM, "read whether made", "taken"])
        ))


@pytest.mark.unit
def test_a_claim_with_no_plan_whose_plan_cannot_be_written_onto_it_is_not_taken(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # A write made with the plan nowhere on the claim would leave a walk
    # resumed after this one to plan again, and read a change that landed as
    # never attempted. So the run fails here: nothing is asked of the estate,
    # and nothing written - its escalation is all it costs.
    dont_care_failure = "the database went away"

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None, planned=None),
            calling(lambda: setattr(mocked(resuming.plan_the_claim), "side_effect",
                                    RuntimeError(dont_care_failure))),
            an_action_taking_incident := a_resumed_incident(
                proposing=A_CHANGE_THAT_SUSPENDS_FIRST)
        ) \
        .when(attempting(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming,
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_action_taking_incident),
            planned=ITS_PLAN,
            refused=None
        ))) \
        .then(all_of(
            an_error_was_raised(RuntimeError),
            the_action_was_not_taken(take),
            nothing_was_read_of_the_estate(resuming)
        ))


# What a case notes when the walk writes its plan onto a claim.
PLANNED_THE_CLAIM = "planned the claim"


def _noting_the_plan_put_on_the_claim(resuming: ports.Resuming, happened: list[str]) -> None:
    def planning(*dont_care_args: object, **dont_care_keywords: object) -> None:
        happened.append(PLANNED_THE_CLAIM)

    mocked(resuming.plan_the_claim).side_effect = planning


def _the_claim_was_planned_as(state: IncidentState,
                              planned: Planned[Any],
                              resuming: ports.Resuming) -> Assertion[StateDelta]:
    """The claim on this incident's candidate was given `planned`, once."""
    def assertion(dont_care_result: StateDelta) -> bool:
        assert state.cursor.hypothesis is not None
        given = [(call.args, call.kwargs)
                 for call in mocked(resuming.plan_the_claim).call_args_list]
        flattened = [tuple(args) + tuple(keywords.values()) for args, keywords in given]
        wanted = (state.incident_id, state.cursor.hypothesis.id, planned)

        if flattened != [wanted]:
            raise AssertionError(
                f"Expected the claim given the plan {wanted} once, got {flattened}."
            )

        return True

    return assertion


def _an_incident_dated_only_by(source: str, instant: datetime) -> IncidentState:
    """A resumed incident whose beginning only `source` states: the
    investigation's minute, the minute the alert stated, or the alert's own
    time."""
    state = a_mitigating_incident(proposing=an_action_with_an_undo_descriptor())

    match source:
        case "investigation":
            return state.model_copy(update={"history": state.history.model_copy(update={
                "onset": EstablishedOnset(minute=the_minute_stated(instant),
                                          how_known=HowTheMinuteIsKnown.MEASURED)})})
        case "stated-onset":
            return state.model_copy(update={
                "history": state.history.model_copy(update={"onset": None}),
                "alert": state.alert.model_copy(
                    update={"stated_onset": instant, "started_at": None})})
        case "alert":
            return state.model_copy(update={
                "history": state.history.model_copy(update={"onset": None}),
                "alert": state.alert.model_copy(
                    update={"stated_onset": None, "started_at": instant})})

    raise AssertionError(f"Expected a source of an incident's beginning, got [{source}].")


def _an_incident_nothing_dates() -> IncidentState:
    """A resumed incident with no minute measured, none stated, and no time on
    its alert."""
    state = a_mitigating_incident(proposing=an_action_with_an_undo_descriptor())

    return state.model_copy(update={
        "history": state.history.model_copy(update={"onset": None}),
        "alert": state.alert.model_copy(update={"stated_onset": None, "started_at": None})})


@pytest.mark.unit
@pytest.mark.parametrize("source", ["investigation", "stated-onset", "alert"])
def test_a_change_told_as_made_is_not_watched_once_the_metrics_cannot_reach_back(
    source: str,
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # The watch compares the service with how it was before the incident, and
    # the metrics are kept only so far back. Where the incident began is the
    # investigation's minute, else the one the alert stated, else when the alert
    # fired - the same instant whichever states it.
    an_onset_past_what_is_kept = SOME_NOW - THE_METRICS_KEPT - timedelta(minutes=1)

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None,
                progress=ActionProgress.PERFORMED, undo_descriptor=THE_WAY_BACK_THE_ROW_KEPT,
                performed_at=SOME_MOMENT_IT_WAS_MADE),
            an_incident_long_begun := _an_incident_dated_only_by(source,
                                                                 an_onset_past_what_is_kept)
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_incident_long_begun,
            an_earlier_claim,
            _collaborators_for(an_incident_long_begun,
                               take=take,
                               resuming=resuming,
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_incident_long_begun),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(all_of(
            _it_was_not_watched(resuming),
            the_incident_was_escalated(),
            the_walk_says(THE_METRICS_NO_LONGER_REACH_BACK)
        ))


@pytest.mark.unit
def test_a_change_told_as_made_is_watched_while_the_metrics_reach_back_to_the_very_minute(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # Within means within: the oldest minute the metrics keep is still kept.
    an_onset_at_the_edge = SOME_NOW - THE_METRICS_KEPT

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None,
                progress=ActionProgress.PERFORMED, undo_descriptor=THE_WAY_BACK_THE_ROW_KEPT,
                performed_at=SOME_MOMENT_IT_WAS_MADE),
            an_incident_begun_at_the_edge := a_resumed_incident(began=an_onset_at_the_edge)
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_incident_begun_at_the_edge,
            an_earlier_claim,
            _collaborators_for(an_incident_begun_at_the_edge,
                               take=take,
                               resuming=resuming,
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_incident_begun_at_the_edge),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(_the_change_was_watched_as(
            an_action_with_an_undo_descriptor(),
            Performed(said=WHAT_THE_REVERT_SAID, undo_descriptor=THE_WAY_BACK_THE_ROW_KEPT),
            resuming))


@pytest.mark.unit
@pytest.mark.parametrize("on_file", [False, True], ids=["none-on-file", "one-on-file"])
def test_a_change_told_as_made_is_announced_only_where_no_announcement_is_on_file(
    *, on_file: bool,
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # The dead worker told the claim the change was made, then announced it -
    # and may have died in between. Where it did, the line is announced now,
    # dated when the change was made.
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None,
                progress=ActionProgress.PERFORMED, undo_descriptor=THE_WAY_BACK_THE_ROW_KEPT,
                performed_at=SOME_MOMENT_IT_WAS_MADE),
            calling(lambda: _an_announcement_is_on_file(resuming) if on_file else None),
            an_action_taking_incident := a_resumed_incident()
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_action_taking_incident,
            an_earlier_claim,
            _collaborators_for(an_action_taking_incident,
                               take=take,
                               resuming=resuming,
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               publisher=published.append,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_action_taking_incident),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(all_of(
            _it_was_asked_whether_announced_for(an_action_taking_incident, resuming),
            _the_actions_announced_were_at([] if on_file else [SOME_MOMENT_IT_WAS_MADE],
                                           published)
        ))


@pytest.mark.unit
def test_a_change_told_as_made_of_an_incident_nothing_dates_is_watched(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # Nothing states when it began - no minute measured, none stated, no time on
    # the alert - so no window can be said to have passed it: watched, as the
    # live walk watches such an incident.
    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None,
                progress=ActionProgress.PERFORMED, undo_descriptor=THE_WAY_BACK_THE_ROW_KEPT,
                performed_at=SOME_MOMENT_IT_WAS_MADE),
            an_incident_nothing_dates := _an_incident_nothing_dates()
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_incident_nothing_dates,
            an_earlier_claim,
            _collaborators_for(an_incident_nothing_dates,
                               take=take,
                               resuming=resuming,
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               now=the_clock_at(SOME_NOW)),
            admission=_the_admission_of(an_incident_nothing_dates),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(_the_change_was_watched_as(
            an_action_with_an_undo_descriptor(),
            Performed(said=WHAT_THE_REVERT_SAID, undo_descriptor=THE_WAY_BACK_THE_ROW_KEPT),
            resuming))


# ---- receipts (spec §4 principle 6) ----


@pytest.mark.unit
def test_a_resumed_walk_reads_and_watches_under_the_incident_s_receipts(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # A walk resumed after its worker died asks the estate whether the claim's
    # change was made, and watches it - calls out of the process like any
    # other, and filed under the same incident.
    its_plan = a_plan_of(A_ROLLBACK_NOBODY_LISTED)
    receipts: Kept[ReplayEntry] = Kept()

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None, planned=its_plan),
            calling(lambda: _it_was_found_made(resuming, Made(
                descriptor=its_plan.descriptor,
                made_at=SOME_MOMENT_THE_ESTATE_SAYS_IT_WAS_MADE))),
            calling(lambda: _the_watch_came_back(resuming, an_outcome(Verdict.CONFIRMED))),
            an_incident_resumed := a_resumed_incident(proposing=A_ROLLBACK_NOBODY_LISTED)
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_incident_resumed,
            an_earlier_claim,
            _collaborators_for(an_incident_resumed,
                               take=take,
                               resuming=resuming,
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               now=the_clock_at(SOME_NOW),
                               recorder=receipts.take),
            admission=_the_admission_of(an_incident_resumed),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(all_of(
            it_was_handed_the_receipts_of(an_incident_resumed,
                                          mocked(resuming.whether_it_was_made), receipts),
            it_was_handed_the_receipts_of(an_incident_resumed, mocked(resuming.watch),
                                          receipts)
        ))


@pytest.mark.unit
def test_a_resumed_walk_asks_whether_its_change_still_stands_under_the_incident_s_receipts(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    its_plan = a_plan_of(A_ROLLBACK_NOBODY_LISTED)
    receipts: Kept[ReplayEntry] = Kept()

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None, planned=its_plan,
                progress=ActionProgress.PERFORMED, undo_descriptor=its_plan.descriptor,
                performed_at=SOME_MOMENT_IT_WAS_MADE),
            calling(lambda: _it_was_found(resuming, ChangeFound(still_argus_s=True))),
            calling(lambda: _the_watch_came_back(resuming, an_outcome(Verdict.CONFIRMED))),
            an_incident_resumed := a_resumed_incident(proposing=A_ROLLBACK_NOBODY_LISTED)
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_incident_resumed,
            an_earlier_claim,
            _collaborators_for(an_incident_resumed,
                               take=take,
                               resuming=resuming,
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               now=the_clock_at(SOME_NOW),
                               recorder=receipts.take),
            admission=_the_admission_of(an_incident_resumed),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(
            it_was_handed_the_receipts_of(an_incident_resumed,
                                          mocked(resuming.still_argus_s), receipts)
        )


@pytest.mark.unit
def test_a_change_owed_back_is_put_back_under_the_incident_s_receipts(
    take: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    acting_for: ports.ActingFor,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    its_plan = a_plan_of(A_ROLLBACK_NOBODY_LISTED)
    receipts: Kept[ReplayEntry] = Kept()

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(
                nothing_recorded=None,
                progress=ActionProgress.PUTTING_BACK, undo_descriptor=its_plan.descriptor,
                performed_at=SOME_MOMENT_IT_WAS_MADE, put_back_because=SOME_FINDING),
            an_incident_resumed := a_resumed_incident(proposing=A_ROLLBACK_NOBODY_LISTED)
        ) \
        .when(lambda: the_earlier_attempt_resumed(
            an_incident_resumed,
            an_earlier_claim,
            _collaborators_for(an_incident_resumed,
                               take=take,
                               resuming=resuming,
                               advance_action=an_advance_nobody_checks(),
                               owe_a_put_back=an_owing_nobody_checks(),
                               complete_action=complete_action,
                               record_outcome=record_outcome,
                               acting_for=acting_for,
                               still_wanted=still_wanted,
                               now=the_clock_at(SOME_NOW),
                               recorder=receipts.take),
            admission=_the_admission_of(an_incident_resumed),
            planned=DONT_CARE_PLAN,
            refused=None
        )) \
        .then(
            it_was_handed_the_receipts_of(an_incident_resumed, mocked(resuming.settle),
                                          receipts)
        )
