"""The one thing standing between a proposed action and the call that performs it.

A guarantee enforced by the code it constrains is a convention, not a guarantee,
so the check lives here rather than inside the agent that does the write.

What it checks is a fact about the *kind* of action: whether it belongs to the
closed set of generic mitigations somebody declared and defended. Nothing about
a particular action can put its kind in or out of that set, and a kind absent
from it is what §13 refuses to take autonomously - not because it cannot be
undone, but because nobody has pre-authorised it.

Membership is not the only question. A mitigation in the set may be applied to
one subject only so many times within one incident: what a repeatable mitigation
risks is repetition, not irreversibility, and a restart loop is guarded against
with a limit rather than with an approval step.

A rejection is about *this* action, not about the incident. The explanations
after it on the list may be answered by a mitigation Argus may take, so the gate
clears the action, says why, and moves the incident nowhere - whether anything
follows is decided one node further on, in one place.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import TypedDict, Unpack
from unittest.mock import MagicMock, create_autospec

import pytest
from argus_testkit import Assertion, Scenario, all_of, calling, one_record_was_logged
from core import parse_iso
from core.models import Alert, IncidentStatus
from evidence_contract import (
    AudienceChange,
    ChangeEvent,
    DeploymentChanges,
    FileRead,
    FileStatus,
    FlagChange,
    Ownership,
    RecordedFlagChange,
    ServiceDependency,
    ServiceScaling,
    Side,
)
from incident_events import (
    ActionRecommended,
    ActionRefused,
    IncidentEvent,
    Publisher,
    RetrievalUnanswered,
)
from investigation_contract import (
    EstablishedOnset,
    FailureMode,
    HowTheMinuteIsKnown,
    Hypothesis,
    MinutesSinceTheOnset,
)
from mitigation import propose_action
from mitigation.autonomy import admit
from mitigation_contract import (
    REVERT_FEATURE_FLAG,
    Action,
    ActionIdentity,
    ActionType,
    Attempt,
    Circumstances,
    DeployedAgain,
    DiscardCacheEntries,
    FlagUndo,
    Refusal,
    RestartService,
    RevertFeatureFlag,
    ScaleOut,
    why_it_was_refused,
)
from orchestrator.walk import ports
from orchestrator.walk.candidates import (
    A_RECORD_NOBODY_READ,
    the_circumstances,
    what_each_would_do,
)
from orchestrator.walk.deltas import StateDelta
from orchestrator.walk.gating import route_after_gate, tier_gate_node
from orchestrator.walk.routes import (
    FIXING_ROUTE,
    MITIGATING_ROUTE,
    NEXT_CANDIDATE_ROUTE,
)
from orchestrator.walk.state import (
    ActionInFlight,
    CandidateCursor,
    IncidentState,
    NoMitigationForTheMode,
    Recommended,
    RoundEvidence,
    WhatWasLearnt,
)

from orchestrator_test.framework.assertions import the_route_is
from orchestrator_test.framework.builders import (
    a_candidate_blaming,
    a_corruption_blamed_on,
    a_deployment,
    a_determined_hypothesis,
    a_new_id,
    a_placement,
    an_undetermined_hypothesis,
)

DONT_CARE_FLAG = "dont-care-flag"
DONT_CARE_SERVICE = "dont-care-service"
# The service `_a_mitigating_incident` is about.
SOME_SERVICE = "kuki-service"
SOME_CEILING = 5
PLATFORM_UNREACHABLE = "The deployment platform could not be reached."


@pytest.mark.unit
def test_the_gate_lets_an_action_of_a_kind_it_can_put_back_through(
    record_outcome: MagicMock
) -> None:
    Scenario() \
        .given(
            a_gated_incident := _a_mitigating_incident(
                proposing=_a_proposed_action()
            )
        ) \
        .when(lambda: tier_gate_node(a_gated_incident,
                                     record_outcome=record_outcome,
                                     admit=_a_kind_argus_may_take(),
                                     **_gated_with())) \
        .then(all_of(_the_gate_changed_nothing(),
                     _no_outcome_was_recorded(record_outcome)))


@pytest.mark.unit
def test_the_gate_rejects_an_action_of_a_kind_argus_may_not_take(
    record_outcome: MagicMock
) -> None:
    # The guarantee cannot rest on the agent that performs the write also
    # policing itself. The action here is perfectly well formed and carries a
    # descriptor - what refuses it is its kind being absent from the set of
    # mitigations somebody declared, which is the last point at which that can
    # still be heard for free.
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            a_gated_incident := _a_mitigating_incident(
                proposing=_a_proposed_action()
            )
        ) \
        .when(lambda: tier_gate_node(a_gated_incident,
                                     record_outcome=record_outcome,
                                     admit=_a_kind_argus_may_not_take(),
                                     **_gated_with(publisher=published.append))) \
        .then(all_of(_the_action_was_cleared(),
                     _nothing_was_narrated(),
                     _the_refusal_was_published(Refusal.NOT_A_GENERIC_MITIGATION,
                                                published)))


@pytest.mark.unit
def test_an_action_the_gate_refused_is_logged_with_why(
    record_outcome: MagicMock, caplog: pytest.LogCaptureFixture
) -> None:
    # A refusal moves no status - the walk goes on to the next candidate - so
    # nothing else says that an action was stopped here, or why.
    Scenario() \
        .given(
            calling(lambda: caplog.set_level(logging.INFO)),
            a_gated_incident := _a_mitigating_incident(
                proposing=_a_proposed_action()
            )
        ) \
        .when(lambda: tier_gate_node(a_gated_incident,
                                     record_outcome=record_outcome,
                                     admit=_a_kind_argus_may_not_take(),
                                     **_gated_with())) \
        .then(
            one_record_was_logged(caplog, "orchestrator.walk.gating", logging.INFO,
                                  "action refused",
                                  values={"refusal": Refusal.NOT_A_GENERIC_MITIGATION,
                                          "action_type": REVERT_FEATURE_FLAG,
                                          "subject": DONT_CARE_FLAG})
        )


@pytest.mark.unit
def test_a_candidate_nothing_was_proposed_for_is_logged_by_what_it_blames(
    record_outcome: MagicMock, caplog: pytest.LogCaptureFixture
) -> None:
    # There is no action to name, and a walk may pass several candidates like this
    # one: without the candidate's own, each of the lines reads the same.
    a_flag_blamed = "monthly-spend-feature"

    Scenario() \
        .given(
            calling(lambda: caplog.set_level(logging.INFO)),
            a_gated_incident := _a_mitigating_incident(
                about=a_determined_hypothesis(a_new_id()).model_copy(
                    update={"subject": a_flag_blamed}))
        ) \
        .when(lambda: tier_gate_node(a_gated_incident,
                                     record_outcome=record_outcome,
                                     admit=admit,
                                     **_gated_with())) \
        .then(
            one_record_was_logged(caplog, "orchestrator.walk.gating", logging.INFO,
                                  "action refused",
                                  values={"action_type": None,
                                          "failure_mode": FailureMode.FEATURE_FLAG_TOGGLE,
                                          "subject": a_flag_blamed})
        )


@pytest.mark.unit
def test_the_gate_rejects_an_incident_with_no_proposed_action(
    record_outcome: MagicMock
) -> None:
    # The walk reaches the gate whether or not a proposal was made: with no
    # candidate there is nothing to answer, and the refusal is still the only
    # account of why this attempt ended. Admissibility is not what stops this
    # one, so the gate is handed the policy itself - a refusal here has to come
    # from the absence and nothing else.
    published: list[IncidentEvent] = []

    Scenario() \
        .given(a_gated_incident := _a_mitigating_incident()) \
        .when(lambda: tier_gate_node(a_gated_incident,
                                     record_outcome=record_outcome,
                                     admit=_a_kind_argus_may_take(),
                                     **_gated_with(publisher=published.append))) \
        .then(all_of(_the_action_was_cleared(),
                     _nothing_was_narrated(),
                     _the_refusal_was_published(Refusal.NO_MITIGATION_PROPOSED,
                                                published)))


@pytest.mark.unit
def test_a_candidate_the_gate_refused_is_recorded_as_never_having_been_tried(
    record_outcome: MagicMock
) -> None:
    # A refused action is not the candidate being wrong - it is the candidate
    # never having been put to the question, and its row has to say so. The
    # reason is written down here because this is the only place that knows it:
    # the rejection clears the action on the way out.
    Scenario() \
        .given(
            some_candidate := a_determined_hypothesis(a_new_id()),
            a_gated_incident := _a_mitigating_incident(
                proposing=_a_proposed_action(), about=some_candidate
            )
        ) \
        .when(lambda: tier_gate_node(a_gated_incident,
                                     record_outcome=record_outcome,
                                     admit=_a_kind_argus_may_not_take(),
                                     **_gated_with())) \
        .then(_the_candidate_was_recorded_as_untried(
            some_candidate,
            why_it_was_refused(Refusal.NOT_A_GENERIC_MITIGATION),
            record_outcome))


@pytest.mark.unit
def test_an_admitted_action_is_routed_to_the_node_that_performs_it() -> None:
    Scenario() \
        .given(
            an_admitted_incident := _a_mitigating_incident(
                proposing=_a_proposed_action()
            )
        ) \
        .when(lambda: route_after_gate(an_admitted_incident)) \
        .then(the_route_is(MITIGATING_ROUTE))


@pytest.mark.unit
def test_a_rejected_action_is_handed_to_the_walk() -> None:
    # The gate clears the action it refused rather than marking the incident
    # escalated: the refusal is about this action, and the explanations after
    # it on the list may be answered by one Argus may take. Whether anything
    # the walk's decision, made in one place - so a rejected action reaches no
    # state-changing call, and no premature ending either.
    Scenario() \
        .given(a_rejected_incident := _a_mitigating_incident()) \
        .when(lambda: route_after_gate(a_rejected_incident)) \
        .then(the_route_is(NEXT_CANDIDATE_ROUTE))


@pytest.mark.unit
def test_an_incident_carrying_a_recommendation_stops_trying_candidates() -> None:
    # One of the two refusals that end the mitigation phase rather than reaching
    # for the next explanation. Four of the others reject a particular action, so
    # another candidate is worth trying; this rejects the possibility of
    # confirming any action on this incident, and a second candidate is no
    # better placed than the first - it would be refused for the same reason,
    # and each pass would overwrite the recommendation with its own.
    #
    # On to Code-Fix rather than out of the graph. Nobody is going to take the
    # action, so the fault it would have held off is still in the code and
    # still worth a patch - which is the same reason a mitigation that *worked*
    # goes there.
    Scenario() \
        .given(
            an_incident_carrying_a_recommendation := _a_mitigating_incident()
            .model_copy(update={"ending": Recommended(action=_a_proposed_action())})
        ) \
        .when(lambda: route_after_gate(an_incident_carrying_a_recommendation)) \
        .then(the_route_is(FIXING_ROUTE))


@pytest.mark.unit
def test_an_incident_whose_mode_nothing_answers_stops_trying_candidates() -> None:
    # The second refusal that ends the mitigation phase, and for the reason the
    # recommendation does: the next candidate is no better placed. Here it is
    # worse placed - a less likely explanation than the one that said nothing
    # applies - and on to Code-Fix, because what is owed is a change nobody here
    # may make, and a proposal is the only thing anybody gets.
    Scenario() \
        .given(
            an_incident_nothing_answers := _a_mitigating_incident(
                whose_mode_has_no_mitigation=True
            )
        ) \
        .when(lambda: route_after_gate(an_incident_nothing_answers)) \
        .then(the_route_is(FIXING_ROUTE))


@pytest.mark.unit
@pytest.mark.parametrize(("mode", "refusal"), [
    (FailureMode.UPSTREAM_DEPENDENCY_FAILURE, Refusal.SOMEBODY_ELSES_SERVICE),
    (FailureMode.MONITORING_CONFIGURATION_DRIFT, Refusal.WOULD_UNDO_A_MEANT_CHANGE)
], ids=["upstream", "drift"])
def test_a_mode_argus_takes_nothing_for_is_refused_for_its_own_reason(
    mode: FailureMode,
    refusal: Refusal,
    record_outcome: MagicMock
) -> None:
    # Two silences reach this node, and a reader has to be able to tell them
    # apart. This one is a decision: the cause is known, and Argus takes no
    # mitigation for it - somebody outside this system has to act. The other is
    # a gap: the mitigation exists and could not identify what to act on. And
    # the decision has two reasons, which a reader acts on differently: the
    # fault is somebody else's to put right, or the one action that reaches it
    # would undo work that was meant.
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            a_gated_incident := _a_mitigating_incident(
                about=_a_cause_with_no_mitigation(mode)
            )
        ) \
        .when(lambda: tier_gate_node(a_gated_incident,
                                     record_outcome=record_outcome,
                                     admit=_a_kind_argus_may_take(),
                                     **_gated_with(publisher=published.append))) \
        .then(all_of(_the_action_was_cleared(),
                     _the_refusal_was_published(refusal, published)))


@pytest.mark.unit
@pytest.mark.parametrize(("mode", "refusal"), [
    (FailureMode.UPSTREAM_DEPENDENCY_FAILURE, Refusal.SOMEBODY_ELSES_SERVICE),
    (FailureMode.MONITORING_CONFIGURATION_DRIFT, Refusal.WOULD_UNDO_A_MEANT_CHANGE)
], ids=["upstream", "drift"])
def test_a_mode_argus_takes_nothing_for_ends_the_mitigation_phase(
    mode: FailureMode,
    refusal: Refusal,
    record_outcome: MagicMock
) -> None:
    # The refusal above, and what follows from it. A candidate is the likeliest
    # explanation still standing, and this one says no mitigation applies - so a
    # lower one that does admit a mitigation is a less likely reading of the same
    # evidence, and acting on it would be acting against the diagnosis. Where the
    # leading explanation is a deliberate change the monitoring did not follow,
    # the next one down is reliably the rollback that undoes it.
    #
    # Recorded on the incident rather than read back off the refusal, because the
    # status is derived from the incident and never from what was published; and
    # narrated, because it moves the incident - without the refusal's reason,
    # which the refusal's own line gives one line above.
    Scenario() \
        .given(
            a_gated_incident := _a_mitigating_incident(
                about=_a_cause_with_no_mitigation(mode)
            )
        ) \
        .when(lambda: tier_gate_node(a_gated_incident,
                                     record_outcome=record_outcome,
                                     admit=_a_kind_argus_may_take(),
                                     **_gated_with())) \
        .then(all_of(_it_was_recorded_that_the_mode_has_no_mitigation(),
                     _the_end_of_mitigation_was_narrated(refusal)))


@pytest.mark.unit
def test_a_cause_nobody_could_act_on_is_still_refused_as_unproposed(
    record_outcome: MagicMock
) -> None:
    # The evidence's silence. A flag toggle is answered by a revert, so an
    # incident that reached the gate without one, its flag record read, had a
    # mitigation and no subject to point it at - which is the evidence being
    # thin rather than Argus having nothing to offer.
    published: list[IncidentEvent] = []

    Scenario() \
        .given(a_gated_incident := _a_mitigating_incident(whose_flag_record_reads=[])) \
        .when(lambda: tier_gate_node(a_gated_incident,
                                     record_outcome=record_outcome,
                                     admit=_a_kind_argus_may_take(),
                                     **_gated_with(publisher=published.append))) \
        .then(_the_refusal_was_published(Refusal.NO_MITIGATION_PROPOSED, published))


@pytest.mark.unit
def test_a_candidate_naming_a_flag_the_provider_never_recorded_is_left_to_a_person(
    record_outcome: MagicMock
) -> None:
    # The provider was read and holds no change to the flag the candidate
    # blames, so nothing says which way to put it back. Said as "no mitigation
    # was proposed", a write-up read it as Argus having no flag mitigation and
    # never told a person to switch the flag off.
    published: list[IncidentEvent] = []
    some_candidate = a_determined_hypothesis(a_new_id()).model_copy(
        update={"subject": "kuki-flag"})

    Scenario() \
        .given(
            a_gated_incident := _a_mitigating_incident(about=some_candidate,
                                                       whose_flag_record_reads=[])
        ) \
        .when(lambda: tier_gate_node(a_gated_incident,
                                     record_outcome=record_outcome,
                                     admit=_a_kind_argus_may_take(),
                                     **_gated_with(publisher=published.append))) \
        .then(all_of(
            _the_refusal_was_published(Refusal.NAMED_CHANGE_NOT_RECORDED, published),
            _the_candidate_was_recorded_as_untried(
                some_candidate, why_it_was_refused(Refusal.NAMED_CHANGE_NOT_RECORDED),
                record_outcome)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("candidate", "evidence", "refusal"), [
    (a_candidate_blaming(a_new_id(), DONT_CARE_FLAG),
     RoundEvidence(flag_changes=None, deployments=[]), Refusal.FLAG_HISTORY_NOT_READ),
    (a_corruption_blamed_on(a_new_id(), a_deployment().reference),
     RoundEvidence(flag_changes=[], deployments=None), Refusal.DEPLOY_HISTORY_NOT_READ)
], ids=["a-flag-and-the-flags-unread", "a-revision-and-the-deploys-unread"])
def test_a_candidate_whose_record_nobody_could_read_is_refused_naming_the_record(
    candidate: Hypothesis,
    evidence: RoundEvidence,
    refusal: Refusal,
    record_outcome: MagicMock
) -> None:
    # Which record, because reading it is what the person who takes over does first.
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            a_gated_incident := _a_mitigating_incident(about=candidate).model_copy(
                update={"evidence": evidence})
        ) \
        .when(lambda: tier_gate_node(a_gated_incident,
                                     record_outcome=record_outcome,
                                     admit=_a_kind_argus_may_take(),
                                     **_gated_with(publisher=published.append))) \
        .then(all_of(
            _the_refusal_was_published(refusal, published),
            _the_candidate_was_recorded_as_untried(
                candidate, why_it_was_refused(refusal), record_outcome),
            _the_trying_ended_there(expected=False)
        ))


@pytest.mark.unit
def test_a_candidate_naming_a_flag_somebody_has_put_back_is_said_to_be_that(
    record_outcome: MagicMock
) -> None:
    # The gate reads the incident's onset, which is what tells a flag put back from
    # one that only moved twice.
    published: list[IncidentEvent] = []
    some_flag = "kuki-flag"
    some_candidate = a_determined_hypothesis(a_new_id()).model_copy(
        update={"subject": some_flag})

    Scenario() \
        .given(
            a_gated_incident := _a_mitigating_incident(
                about=some_candidate,
                whose_onset_was=datetime(2026, 9, 22, 9, 15, tzinfo=UTC),
                whose_flag_record_reads=[
                    FlagChange(flag=some_flag, enabled=True,
                               occurred_at=parse_iso("2026-09-22T09:15:00Z")),
                    FlagChange(flag=some_flag, enabled=False,
                               occurred_at=parse_iso("2026-09-22T09:20:00Z"))
                ]
            )
        ) \
        .when(lambda: tier_gate_node(a_gated_incident,
                                     record_outcome=record_outcome,
                                     admit=_a_kind_argus_may_take(),
                                     **_gated_with(publisher=published.append))) \
        .then(all_of(
            _the_refusal_was_published(Refusal.FLAG_ALREADY_PUT_BACK, published),
            _the_candidate_was_recorded_as_untried(
                some_candidate, why_it_was_refused(Refusal.FLAG_ALREADY_PUT_BACK),
                record_outcome)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("ran_since", "refusal"), [
    (timedelta(minutes=8), Refusal.DEPLOYED_AGAIN_SINCE),
    (timedelta(0), Refusal.NEWEST_DEPLOY_NOT_BLAMED)
], ids=["deployed-since-the-onset", "deployed-by-the-onset"])
def test_a_rollback_refused_for_a_later_deploy_names_the_blamed_revision_and_the_running_one(
    record_outcome: MagicMock, ran_since: timedelta, refusal: Refusal
) -> None:
    # A person chooses between going back twice and going forward, and cannot from a line
    # that says only that something else was deployed.
    published: list[IncidentEvent] = []
    the_onset = datetime(2026, 9, 22, 9, 15, tzinfo=UTC)
    the_blamed, the_running = "a" * 40, "b" * 40
    some_candidate = a_determined_hypothesis(a_new_id()).model_copy(
        update={"failure_mode": FailureMode.BAD_DEPLOYMENT, "subject": the_blamed})

    Scenario() \
        .given(
            a_gated_incident := _a_mitigating_incident(
                about=some_candidate,
                whose_onset_was=the_onset,
                whose_deploys_were=[
                    a_deployment().model_copy(update={"reference": revision, "occurred_at": at})
                    for revision, at in ((the_blamed, the_onset),
                                         (the_running, the_onset + ran_since))
                ]
            )
        ) \
        .when(lambda: tier_gate_node(a_gated_incident,
                                     record_outcome=record_outcome,
                                     admit=_a_kind_argus_may_take(),
                                     **_gated_with(publisher=published.append))) \
        .then(all_of(
            _the_refusal_was_published(refusal, published),
            _the_revisions_published_are(
                DeployedAgain(began_with=the_blamed, running=the_running), published)
        ))


@pytest.mark.unit
def test_a_change_of_who_gets_a_flag_is_refused_naming_who_did_and_who_does(
    record_outcome: MagicMock
) -> None:
    published: list[IncidentEvent] = []
    some_flag = "new-checkout"
    the_widening = AudienceChange(flag=some_flag, before="5% of users", after="everybody",
                                  occurred_at=parse_iso("2026-09-22T09:15:00Z"), actor="dana")

    Scenario() \
        .given(
            a_gated_incident := _a_mitigating_incident(
                about=a_candidate_blaming(a_new_id(), some_flag),
                whose_onset_was=datetime(2026, 9, 22, 9, 15, tzinfo=UTC),
                whose_flag_record_reads=[the_widening]
            )
        ) \
        .when(lambda: tier_gate_node(a_gated_incident,
                                     record_outcome=record_outcome,
                                     admit=_a_kind_argus_may_take(),
                                     **_gated_with(publisher=published.append))) \
        .then(all_of(
            _the_refusal_was_published(Refusal.FLAG_AUDIENCE_CHANGED, published),
            _the_audiences_published_are([the_widening], published)
        ))


@pytest.mark.unit
def test_a_flag_put_back_is_refused_naming_nobody_who_gets_it(record_outcome: MagicMock) -> None:
    published: list[IncidentEvent] = []
    some_flag = "new-checkout"

    Scenario() \
        .given(
            a_gated_incident := _a_mitigating_incident(
                about=a_candidate_blaming(a_new_id(), some_flag),
                whose_onset_was=datetime(2026, 9, 22, 9, 15, tzinfo=UTC),
                whose_flag_record_reads=[
                    AudienceChange(flag=some_flag, before="5% of users", after="everybody",
                                   occurred_at=parse_iso("2026-09-22T09:15:00Z")),
                    FlagChange(flag=some_flag, enabled=False,
                               occurred_at=parse_iso("2026-09-22T09:20:00Z"))
                ]
            )
        ) \
        .when(lambda: tier_gate_node(a_gated_incident,
                                     record_outcome=record_outcome,
                                     admit=_a_kind_argus_may_take(),
                                     **_gated_with(publisher=published.append))) \
        .then(all_of(
            _the_refusal_was_published(Refusal.FLAG_ALREADY_PUT_BACK, published),
            _the_audiences_published_are([None], published)
        ))


def _the_audiences_published_are(expected: list[AudienceChange | None],
                                 published: list[IncidentEvent]) -> Assertion[StateDelta]:
    def assertion(dont_care_updates: StateDelta) -> bool:
        told = [event.audience for event in published if isinstance(event, ActionRefused)]

        if told != expected:
            raise AssertionError(f"Expected the refusal to name {expected}, got {told}.")

        return True

    return assertion


def _the_revisions_published_are(expected: DeployedAgain,
                                 published: list[IncidentEvent]) -> Assertion[StateDelta]:
    def assertion(dont_care_updates: StateDelta) -> bool:
        told = [event.deployed_again for event in published if isinstance(event, ActionRefused)]

        if told != [expected]:
            raise AssertionError(f"Expected the refusal to name [{expected}], got {told}.")

        return True

    return assertion


@pytest.mark.unit
def test_a_change_several_deploys_carried_is_said_to_be_that(
    record_outcome: MagicMock
) -> None:
    # Said as evidence that named nothing, a person was sent looking for a change the
    # incident already had, twice over. The gate reads the diffs and the onset, which
    # are what say that more than one deploy made it.
    published: list[IncidentEvent] = []
    some_file = "src/io_shop/months.py"
    some_candidate = a_corruption_blamed_on(a_new_id(), some_file)

    Scenario() \
        .given(
            a_gated_incident := _an_incident_whose_deploys_each_changed(
                some_file, about=some_candidate)
        ) \
        .when(lambda: tier_gate_node(a_gated_incident,
                                     record_outcome=record_outcome,
                                     admit=_a_kind_argus_may_take(),
                                     **_gated_with(publisher=published.append))) \
        .then(all_of(
            _the_refusal_was_published(Refusal.CARRIED_BY_SEVERAL_DEPLOYS, published),
            _the_candidate_was_recorded_as_untried(
                some_candidate, why_it_was_refused(Refusal.CARRIED_BY_SEVERAL_DEPLOYS),
                record_outcome),
            _the_trying_ended_there(expected=False)
        ))


@pytest.mark.unit
def test_an_action_found_only_at_the_gate_is_not_taken(
    record_outcome: MagicMock
) -> None:
    # Nothing was proposed, and asked again the policy has an action: a worker
    # upgraded between the two steps. The gate judges what is put to it, so an
    # action it came upon by itself is one nobody proposed.
    published: list[IncidentEvent] = []
    some_flag = "kuki-flag"

    Scenario() \
        .given(
            a_gated_incident := _a_mitigating_incident(
                about=a_candidate_blaming(a_new_id(), some_flag),
                whose_flag_record_reads=[
                    FlagChange(flag=some_flag, enabled=True,
                               occurred_at=parse_iso("2026-09-22T09:15:00Z"))
                ]
            )
        ) \
        .when(lambda: tier_gate_node(a_gated_incident,
                                     record_outcome=record_outcome,
                                     admit=_a_kind_argus_may_take(),
                                     **_gated_with(publisher=published.append))) \
        .then(all_of(
            _the_action_was_cleared(),
            _the_refusal_was_published(Refusal.NO_MITIGATION_PROPOSED, published)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("mode", "refusal"), [
    (FailureMode.UPSTREAM_DEPENDENCY_FAILURE, Refusal.SOMEBODY_ELSES_SERVICE),
    (FailureMode.MONITORING_CONFIGURATION_DRIFT, Refusal.WOULD_UNDO_A_MEANT_CHANGE)
], ids=["upstream", "drift"])
def test_the_candidate_row_says_why_argus_takes_nothing_for_this_kind_of_failure(
    mode: FailureMode,
    refusal: Refusal,
    record_outcome: MagicMock
) -> None:
    # The row is read beside the other candidates rather than on the timeline,
    # so it has to say what happened to this explanation in full - and "no
    # mitigation was proposed" would read, wrongly, as an investigation that
    # came up short. Each mode says its own reason: "no mitigation Argus can take
    # answers this" is false of drift, where a rollback answers it and is
    # declined, and a model reading it wrote that Argus could not act.
    some_candidate = _a_cause_with_no_mitigation(mode)

    Scenario() \
        .given(
            a_gated_incident := _a_mitigating_incident(about=some_candidate)
        ) \
        .when(lambda: tier_gate_node(a_gated_incident,
                                     record_outcome=record_outcome,
                                     admit=_a_kind_argus_may_take(),
                                     **_gated_with())) \
        .then(_the_candidate_was_recorded_as_untried(some_candidate,
                                                     why_it_was_refused(refusal),
                                                     record_outcome))


@pytest.mark.unit
def test_a_candidate_that_named_no_mode_is_refused_as_unproposed(
    record_outcome: MagicMock
) -> None:
    # A mode nobody determined is not a mode nothing answers. There was nothing
    # to look a mitigation up by, which is the investigation coming up short -
    # and telling a reader that this kind of failure has no answer would be
    # saying something about a kind nobody named.
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            a_gated_incident := _a_mitigating_incident(about=_a_cause_nobody_named())
        ) \
        .when(lambda: tier_gate_node(a_gated_incident,
                                     record_outcome=record_outcome,
                                     admit=_a_kind_argus_may_take(),
                                     **_gated_with(publisher=published.append))) \
        .then(_the_refusal_was_published(Refusal.NO_MITIGATION_PROPOSED, published))


@pytest.mark.unit
def test_an_action_addressed_outside_the_estate_is_refused(
    record_outcome: MagicMock
) -> None:
    # The second gate, and the first refusal that is about the *instance*
    # rather than the kind. A restart is pre-authorised, and this one names a
    # service the register has nothing to say about - which is where a mistyped
    # name, a third party's, and one a model invented all land together.
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            an_incident_aimed_elsewhere := _a_mitigating_incident(
                proposing=_a_proposed_restart("io-billing"),
                listing=[_a_dependency_of_ours("io-pricing")]
            )
        ) \
        .when(lambda: tier_gate_node(an_incident_aimed_elsewhere,
                                     record_outcome=record_outcome,
                                     admit=_a_kind_argus_may_take(),
                                     **_gated_with(publisher=published.append))) \
        .then(all_of(_the_action_was_cleared(),
                     _nothing_was_narrated(),
                     _the_refusal_was_published(
                         Refusal.OUTSIDE_WHAT_ARGUS_MAY_TOUCH, published)))


@pytest.mark.unit
def test_a_restart_of_a_dependency_the_register_calls_ours_is_let_through(
    record_outcome: MagicMock
) -> None:
    # The whole point of the mode at the gate: a service Argus was never paged
    # about, touched anyway, because the register says the alerting service
    # calls it and the organisation owns it. Without this the second gate would
    # be a refusal with no matching permission.
    Scenario() \
        .given(
            an_incident_blaming_a_dependency := _a_mitigating_incident(
                proposing=_a_proposed_restart("io-pricing"),
                listing=[_a_dependency_of_ours("io-pricing")]
            )
        ) \
        .when(lambda: tier_gate_node(an_incident_blaming_a_dependency,
                                     record_outcome=record_outcome,
                                     admit=_a_kind_argus_may_take(),
                                     **_gated_with())) \
        .then(all_of(_the_gate_changed_nothing(),
                     _no_outcome_was_recorded(record_outcome)))


@pytest.mark.unit
def test_an_action_nothing_could_confirm_is_refused(
    record_outcome: MagicMock
) -> None:
    # The one refusal that is not a judgement on the action. The kind is
    # pre-authorised, the subject is Argus's to touch, and
    # the action may well be exactly right. What stops it is that nothing
    # would say afterwards whether it worked.
    #
    # Read off how the incident was dated. An onset stated by the alert means
    # the metrics measured none, which means no series departed, which means
    # recovery has nothing to be judged on: the only thing that would answer is
    # whatever raised the alert, running again on a schedule Argus does not
    # control. An action taken here would be taken, reported, and never judged.
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            an_incident_no_series_carries := _a_mitigating_incident(
                proposing=_a_proposed_action(),
                dated_by_the_alert=datetime(2026, 9, 22, 9, 19, 43, tzinfo=UTC)
            )
        ) \
        .when(lambda: tier_gate_node(an_incident_no_series_carries,
                                     record_outcome=record_outcome,
                                     admit=_a_kind_argus_may_take(),
                                     **_gated_with(publisher=published.append))) \
        .then(all_of(_the_action_was_cleared(),
                     _the_recommendation_was_narrated(Refusal.NOTHING_COULD_CONFIRM_IT),
                     _the_refusal_was_published(
                         Refusal.NOTHING_COULD_CONFIRM_IT, published)))


@pytest.mark.unit
def test_a_refusal_and_its_recommendation_say_the_number_of_the_candidate_they_answer(
    record_outcome: MagicMock
) -> None:
    # The move to mitigating names no candidate, so these are where a reader
    # learns which cause was refused - a chat has no candidate panel to look
    # it up in, and two candidates refused for one reason read as one.
    published: list[IncidentEvent] = []
    a_second_rounds_candidate = a_determined_hypothesis(a_new_id()).model_copy(
        update={"number": 3})

    Scenario() \
        .given(
            an_incident_no_series_carries := _a_mitigating_incident(
                proposing=_a_proposed_action(),
                about=a_second_rounds_candidate,
                dated_by_the_alert=datetime(2026, 9, 22, 9, 19, 43, tzinfo=UTC)
            )
        ) \
        .when(lambda: tier_gate_node(an_incident_no_series_carries,
                                     record_outcome=record_outcome,
                                     admit=_a_kind_argus_may_take(),
                                     **_gated_with(publisher=published.append))) \
        .then(
            _what_was_published_was_for_candidate(3, published)
        )


@pytest.mark.unit
def test_an_action_on_an_incident_its_own_series_measured_is_let_through(
    record_outcome: MagicMock
) -> None:
    # The branch every existing incident takes. A measured onset means a series
    # departed, and a series that departed is one that can be watched coming
    # back - so the action is confirmable and the gate has nothing to say.
    Scenario() \
        .given(
            an_ordinary_incident := _a_mitigating_incident(
                proposing=_a_proposed_action()
            )
        ) \
        .when(lambda: tier_gate_node(an_ordinary_incident,
                                     record_outcome=record_outcome,
                                     admit=_a_kind_argus_may_take(),
                                     **_gated_with())) \
        .then(all_of(_the_gate_changed_nothing(),
                     _no_outcome_was_recorded(record_outcome)))


@pytest.mark.unit
def test_an_action_that_answers_for_itself_is_let_through_on_a_stated_onset(
    record_outcome: MagicMock
) -> None:
    # The same incident as the refusal above - an onset the alert stated, and
    # readings that already cover its minutes - and the opposite outcome,
    # because the inference stops one step earlier for this kind of action.
    #
    # "Nothing could confirm it" is a claim about the *channel*: no series
    # departed, so no level can be watched coming back down, and the readings
    # are already saying everything they will ever say. That holds here as much
    # as it does above. What it does not reach is an action that answers for
    # itself: a store reporting how many of the entries it was named are now
    # gone has said whether the action worked, and said it without any series
    # moving at all.
    #
    # Refused here, Argus would recommend a change it could have made and
    # confirmed in the same second, on an incident that then reads as handled.
    the_alerting_service = "kuki-service"

    Scenario() \
        .given(
            an_incident_no_series_carries := _a_mitigating_incident(
                proposing=_a_proposed_discard(the_alerting_service),
                dated_by_the_alert=datetime(2026, 9, 22, 9, 19, 43, tzinfo=UTC)
            )
        ) \
        .when(lambda: tier_gate_node(an_incident_no_series_carries,
                                     record_outcome=record_outcome,
                                     admit=_a_kind_argus_may_take(),
                                     **_gated_with())) \
        .then(all_of(_the_gate_changed_nothing(),
                     _no_outcome_was_recorded(record_outcome)))


@pytest.mark.unit
def test_an_action_on_an_incident_none_of_whose_minutes_were_published_is_let_through(
    record_outcome: MagicMock
) -> None:
    # The other alert-dated shape, and the one the refusal above must not reach.
    # Its onset is stated for the same reason - no series departed, so none could
    # be measured - and the inference that nothing could confirm an action stops
    # holding at the last step. A channel can be watched coming back in two ways,
    # a level falling or a reading existing, and this incident is waiting on the
    # second: none of its minutes has been published yet, and the readings arriving is
    # what would say the action worked.
    #
    # Refused here, the walk recommends a flag revert it could have taken in
    # seconds and confirmed within a minute - and the incident reads as handled.
    Scenario() \
        .given(
            an_incident_the_service_said_nothing_of := _a_mitigating_incident(
                proposing=_a_proposed_action(),
                dated_by_the_alert=datetime(2026, 9, 22, 9, 19, 43, tzinfo=UTC),
                minutes=MinutesSinceTheOnset.NONE_PUBLISHED
            )
        ) \
        .when(lambda: tier_gate_node(an_incident_the_service_said_nothing_of,
                                     record_outcome=record_outcome,
                                     admit=_a_kind_argus_may_take(),
                                     **_gated_with())) \
        .then(all_of(_the_gate_changed_nothing(),
                     _no_outcome_was_recorded(record_outcome)))


@pytest.mark.unit
def test_an_action_is_left_to_a_person_where_the_metrics_could_not_be_read(
    record_outcome: MagicMock
) -> None:
    # Not a service that stopped reporting, whose return would confirm the action, and
    # not one known to have reported throughout: a read that went unanswered says
    # neither. The person is told that, and handed the same action.
    published: list[IncidentEvent] = []
    some_action = _a_proposed_action()
    some_candidate = a_determined_hypothesis(a_new_id())

    Scenario() \
        .given(
            an_incident_whose_metrics_failed := _a_mitigating_incident(
                proposing=some_action,
                about=some_candidate,
                dated_by_the_alert=datetime(2026, 9, 22, 9, 19, 43, tzinfo=UTC),
                minutes=MinutesSinceTheOnset.NOT_READ
            )
        ) \
        .when(lambda: tier_gate_node(an_incident_whose_metrics_failed,
                                     record_outcome=record_outcome,
                                     admit=_a_kind_argus_may_take(),
                                     **_gated_with(publisher=published.append))) \
        .then(all_of(
            _the_action_was_cleared(),
            _it_was_kept_as_the_recommendation(some_action),
            _the_recommendation_was_narrated(Refusal.METRICS_NOT_READ),
            _the_refusal_was_published(Refusal.METRICS_NOT_READ, published),
            _the_recommendation_was_published(DONT_CARE_FLAG, published),
            _the_candidate_was_recorded_as_untried(
                some_candidate, why_it_was_refused(Refusal.METRICS_NOT_READ),
                record_outcome)))


@pytest.mark.unit
def test_an_action_is_left_to_a_person_where_the_service_has_come_back(
    record_outcome: MagicMock
) -> None:
    # Somebody repaired it, or it repaired itself, while Argus was looking for the cause.
    # Taken now, the action is watched on a well service, confirmed and left in place.
    published: list[IncidentEvent] = []
    some_action = _a_proposed_action()
    some_candidate = a_determined_hypothesis(a_new_id())
    has_come_back = _a_service_that(came_back=True)
    an_incident_that_is_over = _a_mitigating_incident(
        proposing=some_action, about=some_candidate,
        whose_onset_was=datetime(2026, 9, 22, 10, 0, tzinfo=UTC)
    )

    Scenario() \
        .given(an_incident_that_is_over) \
        .when(lambda: tier_gate_node(an_incident_that_is_over,
                                     record_outcome=record_outcome,
                                     admit=_a_kind_argus_may_take(),
                                     **_gated_with(has_come_back=has_come_back,
                                                   publisher=published.append))) \
        .then(all_of(
            _it_was_asked_of(has_come_back, (an_incident_that_is_over.alert,
                                             an_incident_that_is_over.history.onset)),
            _the_action_was_cleared(),
            _it_was_kept_as_the_recommendation(some_action),
            _the_recommendation_was_narrated(Refusal.THE_SERVICE_CAME_BACK),
            _the_refusal_was_published(Refusal.THE_SERVICE_CAME_BACK, published),
            _the_recommendation_was_published(DONT_CARE_FLAG, published),
            _the_candidate_was_recorded_as_untried(
                some_candidate, why_it_was_refused(Refusal.THE_SERVICE_CAME_BACK),
                record_outcome)))


@pytest.mark.unit
def test_an_action_refused_already_is_not_asked_whether_the_service_came_back(
    record_outcome: MagicMock
) -> None:
    # The question is a read, and the action's own refusal is what a person has to hear.
    has_come_back = _a_service_that(came_back=True)

    Scenario() \
        .given(an_incident := _a_mitigating_incident(proposing=_a_proposed_action())) \
        .when(lambda: tier_gate_node(an_incident,
                                     record_outcome=record_outcome,
                                     admit=_a_kind_argus_may_not_take(),
                                     **_gated_with(has_come_back=has_come_back))) \
        .then(_it_was_asked_of(has_come_back))


@pytest.mark.unit
@pytest.mark.parametrize("replicas_wanted", [SOME_CEILING, SOME_CEILING + 1],
                         ids=["at the ceiling", "over it"])
def test_a_scale_out_of_a_service_at_its_autoscaler_s_ceiling_is_left_to_a_person(
    replicas_wanted: int, record_outcome: MagicMock
) -> None:
    # The autoscaler takes back what is over its ceiling, so the replicas would be gone
    # before anything about them was measured. What helps is a higher ceiling, which is
    # somebody's limit on what the service may cost.
    published: list[IncidentEvent] = []
    some_action = ScaleOut(service=SOME_SERVICE)
    some_candidate = a_determined_hypothesis(a_new_id())
    what_scales = _a_service_scaled(replicas_wanted=replicas_wanted, ceiling=SOME_CEILING)

    Scenario() \
        .given(an_incident := _a_mitigating_incident(proposing=some_action,
                                                     about=some_candidate)) \
        .when(lambda: tier_gate_node(an_incident,
                                     record_outcome=record_outcome,
                                     admit=_a_kind_argus_may_take(),
                                     **_gated_with(what_scales=what_scales,
                                                   publisher=published.append))) \
        .then(all_of(
            _what_scales_it_was_asked_of(what_scales, SOME_SERVICE),
            _the_action_was_cleared(),
            _it_was_kept_as_the_recommendation(some_action),
            _the_recommendation_was_narrated(Refusal.AT_ITS_AUTOSCALER_S_CEILING),
            _the_refusal_was_published(Refusal.AT_ITS_AUTOSCALER_S_CEILING, published),
            _the_recommendation_was_published(SOME_SERVICE, published),
            _the_ceiling_was_said(SOME_CEILING, published),
            _the_candidate_was_recorded_as_untried(
                some_candidate, why_it_was_refused(Refusal.AT_ITS_AUTOSCALER_S_CEILING),
                record_outcome)))


@pytest.mark.unit
@pytest.mark.parametrize("ceiling", [SOME_CEILING, None],
                         ids=["under its ceiling", "sized by no autoscaler"])
def test_a_scale_out_with_room_is_let_through_and_nothing_is_said_of_what_scales_it(
    ceiling: int | None, record_outcome: MagicMock
) -> None:
    published: list[IncidentEvent] = []

    Scenario() \
        .given(an_incident := _a_mitigating_incident(
            proposing=ScaleOut(service=SOME_SERVICE))) \
        .when(lambda: tier_gate_node(
            an_incident,
            record_outcome=record_outcome,
            admit=_a_kind_argus_may_take(),
            **_gated_with(what_scales=_a_service_scaled(replicas_wanted=SOME_CEILING - 1,
                                                        ceiling=ceiling),
                          publisher=published.append)
        )) \
        .then(all_of(_the_gate_changed_nothing(),
                     _no_outcome_was_recorded(record_outcome),
                     _nothing_was_published(published)))


@pytest.mark.unit
def test_a_scale_out_is_let_through_where_what_scales_the_service_could_not_be_read(
    record_outcome: MagicMock
) -> None:
    # Most services meeting a load have room for it, and the wait after the action ends
    # by itself where the replicas are taken back. Said, so a reader of that ending knows
    # the ceiling was asked for.
    published: list[IncidentEvent] = []

    Scenario() \
        .given(an_incident := _a_mitigating_incident(
            proposing=ScaleOut(service=SOME_SERVICE))) \
        .when(lambda: tier_gate_node(
            an_incident,
            record_outcome=record_outcome,
            admit=_a_kind_argus_may_take(),
            **_gated_with(what_scales=_a_platform_that_does_not_say(),
                          publisher=published.append)
        )) \
        .then(all_of(_the_gate_changed_nothing(),
                     _no_outcome_was_recorded(record_outcome),
                     _it_was_said_to_have_not_answered(PLATFORM_UNREACHABLE, published)))


@pytest.mark.unit
def test_what_scales_the_service_is_not_asked_of_an_action_that_adds_no_replicas(
    record_outcome: MagicMock
) -> None:
    what_scales = _a_service_scaled(replicas_wanted=SOME_CEILING, ceiling=SOME_CEILING)

    Scenario() \
        .given(an_incident := _a_mitigating_incident(proposing=_a_proposed_action())) \
        .when(lambda: tier_gate_node(an_incident,
                                     record_outcome=record_outcome,
                                     admit=_a_kind_argus_may_take(),
                                     **_gated_with(what_scales=what_scales))) \
        .then(all_of(_the_gate_changed_nothing(),
                     _what_scales_it_was_asked_of(what_scales)))


@pytest.mark.unit
def test_what_scales_the_service_is_not_asked_of_a_scale_out_refused_already(
    record_outcome: MagicMock
) -> None:
    # A service that came back needs no ceiling raised.
    published: list[IncidentEvent] = []
    what_scales = _a_service_scaled(replicas_wanted=SOME_CEILING, ceiling=SOME_CEILING)

    Scenario() \
        .given(an_incident := _a_mitigating_incident(
            proposing=ScaleOut(service=SOME_SERVICE))) \
        .when(lambda: tier_gate_node(
            an_incident,
            record_outcome=record_outcome,
            admit=_a_kind_argus_may_take(),
            **_gated_with(has_come_back=_a_service_that(came_back=True),
                          what_scales=what_scales,
                          publisher=published.append)
        )) \
        .then(all_of(_the_refusal_was_published(Refusal.THE_SERVICE_CAME_BACK, published),
                     _what_scales_it_was_asked_of(what_scales),
                     _the_ceiling_was_said(None, published)))


@pytest.mark.unit
def test_an_action_a_series_dated_is_let_through_though_the_metrics_were_not_read(
    record_outcome: MagicMock
) -> None:
    # The alert dated nothing, so nothing says no series departed: the wait after the
    # action asks for the metrics again and has a level to watch. Every ordinary alarm
    # whose first read timed out would otherwise go to a person.
    Scenario() \
        .given(
            an_ordinary_incident_whose_metrics_failed := _a_mitigating_incident(
                proposing=_a_proposed_action(),
                minutes=MinutesSinceTheOnset.NOT_READ
            )
        ) \
        .when(lambda: tier_gate_node(an_ordinary_incident_whose_metrics_failed,
                                     record_outcome=record_outcome,
                                     admit=_a_kind_argus_may_take(),
                                     **_gated_with())) \
        .then(all_of(_the_gate_changed_nothing(),
                     _no_outcome_was_recorded(record_outcome)))


@pytest.mark.unit
def test_an_action_that_answers_for_itself_is_let_through_though_the_metrics_were_not_read(
    record_outcome: MagicMock
) -> None:
    # The store says how many of the entries it was named are gone, and no metric is
    # asked to agree.
    the_alerting_service = "kuki-service"

    Scenario() \
        .given(
            an_incident_whose_metrics_failed := _a_mitigating_incident(
                proposing=_a_proposed_discard(the_alerting_service),
                dated_by_the_alert=datetime(2026, 9, 22, 9, 19, 43, tzinfo=UTC),
                minutes=MinutesSinceTheOnset.NOT_READ
            )
        ) \
        .when(lambda: tier_gate_node(an_incident_whose_metrics_failed,
                                     record_outcome=record_outcome,
                                     admit=_a_kind_argus_may_take(),
                                     **_gated_with())) \
        .then(all_of(_the_gate_changed_nothing(),
                     _no_outcome_was_recorded(record_outcome)))


@pytest.mark.unit
def test_an_action_nothing_could_confirm_is_kept_as_the_recommendation(
    record_outcome: MagicMock
) -> None:
    # What separates this refusal from the others, which are judgements on the
    # action. Those reject something Argus should not do; this declines
    # something somebody else still should, so the incident has to carry it.
    some_action = _a_proposed_action()

    Scenario() \
        .given(
            an_incident_no_series_carries := _a_mitigating_incident(
                proposing=some_action,
                dated_by_the_alert=datetime(2026, 9, 22, 9, 19, 43, tzinfo=UTC)
            )
        ) \
        .when(lambda: tier_gate_node(an_incident_no_series_carries,
                                     record_outcome=record_outcome,
                                     admit=_a_kind_argus_may_take(),
                                     **_gated_with())) \
        .then(all_of(_the_action_was_cleared(),
                     _it_was_kept_as_the_recommendation(some_action)))


@pytest.mark.unit
def test_an_action_argus_may_not_take_is_not_recommended_to_anybody(
    record_outcome: MagicMock
) -> None:
    # The other refusals reject the action itself, so there is nothing here to
    # pass on. An incident recommending a kind nobody pre-authorised would be
    # telling a person to go and do the thing Argus was stopped from doing.
    Scenario() \
        .given(
            an_incident_proposing_the_unauthorised := _a_mitigating_incident(
                proposing=_a_proposed_action()
            )
        ) \
        .when(lambda: tier_gate_node(an_incident_proposing_the_unauthorised,
                                     record_outcome=record_outcome,
                                     admit=_a_kind_argus_may_not_take(),
                                     **_gated_with())) \
        .then(all_of(_the_action_was_cleared(),
                     _nothing_was_recommended()))


@pytest.mark.unit
def test_a_candidate_refused_for_where_it_was_aimed_says_so_in_its_row(
    record_outcome: MagicMock
) -> None:
    # "Argus does not do that" and "Argus does not touch that" ask different
    # people for different things - one to widen a declared set, the other to
    # correct an entry in the register - and the row is where whoever picks the
    # incident up finds out which was meant.
    Scenario() \
        .given(
            some_candidate := a_determined_hypothesis(a_new_id()),
            an_incident_aimed_elsewhere := _a_mitigating_incident(
                proposing=_a_proposed_restart("io-billing"),
                about=some_candidate
            )
        ) \
        .when(lambda: tier_gate_node(an_incident_aimed_elsewhere,
                                     record_outcome=record_outcome,
                                     admit=_a_kind_argus_may_take(),
                                     **_gated_with())) \
        .then(_the_candidate_was_recorded_as_untried(
            some_candidate,
            why_it_was_refused(Refusal.OUTSIDE_WHAT_ARGUS_MAY_TOUCH),
            record_outcome))


@pytest.mark.unit
def test_the_recommendation_is_published_beside_the_refusal(
    record_outcome: MagicMock
) -> None:
    # Two findings, published separately. A reader of the refusal learns that
    # Argus declined to act and why; only this says what should happen instead,
    # and it is the only line in the account anybody can act on.
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            an_incident_no_series_carries := _a_mitigating_incident(
                proposing=_a_proposed_action(),
                dated_by_the_alert=datetime(2026, 9, 22, 9, 19, 43, tzinfo=UTC)
            )
        ) \
        .when(lambda: tier_gate_node(an_incident_no_series_carries,
                                     record_outcome=record_outcome,
                                     admit=_a_kind_argus_may_take(),
                                     **_gated_with(publisher=published.append))) \
        .then(all_of(
            _the_refusal_was_published(Refusal.NOTHING_COULD_CONFIRM_IT, published),
            _the_recommendation_was_published(DONT_CARE_FLAG, published)))


@pytest.mark.unit
def test_a_refusal_about_the_action_itself_recommends_nothing_to_anybody(
    record_outcome: MagicMock
) -> None:
    # The others reject the action or had none, so there is nothing to hand on. An
    # account recommending a kind nobody pre-authorised would be telling a
    # person to go and cross the boundary Argus just held.
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            an_incident_proposing_the_unauthorised := _a_mitigating_incident(
                proposing=_a_proposed_action()
            )
        ) \
        .when(lambda: tier_gate_node(an_incident_proposing_the_unauthorised,
                                     record_outcome=record_outcome,
                                     admit=_a_kind_argus_may_not_take(),
                                     **_gated_with(publisher=published.append))) \
        .then(_nothing_was_published_recommending_anything(published))


@pytest.mark.unit
@pytest.mark.parametrize("named_by", ["name", "host"])
def test_a_failure_in_somebody_elses_service_names_whoever_the_register_says_runs_it(
    named_by: str,
    record_outcome: MagicMock
) -> None:
    # Argus takes nothing for another company's outage, and asks Code-Fix for no
    # change around it either. The refusal carries the register's entry for the
    # service the candidate blames - by its name or its host, in whatever case
    # the model wrote it - so a reader knows whom to ask; and the walk records
    # whose candidate it was, so the fix step knows not to look. The one blamed
    # is listed last, after one of ours and after another company's, so naming
    # whichever comes first names the wrong one.
    published: list[IncidentEvent] = []
    some_provider = _a_dependency_of_theirs("kuki-pay")
    some_candidate = _a_cause_with_no_mitigation(FailureMode.UPSTREAM_DEPENDENCY_FAILURE) \
        .model_copy(update={"subject": getattr(some_provider, named_by).upper()})

    Scenario() \
        .given(
            a_gated_incident := _a_mitigating_incident(
                about=some_candidate,
                listing=[_a_dependency_of_ours("io-pricing"),
                         _a_dependency_of_theirs("kuki-post"),
                         some_provider]
            )
        ) \
        .when(lambda: tier_gate_node(a_gated_incident,
                                     record_outcome=record_outcome,
                                     admit=_a_kind_argus_may_take(),
                                     **_gated_with(publisher=published.append))) \
        .then(all_of(
            _the_refusal_named_whose_service_it_is(some_provider, published),
            _it_was_recorded_whose_fault_it_was(some_candidate)
        ))


@pytest.mark.unit
def test_a_failure_at_an_address_two_of_theirs_share_names_the_first_the_register_lists(
    record_outcome: MagicMock
) -> None:
    # Two products of one company behind one address. Either entry says whom to ask, and
    # naming neither would leave a person with nobody.
    published: list[IncidentEvent] = []
    payments = _a_dependency_of_theirs("kuki-pay")
    refunds = _a_dependency_of_theirs("kuki-refunds").model_copy(update={"host": payments.host})
    some_candidate = _a_cause_with_no_mitigation(FailureMode.UPSTREAM_DEPENDENCY_FAILURE) \
        .model_copy(update={"subject": payments.host})

    Scenario() \
        .given(
            a_gated_incident := _a_mitigating_incident(about=some_candidate,
                                                       listing=[payments, refunds])
        ) \
        .when(lambda: tier_gate_node(a_gated_incident,
                                     record_outcome=record_outcome,
                                     admit=_a_kind_argus_may_take(),
                                     **_gated_with(publisher=published.append))) \
        .then(_the_refusal_named_whose_service_it_is(payments, published))


@pytest.mark.unit
def test_a_failure_blamed_on_one_of_our_own_services_names_no_other_company(
    record_outcome: MagicMock
) -> None:
    # The refusal says the failure is another company's, so naming one of our
    # own services beside it would contradict it.
    published: list[IncidentEvent] = []
    one_of_ours = _a_dependency_of_ours("io-pricing")
    some_candidate = _a_cause_with_no_mitigation(FailureMode.UPSTREAM_DEPENDENCY_FAILURE) \
        .model_copy(update={"subject": one_of_ours.name})

    Scenario() \
        .given(
            a_gated_incident := _a_mitigating_incident(about=some_candidate,
                                                       listing=[one_of_ours])
        ) \
        .when(lambda: tier_gate_node(a_gated_incident,
                                     record_outcome=record_outcome,
                                     admit=_a_kind_argus_may_take(),
                                     **_gated_with(publisher=published.append))) \
        .then(_the_refusal_named_whose_service_it_is(None, published))


@pytest.mark.unit
def test_a_failure_in_a_service_the_register_does_not_list_is_still_not_fixed_here(
    record_outcome: MagicMock
) -> None:
    # The mode says the fault is another company's whatever the register holds;
    # the entry only says whom to ask. With none found nobody is named, and the
    # fix step still does not look.
    published: list[IncidentEvent] = []
    some_candidate = _a_cause_with_no_mitigation(FailureMode.UPSTREAM_DEPENDENCY_FAILURE) \
        .model_copy(update={"subject": "kuki-unlisted"})

    Scenario() \
        .given(
            a_gated_incident := _a_mitigating_incident(about=some_candidate, listing=[])
        ) \
        .when(lambda: tier_gate_node(a_gated_incident,
                                     record_outcome=record_outcome,
                                     admit=_a_kind_argus_may_take(),
                                     **_gated_with(publisher=published.append))) \
        .then(all_of(
            _the_refusal_named_whose_service_it_is(None, published),
            _it_was_recorded_whose_fault_it_was(some_candidate)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("minutes", list(MinutesSinceTheOnset))
@pytest.mark.parametrize("dated_by_the_alert", [
    datetime(2026, 9, 22, 9, 19, 43, tzinfo=UTC),
    None
], ids=["dated by the alert", "dated by a series"])
@pytest.mark.parametrize("mode", list(FailureMode))
def test_the_gate_ends_the_trying_exactly_where_the_candidate_was_said_to_end_it(
    *,
    mode: FailureMode,
    dated_by_the_alert: datetime | None,
    minutes: MinutesSinceTheOnset,
    record_outcome: MagicMock
) -> None:
    # Said before the gate is reached and decided at the gate, and memory orders
    # the list by what was said. An ending the gate had and the candidate did not
    # mention would let memory put an action out of reach again. The action is one
    # the gate admits and nobody has taken yet, which is where the two must agree.
    a_candidate = _a_candidate_of(mode)
    an_incident = _an_incident_with_evidence_for_every_mode(
        a_candidate,
        dated_by_the_alert=dated_by_the_alert,
        minutes=minutes
    )
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            what_was_said := what_each_would_do(
                [a_candidate],
                _the_circumstances_of(an_incident),
                dated_by_the_alert=an_incident.alert.stated_onset is not None,
                minutes_since_the_onset=an_incident.evidence.minutes_since_the_onset
            )[0]
        ) \
        .when(lambda: tier_gate_node(an_incident,
                                     record_outcome=record_outcome,
                                     admit=_a_kind_argus_may_take(),
                                     **_gated_with(publisher=published.append))) \
        .then(all_of(
            _the_trying_ended_there(expected=what_was_said.ends_the_trying),
            _the_evidence_said_what_to_act_on(published)
        ))


class _GatedWith(TypedDict):
    """What the gate is asked with, beside the incident, the policy it answers by
    and where an outcome is written down."""

    has_come_back: ports.HasComeBack
    what_scales: ports.ReadWhatScales
    publisher: Publisher


class _Instead(TypedDict, total=False):
    """Any of `_GatedWith`, named by a case that asks the gate with it instead."""

    has_come_back: ports.HasComeBack
    what_scales: ports.ReadWhatScales
    publisher: Publisher


def _gated_with(**instead: Unpack[_Instead]) -> _GatedWith:
    """What the gate is asked with, as a case about something else needs it: a
    service still in its incident that nothing sizes, and a publisher nobody reads. A
    case names what it asks with instead."""
    built = _GatedWith(has_come_back=_a_service_that(came_back=False),
                       what_scales=_a_service_scaled(replicas_wanted=1, ceiling=None),
                       publisher=create_autospec(Publisher, instance=True))
    built.update(instead)

    return built


def _a_mitigating_incident(proposing: Action | None = None,
                           about: Hypothesis | None = None,
                           already_tried: list[Attempt] | None = None,
                           listing: list[ServiceDependency] | None = None,
                           dated_by_the_alert: datetime | None = None,
                           *, minutes: MinutesSinceTheOnset = MinutesSinceTheOnset.READ,
                           whose_mode_has_no_mitigation: bool = False,
                           whose_flag_record_reads: Sequence[RecordedFlagChange] | None = None,
                           whose_deploys_were: list[ChangeEvent] | None = None,
                           whose_onset_was: datetime | None = None
                           ) -> IncidentState:
    some_incident_id = a_new_id()
    some_alert = Alert(
        service=SOME_SERVICE,
        alert_name="HighErrorRate",
        stated_onset=dated_by_the_alert
    )

    return IncidentState(
        incident_id=some_incident_id,
        alert=some_alert,
        status=IncidentStatus.MITIGATING,
        cursor=CandidateCursor(hypothesis=about or a_determined_hypothesis(some_incident_id)),
        evidence=RoundEvidence(dependencies=listing or [],
                               minutes_since_the_onset=minutes,
                               flag_changes=(list(whose_flag_record_reads)
                                             if whose_flag_record_reads is not None else None),
                               deployments=whose_deploys_were),
        history=WhatWasLearnt(
            attempts=already_tried or [],
            onset=(EstablishedOnset(minute=whose_onset_was,
                                    how_known=HowTheMinuteIsKnown.MEASURED)
                   if whose_onset_was is not None else None)
        ),
        action=(ActionInFlight(proposed_action=proposing) if proposing is not None
                else None),
        ending=NoMitigationForTheMode() if whose_mode_has_no_mitigation else None
    )


def _an_incident_whose_deploys_each_changed(path: str, *, about: Hypothesis) -> IncidentState:
    """An incident two different revisions were deployed into, in the minute it began,
    each of which changed the file at `path`."""
    the_onset = datetime(2026, 9, 22, 9, 15, tzinfo=UTC)
    deploys = [a_deployment().model_copy(update={"reference": revision,
                                                 "occurred_at": the_onset})
               for revision in ("a" * 40, "b" * 40)]
    incident = _a_mitigating_incident(about=about, whose_flag_record_reads=[],
                                      whose_onset_was=the_onset)

    return incident.model_copy(update={
        "evidence": incident.evidence.model_copy(update={"deployments": deploys}),
        "history": incident.history.model_copy(update={
            "deployment_changes": {
                deploy.reference: DeploymentChanges(
                    sides=[Side(files=[FileRead(path=path, status=FileStatus.MODIFIED)])],
                    lists_every_file=True)
                for deploy in deploys
            }
        })
    })


def _a_proposed_action() -> Action:
    """A well-formed action, of whatever kind the gate is told this one is.

    One builder rather than the two this file used to carry. What the gate
    admits or refuses is no longer readable off the action - both tests hand it
    the same action and differ only in what the strategy says about its kind.
    """
    return RevertFeatureFlag(
        flag=DONT_CARE_FLAG,
        enabled=False,
        undo_descriptor=FlagUndo(flag=DONT_CARE_FLAG, was_enabled=True)
    )


def _a_proposed_discard(service: str = DONT_CARE_SERVICE) -> Action:
    """The one kind of action whose own answer says whether it worked.

    Every other action here is judged by watching the service afterwards. This
    one is judged by what the store said when it was asked - which is why it is
    the only kind the confirmability refusal must not reach, and why the gate
    has to read the kind rather than the evidence alone.
    """
    return DiscardCacheEntries(
        service=service, keys=("io-shop:summary:shopper-3",)
    )


def _a_proposed_restart(service: str = DONT_CARE_SERVICE) -> Action:
    """The repeatable mitigation, as a case about any action proposes it.

    A restart can be taken again and again, each one buying a few minutes, and
    nothing about the action itself says it has been taken before.
    """
    return RestartService(service=service)


def _an_attempt_to(action_type: ActionType, subject: str) -> Attempt:
    """A mitigation this incident already took, and which did not help.

    Only failures reach this list: one that worked ended the incident, and
    there would be no later round to be capped.
    """
    dont_care_moment = "2026-08-20T11:05:00Z"

    return Attempt(
        identity=ActionIdentity(action_type=action_type, subject=subject),
        occurred_at=dont_care_moment
    )


def _a_service_that(*, came_back: bool) -> MagicMock:
    has_come_back: MagicMock = create_autospec(ports.HasComeBack)
    has_come_back.return_value = came_back

    return has_come_back


def _it_was_asked_of(has_come_back: MagicMock, *asked: tuple[Alert, EstablishedOnset | None]
                     ) -> Assertion[StateDelta]:
    def assertion(_updates: StateDelta) -> bool:
        was_asked = [call.args for call in has_come_back.call_args_list]

        if was_asked != list(asked):
            raise AssertionError(
                f"Expected whether the service came back to be asked of {list(asked)}, and it "
                f"was asked of {was_asked}."
            )

        return True

    return assertion


def _a_service_scaled(*, replicas_wanted: int, ceiling: int | None) -> MagicMock:
    what_scales: MagicMock = create_autospec(ports.ReadWhatScales)
    what_scales.return_value = ServiceScaling(replicas_wanted=replicas_wanted, ceiling=ceiling)

    return what_scales


def _a_platform_that_does_not_say() -> MagicMock:
    what_scales: MagicMock = create_autospec(ports.ReadWhatScales)
    what_scales.side_effect = RuntimeError(PLATFORM_UNREACHABLE)

    return what_scales


def _what_scales_it_was_asked_of(what_scales: MagicMock, *asked: str) -> Assertion[StateDelta]:
    def assertion(_updates: StateDelta) -> bool:
        was_asked = [call.args[0] for call in what_scales.call_args_list]

        if was_asked != list(asked):
            raise AssertionError(
                f"Expected what scales the service to be asked of {list(asked)}, and it was "
                f"asked of {was_asked}."
            )

        return True

    return assertion


def _the_ceiling_was_said(expected: int | None,
                          published: list[IncidentEvent]) -> Assertion[StateDelta]:
    """That the refusal and the recommendation beside it both carry the ceiling: the one
    says why, and the other what a person has to raise."""
    def assertion(_updates: StateDelta) -> bool:
        said = [(event.kind, event.autoscaler_ceiling) for event in published
                if isinstance(event, ActionRefused | ActionRecommended)]
        both = [("action-refused", expected), ("action-recommended", expected)]

        if said != both:
            raise AssertionError(f"Expected {both} published, and the gate published {said}.")

        return True

    return assertion


def _nothing_was_published(published: list[IncidentEvent]) -> Assertion[StateDelta]:
    def assertion(_updates: StateDelta) -> bool:
        if published:
            raise AssertionError(
                f"Expected nothing published of an action let through, and the gate "
                f"published {[event.kind for event in published]}."
            )

        return True

    return assertion


def _it_was_said_to_have_not_answered(because: str, published: list[IncidentEvent]
                                      ) -> Assertion[StateDelta]:
    def assertion(_updates: StateDelta) -> bool:
        said = [event.because if isinstance(event, RetrievalUnanswered) else event.kind
                for event in published]

        if said != [because]:
            raise AssertionError(
                f"Expected one line saying a read did not answer, because [{because}], and "
                f"the gate published {said}."
            )

        return True

    return assertion


def _a_kind_argus_may_take() -> ports.Admit:
    """The autonomy policy itself. Every kind Argus has is in the declared set,
    so what it still refuses is an action aimed outside the estate - which a
    case says with the register it hands the incident, not with a stand-in."""
    return admit


def _a_kind_argus_may_not_take() -> ports.Admit:
    """An action of a kind nobody has pre-authorised.

    The one shape §13's gate exists for. It cannot be expressed as an action
    any more - every action type Argus has is in the declared set - so it is
    expressed where the truth about it actually lives, which is the policy the
    gate is asked. A stand-in can say no; it cannot say yes, since only the
    policy builds an admission.
    """
    def refusing(dont_care_action: Action, /, **dont_care_where_it_is_aimed: object) -> Refusal:
        return Refusal.NOT_A_GENERIC_MITIGATION

    return refusing


def _the_gate_changed_nothing() -> Assertion[StateDelta]:
    """An admitted action leaves the state exactly as it arrived. Anything at
    all here would be the gate deciding something, and the gate decides only
    whether to refuse."""
    def assertion(updates: StateDelta) -> bool:
        if updates.model_fields_set:
            raise AssertionError(
                f"Expected the gate to change nothing, it set "
                f"{sorted(updates.model_fields_set)}."
            )

        return True

    return assertion


def _no_outcome_was_recorded(record_outcome: MagicMock) -> Assertion[StateDelta]:
    """The candidate is about to be put to the question, so nothing is known
    about it yet - a row marked with an outcome here would be marked before the
    experiment that produces one."""
    def assertion(dont_care_result: StateDelta) -> bool:
        if record_outcome.call_count != 0:
            raise AssertionError(
                f"Expected no outcome to be recorded, got "
                f"{record_outcome.call_args_list}."
            )

        return True

    return assertion


def _the_action_was_cleared() -> Assertion[StateDelta]:
    def assertion(updates: StateDelta) -> bool:
        if updates.proposed_action is not None:
            raise AssertionError(
                f"Expected the refused action to be cleared, the gate returned "
                f"{updates.proposed_action!r}."
            )

        return True

    return assertion


def _it_was_kept_as_the_recommendation(action: Action) -> Assertion[StateDelta]:
    """That the action nobody took survives as the thing somebody should do.

    The other half of clearing it. `proposed_action` is cleared because nothing
    is going to perform it, and an incident that stopped there would report a
    cause and no next step - which is worse than escalating, since escalation at
    least announces that a person is needed.
    """
    def assertion(updates: StateDelta) -> bool:
        if updates.ending != Recommended(action=action):
            raise AssertionError(
                f"Expected the refused action {action!r} to be kept as the "
                f"recommendation, the gate returned the ending "
                f"{updates.ending!r}."
            )

        return True

    return assertion


def _nothing_was_recommended() -> Assertion[StateDelta]:
    def assertion(updates: StateDelta) -> bool:
        if isinstance(updates.ending, Recommended):
            raise AssertionError(
                f"Expected no recommendation from a refusal that is a judgement "
                f"on the action itself, the gate returned "
                f"{updates.ending.action!r}."
            )

        return True

    return assertion


def _the_recommendation_was_published(flag: str,
                                      published: list[IncidentEvent]
                                      ) -> Assertion[StateDelta]:
    """The gate's account of what it worked out and did not do.

    Published beside the refusal rather than folded into it, because the two
    are different findings and only one of them has a reader who can act. Five
    of the six refusals have nothing to recommend at all - they reject the
    action itself - so an account that carried the action on every refusal
    would be telling somebody to go and cross the boundary Argus just held.
    """
    def assertion(dont_care_updates: StateDelta) -> bool:
        recommendations = [
            event for event in published if isinstance(event, ActionRecommended)
        ]

        if not recommendations:
            raise AssertionError(
                f"Expected the recommendation to be published, got "
                f"{[event.kind for event in published]}."
            )

        if recommendations[0].subject != flag:
            raise AssertionError(
                f"Expected the recommendation to name [{flag}], got "
                f"[{recommendations[0].subject}]."
            )

        return True

    return assertion


def _what_was_published_was_for_candidate(number: int,
                                          published: list[IncidentEvent]
                                          ) -> Assertion[StateDelta]:
    def assertion(dont_care_updates: StateDelta) -> bool:
        said = [(event.kind, event.candidate_number) for event in published
                if isinstance(event, ActionRefused | ActionRecommended)]
        expected = [("action-refused", number), ("action-recommended", number)]
        if said != expected:
            raise AssertionError(
                f"Expected the refusal and the recommendation for candidate {number}, "
                f"and the gate published {said}."
            )

        return True

    return assertion


def _nothing_was_published_recommending_anything(
    published: list[IncidentEvent]
) -> Assertion[StateDelta]:
    def assertion(dont_care_updates: StateDelta) -> bool:
        recommendations = [
            event for event in published if isinstance(event, ActionRecommended)
        ]

        if recommendations:
            raise AssertionError(
                f"Expected nothing recommended after a refusal about the action "
                f"itself, got {[event.subject for event in recommendations]}."
            )

        return True

    return assertion


def _the_refusal_was_published(expected: Refusal,
                               published: list[IncidentEvent]) -> Assertion[StateDelta]:
    """The gate's own account of what it would not allow.

    Published by this node rather than returned for somebody else to write
    down, the way the proposal publishes the history it rested on: the gate is
    the only place that knows a refusal happened, and a refusal that travelled
    as free text would reach the page as a sentence nobody can count.
    """
    def assertion(dont_care_updates: StateDelta) -> bool:
        refusals = [event for event in published if isinstance(event, ActionRefused)]

        if not refusals:
            raise AssertionError(
                f"Expected the refusal to be published, got "
                f"{[event.kind for event in published]}."
            )

        if refusals[0].refusal is not expected:
            raise AssertionError(
                f"Expected [{expected}] published, got [{refusals[0].refusal}]."
            )

        return True

    return assertion


def _nothing_was_narrated() -> Assertion[StateDelta]:
    """The gate says nothing through the walk's narration.

    Narration is how a node that *moved* the incident accounts for the move,
    and four of the six refusals move it nowhere. Returning a sentence for one
    of those is what used to route the refusal into a second, untyped account
    of the same event. The other two do move it, and each has an assertion of its own.
    """
    def assertion(updates: StateDelta) -> bool:
        if updates.narration is not None:
            raise AssertionError(
                f"Expected the gate to narrate nothing, it said "
                f"[{updates.narration.action}]."
            )

        return True

    return assertion


def _the_recommendation_was_narrated(refusal: Refusal) -> Assertion[StateDelta]:
    """The gate accounts for a refusal that ends the mitigation phase.

    Four of the others end an attempt and leave the status where it was. This one
    leaves a recommendation, the status derives from that, and the walk refuses
    a move with no account of itself - so silence here is not a quieter gate,
    it is a walk that stops with a `ValueError` at the node.

    Without the refusal's reason, which the refusal's own line already gives:
    said again on the move, the account reads the same sentence twice in a row.
    """
    def assertion(updates: StateDelta) -> bool:
        if updates.narration is None:
            raise AssertionError(
                "Expected the gate to account for the recommendation, it "
                "narrated nothing."
            )

        _the_move_does_not_repeat(refusal, updates.narration.said())

        return True

    return assertion


def _it_was_recorded_that_the_mode_has_no_mitigation() -> Assertion[StateDelta]:
    def assertion(updates: StateDelta) -> bool:
        if not isinstance(updates.ending, NoMitigationForTheMode):
            raise AssertionError(
                f"Expected the gate to record that nothing answers the mode, it "
                f"returned the ending [{updates.ending!r}] - so the walk "
                f"would go on to the next candidate and act on a reading the "
                f"diagnosis ranked below this one."
            )

        return True

    return assertion


def _the_end_of_mitigation_was_narrated(refusal: Refusal) -> Assertion[StateDelta]:
    """The gate accounts for ending the mitigation phase.

    The same reason the recommendation is narrated: the incident's status moves
    from this node, and the walk refuses a move with no account of itself. And
    without the refusal's reason, for the same reason too.
    """
    def assertion(updates: StateDelta) -> bool:
        if updates.narration is None:
            raise AssertionError(
                "Expected the gate to account for ending the mitigation phase, "
                "it narrated nothing."
            )

        _the_move_does_not_repeat(refusal, updates.narration.said())

        return True

    return assertion


def _the_move_does_not_repeat(refusal: Refusal, said: str) -> None:
    reason = why_it_was_refused(refusal)

    if reason in said:
        raise AssertionError(
            f"Expected the move to leave the refusal's reason to the refusal's own "
            f"line, it said [{said}] - so the account says [{reason}] twice in a row."
        )


def _the_candidate_was_recorded_as_untried(candidate: Hypothesis,
                                           reason: str,
                                           record_outcome: MagicMock
                                           ) -> Assertion[StateDelta]:
    def assertion(dont_care_result: StateDelta) -> bool:
        if record_outcome.call_count != 1:
            raise AssertionError(
                f"Expected exactly one outcome to be recorded, got "
                f"{record_outcome.call_count}."
            )

        recorded_about = record_outcome.call_args.args[0]
        if recorded_about != candidate.id:
            raise AssertionError(
                f"Expected the outcome to be about [{candidate.id}], it was "
                f"about [{recorded_about}]."
            )

        recorded = record_outcome.call_args.kwargs
        if recorded["tested"] is not False:
            raise AssertionError(
                "Expected the candidate to be recorded as never having been tried."
            )

        if reason not in recorded["result"]:
            raise AssertionError(
                f"Expected the reason to say [{reason}], it said "
                f"[{recorded['result']}]."
            )

        return True

    return assertion


def _a_cause_with_no_mitigation(mode: FailureMode) -> Hypothesis:
    """A hypothesis naming a mode Argus takes no mitigation for.

    Built from the determined one rather than from scratch, because everything
    else about it is beside the point: what the gate reads is the mode, and a
    second full builder would be a second place for a candidate's shape to
    drift.
    """
    return a_determined_hypothesis(a_new_id(), failure_mode=mode)


def _a_dependency_of_ours(name: str) -> ServiceDependency:
    """One entry the register marks as the organisation's own.

    Only the name and the ownership decide anything here; the rest is what an
    entry happens to carry.
    """
    return ServiceDependency(
        name=name,
        purpose="dont care",
        host=f"{name}.io-internal.svc",
        owner="dont-care-team",
        ownership=Ownership.INTERNAL
    )


def _a_candidate_of(mode: FailureMode) -> Hypothesis:
    """A candidate naming everything any strategy reads off one: a flag the
    provider recorded, and the service at fault."""
    return a_determined_hypothesis(a_new_id(), failure_mode=mode).model_copy(
        update={"subject": DONT_CARE_FLAG, "faulting_service": DONT_CARE_SERVICE}
    )


def _an_incident_with_evidence_for_every_mode(candidate: Hypothesis,
                                              *,
                                              dated_by_the_alert: datetime | None,
                                              minutes: MinutesSinceTheOnset) -> IncidentState:
    """An incident holding what each strategy looks for, whichever one answers:
    a flag that moved, a deploy, a placement, the entries a check named, and a
    register vouching for the service at fault. The action in hand is the one
    Mitigation proposes for the candidate, or none where no strategy answers."""
    dont_care_entries = ("io-shop:summary:shopper-3",)
    incident = _a_mitigating_incident(
        about=candidate,
        listing=[_a_dependency_of_ours(DONT_CARE_SERVICE)],
        dated_by_the_alert=dated_by_the_alert,
        minutes=minutes,
        whose_flag_record_reads=[FlagChange(flag=DONT_CARE_FLAG, enabled=True,
                                            occurred_at=parse_iso("2026-09-22T09:15:00Z"))]
    )
    incident = incident.model_copy(update={
        "alert": incident.alert.model_copy(update={
            "stale_entry_keys": dont_care_entries,
            "stale_entries_found": len(dont_care_entries)
        }),
        "evidence": incident.evidence.model_copy(update={
            "deployments": [a_deployment()],
            "placement": a_placement()
        })
    })
    action = propose_action(candidate, _the_circumstances_of(incident))

    return incident.model_copy(update={
        "action": (None if isinstance(action, Refusal)
                   else ActionInFlight(proposed_action=action))
    })


def _the_circumstances_of(incident: IncidentState) -> Circumstances:
    """What the incident's candidates are answered from, as the walk builds it."""
    return the_circumstances(incident.alert, incident.evidence.flag_changes,
                             incident.evidence.deployments, incident.evidence.placement,
                             deployment_changes=incident.history.deployment_changes,
                             onset=incident.history.onset,
                             minutes_since_the_onset=incident.evidence.minutes_since_the_onset,
                             dependencies=incident.evidence.dependencies)


