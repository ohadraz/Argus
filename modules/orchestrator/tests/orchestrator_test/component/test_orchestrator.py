"""The whole walk, through the graph the Orchestrator actually assembles.

Every node is the real one, so what is under test is the module: that a node's
work implies a status, that the status is derived and written once, that the
router reading it reaches a node that exists, and that an incident arrives at
an ending §10 has a name for. Only what lies outside the Orchestrator is
doubled - the agents it delegates to and the repositories it writes through,
both of which it already names as ports.

That leaves no database, no model and no flag provider, so this says the same
thing about the same graph that `e2e` does and says it in a second. What it
cannot say is whether the agents behind those ports are any good; that is
theirs to answer, one module down.
"""

from __future__ import annotations

from collections.abc import Callable, Generator, Sequence
from contextlib import contextmanager, nullcontext, suppress
from dataclasses import fields, replace
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from unittest.mock import MagicMock, create_autospec

import pytest
from argus_testkit import Assertion, Kept, Scenario, all_of, an_error_was_raised, attempting
from conversation_contract import Leads, Standing, ThreadMessage, Weighing
from core import RunLost, parse_iso
from core.models import Alert, IncidentStatus
from core.still_wanted import StillWanted
from core.stored import NewerShape
from evidence_contract import FlagChange, FlagHistory, ServiceScaling
from fix_contract import (
    ClaimedFix,
    ClaimFix,
    FixClaimed,
    ProposedFix,
    RevisionThatRan,
)
from incident_events import IncidentEvent, Publisher, StepRunAgain
from incident_memory import RememberedIncident
from incident_record import EndedByAPerson, WaitForPeople, the_current_step
from investigation_agent import Findings
from investigation_contract import (
    ChannelReading,
    EstablishedOnset,
    Evidence,
    FailureMode,
    Hypothesis,
    MinutesSinceTheOnset,
    Reading,
)
from langgraph.checkpoint.memory import MemorySaver
from mitigation import (
    Action,
    Arrival,
    AttemptLedger,
    Attempts,
    ChangeMade,
    IncidentWaitedOn,
    Outcome,
    PutBackOwed,
    Resuming,
    TakeAction,
    Verdict,
)
from mitigation.autonomy import Admitted, admit
from mitigation_contract import (
    REVERT_FEATURE_FLAG,
    ActionProgress,
    AlreadyClaimed,
    Attempt,
    ChangeFound,
    Claimed,
    ClaimedAction,
    FlagUndo,
    NotMade,
    Planned,
    RevertFeatureFlag,
    RollBackDeployment,
    TakenAction,
    UndoDescriptor,
    WhatArgusDid,
)
from orchestrator.walk import ports
from orchestrator.walk.collaborators import (
    ClosingPorts,
    Collaborators,
    FixPorts,
    InvestigationPorts,
    MitigationPorts,
    WalkPorts,
)
from orchestrator.walk.graph import (
    CODEFIX_NODE,
    INVESTIGATOR_NODE,
    MITIGATION_NODE,
    MITIGATION_PROPOSAL_NODE,
    NEXT_CANDIDATE_NODE,
    POSTMORTEM_NODE,
    REMEMBERING_NODE,
    SYNOPSIS_NODE,
    TIER_GATE_NODE,
    build_graph,
    recursion_limit,
)
from orchestrator.walk.state import IncidentState, Recommended, WhatWasLearnt
from postgres import StoreUnavailable
from postmortem_contract import ExecutiveSynopsisDocument, PostmortemDocument

from orchestrator_test.framework.builders import (
    a_corruption_blamed_on,
    a_deployment,
    a_lead,
    a_leak_blamed_on,
    a_person_ended_the_incident,
    an_incident_state,
    an_undetermined_hypothesis,
    nobody_ended_the_incident,
    reverting,
)

# How long a put-back is waited for, where every one is in force at once.
DONT_CARE_HOW_LONG = timedelta(minutes=3)

type Walked = tuple[IncidentState, list[str]]

SOME_FLAG = "monthly-spend-feature"
SOME_OTHER_FLAG = "legacy-checkout-fallback"
DONT_CARE_ALERT = Alert(service="kuki-service", alert_name="HighErrorRate")
DONT_CARE_INCIDENT_ID = "dont-care"
DONT_CARE_ACTION_ID = "6f1c1d2e-0000-4000-8000-0000000000a0"
DONT_CARE_WORDS = "the kuki flag was flipped at noon"

# How many rounds the walks here are allowed - stated rather than read from the
# environment, since the case on an incident's last round counts to it.
SOME_ROUND_BUDGET = 3
# More candidates than any case here offers in a round, so no walk is cut short.
SOME_CANDIDATE_BUDGET = 4
A_GENEROUS_BUDGET = recursion_limit(max_rounds=SOME_ROUND_BUDGET,
                                    max_candidates=SOME_CANDIDATE_BUDGET)
# The span a resumed walk's metrics are read over, which no case here resumes
# a walk to reach.
DONT_CARE_METRICS_WINDOW_IN_MINUTES = 360

# What a walk is noted doing, by the doubles that note it: waiting for people,
# and writing the postmortem.
WAITED = "waited"
WRITTEN = "written"


@pytest.fixture
def collaborators(transition_incident: MagicMock) -> Collaborators:
    """Every port answered by the least eventful thing that can answer it.

    A test then names only the ports its own case turns on, and what it does
    not name cannot be what made it pass.
    """
    return Collaborators(
        investigation=InvestigationPorts(
            investigate=_an_investigation_offering(a_candidate_blaming(SOME_FLAG)),
            recall_similar=lambda dont_care_description, dont_care_service: [],
            record_hypothesis=lambda dont_care_hypothesis: None,
            fetch_flag_changes=_a_provider_reporting(_an_enabling_of(SOME_FLAG)),
            fetch_deployments=lambda **dont_care_question: [],
            fetch_dependencies=lambda dont_care_service: [],
            record_weighing=lambda dont_care_lead, /: None
        ),
        mitigation=MitigationPorts(
            admit=admit,
            has_come_back=lambda dont_care_alert, dont_care_onset, /: False,
            what_scales=lambda dont_care_service, /: ServiceScaling(replicas_wanted=1,
                                                                    ceiling=None),
            record_outcome=lambda *dont_care_args, **dont_care_keywords: None,
            attempts=Attempts(
                ledger=_a_ledger_claiming(DONT_CARE_ACTION_ID),
                take=_an_action_that(Verdict.CONFIRMED),
                plan=lambda dont_care_action, /, **dont_care_keywords: None,
                estate=_a_resumption_nothing_reaches(),
                acting_for=lambda dont_care_action_id: nullcontext(),
                publisher=create_autospec(Publisher, instance=True),
                put_back_arrivals=lambda _, /: (
                    lambda: Arrival.ARRIVED
                ),
                put_back_waited_for=DONT_CARE_HOW_LONG
            )
        ),
        fix=FixPorts(
            propose_fix=lambda dont_care_hypothesis, dont_care_incident_id, **dont_care_keywords: (
                ProposedFix(pull_request=None, explanation=None)),
            what_argus_did=lambda dont_care_incident_id, /: [],
            claimed_fix=lambda dont_care_incident_id, /: None,
            claim_fix=lambda dont_care_incident_id, fix, /, **dont_care_keywords: fix
        ),
        closing=ClosingPorts(
            actions_taken=lambda dont_care_incident: [],
            remember_incident=lambda dont_care_record: None,
            write_postmortem=lambda dont_care_incident: _a_document(),
            record_postmortem=lambda dont_care_incident, dont_care_document: None,
            write_synopsis=lambda dont_care_incident: _a_synopsis(),
            record_synopsis=lambda dont_care_incident, dont_care_synopsis: None
        ),
        walk=WalkPorts(
            transition_incident=transition_incident,
            discard_the_interrupted_step=(
                lambda dont_care_incident_id, dont_care_step, dont_care_saying, /: False),
            ended_by_a_person=nobody_ended_the_incident(),
            still_held=lambda: True,
            last_try=lambda: False,
            wait_for_people=lambda dont_care_incident_id, /: False,
            publisher=create_autospec(Publisher, instance=True),
            leads_of=lambda dont_care_incident_id, /: [],
            max_rounds=SOME_ROUND_BUDGET
        )
    )


@pytest.mark.component
def test_an_action_that_helps_ends_the_incident_in_a_postmortem(
    collaborators: Collaborators
) -> None:
    # The happy path, whole: one investigation, one candidate, one action, and
    # the service recovers - and then Code-Fix, because a mitigation that
    # worked leaves a fault in the code with a flag holding it off. Every node
    # between the alert and the document is reached exactly once.
    Scenario() \
        .given(a_walk_where_everything_works := collaborators) \
        .when(lambda: _the_walk_of(_an_incident_just_alerted(), a_walk_where_everything_works)) \
        .then(all_of(
            _the_walk_went(INVESTIGATOR_NODE,
                           MITIGATION_PROPOSAL_NODE,
                           TIER_GATE_NODE,
                           MITIGATION_NODE,
                           CODEFIX_NODE,
                           REMEMBERING_NODE,
                           POSTMORTEM_NODE,
                           SYNOPSIS_NODE),
            _the_incident_ended(IncidentStatus.MITIGATED)))


@pytest.mark.component
def test_the_change_the_agent_tells_of_is_put_on_the_claim_the_walk_holds(
    collaborators: Collaborators
) -> None:
    # The wiring, whole: the graph hands its mitigation node the collaborator
    # the deployment supplied, so the change reaches the row before the wait
    # rather than a stand-in nobody reads.
    ledger = _a_ledger_claiming(DONT_CARE_ACTION_ID)

    Scenario() \
        .given(
            a_walk_recording_its_claims := _with(
                collaborators, attempts=_attempts_with(collaborators, ledger=ledger)
            )
        ) \
        .when(lambda: _the_walk_of(_an_incident_just_alerted(), a_walk_recording_its_claims)) \
        .then(
            _one_claim_was_moved_on_to_performed_carrying_a_way_back_for(ledger, SOME_FLAG)
        )


