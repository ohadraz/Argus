"""Performing the action the gate admitted, and recording what came of it.

The node reports the verdict it measured and never a status: where the incident
stands as a result is a conclusion drawn from it one place further out, and
drawing it here is how the same verdict came to mean two different statuses in
two places.

The claim on an action is written before the action and outlives the worker that
wrote it, so a walk refused the claim is a walk that has been resumed inside this
node. What it does next is the resume's (`test_resuming.py`): the node reads the
claim and hands it over, with what it was handed to act with, the autonomy
policy's answer and this walk's own plan.

Before either, the action is planned: the change it will make, worked out by the
write tier from the estate as it stands, is written onto the claim, and the
action is taken on it. A plan the tier refuses is recorded as the attempt, as
the same refusal from the write was.

The steps the node shares with a resumed walk are tested through it here and
said on their own in `test_attempting.py`: what the verification wait is
handed, what the claim is told as the change is made or owed back, and what
the change is announced as.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from itertools import count
from typing import Any, cast
from unittest.mock import MagicMock, create_autospec

import pytest
from argus_testkit import (
    Assertion,
    Kept,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    calling,
    one_record_was_logged,
)
from core import RunLost
from core.autonomy import Admitted
from core.events import (
    ActionRefused,
    ActionTaken,
    IncidentEvent,
    PlatformUnavailable,
    Publisher,
    VerdictReached,
    nobody,
)
from core.models import (
    DEPLOYMENT_PLATFORM,
    FLAG_PROVIDER,
    Action,
    ActionProgress,
    Actor,
    AlreadyClaimed,
    Claimed,
    DiscardCacheEntries,
    FlagUndo,
    Hypothesis,
    IncidentStatus,
    Outcome,
    Planned,
    Refusal,
    ReplicaUndo,
    RestartService,
    RollBackDeployment,
    ScaleOut,
    SubjectOpen,
    UndoDescriptor,
    Undone,
    Verdict,
    the_actions_through,
    why_it_was_refused,
)
from core.replay import CallType, ReplayEntry
from mitigation import ChangeMade, PutBackOwed
from orchestrator.walk import ports
from orchestrator.walk.attempting import AttemptCollaborators
from orchestrator.walk.deltas import StateDelta
from orchestrator.walk.mitigating import ResumeTheAttempt, mitigation_node, route_after_mitigation
from orchestrator.walk.routes import ESCALATED_ROUTE, FIXING_ROUTE, NEXT_CANDIDATE_ROUTE
from orchestrator.walk.state import CandidateCursor, Confirmed, Ending, Escalated, IncidentState

from orchestrator_test.framework.assertions import (
    A_PROBE,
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
    the_completion,
    the_ending_reported_is,
    the_incident_was_escalated,
    the_route_is,
    the_sentence_said_is,
    the_verdict_s_line_says_why_it_was_not_performed,
    the_walk_carries_no_moment_of_change,
    the_walk_goes_on,
    the_walk_says,
)
from orchestrator_test.framework.builders import (
    DONT_CARE_FLAG,
    SOME_APPLICATION,
    SOME_MOMENT_THE_CLAIM_WAS_WRITTEN,
    SOME_MOMENT_THE_PLAN_WAS_READ,
    SOME_NOW,
    SOME_REFUSAL_AT_THE_PLAN,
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
    an_incident_in,
    an_owing_nobody_checks,
    nobody_wants_it_any_more,
    noting_when_it_is_taken,
    resuming_nobody_checks,
    the_action_came_back,
    the_claim_cannot_be_written,
    the_claim_is_refused_for_a_lost_run,
    the_clock_at,
    the_put_back_cannot_be_owed,
    the_put_back_is_refused_for_a_lost_run,
)

SOME_FLAG_THE_CANDIDATE_BLAMES = "monthly-spend-feature"
DONT_CARE_MOMENT_IT_WAS_TAKEN = datetime(2026, 9, 4, 22, 16, tzinfo=UTC)
# The number of a candidate a later round put forward - any but the first.
SOME_LATER_CANDIDATE_S_NUMBER = 3
# What the watch found that left a change owing its put-back, in its words.
SOME_FINDING = "the rule that fired was still firing when the time it allows ran out"

# How this walk hands an action over when the tier was asked, never answered,
# and could not be asked again without doing the thing twice.
A_CHANGE_LOST_AFTER_IT_WAS_ASKED_FOR = ("this action was asked for and its answer never came "
                                        "back, so nothing can say whether it was carried out")

# The action row a claim answers with where this walk wins it.
THE_ACTION_THIS_WALK_CLAIMED = "6f1c1d2e-0000-4000-8000-0000000000a1"

# A plan nothing in a case reads, for the cases about something else.
DONT_CARE_PLAN = Planned(descriptor=FlagUndo(flag=DONT_CARE_FLAG, was_enabled=True),
                         since=SOME_MOMENT_THE_PLAN_WAS_READ)


@pytest.fixture
def record_action() -> MagicMock:
    """A claim this walk wins, unless a case says an earlier attempt won it."""
    claimed = cast(MagicMock, create_autospec(ports.RecordAction, instance=True))
    claimed.return_value = Claimed(action_id=THE_ACTION_THIS_WALK_CLAIMED)

    return claimed


@pytest.fixture
def already_taken() -> MagicMock:
    return cast(MagicMock, create_autospec(ports.ActionAlreadyTaken, instance=True))


@pytest.mark.unit
def test_a_confirmed_action_ends_the_walk_confirmed(
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    Scenario() \
        .given(
            calling(lambda: the_action_came_back(take, Verdict.CONFIRMED)),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      take=take,
                                      plan_action=_a_plan_nobody_checks(),
                                      resuming=resuming_nobody_checks(),
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      record_action=record_action,
                                      complete_action=complete_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=_a_resume_nobody_checks(),
                                      still_wanted=still_wanted)) \
        .then(the_ending_reported_is(Confirmed()))


@pytest.mark.unit
@pytest.mark.parametrize("verdict", [Verdict.CONFIRMED, Verdict.REFUTED])
def test_the_verdict_an_action_reached_is_logged(
    verdict: Verdict,
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock,
    caplog: pytest.LogCaptureFixture
) -> None:
    # What an experiment on production found. A refuted one moves no status -
    # the walk goes on to the next candidate - so without this line nothing
    # says the change was made, measured and found wanting.
    Scenario() \
        .given(
            calling(lambda: caplog.set_level(logging.INFO)),
            calling(lambda: the_action_came_back(take, verdict)),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      take=take,
                                      plan_action=_a_plan_nobody_checks(),
                                      resuming=resuming_nobody_checks(),
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      record_action=record_action,
                                      complete_action=complete_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=_a_resume_nobody_checks(),
                                      still_wanted=still_wanted)) \
        .then(
            one_record_was_logged(caplog, "orchestrator.walk.mitigating", logging.INFO,
                                  "verdict reached", values={"verdict": verdict})
        )


@pytest.mark.unit
def test_what_is_recorded_is_what_the_action_acted_on_not_what_the_candidate_called_it(
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    # The candidate describes the fault in prose - "io-shop process heap
    # (memory_used_bytes / heap of 2048MiB limit)" is one a model wrote - and
    # the row is the account of what was changed. Recording the description
    # there leaves the write-up quoting something nobody did, and leaves the
    # per-subject cap counting a phrase that comes out different every round,
    # so a restart loop would never reach it.
    some_restarted_service = "kuki-service"
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            calling(lambda: the_action_came_back(take, Verdict.CONFIRMED)),
            an_action_taking_incident := a_mitigating_incident(
                proposing=RestartService(service=some_restarted_service),
                about=a_candidate_blaming(
                    a_random_id(), "kuki heap (memory_used_bytes / heap of 2048MiB limit)"
                )
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      take=take,
                                      plan_action=_a_plan_nobody_checks(),
                                      resuming=resuming_nobody_checks(),
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      record_action=record_action,
                                      complete_action=complete_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=_a_resume_nobody_checks(),
                                      still_wanted=still_wanted,
                                      publisher=published.append)) \
        .then(_the_subject_recorded_is(
            some_restarted_service, record_action, published
        ))


@pytest.mark.unit
def test_the_claim_is_dated_on_the_walks_clock_before_the_action_is_announced(
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    # The claim is written before the agent taking the action is called in,
    # and the announcement after. Dated by one reading taken at the claim, the
    # announcement put the roll-back before the agent that took it. A clock
    # that moves on every reading tells the two apart.
    published: list[IncidentEvent] = []
    readings = count()

    def a_clock_that_moves() -> datetime:
        return SOME_MOMENT_THE_CLAIM_WAS_WRITTEN + timedelta(milliseconds=400 * next(readings))

    Scenario() \
        .given(
            calling(lambda: the_action_came_back(take, Verdict.CONFIRMED)),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      take=take,
                                      plan_action=_a_plan_nobody_checks(),
                                      resuming=resuming_nobody_checks(),
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      record_action=record_action,
                                      complete_action=complete_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=_a_resume_nobody_checks(),
                                      still_wanted=still_wanted,
                                      publisher=published.append,
                                      now=a_clock_that_moves)) \
        .then(_the_claim_is_dated_before_the_announcement(record_action, published))


@pytest.mark.unit
def test_a_refuted_action_carries_what_the_wait_judged_for_the_next_round(
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    # A later round is told each attempt and why it did not help. "The rule
    # kept firing" and "nothing in the window ever departed" are different
    # evidence about the cause, and the walk is the only thing between the
    # wait that judged it and the round that reads it.
    some_reason = (
        "the rule that fired was still firing when the time it allows ran out"
    )

    Scenario() \
        .given(
            calling(lambda: the_action_came_back(take, Verdict.REFUTED, because=some_reason)),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      take=take,
                                      plan_action=_a_plan_nobody_checks(),
                                      resuming=resuming_nobody_checks(),
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      record_action=record_action,
                                      complete_action=complete_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=_a_resume_nobody_checks(),
                                      still_wanted=still_wanted)) \
        .then(_the_reason_reported_is(some_reason))


@pytest.mark.unit
def test_a_refuted_action_leaves_the_walk_going_on_with_the_verdict_on_its_row(
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    Scenario() \
        .given(
            calling(lambda: the_action_came_back(take, Verdict.REFUTED)),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      take=take,
                                      plan_action=_a_plan_nobody_checks(),
                                      resuming=resuming_nobody_checks(),
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      record_action=record_action,
                                      complete_action=complete_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=_a_resume_nobody_checks(),
                                      still_wanted=still_wanted)) \
        .then(all_of(
            the_walk_goes_on(),
            the_action_row_records_the_outcome(Verdict.REFUTED, complete_action)
        ))


@pytest.mark.unit
def test_an_escalated_outcome_ends_the_walk_escalated(
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    Scenario() \
        .given(
            calling(lambda: the_action_came_back(take, Verdict.ESCALATED)),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      take=take,
                                      plan_action=_a_plan_nobody_checks(),
                                      resuming=resuming_nobody_checks(),
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      record_action=record_action,
                                      complete_action=complete_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=_a_resume_nobody_checks(),
                                      still_wanted=still_wanted)) \
        .then(the_ending_reported_is(Escalated()))


@pytest.mark.unit
def test_an_unavailable_platform_is_published_where_the_walk_learnt_it(
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    # Here because here is where it was learnt, and before the candidate that
    # follows. The stream is read as a story in the order it happened, so an
    # event explaining why later candidates went untried is only an explanation
    # if it stands before them.
    #
    # Published by the walk rather than by the tier whose call failed: the tier
    # reported a failed call, which is not yet the fact that a platform is
    # unavailable to *this incident*, and a tier publishing against an incident
    # would be publishing about work it cannot see the shape of.
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            calling(lambda: the_action_came_back(
                take, Verdict.PLATFORM_UNREACHABLE
            )),
            a_rollback_taking_incident := a_mitigating_incident(
                proposing=_a_rollback_action()
            )
        ) \
        .when(lambda: mitigation_node(a_rollback_taking_incident,
                                      take=take,
                                      plan_action=_a_plan_nobody_checks(),
                                      resuming=resuming_nobody_checks(),
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      record_action=record_action,
                                      complete_action=complete_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=_a_resume_nobody_checks(),
                                      still_wanted=still_wanted,
                                      publisher=published.append)) \
        .then(_the_platform_was_published_as_unavailable(
            DEPLOYMENT_PLATFORM, the_actions_through(DEPLOYMENT_PLATFORM), published
        ))


@pytest.mark.unit
def test_an_escalated_action_publishes_nothing_about_a_platform(
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    # The half that keeps the claim above honest. A walk that published this on
    # every failure would tell a reader four actions went away whenever one call
    # was refused, and the record would be wrong about the only thing this event
    # exists to say.
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            calling(lambda: the_action_came_back(take, Verdict.ESCALATED)),
            a_rollback_taking_incident := a_mitigating_incident(
                proposing=_a_rollback_action()
            )
        ) \
        .when(lambda: mitigation_node(a_rollback_taking_incident,
                                      take=take,
                                      plan_action=_a_plan_nobody_checks(),
                                      resuming=resuming_nobody_checks(),
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      record_action=record_action,
                                      complete_action=complete_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=_a_resume_nobody_checks(),
                                      still_wanted=still_wanted,
                                      publisher=published.append)) \
        .then(_no_platform_was_published_as_unavailable(published))


@pytest.mark.unit
def test_an_unreachable_platform_is_recorded_against_the_walk(
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    # The one fact this verdict carries that no other does, and the walk cannot
    # re-derive it later: by the time the next candidate is chosen, all that is
    # left of the attempt is a verdict, and a verdict does not say which platform
    # failed to answer. So it is written down where it was learnt.
    Scenario() \
        .given(
            calling(lambda: the_action_came_back(
                take, Verdict.PLATFORM_UNREACHABLE
            )),
            a_rollback_taking_incident := a_mitigating_incident(
                proposing=_a_rollback_action()
            )
        ) \
        .when(lambda: mitigation_node(a_rollback_taking_incident,
                                      take=take,
                                      plan_action=_a_plan_nobody_checks(),
                                      resuming=resuming_nobody_checks(),
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      record_action=record_action,
                                      complete_action=complete_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=_a_resume_nobody_checks(),
                                      still_wanted=still_wanted)) \
        .then(all_of(
            the_walk_goes_on(),
            _the_platforms_recorded_as_unreachable([DEPLOYMENT_PLATFORM])
        ))


@pytest.mark.unit
def test_the_platform_recorded_is_the_one_the_action_acted_through(
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    # Derived from the action, not named. The same verdict off a flag revert means
    # the flag provider is what did not answer, and a node that wrote the
    # deployment platform either way would have the walk pass over three
    # candidates that were never affected - and keep reaching for the one that
    # was.
    Scenario() \
        .given(
            calling(lambda: the_action_came_back(
                take, Verdict.PLATFORM_UNREACHABLE
            )),
            a_flag_reverting_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            )
        ) \
        .when(lambda: mitigation_node(a_flag_reverting_incident,
                                      take=take,
                                      plan_action=_a_plan_nobody_checks(),
                                      resuming=resuming_nobody_checks(),
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      record_action=record_action,
                                      complete_action=complete_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=_a_resume_nobody_checks(),
                                      still_wanted=still_wanted)) \
        .then(_the_platforms_recorded_as_unreachable([FLAG_PROVIDER]))


@pytest.mark.unit
def test_an_escalated_action_says_nothing_about_any_platform(
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    # The half that keeps the two above honest. A node that recorded a platform on
    # every failure would write one off whenever a single call was refused, and
    # four mitigations would go out of reach on the strength of one rejection.
    Scenario() \
        .given(
            calling(lambda: the_action_came_back(take, Verdict.ESCALATED)),
            a_rollback_taking_incident := a_mitigating_incident(
                proposing=_a_rollback_action()
            )
        ) \
        .when(lambda: mitigation_node(a_rollback_taking_incident,
                                      take=take,
                                      plan_action=_a_plan_nobody_checks(),
                                      resuming=resuming_nobody_checks(),
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      record_action=record_action,
                                      complete_action=complete_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=_a_resume_nobody_checks(),
                                      still_wanted=still_wanted)) \
        .then(_nothing_was_recorded_as_unreachable())


@pytest.mark.unit
def test_the_action_row_records_the_undo_descriptor_the_write_returned(
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    # The descriptor the write tier returned, not the one proposed: it is the
    # record of what actually changed, and it is what a human reading the
    # incident afterwards would have to act on.
    some_undo_descriptor = FlagUndo(flag=SOME_FLAG_THE_CANDIDATE_BLAMES,
                                    was_enabled=False,
                                    environment="production")

    Scenario() \
        .given(
            calling(lambda: the_action_came_back(take,
                                                 Verdict.CONFIRMED,
                                                 some_undo_descriptor)),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      take=take,
                                      plan_action=_a_plan_nobody_checks(),
                                      resuming=resuming_nobody_checks(),
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      complete_action=complete_action,
                                      record_action=record_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=_a_resume_nobody_checks(),
                                      still_wanted=still_wanted)) \
        .then(the_action_row_records_the_way_back(some_undo_descriptor,
                                                  complete_action))


@pytest.mark.unit
@pytest.mark.parametrize("performed", [True, False], ids=["performed", "never-performed"])
def test_the_action_row_records_whether_the_action_was_performed(
    *, performed: bool,
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    # What says the candidate was tried where nothing was judged: a person's
    # ending stops a test before the write and during the wait alike, and only
    # the second tried the candidate.
    Scenario() \
        .given(
            calling(lambda: the_action_came_back(take, Verdict.STOPPED, judged=False,
                                                 performed=performed)),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor(),
                about=a_determined_hypothesis(a_random_id())
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      take=take,
                                      plan_action=_a_plan_nobody_checks(),
                                      resuming=resuming_nobody_checks(),
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      complete_action=complete_action,
                                      record_action=record_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=_a_resume_nobody_checks(),
                                      still_wanted=still_wanted)) \
        .then(the_action_row_records_whether_it_was_performed(expected=performed,
                                                              complete_action=complete_action))


@pytest.mark.unit
@pytest.mark.parametrize("left_behind_known", [True, False], ids=["known", "not-known"])
def test_the_action_row_records_whether_what_the_attempt_left_is_known(
    *, left_behind_known: bool,
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    # What tells a refusal that asked for no change from one whose answer was
    # lost: both are not performed, both may carry nothing, and only the first
    # may be written up as having changed nothing.
    Scenario() \
        .given(
            calling(lambda: the_action_came_back(take, Verdict.ESCALATED, judged=False,
                                                 performed=False,
                                                 left_behind_known=left_behind_known)),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor(),
                about=a_determined_hypothesis(a_random_id())
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      take=take,
                                      plan_action=_a_plan_nobody_checks(),
                                      resuming=resuming_nobody_checks(),
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      complete_action=complete_action,
                                      record_action=record_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=_a_resume_nobody_checks(),
                                      still_wanted=still_wanted)) \
        .then(the_action_row_records_whether_what_it_left_is_known(
            expected=left_behind_known, complete_action=complete_action
        ))


@pytest.mark.unit
def test_a_candidate_passed_over_untested_keeps_why_on_its_row_and_its_line(
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    # The tier had nowhere to take the action, so nothing was tested - and the
    # tier's own sentence is the one thing a reader of the list or the line has
    # for why this explanation was never tried. Untested, so no verdict on it.
    some_candidate = a_determined_hypothesis(a_random_id())
    some_reason = "[io-shop] has no revision before the one it is running"

    Scenario() \
        .given(
            calling(lambda: the_action_came_back(take, Verdict.NOT_ATTEMPTED, judged=False,
                                                 performed=False,
                                                 not_performed_because=some_reason)),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor(),
                about=some_candidate
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      take=take,
                                      plan_action=_a_plan_nobody_checks(),
                                      resuming=resuming_nobody_checks(),
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      complete_action=complete_action,
                                      record_action=record_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=_a_resume_nobody_checks(),
                                      still_wanted=still_wanted)) \
        .then(all_of(
            the_candidate_was_left_untested_because(some_candidate, some_reason,
                                                    record_outcome),
            the_verdict_s_line_says_why_it_was_not_performed(some_reason, complete_action)
        ))


@pytest.mark.unit
def test_the_action_row_and_its_line_keep_what_putting_it_back_did(
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    # The row, so the cleanup after the incident does not put it back a second
    # time; the line, because nothing else live says the flag went back.
    some_flag_put_back = "was put back ON"

    Scenario() \
        .given(
            calling(lambda: the_action_came_back(take, Verdict.REFUTED,
                                                 undo_descriptor=FlagUndo(
                                                      flag=DONT_CARE_FLAG, was_enabled=True
                                                 ),
                                                 undone=Undone.RESTORED,
                                                 undone_detail=some_flag_put_back)),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor(),
                about=a_determined_hypothesis(a_random_id())
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      take=take,
                                      plan_action=_a_plan_nobody_checks(),
                                      resuming=resuming_nobody_checks(),
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      complete_action=complete_action,
                                      record_action=record_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=_a_resume_nobody_checks(),
                                      still_wanted=still_wanted)) \
        .then(
            _putting_it_back_was_kept_as(Undone.RESTORED, some_flag_put_back, complete_action)
        )


@pytest.mark.unit
@pytest.mark.parametrize("sync_put_back", [True, False, None],
                         ids=["its-sync-came-back", "its-sync-did-not", "nobody-can-say"])
def test_the_action_row_keeps_whether_putting_it_back_restored_its_sync(
    *, sync_put_back: bool | None,
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    # A put-back not established may have left either half of it; the row
    # keeps which, so the account does not name a stopped sync that was resumed.
    dont_care_what_it_said = "was only partly put back"

    Scenario() \
        .given(
            calling(lambda: the_action_came_back(take, Verdict.ESCALATED,
                                                 undo_descriptor=FlagUndo(
                                                      flag=DONT_CARE_FLAG, was_enabled=True
                                                 ),
                                                 undone=Undone.NOT_ESTABLISHED,
                                                 undone_detail=dont_care_what_it_said,
                                                 automated_sync_put_back=sync_put_back)),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor(),
                about=a_determined_hypothesis(a_random_id())
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      take=take,
                                      plan_action=_a_plan_nobody_checks(),
                                      resuming=resuming_nobody_checks(),
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      complete_action=complete_action,
                                      record_action=record_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=_a_resume_nobody_checks(),
                                      still_wanted=still_wanted)) \
        .then(
            _whether_its_sync_came_back_was_kept_as(expected=sync_put_back,
                                                    complete_action=complete_action)
        )


@pytest.mark.unit
def test_a_candidate_abandoned_mid_verification_is_not_recorded_as_tested(
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    # Withdrawn is not a verdict about the hypothesis. The action was taken and
    # then abandoned, so nothing was measured - and marking the candidate tested
    # would leave the incident claiming an explanation was ruled out by an
    # experiment that never finished.
    Scenario() \
        .given(
            calling(lambda: the_action_came_back(take, Verdict.STOPPED)),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor(),
                about=a_determined_hypothesis(a_random_id())
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      take=take,
                                      plan_action=_a_plan_nobody_checks(),
                                      resuming=resuming_nobody_checks(),
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      complete_action=complete_action,
                                      record_action=record_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=_a_resume_nobody_checks(),
                                      still_wanted=still_wanted)) \
        .then(_the_candidate_learned_nothing(record_outcome))


@pytest.mark.unit
def test_a_candidate_nothing_was_measured_for_is_not_recorded_as_tested(
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    # The same claim as the test above it, arriving under a word that does not
    # say so. An action whose window ran out with the service never once read
    # escalates - and so does a refutation whose change could not be put back,
    # which watched the service and found it still bad. One verdict, two
    # opposite experiments, and only the second tested anything.
    #
    # So the row is decided on what the outcome says was judged rather than on
    # the verdict. Marked tested, this candidate would be an explanation the
    # incident claims to have ruled out on no reading at all - and what reads it
    # afterwards is the memory that orders a later incident's candidates.
    Scenario() \
        .given(
            calling(lambda: the_action_came_back(
                take, Verdict.ESCALATED, judged=False
            )),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor(),
                about=a_determined_hypothesis(a_random_id())
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      take=take,
                                      plan_action=_a_plan_nobody_checks(),
                                      resuming=resuming_nobody_checks(),
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      complete_action=complete_action,
                                      record_action=record_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=_a_resume_nobody_checks(),
                                      still_wanted=still_wanted)) \
        .then(_the_candidate_learned_nothing(record_outcome))


@pytest.mark.unit
def test_an_abandoned_action_still_records_what_would_put_it_back(
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    # The candidate learns nothing, but the action row must: the flag is still
    # changed, and the undo descriptor is the only record of what would restore
    # it. Without it the withdrawal has nothing to unwind.
    some_undo_descriptor = FlagUndo(flag=DONT_CARE_FLAG, was_enabled=True)

    Scenario() \
        .given(
            calling(lambda: the_action_came_back(take,
                                                 Verdict.STOPPED,
                                                 some_undo_descriptor)),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor(),
                about=a_determined_hypothesis(a_random_id())
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      take=take,
                                      plan_action=_a_plan_nobody_checks(),
                                      resuming=resuming_nobody_checks(),
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      complete_action=complete_action,
                                      record_action=record_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=_a_resume_nobody_checks(),
                                      still_wanted=still_wanted)) \
        .then(all_of(the_action_row_records_the_outcome((str(Verdict.STOPPED)), complete_action),
                     the_action_row_records_the_way_back(some_undo_descriptor,
                                                         complete_action)))


@pytest.mark.unit
def test_the_candidate_that_was_acted_on_records_what_the_attempt_settled(
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    # An action was taken and the service was measured afterwards, so this
    # candidate was genuinely tested - and the verdict is the answer it was
    # tested for. Without it the incident records a list of explanations and no
    # sign of which one the walk was on.
    some_candidate = a_determined_hypothesis(a_random_id())

    Scenario() \
        .given(
            calling(lambda: the_action_came_back(take, Verdict.REFUTED)),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor(), about=some_candidate
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      take=take,
                                      plan_action=_a_plan_nobody_checks(),
                                      resuming=resuming_nobody_checks(),
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      complete_action=complete_action,
                                      record_action=record_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=_a_resume_nobody_checks(),
                                      still_wanted=still_wanted)) \
        .then(the_candidate_was_tested_and_settled(some_candidate,
                                                   str(Verdict.REFUTED),
                                                   record_outcome))


@pytest.mark.unit
def test_the_moment_an_action_was_taken_travels_with_the_walk(
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    # A later round is told when each attempt was made, beside the flag
    # provider's record of the same change. Dated by the moment the walk moved
    # on from it - after the verification wait - the two disagreed
    # by the length of that wait, and the round read two changes where there
    # was one.
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            calling(lambda: _this_walk_holds_the_claim(record_action)),
            calling(lambda: the_action_came_back(take, Verdict.REFUTED)),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      take=take,
                                      plan_action=_a_plan_nobody_checks(),
                                      resuming=resuming_nobody_checks(),
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      record_action=record_action,
                                      complete_action=complete_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=_a_resume_nobody_checks(),
                                      still_wanted=still_wanted,
                                      publisher=published.append)) \
        .then(_the_walk_carries_the_moment_the_action_was_announced(published))


@pytest.mark.unit
def test_the_graph_says_when_it_invokes_the_mitigator(
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    # The line the timeline and the write-up name the agent by. Without it an
    # action appears on both that nobody was called in to take.
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            calling(lambda: _this_walk_holds_the_claim(record_action)),
            calling(lambda: the_action_came_back(take, Verdict.CONFIRMED)),
            an_action_taking_incident := a_mitigating_incident(
                proposing=_a_rollback_action()
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      take=take,
                                      plan_action=_a_plan_nobody_checks(),
                                      resuming=resuming_nobody_checks(),
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      record_action=record_action,
                                      complete_action=complete_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=_a_resume_nobody_checks(),
                                      still_wanted=still_wanted,
                                      publisher=published.append)) \
        .then(the_agents_invoked_were([Actor.MITIGATION], published))


@pytest.mark.unit
@pytest.mark.parametrize("verdict", [Verdict.PLATFORM_UNREACHABLE, Verdict.NOT_ATTEMPTED,
                                     Verdict.ESCALATED, Verdict.STOPPED],
                         ids=lambda verdict: verdict.value)
def test_an_attempt_that_ended_before_its_write_announces_no_action(
    verdict: Verdict,
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    # Announced ahead of the write, a rollback the platform never answered was
    # told as "Rolled back" on every page and in every write-up. Its verdict is
    # what says it was reached for and not done - and with nothing changed,
    # there is no moment of change for a later round to be told about.
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            calling(lambda: _this_walk_holds_the_claim(record_action)),
            calling(lambda: the_action_came_back(take, verdict, judged=False,
                                                 performed=False)),
            an_action_taking_incident := a_mitigating_incident(
                proposing=_a_rollback_action()
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      take=take,
                                      plan_action=_a_plan_nobody_checks(),
                                      resuming=resuming_nobody_checks(),
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      record_action=record_action,
                                      complete_action=complete_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=_a_resume_nobody_checks(),
                                      still_wanted=still_wanted,
                                      publisher=published.append)) \
        .then(all_of(
            no_action_was_announced(published),
            the_walk_carries_no_moment_of_change(),
            _the_verdict_names_the_action_not_done(an_action_taking_incident, complete_action)
        ))


@pytest.mark.unit
def test_the_verdict_on_a_change_made_says_it_was_made(
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    # The same line, for the action that was performed: the verdict names it,
    # and says it was done.
    Scenario() \
        .given(
            calling(lambda: _this_walk_holds_the_claim(record_action)),
            calling(lambda: the_action_came_back(take, Verdict.CONFIRMED)),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      take=take,
                                      plan_action=_a_plan_nobody_checks(),
                                      resuming=resuming_nobody_checks(),
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      record_action=record_action,
                                      complete_action=complete_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=_a_resume_nobody_checks(),
                                      still_wanted=still_wanted)) \
        .then(
            _the_verdict_names_the_action_done(an_action_taking_incident, complete_action)
        )


@pytest.mark.unit
@pytest.mark.parametrize("judged", [True, False], ids=["read", "never-read"])
def test_the_verdict_says_whether_the_action_was_judged(
    *, judged: bool,
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    # An escalation is a wait nobody could read and a refutation whose undo
    # failed alike; only the second judged anything, and the line has to say
    # which it was.
    Scenario() \
        .given(
            calling(lambda: _this_walk_holds_the_claim(record_action)),
            calling(lambda: the_action_came_back(take, Verdict.ESCALATED, judged=judged)),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      take=take,
                                      plan_action=_a_plan_nobody_checks(),
                                      resuming=resuming_nobody_checks(),
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      record_action=record_action,
                                      complete_action=complete_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=_a_resume_nobody_checks(),
                                      still_wanted=still_wanted)) \
        .then(
            _the_verdict_says_it_was_judged(expected=judged, complete_action=complete_action)
        )


@pytest.mark.unit
def test_the_plan_is_made_before_the_claim_and_written_on_it(
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    # The claim carries what the write will compare the estate with - the change
    # and when the state it was worked out from was read - and it carries it
    # from the moment it is written, before anything in the estate moves. A plan
    # made after the claim leaves a claim a resumed walk has nothing to compare
    # with, for exactly the stretch it is likeliest to be resumed in.
    happened: list[str] = []
    some_plan = Planned(descriptor=_a_scale_out_of_three(), since=SOME_MOMENT_THE_PLAN_WAS_READ)

    Scenario() \
        .given(
            calling(lambda: _noting_when_it_is_claimed(record_action, happened)),
            calling(lambda: the_action_came_back(take, Verdict.CONFIRMED)),
            planning := _planning_answering(some_plan, happened),
            an_action_taking_incident := a_mitigating_incident(
                proposing=ScaleOut(application=SOME_APPLICATION)
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      take=take,
                                      plan_action=planning,
                                      resuming=resuming_nobody_checks(),
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      record_action=record_action,
                                      complete_action=complete_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=_a_resume_nobody_checks(),
                                      still_wanted=still_wanted)) \
        .then(all_of(
            happened_in_order(happened, ["planned", "claimed"]),
            _the_claim_carries(some_plan, record_action)
        ))


@pytest.mark.unit
def test_the_action_is_taken_on_the_plan_its_claim_carries(
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    # The same plan, and not one worked out again: the write compares the estate
    # with what the claim recorded, so a second plan would be compared against a
    # state nothing wrote down.
    some_plan = Planned(descriptor=_a_scale_out_of_three(), since=SOME_MOMENT_THE_PLAN_WAS_READ)

    Scenario() \
        .given(
            calling(lambda: _this_walk_holds_the_claim(record_action)),
            calling(lambda: the_action_came_back(take, Verdict.CONFIRMED)),
            an_action_taking_incident := a_mitigating_incident(
                proposing=ScaleOut(application=SOME_APPLICATION)
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      take=take,
                                      plan_action=_planning_answering(some_plan),
                                      resuming=resuming_nobody_checks(),
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      record_action=record_action,
                                      complete_action=complete_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=_a_resume_nobody_checks(),
                                      still_wanted=still_wanted)) \
        .then(
            the_action_was_taken_on(some_plan, take)
        )


@pytest.mark.unit
def test_an_action_with_nothing_to_plan_is_claimed_and_taken_with_no_plan(
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    # A restart leaves nothing for a write to compare, so its claim carries no
    # plan and no moment one was read at - rather than a plan of nothing.
    Scenario() \
        .given(
            calling(lambda: _this_walk_holds_the_claim(record_action)),
            calling(lambda: the_action_came_back(take, Verdict.CONFIRMED)),
            an_action_taking_incident := a_mitigating_incident(
                proposing=RestartService(service=SOME_APPLICATION)
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      take=take,
                                      plan_action=_planning_answering(None),
                                      resuming=resuming_nobody_checks(),
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      record_action=record_action,
                                      complete_action=complete_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=_a_resume_nobody_checks(),
                                      still_wanted=still_wanted)) \
        .then(all_of(
            _the_claim_carries(None, record_action),
            the_action_was_taken_on(None, take)
        ))


@pytest.mark.unit
def test_an_action_on_a_plan_is_dated_from_its_claim_not_from_the_plan_s_read(
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    # The latest moment known to come before the write was sent, on the walk's
    # own clock as the arrival and the deadlines are. The plan is read first,
    # then the claim is written, and only then is the action taken - so the
    # claim is later than the plan's read and still before the write. The
    # write's answer can come back a minute after the service acted, and the
    # service restores what it reports from its own minute, so the wait asks
    # whether the incident was ever watched up to this moment, never the answer.
    some_plan = Planned(descriptor=_a_scale_out_of_three(), since=SOME_MOMENT_THE_PLAN_WAS_READ)

    Scenario() \
        .given(
            calling(lambda: _this_walk_holds_the_claim(record_action)),
            calling(lambda: the_action_came_back(take, Verdict.CONFIRMED)),
            an_action_taking_incident := a_mitigating_incident(
                proposing=ScaleOut(application=SOME_APPLICATION)
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      take=take,
                                      plan_action=_planning_answering(some_plan),
                                      resuming=resuming_nobody_checks(),
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      record_action=record_action,
                                      complete_action=complete_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=_a_resume_nobody_checks(),
                                      still_wanted=still_wanted,
                                      now=the_clock_at(SOME_MOMENT_THE_CLAIM_WAS_WRITTEN))) \
        .then(all_of(
            _the_claim_was_written_at(SOME_MOMENT_THE_CLAIM_WAS_WRITTEN, record_action),
            the_action_was_dated_from(SOME_MOMENT_THE_CLAIM_WAS_WRITTEN, take)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("verdict", "ending"), [
    pytest.param(Verdict.NOT_ATTEMPTED, None, id=Verdict.NOT_ATTEMPTED.value),
    pytest.param(Verdict.PLATFORM_UNREACHABLE, None, id=Verdict.PLATFORM_UNREACHABLE.value),
    pytest.param(Verdict.ESCALATED, Escalated(), id=Verdict.ESCALATED.value)
])
def test_a_plan_refused_is_recorded_as_the_attempt_and_the_action_is_not_taken(
    verdict: Verdict,
    ending: Ending | None,
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    # The refusals the write used to raise are raised at the plan now, and the
    # record of the attempt is what it was: a claim, completed with the refusal
    # as its verdict and nothing performed - so the cap on attempts per subject,
    # the write-up and the memory of what was tried all read the same row they
    # read before. The claim carries no plan, since none was made.
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            calling(lambda: _this_walk_holds_the_claim(record_action)),
            an_action_taking_incident := a_mitigating_incident(
                proposing=ScaleOut(application=SOME_APPLICATION)
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      take=take,
                                      plan_action=_planning_answering(
                                          a_plan_refused_as(verdict)
                                      ),
                                      resuming=resuming_nobody_checks(),
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      record_action=record_action,
                                      complete_action=complete_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=_a_resume_nobody_checks(),
                                      still_wanted=still_wanted,
                                      publisher=published.append)) \
        .then(all_of(
            the_action_was_not_taken(take),
            _the_claim_carries(None, record_action),
            the_action_row_records_the_outcome(verdict, complete_action),
            the_action_row_records_whether_it_was_performed(expected=False,
                                                            complete_action=complete_action),
            _the_verdict_names_the_action_not_done(an_action_taking_incident, complete_action),
            the_ending_reported_is(ending),
            no_action_was_announced(published),
            the_walk_carries_no_moment_of_change()
        ))


@pytest.mark.unit
def test_a_plan_refused_as_spent_passes_the_candidate_over_untested_saying_why(
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    # As a spent write did: the tier's own sentence on the candidate's row and
    # on the verdict's line, and no verdict on the explanation.
    some_candidate = a_determined_hypothesis(a_random_id())

    Scenario() \
        .given(
            calling(lambda: _this_walk_holds_the_claim(record_action)),
            an_action_taking_incident := a_mitigating_incident(
                proposing=ScaleOut(application=SOME_APPLICATION), about=some_candidate
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      take=take,
                                      plan_action=_planning_answering(
                                          a_plan_refused_as(Verdict.NOT_ATTEMPTED)
                                      ),
                                      resuming=resuming_nobody_checks(),
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      record_action=record_action,
                                      complete_action=complete_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=_a_resume_nobody_checks(),
                                      still_wanted=still_wanted)) \
        .then(all_of(
            the_candidate_was_left_untested_because(some_candidate, SOME_REFUSAL_AT_THE_PLAN,
                                                    record_outcome),
            the_verdict_s_line_says_why_it_was_not_performed(SOME_REFUSAL_AT_THE_PLAN,
                                                             complete_action)
        ))


@pytest.mark.unit
def test_a_plan_whose_platform_was_not_there_narrows_the_walk(
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    # A platform that could not be asked for a plan has taken every action
    # through it away, as one that could not be asked for the write had.
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            calling(lambda: _this_walk_holds_the_claim(record_action)),
            an_action_taking_incident := a_mitigating_incident(
                proposing=_a_rollback_action()
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      take=take,
                                      plan_action=_planning_answering(
                                          a_plan_refused_as(Verdict.PLATFORM_UNREACHABLE)
                                      ),
                                      resuming=resuming_nobody_checks(),
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      record_action=record_action,
                                      complete_action=complete_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=_a_resume_nobody_checks(),
                                      still_wanted=still_wanted,
                                      publisher=published.append)) \
        .then(all_of(
            _the_platforms_recorded_as_unreachable([DEPLOYMENT_PLATFORM]),
            _the_platform_was_published_as_unavailable(
                DEPLOYMENT_PLATFORM, the_actions_through(DEPLOYMENT_PLATFORM), published
            )
        ))


@pytest.mark.unit
def test_a_plan_refused_after_a_person_ended_the_incident_is_recorded_as_the_stop(
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    # Taking an action asks whether anybody still wants it before anything
    # else, and a refused plan never reaches that question - so the walk asks
    # it in its place. A person who ended the incident gets the attempt read
    # as the stop it was, rather than as a refusal nobody was waiting on.
    Scenario() \
        .given(
            calling(lambda: _this_walk_holds_the_claim(record_action)),
            calling(lambda: nobody_wants_it_any_more(still_wanted)),
            an_action_taking_incident := a_mitigating_incident(
                proposing=ScaleOut(application=SOME_APPLICATION)
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      take=take,
                                      plan_action=_planning_answering(
                                          a_plan_refused_as(Verdict.NOT_ATTEMPTED)
                                      ),
                                      resuming=resuming_nobody_checks(),
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      record_action=record_action,
                                      complete_action=complete_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=_a_resume_nobody_checks(),
                                      still_wanted=still_wanted)) \
        .then(all_of(
            the_action_was_not_taken(take),
            the_action_row_records_the_outcome(Verdict.STOPPED, complete_action),
            the_action_row_records_whether_it_was_performed(expected=False,
                                                            complete_action=complete_action),
            the_walk_goes_on()
        ))


@pytest.mark.unit
def test_a_walk_that_claimed_the_action_takes_it(
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    record_outcome: MagicMock,
    still_wanted: MagicMock
) -> None:
    # The other half, so the guard cannot pass by never acting at all: a walk
    # that got the claim is the one attempt, and it does the work.
    Scenario() \
        .given(
            calling(lambda: _this_walk_holds_the_claim(record_action)),
            calling(lambda: the_action_came_back(take, Verdict.CONFIRMED)),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      take=take,
                                      plan_action=_a_plan_nobody_checks(),
                                      resuming=resuming_nobody_checks(),
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      record_action=record_action,
                                      complete_action=complete_action,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=_a_resume_nobody_checks(),
                                      record_outcome=record_outcome,
                                      still_wanted=still_wanted)) \
        .then(all_of(_the_action_was_taken(take),
                     _no_earlier_outcome_was_looked_up(already_taken)))


@pytest.mark.unit
@pytest.mark.parametrize("verdict", [Verdict.CONFIRMED, Verdict.REFUTED])
def test_the_action_is_taken_while_acting_for_the_row_this_walk_claimed(
    verdict: Verdict,
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    already_taken: MagicMock,
    advance_action: MagicMock,
    record_outcome: MagicMock,
    still_wanted: MagicMock
) -> None:
    # Every write the action makes is marked with the row its claim wrote, so
    # what it changed names the row that says what was done to it. A refuted
    # change is put back inside the same taking, and its putting back is
    # marked as the same action's.
    happened: list[str] = []

    Scenario() \
        .given(
            calling(lambda: _this_walk_holds_the_claim(record_action)),
            calling(lambda: the_action_came_back(take, verdict)),
            calling(lambda: noting_when_it_is_taken(take, happened)),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      take=take,
                                      plan_action=_a_plan_nobody_checks(),
                                      record_action=record_action,
                                      complete_action=complete_action,
                                      already_taken=already_taken,
                                      acting_for=Acting(happened),
                                      resume=_a_resume_nobody_checks(),
                                      resuming=resuming_nobody_checks(),
                                      advance_action=advance_action,
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      record_outcome=record_outcome,
                                      still_wanted=still_wanted)) \
        .then(
            happened_in_order(happened, [
                f"acting for {THE_ACTION_THIS_WALK_CLAIMED}",
                "taken",
                f"no longer acting for {THE_ACTION_THIS_WALK_CLAIMED}"
            ])
        )


@pytest.mark.unit
def test_a_change_that_could_not_be_put_on_the_claim_does_not_stop_the_attempt(
    record_action: MagicMock,
    complete_action: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    advance_action: MagicMock,
    record_outcome: MagicMock,
    still_wanted: MagicMock
) -> None:
    # The change is made by now, and the wait is what judges it. Abandoning
    # the attempt over an early copy of the record would leave the world
    # changed and unmeasured - and the completion writes the same facts again.
    # That the failed write is logged is the step's own (`test_attempting.py`).
    Scenario() \
        .given(
            calling(lambda: _this_walk_holds_the_claim(record_action)),
            calling(lambda: the_claim_cannot_be_written(advance_action)),
            take := _an_agent_that_tells_of_the_change(
                FlagUndo(flag=DONT_CARE_FLAG, was_enabled=True), Verdict.CONFIRMED
            ),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      take=take,
                                      plan_action=_a_plan_nobody_checks(),
                                      resuming=resuming_nobody_checks(),
                                      advance_action=advance_action,
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      record_action=record_action,
                                      complete_action=complete_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=_a_resume_nobody_checks(),
                                      still_wanted=still_wanted)) \
        .then(all_of(
            the_ending_reported_is(Confirmed()),
            the_action_row_records_the_outcome(Verdict.CONFIRMED, complete_action)
        ))


@pytest.mark.unit
def test_a_change_that_could_not_be_put_on_the_claim_of_a_lost_run_stops_the_attempt(
    record_action: MagicMock,
    complete_action: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    advance_action: MagicMock,
    record_outcome: MagicMock,
    still_wanted: MagicMock
) -> None:
    # The one write before the wait that is not an early copy of anything: it
    # says the run is another claim's now. Waiting on the change from here
    # would be a walk nobody holds measuring production for minutes, and the
    # completion after it would be refused for the same reason.
    Scenario() \
        .given(
            calling(lambda: _this_walk_holds_the_claim(record_action)),
            calling(lambda: the_claim_is_refused_for_a_lost_run(advance_action)),
            take := _an_agent_that_tells_of_the_change(
                FlagUndo(flag=DONT_CARE_FLAG, was_enabled=True), Verdict.CONFIRMED
            ),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            )
        ) \
        .when(attempting(lambda: mitigation_node(an_action_taking_incident,
                                                 take=take,
                                                 plan_action=_a_plan_nobody_checks(),
                                                 resuming=resuming_nobody_checks(),
                                                 advance_action=advance_action,
                                                 owe_a_put_back=an_owing_nobody_checks(),
                                                 record_action=record_action,
                                                 complete_action=complete_action,
                                                 record_outcome=record_outcome,
                                                 already_taken=already_taken,
                                                 acting_for=acting_for,
                                                 resume=_a_resume_nobody_checks(),
                                                 still_wanted=still_wanted))) \
        .then(all_of(
            an_error_was_raised(RunLost),
            no_action_row_was_completed(complete_action)
        ))


# A cache entry a discard names, which nothing in a case reads.
DONT_CARE_CACHE_KEY = "kuki:1"


@pytest.mark.unit
@pytest.mark.parametrize(("some_action", "its_plan"), [
    # Lambdas, so the builders they call can be defined further down.
    pytest.param(RestartService(service=SOME_APPLICATION), lambda dont_care_action: None,
                 id="restart"),
    pytest.param(DiscardCacheEntries(service=SOME_APPLICATION, keys=(DONT_CARE_CACHE_KEY,)),
                 lambda dont_care_action: None, id="discard"),
    pytest.param(RollBackDeployment(application=SOME_APPLICATION),
                 lambda action: a_plan_of(action), id="rollback-on-its-plan")
])
def test_an_action_whose_answer_was_lost_after_it_was_sent_is_kept_as_nobody_can_say_and_escalates(
    some_action: Action,
    its_plan: Callable[[Action], Planned[Any] | None],
    record_action: MagicMock,
    complete_action: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    advance_action: MagicMock,
    record_outcome: MagicMock,
    still_wanted: MagicMock
) -> None:
    # Asked for and never answered: a restart or a discard the transport would
    # not ask again, or a rollback asked again that got no answer either. The
    # change may have been made, or not. The claim keeps that nobody can say -
    # the same answer a resumed walk gives a claim it cannot account for, so the
    # walk resumed after this one reads it and asks nothing again - with what
    # may be out there: the plan, for a rollback, whose way back it is; nothing,
    # for a restart or a discard, which plan none. The incident goes to a
    # person. No verdict is written: there is no outcome to write, and a
    # completed row would say the attempt ended in one. Nothing is announced,
    # since nothing is known to have been done.
    published: list[IncidentEvent] = []
    the_plan = its_plan(some_action)

    Scenario() \
        .given(
            calling(lambda: _this_walk_holds_the_claim(record_action)),
            take := an_agent_whose_answer_was_lost(),
            an_action_taking_incident := a_mitigating_incident(proposing=some_action)
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      take=take,
                                      plan_action=_planning_answering(the_plan),
                                      resuming=resuming_nobody_checks(),
                                      advance_action=advance_action,
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      record_action=record_action,
                                      complete_action=complete_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=_a_resume_nobody_checks(),
                                      still_wanted=still_wanted,
                                      publisher=published.append)) \
        .then(all_of(
            the_claim_was_advanced_to(
                ActionProgress.UNKNOWN, an_action_taking_incident, advance_action,
                undo_descriptor=the_plan.descriptor if the_plan is not None else None
            ),
            the_incident_was_escalated(),
            the_walk_says(A_CHANGE_LOST_AFTER_IT_WAS_ASKED_FOR),
            no_verdict_was_written(complete_action, record_outcome),
            no_action_was_announced(published)
        ))


@pytest.mark.unit
def test_an_action_that_stopped_the_symptom_goes_on_to_look_for_a_fix() -> None:
    # The path that did not exist before. A mitigation that worked used to end
    # the incident at the postmortem, which meant the fault it exposed was
    # never fixed - a flag left holding back a bug nobody had written down.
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


@pytest.mark.unit
def test_the_verdict_on_a_change_made_says_the_number_of_the_candidate_it_was_for(
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    # The number every telling says the candidate by. The move to mitigating
    # names no candidate, so the lines about the attempt are where a reader
    # learns which cause the action answered - and a reader told nothing takes
    # it for the leader's. The announcement's own number is the step's
    # (`test_attempting.py`); the verdict's line is written here.
    a_second_rounds_candidate = a_determined_hypothesis(a_random_id()).model_copy(
        update={"number": SOME_LATER_CANDIDATE_S_NUMBER})

    Scenario() \
        .given(
            calling(lambda: the_action_came_back(take, Verdict.CONFIRMED)),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor(),
                about=a_second_rounds_candidate
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      take=take,
                                      plan_action=_a_plan_nobody_checks(),
                                      resuming=resuming_nobody_checks(),
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      record_action=record_action,
                                      complete_action=complete_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=_a_resume_nobody_checks(),
                                      still_wanted=still_wanted)) \
        .then(
            _the_verdict_was_for_candidate(SOME_LATER_CANDIDATE_S_NUMBER, complete_action)
        )


@pytest.mark.unit
def test_an_attempt_that_ended_before_its_write_says_the_candidate_it_was_for(
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    # Announced by nothing else: the verdict's line is the one saying what was
    # reached for, so it is the one saying for which candidate.
    a_second_rounds_candidate = a_determined_hypothesis(a_random_id()).model_copy(
        update={"number": SOME_LATER_CANDIDATE_S_NUMBER})

    Scenario() \
        .given(
            calling(lambda: _this_walk_holds_the_claim(record_action)),
            calling(lambda: the_action_came_back(take, Verdict.ESCALATED, judged=False,
                                                 performed=False)),
            an_action_taking_incident := a_mitigating_incident(
                proposing=_a_rollback_action(), about=a_second_rounds_candidate
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      take=take,
                                      plan_action=_a_plan_nobody_checks(),
                                      resuming=resuming_nobody_checks(),
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      record_action=record_action,
                                      complete_action=complete_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=_a_resume_nobody_checks(),
                                      still_wanted=still_wanted)) \
        .then(
            _the_verdict_was_for_candidate(SOME_LATER_CANDIDATE_S_NUMBER, complete_action)
        )


@pytest.mark.unit
def test_the_graph_says_what_verdict_came_back(
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    # The verdict is what the action was for, and it arrives after it - two
    # lines in the narration, because they are two moments. It travels with the
    # verdict's own write rather than separately, so the two cannot disagree.
    Scenario() \
        .given(
            calling(lambda: the_action_came_back(take, Verdict.REFUTED)),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      take=take,
                                      plan_action=_a_plan_nobody_checks(),
                                      resuming=resuming_nobody_checks(),
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      record_action=record_action,
                                      complete_action=complete_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=_a_resume_nobody_checks(),
                                      still_wanted=still_wanted)) \
        .then(_the_verdict_was_narrated(str(Verdict.REFUTED), complete_action))


@pytest.mark.unit
def test_a_node_nobody_is_listening_to_does_the_same_thing(
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    # The account is never part of the work, at this level as at every other.
    # One clock for both runs, because when the action was taken is part of it.
    def run(publisher: Publisher) -> StateDelta:
        return mitigation_node(
            a_mitigating_incident(proposing=an_action_with_an_undo_descriptor()),
            take=take,
            plan_action=_a_plan_nobody_checks(),
            resuming=resuming_nobody_checks(),
            advance_action=an_advance_nobody_checks(),
            owe_a_put_back=an_owing_nobody_checks(),
            record_action=record_action,
            complete_action=complete_action,
            record_outcome=record_outcome,
            already_taken=already_taken,
            acting_for=acting_for,
            resume=_a_resume_nobody_checks(),
            still_wanted=still_wanted,
            publisher=publisher,
            now=lambda: DONT_CARE_MOMENT_IT_WAS_TAKEN
        )

    Scenario() \
        .given(
            calling(lambda: the_action_came_back(take, Verdict.CONFIRMED))
        ) \
        .when(
            lambda: (
                run(_a_listener()),
                run(nobody)
            )
        ) \
        .then(_both_runs_did_the_same_work())


# ---------------------------------------------------------------------------
# A claim refused because another change of Argus's to the subject is open
# ---------------------------------------------------------------------------

# Another incident whose change to the same thing is in progress or may still
# be in place, and how a line names it: the first eight characters of its id.
ANOTHER_INCIDENT_HOLDING_IT = "7b3d5f1e-0000-4000-8000-0000000000b2"
ANOTHER_INCIDENT_SAID_AS = ANOTHER_INCIDENT_HOLDING_IT[:8]
NO_HOLDER_FOUND = None

# Why the claim was refused, in the refusal's own sentence, and the clause that
# follows it by whose the other change is - none, where no holder was found.
WHY_THE_SUBJECT_WAS_OPEN = why_it_was_refused(Refusal.SUBJECT_ALREADY_OPEN)
HELD_BY_ANOTHER_INCIDENT = f" - incident {ANOTHER_INCIDENT_SAID_AS}'s"
HELD_BY_THIS_INCIDENT = " - this incident's own, from earlier"
HELD_BY_NOBODY_FOUND = ""

# Every holder a refused claim can name - another incident, the incident the
# claim was for, or nobody found - given the incident, with the clause each
# is said with.
EVERY_HOLDER_OF_AN_OPEN_SUBJECT = [
    pytest.param(lambda dont_care_state: ANOTHER_INCIDENT_HOLDING_IT, HELD_BY_ANOTHER_INCIDENT,
                 id="another-incident"),
    pytest.param(lambda state: state.incident_id, HELD_BY_THIS_INCIDENT, id="this-incident"),
    pytest.param(lambda dont_care_state: NO_HOLDER_FOUND, HELD_BY_NOBODY_FOUND,
                 id="none-found")
]


@pytest.mark.unit
@pytest.mark.parametrize(("holder", "clause"), EVERY_HOLDER_OF_AN_OPEN_SUBJECT)
def test_a_claim_refused_for_an_open_subject_escalates_saying_whose_the_change_is(
    holder: Callable[[IncidentState], str | None],
    clause: str,
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    # The database refused the claim: another change of Argus's to the same
    # thing is in progress or may still be in place, and acting beside it is
    # what this guards against. Nothing is taken and no action row is written;
    # the candidate is recorded untested, the refusal is published naming the
    # holder, and the walk escalates - in one sentence, said the same way by
    # the candidate's row, the reason and the line.
    published: list[IncidentEvent] = []
    some_candidate = a_determined_hypothesis(a_random_id())
    an_action_taking_incident = a_mitigating_incident(
        proposing=an_action_with_an_undo_descriptor(),
        about=some_candidate
    )
    open_in = holder(an_action_taking_incident)
    said = f"{WHY_THE_SUBJECT_WAS_OPEN}{clause}"

    Scenario() \
        .given(
            calling(lambda: _the_subject_is_open_in(record_action, open_in)),
            an_action_taking_incident
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      take=take,
                                      plan_action=_a_plan_nobody_checks(),
                                      resuming=resuming_nobody_checks(),
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      record_action=record_action,
                                      complete_action=complete_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=_a_resume_nobody_checks(),
                                      still_wanted=still_wanted,
                                      publisher=published.append)) \
        .then(all_of(
            the_action_was_not_taken(take),
            nothing_was_completed(complete_action),
            the_candidate_was_left_untested_because(some_candidate, said, record_outcome),
            _the_subject_s_refusal_was_published(published, some_candidate, open_in),
            the_ending_reported_is(Escalated()),
            the_sentence_said_is(said)
        ))


@pytest.mark.unit
def test_a_resumed_walk_whose_claim_is_refused_for_an_open_subject_escalates_the_same_way(
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # A walk resumed after its worker died claims as any walk does, and the
    # claim's answer decides: refused for an open subject, nothing of an
    # earlier attempt is read - there is no claim of this walk's to resume -
    # and it escalates as the live walk does.
    published: list[IncidentEvent] = []
    some_candidate = a_determined_hypothesis(a_random_id())
    said = f"{WHY_THE_SUBJECT_WAS_OPEN}{HELD_BY_ANOTHER_INCIDENT}"

    Scenario() \
        .given(
            calling(lambda: _the_subject_is_open_in(record_action, ANOTHER_INCIDENT_HOLDING_IT)),
            an_action_taking_incident := a_resumed_incident().model_copy(
                update={"cursor": CandidateCursor(hypothesis=some_candidate)}
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      take=take,
                                      plan_action=_a_plan_nobody_checks(),
                                      resuming=resuming,
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      record_action=record_action,
                                      complete_action=complete_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=_a_resume_nobody_checks(),
                                      still_wanted=still_wanted,
                                      publisher=published.append,
                                      now=the_clock_at(SOME_NOW))) \
        .then(all_of(
            the_action_was_not_taken(take),
            nothing_was_completed(complete_action),
            _no_earlier_attempt_was_read(already_taken),
            nothing_was_read_of_the_estate(resuming),
            the_candidate_was_left_untested_because(some_candidate, said, record_outcome),
            _the_subject_s_refusal_was_published(published, some_candidate,
                                                 ANOTHER_INCIDENT_HOLDING_IT),
            the_ending_reported_is(Escalated()),
            the_sentence_said_is(said)
        ))


# Somewhere the register does not list, so the autonomy policy refuses an action
# aimed at it - and the sentence that refusal is said in.
SOME_SERVICE_NOBODY_LISTED = "kuki-billing"
WHY_IT_WAS_OUT_OF_REACH = why_it_was_refused(Refusal.OUTSIDE_WHAT_ARGUS_MAY_TOUCH)


@pytest.mark.unit
def test_the_action_is_taken_as_the_autonomy_policy_admitted_it(
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    # What the agent is handed is the policy's admission of the action, not the
    # action: the write accepts nothing else, so a node that handed over the
    # bare proposal could not be type-checked, and one that handed over an
    # admission of something else would have taken a different action.
    Scenario() \
        .given(
            calling(lambda: the_action_came_back(take, Verdict.CONFIRMED)),
            an_action_taking_incident := a_mitigating_incident(
                proposing=(the_proposal := an_action_with_an_undo_descriptor())
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      take=take,
                                      plan_action=_a_plan_nobody_checks(),
                                      resuming=resuming_nobody_checks(),
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      record_action=record_action,
                                      complete_action=complete_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=_a_resume_nobody_checks(),
                                      still_wanted=still_wanted)) \
        .then(it_was_taken_as_the_admission_of(the_proposal, take))


@pytest.mark.unit
def test_an_action_the_autonomy_policy_refuses_when_it_comes_to_be_taken_is_never_taken(
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    # The gate asked the same policy and was told yes, so an action reaching
    # here that the policy refuses came some way the gate did not stand on - an
    # edge into the node past it, or a declared set narrowed under a resumed
    # walk. With no earlier attempt holding a claim, nothing is planned, claimed
    # or taken; the candidate is kept as untested and the refusal published as
    # the gate's are; and the incident goes to a person rather than to the next
    # candidate, since whatever let this through is not a judgement on this
    # candidate alone.
    published: list[IncidentEvent] = []
    plan_action = _a_plan_nobody_checks()
    some_candidate = a_determined_hypothesis(a_random_id())

    Scenario() \
        .given(
            calling(lambda: _no_earlier_attempt_holds_a_claim(already_taken)),
            # Answering as an agent would, so a node that took it anyway says
            # so in the assertions rather than in a crash on a stand-in's reply.
            calling(lambda: the_action_came_back(take, Verdict.CONFIRMED)),
            an_incident_aimed_outside_the_estate := a_mitigating_incident(
                proposing=RestartService(service=SOME_SERVICE_NOBODY_LISTED),
                about=some_candidate,
                listing=[]
            )
        ) \
        .when(lambda: mitigation_node(an_incident_aimed_outside_the_estate,
                                      take=take,
                                      plan_action=plan_action,
                                      resuming=resuming_nobody_checks(),
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      record_action=record_action,
                                      complete_action=complete_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=_a_resume_nobody_checks(),
                                      still_wanted=still_wanted,
                                      publisher=published.append)) \
        .then(all_of(
            the_action_was_not_taken(take),
            _nothing_was_planned_or_claimed(plan_action, record_action),
            the_candidate_was_left_untested_because(some_candidate, WHY_IT_WAS_OUT_OF_REACH,
                                                    record_outcome),
            _the_refusal_published_was(Refusal.OUTSIDE_WHAT_ARGUS_MAY_TOUCH, some_candidate,
                                       published),
            the_ending_reported_is(Escalated()),
            the_sentence_said_is(WHY_IT_WAS_OUT_OF_REACH)
        ))


def _no_earlier_attempt_holds_a_claim(already_taken: MagicMock) -> None:
    already_taken.return_value = None


def _nothing_was_planned_or_claimed(plan_action: MagicMock,
                                    record_action: MagicMock) -> Assertion[StateDelta]:
    def assertion(dont_care_result: StateDelta) -> bool:
        asked = {name: called.call_args_list
                 for name, called in (("planned", plan_action), ("claimed", record_action))
                 if called.called}

        if asked:
            raise AssertionError(f"Expected nothing planned or claimed, got {asked}.")

        return True

    return assertion


def _the_refusal_published_was(refusal: Refusal,
                               candidate: Hypothesis,
                               published: list[IncidentEvent]) -> Assertion[StateDelta]:
    """One refusal published, about `candidate` - by its id and the number a
    reader knows it by - saying `refusal`."""
    def assertion(dont_care_result: StateDelta) -> bool:
        refusals = [(event.hypothesis_id, event.candidate_number, event.refusal)
                    for event in published if isinstance(event, ActionRefused)]
        wanted = [(candidate.id, candidate.number, refusal)]

        if refusals != wanted:
            raise AssertionError(f"Expected the refusals published {wanted}, got {refusals}.")

        return True

    return assertion


def _the_subject_is_open_in(record_action: MagicMock, open_in: str | None) -> None:
    """The claim refused: another change of Argus's to the subject is open, in
    `open_in` - `None` where none was found."""
    record_action.return_value = SubjectOpen(open_in=open_in)


def _the_subject_s_refusal_was_published(published: list[IncidentEvent],
                                         candidate: Hypothesis,
                                         open_in: str | None) -> Assertion[StateDelta]:
    """One refusal published for an open subject, about `candidate` - by its id
    and the number a reader knows it by - naming `open_in`."""
    def assertion(dont_care_result: StateDelta) -> bool:
        refusals = [(event.hypothesis_id, event.candidate_number, event.refusal, event.open_in)
                    for event in published if isinstance(event, ActionRefused)]
        wanted = [(candidate.id, candidate.number, Refusal.SUBJECT_ALREADY_OPEN, open_in)]

        if refusals != wanted:
            raise AssertionError(f"Expected the refusals published {wanted}, got {refusals}.")

        return True

    return assertion


def _no_earlier_attempt_was_read(already_taken: MagicMock) -> Assertion[StateDelta]:
    def assertion(dont_care_result: StateDelta) -> bool:
        if already_taken.called:
            raise AssertionError(
                f"Expected no earlier attempt read, got {already_taken.call_args_list}."
            )

        return True

    return assertion


def _this_walk_holds_the_claim(record_action: MagicMock) -> None:
    record_action.return_value = Claimed(action_id=THE_ACTION_THIS_WALK_CLAIMED)


def _noting_when_it_is_claimed(record_action: MagicMock, happened: list[str]) -> None:
    """This walk wins the claim, noting into `happened` when it was asked."""
    def claiming(*dont_care_args: object, **dont_care_keywords: object) -> Claimed:
        happened.append("claimed")

        return Claimed(action_id=THE_ACTION_THIS_WALK_CLAIMED)

    record_action.side_effect = claiming


def _a_plan_nobody_checks() -> MagicMock:
    """A plan for whatever action is asked, in a case about something else."""
    return _planning_answering(DONT_CARE_PLAN)


def _planning_answering(answer: Planned[Any] | Outcome | None,
                        happened: list[str] | None = None) -> MagicMock:
    """The write tier answering every action's plan with `answer` - a plan, an
    outcome for a plan it refused, or nothing for an action with no plan -
    noting into `happened`, where a case gives one, when it was asked."""
    def planning(dont_care_action: Action, /,
                 **dont_care_keywords: object) -> Planned[Any] | Outcome | None:
        if happened is not None:
            happened.append("planned")

        return answer

    plan_action = cast(MagicMock, create_autospec(ports.PlanAction, instance=True))
    plan_action.side_effect = planning

    return plan_action


def _a_scale_out_of_three() -> ReplicaUndo:
    return ReplicaUndo(application=SOME_APPLICATION, was_replicas=3, replicas_asked_for=6,
                       was_syncing_itself=True)


def _the_claim_carries(planned: Planned[Any] | None,
                       record_action: MagicMock) -> Assertion[StateDelta]:
    """The claim was written carrying this plan, with the moment its state was
    read - or none, for an action with nothing to plan or a plan refused."""
    def assertion(dont_care_result: StateDelta) -> bool:
        carried = record_action.call_args.kwargs.get("planned")

        if carried != planned:
            raise AssertionError(
                f"Expected the claim to carry the plan [{planned}], it carried "
                f"[{carried}]."
            )

        return True

    return assertion


def _the_claim_was_written_at(moment: datetime,
                              record_action: MagicMock) -> Assertion[StateDelta]:
    def assertion(dont_care_result: StateDelta) -> bool:
        written_at = record_action.call_args.kwargs.get("at")

        if written_at != moment:
            raise AssertionError(
                f"Expected the claim written at [{moment}], it was written at [{written_at}]."
            )

        return True

    return assertion


def _the_reason_reported_is(expected: str) -> Assertion[StateDelta]:
    def assertion(updates: StateDelta) -> bool:
        if updates.action_because != expected:
            raise AssertionError(
                f"Expected the node to report the reason [{expected}], "
                f"it reported [{updates.action_because}]."
            )

        return True

    return assertion


def _the_walk_carries_the_moment_the_action_was_announced(
        published: list[IncidentEvent]) -> Assertion[StateDelta]:
    def assertion(updates: StateDelta) -> bool:
        announced = [event.at for event in published if isinstance(event, ActionTaken)]

        if announced != [updates.acted_at]:
            raise AssertionError(
                f"Expected the walk to carry the moment its one action was announced, "
                f"{announced}, got [{updates.acted_at}].")

        return True

    return assertion


def _the_verdict_names_the_action_not_done(state: IncidentState,
                                           complete_action: MagicMock
                                           ) -> Assertion[StateDelta]:
    return _the_verdict_names(state, complete_action, performed=False)


def _the_verdict_names_the_action_done(state: IncidentState,
                                       complete_action: MagicMock) -> Assertion[StateDelta]:
    return _the_verdict_names(state, complete_action, performed=True)


def _the_verdict_names(state: IncidentState,
                       complete_action: MagicMock,
                       *, performed: bool) -> Assertion[StateDelta]:
    """The verdict's line names the action it was reached about, and whether it
    was done - for an attempt that ended before its write, the only line that
    says what was reached for."""
    def assertion(dont_care_result: StateDelta) -> bool:
        assert state.action is not None
        narrating = the_completion(complete_action)["narrating"]
        said = (narrating.action_type, narrating.subject, narrating.performed)
        wanted = (state.action.proposed_action.action_type,
                  state.action.proposed_action.subject, performed)
        if said != wanted:
            raise AssertionError(f"Expected the verdict to name {wanted}, it named {said}.")

        return True

    return assertion


def _the_verdict_says_it_was_judged(*, expected: bool,
                                    complete_action: MagicMock) -> Assertion[StateDelta]:
    def assertion(dont_care_result: StateDelta) -> bool:
        said = the_completion(complete_action)["narrating"].judged
        if said is not expected:
            raise AssertionError(f"Expected the verdict to say judged is {expected}, "
                                 f"it said {said}.")

        return True

    return assertion


def _an_agent_that_tells_of_the_change(undo_descriptor: UndoDescriptor,
                                       verdict: Verdict) -> ports.TakeAction:
    """An agent that makes the change, says so with what would put it back,
    and then reaches `verdict` - as the real one does, in that order."""
    def take(dont_care_action: Action, /, *, change_made: ChangeMade = lambda _: None,
             **dont_care_keywords: object) -> Outcome:
        change_made(undo_descriptor)

        return Outcome(verdict=verdict, detail="dont care", undo_descriptor=undo_descriptor,
                       left_behind_known=True)

    return cast(ports.TakeAction, take)


def _putting_it_back_was_kept_as(expected: Undone,
                                 said: str,
                                 complete_action: MagicMock) -> Assertion[StateDelta]:
    def assertion(dont_care_result: StateDelta) -> bool:
        kept = the_completion(complete_action)
        narrating = kept["narrating"]
        found = (kept["undone"], narrating.undone, narrating.undone_detail)

        if found != (expected, expected, said):
            raise AssertionError(
                f"Expected the row and the line to keep the undo as [{expected}] "
                f"saying [{said}], got row [{found[0]}] and line [{found[1]}] "
                f"saying [{found[2]}]."
            )

        return True

    return assertion


def _whether_its_sync_came_back_was_kept_as(*, expected: bool | None,
                                            complete_action: MagicMock
                                            ) -> Assertion[StateDelta]:
    def assertion(dont_care_result: StateDelta) -> bool:
        kept = the_completion(complete_action).get("automated_sync_put_back")

        if kept is not expected:
            raise AssertionError(
                f"Expected the row to keep its sync put back as [{expected}], got [{kept}]."
            )

        return True

    return assertion


def _the_candidate_learned_nothing(record_outcome: MagicMock) -> Assertion[StateDelta]:
    def assertion(dont_care_result: StateDelta) -> bool:
        if record_outcome.call_count != 0:
            raise AssertionError(
                f"Expected the candidate to be left untouched, it was recorded "
                f"as {record_outcome.call_args_list}."
            )

        return True

    return assertion


def _the_action_was_taken(take: MagicMock) -> Assertion[StateDelta]:
    def assertion(dont_care_result: StateDelta) -> bool:
        if not take.called:
            raise AssertionError("Expected the action to be taken, it was not.")

        return True

    return assertion


def _no_earlier_outcome_was_looked_up(already_taken: MagicMock
                                      ) -> Assertion[StateDelta]:
    """A walk holding the claim has no earlier attempt to ask about, and asking
    anyway would mean the guard was reading state it had already ruled out."""
    def assertion(dont_care_result: StateDelta) -> bool:
        if already_taken.called:
            raise AssertionError(
                "Expected no earlier outcome to be looked up, one was."
            )

        return True

    return assertion


def _the_subject_recorded_is(service: str,
                             record_action: MagicMock,
                             published: list[IncidentEvent]
                             ) -> Assertion[StateDelta]:
    """The row and the announcement both name what the action acted on.

    Both, because they are read by different people and drift apart quietly:
    the row is what the attempt cap counts and what the write-up quotes, and
    the event is what a reader watching the incident sees happen.
    """
    def assertion(dont_care_result: StateDelta) -> bool:
        claimed = record_action.call_args.kwargs["subject"]
        if claimed != service:
            raise AssertionError(
                f"Expected the claim to record [{service}], got [{claimed}]."
            )

        announced = [event for event in published if isinstance(event, ActionTaken)]
        if [event.subject for event in announced] != [service]:
            raise AssertionError(
                f"Expected one action announced against [{service}], got "
                f"{[event.subject for event in announced]}."
            )

        return True

    return assertion


def _the_claim_is_dated_before_the_announcement(record_action: MagicMock,
                                                published: list[IncidentEvent]
                                                ) -> Assertion[StateDelta]:
    def assertion(dont_care_result: StateDelta) -> bool:
        claimed = record_action.call_args.kwargs["at"]
        announced = [event.at for event in published if isinstance(event, ActionTaken)]

        if claimed != SOME_MOMENT_THE_CLAIM_WAS_WRITTEN or len(announced) != 1 \
                or not announced[0] > claimed:
            raise AssertionError(
                f"Expected the claim dated [{SOME_MOMENT_THE_CLAIM_WAS_WRITTEN}] by the "
                f"walk's clock and the one action announced after it, got the claim at "
                f"[{claimed}] and announcements at {announced}."
            )

        return True

    return assertion


def _a_listener() -> Publisher:
    """A subscriber that does nothing with what it hears. What matters is that
    somebody is listening, not what they make of it."""
    published: list[IncidentEvent] = []

    return published.append


def _the_verdict_was_for_candidate(number: int,
                                   complete_action: MagicMock) -> Assertion[StateDelta]:
    def assertion(dont_care_result: StateDelta) -> bool:
        said = the_completion(complete_action)["narrating"].candidate_number
        if said != number:
            raise AssertionError(
                f"Expected the verdict's line to be for candidate {number}, and it was "
                f"for {said}."
            )

        return True

    return assertion


def _the_verdict_was_narrated(expected: str,
                              complete_action: MagicMock) -> Assertion[StateDelta]:
    def assertion(dont_care_result: StateDelta) -> bool:
        narrating = the_completion(complete_action)["narrating"]
        if not isinstance(narrating, VerdictReached):
            raise AssertionError(
                f"Expected the verdict to be narrated as one, it was narrated as "
                f"[{type(narrating).__name__}]."
            )

        if narrating.outcome != expected:
            raise AssertionError(
                f"Expected the narration to report [{expected}], it reported "
                f"[{narrating.outcome}]."
            )

        return True

    return assertion


def _both_runs_did_the_same_work() -> Assertion[tuple[StateDelta, StateDelta]]:
    def assertion(runs: tuple[StateDelta, StateDelta]) -> bool:
        listened_to, unheard = runs
        if listened_to != unheard:
            raise AssertionError(
                f"Expected the same work with nobody listening, got {unheard} "
                f"instead of {listened_to}."
            )

        return True

    return assertion


def _a_rollback_action() -> RollBackDeployment:
    """An action on the deployment platform, for the cases about which platform.

    A rollback rather than the flag revert every other case here uses, because
    that is the whole subject: the platform recorded has to be the one this
    action acts through, and a suite that only ever attempted flag reverts would
    pass with the platform hardcoded.
    """
    return RollBackDeployment(application="dont-care-application")


def _the_platforms_recorded_as_unreachable(
    expected: list[str]
) -> Assertion[StateDelta]:
    def assertion(updates: StateDelta) -> bool:
        recorded = updates.unreachable_platforms

        if recorded != expected:
            raise AssertionError(
                f"Expected the walk to carry {expected} as unreachable, it "
                f"carries {recorded}."
            )

        return True

    return assertion


def _nothing_was_recorded_as_unreachable() -> Assertion[StateDelta]:
    """The node said nothing about any platform, rather than said it was empty.

    `model_fields_set` is the distinction, and it is the one that matters here for
    the reason the field's own comment gives: a node that did not mention a field
    must not overwrite what another node decided. An outcome that wrote an empty
    list would clear a platform an earlier attempt had already found unreachable,
    and the walk would go back to trying candidates it had passed over.
    """
    def assertion(updates: StateDelta) -> bool:
        if "unreachable_platforms" in updates.model_fields_set:
            raise AssertionError(
                f"Expected the node to say nothing about unreachable platforms, "
                f"it set {updates.unreachable_platforms}."
            )

        return True

    return assertion


def _the_platform_published_as_unavailable(
    published: list[IncidentEvent]
) -> PlatformUnavailable | None:
    """The one event about a platform, if exactly one was published.

    `None` where none was, and an assertion failure where more than one was:
    "at least one" is not the claim - the fact is about the platform, and
    repeating it per candidate teaches a reader to skim the sentence that
    explains the outcome.
    """
    about_a_platform = [
        event for event in published
        if isinstance(event, PlatformUnavailable)
    ]

    if len(about_a_platform) > 1:
        raise AssertionError(
            f"Expected one event about the platform, {len(about_a_platform)} "
            f"were published."
        )

    return about_a_platform[0] if about_a_platform else None


def _the_platform_was_published_as_unavailable(
    platform: str, took_away: Sequence[str], published: list[IncidentEvent]
) -> Assertion[StateDelta]:
    def assertion(dont_care_updates: StateDelta) -> bool:
        said = _the_platform_published_as_unavailable(published)

        if said is None:
            raise AssertionError(
                f"Expected [{platform}] published as unavailable, and nothing "
                f"about any platform was published."
            )

        if (said.platform, list(said.actions_unavailable)) != (
            platform, list(took_away)
        ):
            raise AssertionError(
                f"Expected [{platform}] published as having taken away "
                f"{list(took_away)}, and what was published was "
                f"[{said.platform}] taking away {list(said.actions_unavailable)}."
            )

        return True

    return assertion


def _no_platform_was_published_as_unavailable(
    published: list[IncidentEvent]
) -> Assertion[StateDelta]:
    def assertion(dont_care_updates: StateDelta) -> bool:
        said = _the_platform_published_as_unavailable(published)

        if said is not None:
            raise AssertionError(
                f"Expected nothing published about a platform, and {said} was."
            )

        return True

    return assertion


@pytest.mark.unit
def test_a_put_back_that_could_not_be_put_on_the_claim_as_owed_does_not_stop_the_attempt(
    record_action: MagicMock,
    complete_action: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    owe_a_put_back: MagicMock,
    record_outcome: MagicMock,
    still_wanted: MagicMock
) -> None:
    # The change made being recorded early is the reasoning here too: the
    # put-back is what the refutation is owed, and the completion writes the
    # verdict whatever the early copy did. Abandoning the attempt over it
    # would leave a refuted change standing. That the failed write is logged
    # is the step's own (`test_attempting.py`).
    Scenario() \
        .given(
            calling(lambda: _this_walk_holds_the_claim(record_action)),
            calling(lambda: the_put_back_cannot_be_owed(owe_a_put_back)),
            take := _an_agent_that_owes_a_put_back(FlagUndo(flag=DONT_CARE_FLAG, was_enabled=True),
                                                   SOME_FINDING),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      take=take,
                                      plan_action=_a_plan_nobody_checks(),
                                      resuming=resuming_nobody_checks(),
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=owe_a_put_back,
                                      record_action=record_action,
                                      complete_action=complete_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=_a_resume_nobody_checks(),
                                      still_wanted=still_wanted)) \
        .then(all_of(
            the_walk_goes_on(),
            the_action_row_records_the_outcome(Verdict.REFUTED, complete_action)
        ))


@pytest.mark.unit
def test_a_put_back_that_could_not_be_put_on_the_claim_of_a_lost_run_stops_the_attempt(
    record_action: MagicMock,
    complete_action: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    owe_a_put_back: MagicMock,
    record_outcome: MagicMock,
    still_wanted: MagicMock
) -> None:
    # The run is another claim's now: the put-back is that walk's to make or
    # not, and a completion from here would be refused for the same reason.
    Scenario() \
        .given(
            calling(lambda: _this_walk_holds_the_claim(record_action)),
            calling(lambda: the_put_back_is_refused_for_a_lost_run(owe_a_put_back)),
            take := _an_agent_that_owes_a_put_back(FlagUndo(flag=DONT_CARE_FLAG, was_enabled=True),
                                                   SOME_FINDING),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            )
        ) \
        .when(attempting(lambda: mitigation_node(an_action_taking_incident,
                                                 take=take,
                                                 plan_action=_a_plan_nobody_checks(),
                                                 resuming=resuming_nobody_checks(),
                                                 advance_action=an_advance_nobody_checks(),
                                                 owe_a_put_back=owe_a_put_back,
                                                 record_action=record_action,
                                                 complete_action=complete_action,
                                                 record_outcome=record_outcome,
                                                 already_taken=already_taken,
                                                 acting_for=acting_for,
                                                 resume=_a_resume_nobody_checks(),
                                                 still_wanted=still_wanted))) \
        .then(all_of(
            an_error_was_raised(RunLost),
            no_action_row_was_completed(complete_action)
        ))


def _an_agent_that_owes_a_put_back(undo_descriptor: UndoDescriptor,
                                   because: str) -> ports.TakeAction:
    """An agent that makes the change, says so, finds against it, says it is
    owed back with what it found, and puts it back - as the real one does, in
    that order."""
    def take(dont_care_action: Action, /, *,
             change_made: ChangeMade = lambda _: None,
             put_back_owed: PutBackOwed = lambda _: None,
             **dont_care_keywords: object) -> Outcome:
        change_made(undo_descriptor)
        put_back_owed(because)

        return Outcome(verdict=Verdict.REFUTED, detail="dont care", because=because,
                       undo_descriptor=undo_descriptor, undone=Undone.RESTORED,
                       left_behind_known=True)

    return cast(ports.TakeAction, take)


# ---------------------------------------------------------------------------
# A resumed walk: what the node reads, and what it hands the resume
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_a_walk_refused_the_claim_hands_the_resume_the_claim_it_read(
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    # Refused the claim, the walk is a resumed one, and how far the earlier
    # attempt got is on the row it reads - so that row, and the incident it is
    # for, are what the resume picks the attempt up from.
    resume = _a_resume_nobody_checks()

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(nothing_recorded=None),
            calling(lambda: _an_earlier_attempt_holds(an_earlier_claim, record_action,
                                                      already_taken)),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      take=take,
                                      plan_action=_a_plan_nobody_checks(),
                                      resuming=resuming_nobody_checks(),
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      record_action=record_action,
                                      complete_action=complete_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=resume,
                                      still_wanted=still_wanted)) \
        .then(_the_resume_was_handed_the_claim(an_action_taking_incident, an_earlier_claim,
                                               resume))


@pytest.mark.unit
def test_a_walk_refused_the_claim_hands_the_resume_what_it_was_handed_to_act_with(
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    advance_action: MagicMock,
    owe_a_put_back: MagicMock,
    resuming: ports.Resuming,
    still_wanted: MagicMock
) -> None:
    # The resume carries the earlier attempt on with the live walk's own steps,
    # so it is handed every collaborator the live walk acts with - the clock,
    # the listener and the incident's receipts included - and none it does not.
    resume = _a_resume_nobody_checks()
    published: list[IncidentEvent] = []
    receipts: Kept[ReplayEntry] = Kept()
    a_clock = the_clock_at(SOME_NOW)

    Scenario() \
        .given(
            calling(lambda: _an_earlier_attempt_holds(
                an_earlier_attempt_s_claim(nothing_recorded=None), record_action,
                already_taken
            )),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      take=take,
                                      plan_action=_a_plan_nobody_checks(),
                                      resuming=resuming,
                                      advance_action=advance_action,
                                      owe_a_put_back=owe_a_put_back,
                                      record_action=record_action,
                                      complete_action=complete_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=resume,
                                      still_wanted=still_wanted,
                                      publisher=published.append,
                                      now=a_clock,
                                      recorder=receipts.take)) \
        .then(all_of(
            _the_resume_was_handed_the_collaborators(
                resume, resuming=resuming, take=take, complete_action=complete_action,
                advance_action=advance_action, owe_a_put_back=owe_a_put_back,
                record_outcome=record_outcome, still_wanted=still_wanted,
                acting_for=acting_for, publisher=published.append, now=a_clock
            ),
            _the_resume_was_handed_the_receipts_of(an_action_taking_incident, resume, receipts)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("this_walk_s_planning", "planned", "refused"), [
    pytest.param(lambda: DONT_CARE_PLAN, lambda: DONT_CARE_PLAN, lambda: None, id="a-plan"),
    pytest.param(lambda: a_plan_refused_as(Verdict.NOT_ATTEMPTED), lambda: None,
                 lambda: a_plan_refused_as(Verdict.NOT_ATTEMPTED), id="a-refused-plan"),
    pytest.param(lambda: None, lambda: None, lambda: None, id="nothing-to-plan")
])
def test_a_walk_refused_the_claim_hands_the_resume_the_policy_s_admission_and_its_own_plan(
    this_walk_s_planning: Callable[[], Planned[Any] | Outcome | None],
    planned: Callable[[], Planned[Any] | None],
    refused: Callable[[], Outcome | None],
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    # The walk plans before it claims, so a walk refused the claim has a plan
    # of its own, or the tier's refusal of one - what the resume takes the
    # action on where the earlier claim carries none, or records as the attempt.
    # And the policy admitted the action, which only an admission can say.
    resume = _a_resume_nobody_checks()

    Scenario() \
        .given(
            calling(lambda: _an_earlier_attempt_holds(
                an_earlier_attempt_s_claim(nothing_recorded=None), record_action,
                already_taken
            )),
            an_action_taking_incident := a_mitigating_incident(
                proposing=(the_proposal := an_action_with_an_undo_descriptor())
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      take=take,
                                      plan_action=_planning_answering(this_walk_s_planning()),
                                      resuming=resuming_nobody_checks(),
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      record_action=record_action,
                                      complete_action=complete_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=resume,
                                      still_wanted=still_wanted)) \
        .then(all_of(
            _the_resume_was_handed_the_admission_of(the_proposal, resume),
            _the_resume_was_handed_this_walk_s_plan(planned(), refused(), resume)
        ))


@pytest.mark.unit
def test_a_walk_the_policy_now_refuses_hands_an_earlier_claim_to_the_resume_unplanned(
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    # A refusal is about writing anew, and an earlier attempt may have written
    # already: its claim is read rather than claimed, and handed to the resume
    # with the refusal in place of an admission - and with no plan, since a plan
    # is the first step of a write that will not follow.
    resume = _a_resume_nobody_checks()
    plan_action = _a_plan_nobody_checks()

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(nothing_recorded=None),
            calling(lambda: _an_earlier_attempt_holds(an_earlier_claim, record_action,
                                                      already_taken)),
            an_incident_aimed_outside_the_estate := a_mitigating_incident(
                proposing=RestartService(service=SOME_SERVICE_NOBODY_LISTED),
                listing=[]
            )
        ) \
        .when(lambda: mitigation_node(an_incident_aimed_outside_the_estate,
                                      take=take,
                                      plan_action=plan_action,
                                      resuming=resuming_nobody_checks(),
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      record_action=record_action,
                                      complete_action=complete_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=resume,
                                      still_wanted=still_wanted)) \
        .then(all_of(
            _the_resume_was_handed_the_claim(an_incident_aimed_outside_the_estate,
                                             an_earlier_claim, resume),
            _the_resume_was_handed_the_refusal(Refusal.OUTSIDE_WHAT_ARGUS_MAY_TOUCH, resume),
            _the_resume_was_handed_this_walk_s_plan(None, None, resume),
            _nothing_was_planned_or_claimed(plan_action, record_action)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("proposing", [
    pytest.param(lambda: an_action_with_an_undo_descriptor(), id="this-walk-holds-the-claim"),
    pytest.param(lambda: RestartService(service=SOME_SERVICE_NOBODY_LISTED),
                 id="the-policy-refuses-with-no-earlier-claim")
])
def test_a_walk_with_no_earlier_attempt_to_pick_up_never_resumes(
    proposing: Callable[[], Action],
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    # A walk that won the claim is the one attempt, and a refused one with no
    # earlier claim has nothing anybody began: neither has anything to resume.
    resume = _a_resume_nobody_checks()

    Scenario() \
        .given(
            calling(lambda: _this_walk_holds_the_claim(record_action)),
            calling(lambda: _no_earlier_attempt_holds_a_claim(already_taken)),
            calling(lambda: the_action_came_back(take, Verdict.CONFIRMED)),
            an_action_taking_incident := a_mitigating_incident(proposing=proposing(),
                                                               listing=[])
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      take=take,
                                      plan_action=_a_plan_nobody_checks(),
                                      resuming=resuming_nobody_checks(),
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      record_action=record_action,
                                      complete_action=complete_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=resume,
                                      still_wanted=still_wanted)) \
        .then(_nothing_was_resumed(resume))


@pytest.mark.unit
def test_a_walk_refused_the_claim_answers_with_what_the_resume_answered(
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    # What the resume made of the earlier attempt is the node's answer, as it
    # stands: the node adds nothing to it and records nothing of its own.
    resume = _a_resume_nobody_checks()
    what_the_resume_answered = StateDelta(ending=Escalated())

    Scenario() \
        .given(
            calling(lambda: _an_earlier_attempt_holds(
                an_earlier_attempt_s_claim(nothing_recorded=None), record_action,
                already_taken
            )),
            calling(lambda: setattr(resume, "return_value", what_the_resume_answered)),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      take=take,
                                      plan_action=_a_plan_nobody_checks(),
                                      resuming=resuming_nobody_checks(),
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      record_action=record_action,
                                      complete_action=complete_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=resume,
                                      still_wanted=still_wanted)) \
        .then(all_of(
            _the_answer_is(what_the_resume_answered),
            the_action_was_not_taken(take),
            nothing_was_completed(complete_action)
        ))


def _a_resume_nobody_checks() -> MagicMock:
    """A resume of an earlier attempt, answering as a stand-in does where a
    case gives it nothing to answer."""
    return cast(MagicMock, create_autospec(ResumeTheAttempt, instance=True))


def _an_earlier_attempt_holds(claimed: ports.ClaimedAction,
                              record_action: MagicMock,
                              already_taken: MagicMock) -> None:
    """The claim refused this walk, and reading it answers `claimed`."""
    record_action.return_value = AlreadyClaimed()
    already_taken.return_value = claimed


def _the_resumed(resume: MagicMock) -> Any:
    """The one call the resume was asked, failing where it was asked none or
    more than one."""
    if resume.call_count != 1:
        raise AssertionError(
            f"Expected the earlier attempt resumed once, it was resumed "
            f"{resume.call_count} times: {resume.call_args_list}."
        )

    return resume.call_args


def _the_resume_was_handed_the_claim(state: IncidentState,
                                     claimed: ports.ClaimedAction,
                                     resume: MagicMock) -> Assertion[StateDelta]:
    def assertion(dont_care_result: StateDelta) -> bool:
        handed = _the_resumed(resume).args[:2]

        if handed != (state, claimed):
            raise AssertionError(
                f"Expected the resume handed the incident and the claim [{claimed}], it was "
                f"handed {handed}."
            )

        return True

    return assertion


def _the_resume_was_handed_the_collaborators(resume: MagicMock,
                                             **expected: object) -> Assertion[StateDelta]:
    """The collaborators the resume was handed are the node's, each the one
    named in `expected` - every one but the receipts, which a case reads by
    filing through them."""
    def assertion(dont_care_result: StateDelta) -> bool:
        collaborators = _the_resumed(resume).args[2]

        if not isinstance(collaborators, AttemptCollaborators):
            raise AssertionError(
                f"Expected the resume handed the node's collaborators, it was handed a "
                f"[{type(collaborators).__name__}]: [{collaborators}]."
            )

        differing = {name: getattr(collaborators, name) for name, wanted in expected.items()
                     if getattr(collaborators, name) != wanted}

        if differing:
            raise AssertionError(
                f"Expected the resume handed the collaborators the node was handed, these "
                f"differed: {differing}."
            )

        return True

    return assertion


def _the_resume_was_handed_the_receipts_of(state: IncidentState,
                                           resume: MagicMock,
                                           receipts: Kept[ReplayEntry]) -> Assertion[StateDelta]:
    """The receipts the resume was handed file under this incident into the
    walk's recorder - seen by filing one through them and reading where it
    went."""
    def assertion(dont_care_result: StateDelta) -> bool:
        replay = cast(AttemptCollaborators, _the_resumed(resume).args[2]).replay
        already = len(receipts.taken)
        replay.record(call_type=CallType.MCP, target=A_PROBE, request={}, response={})
        filed = [entry.incident_id for entry in receipts.taken[already:]]

        if filed != [state.incident_id]:
            raise AssertionError(
                f"Expected the resume's receipts to file under [{state.incident_id}] into the "
                f"walk's recorder, they filed {filed}."
            )

        return True

    return assertion


def _the_resume_was_handed_the_admission_of(action: Action,
                                            resume: MagicMock) -> Assertion[StateDelta]:
    def assertion(dont_care_result: StateDelta) -> bool:
        handed = _the_resumed(resume).kwargs.get("admission")

        if not isinstance(handed, Admitted) or handed.action != action:
            raise AssertionError(
                f"Expected the resume handed the admission of [{action}], it was handed a "
                f"[{type(handed).__name__}]: [{handed}]."
            )

        return True

    return assertion


def _the_resume_was_handed_the_refusal(refusal: Refusal,
                                       resume: MagicMock) -> Assertion[StateDelta]:
    def assertion(dont_care_result: StateDelta) -> bool:
        handed = _the_resumed(resume).kwargs.get("admission")

        if handed is not refusal:
            raise AssertionError(
                f"Expected the resume handed the refusal [{refusal}], it was handed "
                f"[{handed}]."
            )

        return True

    return assertion


def _the_resume_was_handed_this_walk_s_plan(planned: Planned[Any] | None,
                                            refused: Outcome | None,
                                            resume: MagicMock) -> Assertion[StateDelta]:
    def assertion(dont_care_result: StateDelta) -> bool:
        handed = _the_resumed(resume).kwargs
        wanted = {"planned": planned, "refused": refused}
        got = {name: handed.get(name, "nothing at all") for name in wanted}

        if got != wanted:
            raise AssertionError(
                f"Expected the resume handed this walk's plan {wanted}, it was handed {got}."
            )

        return True

    return assertion


def _nothing_was_resumed(resume: MagicMock) -> Assertion[StateDelta]:
    def assertion(dont_care_result: StateDelta) -> bool:
        if resume.called:
            raise AssertionError(
                f"Expected no earlier attempt resumed, got {resume.call_args_list}."
            )

        return True

    return assertion


def _the_answer_is(expected: StateDelta) -> Assertion[StateDelta]:
    def assertion(updates: StateDelta) -> bool:
        if updates is not expected:
            raise AssertionError(
                f"Expected the node to answer with what the resume answered, [{expected}], "
                f"it answered [{updates}]."
            )

        return True

    return assertion


# ---- receipts (spec §4 principle 6) ----


@pytest.mark.unit
def test_the_action_is_planned_and_taken_under_the_incident_s_receipts(
    take: MagicMock,
    record_action: MagicMock,
    complete_action: MagicMock,
    record_outcome: MagicMock,
    already_taken: MagicMock,
    acting_for: ports.ActingFor,
    still_wanted: MagicMock
) -> None:
    # Every call the Mitigator makes is filed under the incident it was made
    # for, and the agent is not told which incident that is any other way - so
    # the node hands it the incident's receipts, bound to the walk's recorder.
    receipts: Kept[ReplayEntry] = Kept()
    plan_action = _a_plan_nobody_checks()

    Scenario() \
        .given(
            calling(lambda: the_action_came_back(take, Verdict.CONFIRMED)),
            an_action_taking_incident := a_mitigating_incident(
                proposing=an_action_with_an_undo_descriptor()
            )
        ) \
        .when(lambda: mitigation_node(an_action_taking_incident,
                                      take=take,
                                      plan_action=plan_action,
                                      resuming=resuming_nobody_checks(),
                                      advance_action=an_advance_nobody_checks(),
                                      owe_a_put_back=an_owing_nobody_checks(),
                                      record_action=record_action,
                                      complete_action=complete_action,
                                      record_outcome=record_outcome,
                                      already_taken=already_taken,
                                      acting_for=acting_for,
                                      resume=_a_resume_nobody_checks(),
                                      still_wanted=still_wanted,
                                      recorder=receipts.take)) \
        .then(all_of(
            it_was_handed_the_receipts_of(an_action_taking_incident, plan_action, receipts),
            it_was_handed_the_receipts_of(an_action_taking_incident, take, receipts)
        ))