def _the_trying_ended_there(*, expected: bool) -> Assertion[StateDelta]:
    def assertion(delta: StateDelta) -> bool:
        ended = delta.ending is not None

        if ended != expected:
            raise AssertionError(
                f"The candidate was said {'to end' if expected else 'not to end'} the "
                f"trying, and the gate {'ended it' if ended else 'went on past it'}."
            )

        return True

    return assertion


def _the_evidence_said_what_to_act_on(published: list[IncidentEvent]) -> Assertion[StateDelta]:
    """That no refusal was for want of evidence.

    A mode with a strategy that found nothing here would agree with the gate
    about an action neither of them saw. What it reads belongs in the incident
    these cases are asked about."""
    def assertion(dont_care_delta: StateDelta) -> bool:
        for_want_of_evidence = [
            event.refusal for event in published
            if isinstance(event, ActionRefused)
            and event.refusal in (Refusal.NO_MITIGATION_PROPOSED,
                                  Refusal.NAMED_CHANGE_NOT_RECORDED,
                                  *A_RECORD_NOBODY_READ)
        ]

        if for_want_of_evidence:
            raise AssertionError(
                f"Expected every mode a mitigation answers to have an action here, and "
                f"the gate refused for want of one: {for_want_of_evidence}."
            )

        return True

    return assertion