@pytest.mark.component
def test_the_action_is_taken_acting_for_the_row_its_claim_wrote(
    collaborators: Collaborators
) -> None:
    # The wiring, whole: the graph hands its mitigation node the deployment's
    # way of acting for an action, and the claim's row is what it acts for - so
    # what the write tier marks is the row a reader of the incident finds.
    some_action_id = "6f1c1d2e-0000-4000-8000-0000000000a1"
    acted_for: list[str] = []

    @contextmanager
    def acting_for(action_id: str) -> Generator[None]:
        acted_for.append(action_id)
        yield

    Scenario() \
        .given(
            a_walk_acting_for_its_claims := _with(
                collaborators,
                attempts=_attempts_with(collaborators,
                                        ledger=_a_ledger_claiming(some_action_id),
                                        acting_for=acting_for)
            )
        ) \
        .when(lambda: _the_walk_of(_an_incident_just_alerted(), a_walk_acting_for_its_claims)) \
        .then(
            _it_acted_for(acted_for, [some_action_id])
        )


@pytest.mark.component
def test_an_investigation_that_names_no_cause_reaches_a_human(
    collaborators: Collaborators
) -> None:
    # Nothing to try is not a reason to act. The walk is over before it starts,
    # and it still ends in a postmortem: an incident nobody could explain is
    # one somebody has to read about.
    Scenario() \
        .given(
            an_investigation_finding_nothing := _with(
                collaborators,
                investigate=_an_investigation_offering(
                    an_undetermined_hypothesis(DONT_CARE_INCIDENT_ID)
                )
            )
        ) \
        .when(lambda: _the_walk_of(_an_incident_just_alerted(),
                                   an_investigation_finding_nothing)) \
        .then(all_of(
            _the_walk_went(INVESTIGATOR_NODE, REMEMBERING_NODE, POSTMORTEM_NODE,
                           SYNOPSIS_NODE),
            _the_incident_ended(IncidentStatus.ESCALATED)))


@pytest.mark.component
def test_a_refuted_action_is_followed_by_the_next_explanation(
    collaborators: Collaborators
) -> None:
    # The loop, and the reason the walk exists. Being wrong about a correlated
    # change is the ordinary case in an incident, so a refuted action sends the
    # incident back for the next candidate rather than to a human - and the
    # second attempt is a whole attempt, gate included.
    Scenario() \
        .given(
            a_first_answer_that_does_not_hold := _with(
                collaborators,
                investigate=_an_investigation_offering(
                    a_candidate_blaming(SOME_FLAG), a_candidate_blaming(SOME_OTHER_FLAG)
                ),
                fetch_flag_changes=_a_provider_reporting(_an_enabling_of(SOME_FLAG),
                                                         _an_enabling_of(SOME_OTHER_FLAG)),
                attempts=_attempts_with(collaborators,
                                        take=_actions_that(Verdict.REFUTED, Verdict.CONFIRMED))
            )
        ) \
        .when(lambda: _the_walk_of(_an_incident_just_alerted(),
                                   a_first_answer_that_does_not_hold)) \
        .then(all_of(
            _the_walk_went(INVESTIGATOR_NODE,
                           MITIGATION_PROPOSAL_NODE,
                           TIER_GATE_NODE,
                           MITIGATION_NODE,
                           NEXT_CANDIDATE_NODE,
                           MITIGATION_PROPOSAL_NODE,
                           TIER_GATE_NODE,
                           MITIGATION_NODE,
                           CODEFIX_NODE,
                           REMEMBERING_NODE,
                           POSTMORTEM_NODE,
                           SYNOPSIS_NODE),
            _the_incident_ended(IncidentStatus.MITIGATED)))


@pytest.mark.component
def test_a_walk_with_no_action_left_to_try_ends_at_code_fix_and_a_human(
    collaborators: Collaborators
) -> None:
    # The provider reports nothing that matches the explanation, so no action
    # is proposed and the gate refuses what it was not given. With the last
    # round spent, what remains is a permanent fix - and when Code-Fix has none
    # either, a person.
    Scenario() \
        .given(
            a_provider_reporting_nothing_relevant := _with(
                collaborators, fetch_flag_changes=_a_provider_reporting()
            )
        ) \
        .when(lambda: _the_walk_of(_an_incident_on_its_last_round(),
                                   a_provider_reporting_nothing_relevant)) \
        .then(all_of(
            _the_walk_went(INVESTIGATOR_NODE,
                           MITIGATION_PROPOSAL_NODE,
                           TIER_GATE_NODE,
                           NEXT_CANDIDATE_NODE,
                           CODEFIX_NODE,
                           REMEMBERING_NODE,
                           POSTMORTEM_NODE,
                           SYNOPSIS_NODE),
            _the_incident_ended(IncidentStatus.ESCALATED)))


@pytest.mark.component
def test_a_last_candidate_on_a_platform_that_does_not_answer_is_escalated_and_written_up(
    collaborators: Collaborators
) -> None:
    # The platform the only explanation acts through did not answer, so nothing
    # is left that Argus can act on and the walk escalates. A person still needs
    # the write-up, and the next incident what this one tried - so the walk
    # goes on to be remembered and written up, as every other escalation does.
    Scenario() \
        .given(
            a_platform_that_does_not_answer := _with(
                collaborators,
                attempts=_attempts_with(collaborators,
                                        take=_an_action_that(Verdict.PLATFORM_UNREACHABLE))
            )
        ) \
        .when(lambda: _the_walk_of(_an_incident_just_alerted(),
                                   a_platform_that_does_not_answer)) \
        .then(all_of(
            _the_walk_went(INVESTIGATOR_NODE,
                           MITIGATION_PROPOSAL_NODE,
                           TIER_GATE_NODE,
                           MITIGATION_NODE,
                           NEXT_CANDIDATE_NODE,
                           REMEMBERING_NODE,
                           POSTMORTEM_NODE,
                           SYNOPSIS_NODE),
            _the_incident_ended(IncidentStatus.ESCALATED)))


@pytest.mark.component
def test_a_flag_s_candidate_with_the_flags_unread_is_escalated_and_written_up(
    collaborators: Collaborators
) -> None:
    # The only explanation names a flag, and nobody could read which way it moved. What is
    # left is a person's, not Code-Fix's: the change is to undo, and only the record of it
    # is out of reach.
    Scenario() \
        .given(
            a_provider_that_does_not_answer := _with(
                collaborators, fetch_flag_changes=_a_provider_that_does_not_answer()
            )
        ) \
        .when(lambda: _the_walk_of(_an_incident_just_alerted(),
                                   a_provider_that_does_not_answer)) \
        .then(all_of(
            _the_walk_went(INVESTIGATOR_NODE,
                           MITIGATION_PROPOSAL_NODE,
                           TIER_GATE_NODE,
                           NEXT_CANDIDATE_NODE,
                           REMEMBERING_NODE,
                           POSTMORTEM_NODE,
                           SYNOPSIS_NODE),
            _the_incident_ended(IncidentStatus.ESCALATED)))


@pytest.mark.component
def test_a_leak_is_restarted_though_the_flags_were_not_read(
    collaborators: Collaborators
) -> None:
    # Behind a flag's candidate, which is refused: the walk goes on past it, and the
    # restart needs nothing the provider would have said.
    Scenario() \
        .given(
            a_provider_that_does_not_answer := _with(
                collaborators,
                investigate=_an_investigation_offering(
                    a_candidate_blaming(SOME_FLAG),
                    a_leak_blamed_on(DONT_CARE_INCIDENT_ID, "kuki heap")),
                fetch_flag_changes=_a_provider_that_does_not_answer()
            )
        ) \
        .when(lambda: _the_walk_of(_an_incident_just_alerted(),
                                   a_provider_that_does_not_answer)) \
        .then(all_of(
            _the_walk_went(INVESTIGATOR_NODE,
                           MITIGATION_PROPOSAL_NODE,
                           TIER_GATE_NODE,
                           NEXT_CANDIDATE_NODE,
                           MITIGATION_PROPOSAL_NODE,
                           TIER_GATE_NODE,
                           MITIGATION_NODE,
                           CODEFIX_NODE,
                           REMEMBERING_NODE,
                           POSTMORTEM_NODE,
                           SYNOPSIS_NODE),
            _the_incident_ended(IncidentStatus.MITIGATED)))


@pytest.mark.component
def test_a_round_naming_only_what_was_refuted_ends_at_code_fix_and_a_human(
    collaborators: Collaborators
) -> None:
    # The second round is told the flag was reverted and did not help, and names
    # it again anyway. Changing it again would run an experiment already run, so
    # the walk passes over it - and a round with nothing new on it has spent the
    # list rather than found nothing. What remains is a permanent fix, as for any
    # spent list, and when Code-Fix has none either, a person.
    Scenario() \
        .given(
            a_walk_given_the_same_answer_twice := _with(
                collaborators,
                attempts=_attempts_with(collaborators, take=_an_action_that(Verdict.REFUTED))
            )
        ) \
        .when(lambda: _the_walk_of(_an_incident_just_alerted(),
                                   a_walk_given_the_same_answer_twice)) \
        .then(all_of(
            _the_walk_went(INVESTIGATOR_NODE,
                           MITIGATION_PROPOSAL_NODE,
                           TIER_GATE_NODE,
                           MITIGATION_NODE,
                           NEXT_CANDIDATE_NODE,
                           INVESTIGATOR_NODE,
                           CODEFIX_NODE,
                           REMEMBERING_NODE,
                           POSTMORTEM_NODE,
                           SYNOPSIS_NODE),
            _the_incident_ended(IncidentStatus.ESCALATED)))


@pytest.mark.component
def test_a_refuted_flag_named_again_with_the_flags_unread_ends_at_code_fix(
    collaborators: Collaborators
) -> None:
    # The first round reverts the flag, which does not help. The second names it again
    # and the provider no longer answers, so nothing says the two are one change. The
    # walk still goes to Code-Fix: a person asked to undo the flag would find it undone.
    Scenario() \
        .given(
            a_provider_that_stops_answering := _with(
                collaborators,
                attempts=_attempts_with(collaborators, take=_an_action_that(Verdict.REFUTED)),
                fetch_flag_changes=_a_provider_that_answers_once(_an_enabling_of(SOME_FLAG))
            )
        ) \
        .when(lambda: _the_walk_of(_an_incident_just_alerted(),
                                   a_provider_that_stops_answering)) \
        .then(all_of(
            _the_walk_went(INVESTIGATOR_NODE,
                           MITIGATION_PROPOSAL_NODE,
                           TIER_GATE_NODE,
                           MITIGATION_NODE,
                           NEXT_CANDIDATE_NODE,
                           INVESTIGATOR_NODE,
                           MITIGATION_PROPOSAL_NODE,
                           TIER_GATE_NODE,
                           NEXT_CANDIDATE_NODE,
                           CODEFIX_NODE,
                           REMEMBERING_NODE,
                           POSTMORTEM_NODE,
                           SYNOPSIS_NODE),
            _the_incident_ended(IncidentStatus.ESCALATED)))


