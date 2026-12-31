"""What one round of investigation leaves behind, which is its work and its
account of it - never a status.

Where the incident stands is derived from these returns one place further out,
by `status_after`, and tested there. A node asserting a status here would be
asserting a decision it no longer makes.

A cause was named is the whole admission test. Confidence used to gate it, and
that was the wrong question: the action is taken alone, confirmed against the
service and put back when it does not help, so an unsure answer is a reason to
try it and see.

The round also reads the flag provider, which the proposal node used to do. It
has to: what memory compares, and what the walk skips, is the action a
candidate would be answered with - and that question cannot be asked before the
history is in hand. So the cases about reading it are here, beside the ones
about what is done with what it said.

It reads the service register in the same breath and for a related reason: what
the gate has to decide about an action addressed somewhere other than the
alerting service is whether that somewhere is the organisation's own, and a gate
that asked a document store for itself would be one whose answer depended on the
store being reachable at the instant it asked.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import TypedDict, Unpack, cast
from unittest.mock import MagicMock, create_autospec

import investigation_agent
import pytest
from argus_testkit import (
    Assertion,
    Kept,
    Scenario,
    all_of,
    calling,
    one_record_was_logged,
)
from conversation_contract import Standing, ThreadMessage, Weighing
from core import parse_iso, to_iso
from core.models import Alert, IncidentStatus
from evidence_contract import (
    DeploymentChanges,
    FileRead,
    FileStatus,
    FlagChange,
    FlagHistory,
    Ownership,
    RecordedFlagChange,
    RecordedPlacement,
    ServiceDependency,
    ServiceScaling,
    Side,
)
from incident_events import (
    Actor,
    AlarmDisproven,
    CandidatesReordered,
    FlagChangesRetrieved,
    IncidentEvent,
    Publisher,
    RecalledIncident,
    RetrievalUnanswered,
    SimilarIncidentsRecalled,
)
from incident_memory import RememberedIncident, what_it_looked_like
from incident_record import IsStillWanted
from investigation_contract import (
    Disproof,
    EstablishedOnset,
    FailureMode,
    HowTheMinuteIsKnown,
    Hypothesis,
    MinutesSinceTheOnset,
    Reading,
    RetrievalChannel,
)
from mitigation_contract import ActionIdentity, Attempt, Verdict, WhatWasTried
from orchestrator.walk import ports
from orchestrator.walk.choosing import nothing_left_to_try
from orchestrator.walk.deltas import Narration, StateDelta
from orchestrator.walk.investigating import investigator_node, route_after_investigation
from orchestrator.walk.routes import ESCALATED_ROUTE, FIXING_ROUTE, MITIGATING_ROUTE
from orchestrator.walk.state import (
    Disproven,
    IncidentState,
    NothingWorthTrying,
    RoundEvidence,
    WhatWasLearnt,
)

from orchestrator_test.framework.assertions import (
    assert_that,
    the_agents_invoked_were,
    the_result_at,
    the_result_is,
    the_route_is,
)
from orchestrator_test.framework.builders import (
    a_candidate_blaming,
    a_corruption_blamed_on,
    a_deployment,
    a_determined_hypothesis,
    a_divergence_blamed_on,
    a_lead,
    a_leak_blamed_on,
    a_placement,
    an_accelerator_blamed_on,
    an_identity,
    an_incident_state,
    an_undetermined_hypothesis,
    discarding,
    holding_to_a_card,
    restarting,
    reverting,
    rolling_back,
)

SOME_FLAG = "monthly-spend-feature"
ANOTHER_FLAG = "legacy-checkout-fallback"
SOME_SERVICE = "kuki-service"
DONT_CARE_MOMENT = "2026-08-20T11:05:00Z"
SOME_CEILING = 5

# Every flag these cases name, recorded as having moved. Fixed rather than
# varied per case: a candidate blaming a flag the provider never recorded is
# answered by no action at all, and a case about the order of two candidates
# would quietly become a case about neither of them being answerable.
WHAT_THE_PROVIDER_RECORDED: list[RecordedFlagChange] = [
    FlagChange(flag=SOME_FLAG, enabled=True, occurred_at=parse_iso(DONT_CARE_MOMENT)),
    FlagChange(flag=ANOTHER_FLAG, enabled=True, occurred_at=parse_iso(DONT_CARE_MOMENT))
]

# The window the provider was read over, as the read says it.
SOME_HISTORY_START = datetime(2026, 8, 20, 10, 35, tzinfo=UTC)
SOME_HISTORY_END = datetime(2026, 8, 20, 11, 5, tzinfo=UTC)

# What the register says the alerting service calls. Non-empty for the reason
# the flag history above is: an empty register is what an unreadable one looks
# like, so a fixture answering nothing would make every case here indexes
# indistinguishable from the one case about the register failing.
WHAT_THE_REGISTER_LISTS = [
    ServiceDependency(
        name="kuki-pricing",
        purpose="quotes the price shown on the account page",
        host="pricing.io-internal.svc",
        owner="platform",
        ownership=Ownership.INTERNAL
    )
]

A_DISPROOF = Disproof(
    signals_judged=("error_rate", "p95_ms"),
    earliest_minute=datetime(2026, 10, 3, 9, 0, tzinfo=UTC),
    latest_minute=datetime(2026, 10, 3, 9, 29, tzinfo=UTC),
    minutes_judged=30
)

# What the platform's history holds around the onset. Non-empty for the reason
# the two above are: an empty history is what an unreadable one would look like
# carried forward, and a case about carrying it could not tell the two apart.
WHAT_THE_PLATFORM_RECORDED = [a_deployment()]

# What a source fails with when it cannot be reached. Named because the error is
# carried onto the page, and it is how a case tells which source a line about an
# unanswered retrieval is about.
FLAG_PROVIDER_UNREACHABLE = "The Feature Flag provider could not be reached."
PLATFORM_UNREACHABLE = "The deployment platform could not be reached."
REGISTER_UNREACHABLE = "The service register could not be reached."


@pytest.fixture
def investigate() -> MagicMock:
    return cast(MagicMock, create_autospec(ports.Investigate, instance=True))


@pytest.fixture
def record_hypothesis() -> MagicMock:
    return cast(MagicMock, create_autospec(ports.RecordHypothesis, instance=True))


@pytest.fixture
def record_weighing() -> MagicMock:
    return cast(MagicMock, create_autospec(ports.RecordWeighing, instance=True))


@pytest.fixture
def fetch_flag_changes() -> MagicMock:
    return _a_provider_that_answers()


@pytest.fixture
def fetch_dependencies() -> MagicMock:
    return _a_register_that_answers()


@pytest.fixture
def fetch_deployments() -> MagicMock:
    return _a_platform_that_answers()


@pytest.mark.unit
def test_investigator_node_offers_the_cause_it_named_as_the_one_to_try(
    investigate: MagicMock, record_hypothesis: MagicMock
) -> None:
    an_investigating_incident = _an_investigating_incident()
    some_hypothesis = a_determined_hypothesis(an_investigating_incident.incident_id)

    Scenario() \
        .given(
            calling(lambda: _the_investigation_returned(investigate, some_hypothesis))
        ) \
        .when(
            lambda: investigator_node(an_investigating_incident, investigate=investigate,
                                      **_run_with(record_hypothesis=record_hypothesis))
        ) \
        .then(all_of(
            the_result_is(
                StateDelta(
                    hypothesis=some_hypothesis,
                    candidates=[some_hypothesis],
                    candidate_index=0,
                    flag_changes=WHAT_THE_PROVIDER_RECORDED,
                    deployments=WHAT_THE_PLATFORM_RECORDED,
                    dependencies=WHAT_THE_REGISTER_LISTS,
                    deployment_changes={},
                    already_read=[],
                    minutes_since_the_onset=MinutesSinceTheOnset.READ,
                    rounds=1,
                    attempts_handed=0,
                    candidates_formed=1,
                    ending=None,
                    narration=Narration(action="hypothesis formed")
                )
            ),
            assert_that(record_hypothesis).was_called_with(some_hypothesis)
        ))


@pytest.mark.unit
def test_what_is_known_of_the_incident_s_minutes_is_carried_to_the_gate(
    investigate: MagicMock
) -> None:
    # The gate decides whether an action on this incident could ever be confirmed,
    # and it holds the onset and never the window - so a fact measured where both
    # are has to travel. Carried like the flag history and the register beside it:
    # read once, in the round that read the evidence, and handed to the node that
    # acts on it.
    an_investigating_incident = _an_investigating_incident()
    some_hypothesis = a_determined_hypothesis(an_investigating_incident.incident_id)

    Scenario() \
        .given(
            calling(lambda: _the_investigation_said_of_the_minutes(
                investigate, MinutesSinceTheOnset.NONE_PUBLISHED,
                some_hypothesis
            ))
        ) \
        .when(
            lambda: investigator_node(an_investigating_incident, investigate=investigate,
                                      **_run_with())
        ) \
        .then(
            the_result_is(
                StateDelta(
                    hypothesis=some_hypothesis,
                    candidates=[some_hypothesis],
                    candidate_index=0,
                    flag_changes=WHAT_THE_PROVIDER_RECORDED,
                    deployments=WHAT_THE_PLATFORM_RECORDED,
                    dependencies=WHAT_THE_REGISTER_LISTS,
                    deployment_changes={},
                    already_read=[],
                    minutes_since_the_onset=MinutesSinceTheOnset.NONE_PUBLISHED,
                    rounds=1,
                    attempts_handed=0,
                    candidates_formed=1,
                    ending=None,
                    narration=Narration(action="hypothesis formed")
                )
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize("minutes", list(MinutesSinceTheOnset))
def test_both_histories_are_asked_from_the_minute_the_incident_is_dated_from(
    minutes: MinutesSinceTheOnset,
    investigate: MagicMock,
    fetch_flag_changes: MagicMock
) -> None:
    # The change an incident began with lies before that minute however long ago it was,
    # and a mode that names the damage is answered by undoing whichever of the two
    # changes sits there. Whether the service was heard from since moves neither.
    an_onset = datetime(2026, 9, 22, 14, 0, tzinfo=UTC)
    fetch_deployments = _a_platform_that_answers()
    an_incident = _an_investigating_incident()

    Scenario() \
        .given(
            calling(lambda: _the_investigation_dated_the_incident(
                investigate,
                EstablishedOnset(minute=an_onset, how_known=HowTheMinuteIsKnown.MEASURED),
                a_determined_hypothesis(an_incident.incident_id),
                minutes=minutes
            ))
        ) \
        .when(
            lambda: investigator_node(an_incident, investigate=investigate,
                                      **_run_with(fetch_flag_changes=fetch_flag_changes,
                                                  fetch_deployments=fetch_deployments))
        ) \
        .then(all_of(
            assert_that(fetch_flag_changes).was_called_with(service=SOME_SERVICE,
                                                            onset=an_onset),
            assert_that(fetch_deployments).was_called_with(service=SOME_SERVICE,
                                                           onset=an_onset)
        ))


@pytest.mark.unit
def test_a_later_round_asks_both_histories_from_the_onset_the_investigation_hands_back(
    investigate: MagicMock, fetch_flag_changes: MagicMock
) -> None:
    # The investigation is handed the first round's and says which one stands: a minute
    # that only stood in for metrics nobody could read gives way to one it measured.
    the_first_round_s = datetime(2026, 9, 22, 14, 0, tzinfo=UTC)
    fetch_deployments = _a_platform_that_answers()
    an_incident = _an_investigating_incident().model_copy(update={"history": WhatWasLearnt(
        onset=EstablishedOnset(minute=the_first_round_s,
                               how_known=HowTheMinuteIsKnown.THE_METRICS_WENT_UNREAD)
    )})
    the_one_that_stands = the_first_round_s - timedelta(minutes=20)

    Scenario() \
        .given(
            calling(lambda: _the_investigation_dated_the_incident(
                investigate,
                EstablishedOnset(minute=the_one_that_stands,
                                 how_known=HowTheMinuteIsKnown.MEASURED),
                a_determined_hypothesis(an_incident.incident_id)
            ))
        ) \
        .when(
            lambda: investigator_node(an_incident, investigate=investigate,
                                      **_run_with(fetch_flag_changes=fetch_flag_changes,
                                                  fetch_deployments=fetch_deployments))
        ) \
        .then(all_of(
            assert_that(fetch_flag_changes).was_called_with(service=SOME_SERVICE,
                                                            onset=the_one_that_stands),
            assert_that(fetch_deployments).was_called_with(service=SOME_SERVICE,
                                                           onset=the_one_that_stands)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("stated", [datetime(2026, 9, 22, 14, 10, tzinfo=UTC), None],
                         ids=["the-alert-states-one", "nothing-dates-it"])
def test_a_round_that_dated_nothing_asks_both_histories_from_the_onset_the_alert_states(
    stated: datetime | None,
    investigate: MagicMock,
    fetch_flag_changes: MagicMock
) -> None:
    # A round stopped before it dated anything, as where the metrics could not be read.
    # A weekly check's own word for when the fault began is then all there is, and from
    # the present the histories reach nothing that old.
    fetch_deployments = _a_platform_that_answers()
    an_incident = an_incident_state(
        Alert(service=SOME_SERVICE, alert_name="SpendTotalsDoNotReconcile",
              stated_onset=stated),
        IncidentStatus.INVESTIGATING
    )

    Scenario() \
        .given(
            calling(lambda: _the_investigation_said_of_the_minutes(
                investigate, MinutesSinceTheOnset.NOT_READ,
                a_determined_hypothesis(an_incident.incident_id)
            ))
        ) \
        .when(
            lambda: investigator_node(an_incident, investigate=investigate,
                                      **_run_with(fetch_flag_changes=fetch_flag_changes,
                                                  fetch_deployments=fetch_deployments))
        ) \
        .then(all_of(
            assert_that(fetch_flag_changes).was_called_with(service=SOME_SERVICE, onset=stated),
            assert_that(fetch_deployments).was_called_with(service=SOME_SERVICE, onset=stated)
        ))


@pytest.mark.unit
def test_a_doubtful_cause_is_still_offered_as_the_one_to_try(investigate: MagicMock) -> None:
    # A cause was named, and that is the whole admission test for a reversible
    # mitigation. The ambiguous incident, where the model splits its confidence
    # across two explanations, is exactly the one this used to abandon and the
    # walk exists to work through.
    an_investigating_incident = _an_investigating_incident()
    some_doubtful_confidence = 0.4
    a_doubtful_hypothesis = a_determined_hypothesis(
        an_investigating_incident.incident_id, some_doubtful_confidence
    )

    Scenario() \
        .given(
            calling(lambda: _the_investigation_returned(investigate,
                                                        a_doubtful_hypothesis))
        ) \
        .when(
            lambda: investigator_node(an_investigating_incident, investigate=investigate,
                                      **_run_with())
        ) \
        .then(all_of(
            the_result_at("hypothesis", a_doubtful_hypothesis),
            the_result_at("ending", None)
        ))


@pytest.mark.unit
def test_investigator_node_reports_a_round_that_named_no_cause_at_all(
    investigate: MagicMock, record_hypothesis: MagicMock
) -> None:
    # The loop reached the end of what it could read and named nothing. The
    # timeline has to say *that*, not "hypothesis formed" - a human picking
    # the incident up needs to know whether to look for more evidence or to
    # doubt the one on file.
    #
    # `NothingWorthTrying` is the ending that carries it: it is what tells this
    # round apart from a walk that has worked through everything it was offered,
    # since the two leave the same candidate list behind.
    an_investigating_incident = _an_investigating_incident()
    a_hypothesis_with_no_cause = an_undetermined_hypothesis(
        an_investigating_incident.incident_id
    )

    Scenario() \
        .given(
            calling(lambda: _the_investigation_returned(investigate,
                                                        a_hypothesis_with_no_cause))
        ) \
        .when(
            lambda: investigator_node(an_investigating_incident, investigate=investigate,
                                      **_run_with(record_hypothesis=record_hypothesis))
        ) \
        .then(all_of(
            the_result_is(
                StateDelta(
                    hypothesis=a_hypothesis_with_no_cause,
                    candidates=[a_hypothesis_with_no_cause],
                    candidate_index=0,
                    flag_changes=WHAT_THE_PROVIDER_RECORDED,
                    deployments=WHAT_THE_PLATFORM_RECORDED,
                    dependencies=WHAT_THE_REGISTER_LISTS,
                    deployment_changes={},
                    already_read=[],
                    minutes_since_the_onset=MinutesSinceTheOnset.READ,
                    rounds=1,
                    attempts_handed=0,
                    candidates_formed=1,
                    ending=NothingWorthTrying(),
                    narration=Narration(action="insufficient evidence")
                )
            ),
            assert_that(record_hypothesis).was_called_with(a_hypothesis_with_no_cause)
        ))


@pytest.mark.unit
def test_a_round_that_disproved_the_alarm_carries_the_window_that_did_it(
    investigate: MagicMock, record_hypothesis: MagicMock
) -> None:
    # The round that found there was nothing to investigate, and the one thing
    # it leaves behind. The disproof travels with its own evidence because
    # nothing later in the walk or after it can check the claim - no recovery
    # confirms it and no next poll contradicts it.
    #
    # No hypothesis and no candidate, though the findings carried one. A
    # candidate is an explanation of a fault, and what this round established is
    # that there was no fault - so a row offering one would be the record
    # naming something to doubt where there is nothing to act on.
    #
    # The round is still counted. It happened and it read the metrics, and a
    # count that skipped it would make the only thing this walk did invisible to
    # anything totalling what Argus spent.
    an_investigating_incident = _an_investigating_incident()
    a_hypothesis_nobody_will_use = an_undetermined_hypothesis(
        an_investigating_incident.incident_id
    )

    Scenario() \
        .given(
            calling(lambda: _the_investigation_disproved_the_alarm(
                investigate, a_hypothesis_nobody_will_use
            ))
        ) \
        .when(
            lambda: investigator_node(an_investigating_incident, investigate=investigate,
                                      **_run_with(record_hypothesis=record_hypothesis))
        ) \
        .then(all_of(
            the_result_is(
                StateDelta(
                    ending=Disproven(disproof=A_DISPROOF),
                    rounds=1,
                    narration=Narration(
                        action="the alarm's own claim was not in the window"
                    )
                )
            ),
            _nothing_was_recorded(record_hypothesis)
        ))


@pytest.mark.unit
def test_a_disproved_alarm_reads_no_channel_and_searches_no_memory(
    investigate: MagicMock, fetch_flag_changes: MagicMock, fetch_dependencies: MagicMock
) -> None:
    # What the short-circuit is for. Every read this round would otherwise make
    # asks what changed around a fault that did not happen, and memory would be
    # searched for earlier incidents resembling a service that was well - so the
    # round that establishes there is nothing to investigate must not go on
    # investigating.
    #
    # Asserted as the collaborators not having been reached rather than as the
    # delta being small, because a delta can be small for the wrong reason: a
    # node that read all three and then discarded the answers would satisfy the
    # case above and none of this one.
    an_investigating_incident = _an_investigating_incident()
    published: Kept[IncidentEvent] = Kept()

    Scenario() \
        .given(
            calling(lambda: _the_investigation_disproved_the_alarm(
                investigate,
                an_undetermined_hypothesis(an_investigating_incident.incident_id)
            ))
        ) \
        .when(
            lambda: investigator_node(an_investigating_incident, investigate=investigate,
                                      **_run_with(fetch_flag_changes=fetch_flag_changes,
                                                  fetch_dependencies=fetch_dependencies,
                                                  publisher=published.take))
        ) \
        .then(all_of(
            _no_channel_was_read(fetch_flag_changes, fetch_dependencies),
            _the_disproof_published_names(A_DISPROOF, published)
        ))


@pytest.mark.unit
def test_a_stopped_investigation_records_nothing_and_reads_nothing(
    investigate: MagicMock, record_hypothesis: MagicMock,
    fetch_flag_changes: MagicMock, fetch_dependencies: MagicMock
) -> None:
    # Stopped because the incident is no longer wanted. Every read and every
    # record below would be work on an incident nobody wants, so the node hands
    # back nothing at all and the walk's own check routes it out.
    an_investigating_incident = _an_investigating_incident()

    Scenario() \
        .given(
            calling(lambda: _the_investigation_was_stopped(
                investigate,
                an_undetermined_hypothesis(an_investigating_incident.incident_id)
            ))
        ) \
        .when(
            lambda: investigator_node(an_investigating_incident, investigate=investigate,
                                      **_run_with(record_hypothesis=record_hypothesis,
                                                  fetch_flag_changes=fetch_flag_changes,
                                                  fetch_dependencies=fetch_dependencies))
        ) \
        .then(all_of(
            the_result_is(StateDelta()),
            _nothing_was_reached_after_the_stop(
                record_hypothesis, fetch_flag_changes, fetch_dependencies
            )
        ))


@pytest.mark.unit
def test_the_investigation_asks_whether_this_incident_is_still_wanted(
    investigate: MagicMock
) -> None:
    # The agent asks without knowing which incident it is working on, so the
    # node binds it: a question handed down about any other incident would
    # stop the wrong walk, or none.
    an_investigating_incident = _an_investigating_incident()
    asked: list[str] = []

    Scenario() \
        .given(
            calling(lambda: _the_investigation_returned(
                investigate,
                a_determined_hypothesis(an_investigating_incident.incident_id)
            ))
        ) \
        .when(
            lambda: investigator_node(an_investigating_incident, investigate=investigate,
                                      **_run_with(
                                          still_wanted=_a_question_recording_who_it_asks_about(
                                              asked
                                          )
                                      ))
        ) \
        .then(
            _the_question_handed_down_asks_about(
                investigate, asked, an_investigating_incident.incident_id
            )
        )


@pytest.mark.unit
def test_the_investigation_is_handed_what_people_told_this_incident(investigate: MagicMock) -> None:
    # Handed as a question rather than an answer, because a person can write
    # while the agent is reading - and bound here, because the agent asks it
    # without knowing which incident it is working on.
    an_investigating_incident = _an_investigating_incident()
    some_leads = [a_lead("the kuki flag was flipped at noon")]
    asked: list[str] = []

    Scenario() \
        .given(
            calling(lambda: _the_investigation_returned(
                investigate,
                a_determined_hypothesis(an_investigating_incident.incident_id)
            ))
        ) \
        .when(
            lambda: investigator_node(an_investigating_incident, investigate=investigate,
                                      **_run_with(
                                          leads_of=_a_thread_noting_who_it_is_asked_about(
                                              asked, some_leads
                                          )
                                      ))
        ) \
        .then(
            _the_leads_handed_down_are(
                some_leads, investigate, asked, an_investigating_incident.incident_id
            )
        )


@pytest.mark.unit
def test_every_lead_the_investigation_weighed_is_recorded(
    investigate: MagicMock, record_weighing: MagicMock
) -> None:
    # Kept by the walk, because the record is where everything after the
    # investigation reads a lead's standing from: a later round, Code-Fix, the
    # postmortem, and the person who wrote it, who is told it in the thread.
    an_investigating_incident = _an_investigating_incident()
    some_weighed = [
        a_lead("the kuki flag was flipped at noon",
               Weighing(standing=Standing.SUPPORTED, reason="the flag history agrees"),
               ts="1760000100.000200"),
        a_lead("it is the database again",
               Weighing(standing=Standing.REFUTED, reason="the database answered throughout"),
               ts="1760000200.000300")
    ]

    Scenario() \
        .given(
            calling(lambda: _the_investigation_weighed(
                investigate,
                some_weighed,
                a_determined_hypothesis(an_investigating_incident.incident_id)
            ))
        ) \
        .when(
            lambda: investigator_node(an_investigating_incident, investigate=investigate,
                                      **_run_with(record_weighing=record_weighing))
        ) \
        .then(_the_weighings_recorded_were(some_weighed, record_weighing))


@pytest.mark.unit
def test_a_disproved_alarm_leaves_the_walk_without_trying_a_mitigation() -> None:
    # The ending it reaches, and the one it must not: an incident with nothing
    # wrong with it has nothing to mitigate, so the route out of this node is the
    # one that leads to the write-up rather than to the proposal.
    Scenario() \
        .given(a_disproven_incident := _an_incident_in(IncidentStatus.DISPROVEN)) \
        .when(lambda: route_after_investigation(a_disproven_incident)) \
        .then(the_route_is(ESCALATED_ROUTE))


@pytest.mark.unit
def test_an_investigation_that_named_a_cause_is_routed_to_the_proposal() -> None:
    Scenario() \
        .given(a_mitigating_incident := _an_incident_in(IncidentStatus.MITIGATING)) \
        .when(lambda: route_after_investigation(a_mitigating_incident)) \
        .then(the_route_is(MITIGATING_ROUTE))


@pytest.mark.unit
def test_every_candidate_the_investigation_offered_is_recorded(
    investigate: MagicMock, record_hypothesis: MagicMock
) -> None:
    # The incident's record should say what was considered, not only what was
    # acted on. A runner-up that never reached the table is a finding a human
    # picking the incident up cannot see Argus ever having had.
    an_investigating_incident = _an_investigating_incident()
    incident_id = an_investigating_incident.incident_id
    some_doubtful_confidence = 0.4
    the_best_answer = a_determined_hypothesis(incident_id)
    a_runner_up = a_determined_hypothesis(incident_id, some_doubtful_confidence)

    Scenario() \
        .given(
            calling(lambda: _the_investigation_returned(investigate,
                                                        the_best_answer,
                                                        a_runner_up))
        ) \
        .when(
            lambda: investigator_node(an_investigating_incident, investigate=investigate,
                                      **_run_with(record_hypothesis=record_hypothesis))
        ) \
        .then(all_of(
            _every_candidate_was_recorded([the_best_answer, a_runner_up],
                                          record_hypothesis),
            the_result_at("candidates", [the_best_answer, a_runner_up]),
            the_result_at("candidate_index", 0),
            the_result_at("hypothesis", the_best_answer)))


@pytest.mark.unit
def test_a_resumed_investigation_is_told_what_was_read_and_what_failed(
    investigate: MagicMock
) -> None:
    # Both halves of what makes a second round worth paying for. Without what
    # was already read it cannot tell a fresh window from one it has seen;
    # without the attempts it re-answers the question that has already been
    # answered.
    a_window_already_read = Reading(channel=RetrievalChannel.LOGS,
                                    window_start=datetime(2026, 8, 20, 10, 30, tzinfo=UTC),
                                    window_end=datetime(2026, 8, 20, 11, 8, tzinfo=UTC))
    a_refuted_attempt = _an_attempt_to(reverting(SOME_FLAG))
    a_second_round = _an_investigating_incident().model_copy(
        update={"history": WhatWasLearnt(already_read=[a_window_already_read],
                                         attempts=[a_refuted_attempt])}
    )

    Scenario() \
        .given(
            calling(lambda: _the_investigation_returned(
                investigate, a_determined_hypothesis(a_second_round.incident_id)))
        ) \
        .when(
            lambda: investigator_node(a_second_round, investigate=investigate, **_run_with())
        ) \
        .then(all_of(
            _the_investigation_was_told("already_read", [a_window_already_read],
                                        investigate),
            _the_investigation_was_told("already_refuted", [a_refuted_attempt],
                                        investigate)))


@pytest.mark.unit
def test_a_round_keeps_how_many_attempts_it_was_handed(investigate: MagicMock) -> None:
    # What says, once this round's candidates are spent, whether anything was
    # refuted after it began - and so whether another round would be handed
    # anything this one was not.
    a_second_round = _an_investigating_incident().model_copy(
        update={"history": WhatWasLearnt(attempts=[_an_attempt_to(reverting(SOME_FLAG))])}
    )

    Scenario() \
        .given(
            calling(lambda: _the_investigation_returned(
                investigate, a_determined_hypothesis(a_second_round.incident_id)))
        ) \
        .when(
            lambda: investigator_node(a_second_round, investigate=investigate, **_run_with())
        ) \
        .then(
            _the_round_was_handed(1)
        )


@pytest.mark.unit
def test_a_later_round_is_handed_the_onset_the_first_round_established(
    investigate: MagicMock
) -> None:
    # An incident has one beginning. A later round reads a window Argus has since
    # acted on, so it is told when the incident began rather than left to find a
    # beginning among what the action left behind.
    some_onset = EstablishedOnset(minute=datetime(2026, 10, 13, 12, 16, tzinfo=UTC),
                                  how_known=HowTheMinuteIsKnown.MEASURED)
    a_second_round = _an_investigating_incident().model_copy(
        update={"history": WhatWasLearnt(onset=some_onset)}
    )

    Scenario() \
        .given(
            calling(lambda: _the_investigation_returned(
                investigate, a_determined_hypothesis(a_second_round.incident_id)))
        ) \
        .when(
            lambda: investigator_node(a_second_round, investigate=investigate, **_run_with())
        ) \
        .then(
            _the_investigation_was_told("established_onset", some_onset, investigate)
        )


@pytest.mark.unit
def test_the_round_that_dates_the_incident_keeps_its_onset(investigate: MagicMock) -> None:
    # What every later step is dated from: the next round is handed it, the gate
    # and the Mitigator judge by it, and a resumed walk asks whether the metrics
    # still reach back to it.
    some_onset = EstablishedOnset(minute=datetime(2026, 10, 13, 12, 16, tzinfo=UTC),
                                  how_known=HowTheMinuteIsKnown.MEASURED)
    an_investigating_incident = _an_investigating_incident()

    Scenario() \
        .given(
            calling(lambda: _the_investigation_dated_the_incident(
                investigate, some_onset,
                a_determined_hypothesis(an_investigating_incident.incident_id)))
        ) \
        .when(
            lambda: investigator_node(an_investigating_incident, investigate=investigate,
                                      **_run_with())
        ) \
        .then(
            the_result_at("onset", some_onset)
        )


@pytest.mark.unit
def test_a_round_blames_no_deploy_made_after_the_onset_it_found(
    investigate: MagicMock, fetch_deployments: MagicMock
) -> None:
    # The state holds no onset until this round returns, so its candidates are
    # judged by the one it just found. The deploy that changed the file the first
    # candidate blames went out after it, so no rollback answers that candidate,
    # and the rollback an earlier incident refuted is no reason to try it last.
    the_deploy = a_deployment()
    some_changed_file = "src/io_shop/purchase_ledger.py"
    what_the_deploy_changed = DeploymentChanges(
        sides=[Side(files=[FileRead(path=some_changed_file, status=FileStatus.MODIFIED)])],
        lists_every_file=True)
    an_onset_before_the_deploy = EstablishedOnset(
        minute=the_deploy.occurred_at - timedelta(minutes=10),
        how_known=HowTheMinuteIsKnown.MEASURED)
    an_investigating_incident = _an_investigating_incident()

    Scenario() \
        .given(
            calling(lambda: _the_investigation_dated_the_incident(
                investigate, an_onset_before_the_deploy,
                a_corruption_blamed_on(an_investigating_incident.incident_id, some_changed_file),
                a_candidate_blaming(an_investigating_incident.incident_id, ANOTHER_FLAG),
                deployment_changes={the_deploy.reference: what_the_deploy_changed}))
        ) \
        .when(
            lambda: investigator_node(an_investigating_incident, investigate=investigate,
                                      **_run_with(
                                          recall_similar=_an_earlier_incident_that_refuted(
                                              rolling_back(SOME_SERVICE),
                                              took_away=the_deploy.reference
                                          ),
                                          fetch_deployments=fetch_deployments
                                      ))
        ) \
        .then(_the_candidates_are_about([some_changed_file, ANOTHER_FLAG]))


@pytest.mark.unit
@pytest.mark.parametrize(("took_away", "the_order"), [
    (a_deployment().reference, [ANOTHER_FLAG, a_deployment().reference]),
    ("b" * 40, [a_deployment().reference, ANOTHER_FLAG])
], ids=["the revision that runs", "another revision"])
def test_a_rollback_refuted_before_is_tried_later_only_for_the_revision_it_took_away(
    investigate: MagicMock, fetch_deployments: MagicMock,
    took_away: str, the_order: list[str]
) -> None:
    # The newest deployment this round read is the one a rollback would take away.
    an_investigating_incident = _an_investigating_incident()

    Scenario() \
        .given(
            calling(lambda: _the_investigation_returned(
                investigate,
                a_corruption_blamed_on(an_investigating_incident.incident_id,
                                       a_deployment().reference),
                a_candidate_blaming(an_investigating_incident.incident_id, ANOTHER_FLAG)))
        ) \
        .when(
            lambda: investigator_node(an_investigating_incident, investigate=investigate,
                                      **_run_with(
                                          recall_similar=_an_earlier_incident_that_refuted(
                                              rolling_back(SOME_SERVICE), took_away=took_away
                                          ),
                                          fetch_deployments=fetch_deployments
                                      ))
        ) \
        .then(_the_candidates_are_about(the_order))


@pytest.mark.unit
def test_a_later_round_keeps_the_onset_the_investigation_hands_back(investigate: MagicMock) -> None:
    # Whether a later round may date the incident is the Investigator's to say: it is
    # handed the onset established and hands back the one that stands. Held to the first
    # round's here as well, a minute that only stood in for metrics nobody read would
    # outlive the read that dates the incident.
    the_first_rounds_onset = EstablishedOnset(
        minute=datetime(2026, 10, 13, 12, 41, tzinfo=UTC),
        how_known=HowTheMinuteIsKnown.THE_METRICS_WENT_UNREAD)
    the_onset_measured = EstablishedOnset(minute=datetime(2026, 10, 13, 12, 16, tzinfo=UTC),
                                          how_known=HowTheMinuteIsKnown.MEASURED)
    a_second_round = _an_investigating_incident().model_copy(
        update={"history": WhatWasLearnt(onset=the_first_rounds_onset)}
    )

    Scenario() \
        .given(
            calling(lambda: _the_investigation_dated_the_incident(
                investigate, the_onset_measured,
                a_determined_hypothesis(a_second_round.incident_id)))
        ) \
        .when(
            lambda: investigator_node(a_second_round, investigate=investigate, **_run_with())
        ) \
        .then(
            the_result_at("onset", the_onset_measured)
        )


@pytest.mark.unit
def test_a_later_round_handed_no_onset_back_keeps_the_one_it_had(investigate: MagicMock) -> None:
    some_onset = EstablishedOnset(minute=datetime(2026, 10, 13, 12, 16, tzinfo=UTC),
                                  how_known=HowTheMinuteIsKnown.MEASURED)
    a_second_round = _an_investigating_incident().model_copy(
        update={"history": WhatWasLearnt(onset=some_onset)}
    )

    Scenario() \
        .given(
            calling(lambda: _the_investigation_returned(
                investigate, a_determined_hypothesis(a_second_round.incident_id)))
        ) \
        .when(
            lambda: investigator_node(a_second_round, investigate=investigate, **_run_with())
        ) \
        .then(
            the_result_at("onset", some_onset)
        )


@pytest.mark.unit
def test_a_later_round_numbers_on_from_the_candidates_earlier_rounds_formed(
    investigate: MagicMock
) -> None:
    # A candidate is said by its number the moment it is formed, so a round is
    # told how many came before it - and leaves the count, its own added, for
    # the next round to number from. Its own list alone would restart at one.
    a_second_round = _an_investigating_incident().model_copy(
        update={"history": WhatWasLearnt(candidates_formed=2)}
    )

    Scenario() \
        .given(
            calling(lambda: _the_investigation_returned(
                investigate,
                a_determined_hypothesis(a_second_round.incident_id),
                a_determined_hypothesis(a_second_round.incident_id)))
        ) \
        .when(
            lambda: investigator_node(a_second_round, investigate=investigate, **_run_with())
        ) \
        .then(all_of(
            _the_investigation_was_told("earlier_candidates", 2, investigate),
            the_result_at("candidates_formed", 4)
        ))


@pytest.mark.unit
def test_a_later_round_does_not_act_on_an_explanation_already_refuted(
    investigate: MagicMock
) -> None:
    # A second investigation is told what was tried, and is free to conclude the
    # same thing anyway - being told does not oblige it to change its mind. What
    # it must not do is send the walk back to change the same flag a second
    # time, which would spend the round budget flipping one flag back and forth.
    #
    # The round has spent its list rather than found nothing: it named a cause,
    # and the walk has already answered it. So it leaves no candidate under test
    # and does not report nothing worth trying - the fact that sends a round
    # naming no cause to a human, where this one goes on to a fix.
    a_round_after_that_flag_was_tried = _an_investigating_incident().model_copy(
        update={"history": WhatWasLearnt(attempts=[_an_attempt_to(reverting(SOME_FLAG))])}
    )
    the_same_explanation_again = a_candidate_blaming(
        a_round_after_that_flag_was_tried.incident_id, SOME_FLAG
    )

    Scenario() \
        .given(
            calling(lambda: _the_investigation_returned(investigate,
                                                        the_same_explanation_again))
        ) \
        .when(
            lambda: investigator_node(a_round_after_that_flag_was_tried, investigate=investigate,
                                      **_run_with())
        ) \
        .then(_the_round_spent_the_list())


@pytest.mark.unit
def test_a_round_whose_every_cause_was_tried_hands_on_the_best_of_them(
    investigate: MagicMock
) -> None:
    # The cause Code-Fix is asked to fix, and what the incident is remembered by.
    a_round_after_both_were_tried = _an_investigating_incident().model_copy(
        update={"history": WhatWasLearnt(attempts=[_an_attempt_to(reverting(SOME_FLAG)),
                                                   _an_attempt_to(reverting(ANOTHER_FLAG))])}
    )
    the_best_answer = a_candidate_blaming(a_round_after_both_were_tried.incident_id, SOME_FLAG)
    the_one_behind_it = a_candidate_blaming(a_round_after_both_were_tried.incident_id,
                                            ANOTHER_FLAG)

    Scenario() \
        .given(
            calling(lambda: _the_investigation_returned(
                investigate, the_best_answer, the_one_behind_it
            ))
        ) \
        .when(
            lambda: investigator_node(a_round_after_both_were_tried, investigate=investigate,
                                      **_run_with())
        ) \
        .then(all_of(
            _the_round_spent_the_list(),
            the_result_at("hypothesis", the_best_answer)
        ))


@pytest.mark.unit
def test_a_later_round_does_not_restart_a_service_it_already_restarted(
    investigate: MagicMock
) -> None:
    # The same guard, for the kind of action it never used to cover. A leak is
    # described in fresh prose every round, so comparing the candidates found
    # nothing alike and the walk would restart one service once per candidate.
    a_round_after_the_restart = _an_investigating_incident().model_copy(
        update={"history": WhatWasLearnt(attempts=[_an_attempt_to(restarting(SOME_SERVICE))])}
    )
    the_same_leak_in_other_words = a_leak_blamed_on(
        a_round_after_the_restart.incident_id, "unbounded cache growth"
    )

    Scenario() \
        .given(
            calling(lambda: _the_investigation_returned(investigate,
                                                        the_same_leak_in_other_words))
        ) \
        .when(
            lambda: investigator_node(a_round_after_the_restart, investigate=investigate,
                                      **_run_with())
        ) \
        .then(_the_round_spent_the_list())


@pytest.mark.unit
def test_a_later_round_does_not_restart_a_dependency_it_restarted_under_another_spelling(
    investigate: MagicMock
) -> None:
    # Named this time by its host. The register this round read says it is the one that was
    # restarted, and restarting it again would answer nothing.
    [the_dependency] = WHAT_THE_REGISTER_LISTS
    a_round_after_the_restart = _an_investigating_incident().model_copy(
        update={"history": WhatWasLearnt(
            attempts=[_an_attempt_to(restarting(the_dependency.name))]
        )}
    )
    the_same_one_by_its_host = a_determined_hypothesis(
        a_round_after_the_restart.incident_id,
        failure_mode=FailureMode.INTERNAL_DEPENDENCY_FAILURE
    ).model_copy(update={"faulting_service": the_dependency.host})

    Scenario() \
        .given(
            calling(lambda: _the_investigation_returned(investigate, the_same_one_by_its_host))
        ) \
        .when(
            lambda: investigator_node(a_round_after_the_restart, investigate=investigate,
                                      **_run_with())
        ) \
        .then(_the_round_spent_the_list())


@pytest.mark.unit
def test_a_round_that_spent_the_list_says_so_in_the_walks_words(investigate: MagicMock) -> None:
    # The move it leads to is the one the walk makes when it runs out of
    # candidates, for the same reason, so it is said in the same words. Said as
    # "hypothesis formed", it reached the timeline, Slack and the postmortem as
    # the reason the incident went to a human.
    the_attempts = [_an_attempt_to(reverting(SOME_FLAG))]
    a_round_after_that_flag_was_tried = _an_investigating_incident().model_copy(
        update={"history": WhatWasLearnt(attempts=the_attempts)}
    )

    Scenario() \
        .given(
            calling(lambda: _the_investigation_returned(
                investigate,
                a_candidate_blaming(a_round_after_that_flag_was_tried.incident_id,
                                    SOME_FLAG)))
        ) \
        .when(
            lambda: investigator_node(a_round_after_that_flag_was_tried, investigate=investigate,
                                      **_run_with())
        ) \
        .then(the_result_at("narration", nothing_left_to_try(the_attempts)))


@pytest.mark.unit
def test_an_investigation_that_spent_the_list_goes_on_to_a_fix() -> None:
    Scenario() \
        .given(a_fixing_incident := _an_incident_in(IncidentStatus.FIXING)) \
        .when(lambda: route_after_investigation(a_fixing_incident)) \
        .then(the_route_is(FIXING_ROUTE))


@pytest.mark.unit
def test_an_investigation_that_named_none_reaches_a_human() -> None:
    Scenario() \
        .given(an_escalated_incident := _an_incident_in(IncidentStatus.ESCALATED)) \
        .when(lambda: route_after_investigation(an_escalated_incident)) \
        .then(the_route_is(ESCALATED_ROUTE))


@pytest.mark.unit
def test_an_action_an_earlier_incident_refuted_is_tried_last(investigate: MagicMock) -> None:
    # The one thing memory is allowed to do to a walk. The model believed the
    # first candidate more, and an earlier incident says taking that action did
    # not help - which is evidence the model had no way to weigh, because it is
    # not about this incident at all.
    an_investigating_incident = _an_investigating_incident()

    Scenario() \
        .given(
            calling(lambda: _the_investigation_returned(
                investigate,
                a_candidate_blaming(an_investigating_incident.incident_id, SOME_FLAG),
                a_candidate_blaming(an_investigating_incident.incident_id,
                                    ANOTHER_FLAG)
            ))
        ) \
        .when(
            lambda: investigator_node(an_investigating_incident, investigate=investigate,
                                      **_run_with(
                                          recall_similar=_an_earlier_incident_that_refuted(
                                              reverting(SOME_FLAG)
                                          )
                                      ))
        ) \
        .then(_the_candidates_are_about([ANOTHER_FLAG, SOME_FLAG]))


@pytest.mark.unit
def test_a_flag_an_earlier_incident_switched_the_other_way_keeps_its_place(
    investigate: MagicMock
) -> None:
    # Switching it on did not help then, and what this incident asks for is switching it off.
    an_investigating_incident = _an_investigating_incident()

    Scenario() \
        .given(
            calling(lambda: _the_investigation_returned(
                investigate,
                a_candidate_blaming(an_investigating_incident.incident_id, SOME_FLAG),
                a_candidate_blaming(an_investigating_incident.incident_id, ANOTHER_FLAG)
            ))
        ) \
        .when(
            lambda: investigator_node(an_investigating_incident, investigate=investigate,
                                      **_run_with(
                                          recall_similar=_an_earlier_incident_that_refuted(
                                              reverting(SOME_FLAG), switched_on=True
                                          )
                                      ))
        ) \
        .then(_the_candidates_are_about([SOME_FLAG, ANOTHER_FLAG]))


@pytest.mark.unit
def test_a_restart_an_earlier_incident_refuted_demotes_a_leak_worded_otherwise(
    investigate: MagicMock
) -> None:
    # What the identity bought across incidents. Two incidents describe one
    # leak in two sets of words, and a restart addressed to the alert's service
    # is the same experiment in both - which the record could not say while it
    # kept the model's prose as the thing it was found by.
    an_investigating_incident = _an_investigating_incident()
    the_leak_nobody_worded_the_same_way = "kuki-service resident set climbing"

    Scenario() \
        .given(
            calling(lambda: _the_investigation_returned(
                investigate,
                a_leak_blamed_on(an_investigating_incident.incident_id,
                                 the_leak_nobody_worded_the_same_way),
                a_candidate_blaming(an_investigating_incident.incident_id,
                                    ANOTHER_FLAG)
            ))
        ) \
        .when(
            lambda: investigator_node(an_investigating_incident, investigate=investigate,
                                      **_run_with(
                                          recall_similar=_an_earlier_incident_that_refuted(
                                              restarting(SOME_SERVICE)
                                          )
                                      ))
        ) \
        .then(_the_candidates_are_about([ANOTHER_FLAG,
                                         the_leak_nobody_worded_the_same_way]))


@pytest.mark.unit
def test_a_discard_an_earlier_incident_refuted_demotes_a_divergence_worded_otherwise(
    investigate: MagicMock
) -> None:
    # The same thing the restart case says, for the cause whose action this
    # round has to supply the address of. Two incidents describe one stale
    # cache in two sets of words, and discarding the entries the alert named is
    # the same experiment in both - which this round can only say while it is
    # still handing those keys down. Stop handing them down and the candidate
    # is answered by nothing, memory recognises nothing, and the walk starts on
    # an experiment an earlier incident already ran and refuted.
    a_diverging_incident = _a_diverging_incident()
    the_divergence_nobody_worded_the_same_way = "monthly spend totals read low"

    Scenario() \
        .given(
            calling(lambda: _the_investigation_returned(
                investigate,
                a_divergence_blamed_on(a_diverging_incident.incident_id,
                                       the_divergence_nobody_worded_the_same_way),
                a_candidate_blaming(a_diverging_incident.incident_id, ANOTHER_FLAG)
            ))
        ) \
        .when(
            lambda: investigator_node(a_diverging_incident, investigate=investigate,
                                      **_run_with(
                                          recall_similar=_an_earlier_incident_that_refuted(
                                              discarding(SOME_SERVICE)
                                          )
                                      ))
        ) \
        .then(_the_candidates_are_about(
            [ANOTHER_FLAG, the_divergence_nobody_worded_the_same_way]))


@pytest.mark.unit
@pytest.mark.parametrize("the_mode_nothing_answers", [
    FailureMode.UPSTREAM_DEPENDENCY_FAILURE,
    FailureMode.MONITORING_CONFIGURATION_DRIFT
], ids=["upstream", "drift"])
def test_an_action_refuted_before_is_still_tried_before_a_mode_argus_takes_nothing_for(
    the_mode_nothing_answers: FailureMode,
    investigate: MagicMock
) -> None:
    # The gate ends the trying at such a candidate. With the refuted action moved
    # behind it, the incident would be handed over with nothing tried, on the
    # strength of a different incident's result.
    an_investigating_incident = _an_investigating_incident()
    dont_care_what_is_blamed = "api.io-pay.example"
    published: Kept[IncidentEvent] = Kept()

    Scenario() \
        .given(
            calling(lambda: _the_investigation_returned(
                investigate,
                a_candidate_blaming(an_investigating_incident.incident_id, SOME_FLAG),
                a_determined_hypothesis(
                    an_investigating_incident.incident_id,
                    failure_mode=the_mode_nothing_answers
                ).model_copy(update={"subject": dont_care_what_is_blamed})
            ))
        ) \
        .when(
            lambda: investigator_node(an_investigating_incident, investigate=investigate,
                                      **_run_with(
                                          recall_similar=_an_earlier_incident_that_refuted(
                                              reverting(SOME_FLAG)
                                          ),
                                          publisher=published.take
                                      ))
        ) \
        .then(all_of(
            _the_candidates_are_about([SOME_FLAG, dont_care_what_is_blamed]),
            _no_reordering_was_said(published)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("replicas_wanted", [SOME_CEILING - 1, SOME_CEILING],
                         ids=["with room", "at its ceiling"])
def test_an_action_refuted_before_goes_behind_a_scale_out_only_where_there_is_room_for_it(
    replicas_wanted: int, investigate: MagicMock
) -> None:
    # The gate refuses a scale-out at the autoscaler's ceiling and tries nothing after
    # it. With the refuted action moved behind it, the incident would be handed over with
    # nothing tried, on the strength of a different incident's result.
    an_investigating_incident = _an_investigating_incident()
    some_shortfall = "requests are outrunning the replicas"
    what_scales = _a_service_scaled(replicas_wanted=replicas_wanted, ceiling=SOME_CEILING)
    in_order = ([SOME_FLAG, some_shortfall] if replicas_wanted == SOME_CEILING
                else [some_shortfall, SOME_FLAG])

    Scenario() \
        .given(
            calling(lambda: _the_investigation_returned(
                investigate,
                a_candidate_blaming(an_investigating_incident.incident_id, SOME_FLAG),
                _a_saturation_blamed_on(an_investigating_incident.incident_id, some_shortfall)
            ))
        ) \
        .when(
            lambda: investigator_node(an_investigating_incident, investigate=investigate,
                                      **_run_with(
                                          recall_similar=_an_earlier_incident_that_refuted(
                                              reverting(SOME_FLAG)
                                          ),
                                          what_scales=what_scales
                                      ))
        ) \
        .then(all_of(
            _what_scales_it_was_asked_of(what_scales, SOME_SERVICE),
            _the_candidates_are_about(in_order)
        ))


@pytest.mark.unit
def test_an_action_refuted_before_keeps_its_place_where_the_ceiling_could_not_be_read(
    investigate: MagicMock
) -> None:
    # The gate asks for itself, and may be answered. An order that holds for nothing
    # tries everything; one that moved for nothing may put an action out of reach.
    an_investigating_incident = _an_investigating_incident()
    some_shortfall = "requests are outrunning the replicas"
    published: Kept[IncidentEvent] = Kept()
    what_scales = cast(MagicMock, create_autospec(ports.ReadWhatScales, instance=True))
    what_scales.side_effect = RuntimeError(PLATFORM_UNREACHABLE)

    Scenario() \
        .given(
            calling(lambda: _the_investigation_returned(
                investigate,
                a_candidate_blaming(an_investigating_incident.incident_id, SOME_FLAG),
                _a_saturation_blamed_on(an_investigating_incident.incident_id, some_shortfall)
            ))
        ) \
        .when(
            lambda: investigator_node(an_investigating_incident, investigate=investigate,
                                      **_run_with(
                                          recall_similar=_an_earlier_incident_that_refuted(
                                              reverting(SOME_FLAG)
                                          ),
                                          what_scales=what_scales,
                                          publisher=published.take
                                      ))
        ) \
        .then(all_of(
            _the_candidates_are_about([SOME_FLAG, some_shortfall]),
            _the_retrieval_was_said_to_have_not_answered(published, PLATFORM_UNREACHABLE)
        ))


@pytest.mark.unit
def test_what_scales_the_service_is_not_read_where_memory_holds_nothing(
    investigate: MagicMock
) -> None:
    # Nothing recalled moves nothing, so there is no order for the answer to hold.
    an_investigating_incident = _an_investigating_incident()
    what_scales = _a_service_scaled(replicas_wanted=SOME_CEILING, ceiling=SOME_CEILING)

    Scenario() \
        .given(
            calling(lambda: _the_investigation_returned(
                investigate,
                a_candidate_blaming(an_investigating_incident.incident_id, SOME_FLAG),
                _a_saturation_blamed_on(an_investigating_incident.incident_id, "dont care")
            ))
        ) \
        .when(
            lambda: investigator_node(an_investigating_incident, investigate=investigate,
                                      **_run_with(what_scales=what_scales))
        ) \
        .then(_what_scales_it_was_asked_of(what_scales))


@pytest.mark.unit
def test_what_scales_the_service_is_not_read_where_no_candidate_would_scale_it(
    investigate: MagicMock
) -> None:
    an_investigating_incident = _an_investigating_incident()
    what_scales = _a_service_scaled(replicas_wanted=SOME_CEILING, ceiling=SOME_CEILING)

    Scenario() \
        .given(
            calling(lambda: _the_investigation_returned(
                investigate,
                a_candidate_blaming(an_investigating_incident.incident_id, SOME_FLAG),
                a_candidate_blaming(an_investigating_incident.incident_id, ANOTHER_FLAG)
            ))
        ) \
        .when(
            lambda: investigator_node(an_investigating_incident, investigate=investigate,
                                      **_run_with(
                                          recall_similar=_an_earlier_incident_that_refuted(
                                              reverting(SOME_FLAG)
                                          ),
                                          what_scales=what_scales
                                      ))
        ) \
        .then(all_of(
            _what_scales_it_was_asked_of(what_scales),
            _the_candidates_are_about([ANOTHER_FLAG, SOME_FLAG])
        ))


@pytest.mark.unit
def test_an_action_refuted_before_is_still_tried_before_one_nothing_could_confirm(
    investigate: MagicMock
) -> None:
    # The gate's third ending, and the one that has an action. The alert dated
    # this incident and its minutes were read, so nothing would say whether the
    # flag revert worked, and the gate stops there. The discard answers for
    # itself, so it can be tried - and only while it stays ahead.
    an_incident_no_series_carries = _a_diverging_incident(
        dated_by_the_alert=parse_iso(DONT_CARE_MOMENT)
    )
    some_divergence = "monthly spend totals read low"
    published: Kept[IncidentEvent] = Kept()

    Scenario() \
        .given(
            calling(lambda: _the_investigation_returned(
                investigate,
                a_divergence_blamed_on(an_incident_no_series_carries.incident_id,
                                       some_divergence),
                a_candidate_blaming(an_incident_no_series_carries.incident_id, ANOTHER_FLAG)
            ))
        ) \
        .when(
            lambda: investigator_node(an_incident_no_series_carries, investigate=investigate,
                                      **_run_with(
                                          recall_similar=_an_earlier_incident_that_refuted(
                                              discarding(SOME_SERVICE)
                                          ),
                                          publisher=published.take
                                      ))
        ) \
        .then(all_of(
            _the_candidates_are_about([some_divergence, ANOTHER_FLAG]),
            _no_reordering_was_said(published)
        ))


@pytest.mark.unit
def test_an_action_refuted_before_goes_behind_one_whose_readings_are_still_to_arrive(
    investigate: MagicMock
) -> None:
    # The same alert, and a round that found none of the incident's minutes published.
    # The readings arriving will confirm the flag revert, so the gate would go on
    # past it and memory may move the discard behind it. What decides is what
    # this round read: the state still holds what the last one did.
    an_incident_that_went_unreported = _a_diverging_incident(
        dated_by_the_alert=parse_iso(DONT_CARE_MOMENT)
    )
    some_divergence = "monthly spend totals read low"

    Scenario() \
        .given(
            calling(lambda: _the_investigation_said_of_the_minutes(
                investigate, MinutesSinceTheOnset.NONE_PUBLISHED,
                a_divergence_blamed_on(an_incident_that_went_unreported.incident_id,
                                       some_divergence),
                a_candidate_blaming(an_incident_that_went_unreported.incident_id, ANOTHER_FLAG)
            ))
        ) \
        .when(
            lambda: investigator_node(an_incident_that_went_unreported, investigate=investigate,
                                      **_run_with(
                                          recall_similar=_an_earlier_incident_that_refuted(
                                              discarding(SOME_SERVICE)
                                          )
                                      ))
        ) \
        .then(_the_candidates_are_about([ANOTHER_FLAG, some_divergence]))


@pytest.mark.unit
def test_an_order_memory_changed_is_said_on_the_timeline(investigate: MagicMock) -> None:
    # A walk that tried its second-best candidate first, with nothing saying
    # why, is a walk a human reading the incident back cannot account for. What
    # is said is the action, because "moved kuki-service down the list" is true
    # of a service restarted and of a flag reverted.
    an_investigating_incident = _an_investigating_incident()
    the_incident_that_moved_it = "3f2b1a09-0000-4000-8000-00000000000a"
    published: Kept[IncidentEvent] = Kept()

    Scenario() \
        .given(
            calling(lambda: _the_investigation_returned(
                investigate,
                a_candidate_blaming(an_investigating_incident.incident_id, SOME_FLAG),
                a_candidate_blaming(an_investigating_incident.incident_id,
                                    ANOTHER_FLAG)
            ))
        ) \
        .when(
            lambda: investigator_node(an_investigating_incident, investigate=investigate,
                                      **_run_with(
                                          recall_similar=_an_earlier_incident_that_refuted(
                                              reverting(SOME_FLAG),
                                              incident_id=the_incident_that_moved_it
                                          ),
                                          publisher=published.take
                                      ))
        ) \
        .then(_it_was_said_that(published,
                                reverting(SOME_FLAG),
                                the_incident_that_moved_it))


@pytest.mark.unit
def test_an_order_memory_left_alone_is_not_said(investigate: MagicMock) -> None:
    # The ordinary incident, and the one that has to stay silent. A line on
    # every walk saying the order did not change is a timeline nobody reads.
    an_investigating_incident = _an_investigating_incident()
    published: Kept[IncidentEvent] = Kept()

    Scenario() \
        .given(
            calling(lambda: _the_investigation_returned(
                investigate,
                a_candidate_blaming(an_investigating_incident.incident_id, SOME_FLAG)
            ))
        ) \
        .when(
            lambda: investigator_node(an_investigating_incident, investigate=investigate,
                                      **_run_with(publisher=published.take))
        ) \
        .then(_no_reordering_was_said(published))


@pytest.mark.unit
def test_memory_is_searched_for_this_service_by_what_the_best_answer_says(
    investigate: MagicMock
) -> None:
    # An incident is filed by the same words, so asked in any others memory finds
    # the wrong ones, or none.
    an_investigating_incident = _an_investigating_incident()
    the_best_answer = a_candidate_blaming(an_investigating_incident.incident_id, SOME_FLAG)
    the_one_behind_it = the_best_answer.model_copy(
        update={"summary": "another flag is to blame", "subject": ANOTHER_FLAG}
    )
    recall_similar = create_autospec(ports.RecallSimilar, instance=True, return_value=[])

    Scenario() \
        .given(
            calling(lambda: _the_investigation_returned(
                investigate, the_best_answer, the_one_behind_it
            ))
        ) \
        .when(
            lambda: investigator_node(an_investigating_incident, investigate=investigate,
                                      **_run_with(recall_similar=recall_similar))
        ) \
        .then(assert_that(recall_similar).was_called_with(
            what_it_looked_like(an_investigating_incident.alert, the_best_answer),
            an_investigating_incident.alert.service
        ))


@pytest.mark.unit
def test_what_memory_recalled_is_said_on_the_timeline(investigate: MagicMock) -> None:
    # Said whether or not anything moved, which is the whole reason it is a line
    # of its own. A reordering is visible only where a round offered something to
    # move a candidate behind, and how many candidates a round offers is the
    # model's to decide - so a timeline carrying only `CandidatesReordered` is
    # silent about memory on every walk where memory was read and did find
    # something. One candidate here, so nothing can move and the recall is the
    # only thing there is to say. Each incident with what it tried and what came
    # of it, nearest first: an id alone says nothing a reader can use.
    an_investigating_incident = _an_investigating_incident()
    the_nearest = "3f2b1a09-0000-4000-8000-00000000000a"
    the_one_behind_it = "3f2b1a09-0000-4000-8000-00000000000b"
    published: Kept[IncidentEvent] = Kept()

    Scenario() \
        .given(
            calling(lambda: _the_investigation_returned(
                investigate,
                a_candidate_blaming(an_investigating_incident.incident_id, SOME_FLAG)
            ))
        ) \
        .when(
            lambda: investigator_node(an_investigating_incident, investigate=investigate,
                                      **_run_with(
                                          recall_similar=_earlier_incidents_nearest_first(
                                              the_nearest, the_one_behind_it
                                          ),
                                          publisher=published.take
                                      ))
        ) \
        .then(_the_recall_said(published, [
            RecalledIncident(incident_id=the_nearest, tried=[
                WhatWasTried(identity=reverting(ANOTHER_FLAG), verdict=Verdict.REFUTED)]),
            RecalledIncident(incident_id=the_one_behind_it, tried=[
                WhatWasTried(identity=reverting(ANOTHER_FLAG), verdict=Verdict.REFUTED)])]))


@pytest.mark.unit
def test_a_recall_that_found_nothing_is_not_said(investigate: MagicMock) -> None:
    # Silent on an empty search, for the reason a reordering that moved nothing is
    # silent: a line on every walk saying memory held nothing is a timeline nobody
    # reads.
    an_investigating_incident = _an_investigating_incident()
    published: Kept[IncidentEvent] = Kept()

    Scenario() \
        .given(
            calling(lambda: _the_investigation_returned(
                investigate,
                a_candidate_blaming(an_investigating_incident.incident_id, SOME_FLAG)
            ))
        ) \
        .when(
            lambda: investigator_node(an_investigating_incident, investigate=investigate,
                                      **_run_with(publisher=published.take))
        ) \
        .then(_no_recall_was_said(published))


@pytest.mark.unit
def test_the_round_says_what_flag_history_it_reasoned_from(investigate: MagicMock) -> None:
    # Every action this round might propose rests on this and nothing else:
    # which flag moved, which way, and when. Published from the node that reads
    # it, because by the time an action exists the history has already been
    # reduced to one decision about one flag.
    published: Kept[IncidentEvent] = Kept()
    an_investigating_incident = _an_investigating_incident()

    Scenario() \
        .given(
            calling(lambda: _the_investigation_returned(
                investigate,
                a_determined_hypothesis(an_investigating_incident.incident_id)))
        ) \
        .when(
            lambda: investigator_node(an_investigating_incident, investigate=investigate,
                                      **_run_with(publisher=published.take))
        ) \
        .then(_the_history_published_is(WHAT_THE_PROVIDER_RECORDED, published))


@pytest.mark.unit
def test_the_round_says_the_window_its_flag_history_was_read_over(investigate: MagicMock) -> None:
    # A history with no window says no flag moved "lately", and a write-up
    # ruling flags out rules out a stretch nobody can see. The walk's window,
    # which is not the Investigator's.
    published: Kept[IncidentEvent] = Kept()
    an_investigating_incident = _an_investigating_incident()

    Scenario() \
        .given(
            calling(lambda: _the_investigation_returned(
                investigate,
                a_determined_hypothesis(an_investigating_incident.incident_id)))
        ) \
        .when(
            lambda: investigator_node(an_investigating_incident, investigate=investigate,
                                      **_run_with(publisher=published.take))
        ) \
        .then(_the_history_published_over(to_iso(SOME_HISTORY_START), to_iso(SOME_HISTORY_END),
                                          published))


@pytest.mark.unit
def test_a_flag_history_that_could_not_be_read_is_not_published_as_an_empty_one(
    investigate: MagicMock, fetch_flag_changes: MagicMock
) -> None:
    # "Nothing changed" and "the provider did not answer" lead to the same
    # place - no action - and are not the same fact. A page showing an empty
    # history for the second would be stating that nothing had changed, and a
    # round carrying one forward would let the proposal node act on it.
    published: Kept[IncidentEvent] = Kept()
    an_investigating_incident = _an_investigating_incident()

    Scenario() \
        .given(
            calling(lambda: _the_provider_cannot_be_reached(fetch_flag_changes)),
            calling(lambda: _the_investigation_returned(
                investigate,
                a_determined_hypothesis(an_investigating_incident.incident_id)))
        ) \
        .when(
            lambda: investigator_node(an_investigating_incident, investigate=investigate,
                                      **_run_with(fetch_flag_changes=fetch_flag_changes,
                                                  publisher=published.take))
        ) \
        .then(all_of(
            _no_history_was_published(published),
            the_result_at("flag_changes", None)))


@pytest.mark.unit
def test_a_flag_history_that_could_not_be_read_is_said_to_have_gone_unanswered(
    investigate: MagicMock, fetch_flag_changes: MagicMock
) -> None:
    # The other half of the test above it. That one refuses the wrong line - an
    # empty history, which would state that nothing changed - and refusing it
    # left the round with no line at all, which is its own misstatement: an
    # unread channel and a channel that was asked and refused look identical in
    # an account that says nothing about either.
    #
    # It is the provider's own failure and not the round's, so the round carries
    # on: `flag_changes` is still `None`, the investigation still runs, and what
    # this adds is only that a person reading the incident can see which of the
    # two silences they are looking at.
    published: Kept[IncidentEvent] = Kept()
    an_investigating_incident = _an_investigating_incident()

    Scenario() \
        .given(
            calling(lambda: _the_provider_cannot_be_reached(fetch_flag_changes)),
            calling(lambda: _the_investigation_returned(
                investigate,
                a_determined_hypothesis(an_investigating_incident.incident_id)))
        ) \
        .when(
            lambda: investigator_node(an_investigating_incident, investigate=investigate,
                                      **_run_with(fetch_flag_changes=fetch_flag_changes,
                                                  publisher=published.take))
        ) \
        .then(all_of(
            _the_retrieval_was_said_to_have_not_answered(published, FLAG_PROVIDER_UNREACHABLE),
            _no_history_was_published(published),
            the_result_at("flag_changes", None)))


@pytest.mark.unit
def test_the_round_carries_the_deploy_history_it_read(
    investigate: MagicMock, fetch_deployments: MagicMock
) -> None:
    # Carried for the reason the flag history is: the candidate the round chose
    # and the action proposed for it later must be reasoned from one account of
    # what changed, not from two reads that could disagree.
    an_investigating_incident = _an_investigating_incident()

    Scenario() \
        .given(
            calling(lambda: _the_investigation_returned(
                investigate,
                a_determined_hypothesis(an_investigating_incident.incident_id)))
        ) \
        .when(
            lambda: investigator_node(an_investigating_incident, investigate=investigate,
                                      **_run_with(fetch_deployments=fetch_deployments))
        ) \
        .then(
            the_result_at("deployments", WHAT_THE_PLATFORM_RECORDED)
        )


@pytest.mark.unit
def test_the_round_carries_the_placement_the_investigation_recorded(investigate: MagicMock) -> None:
    # Carried rather than read again where it is used. A pin to a card is
    # decided from it, and a placement read when acting is read after whatever
    # the walk did first has moved the pods - which is reading the remedy as the
    # cause.
    an_investigating_incident = _an_investigating_incident()
    the_placement_recorded = a_placement()

    Scenario() \
        .given(
            calling(lambda: _the_investigation_recorded_the_placement(
                investigate,
                the_placement_recorded,
                a_determined_hypothesis(an_investigating_incident.incident_id)
            ))
        ) \
        .when(
            lambda: investigator_node(an_investigating_incident, investigate=investigate,
                                      **_run_with())
        ) \
        .then(
            the_result_at("placement", the_placement_recorded)
        )


@pytest.mark.unit
def test_the_round_keeps_what_each_deployment_changed_beside_what_earlier_rounds_read(
    investigate: MagicMock
) -> None:
    # Kept across rounds, as what was read is. What a deploy changed is a fact
    # about its commit, and a later round blaming the file again without
    # reading the diff again still has it to find the deploy by.
    some_revision = "26f1d7e2c82ce2abff8f9b6424dc226f4f37fed2"
    another_revision = "4c810f22894e612ced87f5ee3f3062dfeb785050"
    some_path = "deploy/values-production.yaml"
    another_path = "src/io_shop/purchase_ledger.py"
    some_status = FileStatus.MODIFIED
    earlier = DeploymentChanges(
        sides=[Side(files=[FileRead(path=some_path, status=some_status)])],
        lists_every_file=True)
    later = DeploymentChanges(
        sides=[Side(files=[FileRead(path=another_path, status=some_status)])],
        lists_every_file=True)
    an_incident_an_earlier_round_read = _an_investigating_incident().model_copy(
        update={"history": WhatWasLearnt(deployment_changes={some_revision: earlier})}
    )

    Scenario() \
        .given(
            calling(lambda: _the_investigation_read_what_deployments_changed(
                investigate,
                {another_revision: later},
                a_determined_hypothesis(an_incident_an_earlier_round_read.incident_id)
            ))
        ) \
        .when(
            lambda: investigator_node(an_incident_an_earlier_round_read, investigate=investigate,
                                      **_run_with())
        ) \
        .then(
            the_result_at("deployment_changes", {some_revision: earlier, another_revision: later})
        )


@pytest.mark.unit
def test_a_round_that_could_not_read_the_placement_does_not_keep_the_last_one(
    investigate: MagicMock
) -> None:
    # Every round re-reads, as the flag history is re-read, and what a round
    # could not read reaches the state as unread. An earlier round's placement
    # left standing would be pods recorded against an onset and a fleet this
    # round no longer has - and a pin decided from it is decided from the past.
    an_incident_an_earlier_round_placed = _an_investigating_incident().model_copy(
        update={"evidence": RoundEvidence(placement=a_placement())}
    )

    Scenario() \
        .given(
            calling(lambda: _the_investigation_returned(
                investigate,
                a_determined_hypothesis(an_incident_an_earlier_round_placed.incident_id)
            ))
        ) \
        .when(
            lambda: investigator_node(an_incident_an_earlier_round_placed, investigate=investigate,
                                      **_run_with())
        ) \
        .then(
            _the_placement_is_sent_on_as_unread(an_incident_an_earlier_round_placed)
        )


@pytest.mark.unit
def test_a_deploy_history_that_could_not_be_read_is_carried_as_unread(
    investigate: MagicMock, fetch_deployments: MagicMock
) -> None:
    # `None` rather than an empty history, as the flag history's failure is: an
    # empty one says nothing was deployed, and a corruption whose cause was a
    # deployment would then be answered by nothing for a reason that is false.
    published: Kept[IncidentEvent] = Kept()
    an_investigating_incident = _an_investigating_incident()

    Scenario() \
        .given(
            calling(lambda: _the_platform_cannot_be_reached(fetch_deployments)),
            calling(lambda: _the_investigation_returned(
                investigate,
                a_determined_hypothesis(an_investigating_incident.incident_id)))
        ) \
        .when(
            lambda: investigator_node(an_investigating_incident, investigate=investigate,
                                      **_run_with(fetch_deployments=fetch_deployments,
                                                  publisher=published.take))
        ) \
        .then(all_of(
            _the_retrieval_was_said_to_have_not_answered(published, PLATFORM_UNREACHABLE),
            the_result_at("deployments", None)))


@pytest.mark.unit
def test_a_later_round_does_not_roll_back_a_deployment_it_already_rolled_back(
    investigate: MagicMock, fetch_deployments: MagicMock
) -> None:
    # The guard once more, for the candidate whose answer is checked against the
    # deploy history. The round asks each candidate which action would answer
    # it, and has to ask with the history it just read: asked without it, a
    # corruption blaming a revision reads as answered by nothing, which matches
    # nothing already tried - so the walk would roll the same deployment back
    # once per round.
    a_round_after_the_rollback = _an_investigating_incident().model_copy(
        update={"history": WhatWasLearnt(attempts=[_an_attempt_to(rolling_back(SOME_SERVICE))])}
    )

    Scenario() \
        .given(
            calling(lambda: _the_investigation_returned(
                investigate,
                a_corruption_blamed_on(a_round_after_the_rollback.incident_id,
                                       a_deployment().reference)))
        ) \
        .when(
            lambda: investigator_node(a_round_after_the_rollback, investigate=investigate,
                                      **_run_with(fetch_deployments=fetch_deployments))
        ) \
        .then(_the_round_spent_the_list())


@pytest.mark.unit
def test_a_later_round_does_not_hold_the_fleet_to_a_card_it_already_held_it_to(
    investigate: MagicMock
) -> None:
    # The guard once more, for the candidate whose answer is read off the
    # placement. The round asks each candidate which action would answer it, and
    # has to ask with the placement its investigation just recorded: asked
    # without it, a moved replica reads as answered by nothing, which matches
    # nothing already tried - so the walk would pin the same fleet once per
    # wording.
    a_round_after_the_pin = _an_investigating_incident().model_copy(
        update={"history": WhatWasLearnt(
            attempts=[_an_attempt_to(holding_to_a_card(SOME_SERVICE))]
        )}
    )

    Scenario() \
        .given(
            calling(lambda: _the_investigation_recorded_the_placement(
                investigate,
                a_placement(),
                an_accelerator_blamed_on(a_round_after_the_pin.incident_id,
                                         "one replica holds far more for review")))
        ) \
        .when(
            lambda: investigator_node(a_round_after_the_pin, investigate=investigate, **_run_with())
        ) \
        .then(_the_round_spent_the_list())


@pytest.mark.unit
def test_the_round_carries_what_the_register_says_this_service_calls(
    investigate: MagicMock, fetch_dependencies: MagicMock
) -> None:
    # Read at the top of the round, beside the flag history, and asked about
    # the service that was paged - which is the service whose dependencies
    # bound what the gate will let an action be addressed to. A gate that
    # fetched this for itself would be one whose answer depended on a document
    # store being reachable at the instant it asked.
    an_investigating_incident = _an_investigating_incident()

    Scenario() \
        .given(
            calling(lambda: _the_investigation_returned(
                investigate,
                a_determined_hypothesis(an_investigating_incident.incident_id)))
        ) \
        .when(
            lambda: investigator_node(an_investigating_incident, investigate=investigate,
                                      **_run_with(fetch_dependencies=fetch_dependencies))
        ) \
        .then(all_of(
            the_result_at("dependencies", WHAT_THE_REGISTER_LISTS),
            _the_register_was_asked_about(SOME_SERVICE, fetch_dependencies)))


@pytest.mark.unit
def test_a_register_that_could_not_be_read_leaves_nothing_else_within_reach(
    investigate: MagicMock, fetch_dependencies: MagicMock
) -> None:
    # Unlike the flag history, an unreadable register is not carried as its own
    # fact. Every mitigation addressed to the alerting service stays available -
    # that one is within reach whatever the register says - and everything aimed
    # elsewhere is refused, which is the restrictive direction and the right one:
    # an estate is not a thing to guess at. An incident does not stall because a
    # document store was down.
    an_investigating_incident = _an_investigating_incident()

    Scenario() \
        .given(
            calling(lambda: _the_register_cannot_be_reached(fetch_dependencies)),
            calling(lambda: _the_investigation_returned(
                investigate,
                a_determined_hypothesis(an_investigating_incident.incident_id)))
        ) \
        .when(
            lambda: investigator_node(an_investigating_incident, investigate=investigate,
                                      **_run_with(fetch_dependencies=fetch_dependencies))
        ) \
        .then(the_result_at("dependencies", []))


@pytest.mark.unit
def test_a_register_that_could_not_be_read_is_said_to_have_gone_unanswered(
    investigate: MagicMock, fetch_dependencies: MagicMock
) -> None:
    # The decision stays as it is - nothing but the alerting service within
    # reach - and the timeline says why. Unsaid, the gate later refuses an
    # action as outside what Argus may touch, and a reader looking for the
    # reason finds a register that seems to have been read and to have listed
    # nothing.
    published: Kept[IncidentEvent] = Kept()
    an_investigating_incident = _an_investigating_incident()

    Scenario() \
        .given(
            calling(lambda: _the_register_cannot_be_reached(fetch_dependencies)),
            calling(lambda: _the_investigation_returned(
                investigate,
                a_determined_hypothesis(an_investigating_incident.incident_id)))
        ) \
        .when(
            lambda: investigator_node(an_investigating_incident, investigate=investigate,
                                      **_run_with(fetch_dependencies=fetch_dependencies,
                                                  publisher=published.take))
        ) \
        .then(all_of(
            _the_retrieval_was_said_to_have_not_answered(published, REGISTER_UNREACHABLE),
            the_result_at("dependencies", [])))


@pytest.mark.unit
def test_a_flag_history_that_could_not_be_read_is_logged_as_a_warning(
    investigate: MagicMock, fetch_flag_changes: MagicMock, caplog: pytest.LogCaptureFixture
) -> None:
    # Degraded rather than lost: the round carries on without it, and no flag
    # this round blames can be acted on - which is worth a line of its own
    # before anybody wonders why no flag was reverted.
    an_investigating_incident = _an_investigating_incident()

    Scenario() \
        .given(
            calling(lambda: _the_provider_cannot_be_reached(fetch_flag_changes)),
            calling(lambda: _the_investigation_returned(
                investigate,
                a_determined_hypothesis(an_investigating_incident.incident_id)))
        ) \
        .when(
            lambda: investigator_node(an_investigating_incident, investigate=investigate,
                                      **_run_with(fetch_flag_changes=fetch_flag_changes))
        ) \
        .then(
            one_record_was_logged(caplog, "orchestrator.walk.asking", logging.WARNING,
                                  "flag history could not be read", failure=RuntimeError)
        )


@pytest.mark.unit
def test_a_deploy_history_that_could_not_be_read_is_logged_as_a_warning(
    investigate: MagicMock, fetch_deployments: MagicMock, caplog: pytest.LogCaptureFixture
) -> None:
    an_investigating_incident = _an_investigating_incident()

    Scenario() \
        .given(
            calling(lambda: _the_platform_cannot_be_reached(fetch_deployments)),
            calling(lambda: _the_investigation_returned(
                investigate,
                a_determined_hypothesis(an_investigating_incident.incident_id)))
        ) \
        .when(
            lambda: investigator_node(an_investigating_incident, investigate=investigate,
                                      **_run_with(fetch_deployments=fetch_deployments))
        ) \
        .then(
            one_record_was_logged(caplog, "orchestrator.walk.asking", logging.WARNING,
                                  "deployment history could not be read",
                                  failure=RuntimeError)
        )


@pytest.mark.unit
def test_a_register_that_could_not_be_read_is_logged_as_a_warning(
    investigate: MagicMock, fetch_dependencies: MagicMock, caplog: pytest.LogCaptureFixture
) -> None:
    # Nothing but the alerting service is within reach for the rest of the
    # round, which is the line saying why a dependency was never restarted.
    an_investigating_incident = _an_investigating_incident()

    Scenario() \
        .given(
            calling(lambda: _the_register_cannot_be_reached(fetch_dependencies)),
            calling(lambda: _the_investigation_returned(
                investigate,
                a_determined_hypothesis(an_investigating_incident.incident_id)))
        ) \
        .when(
            lambda: investigator_node(an_investigating_incident, investigate=investigate,
                                      **_run_with(fetch_dependencies=fetch_dependencies))
        ) \
        .then(
            one_record_was_logged(caplog, "orchestrator.walk.asking", logging.WARNING,
                                  "service register could not be read",
                                  values={"service": an_investigating_incident.alert.service},
                                  failure=RuntimeError)
        )


@pytest.mark.unit
def test_the_graph_says_when_it_invokes_the_investigator(investigate: MagicMock) -> None:
    # A narration that begins at the first retrieval starts mid-sentence: the
    # Orchestrator handing the incident over is the thing that caused it.
    published: list[IncidentEvent] = []
    an_investigating_incident = _an_investigating_incident()

    Scenario() \
        .given(
            calling(lambda: _the_investigation_returned(
                investigate, a_determined_hypothesis(an_investigating_incident.incident_id)))
        ) \
        .when(
            lambda: investigator_node(an_investigating_incident, investigate=investigate,
                                      **_run_with(publisher=published.append))
        ) \
        .then(the_agents_invoked_were([Actor.INVESTIGATOR], published))


class _RunWith(TypedDict):
    """What the node is run with, beside the incident and its investigation."""

    record_hypothesis: ports.RecordHypothesis
    recall_similar: ports.RecallSimilar
    fetch_flag_changes: ports.FetchFlagChanges
    fetch_dependencies: ports.FetchDependencies
    fetch_deployments: ports.FetchDeployments
    what_scales: ports.ReadWhatScales
    publisher: Publisher
    still_wanted: IsStillWanted
    leads_of: ports.LeadsOf
    record_weighing: ports.RecordWeighing


class _Instead(TypedDict, total=False):
    """Any of `_RunWith`, named by a case that runs the node with it instead."""

    record_hypothesis: ports.RecordHypothesis
    recall_similar: ports.RecallSimilar
    fetch_flag_changes: ports.FetchFlagChanges
    fetch_dependencies: ports.FetchDependencies
    fetch_deployments: ports.FetchDeployments
    publisher: Publisher
    still_wanted: IsStillWanted
    leads_of: ports.LeadsOf
    record_weighing: ports.RecordWeighing
    what_scales: ports.ReadWhatScales


def _run_with(**instead: Unpack[_Instead]) -> _RunWith:
    """What the node is run with, as a case about something else needs it: a
    record that takes what it is given, sources that answer, an account nobody
    reads, and an incident still wanted that nobody wrote about.
    A case names what it runs the node with instead.

    Memory holds nothing. What an earlier incident was done about is a different
    subject with a file of its own, and a recall answering here would put a
    second reason behind every order these cases assert.
    """
    built = _RunWith(record_hypothesis=create_autospec(ports.RecordHypothesis, instance=True),
                     recall_similar=create_autospec(ports.RecallSimilar, instance=True,
                                                    return_value=[]),
                     fetch_flag_changes=_a_provider_that_answers(),
                     fetch_dependencies=_a_register_that_answers(),
                     fetch_deployments=_a_platform_that_answers(),
                     what_scales=_a_service_scaled(replicas_wanted=1, ceiling=None),
                     publisher=create_autospec(Publisher, instance=True),
                     still_wanted=create_autospec(IsStillWanted, instance=True,
                                                  return_value=True),
                     leads_of=create_autospec(ports.LeadsOf, instance=True, return_value=[]),
                     record_weighing=create_autospec(ports.RecordWeighing, instance=True))
    built.update(instead)

    return built


def _a_provider_that_answers() -> MagicMock:
    fetch = cast(MagicMock, create_autospec(ports.FetchFlagChanges, instance=True))
    fetch.return_value = FlagHistory(changes=list(WHAT_THE_PROVIDER_RECORDED),
                                     since=SOME_HISTORY_START,
                                     until=SOME_HISTORY_END)

    return fetch


def _a_register_that_answers() -> MagicMock:
    fetch = cast(MagicMock, create_autospec(ports.FetchDependencies, instance=True))
    fetch.return_value = list(WHAT_THE_REGISTER_LISTS)

    return fetch


def _a_platform_that_answers() -> MagicMock:
    fetch = cast(MagicMock, create_autospec(ports.FetchDeployments, instance=True))
    fetch.return_value = list(WHAT_THE_PLATFORM_RECORDED)

    return fetch


def _a_service_scaled(*, replicas_wanted: int, ceiling: int | None) -> MagicMock:
    what_scales = cast(MagicMock, create_autospec(ports.ReadWhatScales, instance=True))
    what_scales.return_value = ServiceScaling(replicas_wanted=replicas_wanted, ceiling=ceiling)

    return what_scales


def _what_scales_it_was_asked_of(what_scales: MagicMock, *asked: str) -> Assertion[StateDelta]:
    def assertion(_delta: StateDelta) -> bool:
        was_asked = [call.args[0] for call in what_scales.call_args_list]

        if was_asked != list(asked):
            raise AssertionError(
                f"Expected what scales the service to be asked of {list(asked)}, and it was "
                f"asked of {was_asked}."
            )

        return True

    return assertion


def _the_provider_cannot_be_reached(fetch_flag_changes: MagicMock) -> None:
    fetch_flag_changes.side_effect = RuntimeError(FLAG_PROVIDER_UNREACHABLE)


def _the_register_cannot_be_reached(fetch_dependencies: MagicMock) -> None:
    fetch_dependencies.side_effect = RuntimeError(REGISTER_UNREACHABLE)


def _the_platform_cannot_be_reached(fetch_deployments: MagicMock) -> None:
    fetch_deployments.side_effect = RuntimeError(PLATFORM_UNREACHABLE)


def _an_earlier_incident_that_refuted(
    identity: ActionIdentity,
    incident_id: str = "3f2b1a09-0000-4000-8000-00000000000a",
    took_away: str | None = None,
    *,
    switched_on: bool = False
) -> ports.RecallSimilar:
    """Memory holding one incident that took this action and did not recover -
    a rollback, with the revision it `took_away`, and a flag's revert, with whether
    the flag was `switched_on`: off, as what is undone here is a flag switched on.

    Everything a search would have needed to find it is arbitrary: the search
    already happened by the time a walk reads one, and what it reads is the
    list of what was tried.
    """
    def recall(dont_care_description: str,
               dont_care_service: str) -> list[RememberedIncident]:
        return [
            RememberedIncident(
                incident_id=incident_id,
                described_as="an incident that looked like this one",
                service=SOME_SERVICE,
                alert_name="HighErrorRate",
                tried=[WhatWasTried(identity=identity, verdict=Verdict.REFUTED,
                                    took_away=took_away, switched_on=switched_on)]
            )
        ]

    return recall


def _earlier_incidents_nearest_first(*incident_ids: str) -> ports.RecallSimilar:
    """Memory holding several incidents, in the order a search returned them.

    What each of them tried was refuted, and refuted on a subject no candidate
    here blames - so nothing memory holds can move anything, which is the
    arrangement these two cases need. What is under test is that the search is
    accounted for at all, and a stub that also demoted a candidate would let a
    reordering's own line satisfy the assertion.
    """
    def recall(dont_care_description: str,
               dont_care_service: str) -> list[RememberedIncident]:
        return [
            RememberedIncident(
                incident_id=incident_id,
                described_as="an incident that looked like this one",
                service=SOME_SERVICE,
                alert_name="HighErrorRate",
                tried=[
                    WhatWasTried(
                        identity=reverting(ANOTHER_FLAG), verdict=Verdict.REFUTED
                    )
                ]
            )
            for incident_id in incident_ids
        ]

    return recall


def _the_candidates_are_about(expected: list[str]) -> Assertion[StateDelta]:
    def assertion(delta: StateDelta) -> bool:
        if delta.candidates is None:
            raise AssertionError(
                f"Expected {expected}, the delta carried no candidates."
            )

        subjects = [candidate.subject for candidate in delta.candidates]

        if subjects != expected:
            raise AssertionError(f"Expected {expected}, got {subjects}")

        return True

    return assertion


def _the_register_was_asked_about(service: str,
                                  fetch_dependencies: MagicMock) -> Assertion[object]:
    """That the register was asked about the service the alert named, once.

    Once, because the answer is carried rather than re-read: a round that asked
    twice would be a round able to reason about two registers, which is the
    thing carrying it in the state exists to prevent.
    """
    def assertion(dont_care_result: object) -> bool:
        asked = [call.args[0] for call in fetch_dependencies.call_args_list]

        if asked != [service]:
            raise AssertionError(
                f"Expected the register to be asked about [{service}] once, "
                f"it was asked about {asked}."
            )

        return True

    return assertion


def _it_was_said_that(published: Kept[IncidentEvent],
                      moved: ActionIdentity,
                      on_the_strength_of: str) -> Assertion[StateDelta]:
    def assertion(dont_care_delta: StateDelta) -> bool:
        said = [
            event for event in published.taken
            if isinstance(event, CandidatesReordered)
        ]

        if not said:
            raise AssertionError(
                f"Expected a reordering to be said, got "
                f"{[event.kind for event in published.taken]}"
            )

        what_it_said = an_identity(said[0].action_type, said[0].subject)

        if what_it_said != moved:
            raise AssertionError(
                f"Expected [{moved}] to have moved, got [{what_it_said}]."
            )

        if said[0].on_the_strength_of != on_the_strength_of:
            raise AssertionError(
                f"Expected it said on [{on_the_strength_of}], "
                f"got [{said[0].on_the_strength_of}]."
            )

        return True

    return assertion


def _no_reordering_was_said(published: Kept[IncidentEvent]) -> Assertion[StateDelta]:
    def assertion(dont_care_delta: StateDelta) -> bool:
        said = [
            event for event in published.taken
            if isinstance(event, CandidatesReordered)
        ]

        if said:
            raise AssertionError(f"Expected no reordering to be said, got {said}")

        return True

    return assertion


def _the_recall_said(published: Kept[IncidentEvent],
                     expected: list[RecalledIncident]) -> Assertion[StateDelta]:
    def assertion(dont_care_delta: StateDelta) -> bool:
        said = [
            event for event in published.taken
            if isinstance(event, SimilarIncidentsRecalled)
        ]

        if len(said) != 1:
            raise AssertionError(
                f"Expected one recall to be said, got "
                f"{[event.kind for event in published.taken]}."
            )

        if said[0].recalled != expected:
            raise AssertionError(
                f"Expected the recall to name {expected} nearest first, got "
                f"{said[0].recalled}."
            )

        return True

    return assertion


def _no_recall_was_said(published: Kept[IncidentEvent]) -> Assertion[StateDelta]:
    def assertion(dont_care_delta: StateDelta) -> bool:
        said = [
            event for event in published.taken
            if isinstance(event, SimilarIncidentsRecalled)
        ]

        if said:
            raise AssertionError(f"Expected no recall to be said, got {said}.")

        return True

    return assertion


def _the_history_published_is(expected: list[RecordedFlagChange],
                              published: Kept[IncidentEvent]
                              ) -> Assertion[StateDelta]:
    def assertion(dont_care_delta: StateDelta) -> bool:
        read = [event for event in published.taken
                if isinstance(event, FlagChangesRetrieved)]

        if len(read) != 1:
            raise AssertionError(f"Expected one FlagChangesRetrieved, got {len(read)}")

        if read[0].changes != expected:
            raise AssertionError(
                f"Expected the history {expected} to be published, got "
                f"{read[0].changes}"
            )

        return True

    return assertion


def _the_history_published_over(start: str,
                                end: str,
                                published: Kept[IncidentEvent]) -> Assertion[StateDelta]:
    def assertion(dont_care_delta: StateDelta) -> bool:
        read = [(event.window_start, event.window_end) for event in published.taken
                if isinstance(event, FlagChangesRetrieved)]

        if read != [(start, end)]:
            raise AssertionError(
                f"Expected one history published over [{start}] to [{end}], got {read}.")

        return True

    return assertion


def _no_history_was_published(published: Kept[IncidentEvent]
                              ) -> Assertion[StateDelta]:
    def assertion(dont_care_delta: StateDelta) -> bool:
        read = [event for event in published.taken
                if isinstance(event, FlagChangesRetrieved)]

        if read:
            raise AssertionError(
                f"Expected an unreadable provider to publish no history, it "
                f"published {read}"
            )

        return True

    return assertion


def _the_retrieval_was_said_to_have_not_answered(
    published: Kept[IncidentEvent],
    because: str
) -> Assertion[StateDelta]:
    """One line saying a retrieval would not answer, carrying the error it
    failed with and no minute.

    The error is how a reader tells which retrieval it was. Each source here
    fails with one of its own, so a line carrying the flag provider's error in
    a case about the platform is a line about the wrong source.

    The companion to `_no_history_was_published` above, and the two are the
    whole claim between them: not an empty history, which would state that
    nothing changed, *and* not silence either, which states nothing at all and
    reads on the page as a channel nobody thought to try.

    No minute, because there is none. A history is not about a minute the way
    a verification's failed read is - it is the window the round asked about -
    and a field filled in to look complete would put a moment on the page that
    nothing here measured.
    """
    def assertion(dont_care_delta: StateDelta) -> bool:
        said = [event for event in published.taken
                if isinstance(event, RetrievalUnanswered)]

        if len(said) != 1:
            raise AssertionError(
                f"Expected one line saying a retrieval would not answer, and "
                f"{len(said)} were published - so a reader cannot tell a "
                f"source that was asked and refused from one nobody asked."
            )

        if said[0].because != because:
            raise AssertionError(
                f"Expected the line to carry [{because}], the error the source "
                f"under test failed with, and it carries [{said[0].because}] - "
                f"so it is about some other retrieval."
            )

        if said[0].minute is not None:
            raise AssertionError(
                f"Expected no minute on a history that could not be read, and "
                f"it names [{said[0].minute}] - which puts a moment on the "
                f"page that nothing here measured."
            )

        return True

    return assertion


def _a_saturation_blamed_on(incident_id: str, what_ran_out: str) -> Hypothesis:
    """A candidate answered by a scale-out of the alerting service."""
    return a_determined_hypothesis(
        incident_id, failure_mode=FailureMode.DEMAND_SATURATION
    ).model_copy(update={"subject": what_ran_out})


def _an_investigating_incident() -> IncidentState:
    return _an_incident_in(IncidentStatus.INVESTIGATING)


def _an_incident_in(status: IncidentStatus) -> IncidentState:
    some_alert = Alert(service=SOME_SERVICE, alert_name="HighErrorRate")

    return an_incident_state(some_alert, status)


def _a_diverging_incident(dated_by_the_alert: datetime | None = None) -> IncidentState:
    """An incident whose alert named the cache entries that disagree.

    The only incident in this file whose alert carries more than a service.
    What memory is allowed to demote is matched on the action a candidate would
    be answered with, and the action for this cause is addressed to keys - so a
    round that stopped carrying them would leave this candidate answered by
    nothing and memory with nothing to recognise it by.

    Dated by its own series unless a case names the onset its alert stated.
    """
    the_entries_the_check_found = ("io-shop:summary:2026-09:shopper-4",
                                   "io-shop:summary:2026-09:shopper-9")
    the_alert_that_found_them = Alert(
        service=SOME_SERVICE,
        alert_name="CachedSpendTotalsAreStale",
        stale_entry_keys=the_entries_the_check_found,
        stale_entries_found=len(the_entries_the_check_found),
        stated_onset=dated_by_the_alert
    )

    return an_incident_state(the_alert_that_found_them,
                             IncidentStatus.INVESTIGATING)


def _no_channel_was_read(*channels: MagicMock) -> Assertion[StateDelta]:
    """That none of the named collaborators was reached at all.

    The whole set rather than the first, because the failure this guards against
    is a short-circuit that was never taken - in which case every one of them was
    reached, and a message naming one would understate it.
    """
    def assertion(dont_care_delta: StateDelta) -> bool:
        read = [channel for channel in channels if channel.called]

        if read:
            raise AssertionError(
                f"Expected no channel to be read, and {len(read)} of "
                f"{len(channels)} were - so the round went on investigating a "
                f"service it had already established was well."
            )

        return True

    return assertion


def _nothing_was_recorded(record_hypothesis: MagicMock) -> Assertion[StateDelta]:
    """That no candidate reached the incident's record.

    A candidate is an explanation of a fault. A row offering one here would be
    the record naming something for a reader to doubt where there was nothing to
    act on.
    """
    def assertion(dont_care_delta: StateDelta) -> bool:
        if record_hypothesis.called:
            raise AssertionError(
                f"Expected no candidate to be recorded, and "
                f"{record_hypothesis.call_count} were."
            )

        return True

    return assertion


def _the_disproof_published_names(expected: Disproof,
                                  published: Kept[IncidentEvent]
                                  ) -> Assertion[StateDelta]:
    """That the timeline carries the disproof, with the grounds it was made on.

    The grounds are the assertion. A disproof is the one claim in a walk that
    nothing later can check, so an event announcing one without saying what was
    judged and over how long would leave the record with a verdict and no case.
    """
    def assertion(dont_care_delta: StateDelta) -> bool:
        said = [
            event for event in published.taken if isinstance(event, AlarmDisproven)
        ]

        if len(said) != 1:
            raise AssertionError(
                f"Expected exactly one disproof to be published, got {said}."
            )

        grounds = (
            said[0].signals_judged, said[0].earliest_minute,
            said[0].latest_minute, said[0].minutes_judged
        )
        wanted = (
            expected.signals_judged, to_iso(expected.earliest_minute),
            to_iso(expected.latest_minute), expected.minutes_judged
        )

        if grounds != wanted:
            raise AssertionError(
                f"Expected the disproof to have been published on the grounds "
                f"{wanted}, and it was published on {grounds}."
            )

        return True

    return assertion


def _the_investigation_was_stopped(investigate: MagicMock,
                                   *candidates: Hypothesis) -> None:
    """An investigation that ended because its incident is no longer wanted.

    The candidates are still handed back, because findings always carry at
    least one - the point of the cases below is that this node does nothing
    with them.
    """
    investigate.return_value = investigation_agent.Findings(
        candidates=list(candidates),
        already_read=[],
        minutes_since_the_onset=MinutesSinceTheOnset.READ,
        stopped=True
    )


def _a_question_recording_who_it_asks_about(asked: list[str]) -> IsStillWanted:
    def still_wanted(incident_id: str, /) -> bool:
        asked.append(incident_id)
        return True

    return still_wanted


def _a_thread_noting_who_it_is_asked_about(asked: list[str],
                                           leads: list[ThreadMessage]) -> ports.LeadsOf:
    def leads_of(incident_id: str, /) -> list[ThreadMessage]:
        asked.append(incident_id)
        return leads

    return leads_of


def _the_leads_handed_down_are(expected: list[ThreadMessage],
                               investigate: MagicMock,
                               asked: list[str],
                               incident_id: str) -> Assertion[StateDelta]:
    def assertion(dont_care_delta: StateDelta) -> bool:
        handed_down = investigate.call_args.kwargs.get("leads")

        if handed_down is None:
            raise AssertionError(
                "Expected the investigation to be handed a way to ask what people "
                "told the incident, and it was handed none."
            )

        told = handed_down()

        if asked != [incident_id]:
            raise AssertionError(
                f"Expected the question handed down to ask about incident "
                f"[{incident_id}], and it asked about {asked}."
            )

        if told != expected:
            raise AssertionError(
                f"Expected the question handed down to answer with the "
                f"{len(expected)} lead(s) the thread holds, and it answered {told}."
            )

        return True

    return assertion


def _the_weighings_recorded_were(expected: list[ThreadMessage],
                                 record_weighing: MagicMock) -> Assertion[StateDelta]:
    def assertion(dont_care_delta: StateDelta) -> bool:
        recorded = [call.args[0] for call in record_weighing.call_args_list]

        if recorded != expected:
            raise AssertionError(
                f"Expected the {len(expected)} weighing(s) the investigation "
                f"returned to be recorded, in order, and what was recorded was "
                f"{recorded}."
            )

        return True

    return assertion


def _nothing_was_reached_after_the_stop(*collaborators: MagicMock) -> Assertion[StateDelta]:
    def assertion(dont_care_delta: StateDelta) -> bool:
        reached = [collaborator for collaborator in collaborators if collaborator.called]

        if reached:
            raise AssertionError(
                f"Expected nothing to be read or recorded once the investigation "
                f"stopped, and {len(reached)} of {len(collaborators)} were reached."
            )

        return True

    return assertion


def _the_question_handed_down_asks_about(investigate: MagicMock,
                                         asked: list[str],
                                         incident_id: str) -> Assertion[StateDelta]:
    def assertion(dont_care_delta: StateDelta) -> bool:
        handed_down = investigate.call_args.kwargs.get("still_wanted")

        if handed_down is None:
            raise AssertionError(
                "Expected the investigation to be handed a way to ask whether it "
                "is still wanted, and it was handed none."
            )

        handed_down()

        if asked != [incident_id]:
            raise AssertionError(
                f"Expected the question handed down to ask about incident "
                f"[{incident_id}], and it asked about {asked}."
            )

        return True

    return assertion


def _the_investigation_disproved_the_alarm(investigate: MagicMock,
                                           *candidates: Hypothesis) -> None:
    """An investigation whose window held none of what the alarm claimed.

    The candidates are still handed back, because findings always carry at
    least one - the point of the cases below is that this node does nothing
    with them.
    """
    investigate.return_value = investigation_agent.Findings(
        candidates=list(candidates),
        already_read=[],
        minutes_since_the_onset=MinutesSinceTheOnset.READ,
        disproof=A_DISPROOF
    )


def _the_investigation_weighed(investigate: MagicMock,
                               weighed: list[ThreadMessage],
                               *candidates: Hypothesis) -> None:
    investigate.return_value = investigation_agent.Findings(
        candidates=list(candidates),
        already_read=[],
        minutes_since_the_onset=MinutesSinceTheOnset.READ,
        leads_weighed=weighed
    )


def _the_investigation_returned(investigate: MagicMock,
                                *candidates: Hypothesis) -> None:
    investigate.return_value = investigation_agent.Findings(
        candidates=list(candidates),
        already_read=[],
        minutes_since_the_onset=MinutesSinceTheOnset.READ
    )


def _the_investigation_dated_the_incident(
        investigate: MagicMock,
        onset: EstablishedOnset,
        *candidates: Hypothesis,
        minutes: MinutesSinceTheOnset = MinutesSinceTheOnset.READ,
        deployment_changes: dict[str, DeploymentChanges] | None = None) -> None:
    investigate.return_value = investigation_agent.Findings(
        candidates=list(candidates),
        already_read=[],
        minutes_since_the_onset=minutes,
        onset=onset,
        deployment_changes=deployment_changes or {}
    )


def _the_investigation_recorded_the_placement(investigate: MagicMock,
                                              placement: RecordedPlacement,
                                              *candidates: Hypothesis) -> None:
    investigate.return_value = investigation_agent.Findings(
        candidates=list(candidates),
        already_read=[],
        minutes_since_the_onset=MinutesSinceTheOnset.READ,
        placement=placement
    )


def _the_investigation_read_what_deployments_changed(
        investigate: MagicMock,
        deployment_changes: dict[str, DeploymentChanges],
        *candidates: Hypothesis) -> None:
    investigate.return_value = investigation_agent.Findings(
        candidates=list(candidates),
        already_read=[],
        minutes_since_the_onset=MinutesSinceTheOnset.READ,
        deployment_changes=deployment_changes
    )


def _the_placement_is_sent_on_as_unread(given: IncidentState) -> Assertion[StateDelta]:
    """Sent on as `None`, rather than left out of the update.

    Left out, the state would keep whatever an earlier round put there - which
    is the failure this asks about, and which `None` read off the delta itself
    could not tell from a node that never mentioned the field.
    """
    def assertion(delta: StateDelta) -> bool:
        updates = delta.as_updates(given)
        sent = updates["evidence"].placement if "evidence" in updates else "nothing about it"

        if sent is not None:
            raise AssertionError(
                f"Expected the placement to be sent on as unread, and the round "
                f"sent {sent!r}."
            )

        return True

    return assertion


def _the_investigation_said_of_the_minutes(investigate: MagicMock,
                                           minutes: MinutesSinceTheOnset,
                                           *candidates: Hypothesis) -> None:
    """An investigation that says of the incident's own minutes what `minutes` does.

    None published is the shape a monitoring blind spot produces: readings up to the
    minute before the onset and none at or after it. Not read is a metrics source that
    never answered. What matters to this node is only that the findings say which, and
    that the saying reaches the windows it asks over and the gate.
    """
    investigate.return_value = investigation_agent.Findings(
        candidates=list(candidates),
        already_read=[],
        minutes_since_the_onset=minutes
    )


def _an_attempt_to(identity: ActionIdentity) -> Attempt:
    return Attempt(identity=identity, enabled=False, occurred_at="2026-08-29T16:00:00Z")


def _the_round_was_handed(expected: int) -> Assertion[StateDelta]:
    def assertion(result: StateDelta) -> bool:
        if result.attempts_handed != expected:
            raise AssertionError(
                f"Expected the round to keep that it was handed [{expected}] "
                f"attempt(s), got [{result.attempts_handed}]."
            )

        return True

    return assertion


def _the_round_spent_the_list() -> Assertion[StateDelta]:
    """No candidate left under test, and not a round that found nothing.

    Both, because each alone is true of another round as well: a round that
    named no cause leaves nothing under test either, and one with a candidate
    to try does not report finding nothing.
    """
    def assertion(result: StateDelta) -> bool:
        candidates = result.candidates or []

        if not candidates or result.candidate_index != len(candidates) \
                or isinstance(result.ending, NothingWorthTrying):
            raise AssertionError(
                f"Expected the round to leave no candidate of its {len(candidates)} "
                f"under test without reporting nothing worth trying, it left the "
                f"index at [{result.candidate_index}] and the ending "
                f"[{result.ending!r}]."
            )

        return True

    return assertion


def _every_candidate_was_recorded(expected: list[Hypothesis],
                                  record_hypothesis: MagicMock) -> Assertion[object]:
    def assertion(dont_care_result: object) -> bool:
        recorded = [call.args[0] for call in record_hypothesis.call_args_list]
        if recorded != expected:
            raise AssertionError(
                f"Expected {len(expected)} candidate(s) recorded, got {len(recorded)}"
            )

        return True

    return assertion


def _the_investigation_was_told(field: str,
                                expected: object,
                                investigate: MagicMock) -> Assertion[object]:
    def assertion(dont_care_result: object) -> bool:
        told = investigate.call_args.kwargs[field]
        if told != expected:
            raise AssertionError(
                f"Expected the investigation to be told [{field}] = {expected}, "
                f"it was told {told}"
            )

        return True

    return assertion