def _a_cause_nobody_named() -> Hypothesis:
    """A candidate that reached the gate having determined no mode at all.

    Rare but reachable: the walk escalates an undetermined investigation before
    this node, and a candidate whose mode this version cannot spell arrives
    here looking exactly like one.
    """
    return an_undetermined_hypothesis(a_new_id())


def _the_refusal_named_whose_service_it_is(expected: ServiceDependency | None,
                                           published: list[IncidentEvent]
                                           ) -> Assertion[StateDelta]:
    def assertion(dont_care_updates: StateDelta) -> bool:
        refusals = [event for event in published if isinstance(event, ActionRefused)]
        named = refusals[0].dependency if refusals else None

        if not refusals or named != expected:
            raise AssertionError(
                f"Expected the refusal to name [{expected}] as the service that failed, it "
                f"named [{named}]{'' if refusals else ' - nothing was refused'}."
            )

        return True

    return assertion


def _it_was_recorded_whose_fault_it_was(candidate: Hypothesis) -> Assertion[StateDelta]:
    def assertion(updates: StateDelta) -> bool:
        if updates.ending != NoMitigationForTheMode(somebody_elses_fault_for=candidate.id):
            raise AssertionError(
                f"Expected the gate to record [{candidate.id}] as the candidate whose fault "
                f"is another company's, it recorded the ending [{updates.ending!r}] - "
                f"so Code-Fix would be asked to write a change around their outage."
            )

        return True

    return assertion


def _a_dependency_of_theirs(name: str) -> ServiceDependency:
    """One entry the register marks as another company's."""
    return ServiceDependency(
        name=name,
        purpose="dont care",
        host=f"api.{name}.example",
        owner="Kuki Payments Ltd",
        ownership=Ownership.THIRD_PARTY
    )