@pytest.mark.component
def test_an_incident_nobody_wants_any_more_leaves_the_graph_at_once(
    collaborators: Collaborators,
    transition_incident: MagicMock
) -> None:
    # Asked before the node rather than after: a node that has already toggled
    # a flag cannot be stopped by anything done with its return value. Nothing
    # runs, nothing is written, and the walk leaves the graph from where it
    # stood - the row already says withdrawn, and whoever withdrew it recorded
    # that.
    Scenario() \
        .given(
            an_incident_withdrawn := _with(
                collaborators,
                ended_by_a_person=a_person_ended_the_incident(IncidentStatus.WITHDRAWN)
            )
        ) \
        .when(lambda: _the_walk_of(_an_incident_just_alerted(), an_incident_withdrawn)) \
        .then(all_of(_the_walk_went(INVESTIGATOR_NODE),
                     _the_incident_ended(IncidentStatus.WITHDRAWN),
                     _nothing_was_written(transition_incident)))


@pytest.mark.component
def test_the_investigation_is_handed_the_walks_own_question(
    collaborators: Collaborators
) -> None:
    # The investigator stops between turns only if the question it holds is the
    # walk's. Any other would leave it reading for minutes after a person said
    # stop.
    asked: list[str] = []
    reached: list[bool] = []

    Scenario() \
        .given(
            a_traced_walk := _with(
                collaborators,
                investigate=_an_investigation_whose_question_is_traced(asked, reached),
                ended_by_a_person=_a_question_counting_its_asks(asked)
            )
        ) \
        .when(lambda: _the_walk_of(_an_incident_just_alerted(), a_traced_walk)) \
        .then(_the_question_reached_the_walk(reached))


@pytest.mark.component
def test_an_investigation_whose_run_was_taken_back_stops_at_its_next_turn(
    collaborators: Collaborators
) -> None:
    # Between two turns of a model, a walk paused past its lease wakes and asks
    # whether to go on. The answer is not the incident's: the run is another
    # claim's now, and the walk is stopped there rather than after every turn
    # left in its budget has been paid for.
    Scenario() \
        .given(
            a_walk_whose_run_was_taken_back := _with(
                collaborators,
                investigate=_an_investigation_asking_between_its_turns(),
                still_held=lambda: False
            )
        ) \
        .when(attempting(
            lambda: _the_walk_of(_an_incident_just_alerted(), a_walk_whose_run_was_taken_back),
            even=RunLost
        )) \
        .then(
            an_error_was_raised(RunLost)
        )


@pytest.mark.component
def test_code_fix_is_handed_the_walks_own_question(
    collaborators: Collaborators
) -> None:
    # The same wiring at the other loop that reads for minutes, and the one that
    # ends in a write: a branch and a pull request nobody wants any more.
    asked: list[str] = []
    reached: list[bool] = []

    Scenario() \
        .given(
            a_traced_walk := _with(
                collaborators,
                propose_fix=_a_fix_channel_whose_question_is_traced(asked, reached),
                ended_by_a_person=_a_question_counting_its_asks(asked)
            )
        ) \
        .when(lambda: _the_walk_of(_an_incident_just_alerted(), a_traced_walk)) \
        .then(_the_question_reached_the_walk(reached))


@pytest.mark.component
def test_the_investigation_is_handed_what_people_told_the_incident(
    collaborators: Collaborators
) -> None:
    # The thread is read through the walk, so a lead reaches the investigation
    # only if the graph hands the node the walk's own reader. Any other would
    # leave the model never told.
    some_leads = [a_lead(DONT_CARE_WORDS)]
    told: list[list[ThreadMessage]] = []

    Scenario() \
        .given(
            a_walk_with_a_thread := _with(
                collaborators,
                investigate=_an_investigation_noting_what_it_was_told(told),
                leads_of=lambda dont_care_incident_id, /: some_leads
            )
        ) \
        .when(lambda: _the_walk_of(_an_incident_just_alerted(), a_walk_with_a_thread)) \
        .then(_the_investigation_was_told(told, some_leads))


@pytest.mark.component
def test_code_fix_is_handed_what_people_told_the_incident(
    collaborators: Collaborators
) -> None:
    # The same wiring at the other agent a lead reaches, and the one a lead
    # written after the investigation answered reaches first.
    some_leads = [a_lead(DONT_CARE_WORDS)]
    told: list[list[ThreadMessage]] = []

    Scenario() \
        .given(
            a_walk_with_a_thread := _with(
                collaborators,
                propose_fix=_a_fix_channel_noting_what_it_was_told(told),
                leads_of=lambda dont_care_incident_id, /: some_leads
            )
        ) \
        .when(lambda: _the_walk_of(_an_incident_just_alerted(), a_walk_with_a_thread)) \
        .then(_the_fix_was_told(told, some_leads))


@pytest.mark.component
def test_code_fix_is_handed_what_argus_did(
    collaborators: Collaborators
) -> None:
    # The same wiring for what was done about the incident. Handed any reader
    # but the walk's own, Code-Fix would be told what the leads were weighed as
    # and nothing of what the actions then showed.
    dont_care_standing = "still in place"
    some_done = [WhatArgusDid(identity=reverting(SOME_FLAG),
                              verdict=Verdict.CONFIRMED,
                              standing=dont_care_standing)]
    handed: list[list[WhatArgusDid]] = []

    Scenario() \
        .given(
            a_walk_with_a_record := _with(
                collaborators,
                propose_fix=_a_fix_channel_noting_what_argus_did(handed),
                what_argus_did=lambda dont_care_incident_id, /: some_done
            )
        ) \
        .when(lambda: _the_walk_of(_an_incident_just_alerted(), a_walk_with_a_record)) \
        .then(_the_fix_was_handed(handed, some_done))


@pytest.mark.component
def test_every_step_takes_back_what_it_wrote_interrupted_before_it_runs(
    collaborators: Collaborators
) -> None:
    # The map of which steps discard, read off a whole walk: the graph hands
    # every node its own discard, under its own name. Code-Fix's too - its
    # branch and pull request are a change in the world, but the fix it claimed
    # before writing either is no line of its step, and a step run again writes
    # that claim again and says so in a line of its own.
    discarded: list[str] = []

    Scenario() \
        .given(
            a_walk_noting_its_discards := _with(
                collaborators,
                discard_the_interrupted_step=_a_discard_noting(discarded)
            )
        ) \
        .when(lambda: _the_walk_of(_an_incident_just_alerted(), a_walk_noting_its_discards)) \
        .then(all_of(
            _the_walk_went(INVESTIGATOR_NODE,
                           MITIGATION_PROPOSAL_NODE,
                           TIER_GATE_NODE,
                           MITIGATION_NODE,
                           CODEFIX_NODE,
                           REMEMBERING_NODE,
                           POSTMORTEM_NODE,
                           SYNOPSIS_NODE),
            _the_steps_that_discarded_were(discarded, [INVESTIGATOR_NODE,
                                                       MITIGATION_PROPOSAL_NODE,
                                                       TIER_GATE_NODE,
                                                       MITIGATION_NODE,
                                                       CODEFIX_NODE,
                                                       REMEMBERING_NODE,
                                                       POSTMORTEM_NODE,
                                                       SYNOPSIS_NODE])
        ))


@pytest.mark.component
def test_a_step_run_again_from_its_checkpoint_takes_back_the_step_its_interruption_wrote(
    collaborators: Collaborators
) -> None:
    # The key, across a real resume: a step that raised left the checkpoint
    # from before it, so the walk resumed on its thread runs it again reading
    # the step number it read when it was interrupted - which is what finds
    # the rows it wrote then - and the step after it reads the next one.
    asked_at: list[tuple[str, int]] = []
    written: list[bool] = []

    Scenario() \
        .given(
            a_walk_whose_write_up_fails_once := _with(
                collaborators,
                write_postmortem=_a_postmortem_failing_once(written),
                discard_the_interrupted_step=_a_discard_noting_the_step(asked_at)
            )
        ) \
        .when(lambda: _the_walk_resumed_after_it_stopped(_an_incident_just_alerted(),
                                                         a_walk_whose_write_up_fails_once)) \
        .then(_the_step_was_asked_again_at_its_own_number(asked_at, POSTMORTEM_NODE,
                                                          followed_by=SYNOPSIS_NODE))


@pytest.mark.component
def test_a_code_fix_step_run_again_is_handed_the_fix_it_claimed_when_interrupted(
    collaborators: Collaborators
) -> None:
    # The worker stopped inside Code-Fix once the fix was claimed - after its
    # branch was written, as like as not. The step's discard takes back its
    # lines and leaves the claim, so the step run again is handed the fix the
    # first attempt claimed, which it writes rather than asking for another.
    claims: dict[str, ClaimedFix] = {}
    handed: list[ClaimedFix | None] = []

    Scenario() \
        .given(
            a_walk_whose_code_fix_stops_once_it_has_claimed := _with(
                collaborators,
                propose_fix=_code_fix_stopping_once_it_has_claimed(handed),
                claimed_fix=lambda incident_id, /: claims.get(incident_id),
                claim_fix=lambda incident_id, fix, /, **dont_care_keywords: (
                    claims.setdefault(incident_id, fix))
            )
        ) \
        .when(lambda: _the_walk_resumed_after_it_stopped(
            _an_incident_just_alerted(), a_walk_whose_code_fix_stops_once_it_has_claimed,
            stopped_by=RunLost)) \
        .then(_code_fix_was_handed(handed, [None, SOME_CLAIMED_FIX]))


@pytest.mark.component
def test_an_incident_whose_fix_a_newer_argus_claimed_is_still_written_up_on_its_last_try(
    collaborators: Collaborators
) -> None:
    # After a rollback no worker that can read the claim is coming. Whether it
    # is the last try reaches Code-Fix's step through the graph: a graph that
    # never handed it down would fail the run there, and a mitigated incident
    # would get neither its postmortem nor its synopsis.
    recorded: list[str] = []

    Scenario() \
        .given(
            a_walk_on_its_last_try := _with(
                collaborators,
                propose_fix=_a_fix_channel_that_met_a_newer_claim(),
                record_postmortem=lambda incident_id, dont_care_document: recorded.append(
                    incident_id),
                last_try=lambda: True
            )
        ) \
        .when(lambda: _the_walk_of(_an_incident_just_alerted(), a_walk_on_its_last_try)) \
        .then(all_of(
            _the_walk_went(INVESTIGATOR_NODE,
                           MITIGATION_PROPOSAL_NODE,
                           TIER_GATE_NODE,
                           MITIGATION_NODE,
                           CODEFIX_NODE,
                           REMEMBERING_NODE,
                           POSTMORTEM_NODE,
                           SYNOPSIS_NODE),
            _the_incident_ended(IncidentStatus.MITIGATED),
            _a_postmortem_was_recorded(recorded)
        ))


@pytest.mark.component
def test_a_walk_the_database_stopped_at_its_filing_files_it_when_it_is_walked_again(
    collaborators: Collaborators
) -> None:
    # The step stops the walk rather than answering for it, so the run tried
    # again begins at the filing - with everything before it already done, and
    # the write-up still to come.
    filed: Kept[RememberedIncident] = Kept()

    Scenario() \
        .given(
            a_walk_whose_filing_is_out_of_reach_once := _with(
                collaborators,
                actions_taken=lambda dont_care_incident: [_a_judged_action()],
                remember_incident=_a_filing_out_of_reach_once(filed)
            )
        ) \
        .when(lambda: _the_walk_resumed_after_it_stopped(
            _an_incident_just_alerted(), a_walk_whose_filing_is_out_of_reach_once,
            stopped_by=StoreUnavailable)) \
        .then(all_of(
            _the_resumed_walk_went(REMEMBERING_NODE, POSTMORTEM_NODE, SYNOPSIS_NODE),
            _one_record_was_filed(filed)
        ))


@pytest.mark.component
def test_an_incident_whose_filing_is_out_of_reach_on_its_last_try_is_still_written_up(
    collaborators: Collaborators
) -> None:
    # Whether it is the last try reaches the filing through the graph, as it
    # reaches Code-Fix's step: one that never heard would fail the run there,
    # and an incident already over would get neither document.
    recorded: list[str] = []

    Scenario() \
        .given(
            a_walk_on_its_last_try := _with(
                collaborators,
                actions_taken=lambda dont_care_incident: [_a_judged_action()],
                remember_incident=_a_filing_out_of_reach(),
                record_postmortem=lambda incident_id, dont_care_document: recorded.append(
                    incident_id),
                last_try=lambda: True
            )
        ) \
        .when(lambda: _the_walk_of(_an_incident_just_alerted(), a_walk_on_its_last_try)) \
        .then(all_of(
            _the_walk_went(INVESTIGATOR_NODE,
                           MITIGATION_PROPOSAL_NODE,
                           TIER_GATE_NODE,
                           MITIGATION_NODE,
                           CODEFIX_NODE,
                           REMEMBERING_NODE,
                           POSTMORTEM_NODE,
                           SYNOPSIS_NODE),
            _the_incident_ended(IncidentStatus.MITIGATED),
            _a_postmortem_was_recorded(recorded)
        ))


@pytest.mark.component
def test_every_candidate_and_every_line_a_walk_writes_belongs_to_a_step(
    collaborators: Collaborators
) -> None:
    # What a step run again finds the rows it wrote interrupted by. A row
    # written with no step bound is one no step ever takes back, and the
    # account would then tell that step twice.
    formed_in: list[int | None] = []
    said_in: list[int | None] = []

    def noting_the_step(dont_care_event: IncidentEvent, /) -> None:
        said_in.append(the_current_step())

    Scenario() \
        .given(
            a_walk_noting_its_steps := _with(
                collaborators,
                record_hypothesis=lambda dont_care_hypothesis, /: formed_in.append(
                    the_current_step()),
                publisher=noting_the_step,
                attempts=_attempts_with(collaborators, publisher=noting_the_step)
            )
        ) \
        .when(lambda: _the_walk_of(_an_incident_just_alerted(), a_walk_noting_its_steps)) \
        .then(all_of(
            _each_was_written_inside_a_step(formed_in, "candidate"),
            _each_was_written_inside_a_step(said_in, "line")
        ))


@pytest.mark.component
def test_every_lead_the_investigation_weighed_is_kept(
    collaborators: Collaborators
) -> None:
    # The same wiring on the way back: a standing the graph does not hand to
    # the record is one the next round, Code-Fix and the person who wrote the
    # lead never hear.
    dont_care_reason = "the flag history agrees"
    some_weighed = [a_lead(DONT_CARE_WORDS,
                           Weighing(standing=Standing.SUPPORTED, reason=dont_care_reason))]
    kept: list[ThreadMessage] = []

    Scenario() \
        .given(
            a_walk_that_weighs := _with(
                collaborators,
                investigate=_an_investigation_weighing(some_weighed),
                record_weighing=lambda lead, /: kept.append(lead)
            )
        ) \
        .when(lambda: _the_walk_of(_an_incident_just_alerted(), a_walk_that_weighs)) \
        .then(_the_weighings_kept_were(kept, some_weighed))


@pytest.mark.component
def test_an_incident_resolved_before_its_walk_is_written_up_and_nothing_else(
    collaborators: Collaborators,
    transition_incident: MagicMock
) -> None:
    # Resolved while the run was still queued. Nothing is investigated or
    # tried, and nothing is written over the person's status - but the
    # incident is remembered and written up, which is what they are owed.
    recorded: list[str] = []

    Scenario() \
        .given(
            an_incident_resolved := _with(
                collaborators,
                ended_by_a_person=a_person_ended_the_incident(IncidentStatus.RESOLVED),
                record_postmortem=lambda incident_id, dont_care_document: recorded.append(
                    incident_id)
            )
        ) \
        .when(lambda: _the_walk_of(_an_incident_just_alerted(), an_incident_resolved)) \
        .then(all_of(_the_walk_went(INVESTIGATOR_NODE, REMEMBERING_NODE, POSTMORTEM_NODE,
                                    SYNOPSIS_NODE),
                     _the_incident_ended(IncidentStatus.RESOLVED),
                     _a_postmortem_was_recorded(recorded),
                     _nothing_was_written(transition_incident)))


@pytest.mark.component
def test_an_incident_resolved_after_an_action_skips_code_fix_and_is_written_up(
    collaborators: Collaborators
) -> None:
    # The person reported it over while Argus's change was being verified. The
    # walk goes no further with it - no Code-Fix, whatever the action came to -
    # and on to remembering and the write-up.
    acted: list[bool] = []
    recorded: list[str] = []

    Scenario() \
        .given(
            a_walk_resolved_once_it_acted := _with(
                collaborators,
                attempts=_attempts_with(
                    collaborators, take=_an_action_noting_it_landed(acted, Verdict.CONFIRMED)
                ),
                ended_by_a_person=_resolved_once_it_acted(acted),
                record_postmortem=lambda incident_id, dont_care_document: recorded.append(
                    incident_id)
            )
        ) \
        .when(lambda: _the_walk_of(_an_incident_just_alerted(),
                                   a_walk_resolved_once_it_acted)) \
        .then(all_of(_the_walk_went(INVESTIGATOR_NODE,
                                    MITIGATION_PROPOSAL_NODE,
                                    TIER_GATE_NODE,
                                    MITIGATION_NODE,
                                    REMEMBERING_NODE,
                                    POSTMORTEM_NODE,
                                    SYNOPSIS_NODE),
                     _the_incident_ended(IncidentStatus.RESOLVED),
                     _a_postmortem_was_recorded(recorded)))


@pytest.mark.component
def test_an_incident_resolved_mid_investigation_is_investigated_to_its_answer(
    collaborators: Collaborators
) -> None:
    # The person reported it over between two of the investigation's turns.
    # They are owed the write-up, and the cause it names is what the
    # investigation finds - so the investigation goes on to its answer, and the
    # answer is recorded. Nothing is tried: the resolution still stops every
    # step that changes the world.
    pressed: list[bool] = []
    went_on: list[bool] = []
    recorded: list[Hypothesis] = []

    Scenario() \
        .given(
            a_walk_resolved_mid_investigation := _with(
                collaborators,
                investigate=_an_investigation_resolved_between_its_turns(pressed, went_on),
                ended_by_a_person=_resolved_once_pressed(pressed),
                record_hypothesis=recorded.append
            )
        ) \
        .when(lambda: _the_walk_of(_an_incident_just_alerted(),
                                   a_walk_resolved_mid_investigation)) \
        .then(all_of(_the_walk_went(INVESTIGATOR_NODE,
                                    REMEMBERING_NODE,
                                    POSTMORTEM_NODE,
                                    SYNOPSIS_NODE),
                     _the_incident_ended(IncidentStatus.RESOLVED),
                     _the_investigation_went_on(went_on),
                     _one_hypothesis_was_recorded_blaming(recorded, SOME_FLAG)))


@pytest.mark.component
def test_a_person_answering_while_the_walk_waits_ends_it_before_code_fix(
    collaborators: Collaborators
) -> None:
    # A person said it was over, and the walk waited for their answer once its
    # change was verified. Their press lands during the wait, so Code-Fix is
    # never entered - however long the press took.
    acted: list[bool] = []
    answered: list[bool] = []

    Scenario() \
        .given(
            a_walk_answered_while_waiting := _with(
                collaborators,
                attempts=_attempts_with(
                    collaborators, take=_an_action_noting_it_landed(acted, Verdict.CONFIRMED)
                ),
                wait_for_people=_a_person_answering_once_it_acted(acted, answered),
                ended_by_a_person=_resolved_once_it_acted(answered)
            )
        ) \
        .when(lambda: _the_walk_of(_an_incident_just_alerted(),
                                   a_walk_answered_while_waiting)) \
        .then(all_of(_the_walk_went(INVESTIGATOR_NODE,
                                    MITIGATION_PROPOSAL_NODE,
                                    TIER_GATE_NODE,
                                    MITIGATION_NODE,
                                    REMEMBERING_NODE,
                                    POSTMORTEM_NODE,
                                    SYNOPSIS_NODE),
                     _the_incident_ended(IncidentStatus.RESOLVED)))


@pytest.mark.component
def test_nothing_is_waited_for_once_the_postmortem_is_written(
    collaborators: Collaborators
) -> None:
    # The last step has no next one to hold off. A walk that waited after it
    # would leave the incident open for five minutes over nothing.
    happened: list[str] = []

    Scenario() \
        .given(
            a_walk_noting_what_happened := _with(
                collaborators,
                wait_for_people=_a_wait_noting(happened),
                write_postmortem=_a_postmortem_noting(happened)
            )
        ) \
        .when(lambda: _the_walk_of(_an_incident_just_alerted(), a_walk_noting_what_happened)) \
        .then(_the_last_thing_that_happened_was(happened, WRITTEN))


@pytest.mark.component
def test_an_action_nothing_could_confirm_is_recommended_rather_than_taken(
    collaborators: Collaborators
) -> None:
    # The gate's one refusal that is not a judgement on the action. The alert
    # dated this incident because no series could, so nothing would say
    # afterwards whether the revert worked - and an action taken, reported and
    # never judged leaves an incident that looks handled. The walk still reaches
    # Code-Fix, for the reason a mitigation that worked does: nobody is putting
    # the flag back, so the fault behind it is the only thing anybody gets.
    Scenario() \
        .given(
            a_cause_only_next_week_could_confirm := _with(
                collaborators,
                investigate=_an_investigation_offering(
                    a_candidate_blaming(
                        SOME_FLAG,
                        failure_mode=FailureMode.SILENT_DATA_CORRUPTION)
                )
            )
        ) \
        .when(lambda: _the_walk_of(_an_incident_dated_by_its_alert(),
                                   a_cause_only_next_week_could_confirm)) \
        .then(all_of(
            _the_walk_went(INVESTIGATOR_NODE,
                           MITIGATION_PROPOSAL_NODE,
                           TIER_GATE_NODE,
                           CODEFIX_NODE,
                           REMEMBERING_NODE,
                           POSTMORTEM_NODE,
                           SYNOPSIS_NODE),
            _the_incident_ended(IncidentStatus.RECOMMENDED),
            _the_action_recommended_was(SOME_FLAG)))


@pytest.mark.component
def test_an_action_whose_metrics_were_not_read_is_recommended_rather_than_taken(
    collaborators: Collaborators
) -> None:
    # The same incident with the metrics source down as it was investigated. Nobody
    # knows whether the readings cover it, so nobody knows whether the revert could be
    # confirmed, and it reaches a person by the same road.
    Scenario() \
        .given(
            a_cause_found_without_the_metrics := _with(
                collaborators,
                investigate=_an_investigation_offering(
                    a_candidate_blaming(
                        SOME_FLAG,
                        failure_mode=FailureMode.SILENT_DATA_CORRUPTION),
                    minutes=MinutesSinceTheOnset.NOT_READ
                )
            )
        ) \
        .when(lambda: _the_walk_of(_an_incident_dated_by_its_alert(),
                                   a_cause_found_without_the_metrics)) \
        .then(all_of(
            _the_walk_went(INVESTIGATOR_NODE,
                           MITIGATION_PROPOSAL_NODE,
                           TIER_GATE_NODE,
                           CODEFIX_NODE,
                           REMEMBERING_NODE,
                           POSTMORTEM_NODE,
                           SYNOPSIS_NODE),
            _the_incident_ended(IncidentStatus.RECOMMENDED),
            _the_action_recommended_was(SOME_FLAG)))


@pytest.mark.component
def test_a_corruption_a_deployment_left_behind_is_recommended_a_rollback(
    collaborators: Collaborators
) -> None:
    # The same damage as the flag case above, left by the other kind of change.
    # The candidate blames a revision the platform recorded deploying, so the
    # change to undo is that deployment - and it is recommended rather than
    # taken for the same reason: the readings already cover the incident, and a
    # rollback reports nothing of its own that would say whether it worked.
    a_recorded_deployment = a_deployment()

    Scenario() \
        .given(
            a_deployment_behind_the_damage := _with(
                collaborators,
                investigate=_an_investigation_offering(
                    a_corruption_blamed_on(DONT_CARE_INCIDENT_ID,
                                           a_recorded_deployment.reference)
                ),
                fetch_flag_changes=_a_provider_reporting(),
                fetch_deployments=lambda **dont_care_question: [a_recorded_deployment]
            )
        ) \
        .when(lambda: _the_walk_of(_an_incident_dated_by_its_alert(),
                                   a_deployment_behind_the_damage)) \
        .then(all_of(
            _the_walk_went(INVESTIGATOR_NODE,
                           MITIGATION_PROPOSAL_NODE,
                           TIER_GATE_NODE,
                           CODEFIX_NODE,
                           REMEMBERING_NODE,
                           POSTMORTEM_NODE,
                           SYNOPSIS_NODE),
            _the_incident_ended(IncidentStatus.RECOMMENDED),
            _a_rollback_of_the_alerting_service_was_recommended()))


@pytest.mark.component
def test_a_mode_nothing_answers_goes_to_code_fix_past_a_rollback_it_could_have_taken(
    collaborators: Collaborators
) -> None:
    # The leading explanation is a deliberate change the monitoring did not
    # follow, and nothing answers it. The second is a bad deployment, which a
    # rollback answers, and a deployment is recorded for it to roll back - so
    # the walk has a move it could make and must not. It goes straight to
    # Code-Fix: no second candidate, no second round, and nothing taken.
    dont_care_flag = "dont-care"

    Scenario() \
        .given(
            a_rollback_within_reach := _with(
                collaborators,
                investigate=_an_investigation_offering(
                    a_candidate_blaming(
                        dont_care_flag,
                        failure_mode=FailureMode.MONITORING_CONFIGURATION_DRIFT
                    ),
                    a_candidate_blaming(
                        dont_care_flag, failure_mode=FailureMode.BAD_DEPLOYMENT
                    )
                ),
                fetch_flag_changes=_a_provider_reporting(),
                fetch_deployments=lambda **dont_care_question: [a_deployment()]
            )
        ) \
        .when(lambda: _the_walk_of(_an_incident_just_alerted(),
                                   a_rollback_within_reach)) \
        .then(all_of(
            _the_walk_went(INVESTIGATOR_NODE,
                           MITIGATION_PROPOSAL_NODE,
                           TIER_GATE_NODE,
                           CODEFIX_NODE,
                           REMEMBERING_NODE,
                           POSTMORTEM_NODE,
                           SYNOPSIS_NODE),
            _the_incident_ended(IncidentStatus.ESCALATED)))


@pytest.mark.component
def test_a_resumed_mitigation_nobody_can_account_for_leaves_the_incident_escalated_saying_why(
    collaborators: Collaborators,
    transition_incident: MagicMock
) -> None:
    # The claim an earlier worker wrote is found, and nothing can say whether its
    # action was carried out. The node reports the verdict and says why; the
    # status is derived from that like every other, and the row is moved to
    # escalated with the sentence a person reads.
    Scenario() \
        .given(
            a_walk_resuming_a_claim_nobody_can_account_for := _with(
                collaborators,
                attempts=_attempts_with(collaborators, ledger=_a_ledger_holding(
                    ClaimedAction(action_id=DONT_CARE_ACTION_ID, outcome=None,
                                  claimed_at=SOME_MOMENT_AN_EARLIER_WORKER_CLAIMED_IT,
                                  progress=ActionProgress.UNKNOWN)
                ))
            )
        ) \
        .when(lambda: _the_walk_of(_an_incident_just_alerted(),
                                   a_walk_resuming_a_claim_nobody_can_account_for)) \
        .then(all_of(
            _the_incident_ended(IncidentStatus.ESCALATED),
            _the_row_was_moved_to(transition_incident, IncidentStatus.ESCALATED,
                                  saying=A_CHANGE_NOBODY_CAN_ACCOUNT_FOR)
        ))


# When the worker that is gone wrote its claim, which nothing here reads.
SOME_MOMENT_AN_EARLIER_WORKER_CLAIMED_IT = datetime(2026, 8, 20, 11, 10, tzinfo=UTC)
# How a resumed walk hands over a claim nobody can account for, in the words a
# person reads.
A_CHANGE_NOBODY_CAN_ACCOUNT_FOR = ("an earlier attempt claimed this action and nothing can "
                                   "say whether it was carried out")


def _the_row_was_moved_to(transition_incident: MagicMock,
                          status: IncidentStatus,
                          saying: str) -> Assertion[Walked]:
    """The row was moved to `status` once, with the line saying `saying`."""
    def assertion(dont_care_walked: Walked) -> bool:
        moves = [(call.args[1], call.kwargs["narrating"].detail)
                 for call in transition_incident.call_args_list
                 if call.args[1] == status]

        if moves != [(status, saying)]:
            raise AssertionError(
                f"Expected the row moved to [{status}] once saying [{saying}], got "
                f"{[(call.args, call.kwargs) for call in transition_incident.call_args_list]}."
            )

        return True

    return assertion


def _a_discard_noting(discarded: list[str]) -> ports.DiscardTheInterruptedStep:
    """A discard that notes which step asked, by the name its line carries,
    and found nothing to take back."""
    def discard(dont_care_incident_id: str, dont_care_step: int, saying: IncidentEvent,
                /) -> bool:
        if isinstance(saying, StepRunAgain):
            discarded.append(saying.step)

        return False

    return discard


def _a_discard_noting_the_step(asked_at: list[tuple[str, int]]
                               ) -> ports.DiscardTheInterruptedStep:
    """A discard that notes which step asked, and at which number."""
    def discard(dont_care_incident_id: str, step: int, saying: IncidentEvent, /) -> bool:
        if isinstance(saying, StepRunAgain):
            asked_at.append((saying.step, step))

        return False

    return discard


# The fix Code-Fix claimed when it was interrupted, told apart from any other by
# being this one.
SOME_CLAIMED_FIX = ClaimedFix(files={"src/io_shop/spend_summary.py": "def spend(): ...\n"},
                              base_branch="main",
                              base_commit="8c1d4b07a2e95f3360d1c4e8b7a9f20e51d6c3a4",
                              title="guard the monthly divisor",
                              body="dont-care-body",
                              brings_a_test=False,
                              reading=ProposedFix(pull_request=None, explanation=None))


def _code_fix_stopping_once_it_has_claimed(handed: list[ClaimedFix | None]
                                           ) -> ports.ProposeFix:
    """Code-Fix noting the claim it is handed each time it is asked, whose
    first attempt claims `SOME_CLAIMED_FIX` and stops there - as a worker
    stopping mid-step stops it."""
    def propose(dont_care_hypothesis: Hypothesis | None,
                dont_care_incident_id: str,
                *,
                service: str,
                still_wanted: StillWanted,
                leads: Leads,
                done: Sequence[WhatArgusDid],
                deployed: RevisionThatRan | None,
                claimed: FixClaimed,
                claim: ClaimFix) -> ProposedFix:
        handed.append(claimed())

        if len(handed) == 1:
            claim(SOME_CLAIMED_FIX)
            raise RunLost("the worker stopped once the fix was claimed")

        return ProposedFix(pull_request=None, explanation=None)

    return propose


def _code_fix_was_handed(handed: list[ClaimedFix | None],
                         expected: list[ClaimedFix | None]) -> Assertion[list[str]]:
    def assertion(dont_care_resumed: list[str]) -> bool:
        if handed != expected:
            raise AssertionError(
                f"Expected Code-Fix handed {expected!r}, one claim per attempt, and it "
                f"was handed {handed!r}."
            )

        return True

    return assertion


def _a_postmortem_failing_once(written: list[bool]) -> ports.WritePostmortem:
    """A write-up whose first attempt is interrupted, as a worker stopping
    mid-step interrupts it."""
    def write(dont_care_incident: str) -> PostmortemDocument:
        if not written:
            written.append(False)
            raise RuntimeError("the worker stopped mid-write-up")

        written.append(True)

        return _a_document()

    return write


def _a_judged_action() -> TakenAction:
    """An action that reached a verdict on the subject it names, which is what
    an incident has to have for anything of it to be filed."""
    return TakenAction(
        id=DONT_CARE_ACTION_ID,
        incident_id=DONT_CARE_INCIDENT_ID,
        hypothesis_id=DONT_CARE_ACTION_ID,
        type=REVERT_FEATURE_FLAG,
        subject=SOME_FLAG,
        has_a_way_back=True,
        undo_descriptor=None,
        outcome=Verdict.CONFIRMED,
        taken_at=datetime(2026, 8, 30, 10, 14, tzinfo=UTC)
    )


def _a_filing_out_of_reach() -> ports.RememberIncident:
    """A filing whose database cannot answer for now."""
    def remember(dont_care_record: RememberedIncident) -> None:
        raise StoreUnavailable("the server closed the connection", sqlstate=None)

    return remember


def _a_filing_out_of_reach_once(filed: Kept[RememberedIncident]) -> ports.RememberIncident:
    """A filing whose database cannot answer the first time it is asked, and
    takes the record every time after."""
    asked: list[RememberedIncident] = []

    def remember(record: RememberedIncident) -> None:
        asked.append(record)

        if len(asked) == 1:
            raise StoreUnavailable("the server closed the connection", sqlstate=None)

        filed.take(record)

    return remember


def _the_walk_resumed_after_it_stopped(incident: IncidentState,
                                       collaborators: Collaborators,
                                       stopped_by: type[BaseException] = RuntimeError
                                       ) -> list[str]:
    """One incident through the compiled graph until a step raises
    `stopped_by`, then walked again on its own thread from the checkpoint it
    left - as the worker resumes it - and the steps the resumed walk took.

    `stopped_by` is what the step raised. Code-Fix and the filing answer most
    failures themselves, so a case of either names one they let through."""
    graph = build_graph(MemorySaver(), collaborators)
    config: Any = {"configurable": {"thread_id": incident.incident_id},
                   "recursion_limit": A_GENEROUS_BUDGET}

    with suppress(stopped_by):
        graph.invoke(incident, config=config)

    return [name
            for step in graph.stream(None, config=config, stream_mode="updates")
            for name in step]


def _the_resumed_walk_went(*expected: str) -> Assertion[list[str]]:
    def assertion(resumed: list[str]) -> bool:
        if resumed != list(expected):
            raise AssertionError(
                f"Expected the resumed walk to go {list(expected)}, it went {resumed}.")

        return True

    return assertion


def _one_record_was_filed(filed: Kept[RememberedIncident]) -> Assertion[object]:
    def assertion(dont_care_resumed: object) -> bool:
        if len(filed.taken) != 1:
            raise AssertionError(f"Expected one record filed, got {filed.taken}.")

        return True

    return assertion


def _the_step_was_asked_again_at_its_own_number(asked_at: list[tuple[str, int]],
                                                step: str,
                                                followed_by: str) -> Assertion[list[str]]:
    def assertion(dont_care_resumed: list[str]) -> bool:
        numbers = [number for name, number in asked_at if name == step]
        after = [number for name, number in asked_at if name == followed_by]

        if len(numbers) != 2 or numbers[0] != numbers[1]:
            raise AssertionError(
                f"Expected the [{step}] step to be asked twice at one number - once "
                f"interrupted, once run again - and it was asked at {numbers} "
                f"(every step asked: {asked_at})."
            )

        if after != [numbers[0] + 1]:
            raise AssertionError(
                f"Expected [{followed_by}] asked once, at the number after [{step}]'s "
                f"[{numbers[0]}], and it was asked at {after}."
            )

        return True

    return assertion


def _the_steps_that_discarded_were(discarded: list[str],
                                   expected: list[str]) -> Assertion[Walked]:
    def assertion(dont_care_walked: Walked) -> bool:
        if discarded != expected:
            raise AssertionError(
                f"Expected the steps {expected} to take back what they wrote interrupted, "
                f"in that order, and {discarded} did."
            )

        return True

    return assertion


def _each_was_written_inside_a_step(written_in: list[int | None],
                                    what: str) -> Assertion[Walked]:
    def assertion(dont_care_walked: Walked) -> bool:
        if not written_in:
            raise AssertionError(
                f"Expected the walk to write at least one {what}, and it wrote none - "
                f"so nothing was asserted."
            )

        if None in written_in:
            raise AssertionError(
                f"Expected every {what} the walk wrote to belong to a step, and the steps "
                f"they were written in were {written_in}."
            )

        return True

    return assertion


def _the_walk_of(incident: IncidentState, collaborators: Collaborators) -> Walked:
    """One incident through the compiled graph, and the nodes it passed.

    The nodes are recorded by wrapping the graph's own stream rather than the
    nodes themselves, so what is asserted is the path LangGraph actually took.
    """
    graph = build_graph(MemorySaver(), collaborators)
    config: Any = {"configurable": {"thread_id": incident.incident_id},
                   "recursion_limit": A_GENEROUS_BUDGET}
    visited: list[str] = []
    final = incident

    for step in graph.stream(incident, config=config, stream_mode="updates"):
        for name, updates in step.items():
            visited.append(name)
            final = final.model_copy(update=updates)

    return final, visited


def _an_incident_just_alerted() -> IncidentState:
    return an_incident_state(DONT_CARE_ALERT, IncidentStatus.INVESTIGATING)


def _an_incident_on_its_last_round() -> IncidentState:
    """One round short of the budget, so the investigation about to run is the
    last one this incident gets."""
    return _an_incident_just_alerted().model_copy(
        update={"history": WhatWasLearnt(rounds=SOME_ROUND_BUDGET - 1)}
    )


def _an_incident_dated_by_its_alert() -> IncidentState:
    """An incident whose onset only the alert could state.

    One inference rather than a flag: an alert dating the incident means the
    series measured no departure, which means nothing would mark a recovery
    either. A week back, because that is the distance at which a weekly
    integrity check finds a fault nothing else noticed.
    """
    when_it_was_noticed = datetime(2026, 8, 20, 11, 0, tzinfo=UTC)
    a_week_before_anybody_noticed = when_it_was_noticed - timedelta(weeks=1)

    return an_incident_state(
        DONT_CARE_ALERT.model_copy(update={"stated_onset": a_week_before_anybody_noticed}),
        IncidentStatus.INVESTIGATING
    )


def a_candidate_blaming(
    flag: str,
    failure_mode: FailureMode = FailureMode.FEATURE_FLAG_TOGGLE
) -> Hypothesis:
    """A candidate naming one flag as the cause.

    The mode is a parameter because two of these walks differ in nothing else:
    a toggle and a silent corruption are both answered by putting the flag
    back, and what separates them is whether anything could confirm it.
    """
    some_confidence = 0.75
    dont_care_claim = "some log line"

    return Hypothesis(incident_id=DONT_CARE_INCIDENT_ID,
                      summary=f"the {flag} flag was switched on",
                      failure_mode=failure_mode,
                      confidence=some_confidence,
                      supporting_evidence=[Evidence(claim=dont_care_claim, at=None)],
                      subject=flag)


# When the provider double says a flag was enabled.
SOME_ENABLING_AT = "2026-08-20T11:05:00Z"


def _an_enabling_of(flag: str) -> FlagChange:
    return FlagChange(flag=flag, enabled=True, occurred_at=parse_iso(SOME_ENABLING_AT))


def _an_investigation_asking_between_its_turns() -> ports.Investigate:
    """An investigation that asks the walk's question before its first turn,
    as the real one does, and finds nothing if it is let go on."""
    def investigate(alert: Alert,
                    incident_id: str,
                    *,
                    already_read: Sequence[Reading],
                    already_refuted: Sequence[Attempt],
                    still_wanted: StillWanted,
                    leads: Leads,
                    established_onset: EstablishedOnset | None,
                    earlier_candidates: int) -> Findings:
        still_wanted()

        return Findings(candidates=[], already_read=[],
                        minutes_since_the_onset=MinutesSinceTheOnset.READ)

    return investigate


def _an_investigation_offering(
    *candidates: Hypothesis,
    minutes: MinutesSinceTheOnset = MinutesSinceTheOnset.READ
) -> ports.Investigate:
    def investigate(alert: Alert,
                    incident_id: str,
                    *,
                    already_read: Sequence[Reading],
                    already_refuted: Sequence[Attempt],
                    still_wanted: StillWanted,
                    leads: Leads,
                    established_onset: EstablishedOnset | None,
                    earlier_candidates: int) -> Findings:
        return Findings(
            candidates=[candidate.model_copy(update={"incident_id": incident_id})
                        for candidate in candidates],
            already_read=[],
            minutes_since_the_onset=minutes
        )

    return investigate


# The window a provider double says it was read over, which no case here reads.
DONT_CARE_HISTORY_START = datetime(2026, 8, 20, 10, 0, tzinfo=UTC)
DONT_CARE_HISTORY_END = DONT_CARE_HISTORY_START + timedelta(minutes=30)


def _a_provider_reporting(*changes: FlagChange) -> ports.FetchFlagChanges:
    """Whatever the provider recorded, whichever window it is asked about.

    The service and the onset are taken and ignored: whose flags these are is the
    provider's to say, and which window they would fall in is settled where the
    window is built, and a double that filtered on either would be a second
    implementation of that rule agreeing with itself. Named rather than starred, so
    that a caller passing one positionally stops here instead of landing on a
    parameter this does not have.
    """
    def fetch_flag_changes(*, service: str, onset: datetime | None) -> FlagHistory:
        return FlagHistory(changes=list(changes), since=DONT_CARE_HISTORY_START,
                           until=DONT_CARE_HISTORY_END)

    return fetch_flag_changes


def _a_provider_that_does_not_answer() -> ports.FetchFlagChanges:
    def fetch_flag_changes(*, service: str, onset: datetime | None) -> FlagHistory:
        raise ConnectionError("the flag provider did not answer")

    return fetch_flag_changes


def _a_provider_that_answers_once(*changes: FlagChange) -> ports.FetchFlagChanges:
    """What the provider recorded, for the first round that asks, and no answer after."""
    answers = iter([_a_provider_reporting(*changes)])

    def fetch_flag_changes(*, service: str, onset: datetime | None) -> FlagHistory:
        return next(answers, _a_provider_that_does_not_answer())(service=service, onset=onset)

    return fetch_flag_changes


def _an_action_that(verdict: Verdict) -> TakeAction:
    return _actions_that(verdict)


def _actions_that(*verdicts: Verdict) -> TakeAction:
    """One verdict per attempt, in the order the walk makes them - which is how
    a walk whose first answer is refuted and whose second holds is stated."""
    answers = iter(verdicts)
    last = verdicts[-1]
    dont_care_detail = "dont care"

    def take(admitted: Admitted[Action],
             /,
             *,
             plan: Planned[Any] | None,
             acted_from: datetime,
             waiting_on: IncidentWaitedOn,
             change_made: ChangeMade,
             put_back_owed: PutBackOwed) -> Outcome:
        # Only one kind of action leaves anything behind, and the stand-in
        # hands back exactly what the real one would - and tells of it as the
        # change is made, as the real one does.
        the_way_back = (
            admitted.action.undo_descriptor if isinstance(admitted.action, RevertFeatureFlag)
            else None
        )
        change_made(the_way_back)

        return Outcome(verdict=next(answers, last),
                       detail=dont_care_detail,
                       undo_descriptor=the_way_back,
                       judged=True,
                       performed=True,
                       left_behind_known=True,
                       undone=None,
                       reconciliation_put_back=None)

    return take


def _it_acted_for(acted_for: list[str], expected: list[str]) -> Assertion[Walked]:
    def assertion(_walked: Walked) -> bool:
        if acted_for != expected:
            raise AssertionError(
                f"Expected the walk to act for the actions {expected}, it acted for "
                f"{acted_for}."
            )

        return True

    return assertion


def _one_claim_was_moved_on_to_performed_carrying_a_way_back_for(
        ledger: MagicMock,
        flag: str) -> Assertion[Walked]:
    def assertion(_walked: Walked) -> bool:
        advanced: list[tuple[ActionProgress, UndoDescriptor | None]] = [
            (ActionProgress.PERFORMED, call.kwargs["undo_descriptor"])
            for call in ledger.mark_performed.call_args_list
        ] + [
            (ActionProgress.UNKNOWN, call.kwargs["undo_descriptor"])
            for call in ledger.mark_unaccounted.call_args_list
        ]
        found = [(to, undo.flag if isinstance(undo, FlagUndo) else undo)
                 for to, undo in advanced]
        if found != [(ActionProgress.PERFORMED, flag)]:
            raise AssertionError(f"Expected one claim moved on to [performed], carrying "
                                 f"the way back for [{flag}], got {advanced}.")

        return True

    return assertion


def _with(collaborators: Collaborators, **instead: Any) -> Collaborators:
    """`collaborators`, with what a case hands instead put in the one record that
    holds each name. A name none holds is refused, since a case would otherwise
    go on with the stand-in it meant to replace."""
    held_in = {
        port.name: record.name
        for record in fields(collaborators)
        for port in fields(getattr(collaborators, record.name))
    }
    held_by_none = sorted(instead.keys() - held_in.keys())

    if held_by_none:
        raise AssertionError(f"Expected every collaborator a case replaces to be in one of "
                             f"the walk's records, and none holds {held_by_none}")

    for name, stand_in in instead.items():
        record = getattr(collaborators, held_in[name])
        collaborators = replace(collaborators,
                                **{held_in[name]: replace(record, **{name: stand_in})})

    return collaborators


def _attempts_with(collaborators: Collaborators, **instead: Any) -> Attempts:
    """The attempts `collaborators` were built with, with what a case hands
    instead."""
    return replace(cast(Attempts, collaborators.mitigation.attempts), **instead)


def _a_ledger_claiming(action_id: str) -> MagicMock:
    """Where an attempt writes its rows: every claim won, as `action_id`, and
    nothing of an earlier attempt on file."""
    ledger = cast(MagicMock, create_autospec(AttemptLedger, instance=True))
    ledger.claim.return_value = Claimed(action_id=action_id)
    ledger.claimed_action.return_value = None

    return ledger


def _a_ledger_holding(claimed: ClaimedAction) -> MagicMock:
    """Where an attempt writes its rows: every claim refused, the candidate's
    being `claimed`, which an earlier worker wrote."""
    ledger = _a_ledger_claiming(claimed.action_id)
    ledger.claim.return_value = AlreadyClaimed()
    ledger.claimed_action.return_value = claimed

    return ledger


def _a_resumption_nothing_reaches() -> Resuming:
    """What a resumed attempt reads and carries on with, for walks no case
    here resumes: every claim is won, so none of it is asked - and were it
    asked, nothing of a claim landed and a change told as made is still
    Argus's."""
    return Resuming(
        whether_it_was_made=lambda dont_care_action, dont_care_plan, /, **dont_care: NotMade(
            left_behind=None),
        still_argus_s=lambda dont_care_plan, dont_care_descriptor, /, **dont_care: ChangeFound(
            still_argus_s=True),
        watch=_a_watch_that(Verdict.CONFIRMED),
        settle=_a_watch_that(Verdict.REFUTED),
        metrics_window=timedelta(minutes=DONT_CARE_METRICS_WINDOW_IN_MINUTES)
    )


def _a_watch_that(verdict: Verdict) -> Callable[..., Outcome]:
    """A watch, or a put-back, that answers `verdict` whatever it is handed."""
    def watching(*dont_care_args: object, **dont_care_keywords: object) -> Outcome:
        return Outcome(verdict=verdict, detail="dont care", judged=True, performed=True,
                       left_behind_known=True,
                       undo_descriptor=None,
                       undone=None,
                       reconciliation_put_back=None)

    return watching


def _a_document() -> PostmortemDocument:
    return PostmortemDocument(root_cause=None,
                              executive_summary=None,
                              customer_loss_estimate=None,
                              estimate_currency=None,
                              engineer_minutes=None,
                              responders=None,
                              tokens_spent=None,
                              assumptions=[],
                              deploys_reading=ChannelReading.READ,
                              flags_reading=ChannelReading.READ,
                              logs_reading=ChannelReading.READ)


def _a_synopsis() -> ExecutiveSynopsisDocument:
    dont_care_reason = "dont care"

    return ExecutiveSynopsisDocument(overview=None, withheld_because=dont_care_reason)


def _the_walk_went(*expected: str) -> Assertion[Walked]:
    def assertion(walked: Walked) -> bool:
        dont_care_final, visited = walked
        if visited != list(expected):
            raise AssertionError(
                f"Expected the walk to go {list(expected)}, it went {visited}"
            )

        return True

    return assertion


def _the_incident_ended(expected: IncidentStatus) -> Assertion[Walked]:
    def assertion(walked: Walked) -> bool:
        final, dont_care_visited = walked
        if final.status != expected:
            raise AssertionError(
                f"Expected the incident to end [{expected}], it ended [{final.status}]."
            )

        return True

    return assertion


def _nothing_was_written(transition_incident: MagicMock) -> Assertion[Walked]:
    def assertion(dont_care_walked: Walked) -> bool:
        if transition_incident.called:
            raise AssertionError(
                f"Expected nothing to be written, got "
                f"{transition_incident.call_args_list}"
            )

        return True

    return assertion


def _a_rollback_of_the_alerting_service_was_recommended() -> Assertion[Walked]:
    """The rollback the incident is left recommending, and what it is addressed to.

    Addressed by relation rather than by name: a rollback answers the service
    that alerted, so a recommendation naming any other application is one
    somebody would carry out against the wrong deployment.
    """
    def assertion(walked: Walked) -> bool:
        final, dont_care_visited = walked
        recommended = final.ending.action if isinstance(final.ending, Recommended) else None

        if not isinstance(recommended, RollBackDeployment):
            raise AssertionError(
                f"Expected the incident to recommend rolling a deployment back, "
                f"it recommends [{recommended!r}]."
            )

        if recommended.service != final.alert.service:
            raise AssertionError(
                f"Expected the rollback to be addressed to the alerting service "
                f"[{final.alert.service}], it is addressed to "
                f"[{recommended.service}]."
            )

        return True

    return assertion


def _the_action_recommended_was(flag: str) -> Assertion[Walked]:
    """What the incident is left recommending, and what it is addressed to.

    The status alone would pass on a walk that recommended nothing and derived
    `RECOMMENDED` from something else. The whole of this ending is that
    somebody is handed an action, so the action is what is asserted.
    """
    def assertion(walked: Walked) -> bool:
        final, dont_care_visited = walked
        recommended = final.ending.action if isinstance(final.ending, Recommended) else None

        if not isinstance(recommended, RevertFeatureFlag):
            raise AssertionError(
                f"Expected the incident to recommend reverting a flag, it "
                f"recommends [{recommended!r}]."
            )

        if recommended.flag != flag:
            raise AssertionError(
                f"Expected the recommendation to name [{flag}], it names "
                f"[{recommended.flag}]."
            )

        return True

    return assertion


def _a_question_counting_its_asks(asked: list[str]) -> EndedByAPerson:
    """The walk's own question, answered "nobody", keeping who it was asked about."""
    def ended_by_a_person(incident_id: str, /) -> IncidentStatus | None:
        asked.append(incident_id)
        return None

    return ended_by_a_person


def _resolved_once_it_acted(acted: list[bool]) -> EndedByAPerson:
    """Nobody's ending until the action lands, and a resolution after - the
    person who reported it over pressing the button while Argus's change was
    being verified."""
    def ended_by_a_person(dont_care_incident_id: str, /) -> IncidentStatus | None:
        return IncidentStatus.RESOLVED if acted else None

    return ended_by_a_person


def _a_person_answering_once_it_acted(acted: list[bool], answered: list[bool]) -> WaitForPeople:
    """A wait that ends with the person's press - once there is something to
    have waited for, which is after the action."""
    def wait(dont_care_incident_id: str, /) -> bool:
        if acted:
            answered.append(True)

        return bool(acted)

    return wait


def _resolved_once_pressed(pressed: list[bool]) -> EndedByAPerson:
    """Nobody's ending until the person presses, and a resolution after."""
    def ended_by_a_person(dont_care_incident_id: str, /) -> IncidentStatus | None:
        return IncidentStatus.RESOLVED if pressed else None

    return ended_by_a_person


def _an_investigation_resolved_between_its_turns(pressed: list[bool],
                                                 went_on: list[bool]) -> ports.Investigate:
    """An investigation during whose first turn the person presses. It asks
    the walk's question before its second turn, as the real one does, notes
    the answer, and offers a candidate only if it was let go on."""
    def investigate(alert: Alert,
                    incident_id: str,
                    *,
                    already_read: Sequence[Reading],
                    already_refuted: Sequence[Attempt],
                    still_wanted: StillWanted,
                    leads: Leads,
                    established_onset: EstablishedOnset | None,
                    earlier_candidates: int) -> Findings:
        pressed.append(True)
        went_on.append(still_wanted())

        if not went_on[-1]:
            return Findings(candidates=[], already_read=[],
                            minutes_since_the_onset=MinutesSinceTheOnset.READ, stopped=True)

        return Findings(
            candidates=[a_candidate_blaming(SOME_FLAG).model_copy(
                update={"incident_id": incident_id}
            )],
            already_read=[],
            minutes_since_the_onset=MinutesSinceTheOnset.READ
        )

    return investigate


def _the_investigation_went_on(went_on: list[bool]) -> Assertion[Walked]:
    def assertion(dont_care_walked: Walked) -> bool:
        if went_on != [True]:
            raise AssertionError(
                f"Expected the investigation to be let go on to its answer after "
                f"the press, once, and the walk's question answered {went_on}."
            )

        return True

    return assertion


def _one_hypothesis_was_recorded_blaming(recorded: list[Hypothesis],
                                         flag: str) -> Assertion[Walked]:
    """The cause the write-up names is the hypothesis on record, so a resolved
    incident with none recorded is written up without one."""
    def assertion(dont_care_walked: Walked) -> bool:
        blamed = [hypothesis.subject for hypothesis in recorded]

        if blamed != [flag]:
            raise AssertionError(
                f"Expected one hypothesis recorded, blaming [{flag}], got {blamed}."
            )

        return True

    return assertion


def _a_wait_noting(happened: list[str]) -> WaitForPeople:
    def wait(dont_care_incident_id: str, /) -> bool:
        happened.append(WAITED)

        return False

    return wait


def _a_postmortem_noting(happened: list[str]) -> ports.WritePostmortem:
    def write(dont_care_incident_id: str) -> PostmortemDocument:
        happened.append(WRITTEN)

        return _a_document()

    return write


def _an_action_noting_it_landed(acted: list[bool], verdict: Verdict) -> TakeAction:
    """`verdict`, and a note that the action was taken."""
    take = _an_action_that(verdict)

    def taken(admitted: Admitted[Action], /, **keywords: Any) -> Outcome:
        acted.append(True)
        return take(admitted, **keywords)

    return taken


def _a_postmortem_was_recorded(recorded: list[str]) -> Assertion[Walked]:
    """That the write-up was stored, not merely that its node was passed - a
    node a person's ending stopped is still a step the graph streams."""
    def assertion(dont_care_walked: Walked) -> bool:
        if len(recorded) != 1:
            raise AssertionError(
                f"Expected one postmortem recorded, got {len(recorded)}."
            )

        return True

    return assertion


def _an_investigation_whose_question_is_traced(asked: list[str],
                                               reached: list[bool]) -> ports.Investigate:
    """An investigation that asks the question it was handed, and notes whether
    asking it reached the walk's own."""
    def investigate(alert: Alert,
                    incident_id: str,
                    *,
                    already_read: Sequence[Reading],
                    already_refuted: Sequence[Attempt],
                    still_wanted: StillWanted,
                    leads: Leads,
                    established_onset: EstablishedOnset | None,
                    earlier_candidates: int) -> Findings:
        before = len(asked)
        still_wanted()
        reached.append(len(asked) > before)

        return Findings(
            candidates=[a_candidate_blaming(SOME_FLAG).model_copy(
                update={"incident_id": incident_id}
            )],
            already_read=[],
            minutes_since_the_onset=MinutesSinceTheOnset.READ
        )

    return investigate


def _an_investigation_noting_what_it_was_told(told: list[list[ThreadMessage]]
                                              ) -> ports.Investigate:
    """An investigation that asks what people told the incident, and notes
    the answer."""
    def investigate(alert: Alert,
                    incident_id: str,
                    *,
                    already_read: Sequence[Reading],
                    already_refuted: Sequence[Attempt],
                    still_wanted: StillWanted,
                    leads: Leads,
                    established_onset: EstablishedOnset | None,
                    earlier_candidates: int) -> Findings:
        told.append(leads())

        return Findings(
            candidates=[a_candidate_blaming(SOME_FLAG).model_copy(
                update={"incident_id": incident_id}
            )],
            already_read=[],
            minutes_since_the_onset=MinutesSinceTheOnset.READ
        )

    return investigate


def _an_investigation_weighing(weighed: list[ThreadMessage]) -> ports.Investigate:
    """An investigation that returns these weighings beside its answer."""
    def investigate(alert: Alert,
                    incident_id: str,
                    *,
                    already_read: Sequence[Reading],
                    already_refuted: Sequence[Attempt],
                    still_wanted: StillWanted,
                    leads: Leads,
                    established_onset: EstablishedOnset | None,
                    earlier_candidates: int) -> Findings:
        return Findings(
            candidates=[a_candidate_blaming(SOME_FLAG).model_copy(
                update={"incident_id": incident_id}
            )],
            already_read=[],
            minutes_since_the_onset=MinutesSinceTheOnset.READ,
            leads_weighed=weighed
        )

    return investigate


def _the_investigation_was_told(told: list[list[ThreadMessage]],
                                expected: list[ThreadMessage]) -> Assertion[Walked]:
    def assertion(dont_care_walked: Walked) -> bool:
        if told != [expected]:
            raise AssertionError(
                f"Expected the investigation to be told the {len(expected)} "
                f"lead(s) the thread holds, once, and it was told {told}."
            )

        return True

    return assertion


def _the_fix_was_told(told: list[list[ThreadMessage]],
                      expected: list[ThreadMessage]) -> Assertion[Walked]:
    def assertion(dont_care_walked: Walked) -> bool:
        if told != [expected]:
            raise AssertionError(
                f"Expected Code-Fix to be told the {len(expected)} lead(s) the "
                f"thread holds, once, and it was told {told}."
            )

        return True

    return assertion


def _the_fix_was_handed(handed: list[list[WhatArgusDid]],
                        expected: list[WhatArgusDid]) -> Assertion[Walked]:
    def assertion(dont_care_walked: Walked) -> bool:
        if handed != [expected]:
            raise AssertionError(
                f"Expected Code-Fix to be handed the {len(expected)} action(s) the "
                f"record holds, once, and it was handed {handed}."
            )

        return True

    return assertion


def _the_weighings_kept_were(kept: list[ThreadMessage],
                             expected: list[ThreadMessage]) -> Assertion[Walked]:
    def assertion(dont_care_walked: Walked) -> bool:
        if kept != expected:
            raise AssertionError(
                f"Expected the {len(expected)} weighing(s) the investigation "
                f"returned to be kept, and what was kept was {kept}."
            )

        return True

    return assertion


def _a_fix_channel_whose_question_is_traced(asked: list[str],
                                            reached: list[bool]) -> ports.ProposeFix:
    """Code-Fix that asks the question it was handed, and notes whether asking
    it reached the walk's own."""
    def propose(dont_care_hypothesis: Hypothesis | None,
                dont_care_incident_id: str,
                *,
                service: str,
                still_wanted: StillWanted,
                leads: Leads,
                done: Sequence[WhatArgusDid],
                deployed: RevisionThatRan | None,
                claimed: FixClaimed,
                claim: ClaimFix) -> ProposedFix:
        before = len(asked)
        still_wanted()
        reached.append(len(asked) > before)

        return ProposedFix(pull_request=None, explanation=None)

    return propose


def _a_fix_channel_noting_what_it_was_told(told: list[list[ThreadMessage]]
                                           ) -> ports.ProposeFix:
    """Code-Fix that asks what people told the incident, and notes the
    answer."""
    def propose(dont_care_hypothesis: Hypothesis | None,
                dont_care_incident_id: str,
                *,
                service: str,
                still_wanted: StillWanted,
                leads: Leads,
                done: Sequence[WhatArgusDid],
                deployed: RevisionThatRan | None,
                claimed: FixClaimed,
                claim: ClaimFix) -> ProposedFix:
        told.append(leads())

        return ProposedFix(pull_request=None, explanation=None)

    return propose


def _a_fix_channel_that_met_a_newer_claim() -> ports.ProposeFix:
    """Code-Fix stopped by a fix claim this release cannot read."""
    def propose(dont_care_hypothesis: Hypothesis | None,
                dont_care_incident_id: str,
                *,
                service: str,
                still_wanted: StillWanted,
                leads: Leads,
                done: Sequence[WhatArgusDid],
                deployed: RevisionThatRan | None,
                claimed: FixClaimed,
                claim: ClaimFix) -> ProposedFix:
        raise NewerShape("shape 2 of [fix-claim], and this reader knows up to 1")

    return propose


def _a_fix_channel_noting_what_argus_did(handed: list[list[WhatArgusDid]]
                                         ) -> ports.ProposeFix:
    """Code-Fix that notes what it was told Argus did."""
    def propose(dont_care_hypothesis: Hypothesis | None,
                dont_care_incident_id: str,
                *,
                service: str,
                still_wanted: StillWanted,
                leads: Leads,
                done: Sequence[WhatArgusDid],
                deployed: RevisionThatRan | None,
                claimed: FixClaimed,
                claim: ClaimFix) -> ProposedFix:
        handed.append(list(done))

        return ProposedFix(pull_request=None, explanation=None)

    return propose


def _the_question_reached_the_walk(reached: list[bool]) -> Assertion[Walked]:
    def assertion(dont_care_walked: Walked) -> bool:
        if reached != [True]:
            raise AssertionError(
                f"Expected the agent's question to be the walk's own, asked once, "
                f"and what it reached was {reached} - so a person saying stop "
                f"would not be heard until the step ended."
            )

        return True

    return assertion


def _the_last_thing_that_happened_was(happened: list[str], expected: str) -> Assertion[Walked]:
    def assertion(dont_care_walked: Walked) -> bool:
        if not happened or happened[-1] != expected:
            raise AssertionError(f"Expected [{expected}] to happen last, got {happened}.")

        return True

    return assertion
