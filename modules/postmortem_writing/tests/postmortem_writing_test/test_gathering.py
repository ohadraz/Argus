"""Turning what an incident left on its record back into one incident.

What it is handed is the incident read whole - its own row, the account it
published, the candidates it ranked, the actions it took, the leads people gave
it and the thread it was told in - and what each part means to a write-up is
worked out here. Reading those parts, each in its order, is the record's work
and its suite's; every case here states them.

Nothing here is derived or judged. Every value comes from something that was
recorded while it was happening - which is the point: what happened was
decided then, and a postmortem re-deciding it from conclusions would be
writing a different incident.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from typing import NamedTuple

import pytest
from argus_testkit import Assertion, Scenario, all_of, the_answer_was
from argus_testkit.assertions import an_error_was_raised, the_error_mentioned
from argus_testkit.scenario import attempting
from conversation_contract import Meaning, Report, ReportChannel, Standing, ThreadMessage, Weighing
from core import new_id, parse_iso, to_iso
from core.models import (
    IncidentStatus,
    RecordedReference,
    Reference,
    a_chat_message,
    a_chat_thread,
)
from core.stored import NOT_RECORDED
from evidence_contract import (
    LATENCIES,
    THE_MEMORY,
    ChangeEvent,
    ChangeKind,
    DatedEntry,
    DeploymentChanges,
    DeploymentComparison,
    FileRead,
    FileStatus,
    FlagChange,
    Ownership,
    ServiceDependency,
    Side,
    as_a_change,
)
from fix_contract import CodeUse, FileAsItRan, FixOutcome, OpenedPullRequest
from incident_events import (
    ASKING_THE_FLAG_PROVIDER,
    ActionRecommended,
    ActionRefused,
    ActionTaken,
    Actor,
    AgentInvoked,
    AlarmDisproven,
    AlertAcknowledged,
    AnchoredOnTheAlarm,
    ChangesRetrieved,
    DeploymentChangesRead,
    FixAttempted,
    FlagChangesRetrieved,
    HypothesisFormed,
    IncidentEvent,
    IncidentRemembered,
    LeadWeighed,
    LogsRetrieved,
    MessageUnderstood,
    OnsetDetected,
    PersonWrote,
    QuestionAnswered,
    RecalledIncident,
    RecoveryChecked,
    RememberingFailed,
    ResolutionOffered,
    RetrievalRequested,
    RetrievalUnanswered,
    SimilarIncidentsRecalled,
    StatusChanged,
    VerdictReached,
    WithdrawalOffered,
)
from investigation_contract import ChannelReading, FailureMode, Hypothesis, RetrievalChannel
from mitigation_contract import (
    DISCARD_CACHE_ENTRIES,
    PIN_AUTOSCALER,
    PIN_TO_ACCELERATOR,
    REVERT_FEATURE_FLAG,
    ROLL_BACK_DEPLOYMENT,
    SCALE_OUT,
    AcceleratorPinUndo,
    ActionIdentity,
    ActionProgress,
    ActionType,
    AutoscalerUndo,
    DeploymentRef,
    DeploymentRollbackUndo,
    FlagUndo,
    Planned,
    Refusal,
    ReplicaUndo,
    TakenAction,
    UndoDescriptor,
    Undone,
    Verdict,
    WhatWasTried,
    leaves_something_to_put_back,
    what_is_recommended,
    what_to_do,
    why_it_was_refused,
)
from postmortem_contract import FirstTold, ForCandidate, IncidentSnapshot
from postmortem_writing import CandidateRecord, DeploymentChangesRecord, IncidentEvidence
from postmortem_writing.gathering import gather_evidence

from postmortem_writing_test.framework.builders import (
    DONT_CARE_INCIDENT_ID,
    ENDED_AT,
    STARTED_AT,
    THE_CHAT_PLATFORM,
    UNTIL_ITS_LINE_IS_SAID,
    a_logged_entry,
    an_alert,
    an_ended_incident,
    an_incident_snapshot,
)

# A window a read covered, and what a read that found no change of any kind
# rules out - mirroring narration's lead for it - or nothing at all.
SOME_WINDOW_START, SOME_WINDOW_END = "2026-09-02T11:30:00Z", "2026-09-02T12:30:00Z"
NO_CHANGE_OF_ANY_KIND = "A deploy, release or flag change on the service"
RULES_OUT_NOTHING = ""

# When an action a case never asks the moment of was taken.
DONT_CARE_TAKEN_AT = parse_iso("2026-09-02T11:52:00Z")
# How long before an action's announcement its claim was written: long enough
# that the two fall in different minutes.
SOME_GAP_BEFORE_THE_ANNOUNCEMENT = timedelta(seconds=46)

# A message a person wrote in the incident's thread. Any reference does.
SOME_MESSAGE = Reference(source="some-chat", kind="some-kind", value="some-message")

# The flag the actions here act on. Any name does.
SOME_FLAG = "monthly-spend-feature"
# What the watch found that left a change owing its put-back, in its words.
SOME_FINDING = "the rule that fired was still firing when the time it allows ran out"
# How a refuted change the incident was ended before is said to stand: not put
# back, and why, and that it is still out there.
NOT_PUT_BACK = ("did not help, and was not put back: the incident was ended before "
                "it could be, so it is still in place")
# When the walk recorded a change made, in the cases that read nothing of it.
DONT_CARE_MOMENT_IT_WAS_MADE = DONT_CARE_TAKEN_AT

SOME_OTHER_FLAG = "legacy-checkout-fallback"

# A rollback that suspended the sync of an application that had been syncing
# itself - the change a person can make their own while the suspension stands.
A_ROLLBACK_THAT_SUSPENDED_SYNC = DeploymentRollbackUndo(
    service="io-shop",
    was_on=DeploymentRef(id="2", revision="7c3ca00c7528df68d533f6e87acd4f23a55ab342"),
    rolled_back_to=DeploymentRef(id="1", revision="544cef36a8eaf45c5b030c3d5c21473d8176cef3"),
    was_reconciling_itself=True,
    deployed_as=None
)

# The same rollback of an application whose sync somebody had already stopped.
A_ROLLBACK_THAT_FOUND_SYNC_OFF = A_ROLLBACK_THAT_SUSPENDED_SYNC.model_copy(
    update={"was_reconciling_itself": False})

# A rollback nobody can say was made, named in neither tense.
ROLLING_BACK_IN_NO_TENSE = f"Rolling {SOME_FLAG} back"

# Every state a row leaves a change in doubt in: a claim nobody answered, one
# a walk could not answer, and a write whose answer was lost - which its attempt
# did end, with a verdict of its own.
IN_DOUBT = [
    pytest.param(ActionProgress.CLAIMED, None, id="claimed"),
    pytest.param(ActionProgress.UNKNOWN, None, id="unknown"),
    pytest.param(ActionProgress.NOT_PERFORMED, Verdict.ESCALATED, id="its-answer-lost")
]

# How a flag's change is said that the provider did not show when Argus asked
# after it: what was found, and nothing of whether it was ever made.
NOT_THERE_WHEN_ASKED_AFTER = ("the change was not there when Argus asked after it, so nothing "
                              "was put back")

# How a refuted change the walk never put back reached its record's last step:
# completed while still owed back, the ordinary stop; or completed from made,
# where the write saying it was owed back failed, or the one saying it was made
# did - the walk carries on past both. What it says has to be the same, since
# the change is out there either way.
EVERY_ATTEMPT_A_STOPPED_PUT_BACK_LEAVES = [
    pytest.param(lambda: _an_action_owed_back(completed_as=Verdict.REFUTED),
                 id="completed-while-owed-back"),
    pytest.param(lambda: _an_action_taken(ROLL_BACK_DEPLOYMENT, Verdict.REFUTED,
                                          A_ROLLBACK_THAT_SUSPENDED_SYNC),
                 id="completed-from-made")
]


@pytest.mark.unit
def test_the_evidence_spans_the_incident_from_its_start_to_its_end() -> None:
    # The window every figure in the document is measured over. Taken from the
    # incident's own row rather than from the last thing logged, so it does not
    # move when something is written late.
    Scenario() \
        .given(
            an_incident := an_ended_incident()
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _spans_the_incident(an_incident)
        )


@pytest.mark.unit
def test_the_evidence_is_alerted_when_the_alert_says_it_fired() -> None:
    # Its sender's own date, which delivery comes after: a sender groups and
    # waits before it sends.
    some_firing = parse_iso("2026-10-11T14:03:00Z")

    Scenario() \
        .given(
            an_incident := an_ended_incident(alert=an_alert(started_at=some_firing))
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).alerted_at
        ) \
        .then(
            the_answer_was(some_firing)
        )


@pytest.mark.unit
def test_an_alert_that_dates_nothing_is_alerted_when_the_incident_opened() -> None:
    Scenario() \
        .given(
            an_incident := an_ended_incident(alert=an_alert(started_at=None))
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).alerted_at
        ) \
        .then(
            the_answer_was(an_incident.created_at)
        )


@pytest.mark.unit
def test_the_evidence_carries_the_candidates_the_investigation_ranked() -> None:
    # Including the ones never tried. An investigation that was confident and
    # right and one that ran out of options look identical from their outcome,
    # and the difference is most of what the walk has to say.
    some_cause = "the checkout fallback flag was switched off"
    some_failure_mode = FailureMode.FEATURE_FLAG_TOGGLE
    dont_care_confidence = 0.8

    Scenario() \
        .given(
            an_incident := an_ended_incident(candidates=[Hypothesis(
                incident_id=DONT_CARE_INCIDENT_ID,
                summary=some_cause,
                failure_mode=some_failure_mode,
                confidence=dont_care_confidence,
                supporting_evidence=[]
            )])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _mentions_among(
                lambda evidence: [candidate.summary for candidate in evidence.candidates],
                some_cause
            )
        )


@pytest.mark.unit
def test_a_candidate_carries_what_it_blamed_and_what_became_of_it() -> None:
    # The trigger is the change the confirmed candidate blamed, so the
    # candidate has to arrive as the values it was recorded with - its subject,
    # the two ends of the change, and the verdict - rather than as a sentence
    # the document would have to take apart again.
    some_confidence = 0.8

    Scenario() \
        .given(
            an_incident := an_ended_incident(candidates=[Hypothesis(
                incident_id=DONT_CARE_INCIDENT_ID,
                summary="a flag change on account pages",
                failure_mode=FailureMode.FEATURE_FLAG_TOGGLE,
                confidence=some_confidence,
                supporting_evidence=[],
                subject=SOME_FLAG,
                from_state="off",
                to_state="on",
                tested=True,
                result=Verdict.CONFIRMED.value
            )])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _carries_the_candidates([CandidateRecord(
                summary="a flag change on account pages",
                failure_mode=FailureMode.FEATURE_FLAG_TOGGLE,
                confidence=some_confidence,
                subject=SOME_FLAG,
                from_state="off",
                to_state="on",
                tested=True,
                result=Verdict.CONFIRMED,
                took_away=None
            )])
        )


@pytest.mark.unit
def test_a_candidate_carries_the_service_it_blames() -> None:
    # Only the alerting service's deploys are read, so a cause in another
    # service is one whose changes nobody looked at - which the document says,
    # and can only say knowing which service that is.
    Scenario() \
        .given(
            an_incident := an_ended_incident(candidates=[Hypothesis(
                incident_id=DONT_CARE_INCIDENT_ID,
                summary="dont care",
                failure_mode=FailureMode.INTERNAL_DEPENDENCY_FAILURE,
                confidence=0.8,
                supporting_evidence=[],
                subject="pricing.timeoutMs",
                faulting_service="io-pricing"
            )])
        ) \
        .when(
            lambda: [candidate.faulting_service for candidate in
                     gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).candidates]
        ) \
        .then(
            the_answer_was(["io-pricing"])
        )


@pytest.mark.unit
def test_the_evidence_carries_the_service_the_alert_named() -> None:
    # Whose deploys were read: the investigation reads the alerting service's
    # and no other.
    some_service = "some-service"

    Scenario() \
        .given(
            an_incident := an_ended_incident(alert=an_alert(service=some_service))
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).service
        ) \
        .then(
            the_answer_was(some_service)
        )


@pytest.mark.unit
def test_a_line_that_formed_candidates_names_them_among_the_evidence_s_own() -> None:
    # So the write-up can point at a candidate under its own label rather than
    # say it twice. By the hypothesis each line formed, not by counting: the
    # candidates are listed across every round, and a line forms only its own
    # round's - here the second round's, which a count from the line's own
    # first would number from one.
    Scenario() \
        .given(
            the_first := _a_candidate(confidence=0.5, rank=1, number=1),
            the_second := _a_candidate(confidence=0.5, rank=2, number=2),
            the_second_rounds := _a_candidate(confidence=0.5, rank=1, number=3),
            an_incident := an_ended_incident(
                candidates=[the_first, the_second, the_second_rounds],
                followed_by=[
                    _said_formed(the_first),
                    _said_formed(the_second),
                    StatusChanged(incident_id=DONT_CARE_INCIDENT_ID,
                                  to_status=IncidentStatus.INVESTIGATING,
                                  reported=None),
                    _said_formed(the_second_rounds)
                ]
            )
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _the_lines_name_the_candidates([[0, 1], [2]])
        )


@pytest.mark.unit
def test_a_line_acting_for_a_candidate_says_where_it_sits_and_how_the_line_names_it() -> None:
    # So the write-up can name it by its label rather than by the narration's
    # words for it. By the hypothesis the line acted for, as a line forming
    # candidates is found - here the second, which the line names #2.
    Scenario() \
        .given(
            the_first := _a_candidate(confidence=0.5, rank=1, number=1),
            the_second := _a_candidate(confidence=0.5, rank=2, number=2),
            an_incident := an_ended_incident(
                candidates=[the_first, the_second],
                followed_by=[
                    _said_formed(the_first),
                    _said_formed(the_second),
                    ActionRefused(incident_id=DONT_CARE_INCIDENT_ID,
                                  hypothesis_id=the_second.id, candidate_number=2,
                                  refusal=Refusal.NOTHING_COULD_CONFIRM_IT)
                ]
            )
        ) \
        .when(
            lambda: [entry.for_candidate for entry in
                     gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).timeline
                     if entry.for_candidate is not None]
        ) \
        .then(
            the_answer_was([ForCandidate(place=1, said_as="candidate cause #2")])
        )


@pytest.mark.unit
def test_a_candidate_the_record_does_not_hold_is_given_no_place_and_costs_no_evidence() -> None:
    # A place is looked up by id among the candidates the record holds, and one
    # that is not there would raise - losing the whole write-up to a single line
    # or row. So each says what it says and points nowhere: the line that formed
    # the candidate, the line that acted for it, and the action itself.
    the_missing_cause = "a cause the record does not hold"
    the_missing_number = 2

    Scenario() \
        .given(
            the_held := _a_candidate("the cause the record holds", number=1),
            the_attempt := _an_action_taken(REVERT_FEATURE_FLAG, Verdict.CONFIRMED,
                                            FlagUndo(flag=SOME_FLAG, was_enabled=True),
                                            the_missing_cause, number=the_missing_number),
            an_incident := an_ended_incident(
                candidates=[the_held],
                actions=[the_attempt.action],
                followed_by=[
                    _said_formed(the_attempt.candidate),
                    ActionTaken(incident_id=DONT_CARE_INCIDENT_ID,
                                hypothesis_id=the_attempt.candidate.id,
                                candidate_number=the_missing_number,
                                action_type=REVERT_FEATURE_FLAG,
                                subject=SOME_FLAG)
                ]
            )
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(all_of(
            _the_timeline_closes_on_lines_without_a_place(
                the_missing_cause, f"candidate cause #{the_missing_number}"),
            _its_one_action_carries_no_candidate()
        ))


@pytest.mark.unit
def test_a_line_about_an_earlier_incident_names_it_for_the_document_to_lead_there() -> None:
    # The walk page leads a reader to the earlier incident memory found, and the
    # document can only if its line says which incident it is about: the id in
    # the sentence is no name to look up by hand.
    the_earlier_incident = "3f2b1a09-0000-4000-8000-00000000000a"

    Scenario() \
        .given(
            some_recall := SimilarIncidentsRecalled(
                incident_id=DONT_CARE_INCIDENT_ID,
                recalled=[RecalledIncident(incident_id=the_earlier_incident, tried=[])]),
            an_incident := an_ended_incident(followed_by=[some_recall])
        ) \
        .when(
            lambda: [entry.names_incident for entry in
                     gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).timeline
                     if entry.names_incident is not None]
        ) \
        .then(
            the_answer_was([the_earlier_incident])
        )


@pytest.mark.unit
def test_the_evidence_carries_the_log_entries_the_incident_read() -> None:
    # From the published account rather than from the log store, which has
    # moved on. What the model explains has to be what Argus actually saw.
    some_window_start = "2026-09-02T11:30:00Z"
    some_window_end = "2026-09-02T12:30:00Z"
    some_log_line = "2026-09-02T12:04:00Z ERROR checkout: fallback unavailable"

    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                LogsRetrieved(
                    incident_id=DONT_CARE_INCIDENT_ID,
                    window_start=some_window_start,
                    window_end=some_window_end,
                    entries=[a_logged_entry(some_log_line)]
                )
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _carries_the_log_entries([a_logged_entry(some_log_line)])
        )


@pytest.mark.unit
def test_an_entry_read_again_by_a_wider_read_is_read_once() -> None:
    # An investigation that widens its window reads the minutes it has already
    # read, and an entry counted once per read is a failure counted twice. Each
    # is kept as often as one read returned it - so a re-read adds nothing
    # and two replicas logging in one minute still count as two.
    a_failure = a_logged_entry("2026-09-02T12:04:00Z ERROR checkout: fallback unavailable")
    another = a_logged_entry("2026-09-02T12:05:00Z WARN checkout: error rate at 30.00%")
    a_later_one = a_logged_entry("2026-09-02T12:06:00Z ERROR checkout: fallback unavailable")

    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                LogsRetrieved(
                    incident_id=DONT_CARE_INCIDENT_ID,
                    window_start="2026-09-02T12:00:00Z",
                    window_end="2026-09-02T12:05:30Z",
                    entries=[a_failure, a_failure, another]
                ),
                LogsRetrieved(
                    incident_id=DONT_CARE_INCIDENT_ID,
                    window_start="2026-09-02T11:30:00Z",
                    window_end="2026-09-02T12:30:00Z",
                    entries=[a_failure, another, a_later_one]
                )
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _carries_the_log_entries([a_failure, a_failure, another, a_later_one])
        )


@pytest.mark.unit
def test_one_text_logged_at_two_times_is_two_entries() -> None:
    # A store that dates its entries itself hands over texts that name no time, so
    # a failure logged again reads word for word as it did the first time.
    some_failure = '{"level": "ERROR", "message": "fallback unavailable"}'
    the_first = DatedEntry(at=parse_iso("2026-09-02T12:04:00Z"), text=some_failure)
    the_second = DatedEntry(at=parse_iso("2026-09-02T12:05:00Z"), text=some_failure)

    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                LogsRetrieved(incident_id=DONT_CARE_INCIDENT_ID,
                              window_start="2026-09-02T12:00:00Z",
                              window_end="2026-09-02T12:04:30Z",
                              entries=[the_first]),
                LogsRetrieved(incident_id=DONT_CARE_INCIDENT_ID,
                              window_start="2026-09-02T12:00:00Z",
                              window_end="2026-09-02T12:05:30Z",
                              entries=[the_first, the_second])
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _carries_the_log_entries([the_first, the_second])
        )


@pytest.mark.unit
def test_the_log_entries_are_carried_in_the_order_each_was_first_read() -> None:
    # Two entries of one minute have no other order than the one the read gave
    # them, and a later read returning one of them again moves neither.
    the_entry_read_first = a_logged_entry(
        "2026-09-02T12:04:00Z WARN checkout: error rate at 30.00%")
    the_entry_read_second = a_logged_entry(
        "2026-09-02T12:04:00Z ERROR checkout: fallback unavailable")
    an_entry_only_the_later_read_returned = a_logged_entry(
        "2026-09-02T12:06:00Z ERROR checkout: gave up")

    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                LogsRetrieved(incident_id=DONT_CARE_INCIDENT_ID,
                              window_start=SOME_WINDOW_START,
                              window_end=SOME_WINDOW_END,
                              entries=[the_entry_read_first, the_entry_read_second]),
                LogsRetrieved(incident_id=DONT_CARE_INCIDENT_ID,
                              window_start=SOME_WINDOW_START,
                              window_end=SOME_WINDOW_END,
                              entries=[the_entry_read_first, an_entry_only_the_later_read_returned])
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _carries_the_log_entries([the_entry_read_first, the_entry_read_second,
                                    an_entry_only_the_later_read_returned])
        )


@pytest.mark.unit
def test_the_evidence_carries_where_the_furthest_read_of_the_logs_ended() -> None:
    # Where the lines stop is as often where the reading stopped as where the
    # service did, and nothing in a line says which. The furthest end of any
    # read, since nothing after it was read - whatever order the reads came in.
    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                LogsRetrieved(
                    incident_id=DONT_CARE_INCIDENT_ID,
                    window_start="2026-09-02T11:30:00Z",
                    window_end="2026-09-02T12:30:00Z",
                    entries=[]
                ),
                LogsRetrieved(
                    incident_id=DONT_CARE_INCIDENT_ID,
                    window_start="2026-09-02T12:00:00Z",
                    window_end="2026-09-02T12:05:30Z",
                    entries=[]
                )
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _the_logs_were_read_until(parse_iso("2026-09-02T12:30:00Z"))
        )


@pytest.mark.unit
def test_an_incident_that_read_no_logs_says_no_reading_of_them_ended() -> None:
    Scenario() \
        .given(
            an_incident := an_ended_incident()
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _the_logs_were_read_until(None)
        )


@pytest.mark.unit
def test_the_entries_a_read_narrowed_to_a_text_returned_are_among_the_log_entries() -> None:
    # Narrowed, a read returns fewer entries, and every one it returns is a thing
    # the service logged: true evidence, carried as a whole read's are.
    some_narrowing = "fallback unavailable"
    some_log_line = f"2026-09-02T12:04:00Z ERROR checkout: {some_narrowing}"

    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                LogsRetrieved(
                    incident_id=DONT_CARE_INCIDENT_ID,
                    window_start=SOME_WINDOW_START,
                    window_end=SOME_WINDOW_END,
                    entries=[a_logged_entry(some_log_line)],
                    containing=some_narrowing
                )
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _carries_the_log_entries([a_logged_entry(some_log_line)])
        )


@pytest.mark.unit
def test_a_read_narrowed_to_a_text_past_the_last_whole_one_moves_no_reading_end() -> None:
    # Only a whole read speaks to what is absent: past where the whole reads
    # ended, a line a narrowed read did not return may still have been logged,
    # and "nothing after that was read" would say it was not.
    some_whole_reading_end = parse_iso(SOME_WINDOW_END)
    some_narrowed_reading_end = to_iso(some_whole_reading_end + timedelta(minutes=30))
    dont_care_narrowing = "fallback unavailable"

    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                LogsRetrieved(
                    incident_id=DONT_CARE_INCIDENT_ID,
                    window_start=SOME_WINDOW_START,
                    window_end=SOME_WINDOW_END,
                    entries=[]
                ),
                LogsRetrieved(
                    incident_id=DONT_CARE_INCIDENT_ID,
                    window_start=SOME_WINDOW_START,
                    window_end=some_narrowed_reading_end,
                    entries=[],
                    containing=dont_care_narrowing
                )
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _the_logs_were_read_until(some_whole_reading_end)
        )


@pytest.mark.unit
def test_an_incident_that_read_the_logs_only_narrowed_says_no_whole_reading_of_them_ended(
) -> None:
    dont_care_narrowing = "fallback unavailable"

    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                LogsRetrieved(
                    incident_id=DONT_CARE_INCIDENT_ID,
                    window_start=SOME_WINDOW_START,
                    window_end=SOME_WINDOW_END,
                    entries=[],
                    containing=dont_care_narrowing
                )
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _the_logs_were_read_until(None)
        )


@pytest.mark.unit
def test_the_evidence_carries_each_text_the_logs_were_narrowed_to_once_as_first_asked() -> None:
    # What tells a reader which lines a read left out: any without one of
    # these. A text asked again is one text, and a whole read narrows nothing.
    some_narrowing = "fallback unavailable"
    another_narrowing = "checkout"

    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                LogsRetrieved(incident_id=DONT_CARE_INCIDENT_ID, window_start=SOME_WINDOW_START,
                              window_end=SOME_WINDOW_END, entries=[],
                              containing=some_narrowing),
                LogsRetrieved(incident_id=DONT_CARE_INCIDENT_ID, window_start=SOME_WINDOW_START,
                              window_end=SOME_WINDOW_END, entries=[]),
                LogsRetrieved(incident_id=DONT_CARE_INCIDENT_ID, window_start=SOME_WINDOW_START,
                              window_end=SOME_WINDOW_END, entries=[],
                              containing=another_narrowing),
                LogsRetrieved(incident_id=DONT_CARE_INCIDENT_ID, window_start=SOME_WINDOW_START,
                              window_end=SOME_WINDOW_END, entries=[],
                              containing=some_narrowing)
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _the_logs_were_narrowed_to([some_narrowing, another_narrowing])
        )


@pytest.mark.unit
def test_an_incident_that_read_the_logs_whole_carries_nothing_they_were_narrowed_to() -> None:
    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                LogsRetrieved(
                    incident_id=DONT_CARE_INCIDENT_ID,
                    window_start=SOME_WINDOW_START,
                    window_end=SOME_WINDOW_END,
                    entries=[]
                )
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _the_logs_were_narrowed_to([])
        )


@pytest.mark.unit
def test_the_evidence_carries_where_the_furthest_read_of_the_changes_ended() -> None:
    # What tells a change only the walk found, made past the end of the
    # investigation's reads, from one a read should have returned. The furthest
    # end of any read, whatever order the reads came in.
    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                ChangesRetrieved(
                    incident_id=DONT_CARE_INCIDENT_ID,
                    window_start="2026-09-02T11:30:00Z",
                    window_end="2026-09-02T12:30:00Z",
                    changes=[]
                ),
                ChangesRetrieved(
                    incident_id=DONT_CARE_INCIDENT_ID,
                    window_start="2026-09-02T12:00:00Z",
                    window_end="2026-09-02T12:05:30Z",
                    changes=[]
                )
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _the_changes_were_read_until(parse_iso("2026-09-02T12:30:00Z"))
        )


@pytest.mark.unit
def test_an_incident_that_read_no_changes_says_no_reading_of_them_ended() -> None:
    Scenario() \
        .given(
            an_incident := an_ended_incident()
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _the_changes_were_read_until(None)
        )


@pytest.mark.unit
def test_the_evidence_carries_the_changes_the_investigation_read() -> None:
    # What dates the trigger: the change the confirmed candidate blamed is one
    # of these, and the moment it was made is the one the record holds - not a
    # moment the document estimates.
    some_change = ChangeEvent(kind=ChangeKind.FLAG_TOGGLE,
                              occurred_at=parse_iso("2026-09-02T11:49:52Z"),
                              reference=SOME_FLAG,
                              summary="enabled at 40%")

    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                ChangesRetrieved(
                    incident_id=DONT_CARE_INCIDENT_ID,
                    window_start="2026-09-02T10:00:00Z",
                    window_end="2026-09-02T12:30:00Z",
                    changes=[some_change]
                )
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _carries_the_changes([some_change])
        )


@pytest.mark.unit
def test_a_change_two_reads_both_held_is_carried_once_where_it_was_first_read() -> None:
    # One change is one change. A later round re-reads a window overlapping the
    # first, and a change carried once per read gets a label per read - so the
    # numbering would depend on whether the first read happened to reach it.
    the_flip = ChangeEvent(kind=ChangeKind.FLAG_TOGGLE,
                           occurred_at=parse_iso("2026-09-02T11:49:52Z"),
                           reference=SOME_FLAG,
                           summary="switched on")
    the_revert = ChangeEvent(kind=ChangeKind.FLAG_TOGGLE,
                             occurred_at=parse_iso("2026-09-02T11:51:10Z"),
                             reference=SOME_FLAG,
                             summary="switched off")

    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                ChangesRetrieved(
                    incident_id=DONT_CARE_INCIDENT_ID,
                    window_start="2026-09-02T10:00:00Z",
                    window_end="2026-09-02T11:50:00Z",
                    changes=[the_flip]
                ),
                ChangesRetrieved(
                    incident_id=DONT_CARE_INCIDENT_ID,
                    window_start="2026-09-02T11:30:00Z",
                    window_end="2026-09-02T12:30:00Z",
                    changes=[the_flip, the_revert]
                )
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _carries_the_changes([the_flip, the_revert])
        )


@pytest.mark.unit
def test_changes_made_at_one_instant_are_carried_in_the_order_they_were_read() -> None:
    # Their moments cannot order them, and a change is labelled by its place
    # among the changes: placed any other way, a label would name another.
    the_instant = "2026-09-02T11:49:52Z"
    the_change_read_first = ChangeEvent(kind=ChangeKind.FLAG_TOGGLE,
                                        occurred_at=parse_iso(the_instant),
                                        reference=SOME_FLAG,
                                        summary="switched on")
    the_change_read_second = ChangeEvent(kind=ChangeKind.FLAG_TOGGLE,
                                         occurred_at=parse_iso(the_instant),
                                         reference=SOME_OTHER_FLAG,
                                         summary="switched on")

    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                ChangesRetrieved(incident_id=DONT_CARE_INCIDENT_ID,
                                 window_start=SOME_WINDOW_START,
                                 window_end=SOME_WINDOW_END,
                                 changes=[the_change_read_first, the_change_read_second])
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _carries_the_changes([the_change_read_first, the_change_read_second])
        )


@pytest.mark.unit
def test_a_flag_change_only_the_walk_read_is_carried_once_in_its_place_in_time() -> None:
    # The walk acts on the flag history it reads over a window of its own, and a
    # write-up has to be able to cite the change Argus acted on - so a flag
    # switched outside the investigation's window is carried too, where it falls
    # in time among the rest; and a change both of them read is still one change.
    the_flip = FlagChange(flag=SOME_FLAG, enabled=True,
                          occurred_at=parse_iso("2026-09-02T11:49:52Z"))
    the_flip_only_the_walk_read = FlagChange(flag=SOME_OTHER_FLAG,
                                             enabled=True,
                                             occurred_at=parse_iso("2026-09-02T11:20:00Z"))

    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                ChangesRetrieved(
                    incident_id=DONT_CARE_INCIDENT_ID,
                    window_start="2026-09-02T11:30:00Z",
                    window_end="2026-09-02T12:30:00Z",
                    changes=[as_a_change(the_flip)]
                ),
                FlagChangesRetrieved(
                    incident_id=DONT_CARE_INCIDENT_ID,
                    changes=[the_flip_only_the_walk_read, the_flip],
                    window_start=NOT_RECORDED,
                    window_end=NOT_RECORDED
                )
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _carries_the_changes([as_a_change(the_flip_only_the_walk_read),
                                  as_a_change(the_flip)])
        )


@pytest.mark.unit
def test_a_flag_change_only_the_walk_read_is_carried_as_the_walk_s_alone() -> None:
    # The Investigator never saw it, and listed among its reads with nothing to
    # tell them apart, a write-up credited the Investigator with ruling it out.
    # A change both of them read is the investigation's.
    the_flip = FlagChange(flag=SOME_FLAG, enabled=True,
                          occurred_at=parse_iso("2026-09-02T11:49:52Z"))
    the_flip_only_the_walk_read = FlagChange(flag=SOME_OTHER_FLAG,
                                             enabled=True,
                                             occurred_at=parse_iso("2026-09-02T11:20:00Z"))

    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                ChangesRetrieved(
                    incident_id=DONT_CARE_INCIDENT_ID,
                    window_start="2026-09-02T11:30:00Z",
                    window_end="2026-09-02T12:30:00Z",
                    changes=[as_a_change(the_flip)]
                ),
                FlagChangesRetrieved(
                    incident_id=DONT_CARE_INCIDENT_ID,
                    changes=[the_flip_only_the_walk_read, the_flip],
                    window_start=NOT_RECORDED,
                    window_end=NOT_RECORDED
                )
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _carries_as_the_walk_s_alone([as_a_change(the_flip_only_the_walk_read)])
        )


@pytest.mark.unit
def test_a_flag_change_two_of_the_walk_s_reads_held_is_carried_once() -> None:
    # The walk reads the flag history again each round, and one change is one
    # change however many of its own reads held it.
    the_flip = FlagChange(flag=SOME_FLAG, enabled=True,
                          occurred_at=parse_iso("2026-09-02T11:49:52Z"))

    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                FlagChangesRetrieved(incident_id=DONT_CARE_INCIDENT_ID, changes=[the_flip],
                                     window_start=NOT_RECORDED,
                                     window_end=NOT_RECORDED),
                FlagChangesRetrieved(incident_id=DONT_CARE_INCIDENT_ID, changes=[the_flip],
                                     window_start=NOT_RECORDED,
                                     window_end=NOT_RECORDED)
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(all_of(
            _carries_the_changes([as_a_change(the_flip)]),
            _carries_as_the_walk_s_alone([as_a_change(the_flip)])
        ))


@pytest.mark.unit
def test_the_changes_only_the_walk_read_are_carried_in_time_order() -> None:
    # In the order they were made, as every change is, whichever the flag
    # history gave first.
    the_earlier_flip = FlagChange(flag=SOME_FLAG, enabled=True,
                                  occurred_at=parse_iso("2026-09-02T11:20:00Z"))
    the_later_flip = FlagChange(flag=SOME_OTHER_FLAG, enabled=True,
                                occurred_at=parse_iso("2026-09-02T11:49:52Z"))

    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                FlagChangesRetrieved(incident_id=DONT_CARE_INCIDENT_ID,
                                     changes=[the_later_flip, the_earlier_flip],
                                     window_start=NOT_RECORDED,
                                     window_end=NOT_RECORDED)
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _carries_as_the_walk_s_alone([as_a_change(the_earlier_flip),
                                          as_a_change(the_later_flip)])
        )


@pytest.mark.unit
def test_changes_a_later_read_reached_further_back_for_are_carried_in_time_order() -> None:
    # A change is labelled by its place among the changes, and a later round
    # re-reads a window reaching further back than the first one did. Carried in
    # the order they were read, the change the first read found would keep its
    # place only until something earlier turned up - and a write-up citing it by
    # its label would then be naming another.
    the_flip = ChangeEvent(kind=ChangeKind.FLAG_TOGGLE,
                           occurred_at=parse_iso("2026-09-02T11:49:52Z"),
                           reference=SOME_FLAG,
                           summary="switched on")
    an_earlier_flip = ChangeEvent(kind=ChangeKind.FLAG_TOGGLE,
                                  occurred_at=parse_iso("2026-09-02T10:20:00Z"),
                                  reference=SOME_OTHER_FLAG,
                                  summary="switched on")

    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                ChangesRetrieved(
                    incident_id=DONT_CARE_INCIDENT_ID,
                    window_start="2026-09-02T11:30:00Z",
                    window_end="2026-09-02T12:30:00Z",
                    changes=[the_flip]
                ),
                ChangesRetrieved(
                    incident_id=DONT_CARE_INCIDENT_ID,
                    window_start="2026-09-02T10:00:00Z",
                    window_end="2026-09-02T12:30:00Z",
                    changes=[an_earlier_flip, the_flip]
                )
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _carries_the_changes([an_earlier_flip, the_flip])
        )


@pytest.mark.unit
def test_a_flag_change_from_once_the_walk_had_acted_is_not_carried() -> None:
    # A later round reads the flag history again with its far end open, and from
    # the first action on what it finds is the walk's own doing - told already
    # as an action, and no cause of the incident it was acting on.
    the_flip = FlagChange(flag=SOME_FLAG, enabled=True,
                          occurred_at=parse_iso("2026-09-02T11:49:52Z"))
    first_acted_at = parse_iso("2026-09-02T11:52:00Z")
    the_walks_own_revert = FlagChange(flag=SOME_FLAG,
                                      enabled=False,
                                      occurred_at=parse_iso("2026-09-02T11:52:00Z"))

    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(
                _an_action_claimed_then_taken(first_acted_at),
                followed_by=[
                    FlagChangesRetrieved(
                        incident_id=DONT_CARE_INCIDENT_ID,
                        changes=[the_flip, the_walks_own_revert],
                        window_start=NOT_RECORDED,
                        window_end=NOT_RECORDED
                    )
                ]
            )
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _carries_the_changes([as_a_change(the_flip)])
        )


@pytest.mark.unit
@pytest.mark.parametrize(("channel", "reading_of"), [
    (RetrievalChannel.CHANGES, "deploys_reading"),
    (RetrievalChannel.LOGS, "logs_reading")
], ids=["deploys", "logs"])
@pytest.mark.parametrize(("asked", "answered", "asked_of_the_other", "reading"), [
    (0, 0, 0, ChannelReading.NOT_ASKED),
    (0, 0, 1, ChannelReading.NOT_ASKED),
    (1, 0, 0, ChannelReading.UNANSWERED),
    (1, 1, 0, ChannelReading.READ),
    (2, 1, 0, ChannelReading.READ)
], ids=["never-asked", "only-the-other-asked", "asked-and-nothing-back", "answered-empty",
        "answered-once-of-twice"])
def test_what_came_of_a_read_the_investigation_makes_is_what_was_asked_and_answered(
        channel: RetrievalChannel, reading_of: str, asked: int, answered: int,
        asked_of_the_other: int, reading: ChannelReading) -> None:
    # An empty list is three things - read and found nothing, never asked, and
    # asked with nothing back - and the account tells them apart: a request is
    # published before each read, and a reading once it is answered. A request
    # with no reading is a source that failed or a walk stopped mid-read, and
    # either way nothing came back. One answer is a read, however often it was
    # asked.
    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=_the_reads_of(
                channel, asked=asked, answered=answered,
                asked_of_the_other=asked_of_the_other))
        ) \
        .when(
            lambda: getattr(gather_evidence(DONT_CARE_INCIDENT_ID, an_incident), reading_of)
        ) \
        .then(
            the_answer_was(reading)
        )


@pytest.mark.unit
def test_logs_every_read_of_which_was_narrowed_to_a_text_are_said_read_only_narrowed() -> None:
    # None of those coming back says nothing of the lines holding anything
    # else: said read, an empty list would read as a service that logged
    # nothing.
    some_narrowing = "fallback unavailable"
    another_narrowing = "checkout"

    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                LogsRetrieved(incident_id=DONT_CARE_INCIDENT_ID, window_start=SOME_WINDOW_START,
                              window_end=SOME_WINDOW_END, entries=[],
                              containing=some_narrowing),
                LogsRetrieved(incident_id=DONT_CARE_INCIDENT_ID, window_start=SOME_WINDOW_START,
                              window_end=SOME_WINDOW_END, entries=[],
                              containing=another_narrowing)
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).logs_reading
        ) \
        .then(
            the_answer_was(ChannelReading.ONLY_NARROWED)
        )


@pytest.mark.unit
def test_logs_read_whole_once_among_reads_narrowed_to_a_text_are_said_read() -> None:
    # The whole read speaks to every line in its window, however many others
    # asked only for some.
    dont_care_narrowing = "fallback unavailable"

    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                LogsRetrieved(incident_id=DONT_CARE_INCIDENT_ID, window_start=SOME_WINDOW_START,
                              window_end=SOME_WINDOW_END, entries=[],
                              containing=dont_care_narrowing),
                LogsRetrieved(incident_id=DONT_CARE_INCIDENT_ID, window_start=SOME_WINDOW_START,
                              window_end=SOME_WINDOW_END, entries=[]),
                LogsRetrieved(incident_id=DONT_CARE_INCIDENT_ID, window_start=SOME_WINDOW_START,
                              window_end=SOME_WINDOW_END, entries=[],
                              containing=dont_care_narrowing)
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).logs_reading
        ) \
        .then(
            the_answer_was(ChannelReading.READ)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("toggled_at", "reading"), [
    ([], ChannelReading.READ),
    (["2026-09-02T11:52:00Z"], ChannelReading.ONLY_SINCE_ARGUS_ACTED),
    (["2026-09-02T11:49:52Z", "2026-09-02T11:52:00Z"], ChannelReading.READ)
], ids=["nothing-came-back", "only-the-walks-own-came-back", "a-change-before-it-acted-came-back"])
def test_a_flag_history_read_says_whether_anything_but_the_walks_own_came_back(
        toggled_at: list[str], reading: ChannelReading) -> None:
    # A later round reads the history again with its far end open and finds
    # the toggle the walk made itself, which is not carried - so the read shows
    # no rows though something came back, and is not a read that found nothing.
    first_acted_at = parse_iso("2026-09-02T11:52:00Z")

    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(
                _an_action_claimed_then_taken(first_acted_at),
                followed_by=[
                    FlagChangesRetrieved(
                        incident_id=DONT_CARE_INCIDENT_ID,
                        changes=[FlagChange(flag=SOME_FLAG, enabled=True, occurred_at=parse_iso(at))
                                 for at in toggled_at],
                        window_start=NOT_RECORDED,
                        window_end=NOT_RECORDED)
                ]
            )
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).flags_reading
        ) \
        .then(
            the_answer_was(reading)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("unanswered", "reading"), [
    ([], ChannelReading.NOT_ASKED),
    ([ASKING_THE_FLAG_PROVIDER], ChannelReading.UNANSWERED),
    (["what the platform recorded deploying"], ChannelReading.NOT_ASKED)
], ids=["never-asked", "asked-and-nothing-back", "something-else-unanswered"])
def test_a_flag_history_never_read_says_whether_it_was_asked_for(
        unanswered: list[str], reading: ChannelReading) -> None:
    # The walk publishes no request before it reads the flags, only what came
    # back or that nothing did - and another history unanswered says nothing
    # of this one.
    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                RetrievalUnanswered(incident_id=DONT_CARE_INCIDENT_ID, what_was_asked=asked,
                                    because="dont care")
                for asked in unanswered
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).flags_reading
        ) \
        .then(
            the_answer_was(reading)
        )


@pytest.mark.unit
def test_the_evidence_carries_what_each_deployment_read_changed() -> None:
    # What tells a configuration change from a code change, and what names the
    # deploy that carried one: every line, under the revision it was read for,
    # and whether the lines list every file it changed. Read twice, one
    # deployment is one row - a row per read would number the deployments by
    # how often the model happened to ask. The files come as the value the
    # lines were said from, which is what the write-up asks.
    some_revision = "7c3ca00"
    the_revision_before_it = "1a2b3c4"
    the_revision_before_that = "9f8e7d6"
    some_path = "deploy/values-production.yaml"
    another_path = "src/target_app/app.py"
    some_status = FileStatus.MODIFIED
    some_patch = ["-  model: v1", "+  model: v2"]
    the_diff = _a_diff_of(some_revision, against=the_revision_before_it,
                          changed=FileRead(path=some_path, status=some_status, patch=some_patch),
                          lists_every_file=True)
    another_diff = _a_diff_of(the_revision_before_it, against=the_revision_before_that,
                              changed=FileRead(path=another_path, status=some_status),
                              lists_every_file=False)

    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                _a_read_of(some_revision, the_diff),
                _a_read_of(the_revision_before_it, another_diff),
                _a_read_of(some_revision, the_diff)
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _carries_the_deployment_changes([
                _the_record_of(some_revision, the_diff),
                _the_record_of(the_revision_before_it, another_diff)
            ])
        )


@pytest.mark.unit
def test_a_deployment_read_twice_is_carried_as_its_first_read_found_it() -> None:
    # One row for one deployment, and it is the first read's: a later answer
    # that differed would change a row the investigation had already read.
    some_revision = "7c3ca00"
    dont_care_revision_before_it = "1a2b3c4"
    the_first_read = _a_diff_of(some_revision, against=dont_care_revision_before_it,
                                changed=FileRead(path="deploy/values-production.yaml",
                                                 status=FileStatus.MODIFIED),
                                lists_every_file=True)
    a_later_read = _a_diff_of(some_revision, against=dont_care_revision_before_it,
                              changed=FileRead(path="src/target_app/app.py",
                                               status=FileStatus.MODIFIED),
                              lists_every_file=False)

    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                _a_read_of(some_revision, the_first_read),
                _a_read_of(some_revision, a_later_read)
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _carries_the_deployment_changes([_the_record_of(some_revision, the_first_read)])
        )


@pytest.mark.unit
def test_the_evidence_carries_whether_each_deployment_read_was_compared() -> None:
    # Only a comparison is a diff. A deployment with nothing before it, or a
    # revision no deployment has, is said in the write-up's own words, of the
    # service whose history was read.
    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                DeploymentChangesRead(
                    incident_id=DONT_CARE_INCIDENT_ID, revision="7c3ca00", said=["dont care"],
                    comparison=DeploymentComparison.NOTHING_BEFORE_IT, service="io-shop",
                    lists_every_file=False,
                    sides=NOT_RECORDED,
                    deployed_at=None),
                DeploymentChangesRead(
                    incident_id=DONT_CARE_INCIDENT_ID, revision="1a2b3c4", said=["dont care"],
                    lists_every_file=False,
                    comparison=DeploymentComparison.COMPARED,
                    service=NOT_RECORDED,
                    sides=NOT_RECORDED,
                    deployed_at=None)
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _carries_each_deployment_read_as([
                ("7c3ca00", DeploymentComparison.NOTHING_BEFORE_IT, "io-shop"),
                ("1a2b3c4", DeploymentComparison.COMPARED, None)
            ])
        )


@pytest.mark.unit
def test_the_evidence_carries_when_each_deployment_read_landed() -> None:
    # What ties the answer to one of the changes read, where a revision was synced more
    # than once.
    some_moment = parse_iso("2026-10-15T19:51:00Z")

    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                DeploymentChangesRead(
                    incident_id=DONT_CARE_INCIDENT_ID, revision="dont-care", said=["dont care"],
                    deployed_at=some_moment,
                    lists_every_file=False,
                    comparison=DeploymentComparison.COMPARED,
                    service=NOT_RECORDED,
                    sides=NOT_RECORDED)
            ])
        ) \
        .when(
            lambda: [read.deployed_at for read in
                     gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).deployment_changes]
        ) \
        .then(
            the_answer_was([some_moment])
        )


@pytest.mark.unit
def test_what_a_deployment_read_never_recorded_is_carried_as_nothing_said() -> None:
    # An investigation read by an earlier release and written up by this one.
    some_revision = "1a2b3c4"
    some_lines = ["modified deploy/values.yaml"]

    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                DeploymentChangesRead(
                    incident_id=DONT_CARE_INCIDENT_ID, revision=some_revision, said=some_lines,
                    lists_every_file=False, comparison=DeploymentComparison.COMPARED,
                    service=NOT_RECORDED, sides=NOT_RECORDED, deployed_at=NOT_RECORDED)
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).deployment_changes
        ) \
        .then(
            the_answer_was([DeploymentChangesRecord(
                revision=some_revision, said=some_lines, lists_every_file=False,
                comparison=DeploymentComparison.COMPARED, service=None, deployed_at=None,
                files=[])])
        )


@pytest.mark.unit
def test_the_evidence_carries_the_timeline_in_the_order_it_happened() -> None:
    # The narration the document is written from - the same lines, from the same
    # renderer, as the page shows. Out of order it is a different incident: a
    # mitigation before the investigation that proposed it explains nothing.
    Scenario() \
        .given(
            an_incident := an_ended_incident()
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(all_of(
            _timeline_begins_with("Received HighErrorRate"),
            _timeline_ends_with(str(IncidentStatus.RESOLVED).upper())
        ))


@pytest.mark.unit
def test_a_line_written_outside_the_walk_is_carried_as_such() -> None:
    # The document numbers the walk's lines apart from these: where a person's
    # report lands among the walk's is timing, and counted with them it
    # renumbers every line of the walk after it.
    Scenario() \
        .given(
            somebody_reporting := StatusChanged(
                incident_id=DONT_CARE_INCIDENT_ID,
                to_status=IncidentStatus.RESOLVED,
                reported=Report(by="some person", channel=ReportChannel.ARGUS_UI)),
            an_incident := an_ended_incident(followed_by=[somebody_reporting])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _only_the_lines_dated_are_outside_the_walk([somebody_reporting.at])
        )


@pytest.mark.unit
def test_a_line_saying_an_agent_was_called_in_is_carried_as_such() -> None:
    # The document's page leaves it out - the line after it, the agent at
    # work, says it already - and knows it by its kind, not by its words.
    Scenario() \
        .given(
            calling_mitigation_in := AgentInvoked(incident_id=DONT_CARE_INCIDENT_ID,
                                                  agent=Actor.MITIGATION),
            an_incident := an_ended_incident(followed_by=[calling_mitigation_in])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _only_the_lines_calling_an_agent_in_are_carried_as_such(
                calling_mitigation_in.at)
        )


@pytest.mark.unit
def test_a_resolution_written_in_the_thread_is_said_as_the_report_it_was() -> None:
    # Said as no more than something written, a report reads as one Argus was
    # free to pass over - and every write-up told so said Argus pressed on
    # regardless of it. By the name it was offered back under.
    the_message = SOME_MESSAGE

    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                PersonWrote(incident_id=DONT_CARE_INCIDENT_ID, message=the_message,
                            person_id="U-some-person", text="rolled it back, all fine"),
                MessageUnderstood(incident_id=DONT_CARE_INCIDENT_ID, message=the_message,
                                  meaning=Meaning.RESOLVE),
                ResolutionOffered(incident_id=DONT_CARE_INCIDENT_ID, message=the_message,
                                  person_id="U-some-person", person_name="Some Person",
                                  said="rolled it back, all fine")
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _the_timeline_holds("Some Person",
                                "Reported the incident resolved in the thread: "
                                "rolled it back, all fine")
        )


@pytest.mark.unit
def test_a_withdrawal_written_in_the_thread_is_said_as_the_request_it_was() -> None:
    # The other ending a person can ask for, said for the reason a resolution
    # is: as something written and no more, it reads as one Argus passed over.
    the_message = SOME_MESSAGE
    some_words = "leave it to us"
    some_name = "Some Person"
    dont_care_person_id = "U-some-person"

    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                PersonWrote(incident_id=DONT_CARE_INCIDENT_ID, message=the_message,
                            person_id=dont_care_person_id, text=some_words),
                MessageUnderstood(incident_id=DONT_CARE_INCIDENT_ID, message=the_message,
                                  meaning=Meaning.WITHDRAW),
                WithdrawalOffered(incident_id=DONT_CARE_INCIDENT_ID, message=the_message,
                                  person_id=dont_care_person_id, person_name=some_name,
                                  said=some_words)
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(all_of(
            _the_timeline_holds(some_name,
                                f"Asked Argus to stand down in the thread: {some_words}"),
            _no_line_of_the_timeline_says("to confirm")
        ))


@pytest.mark.unit
def test_each_message_is_said_as_what_it_meant_by_the_person_who_wrote_it() -> None:
    # Two people and two endings, after a question that bore on nothing and is
    # not told: said by another's meaning or under another's name, a report is
    # credited to somebody who never made it.
    the_question, the_report, the_request = [
        SOME_MESSAGE.model_copy(update={"value": value})
        for value in ("the-question", "the-report", "the-request")
    ]
    the_words_of_the_report = "rolled it back, all fine"
    the_words_of_the_request = "leave it to us"
    the_one_reporting, the_one_requesting = "Some Person", "Another Person"
    dont_care_person_id = "U-some-person"

    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                PersonWrote(incident_id=DONT_CARE_INCIDENT_ID, message=the_question,
                            person_id=dont_care_person_id, text="is anyone looking at this"),
                MessageUnderstood(incident_id=DONT_CARE_INCIDENT_ID, message=the_question,
                                  meaning=Meaning.QUESTION),
                PersonWrote(incident_id=DONT_CARE_INCIDENT_ID, message=the_report,
                            person_id=dont_care_person_id, text=the_words_of_the_report),
                MessageUnderstood(incident_id=DONT_CARE_INCIDENT_ID, message=the_report,
                                  meaning=Meaning.RESOLVE),
                ResolutionOffered(incident_id=DONT_CARE_INCIDENT_ID, message=the_report,
                                  person_id=dont_care_person_id, person_name=the_one_reporting,
                                  said=the_words_of_the_report),
                PersonWrote(incident_id=DONT_CARE_INCIDENT_ID, message=the_request,
                            person_id=dont_care_person_id, text=the_words_of_the_request),
                MessageUnderstood(incident_id=DONT_CARE_INCIDENT_ID, message=the_request,
                                  meaning=Meaning.WITHDRAW),
                WithdrawalOffered(incident_id=DONT_CARE_INCIDENT_ID, message=the_request,
                                  person_id=dont_care_person_id, person_name=the_one_requesting,
                                  said=the_words_of_the_request)
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(all_of(
            _the_timeline_holds(the_one_reporting,
                                "Reported the incident resolved in the thread: "
                                f"{the_words_of_the_report}"),
            _the_timeline_holds(the_one_requesting,
                                "Asked Argus to stand down in the thread: "
                                f"{the_words_of_the_request}")
        ))


@pytest.mark.unit
def test_the_offer_back_to_the_person_is_not_on_the_timeline() -> None:
    # The offer is how a report is confirmed: it says nothing the report and the
    # move it made do not.
    the_message = SOME_MESSAGE

    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                PersonWrote(incident_id=DONT_CARE_INCIDENT_ID, message=the_message,
                            person_id="U-some-person", text="dont care"),
                MessageUnderstood(incident_id=DONT_CARE_INCIDENT_ID, message=the_message,
                                  meaning=Meaning.RESOLVE),
                ResolutionOffered(incident_id=DONT_CARE_INCIDENT_ID, message=the_message,
                                  person_id="U-some-person", person_name="Some Person",
                                  said="dont care")
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _no_line_of_the_timeline_says("to confirm")
        )


@pytest.mark.unit
@pytest.mark.parametrize("meaning", [Meaning.QUESTION, Meaning.INFORMATION, Meaning.OTHER])
def test_a_message_that_bore_on_nothing_is_not_on_the_timeline(meaning: Meaning) -> None:
    # A question, a thank-you, or something never weighed as a lead: neither
    # what the person wrote nor what was made of it says anything of the
    # incident.
    the_message = SOME_MESSAGE

    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                PersonWrote(incident_id=DONT_CARE_INCIDENT_ID, message=the_message,
                            person_id="U-some-person", text="some words"),
                MessageUnderstood(incident_id=DONT_CARE_INCIDENT_ID, message=the_message,
                                  meaning=meaning),
                QuestionAnswered(incident_id=DONT_CARE_INCIDENT_ID, message=the_message,
                                 answer="some answer")
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(all_of(
            _no_line_of_the_timeline_says("some words"),
            _no_line_of_the_timeline_says("Classified the message"),
            _no_line_of_the_timeline_says("some answer"),
            _says_people_wrote(expected=False)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("standing", [Standing.REFUTED, Standing.SUPPORTED])
def test_a_lead_the_investigation_weighed_is_on_the_timeline(standing: Standing) -> None:
    # Ruled out or taken up, a lead is part of the story: one ruled out is what
    # the investigation did not follow, and why.
    the_message = SOME_MESSAGE

    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                PersonWrote(incident_id=DONT_CARE_INCIDENT_ID, message=the_message,
                            person_id="U-some-person", text="the cache was flushed"),
                MessageUnderstood(incident_id=DONT_CARE_INCIDENT_ID, message=the_message,
                                  meaning=Meaning.INFORMATION),
                LeadWeighed(incident_id=DONT_CARE_INCIDENT_ID, message=the_message,
                            standing=standing, reason="dont care")
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(all_of(
            _the_timeline_holds("A person",
                                "Wrote in the incident's thread: the cache was flushed"),
            _says_people_wrote(expected=True)
        ))


@pytest.mark.unit
def test_a_message_nothing_understood_is_said_as_it_was_written() -> None:
    # With no meaning on the account there is none to say it by: only that
    # somebody wrote it, and what they wrote.
    the_message = SOME_MESSAGE
    some_words = "the cache was flushed"

    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                PersonWrote(incident_id=DONT_CARE_INCIDENT_ID, message=the_message,
                            person_id="U-some-person", text=some_words),
                LeadWeighed(incident_id=DONT_CARE_INCIDENT_ID, message=the_message,
                            standing=Standing.SUPPORTED, reason="dont care")
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _the_timeline_holds("A person", f"Wrote in the incident's thread: {some_words}")
        )


@pytest.mark.unit
def test_the_evidence_says_when_argus_first_posted_where_people_could_read_it() -> None:
    # Told only that nobody was paged, a write-up said nobody was told at all,
    # of an incident Argus had announced in its thread. The thread is written
    # down once the chat platform accepted the line that opened it, and is the
    # only record a line was said.
    some_thread = a_chat_thread(THE_CHAT_PLATFORM, "C-some-channel", "1.000100")

    Scenario() \
        .given(
            the_recorded_thread := RecordedReference(
                reference=some_thread,
                recorded_at=STARTED_AT + timedelta(minutes=1)
            ),
            an_incident := an_ended_incident(chat_thread=the_recorded_thread)
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).first_told
        ) \
        .then(
            _told_in_its_thread(the_recorded_thread, THE_CHAT_PLATFORM)
        )


@pytest.mark.unit
def test_a_candidate_says_which_revision_the_rollback_testing_it_took_away() -> None:
    Scenario() \
        .given(
            a_rollback := _an_action_taken(
                ROLL_BACK_DEPLOYMENT, Verdict.CONFIRMED, A_ROLLBACK_THAT_SUSPENDED_SYNC,
                subject=A_ROLLBACK_THAT_SUSPENDED_SYNC.service),
            an_incident := an_ended_incident(
                candidates=[a_rollback.candidate, _a_candidate("an untried cause", confidence=0.1)],
                actions=[a_rollback.action]
            )
        ) \
        .when(
            lambda: [candidate.took_away for candidate in
                     gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).candidates]
        ) \
        .then(
            the_answer_was([A_ROLLBACK_THAT_SUSPENDED_SYNC.was_on.revision, None])
        )


@pytest.mark.unit
def test_a_candidate_says_how_far_the_action_testing_it_got() -> None:
    # A person's ending can stop the test before anything is measured, which
    # leaves the candidate's row untested - and without the action, a write-up
    # reads it as never tried. Only an action performed tried it: a row is also
    # written for an attempt that changed nothing, a platform that never
    # answered among them, and for one a dead worker left with the change made
    # and no verdict, or with nobody able to say whether it was made at all.
    #
    # Each on a subject of its own: a change left in place keeps its subject
    # from every later claim, this incident's own included.
    some_flag_a_person_stopped = "monthly-spend-feature"
    some_application_never_rolled_back = "io-shop"
    some_flag_a_dead_worker_changed = "fx-quote-cache"
    some_flag_nobody_can_account_for = "fraud-scorer-v2"
    some_flag_never_answered = "checkout-retry"

    Scenario() \
        .given(
            the_attempts := [
                _an_action_taken(REVERT_FEATURE_FLAG, Verdict.STOPPED,
                                 FlagUndo(flag=some_flag_a_person_stopped, was_enabled=True),
                                 subject=some_flag_a_person_stopped),
                _an_action_taken(ROLL_BACK_DEPLOYMENT, Verdict.PLATFORM_UNREACHABLE, None,
                                 summary="a rollback that never ran",
                                 performed=False,
                                 subject=some_application_never_rolled_back),
                _an_action_left_at(ActionProgress.PERFORMED,
                                   summary="a change a dead worker made",
                                   subject=some_flag_a_dead_worker_changed),
                _an_action_left_at(ActionProgress.UNKNOWN,
                                   summary="a change nobody can account for",
                                   subject=some_flag_nobody_can_account_for),
                _an_action_left_at(ActionProgress.CLAIMED,
                                   summary="a claim never answered",
                                   subject=some_flag_never_answered)
            ],
            an_incident := an_ended_incident(
                candidates=[*(attempt.candidate for attempt in the_attempts),
                            _a_candidate("an untried cause", confidence=0.1)],
                actions=[attempt.action for attempt in the_attempts]
            )
        ) \
        .when(
            lambda: {candidate.summary: (candidate.progress, candidate.verdict_recorded)
                     for candidate in
                     gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).candidates}
        ) \
        .then(
            the_answer_was({
                "dont care": (ActionProgress.PERFORMED, True),
                "a rollback that never ran": (ActionProgress.NOT_PERFORMED, True),
                "a change a dead worker made": (ActionProgress.PERFORMED, False),
                "a change nobody can account for": (ActionProgress.UNKNOWN, False),
                "a claim never answered": (ActionProgress.CLAIMED, False),
                "an untried cause": (None, False)
            })
        )


@pytest.mark.unit
def test_an_incident_argus_never_posted_about_was_told_nowhere() -> None:
    Scenario() \
        .given(
            an_incident := an_ended_incident()
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).first_told
        ) \
        .then(
            the_answer_was(None)
        )


@pytest.mark.unit
def test_a_move_to_act_that_no_act_followed_is_not_on_the_timeline() -> None:
    # A person ended the incident first, and the walk held off from the moment
    # the move was written. On the timeline after their report, the move reads
    # as Argus pressing on regardless of it.
    Scenario() \
        .given(
            an_incident := _an_incident_a_person_ended(after=[IncidentStatus.MITIGATING])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _no_line_of_the_timeline_says("MITIGATING")
        )


@pytest.mark.unit
def test_a_move_to_act_the_walk_went_on_from_is_on_the_timeline() -> None:
    Scenario() \
        .given(
            an_incident := _an_incident_a_person_ended(
                after=[IncidentStatus.MITIGATING, IncidentStatus.ESCALATED])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _mentions_among(lambda evidence: [entry.text for entry in evidence.timeline],
                            "MITIGATING")
        )


@pytest.mark.unit
@pytest.mark.parametrize("filing", [
    pytest.param(lambda incident_id: IncidentRemembered(incident_id=incident_id, tried=[]),
                 id="filed"),
    pytest.param(lambda incident_id: RememberingFailed(incident_id=incident_id,
                                                       refusal="some-refusal"),
                 id="not-filed")
])
def test_filing_the_incident_for_the_next_one_is_not_carried(
        filing: Callable[[str], IncidentEvent]) -> None:
    # Argus keeping its own books for an incident that has not happened yet:
    # the page shows it, and a document about this incident has nothing to say
    # about it.
    Scenario() \
        .given(
            some_filing := filing(DONT_CARE_INCIDENT_ID),
            an_incident := an_ended_incident(followed_by=[some_filing])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _timeline_ends_with(str(IncidentStatus.RESOLVED).upper())
        )


@pytest.mark.unit
def test_a_read_of_what_a_deployment_changed_is_a_line_of_the_timeline() -> None:
    # The document gives what was read a row of its own, and the line says when
    # it was read - which the row does not. Left out, the timeline skipped the
    # step the investigation turned on.
    Scenario() \
        .given(
            some_read := DeploymentChangesRead(incident_id=DONT_CARE_INCIDENT_ID,
                                               revision="some-revision",
                                               said=["some line of the diff"],
                                               lists_every_file=False,
                                               comparison=DeploymentComparison.COMPARED,
                                               service=NOT_RECORDED,
                                               sides=NOT_RECORDED,
                                               deployed_at=None),
            an_incident := an_ended_incident(followed_by=[some_read])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _timeline_ends_with("Read what the deployment of some-revision changed")
        )


@pytest.mark.unit
def test_a_wait_is_carried_once_by_the_look_that_settled_it() -> None:
    # Told look by look, the walk's lines number by how many looks a wait took
    # and where a person's message fell among them - which is timing, not the
    # incident. The last look is what the wait came to.
    the_looks = [
        RecoveryChecked(incident_id=DONT_CARE_INCIDENT_ID, at=parse_iso("2026-09-02T12:06:10Z"),
                        minute="2026-09-02T12:06:00Z", recovered=False),
        RecoveryChecked(incident_id=DONT_CARE_INCIDENT_ID, at=parse_iso("2026-09-02T12:06:20Z"),
                        minute="2026-09-02T12:06:00Z", recovered=False),
        RecoveryChecked(incident_id=DONT_CARE_INCIDENT_ID, at=parse_iso("2026-09-02T12:07:10Z"),
                        minute="2026-09-02T12:07:00Z", recovered=True,
                        recovered_minute="2026-09-02T12:06:00Z")
    ]
    somebody_writing = PersonWrote(
        incident_id=DONT_CARE_INCIDENT_ID,
        at=parse_iso("2026-09-02T12:06:15Z"),
        message=Reference(source="some-chat", kind="some-kind", value="some-message"),
        person_id="some-person-id",
        text="looks fine to me")

    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                the_looks[0],
                somebody_writing,
                the_looks[1],
                the_looks[2]
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _the_looks_carried_are(the_looks, [the_looks[-1]])
        )


@pytest.mark.unit
def test_an_incident_that_has_not_ended_cannot_be_summarised() -> None:
    # A postmortem is written once, when the incident is over. Asked for one
    # earlier, this refuses rather than inventing an end - a duration measured
    # to "now" would be a different number every time it was asked for.
    Scenario() \
        .given(
            an_incident := an_incident_snapshot()
        ) \
        .when(
            attempting(lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident))
        ) \
        .then(all_of(
            an_error_was_raised(ValueError),
            the_error_mentioned("has not ended")
        ))


@pytest.mark.unit
def test_an_incident_that_does_not_exist_cannot_be_summarised() -> None:
    # Distinct from an incident still running: there is nothing to summarise
    # rather than nothing yet. Both refuse, and neither invents a document.
    Scenario() \
        .when(
            attempting(lambda: gather_evidence(DONT_CARE_INCIDENT_ID, None))
        ) \
        .then(
            an_error_was_raised(ValueError)
        )


@pytest.mark.unit
def test_the_evidence_carries_the_onset_the_investigation_measured() -> None:
    # The instant the service actually began to fail, which is not the instant
    # Argus was told: an alert fires on a rule that needs some minutes of bad
    # traffic to trip. The loss is measured from the onset, so those minutes
    # are the difference between a baseline of calm trade and one that already
    # contains the damage.
    #
    # Read from what the Investigator published rather than measured again
    # here. A postmortem that re-derived it from a wider window would date the
    # same incident differently from the page that showed it.
    some_onset = "2026-09-02T11:50"

    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                OnsetDetected(incident_id=DONT_CARE_INCIDENT_ID,
                              onset=some_onset)
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _carries_the_onset(parse_iso(some_onset))
        )


@pytest.mark.unit
def test_an_incident_whose_onset_was_published_twice_began_at_the_first() -> None:
    # An incident has one beginning: the first onset is the measurement, and a
    # second is a re-read of it over some other window.
    the_first_onset = "2026-09-02T11:50"
    a_later_onset = "2026-09-02T11:56"

    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                OnsetDetected(incident_id=DONT_CARE_INCIDENT_ID, onset=the_first_onset),
                OnsetDetected(incident_id=DONT_CARE_INCIDENT_ID, onset=a_later_onset)
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _carries_the_onset(parse_iso(the_first_onset))
        )


@pytest.mark.unit
def test_an_incident_whose_onset_was_never_found_carries_none() -> None:
    # A window in which no minute departed from the baseline has no onset to
    # anchor on (spec §9), so the investigation exits without publishing one.
    # The gathering must report that rather than substituting the alert's own
    # time, because the document refuses to cost an incident it cannot date.
    Scenario() \
        .given(
            an_incident := an_ended_incident()
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _carries_no_onset()
        )


@pytest.mark.unit
def test_the_alarms_minute_an_investigation_looked_from_is_carried_and_never_as_the_onset(
) -> None:
    # Where nothing dated the incident the Investigator anchored on the minute
    # the alarm fired in, and said so. Carried as where it looked from, for what
    # it says of the walk; read as the onset, it would date the incident from
    # the moment the alarm went off.
    some_minute = "2026-09-02T12:00"

    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                AnchoredOnTheAlarm(incident_id=DONT_CARE_INCIDENT_ID,
                                   minute=some_minute)
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            all_of(
                _carries_the_anchor(parse_iso(some_minute)),
                _carries_no_onset()
            )
        )


@pytest.mark.unit
def test_an_investigation_anchored_twice_looked_from_the_first_minute() -> None:
    # A walk is anchored once, for the reason an incident has one beginning:
    # the first minute is the one the investigation looked from.
    the_first_minute = "2026-09-02T12:00"
    a_later_minute = "2026-09-02T12:04"

    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                AnchoredOnTheAlarm(incident_id=DONT_CARE_INCIDENT_ID, minute=the_first_minute),
                AnchoredOnTheAlarm(incident_id=DONT_CARE_INCIDENT_ID, minute=a_later_minute)
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _carries_the_anchor(parse_iso(the_first_minute))
        )


@pytest.mark.unit
def test_an_investigation_anchored_and_then_dated_is_dated_by_its_onset() -> None:
    # The first round could not read the metrics and looked from the alarm's minute. A
    # later one read them, and the incident has a beginning.
    some_anchor = "2026-09-02T12:04:00Z"
    some_onset = "2026-09-02T12:00:00Z"

    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                AnchoredOnTheAlarm(incident_id=DONT_CARE_INCIDENT_ID, minute=some_anchor),
                OnsetDetected(incident_id=DONT_CARE_INCIDENT_ID, onset=some_onset)
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(all_of(
            _carries_the_onset(parse_iso(some_onset)),
            _carries_no_anchor()
        ))


@pytest.mark.unit
def test_the_evidence_carries_the_minute_the_recovery_was_recorded_at() -> None:
    # The onset's counterpart, read off the account for the same reason. The
    # minute was measured on the window the verification wait was polling, where
    # the document reads a window bounded by the incident's close - so deriving
    # it again there is the same rule over different minutes, and one incident
    # ends up with two recovery times and nothing to say which Argus acted on.
    #
    # The two minutes the look carries are deliberately different. 12:09 is
    # where the verdict was read from, which is a fact about Argus; 12:06 is
    # when the shop came back, which is a fact about the shop. A fixture where
    # they matched would pass whichever one the gathering picked up.
    the_minute_the_verdict_was_read_from = "2026-09-02T12:09:00Z"
    the_minute_it_came_back = "2026-09-02T12:06:00Z"

    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                RecoveryChecked(
                    incident_id=DONT_CARE_INCIDENT_ID,
                    minute=the_minute_the_verdict_was_read_from,
                    recovered=True,
                    recovered_minute=the_minute_it_came_back)
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _carries_the_recovery(parse_iso(the_minute_it_came_back))
        )


@pytest.mark.unit
def test_a_recovery_recorded_twice_is_the_one_the_incident_ended_on() -> None:
    # An incident can have more than one ending offered to it, where it has one
    # beginning: a walk that was refuted goes back and mitigates again, and
    # what stands is the confirmation the incident actually ended on.
    an_earlier_recovery = "2026-09-02T12:06:00Z"
    the_recovery_it_ended_on = "2026-09-02T12:18:00Z"
    dont_care_minute_of_the_first_look = "2026-09-02T12:09:00Z"
    dont_care_minute_of_the_last_look = "2026-09-02T12:21:00Z"

    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                RecoveryChecked(incident_id=DONT_CARE_INCIDENT_ID,
                                minute=dont_care_minute_of_the_first_look,
                                recovered=True,
                                recovered_minute=an_earlier_recovery),
                RecoveryChecked(incident_id=DONT_CARE_INCIDENT_ID,
                                minute=dont_care_minute_of_the_last_look,
                                recovered=True,
                                recovered_minute=the_recovery_it_ended_on)
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _carries_the_recovery(parse_iso(the_recovery_it_ended_on))
        )


@pytest.mark.unit
def test_the_evidence_carries_when_a_person_reported_the_incident_resolved() -> None:
    # A person saying the incident is over is the fact (spec §16). Carried apart
    # from a recovery Argus recorded, because the document searches the series
    # from a recorded minute for where the service was back to normal - and
    # searching it from a report would be Argus looking for a level falling to
    # corroborate a report it does not test.
    Scenario() \
        .given(
            the_report := StatusChanged(
                incident_id=DONT_CARE_INCIDENT_ID,
                to_status=IncidentStatus.RESOLVED,
                reported=Report(by="some person", channel=ReportChannel.ARGUS_UI)
            ),
            an_incident := an_ended_incident(followed_by=[the_report])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(all_of(
            _carries_the_report(the_report.at, "some person"),
            _carries_no_recovery()
        ))


@pytest.mark.unit
def test_a_recovery_argus_confirmed_and_a_later_resolution_are_both_carried() -> None:
    # Which of the two ends the incident is the document's to say, and it says
    # the earlier measurement: not a contradiction of the report, but a better
    # answer to when the service came back.
    the_minute_it_came_back = "2026-09-02T12:06:00Z"

    Scenario() \
        .given(
            the_recovery := RecoveryChecked(
                incident_id=DONT_CARE_INCIDENT_ID,
                minute="2026-09-02T12:09:00Z",
                recovered=True,
                recovered_minute=the_minute_it_came_back
            ),
            the_report := StatusChanged(
                incident_id=DONT_CARE_INCIDENT_ID,
                to_status=IncidentStatus.RESOLVED,
                reported=Report(by="some person", channel=ReportChannel.ARGUS_UI)
            ),
            an_incident := an_ended_incident(followed_by=[the_recovery, the_report])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(all_of(
            _carries_the_recovery(parse_iso(the_minute_it_came_back)),
            _carries_the_report(the_report.at, "some person")
        ))


@pytest.mark.unit
def test_a_resolution_nobody_recorded_a_reporter_of_is_no_person_s_report() -> None:
    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                StatusChanged(incident_id=DONT_CARE_INCIDENT_ID,
                              to_status=IncidentStatus.RESOLVED, reported=NOT_RECORDED)])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _carries_no_report()
        )


@pytest.mark.unit
def test_an_ending_argus_reached_itself_dates_no_recovery() -> None:
    # Only a person's report stands in for a measurement. Argus's own move to an
    # ending is not a claim that the service came back, and the document
    # measures its own answer from the series there.
    Scenario() \
        .given(
            an_incident := an_ended_incident()
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(all_of(
            _carries_no_recovery(),
            _carries_no_report()
        ))


@pytest.mark.unit
def test_an_incident_watched_and_never_seen_to_recover_says_so() -> None:
    # Not recovering while watched is an answer, not an absence of one. The
    # document must not ask it again of its own window: on a service that flaps,
    # that window shows a lull in one run and not in the next.
    Scenario() \
        .given(
            a_look := RecoveryChecked(incident_id=DONT_CARE_INCIDENT_ID,
                                      minute="2026-09-02T12:06:00Z",
                                      recovered=False,
                                      recovered_minute=None),
            a_later_look := RecoveryChecked(incident_id=DONT_CARE_INCIDENT_ID,
                                            minute="2026-09-02T12:09:00Z",
                                            recovered=False,
                                            recovered_minute=None),
            an_incident := an_ended_incident(followed_by=[a_look, a_later_look])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(all_of(
            _carries_no_recovery(),
            _was_watched_and_never_recovered(expected=True)
        ))


@pytest.mark.unit
def test_a_recovery_confirmed_without_a_minute_is_not_said_never_to_have_come() -> None:
    # Confirmed on a window with nothing in it to date: the service came back,
    # and the document dates it from the series.
    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                RecoveryChecked(incident_id=DONT_CARE_INCIDENT_ID,
                                minute="2026-09-02T12:09:00Z",
                                recovered=True,
                                recovered_minute=None)
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _was_watched_and_never_recovered(expected=False)
        )


@pytest.mark.unit
def test_an_incident_nobody_watched_is_not_said_never_to_have_recovered() -> None:
    # Escalated before any action, or never mitigated: nobody looked, so the
    # document measures its own answer from the series.
    Scenario() \
        .given(
            an_incident := an_ended_incident()
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _was_watched_and_never_recovered(expected=False)
        )


@pytest.mark.unit
def test_an_incident_argus_escalated_is_said_to_have_been_handed_to_a_person() -> None:
    # Argus running out of moves and handing over is how the incident ended,
    # and a summary saying only what Argus did reads as an incident it closed.
    Scenario() \
        .given(
            the_escalation := StatusChanged(incident_id=DONT_CARE_INCIDENT_ID,
                                            to_status=IncidentStatus.ESCALATED,
                                            reported=None),
            an_incident := an_ended_incident(followed_by=[the_escalation])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _was_escalated(expected=True)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("ending", "disproven"), [
    (IncidentStatus.DISPROVEN, True),
    (IncidentStatus.ESCALATED, False)
], ids=["disproven", "any-other-ending"])
def test_an_incident_argus_closed_as_disproven_is_said_to_have_been(
        ending: IncidentStatus, *, disproven: bool) -> None:
    # How the incident ended, off its row: measured as an incident, an alarm
    # there was none of read as a service broken from the alert and never back.
    Scenario() \
        .given(
            an_incident := an_ended_incident(status=ending)
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _was_disproven(expected=disproven)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("ending", "judged_in_turn", "lacked"), [
    pytest.param(IncidentStatus.DISPROVEN, [LATENCIES], True, id="lacked"),
    pytest.param(IncidentStatus.DISPROVEN, [(*LATENCIES, THE_MEMORY)], False, id="read"),
    pytest.param(IncidentStatus.DISPROVEN, [(*LATENCIES, THE_MEMORY), LATENCIES], True,
                 id="the-last-of-two"),
    pytest.param(IncidentStatus.DISPROVEN, [], None, id="no-disproof-recorded"),
    pytest.param(IncidentStatus.ESCALATED, [LATENCIES], None, id="any-other-ending")
])
def test_whether_a_disproof_lacked_the_memory_is_read_off_the_signals_it_judged(
        ending: IncidentStatus,
        judged_in_turn: list[tuple[str, ...]],
        *, lacked: bool | None) -> None:
    Scenario() \
        .given(
            an_incident := an_ended_incident(
                status=ending,
                followed_by=[_a_disproof_on(judged) for judged in judged_in_turn])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
                .disproof_lacked_the_memory
        ) \
        .then(
            the_answer_was(lacked)
        )


@pytest.mark.unit
def test_an_incident_argus_never_escalated_is_not_said_to_have_been_handed_over() -> None:
    Scenario() \
        .given(
            an_incident := an_ended_incident()
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _was_escalated(expected=False)
        )


@pytest.mark.unit
def test_an_action_left_for_a_person_is_said_as_an_instruction() -> None:
    # It becomes an action item, in a list that says everything else as
    # something to do, and is said there in the narration's own words.
    some_service = "io-shop"

    Scenario() \
        .given(
            the_recommendation := ActionRecommended(incident_id=DONT_CARE_INCIDENT_ID,
                                                    hypothesis_id=None,
                                                    action_type=ROLL_BACK_DEPLOYMENT,
                                                    subject=some_service,
                                                    candidate_number=None),
            an_incident := an_ended_incident(followed_by=[the_recommendation])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _recommends(what_to_do(ROLL_BACK_DEPLOYMENT, some_service))
        )


@pytest.mark.unit
def test_a_scale_out_a_ceiling_held_back_leaves_the_ceiling_to_be_raised() -> None:
    some_service = "io-shop"
    some_ceiling = 5

    Scenario() \
        .given(
            the_recommendation := ActionRecommended(incident_id=DONT_CARE_INCIDENT_ID,
                                                    hypothesis_id=None,
                                                    action_type=SCALE_OUT,
                                                    subject=some_service,
                                                    autoscaler_ceiling=some_ceiling,
                                                    candidate_number=None),
            an_incident := an_ended_incident(followed_by=[the_recommendation])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _recommends(what_is_recommended(SCALE_OUT, some_service, some_ceiling))
        )


@pytest.mark.unit
def test_of_two_actions_left_for_a_person_the_last_is_still_owed() -> None:
    # The walk can reach the gate more than once, and what is owed is whatever
    # stands at the end rather than whatever was refused first.
    an_earlier_subject = "io-shop"
    the_subject_still_owed = "io-pricing"

    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                ActionRecommended(incident_id=DONT_CARE_INCIDENT_ID,
                                  hypothesis_id=None,
                                  action_type=ROLL_BACK_DEPLOYMENT,
                                  subject=an_earlier_subject,
                                  candidate_number=None),
                ActionRecommended(incident_id=DONT_CARE_INCIDENT_ID,
                                  hypothesis_id=None,
                                  action_type=ROLL_BACK_DEPLOYMENT,
                                  subject=the_subject_still_owed,
                                  candidate_number=None)
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _recommends(what_to_do(ROLL_BACK_DEPLOYMENT, the_subject_still_owed))
        )


@pytest.mark.unit
def test_an_incident_that_left_no_action_for_a_person_recommends_none() -> None:
    # Nothing, rather than an instruction with no words in it, which the
    # document would list as something to do.
    Scenario() \
        .given(
            an_incident := an_ended_incident()
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).recommended_action
        ) \
        .then(
            the_answer_was(None)
        )


@pytest.mark.unit
def test_a_refusal_naming_the_service_that_failed_names_it_to_the_document() -> None:
    # The register's entry the gate found is the document's to name whom to
    # ask - read off the refusal, as everything here is read off the account.
    some_provider = ServiceDependency(name="kuki-pay", purpose="dont care",
                                      host="api.kuki-pay.example", owner="Kuki Payments Ltd",
                                      ownership=Ownership.THIRD_PARTY)

    Scenario() \
        .given(
            the_refusal := ActionRefused(incident_id=DONT_CARE_INCIDENT_ID,
                                         hypothesis_id=None,
                                         refusal=Refusal.SOMEBODY_ELSES_SERVICE,
                                         dependency=some_provider,
                                         candidate_number=None),
            an_incident := an_ended_incident(followed_by=[the_refusal])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _names_whose_service_failed(some_provider)
        )


@pytest.mark.unit
def test_of_two_refusals_naming_a_service_that_failed_the_last_is_whose_it_was() -> None:
    # For the reason the last recommendation is the one still owed: a walk that
    # went back to investigate can be refused twice, and the last is where the
    # investigation came to rest.
    a_provider_blamed_first = ServiceDependency(name="kuki-pay", purpose="dont care",
                                                host="api.kuki-pay.example",
                                                owner="Kuki Payments Ltd",
                                                ownership=Ownership.THIRD_PARTY)
    the_provider_that_failed = ServiceDependency(name="kuki-rates", purpose="dont care",
                                                 host="api.kuki-rates.example",
                                                 owner="Kuki Rates Ltd",
                                                 ownership=Ownership.THIRD_PARTY)

    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                ActionRefused(incident_id=DONT_CARE_INCIDENT_ID,
                              hypothesis_id=None,
                              refusal=Refusal.SOMEBODY_ELSES_SERVICE,
                              dependency=a_provider_blamed_first,
                              candidate_number=None),
                ActionRefused(incident_id=DONT_CARE_INCIDENT_ID,
                              hypothesis_id=None,
                              refusal=Refusal.SOMEBODY_ELSES_SERVICE,
                              dependency=the_provider_that_failed,
                              candidate_number=None)
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _names_whose_service_failed(the_provider_that_failed)
        )


@pytest.mark.unit
def test_an_action_nothing_put_back_is_said_to_be_still_in_place() -> None:
    # After a resolution nothing is unwound, so a flag Argus turned off is off
    # when the document is written - and a responder reading it needs to know
    # there is a change of Argus's still standing in production.
    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(
                _an_action_taken(
                    REVERT_FEATURE_FLAG, Verdict.CONFIRMED,
                    FlagUndo(flag=SOME_FLAG, was_enabled=True)
                )
            )
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _mentions_among(
                lambda evidence: [action.standing for action in evidence.actions],
                "still in place"
            )
        )


@pytest.mark.unit
def test_an_action_that_did_not_help_is_said_to_be_put_back() -> None:
    # Mitigation puts a refuted change back itself, before the walk moves on,
    # and the row keeps that it did.
    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(
                _an_action_taken(
                    REVERT_FEATURE_FLAG, Verdict.REFUTED,
                    FlagUndo(flag=SOME_FLAG, was_enabled=True), undone=Undone.RESTORED
                )
            )
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _mentions_among(
                lambda evidence: [action.standing for action in evidence.actions],
                "put back"
            )
        )


@pytest.mark.unit
def test_an_action_that_did_not_help_and_was_changed_since_is_said_to_be_left_as_found() -> None:
    # Refuted too, and not put back: the flag was changed after Argus set it, so
    # it was left as it was found. Said as put back, a reader would take the flag
    # for Argus's again. And by whom is not said, which the row does not keep.
    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(
                _an_action_taken(
                    REVERT_FEATURE_FLAG, Verdict.REFUTED,
                    FlagUndo(flag=SOME_FLAG, was_enabled=True), undone=Undone.LEFT_AS_FOUND
                )
            )
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(all_of(
            _mentions_among(
                lambda evidence: [action.standing for action in evidence.actions],
                "left as found"
            ),
            _mentions_none_among(
                lambda evidence: [action.standing for action in evidence.actions],
                "put back"
            ),
            _mentions_none_among(
                lambda evidence: [action.standing for action in evidence.actions],
                "from outside"
            )
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("outcome", "undone", "standing"), [
    pytest.param(Verdict.REFUTED, Undone.LEFT_AS_FOUND,
                 "left as found when it did not help: it had been changed since Argus set it",
                 id="left-as-found"),
    pytest.param(Verdict.REFUTED, Undone.LEFT_STANDING,
                 "left as it was found, changed since Argus set it, and the automated sync "
                 "Argus suspended is still suspended: resuming it would overwrite what was found",
                 id="left-standing"),
    pytest.param(Verdict.CONFIRMED, None, "still in place", id="still-in-place")
])
def test_what_became_of_an_action_is_said_in_these_words(
        outcome: Verdict, undone: Undone | None, standing: str) -> None:
    # The whole sentence, because the write-up reads it and Code-Fix is told it
    # in the same words: what each half says is what a responder acts on. Neither
    # left as found nor left standing says by whom it had been changed: a rollback
    # whose sync the platform's own time limit stopped is left so too.
    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(
                _an_action_taken(ROLL_BACK_DEPLOYMENT, outcome, A_ROLLBACK_THAT_SUSPENDED_SYNC,
                                 undone=undone)
            )
        ) \
        .when(
            lambda: [action.standing
                     for action in gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).actions]
        ) \
        .then(
            the_answer_was([standing])
        )


@pytest.mark.unit
@pytest.mark.parametrize("outcome", [Verdict.ESCALATED, Verdict.REFUTED, Verdict.CONFIRMED],
                         ids=["escalated-by-the-walk", "refuted", "unwound-after-confirming"])
def test_an_action_left_standing_says_it_was_left_as_found_with_argus_s_suspension_in_place(
        outcome: Verdict) -> None:
    # The subject was changed since, so it was left as it was found - and the
    # reconciliation Argus suspended is still suspended, because resuming it
    # would overwrite what was found. Said as put back, a reader would take
    # the subject for Argus's again; said as still in place, they would go
    # looking for Argus's change to undo, and miss that sync is still off.
    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(
                _an_action_taken(
                    ROLL_BACK_DEPLOYMENT, outcome, A_ROLLBACK_THAT_SUSPENDED_SYNC,
                    undone=Undone.LEFT_STANDING
                )
            )
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(all_of(
            _mentions_among(
                lambda evidence: [action.standing for action in evidence.actions],
                "left as it was found"
            ),
            _mentions_none_among(
                lambda evidence: [action.standing for action in evidence.actions],
                "somebody"
            ),
            _mentions_among(
                lambda evidence: [action.standing for action in evidence.actions],
                "sync"
            ),
            _mentions_none_among(
                lambda evidence: [action.standing for action in evidence.actions],
                "put back"
            )
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("action_type", "outcome", "undo", "undone", "put_back"), [
    pytest.param(REVERT_FEATURE_FLAG, Verdict.REFUTED, FlagUndo(flag=SOME_FLAG, was_enabled=True),
                 Undone.RESTORED, True, id="put-back"),
    pytest.param(REVERT_FEATURE_FLAG, Verdict.REFUTED, FlagUndo(flag=SOME_FLAG, was_enabled=True),
                 None, False, id="never-put-back"),
    pytest.param(REVERT_FEATURE_FLAG, Verdict.REFUTED, FlagUndo(flag=SOME_FLAG, was_enabled=True),
                 Undone.LEFT_AS_FOUND, False, id="left-as-found"),
    pytest.param(REVERT_FEATURE_FLAG, Verdict.CONFIRMED, FlagUndo(flag=SOME_FLAG, was_enabled=True),
                 None, False, id="still-in-place"),
    pytest.param(DISCARD_CACHE_ENTRIES, Verdict.REFUTED, None, None, False,
                 id="nothing-to-put-back"),
    pytest.param(ROLL_BACK_DEPLOYMENT, Verdict.REFUTED, A_ROLLBACK_THAT_SUSPENDED_SYNC,
                 Undone.LEFT_STANDING, False, id="left-standing")
])
def test_an_action_says_whether_the_walk_put_it_back(
        action_type: ActionType, outcome: Verdict, undo: UndoDescriptor | None,
        undone: Undone | None, *, put_back: bool) -> None:
    # As a fact, not only in the standing's words: the write-up is asked what
    # stops the harm where a change put back left it standing, and reads which
    # changes were put back off this.
    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(
                _an_action_taken(action_type, outcome, undo, undone=undone)
            )
        ) \
        .when(
            lambda: [action.put_back
                     for action in gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).actions]
        ) \
        .then(
            the_answer_was([put_back])
        )


@pytest.mark.unit
@pytest.mark.parametrize(("progress", "standing"), [
    pytest.param(ActionProgress.PERFORMED, "may still be in place", id="made-and-never-judged"),
    pytest.param(ActionProgress.UNKNOWN, "not known whether it was made", id="unaccounted-for"),
    pytest.param(ActionProgress.CLAIMED, "not known whether it was made", id="never-answered")
])
def test_an_action_with_no_verdict_on_file_is_not_said_to_be_still_in_place(
        progress: ActionProgress, standing: str) -> None:
    # A refuted change is put back before its verdict is written, so a worker
    # that died in between left it put back with nothing on file - and a claim
    # that never said more may never have been made. "Still in place" would
    # send a responder to undo what may not be there.
    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(_an_action_left_at(progress))
        ) \
        .when(
            lambda: [action.standing
                     for action in gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).actions]
        ) \
        .then(
            the_answer_was([standing])
        )


@pytest.mark.unit
@pytest.mark.parametrize(("undone", "now"), [
    pytest.param(Undone.RESTORED, "put back", id="put-back"),
    pytest.param(Undone.LEFT_AS_FOUND,
                 "left as found: it had been changed since Argus set it",
                 id="left-as-found")
])
@pytest.mark.parametrize("outcome", [None, Verdict.CONFIRMED], ids=["never-judged", "confirmed"])
def test_a_change_the_cleanup_settled_is_said_as_the_cleanup_left_it(
        outcome: Verdict | None, undone: Undone, now: str) -> None:
    # The run failed, the cleanup after it settled the change, and a person
    # then reported the incident resolved. Told by the verdict alone, the row
    # says the change is still in place, or may be, and a responder is sent to
    # undo what is gone. Nor does a change left as found say by whom it had been
    # changed: a sync the platform's own time limit stopped is left so too.
    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(
                _an_action_the_cleanup_settled(undone, outcome))
        ) \
        .when(
            lambda: [action.standing
                     for action in gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).actions]
        ) \
        .then(
            the_answer_was([now])
        )


@pytest.mark.unit
@pytest.mark.parametrize(("undone", "whatever_it_was"), [
    pytest.param(Undone.RESTORED, "whatever it changed was put back", id="put-back"),
    pytest.param(Undone.LEFT_AS_FOUND,
                 "left as found: it had been changed since Argus planned its change",
                 id="left-as-found")
])
@pytest.mark.parametrize(("progress", "outcome"), IN_DOUBT)
def test_a_change_nobody_can_account_for_that_the_cleanup_settled_says_both(
        progress: ActionProgress, outcome: Verdict | None, undone: Undone,
        whatever_it_was: str) -> None:
    # The cleanup may have found the change, or only the sync stopped for it,
    # and the row does not keep which. So whether it was made stays in doubt,
    # and how it was left does not. Left as found is not said to be anybody
    # else's doing: a suspension an earlier cleanup lifted, and never recorded,
    # is found made and undone since, and nothing says by whom. Nor is it named
    # as not done, whatever its attempt ended on.
    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(_an_action_planned(
                ROLL_BACK_DEPLOYMENT, A_ROLLBACK_THAT_SUSPENDED_SYNC,
                progress=progress, outcome=outcome, undone=undone))
        ) \
        .when(
            lambda: [(action.action, action.standing)
                     for action in gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).actions]
        ) \
        .then(
            the_answer_was([(ROLLING_BACK_IN_NO_TENSE,
                             f"not known whether it was made; {whatever_it_was}")])
        )


@pytest.mark.unit
@pytest.mark.parametrize(("progress", "outcome"), IN_DOUBT)
def test_a_change_nobody_can_account_for_left_standing_is_not_said_to_have_been_made(
        progress: ActionProgress, outcome: Verdict | None) -> None:
    # The put-back may have found the suspension alone, which leaves the change
    # itself as much in doubt as it was: "since Argus set it" would say it was
    # made, and "Did not roll back" that it was not.
    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(_an_action_planned(
                ROLL_BACK_DEPLOYMENT, A_ROLLBACK_THAT_SUSPENDED_SYNC,
                progress=progress, outcome=outcome, undone=Undone.LEFT_STANDING,
                reconciliation_put_back=False))
        ) \
        .when(
            lambda: [(action.action, action.standing, action.paused_sync_of)
                     for action in gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).actions]
        ) \
        .then(
            the_answer_was([(ROLLING_BACK_IN_NO_TENSE,
                             "not known whether it was made; left as it was found, changed since "
                             "Argus planned its change, and the automated sync Argus suspended is "
                             "still suspended: resuming it would overwrite what was found",
                             A_ROLLBACK_THAT_SUSPENDED_SYNC.service)])
        )


@pytest.mark.unit
@pytest.mark.parametrize(("progress", "outcome"), IN_DOUBT)
@pytest.mark.parametrize(("left_behind", "reconciliation_put_back", "way_back"), [
    pytest.param(None, None, (False, False), id="nothing-could-be-asked"),
    pytest.param(None, True, (False, False), id="the-sync-is-back"),
    pytest.param(None, False, (True, True), id="the-sync-is-still-off"),
    pytest.param(A_ROLLBACK_THAT_SUSPENDED_SYNC, False, (True, True),
                 id="a-suspension-kept-and-still-off")
])
def test_a_change_nobody_can_account_for_that_the_cleanup_could_not_establish_stays_in_doubt(
        progress: ActionProgress, outcome: Verdict | None, left_behind: UndoDescriptor | None,
        way_back: tuple[bool, bool], *, reconciliation_put_back: bool | None) -> None:
    # The cleanup asked and could not tell. A verdict on file says what the
    # attempt ended on and not that the change was made, so with one or without
    # it is never "still in place" - nor "not done", nor something that can be
    # put back where nothing is known to be out there.
    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(_an_action_planned(
                ROLL_BACK_DEPLOYMENT, A_ROLLBACK_THAT_SUSPENDED_SYNC, left_behind=left_behind,
                progress=progress, outcome=outcome, undone=Undone.NOT_ESTABLISHED,
                reconciliation_put_back=reconciliation_put_back))
        ) \
        .when(
            lambda: [(action.action, action.standing,
                      (action.has_a_way_back, action.left_behind_known))
                     for action in gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).actions]
        ) \
        .then(
            the_answer_was([(ROLLING_BACK_IN_NO_TENSE, "not known whether it was made",
                             way_back)])
        )


@pytest.mark.unit
@pytest.mark.parametrize("progress", [ActionProgress.CLAIMED, ActionProgress.UNKNOWN],
                         ids=["claimed", "unknown"])
@pytest.mark.parametrize(("left_behind", "way_back"), [
    pytest.param(None, (False, False), id="nothing-kept"),
    pytest.param(A_ROLLBACK_THAT_SUSPENDED_SYNC, (True, True), id="a-suspension-kept")
])
def test_a_change_nobody_can_account_for_that_no_cleanup_asked_after_stays_in_doubt(
        progress: ActionProgress, left_behind: UndoDescriptor | None,
        way_back: tuple[bool, bool]) -> None:
    # A person resolved the incident before anything asked the estate about it.
    # As little is known as where the cleanup asked and could not tell, so it is
    # offered as something that can be put back only where something was kept.
    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(_an_action_planned(
                ROLL_BACK_DEPLOYMENT, A_ROLLBACK_THAT_SUSPENDED_SYNC, left_behind=left_behind,
                progress=progress, undone=None))
        ) \
        .when(
            lambda: [(action.action, action.standing,
                      (action.has_a_way_back, action.left_behind_known))
                     for action in gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).actions]
        ) \
        .then(
            the_answer_was([(ROLLING_BACK_IN_NO_TENSE, "not known whether it was made",
                             way_back)])
        )


@pytest.mark.unit
@pytest.mark.parametrize("undone", [Undone.RESTORED, Undone.LEFT_AS_FOUND, Undone.LEFT_STANDING,
                                    Undone.NOT_ESTABLISHED])
def test_a_candidate_whose_change_the_cleanup_left_in_doubt_is_not_said_as_never_tried(
        undone: Undone) -> None:
    # The candidate says how far its action got as the action does, so it stays
    # in doubt with it.
    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(_an_action_planned(
                ROLL_BACK_DEPLOYMENT, A_ROLLBACK_THAT_SUSPENDED_SYNC,
                progress=ActionProgress.NOT_PERFORMED, outcome=Verdict.ESCALATED, undone=undone))
        ) \
        .when(
            lambda: [candidate.progress for candidate in
                     gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).candidates]
        ) \
        .then(
            the_answer_was([ActionProgress.UNKNOWN])
        )


@pytest.mark.unit
@pytest.mark.parametrize(("left_behind", "standing", "has_a_way_back"), [
    pytest.param(None, "not known whether anything was changed", False, id="nothing-kept"),
    pytest.param(A_ROLLBACK_THAT_SUSPENDED_SYNC,
                 "not known whether it was made; what it changed on the way is still in place",
                 True, id="a-suspension-kept")
])
def test_a_write_whose_answer_was_lost_that_no_cleanup_answered_for_is_said_by_its_attempt(
        left_behind: UndoDescriptor | None, standing: str, *, has_a_way_back: bool) -> None:
    # Nothing asked the estate about it, so the attempt's own account is all
    # there is: not performed, and what it left not known. Read as in doubt
    # alone, it would be offered as something that can be put back.
    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(_an_action_planned(
                ROLL_BACK_DEPLOYMENT, A_ROLLBACK_THAT_SUSPENDED_SYNC, left_behind=left_behind,
                progress=ActionProgress.NOT_PERFORMED, outcome=Verdict.ESCALATED, undone=None))
        ) \
        .when(
            lambda: [(action.action, action.standing, action.progress,
                      action.has_a_way_back, action.left_behind_known)
                     for action in gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).actions]
        ) \
        .then(
            the_answer_was([(f"Did not roll back the deployment of {SOME_FLAG}", standing,
                             ActionProgress.NOT_PERFORMED, has_a_way_back, False)])
        )


@pytest.mark.unit
@pytest.mark.parametrize(("action_type", "left_behind", "undone", "standing"), [
    pytest.param(ROLL_BACK_DEPLOYMENT, A_ROLLBACK_THAT_SUSPENDED_SYNC, Undone.RESTORED,
                 "not made; what it changed on the way was put back",
                 id="a-suspension-put-back"),
    pytest.param(ROLL_BACK_DEPLOYMENT, A_ROLLBACK_THAT_SUSPENDED_SYNC, Undone.LEFT_AS_FOUND,
                 "not made; what it changed on the way was left as found: it had been "
                 "changed since Argus set it", id="a-suspension-left-as-found"),
    pytest.param(REVERT_FEATURE_FLAG, FlagUndo(flag=SOME_FLAG, was_enabled=True), Undone.RESTORED,
                 "made at the provider but never seen in effect; put back",
                 id="a-flag-never-seen-set-put-back"),
    pytest.param(REVERT_FEATURE_FLAG, FlagUndo(flag=SOME_FLAG, was_enabled=True),
                 Undone.LEFT_AS_FOUND,
                 "made at the provider but never seen in effect; left as found: it had been "
                 "changed since Argus set it",
                 id="a-flag-never-seen-set-left-as-found")
])
def test_what_an_action_never_performed_left_is_said_as_the_cleanup_left_it(
        action_type: ActionType, left_behind: UndoDescriptor, undone: Undone,
        standing: str) -> None:
    # What the attempt left on the way was there for somebody to undo until the
    # cleanup settled it. Said as still in place, it sends them all the same.
    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(
                _an_action_taken(action_type, Verdict.ESCALATED, left_behind,
                                 performed=False, undone=undone)
            )
        ) \
        .when(
            lambda: [action.standing
                     for action in gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).actions]
        ) \
        .then(
            the_answer_was([standing])
        )


@pytest.mark.unit
def test_an_action_never_performed_is_said_as_not_done_and_as_changing_nothing() -> None:
    # A platform that never answered: nothing was rolled back and nothing is in
    # place, and the write-up said both the other way round.
    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(
                _an_action_taken(
                    ROLL_BACK_DEPLOYMENT, Verdict.PLATFORM_UNREACHABLE, None, performed=False
                )
            )
        ) \
        .when(
            lambda: [(action.action, action.standing, action.progress,
                      action.has_a_way_back, action.left_behind_known)
                     for action in gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).actions]
        ) \
        .then(
            # Nothing to put back either: a rollback's kind leaves a way
            # back, and one never made left nothing.
            the_answer_was([(f"Did not roll back the deployment of {SOME_FLAG}",
                             "nothing was changed", ActionProgress.NOT_PERFORMED, False,
                             True)])
        )


@pytest.mark.unit
@pytest.mark.parametrize("progress", [
    ActionProgress.CLAIMED, ActionProgress.UNKNOWN, ActionProgress.NOT_PERFORMED
], ids=["claimed", "unknown", "refused-and-what-it-left-not-known"])
def test_a_change_the_platform_was_asked_after_and_did_not_hold_is_said_as_never_made(
        progress: ActionProgress) -> None:
    # The attempt could not say whether it was made, and the platform could:
    # what Argus writes there carries the claim's mark, which a put-back leaves
    # on it, so a change made and put back is not answered as one not there.
    # Read off the attempt alone, the document says nobody knows, and that
    # there is something to put back.
    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(_an_action_planned(
                ROLL_BACK_DEPLOYMENT, A_ROLLBACK_THAT_SUSPENDED_SYNC, progress=progress,
                undone=Undone.NO_UNDO_WAS_OWED, reconciliation_put_back=True))
        ) \
        .when(
            lambda: [(action.action, action.standing, action.progress,
                      action.has_a_way_back, action.left_behind_known)
                     for action in gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).actions]
        ) \
        .then(
            the_answer_was([(f"Did not roll back the deployment of {SOME_FLAG}",
                             "nothing was changed", ActionProgress.NOT_PERFORMED, False,
                             True)])
        )


@pytest.mark.unit
@pytest.mark.parametrize("progress", [ActionProgress.CLAIMED, ActionProgress.UNKNOWN],
                         ids=["claimed", "unknown"])
def test_a_candidate_whose_change_the_platform_did_not_hold_was_never_tried(
        progress: ActionProgress) -> None:
    # A candidate says how far its action got, and says it as the action does:
    # called never made in one row and in doubt in another, one attempt is told
    # two ways.
    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(_an_action_planned(
                ROLL_BACK_DEPLOYMENT, A_ROLLBACK_THAT_SUSPENDED_SYNC, progress=progress,
                undone=Undone.NO_UNDO_WAS_OWED, reconciliation_put_back=True))
        ) \
        .when(
            lambda: [candidate.progress for candidate in
                     gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).candidates]
        ) \
        .then(
            the_answer_was([ActionProgress.NOT_PERFORMED])
        )


@pytest.mark.unit
@pytest.mark.parametrize("progress", [
    ActionProgress.CLAIMED, ActionProgress.UNKNOWN, ActionProgress.NOT_PERFORMED
], ids=["claimed", "unknown", "refused-and-what-it-left-not-known"])
def test_a_flag_change_that_was_not_there_when_asked_after_is_not_said_as_never_made(
        progress: ActionProgress) -> None:
    # A flag Argus switched and an earlier cleanup put back, whose record was
    # lost, is answered as one never switched is: the provider's history ends
    # where the plan found the flag, both times. So whether it was made stays in
    # doubt, and only that there is nothing to put back does not.
    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(_an_action_planned(
                REVERT_FEATURE_FLAG, FlagUndo(flag=SOME_FLAG, was_enabled=True),
                progress=progress, undone=Undone.NO_UNDO_WAS_OWED))
        ) \
        .when(
            lambda: [(action.action, action.standing, action.progress,
                      action.has_a_way_back, action.left_behind_known)
                     for action in gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).actions]
        ) \
        .then(
            the_answer_was([(f"Reverting {SOME_FLAG}", NOT_THERE_WHEN_ASKED_AFTER,
                             ActionProgress.UNKNOWN, False, True)])
        )


@pytest.mark.unit
def test_a_flag_change_announced_and_then_not_there_is_not_said_to_have_changed_nothing(
) -> None:
    # The worker said the flag was reverted and could not write it on the row.
    # "Nothing was changed" beside its own announcement is one line saying both.
    dont_care_minute = "2026-09-02T11:52:00Z"
    an_attempt = _an_action_planned(
        REVERT_FEATURE_FLAG, FlagUndo(flag=SOME_FLAG, was_enabled=True),
        progress=ActionProgress.CLAIMED, undone=Undone.NO_UNDO_WAS_OWED)

    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(
                an_attempt, followed_by=[_announced(an_attempt, at=dont_care_minute)])
        ) \
        .when(
            lambda: [(action.action, action.standing)
                     for action in gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).actions]
        ) \
        .then(
            the_answer_was([(f"Reverted the feature flag {SOME_FLAG}",
                             NOT_THERE_WHEN_ASKED_AFTER)])
        )


@pytest.mark.unit
@pytest.mark.parametrize("progress", [
    ActionProgress.CLAIMED, ActionProgress.UNKNOWN, ActionProgress.NOT_PERFORMED
], ids=["claimed", "unknown", "refused-and-what-it-left-not-known"])
def test_a_candidate_whose_flag_change_was_not_there_is_not_said_as_never_tried(
        progress: ActionProgress) -> None:
    # The candidate says how far its action got as the action does, so it stays
    # in doubt with it.
    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(_an_action_planned(
                REVERT_FEATURE_FLAG, FlagUndo(flag=SOME_FLAG, was_enabled=True),
                progress=progress, undone=Undone.NO_UNDO_WAS_OWED))
        ) \
        .when(
            lambda: [candidate.progress for candidate in
                     gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).candidates]
        ) \
        .then(
            the_answer_was([ActionProgress.UNKNOWN])
        )


@pytest.mark.unit
def test_a_discard_nobody_can_account_for_that_owed_no_undo_stays_in_doubt() -> None:
    # A discard owes no undo whether or not it was made, so that none was owed
    # says nothing of whether it was: the figures may be gone, and "never made"
    # would say they are not.
    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(_an_action_planned(
                DISCARD_CACHE_ENTRIES, None, progress=ActionProgress.UNKNOWN,
                undone=Undone.NO_UNDO_WAS_OWED))
        ) \
        .when(
            lambda: [(action.standing, action.progress)
                     for action in gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).actions]
        ) \
        .then(
            the_answer_was([("nothing to put back", ActionProgress.UNKNOWN)])
        )


@pytest.mark.unit
def test_an_action_a_tier_refused_unaccountably_is_not_said_to_have_changed_nothing() -> None:
    # A refusal nobody can account for - a change request whose answer was
    # lost, a tool that raised for a reason nobody foresaw - and nobody can say
    # what production holds. Nor that there is nothing to put back.
    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(
                _an_action_taken(
                    ROLL_BACK_DEPLOYMENT, Verdict.ESCALATED, None, performed=False,
                    left_behind_known=False
                )
            )
        ) \
        .when(
            lambda: [(action.standing, action.has_a_way_back, action.left_behind_known)
                     for action in gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).actions]
        ) \
        .then(
            the_answer_was([("not known whether anything was changed", False, False)])
        )


@pytest.mark.unit
def test_an_action_a_tier_refused_before_asking_for_any_change_is_said_to_have_changed_nothing(
) -> None:
    # A tier that refused before asking for any change - "could not read
    # [io-shop]" - said so, and the row kept it: the write-up says nothing was
    # changed rather than that nobody knows.
    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(
                _an_action_taken(
                    ROLL_BACK_DEPLOYMENT, Verdict.ESCALATED, None, performed=False,
                    left_behind_known=True
                )
            )
        ) \
        .when(
            lambda: [(action.standing, action.has_a_way_back, action.left_behind_known)
                     for action in gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).actions]
        ) \
        .then(
            the_answer_was([("nothing was changed", False, True)])
        )


@pytest.mark.unit
def test_an_action_whose_answer_was_lost_after_a_suspension_says_both() -> None:
    # The suspension is in place either way, and whether the rollback itself
    # landed is what nobody can say.
    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(
                _an_action_taken(
                    ROLL_BACK_DEPLOYMENT, Verdict.ESCALATED,
                    DeploymentRollbackUndo(service=SOME_FLAG,
                                           was_on=DeploymentRef(id="41", revision="0f1e2d3"),
                                           rolled_back_to=DeploymentRef(id="40",
                                                                        revision="9e8d7c6"),
                                           was_reconciling_itself=True,
                                           deployed_as=None),
                    performed=False, left_behind_known=False
                )
            )
        ) \
        .when(
            lambda: [(action.standing, action.has_a_way_back)
                     for action in gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).actions]
        ) \
        .then(
            the_answer_was([("not known whether it was made; what it changed on the way "
                             "is still in place", True)])
        )


@pytest.mark.unit
def test_a_flag_set_at_the_provider_and_never_seen_in_effect_is_said_as_made() -> None:
    # "Not made" would be false: the provider took the write. What nobody saw
    # is the flag evaluating as set, and what is left is the flag itself.
    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(
                _an_action_taken(
                    REVERT_FEATURE_FLAG, Verdict.ESCALATED,
                    FlagUndo(flag=SOME_FLAG, was_enabled=True), performed=False,
                    left_behind_known=True
                )
            )
        ) \
        .when(
            lambda: [(action.standing, action.has_a_way_back)
                     for action in gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).actions]
        ) \
        .then(
            the_answer_was([("made at the provider but never seen in effect; still in "
                             "place", True)])
        )


@pytest.mark.unit
@pytest.mark.parametrize("progress", [ActionProgress.CLAIMED, ActionProgress.UNKNOWN],
                         ids=["claimed", "unknown"])
def test_an_action_nobody_can_account_for_is_named_in_no_tense(progress: ActionProgress) -> None:
    # Nothing announced it and nothing says it ran, so "Reverted the feature
    # flag" would claim it was done and "Did not" that it was not. How far it
    # got travels with it, so the brief lists it under neither heading.
    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(_an_action_left_at(progress))
        ) \
        .when(
            lambda: [(action.action, action.progress)
                     for action in gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).actions]
        ) \
        .then(
            the_answer_was([(f"Reverting {SOME_FLAG}", progress)])
        )


@pytest.mark.unit
def test_an_action_never_performed_that_left_something_on_the_way_says_it_is_in_place() -> None:
    # The platform went after the sync was suspended: the rollback was not
    # made, and the suspension it left is still there for somebody to undo.
    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(
                _an_action_taken(
                    ROLL_BACK_DEPLOYMENT, Verdict.PLATFORM_UNREACHABLE,
                    DeploymentRollbackUndo(service=SOME_FLAG,
                                           was_on=DeploymentRef(id="41", revision="0f1e2d3"),
                                           rolled_back_to=DeploymentRef(id="40",
                                                                        revision="9e8d7c6"),
                                           was_reconciling_itself=True,
                                           deployed_as=None),
                    performed=False
                )
            )
        ) \
        .when(
            lambda: [(action.standing, action.has_a_way_back)
                     for action in gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).actions]
        ) \
        .then(
            the_answer_was([("not made; what it changed on the way is still in place",
                             True)])
        )


@pytest.mark.unit
def test_an_action_with_no_way_back_is_said_to_leave_nothing_to_put_back() -> None:
    # A discard of stale cached figures changed something real and owes nothing
    # back. "Still in place" would send somebody looking for a change to undo.
    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(
                _an_action_taken(DISCARD_CACHE_ENTRIES, Verdict.CONFIRMED, None)
            )
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _mentions_among(
                lambda evidence: [action.standing for action in evidence.actions],
                "nothing to put back"
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize(("outcome", "was_reconciling_itself", "undone", "paused"), [
    pytest.param(Verdict.CONFIRMED, True, None, "io-shop", id="standing-with-sync-stopped"),
    pytest.param(Verdict.REFUTED, True, Undone.RESTORED, None, id="put-back"),
    pytest.param(Verdict.REFUTED, True, None, "io-shop", id="never-put-back"),
    pytest.param(Verdict.CONFIRMED, False, None, None, id="sync-found-stopped")
])
def test_an_action_standing_with_automatic_sync_stopped_says_whose(
        outcome: Verdict, *, was_reconciling_itself: bool, undone: Undone | None,
        paused: str | None) -> None:
    # A rollback stops the platform syncing the application from its
    # repository, and leaves it stopped while the rollback stands. Put back,
    # sync is put back with it; found stopped, Argus stopped nothing.
    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(
                _an_action_taken(
                    ROLL_BACK_DEPLOYMENT, outcome,
                    DeploymentRollbackUndo(
                        service="io-shop",
                        was_on=DeploymentRef(
                            id="2", revision="7c3ca00c7528df68d533f6e87acd4f23a55ab342"
                        ),
                        rolled_back_to=DeploymentRef(
                            id="1", revision="544cef36a8eaf45c5b030c3d5c21473d8176cef3"
                        ),
                        was_reconciling_itself=was_reconciling_itself,
                        deployed_as=None),
                    undone=undone
                )
            )
        ) \
        .when(
            lambda: [action.paused_sync_of
                     for action in gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).actions]
        ) \
        .then(
            the_answer_was([paused])
        )


@pytest.mark.unit
def test_an_action_is_said_in_words() -> None:
    # The document's resolution, action items and timeline all read this, and
    # a reader is not owed the action's tag.
    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(
                _an_action_taken(
                    REVERT_FEATURE_FLAG, Verdict.CONFIRMED,
                    FlagUndo(flag=SOME_FLAG, was_enabled=True)
                )
            )
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _mentions_among(
                lambda evidence: [action.action for action in evidence.actions],
                f"Reverted the feature flag {SOME_FLAG}"
            )
        )


@pytest.mark.unit
def test_an_action_of_a_kind_argus_no_longer_knows_keeps_its_tag() -> None:
    # History is not rewritten: a kind since renamed has no words of its own,
    # so the action is said by the tag it was recorded under and what it was
    # done to.
    some_retired_kind = "some-retired-action"
    some_subject = "some-subject"

    Scenario() \
        .given(
            an_attempt := _an_action_taken(REVERT_FEATURE_FLAG, Verdict.CONFIRMED,
                                           FlagUndo(flag=some_subject, was_enabled=True),
                                           subject=some_subject),
            an_incident := an_ended_incident(
                candidates=[an_attempt.candidate],
                actions=[an_attempt.action.model_copy(update={"type": some_retired_kind})]
            )
        ) \
        .when(
            lambda: [action.action
                     for action in gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).actions]
        ) \
        .then(
            the_answer_was([f"{some_retired_kind} on {some_subject}"])
        )


@pytest.mark.unit
@pytest.mark.parametrize("announced", [True, False], ids=["off-its-line", "off-its-row"])
def test_a_pin_is_said_with_the_card_it_held_the_pods_to(*, announced: bool) -> None:
    # Said without it, an overview that also spoke of purchases held for
    # review read "held the pods" as a pause. Off the account's line where
    # there is one, and off the row's undo descriptor where there is none.
    some_application = "io-shop"
    some_card = "Tesla-V100-SXM2-16GB"

    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(
                _a_pin_taken(some_application, some_card, announced=announced)
            )
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _mentions_among(
                lambda evidence: [action.action for action in evidence.actions],
                f"Held the pods of {some_application} to {some_card}"
            )
        )


@pytest.mark.unit
def test_an_action_carries_the_candidate_it_was_for() -> None:
    # By that candidate's place among the candidates, which is what its label
    # counts. Nothing else says which an action was for: the move to
    # mitigating names none, and a write-up left to guess credited the action
    # to the leading candidate and called the one it was for never acted on.
    Scenario() \
        .given(
            the_leading_cause := _a_candidate("the leading cause", confidence=0.9, number=1),
            the_attempt := _an_action_taken(ROLL_BACK_DEPLOYMENT, Verdict.ESCALATED, None,
                                            performed=False, number=2),
            an_incident := an_ended_incident(
                candidates=[the_leading_cause, the_attempt.candidate],
                actions=[the_attempt.action]
            )
        ) \
        .when(
            lambda: [action.candidate
                     for action in gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).actions]
        ) \
        .then(
            the_answer_was([2])
        )


@pytest.mark.unit
def test_an_action_carries_what_it_came_to_on_each_earlier_incident_that_tried_it() -> None:
    # Matched on the experiment, as memory matches it: a service restarted is no repeat
    # of a flag reverted. Once per earlier incident, though a walk recalls it again each
    # round.
    the_earlier_incident = "3f2b1a09-0000-4000-8000-00000000000a"
    another_earlier_incident = "3f2b1a09-0000-4000-8000-00000000000b"
    this_action = ActionIdentity(action_type=REVERT_FEATURE_FLAG, subject=SOME_FLAG)
    another_action = ActionIdentity(action_type=ROLL_BACK_DEPLOYMENT, subject=SOME_FLAG)

    def a_recall() -> SimilarIncidentsRecalled:
        return SimilarIncidentsRecalled(
            incident_id=DONT_CARE_INCIDENT_ID,
            recalled=[
                RecalledIncident(incident_id=the_earlier_incident,
                                 tried=[WhatWasTried(identity=this_action,
                                                     verdict=Verdict.REFUTED,
                                                     switched_on=False)]),
                RecalledIncident(incident_id=another_earlier_incident,
                                 tried=[WhatWasTried(identity=another_action,
                                                     verdict=Verdict.CONFIRMED)])])

    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(
                _an_action_taken(REVERT_FEATURE_FLAG, Verdict.REFUTED,
                                 FlagUndo(flag=SOME_FLAG, was_enabled=True)),
                followed_by=[a_recall(), a_recall()]
            )
        ) \
        .when(
            lambda: [action.tried_before
                     for action in gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).actions]
        ) \
        .then(
            the_answer_was([[Verdict.REFUTED]])
        )


@pytest.mark.unit
@pytest.mark.parametrize(("switched_on", "tried_before"), [
    (False, [Verdict.REFUTED]), (True, []), (None, [])
], ids=["the same way", "the other way", "nobody recorded which"])
def test_a_flag_was_reverted_before_only_where_it_was_switched_the_same_way(
    *, switched_on: bool | None, tried_before: list[Verdict]
) -> None:
    # Said of switching it the other way, "Argus had also reverted it" would tell a reader
    # that what was done here had been tried.
    what_the_earlier_incident_tried = WhatWasTried(
        identity=ActionIdentity(action_type=REVERT_FEATURE_FLAG, subject=SOME_FLAG),
        verdict=Verdict.REFUTED, switched_on=switched_on
    )

    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(
                _an_action_taken(REVERT_FEATURE_FLAG, Verdict.CONFIRMED,
                                 FlagUndo(flag=SOME_FLAG, was_enabled=True)),
                followed_by=[SimilarIncidentsRecalled(
                    incident_id=DONT_CARE_INCIDENT_ID,
                    recalled=[RecalledIncident(incident_id=new_id(),
                                               tried=[what_the_earlier_incident_tried])]
                )]
            )
        ) \
        .when(
            lambda: [action.tried_before
                     for action in gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).actions]
        ) \
        .then(
            the_answer_was([tried_before])
        )


@pytest.mark.unit
@pytest.mark.parametrize(("took_away", "tried_before"), [
    (A_ROLLBACK_THAT_SUSPENDED_SYNC.was_on.revision, [Verdict.REFUTED]),
    (A_ROLLBACK_THAT_SUSPENDED_SYNC.rolled_back_to.revision, []),
    (None, [])
], ids=["the same revision", "another revision", "nobody recorded which"])
def test_a_rollback_was_tried_before_only_where_it_took_the_same_revision_away(
    took_away: str | None, tried_before: list[Verdict]
) -> None:
    # Said of another deployment, "Argus had also rolled it back" would tell a reader
    # that this one had been tried.
    the_service = A_ROLLBACK_THAT_SUSPENDED_SYNC.service
    what_the_earlier_incident_tried = WhatWasTried(
        identity=ActionIdentity(action_type=ROLL_BACK_DEPLOYMENT, subject=the_service),
        verdict=Verdict.REFUTED, took_away=took_away
    )

    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(
                _an_action_taken(ROLL_BACK_DEPLOYMENT, Verdict.CONFIRMED,
                                 A_ROLLBACK_THAT_SUSPENDED_SYNC, subject=the_service),
                followed_by=[SimilarIncidentsRecalled(
                    incident_id=DONT_CARE_INCIDENT_ID,
                    recalled=[RecalledIncident(incident_id=new_id(),
                                               tried=[what_the_earlier_incident_tried])]
                )]
            )
        ) \
        .when(
            lambda: [action.tried_before
                     for action in gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).actions]
        ) \
        .then(
            the_answer_was([tried_before])
        )


@pytest.mark.unit
def test_an_action_carries_the_verdict_it_reached() -> None:
    # The document numbers an action that brought recovery as an action item
    # already done, so whether it did has to arrive as the verdict, not as a
    # word somewhere in a sentence about it.
    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(
                _an_action_taken(
                    REVERT_FEATURE_FLAG, Verdict.CONFIRMED,
                    FlagUndo(flag=SOME_FLAG, was_enabled=True)
                )
            )
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _carries_one_action_whose_verdict_was(Verdict.CONFIRMED)
        )


@pytest.mark.unit
def test_an_action_is_dated_by_when_it_was_taken_not_by_when_it_was_claimed() -> None:
    # The row is a claim written before anything happens, so that a walk
    # resumed inside the step is refused by the database. Dated by the claim,
    # the action comes before the agent was even called in to take it.
    some_taken_at = parse_iso("2026-10-11T23:44:44Z")

    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(
                _an_action_claimed_then_taken(some_taken_at)
            )
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _dates_its_one_action_at(some_taken_at)
        )


@pytest.mark.unit
def test_an_action_is_dated_from_its_claim_whatever_its_announcement_says() -> None:
    # Where the minutes asked whether the incident was ever watched end: the
    # last moment known to come before the write was sent, which is the claim.
    # The announcement is when the change was said, and a write's answer can
    # come back a minute after the service acted - dated by it, rows the service
    # restored from its own minute of the change read as the sight never lost.
    some_taken_at = parse_iso("2026-10-11T23:44:44Z")
    # Before the announcement, in an earlier minute, so the claim and the
    # announcement cannot be mistaken for each other.
    some_claimed_at = some_taken_at - SOME_GAP_BEFORE_THE_ANNOUNCEMENT

    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(
                _an_action_claimed_then_taken(some_taken_at, claimed_at=some_claimed_at)
            )
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(all_of(
            _dates_its_one_action_at(some_taken_at),
            _its_one_action_is_dated_from(some_claimed_at)
        ))


@pytest.mark.unit
def test_an_action_never_performed_is_dated_by_the_verdict_that_says_so() -> None:
    # An attempt that ended before its write is announced by nothing, and its
    # verdict is the one line that says it. Dated by its claim, a roll-back the
    # platform refused stood before the agent reaching for it was called in.
    some_verdict_at = parse_iso("2026-11-02T17:41:11Z")

    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(
                _an_action_claimed_then_not_performed(some_verdict_at)
            )
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _dates_its_one_action_at(some_verdict_at)
        )


@pytest.mark.unit
def test_each_action_points_at_its_own_line_once_each_wait_is_told_once() -> None:
    # The document marks the line that took the action credited with the
    # recovery, by its place in the timeline. The timeline tells a wait by its
    # last look alone, so a place counted before the looks were dropped puts an
    # action that followed a wait on a line further on.
    some_other_flag = "some-other-flag"

    Scenario() \
        .given(
            the_first := _a_candidate_acted_on(SOME_FLAG, Verdict.REFUTED,
                                               "2026-09-02T12:05:00Z"),
            the_second := _a_candidate_acted_on(some_other_flag, Verdict.CONFIRMED,
                                                "2026-09-02T12:08:00Z"),
            an_incident := _an_incident_that_attempted(
                the_first,
                the_second,
                followed_by=[
                    _announced(the_first, "2026-09-02T12:05:00Z"),
                    RecoveryChecked(incident_id=DONT_CARE_INCIDENT_ID,
                                    at=parse_iso("2026-09-02T12:06:10Z"),
                                    minute="2026-09-02T12:06:00Z", recovered=False),
                    RecoveryChecked(incident_id=DONT_CARE_INCIDENT_ID,
                                    at=parse_iso("2026-09-02T12:06:20Z"),
                                    minute="2026-09-02T12:06:00Z", recovered=False),
                    RecoveryChecked(incident_id=DONT_CARE_INCIDENT_ID,
                                    at=parse_iso("2026-09-02T12:07:10Z"),
                                    minute="2026-09-02T12:07:00Z", recovered=False),
                    _announced(the_second, "2026-09-02T12:08:00Z")
                ]
            )
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _each_action_is_said_by_the_line_it_points_at()
        )


@pytest.mark.unit
def test_an_action_announced_twice_points_at_the_announcement_it_was_taken_by() -> None:
    # Where an account holds more than one announcement of an action, on the
    # same candidate, the last is the one the action is dated and said by - so
    # it is the line the document marks.
    the_last_announcement = "2026-09-02T12:09:00Z"

    Scenario() \
        .given(
            the_attempt := _a_candidate_acted_on(SOME_FLAG, Verdict.CONFIRMED,
                                                 "2026-09-02T12:05:00Z"),
            an_incident := _an_incident_that_attempted(
                the_attempt,
                followed_by=[_announced(the_attempt, "2026-09-02T12:05:00Z"),
                             _announced(the_attempt, the_last_announcement)]
            )
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(all_of(
            _dates_its_one_action_at(parse_iso(the_last_announcement)),
            _each_action_is_said_by_the_line_it_points_at()))


@pytest.mark.unit
def test_the_evidence_points_at_each_line_saying_the_gate_refused_to_act() -> None:
    # A refusal is a decision about how the incident ended, which the document
    # lists beside the actions taken - by its line in the timeline, so it is
    # dated and said as the timeline says it.
    the_refusal = "2026-09-02T12:05:00Z"

    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                ActionRefused(incident_id=DONT_CARE_INCIDENT_ID, hypothesis_id=None,
                              refusal=Refusal.WOULD_UNDO_A_MEANT_CHANGE,
                              at=parse_iso(the_refusal),
                              candidate_number=None)
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _points_at_refusals_dated([(parse_iso(the_refusal),
                                        Refusal.WOULD_UNDO_A_MEANT_CHANGE)])
        )


@pytest.mark.unit
def test_a_claim_refused_for_an_open_subject_is_a_declined_step_said_in_its_own_sentence() -> None:
    # Declined at the claim rather than at the gate, and still a decision about
    # how the incident ended: pointed at as a refusal like the gate's, and its
    # line says the refusal's own sentence and whose the other change is.
    the_refusal = "2026-09-02T12:05:00Z"
    another_incident = "7b3d5f1e-0000-4000-8000-0000000000b2"
    another_incident_short = another_incident[:8]
    its_sentence = (f"{why_it_was_refused(Refusal.SUBJECT_ALREADY_OPEN)} - incident "
                    f"{another_incident_short}'s")

    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                ActionRefused(incident_id=DONT_CARE_INCIDENT_ID, hypothesis_id=None,
                              refusal=Refusal.SUBJECT_ALREADY_OPEN,
                              open_in=another_incident,
                              at=parse_iso(the_refusal),
                              candidate_number=None)
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(all_of(
            _points_at_refusals_dated([(parse_iso(the_refusal),
                                        Refusal.SUBJECT_ALREADY_OPEN)]),
            _the_refusal_s_line_says(its_sentence)
        ))


@pytest.mark.unit
def test_the_evidence_carries_the_fix_that_was_proposed() -> None:
    # Read off the event rather than left in the timeline for the model to
    # notice. The walk opened the pull request and recorded where; a document
    # that depended on the summary mentioning it loses the address on every run
    # whose prose reads perfectly well without one.
    where_it_can_be_read = "https://github.invalid/ohadraz/io-shop/pull/7"

    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                FixAttempted(
                    incident_id=DONT_CARE_INCIDENT_ID,
                    outcome=FixOutcome.PROPOSED,
                    pull_request=OpenedPullRequest(
                        number=7,
                        url=where_it_can_be_read,
                        branch="argus/fix-abc"
                    ),
                    detail="dont care what the node said"
                )
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _carries_the_proposal_at(where_it_can_be_read)
        )


@pytest.mark.unit
def test_of_two_fixes_proposed_the_last_is_the_one_carried() -> None:
    # An incident that went back to investigate can reach the code twice, and
    # what a reader wants is the proposal that stands rather than the one that
    # was superseded.
    where_the_superseded_one_is = "https://github.invalid/ohadraz/io-shop/pull/7"
    where_the_one_that_stands_is = "https://github.invalid/ohadraz/io-shop/pull/8"
    dont_care_number = 7
    dont_care_branch = "argus/fix-abc"

    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                FixAttempted(
                    incident_id=DONT_CARE_INCIDENT_ID, outcome=FixOutcome.PROPOSED,
                    pull_request=OpenedPullRequest(number=dont_care_number,
                                                   url=where_the_superseded_one_is,
                                                   branch=dont_care_branch),
                    detail="dont care"),
                FixAttempted(
                    incident_id=DONT_CARE_INCIDENT_ID, outcome=FixOutcome.PROPOSED,
                    pull_request=OpenedPullRequest(number=dont_care_number,
                                                   url=where_the_one_that_stands_is,
                                                   branch=dont_care_branch),
                    detail="dont care")
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _carries_the_proposal_at(where_the_one_that_stands_is)
        )


@pytest.mark.unit
def test_an_incident_that_read_the_code_and_changed_nothing_carries_no_fix() -> None:
    # The ordinary ending, and a real one: the flag went back and there was
    # nothing in the code to change. The step still published its event, so an
    # evidence bundle reading "there was a fix" off the event's presence rather
    # than off its pull request would invent a proposal.
    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                FixAttempted(
                    incident_id=DONT_CARE_INCIDENT_ID,
                    outcome=FixOutcome.NOT_WARRANTED,
                    pull_request=None,
                    detail="dont care what the node said"
                )
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _carries_no_proposal()
        )


@pytest.mark.unit
def test_an_incident_whose_code_was_never_read_carries_nothing_of_a_reading() -> None:
    # No attempt is told from one that found nothing: a fact left empty rather
    # than absent, or a "no" where nobody asked, would describe a reading there
    # never was.
    Scenario() \
        .given(
            an_incident := an_ended_incident()
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _carries_nothing_of_a_reading_of_the_code()
        )


@pytest.mark.unit
def test_the_evidence_carries_what_code_fix_last_said_of_the_code() -> None:
    # The last attempt's, for the reason the proposal is the last one: a walk
    # that went back to investigate can reach the code twice, and what stands
    # is what was said of it last.
    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                FixAttempted(
                    incident_id=DONT_CARE_INCIDENT_ID, outcome=FixOutcome.NOT_WARRANTED,
                    detail="dont care", explanation="an earlier reading"),
                FixAttempted(
                    incident_id=DONT_CARE_INCIDENT_ID, outcome=FixOutcome.NOT_WARRANTED,
                    detail="dont care", explanation="the reading that stands")
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _carries_what_code_fix_said("the reading that stands")
        )


@pytest.mark.unit
def test_the_evidence_carries_which_branch_code_fix_read_off_the_reading_that_stands() -> None:
    # Off the same attempt as what it said: the branch and whether it held what
    # ran are facts about that reading, and an earlier attempt's would describe
    # a reading the document no longer shows.
    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                FixAttempted(
                    incident_id=DONT_CARE_INCIDENT_ID, outcome=FixOutcome.NOT_WARRANTED,
                    detail="dont care", explanation="an earlier reading",
                    branch_read="release", holds_what_ran=True),
                FixAttempted(
                    incident_id=DONT_CARE_INCIDENT_ID, outcome=FixOutcome.NOT_WARRANTED,
                    detail="dont care", explanation="the reading that stands",
                    branch_read="main", holds_what_ran=False)
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _carries_what_code_fix_read("main", holds_what_ran=False)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("outcome", "pull_request", "needs_code_outside"), [
    (FixOutcome.NOT_OPENED, None, True),
    (FixOutcome.NOT_WARRANTED, None, False),
    (FixOutcome.PROPOSED,
     OpenedPullRequest(number=7, url="https://github.invalid/ohadraz/io-shop/pull/7",
                       branch="argus/fix-abc"),
     False)
], ids=["not-opened", "not-warranted", "proposed"])
def test_the_evidence_carries_whether_the_fix_that_stands_needs_code_outside(
        outcome: FixOutcome, pull_request: OpenedPullRequest | None, *,
        needs_code_outside: bool) -> None:
    # A fix needing code outside the repository was written and not kept, and
    # the document has its change to the repository written again. Nothing
    # else is: a reading with nothing to change had nothing to keep, and a
    # proposed fix was kept.
    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                FixAttempted(
                    incident_id=DONT_CARE_INCIDENT_ID, outcome=outcome, pull_request=pull_request,
                    detail="dont care", explanation="dont care what it said")
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _carries_a_fix_needing_code_outside(expected=needs_code_outside)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("unproposed", "branch"), [
    (True, "argus/fix-abc"),
    (True, None),
    (False, None)
], ids=["left-on-a-branch", "on-no-branch", "nothing-written"])
def test_the_evidence_carries_a_fix_code_fix_wrote_and_could_not_propose(
        *, unproposed: bool, branch: str | None) -> None:
    # GitHub answered 500 to the pull request, and the fix stayed on the branch
    # it had been written to with nothing saying so: no item opened its pull
    # request. A failure before anything was written left nothing to open.
    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                FixAttempted(
                    incident_id=DONT_CARE_INCIDENT_ID, outcome=FixOutcome.NOT_POSSIBLE,
                    detail="dont care", explanation="dont care what it said",
                    unproposed=unproposed, branch_written=branch)
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _carries_a_fix_unproposed_on(unproposed=unproposed, branch=branch)
        )


@pytest.mark.unit
def test_the_evidence_carries_the_files_as_they_ran_off_the_reading_that_stands() -> None:
    # The files the standing reading names, as they ran: an earlier attempt's
    # would settle a reading the document no longer shows.
    the_file = FileAsItRan(path="deploy/scrape.yaml", revision="53f02e9", as_read=False,
                           content="selector:\n  port: metrics\n")

    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                FixAttempted(
                    incident_id=DONT_CARE_INCIDENT_ID, outcome=FixOutcome.NOT_WARRANTED,
                    detail="dont care", explanation="an earlier reading",
                    as_it_ran=[the_file.model_copy(update={"path": "deploy/other.yaml"})]),
                FixAttempted(
                    incident_id=DONT_CARE_INCIDENT_ID, outcome=FixOutcome.NOT_WARRANTED,
                    detail="dont care", explanation="the reading that stands",
                    as_it_ran=[the_file])
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _carries_as_they_ran([the_file])
        )


@pytest.mark.unit
def test_the_evidence_carries_the_uses_outside_the_patch_off_the_reading_that_stands() -> None:
    # The uses that stand beside the reading the document shows: an earlier
    # attempt's patch changed something else.
    the_use = CodeUse(name="total_this_month_cents", path="src/io_shop/spend_reconciliation.py",
                      line=109, function="reconcile_monthly_totals",
                      does="compares it with _bought_this_month(account)")

    Scenario() \
        .given(
            an_incident := an_ended_incident(followed_by=[
                FixAttempted(
                    incident_id=DONT_CARE_INCIDENT_ID, outcome=FixOutcome.NOT_WARRANTED,
                    detail="dont care", explanation="an earlier reading",
                    uses_outside=[the_use.model_copy(update={"line": 115})]),
                FixAttempted(
                    incident_id=DONT_CARE_INCIDENT_ID, outcome=FixOutcome.NOT_WARRANTED,
                    detail="dont care", explanation="the reading that stands",
                    uses_outside=[the_use])
            ])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _carries_the_uses_outside([the_use])
        )


@pytest.mark.unit
def test_the_evidence_carries_what_people_told_the_incident_as_it_was_weighed() -> None:
    # Off the record rather than off the timeline: the timeline says a lead was
    # weighed, and the record is where its words and its standing are kept
    # together. Which messages were leads at all is the record's to say.
    some_weighing = Weighing(standing=Standing.SUPPORTED, reason="the flag history agrees")

    Scenario() \
        .given(
            a_lead := _a_message_understood_as(Meaning.INFORMATION,
                                               "the kuki flag was flipped at noon",
                                               ts="1760000100.000200"),
            an_incident := an_ended_incident(
                leads=[a_lead.model_copy(update={"weighing": some_weighing})])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _carries_the_leads([a_lead.model_copy(update={"weighing": some_weighing})])
        )


@pytest.mark.unit
def test_the_evidence_carries_the_rule_that_paged() -> None:
    # The postmortem reads the incident's metrics again, over the whole of it,
    # and has to read them for the rule the walk read them for - or the series
    # that paged is missing from the one window the document is measured from.
    some_rule = "kuki-rule"

    Scenario() \
        .given(
            an_incident := an_ended_incident(alert=an_alert(rule=some_rule))
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _carries_the_rule(some_rule)
        )


@pytest.mark.unit
def test_the_evidence_names_what_was_alerted_and_on_which_service() -> None:
    some_alert_name = "SomeAlertName"
    some_service = "some-service"

    Scenario() \
        .given(
            an_incident := an_ended_incident(
                alert=an_alert(service=some_service, alert_name=some_alert_name))
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).alert_title
        ) \
        .then(
            the_answer_was(f"{some_alert_name} on {some_service}")
        )


@pytest.mark.unit
def test_the_evidence_carries_what_the_alert_said_it_found() -> None:
    # A check that reconciles stored figures says what it found - how many, by
    # how much, since when. Without it the postmortem credits those figures to
    # the investigation, or to nobody.
    some_finding = "240 of 240 shopper totals do not reconcile"

    Scenario() \
        .given(
            an_incident := an_ended_incident(alert=an_alert(summary=some_finding))
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _carries_the_alert_finding(some_finding)
        )


@pytest.mark.unit
def test_an_alert_that_said_nothing_carries_no_finding() -> None:
    Scenario() \
        .given(
            an_incident := an_ended_incident()
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _carries_the_alert_finding(None)
        )


@pytest.mark.unit
def test_the_evidence_carries_when_the_alert_said_the_incident_began() -> None:
    # A check that reconciles stored figures dates the fault itself, by the
    # oldest record it found wrong, and finds it on its own schedule - so the
    # time from that onset to the alert is the schedule, not detection.
    some_onset = parse_iso("2026-10-15T19:56:00Z")

    Scenario() \
        .given(
            an_incident := an_ended_incident(alert=an_alert(stated_onset=some_onset))
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _carries_the_stated_onset(some_onset)
        )


@pytest.mark.unit
def test_an_alert_that_dated_nothing_carries_no_stated_onset() -> None:
    Scenario() \
        .given(
            an_incident := an_ended_incident()
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _carries_the_stated_onset(None)
        )


@pytest.mark.unit
def test_a_request_s_kind_and_channel_reach_the_timeline() -> None:
    # The write-up pairs a read with the request it answered, and says what the
    # pair ruled out in the record's words - which it can only do knowing what
    # each line is, without matching on its words.
    Scenario() \
        .given(
            some_request := RetrievalRequested(incident_id=DONT_CARE_INCIDENT_ID,
                                               channel=RetrievalChannel.CHANGES,
                                               window_start=SOME_WINDOW_START,
                                               window_end=SOME_WINDOW_END),
            an_incident := an_ended_incident(followed_by=[some_request])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _the_timeline_closes_on_a_line(kind=some_request.kind,
                                           channel=some_request.channel,
                                           rules_out=RULES_OUT_NOTHING)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("channel", "supports_one"), [
    (RetrievalChannel.CHANGES, True),
    (RetrievalChannel.LOGS, False)
], ids=["one-that-may", "one-that-never-does"])
def test_whether_a_line_may_support_a_rule_out_reaches_the_timeline(
        channel: RetrievalChannel, *, supports_one: bool) -> None:
    # The write-up drops a rule-out resting only on lines that rule nothing
    # out - which it can only do knowing which they are, from the event each tells.
    Scenario() \
        .given(
            some_request := RetrievalRequested(incident_id=DONT_CARE_INCIDENT_ID, channel=channel,
                                               window_start=SOME_WINDOW_START,
                                               window_end=SOME_WINDOW_END),
            an_incident := an_ended_incident(followed_by=[some_request])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _the_timeline_closes_on_a_line_that_may_rule_out(expected=supports_one)
        )


@pytest.mark.unit
def test_what_a_read_rules_out_reaches_the_timeline() -> None:
    Scenario() \
        .given(
            some_read := ChangesRetrieved(incident_id=DONT_CARE_INCIDENT_ID,
                                          window_start=SOME_WINDOW_START,
                                          window_end=SOME_WINDOW_END,
                                          changes=[]),
            an_incident := an_ended_incident(followed_by=[some_read])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _the_timeline_closes_on_a_line(kind=some_read.kind, channel=None,
                                           rules_out=NO_CHANGE_OF_ANY_KIND)
        )


@pytest.mark.unit
def test_what_a_refuted_action_s_undo_did_reaches_the_timeline() -> None:
    # The write-up credits the put-back alone where an item is timed by the
    # verdict's line - which it can only do holding the undo's words apart.
    some_flag = "monthly-spend-feature"
    some_put_back = "was put back ON"

    Scenario() \
        .given(
            some_verdict := VerdictReached(incident_id=DONT_CARE_INCIDENT_ID,
                                           hypothesis_id=new_id(),
                                           outcome=Verdict.REFUTED,
                                           action_type=REVERT_FEATURE_FLAG,
                                           subject=some_flag, undone=Undone.RESTORED,
                                           undone_detail=some_put_back,
                                           candidate_number=None,
                                           performed=True),
            an_incident := an_ended_incident(followed_by=[some_verdict])
        ) \
        .when(
            lambda: gather_evidence(DONT_CARE_INCIDENT_ID, an_incident)
        ) \
        .then(
            _the_timeline_closes_on_a_put_back(f"{some_flag} {some_put_back}")
        )


@pytest.mark.unit
@pytest.mark.parametrize("a_stopped_put_back", EVERY_ATTEMPT_A_STOPPED_PUT_BACK_LEAVES)
def test_an_action_the_incident_ended_before_it_was_put_back_is_said_to_stand_not_put_back(
        a_stopped_put_back: Callable[[], _Attempt]) -> None:
    # Refuted, and a person resolved the incident before the put-back ran.
    # Nothing that ends in a postmortem is unwound, so the change is out there,
    # and so is the suspension of sync the put-back would have lifted: said as
    # put back, a reader would take the subject for theirs again.
    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(a_stopped_put_back())
        ) \
        .when(
            lambda: [(action.standing, action.put_back, action.paused_sync_of)
                     for action in gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).actions]
        ) \
        .then(
            the_answer_was([(NOT_PUT_BACK, False, A_ROLLBACK_THAT_SUSPENDED_SYNC.service)])
        )


@pytest.mark.unit
@pytest.mark.parametrize("a_stopped_put_back", EVERY_ATTEMPT_A_STOPPED_PUT_BACK_LEAVES)
def test_an_action_the_cleanup_put_back_after_the_walk_never_did_is_said_to_be_put_back(
        a_stopped_put_back: Callable[[], _Attempt]) -> None:
    # The walk's own put-back never ran, and the cleanup after the incident put
    # it back and said so on the row: whether the change is back is told by
    # what put it back, not by how far the walk got.
    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(
                _put_back_by_the_cleanup(a_stopped_put_back()))
        ) \
        .when(
            lambda: [(action.standing, action.put_back, action.paused_sync_of)
                     for action in gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).actions]
        ) \
        .then(
            the_answer_was([("put back when it did not help", True, None)])
        )


@pytest.mark.unit
@pytest.mark.parametrize(("undone", "paused"), [
    pytest.param(None, A_ROLLBACK_THAT_SUSPENDED_SYNC.service, id="never-put-back"),
    pytest.param(Undone.LEFT_STANDING, A_ROLLBACK_THAT_SUSPENDED_SYNC.service,
                 id="left-standing"),
    pytest.param(Undone.NOT_ESTABLISHED, A_ROLLBACK_THAT_SUSPENDED_SYNC.service,
                 id="not-established"),
    pytest.param(Undone.RESTORED, None, id="restored"),
    pytest.param(Undone.LEFT_AS_FOUND, None, id="left-as-found"),
    pytest.param(Undone.NO_UNDO_WAS_OWED, None, id="no-undo-was-owed")
])
def test_a_refuted_action_s_sync_is_said_stopped_unless_its_put_back_resumed_it(
        undone: Undone | None, paused: str | None) -> None:
    # A refutation alone does not say the sync came back on. It does only with
    # a put-back that resumed it - restored, or left as found with the
    # suspension lifted - and stays off where none ran, where somebody's change
    # was left standing over it, or where what it holds could not be read.
    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(
                _an_action_taken(
                    ROLL_BACK_DEPLOYMENT, Verdict.REFUTED, A_ROLLBACK_THAT_SUSPENDED_SYNC,
                    undone=undone
                )
            )
        ) \
        .when(
            lambda: [action.paused_sync_of
                     for action in gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).actions]
        ) \
        .then(
            the_answer_was([paused])
        )


@pytest.mark.unit
@pytest.mark.parametrize(("reconciliation_put_back", "paused"), [
    pytest.param(True, None, id="its-reconciliation-came-back"),
    pytest.param(False, A_ROLLBACK_THAT_SUSPENDED_SYNC.service,
                 id="its-reconciliation-did-not"),
    pytest.param(None, A_ROLLBACK_THAT_SUSPENDED_SYNC.service, id="nobody-can-say")
])
def test_a_put_back_not_established_names_a_stopped_sync_only_where_it_did_not_come_back(
        *, reconciliation_put_back: bool | None, paused: str | None) -> None:
    # Not established covers either half of a put-back failing. Where the
    # change's own half failed and the sync was resumed, nothing of Argus's
    # stops the sync - and where nobody can say, it is said stopped, the
    # reading that sends somebody to look.
    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(
                _an_action_taken(
                    ROLL_BACK_DEPLOYMENT, Verdict.ESCALATED, A_ROLLBACK_THAT_SUSPENDED_SYNC,
                    undone=Undone.NOT_ESTABLISHED, reconciliation_put_back=reconciliation_put_back
                )
            )
        ) \
        .when(
            lambda: [action.paused_sync_of
                     for action in gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).actions]
        ) \
        .then(
            the_answer_was([paused])
        )


@pytest.mark.unit
@pytest.mark.parametrize(("progress", "left_behind_known"), [
    pytest.param(ActionProgress.CLAIMED, False, id="claimed-and-never-answered"),
    pytest.param(ActionProgress.UNKNOWN, False, id="nobody-could-say"),
    pytest.param(ActionProgress.NOT_PERFORMED, False, id="refused-and-what-it-left-not-known")
])
def test_a_change_nobody_can_account_for_may_have_left_the_sync_off_that_its_plan_would_stop(
        progress: ActionProgress, *, left_behind_known: bool) -> None:
    # The suspension goes out before the change it is for, so a worker that
    # died after claiming may have left sync off with nothing on the row to say
    # so. Not said as left off, which nobody knows; not passed over, or nobody
    # is sent to look while nothing merged reaches the service.
    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(_an_action_planned(
                ROLL_BACK_DEPLOYMENT, A_ROLLBACK_THAT_SUSPENDED_SYNC,
                progress=progress, left_behind_known=left_behind_known))
        ) \
        .when(
            lambda: [(action.paused_sync_of, action.may_have_paused_sync_of)
                     for action in gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).actions]
        ) \
        .then(
            the_answer_was([(None, A_ROLLBACK_THAT_SUSPENDED_SYNC.service)])
        )


@pytest.mark.unit
@pytest.mark.parametrize(("action_type", "planned"), [
    pytest.param(SCALE_OUT, ReplicaUndo(service="io-shop", was_replicas=3,
                                        replicas_asked_for=6, was_reconciling_itself=True,
                                        deployed_as=None),
                 id="scale-out"),
    pytest.param(PIN_AUTOSCALER, AutoscalerUndo(service="io-shop", was_min_replicas=2,
                                                min_replicas_asked_for=9,
                                                was_reconciling_itself=True,
                                                deployed_as=None),
                 id="autoscaler-pin"),
    pytest.param(PIN_TO_ACCELERATOR, AcceleratorPinUndo(service="io-shop",
                                                        was_pinned_to=None, pinned_to="h100",
                                                        was_reconciling_itself=True,
                                                        deployed_as=None),
                 id="accelerator-pin")
])
def test_every_kind_that_stops_the_sync_may_have_left_it_off(
        action_type: ActionType,
        planned: ReplicaUndo | AutoscalerUndo | AcceleratorPinUndo) -> None:
    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(_an_action_planned(action_type, planned))
        ) \
        .when(
            lambda: [(action.paused_sync_of, action.may_have_paused_sync_of)
                     for action in gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).actions]
        ) \
        .then(
            the_answer_was([(None, planned.service)])
        )


@pytest.mark.unit
@pytest.mark.parametrize(("left_behind", "named"), [
    pytest.param(True, ("prod-shop", None), id="left-off"),
    pytest.param(False, (None, "prod-shop"), id="nobody-can-say")
])
def test_a_sync_to_turn_back_on_is_named_as_the_platform_calls_it(
        named: tuple[str | None, str | None], *, left_behind: bool) -> None:
    # Whoever turns it back on looks for it there, and the platform has nothing
    # under the service's own name.
    a_rollback = A_ROLLBACK_THAT_SUSPENDED_SYNC.model_copy(update={"deployed_as": "prod-shop"})

    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(_an_action_planned(
                ROLL_BACK_DEPLOYMENT, a_rollback,
                left_behind=a_rollback if left_behind else None,
                progress=ActionProgress.UNKNOWN, left_behind_known=left_behind))
        ) \
        .when(
            lambda: [(action.paused_sync_of, action.may_have_paused_sync_of)
                     for action in gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).actions]
        ) \
        .then(
            the_answer_was([named])
        )


@pytest.mark.unit
@pytest.mark.parametrize(("progress", "left_behind_known"), [
    pytest.param(ActionProgress.UNKNOWN, False, id="the-suspension-found-standing"),
    pytest.param(ActionProgress.NOT_PERFORMED, False, id="a-refusal-that-said-what-it-left")
])
def test_a_sync_somebody_said_was_left_off_is_never_one_that_only_may_be(
        progress: ActionProgress, *, left_behind_known: bool) -> None:
    # What the row keeps as left behind is somebody's word that it is out
    # there. Said as a maybe beside it, a reader is told two things of one sync.
    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(_an_action_planned(
                ROLL_BACK_DEPLOYMENT, A_ROLLBACK_THAT_SUSPENDED_SYNC,
                left_behind=A_ROLLBACK_THAT_SUSPENDED_SYNC,
                progress=progress, left_behind_known=left_behind_known))
        ) \
        .when(
            lambda: [(action.paused_sync_of, action.may_have_paused_sync_of)
                     for action in gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).actions]
        ) \
        .then(
            the_answer_was([(A_ROLLBACK_THAT_SUSPENDED_SYNC.service, None)])
        )


@pytest.mark.unit
@pytest.mark.parametrize("a_change_that_left_sync_alone", [
    pytest.param(lambda: _an_action_planned(ROLL_BACK_DEPLOYMENT, A_ROLLBACK_THAT_SUSPENDED_SYNC,
                                            progress=ActionProgress.NOT_PERFORMED,
                                            left_behind_known=True),
                 id="known-to-have-left-nothing"),
    pytest.param(lambda: _an_action_planned(ROLL_BACK_DEPLOYMENT, A_ROLLBACK_THAT_FOUND_SYNC_OFF),
                 id="sync-off-before-argus-came"),
    pytest.param(lambda: _an_action_planned(REVERT_FEATURE_FLAG,
                                            FlagUndo(flag=SOME_FLAG, was_enabled=True)),
                 id="a-flag-which-has-no-sync"),
    pytest.param(lambda: _an_action_planned(ROLL_BACK_DEPLOYMENT, None),
                 id="claimed-with-no-plan-so-nothing-was-sent")
])
def test_a_change_that_cannot_have_stopped_the_sync_sends_nobody_to_look(
        a_change_that_left_sync_alone: Callable[[], _Attempt]) -> None:
    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(a_change_that_left_sync_alone())
        ) \
        .when(
            lambda: [(action.paused_sync_of, action.may_have_paused_sync_of)
                     for action in gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).actions]
        ) \
        .then(
            the_answer_was([(None, None)])
        )


@pytest.mark.unit
@pytest.mark.parametrize(("undone", "reconciliation_put_back", "left_off", "may_be_off"), [
    pytest.param(Undone.NO_UNDO_WAS_OWED, True, None, None, id="not-there-when-asked-after"),
    pytest.param(Undone.RESTORED, True, None, None, id="restored"),
    pytest.param(Undone.LEFT_AS_FOUND, True, None, None, id="left-as-found"),
    pytest.param(Undone.NOT_ESTABLISHED, True, None, None,
                 id="not-established-with-the-sync-back"),
    pytest.param(Undone.NOT_ESTABLISHED, False, A_ROLLBACK_THAT_SUSPENDED_SYNC.service, None,
                 id="not-established-with-the-sync-still-off"),
    pytest.param(Undone.LEFT_STANDING, False, A_ROLLBACK_THAT_SUSPENDED_SYNC.service, None,
                 id="left-standing"),
    pytest.param(Undone.NOT_ESTABLISHED, None, None, A_ROLLBACK_THAT_SUSPENDED_SYNC.service,
                 id="nobody-could-say")
])
def test_a_sync_that_may_be_off_is_said_until_an_undo_answers_for_it(
        undone: Undone, left_off: str | None, may_be_off: str | None,
        *, reconciliation_put_back: bool | None) -> None:
    # The put-back's word settles it either way: the sync came back and there is
    # nothing to look for, or the suspension the plan made still stands and it is
    # off. Only where nothing could be asked is it still nobody's to say.
    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(_an_action_planned(
                ROLL_BACK_DEPLOYMENT, A_ROLLBACK_THAT_SUSPENDED_SYNC,
                undone=undone, reconciliation_put_back=reconciliation_put_back))
        ) \
        .when(
            lambda: [(action.paused_sync_of, action.may_have_paused_sync_of)
                     for action in gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).actions]
        ) \
        .then(
            the_answer_was([(left_off, may_be_off)])
        )


@pytest.mark.unit
def test_an_action_whose_run_was_lost_while_it_was_owed_back_may_still_be_in_place() -> None:
    # The run was lost between the refutation and the verdict: the put-back
    # may have run before it stopped, or may not. Said as made, and as maybe
    # still out there - never as not known whether it was made, which it was.
    Scenario() \
        .given(
            an_incident := _an_incident_that_attempted(_an_action_owed_back(completed_as=None))
        ) \
        .when(
            lambda: [(action.standing, action.progress)
                     for action in gather_evidence(DONT_CARE_INCIDENT_ID, an_incident).actions]
        ) \
        .then(
            the_answer_was([("may still be in place", ActionProgress.PUTTING_BACK)])
        )


class _Attempt(NamedTuple):
    """One attempt at a mitigation as an incident's record holds it: the
    candidate it was for, the action, and what the account said of it."""

    candidate: Hypothesis
    action: TakenAction
    said: tuple[IncidentEvent, ...] = ()


def _an_incident_that_attempted(*attempts: _Attempt,
                                followed_by: Sequence[IncidentEvent] = ()) -> IncidentSnapshot:
    """An incident that ended having made each of `attempts`, in that order,
    whose account says what each left on it and then `followed_by`."""
    return an_ended_incident(
        candidates=[attempt.candidate for attempt in attempts],
        actions=[attempt.action for attempt in attempts],
        followed_by=[*(line for attempt in attempts for line in attempt.said), *followed_by]
    )


def _a_disproof_on(signals_judged: tuple[str, ...]) -> AlarmDisproven:
    """The alarm found false on these signals."""
    return AlarmDisproven(
        incident_id=DONT_CARE_INCIDENT_ID,
        condition="dont care",
        signals_judged=signals_judged,
        earliest_minute=to_iso(STARTED_AT),
        latest_minute=to_iso(STARTED_AT),
        minutes_judged=1
    )


def _a_candidate(summary: str = "dont care",
                 failure_mode: FailureMode = FailureMode.FEATURE_FLAG_TOGGLE,
                 confidence: float = 0.8,
                 rank: int = 1,
                 number: int = 1) -> Hypothesis:
    """One candidate as the investigation formed it, naming no subject and
    never tested."""
    return Hypothesis(incident_id=DONT_CARE_INCIDENT_ID,
                      summary=summary,
                      failure_mode=failure_mode,
                      confidence=confidence,
                      supporting_evidence=[],
                      rank=rank,
                      number=number)


def _an_action_for(candidate: Hypothesis,
                   action_type: ActionType,
                   subject: str,
                   outcome: Verdict | None,
                   undo_descriptor: UndoDescriptor | None,
                   taken_at: datetime = DONT_CARE_TAKEN_AT,
                   progress: ActionProgress = ActionProgress.PERFORMED,
                   *, left_behind_known: bool = True,
                   undone: Undone | None = None,
                   reconciliation_put_back: bool | None = None,
                   performed_at: datetime | None = None,
                   put_back_because: str | None = None,
                   planned: UndoDescriptor | None = None) -> TakenAction:
    """The action taken for `candidate`, as its record is read - performed,
    unless a caller says how far it got, and with a way back where its kind
    leaves one, which is how its claim records it. With no plan, unless a
    caller says what its claim set out to do."""
    return TakenAction(id=new_id(),
                       incident_id=candidate.incident_id,
                       hypothesis_id=candidate.id,
                       type=action_type,
                       subject=subject,
                       has_a_way_back=leaves_something_to_put_back(action_type),
                       undo_descriptor=undo_descriptor,
                       outcome=outcome,
                       taken_at=taken_at,
                       progress=progress,
                       left_behind_known=left_behind_known,
                       undone=undone,
                       reconciliation_put_back=reconciliation_put_back,
                       performed_at=performed_at,
                       put_back_because=put_back_because,
                       planned=(Planned(descriptor=planned, since=taken_at)
                                if planned is not None else None))


def _the_refusal_s_line_says(sentence: str) -> Assertion[IncidentEvidence]:
    """The one line the evidence points at as a refusal says `sentence`."""
    def assertion(evidence: IncidentEvidence) -> bool:
        said = [evidence.timeline[refused.line].text for refused in evidence.refusals
                if 0 <= refused.line < len(evidence.timeline)]

        if len(said) != 1 or sentence not in said[0]:
            raise AssertionError(
                f"Expected the one refusal's line to say [{sentence}], and the lines "
                f"pointed at say {said}."
            )

        return True

    return assertion


def _an_action_taken(action_type: ActionType,
                     outcome: Verdict,
                     undo_descriptor: UndoDescriptor | None,
                     summary: str = "dont care",
                     *, performed: bool = True,
                     left_behind_known: bool = True,
                     number: int = 1,
                     undone: Undone | None = None,
                     subject: str = SOME_FLAG,
                     reconciliation_put_back: bool | None = None) -> _Attempt:
    """One finished action, on a candidate of its own - performed, unless a
    case says the attempt ended before its write, and known to have left what
    its descriptor says, unless a case says nobody can tell. A case giving one
    incident several gives each its own `subject`, since a change left in place
    keeps its subject from a second claim."""
    candidate = _a_candidate(summary, number=number)

    return _Attempt(candidate, _an_action_for(
        candidate, action_type, subject, outcome, undo_descriptor,
        progress=ActionProgress.PERFORMED if performed else ActionProgress.NOT_PERFORMED,
        left_behind_known=left_behind_known,
        undone=undone,
        reconciliation_put_back=reconciliation_put_back))


def _an_action_planned(action_type: ActionType,
                       planned: UndoDescriptor | None,
                       *, left_behind: UndoDescriptor | None = None,
                       progress: ActionProgress = ActionProgress.UNKNOWN,
                       left_behind_known: bool = False,
                       outcome: Verdict | None = None,
                       undone: Undone | None = None,
                       reconciliation_put_back: bool | None = None) -> _Attempt:
    """One action whose claim set out to make `planned`, on a candidate of its
    own, with no verdict - one nobody can say was made and that keeps nothing
    as left behind, unless a case says otherwise."""
    candidate = _a_candidate()

    return _Attempt(candidate, _an_action_for(
        candidate, action_type, SOME_FLAG, outcome, left_behind,
        progress=progress,
        left_behind_known=left_behind_known,
        undone=undone,
        reconciliation_put_back=reconciliation_put_back,
        planned=planned))


def _an_action_the_cleanup_settled(undone: Undone, outcome: Verdict | None) -> _Attempt:
    """One rollback made and never put back by the walk, on a candidate of its
    own - judged as `outcome`, or never judged where `None` - which the cleanup
    after its run then settled as `undone`."""
    candidate = _a_candidate(failure_mode=FailureMode.BAD_DEPLOYMENT)

    return _Attempt(candidate, _an_action_for(
        candidate, ROLL_BACK_DEPLOYMENT, A_ROLLBACK_THAT_SUSPENDED_SYNC.service,
        outcome=outcome,
        undo_descriptor=A_ROLLBACK_THAT_SUSPENDED_SYNC,
        # Only completing an action says what it left.
        left_behind_known=outcome is not None,
        undone=undone,
        reconciliation_put_back=True))


def _a_pin_taken(application: str, card: str, *, announced: bool) -> _Attempt:
    """One confirmed pin of `application` to `card`, on a candidate of its own -
    with the account's line announcing it, where `announced`."""
    candidate = _a_candidate()
    the_pin = _an_action_for(candidate, PIN_TO_ACCELERATOR, application, Verdict.CONFIRMED,
                             AcceleratorPinUndo(service=application,
                                                was_pinned_to=None,
                                                pinned_to=card,
                                                was_reconciling_itself=True,
                                                deployed_as=None))
    its_line = ActionTaken(incident_id=DONT_CARE_INCIDENT_ID,
                           hypothesis_id=candidate.id,
                           action_type=PIN_TO_ACCELERATOR,
                           subject=application,
                           accelerator=card,
                           at=DONT_CARE_TAKEN_AT,
                           candidate_number=None)

    return _Attempt(candidate, the_pin, said=(its_line,) if announced else ())


def _an_action_left_at(progress: ActionProgress,
                       summary: str = "dont care",
                       subject: str = SOME_FLAG) -> _Attempt:
    """One revert of `subject` whose record got as far as `progress` and holds
    no verdict - what a worker that died mid-attempt leaves, on a candidate of
    its own."""
    candidate = _a_candidate(summary)

    return _Attempt(candidate, _an_action_for(
        candidate, REVERT_FEATURE_FLAG, subject, outcome=None, undo_descriptor=None,
        progress=progress, left_behind_known=False))


def _an_action_claimed_then_taken(taken_at: datetime,
                                  claimed_at: datetime | None = None) -> _Attempt:
    """One action claimed - at `claimed_at`, or four minutes before, where a
    case does not say - before the account says its change was made at
    `taken_at`: the two moments a walk writes for every action."""
    candidate = _a_candidate()
    the_action = _an_action_for(
        candidate, REVERT_FEATURE_FLAG, SOME_FLAG, Verdict.CONFIRMED,
        FlagUndo(flag=SOME_FLAG, was_enabled=True),
        taken_at=claimed_at if claimed_at is not None else taken_at - timedelta(minutes=4))

    return _Attempt(candidate, the_action, said=(
        ActionTaken(incident_id=DONT_CARE_INCIDENT_ID,
                    hypothesis_id=candidate.id,
                    action_type=REVERT_FEATURE_FLAG,
                    subject=SOME_FLAG,
                    at=taken_at,
                    candidate_number=None),))


def _an_action_claimed_then_not_performed(verdict_at: datetime) -> _Attempt:
    """One action claimed, whose platform refused it before its write, said by
    its verdict at `verdict_at` and by nothing else."""
    candidate = _a_candidate(failure_mode=FailureMode.BAD_DEPLOYMENT)
    the_action = _an_action_for(
        candidate, ROLL_BACK_DEPLOYMENT, "dont-care", Verdict.PLATFORM_UNREACHABLE,
        undo_descriptor=None,
        taken_at=verdict_at - timedelta(milliseconds=860),
        progress=ActionProgress.NOT_PERFORMED)

    return _Attempt(candidate, the_action, said=(
        VerdictReached(incident_id=DONT_CARE_INCIDENT_ID,
                       hypothesis_id=candidate.id,
                       outcome=Verdict.PLATFORM_UNREACHABLE,
                       action_type=ROLL_BACK_DEPLOYMENT,
                       subject="dont-care",
                       performed=False,
                       judged=False,
                       at=verdict_at,
                       candidate_number=None),))


def _a_candidate_acted_on(subject: str, outcome: Verdict, taken_at: str) -> _Attempt:
    """A candidate and its action, the account's lines about it left to the
    case."""
    candidate = _a_candidate()

    return _Attempt(candidate, _an_action_for(
        candidate, REVERT_FEATURE_FLAG, subject, outcome,
        FlagUndo(flag=subject, was_enabled=True),
        taken_at=parse_iso(taken_at)))


def _announced(attempt: _Attempt, at: str) -> ActionTaken:
    """The account's line saying at `at` that `attempt`'s change was made."""
    return ActionTaken(incident_id=DONT_CARE_INCIDENT_ID,
                       hypothesis_id=attempt.candidate.id,
                       action_type=REVERT_FEATURE_FLAG,
                       subject=attempt.action.subject,
                       at=parse_iso(at),
                       candidate_number=None)


def _each_action_is_said_by_the_line_it_points_at() -> Assertion[IncidentEvidence]:
    """The line at each action's place in the timeline is the one its moment
    and its words were read from."""
    def assertion(evidence: IncidentEvidence) -> bool:
        expected = [(action.taken_at, action.action) for action in evidence.actions]
        pointed_at = [(evidence.timeline[action.line].at, evidence.timeline[action.line].text)
                      if action.line is not None and 0 <= action.line < len(evidence.timeline)
                      else None
                      for action in evidence.actions]

        if not expected or any(line is None or line[0] != at or not line[1].startswith(words)
                               for (at, words), line in zip(expected, pointed_at, strict=True)):
            raise AssertionError(
                f"Expected each action to point at its own line, said as {expected}, "
                f"and they point at {pointed_at}.")

        return True

    return assertion


def _points_at_refusals_dated(
        expected: list[tuple[datetime, Refusal]]) -> Assertion[IncidentEvidence]:
    """The lines the evidence points at as refusals are dated as `expected`,
    each carrying the refusal it says."""
    def assertion(evidence: IncidentEvidence) -> bool:
        pointed_at = [(evidence.timeline[refused.line].at, refused.refusal)
                      if 0 <= refused.line < len(evidence.timeline) else None
                      for refused in evidence.refusals]

        if pointed_at != expected:
            raise AssertionError(
                f"Expected the refusals to point at lines dated {expected}, "
                f"and they point at {pointed_at}.")

        return True

    return assertion


def _its_one_action_is_dated_from(expected: datetime) -> Assertion[IncidentEvidence]:
    def assertion(evidence: IncidentEvidence) -> bool:
        dated_from = [action.acted_from for action in evidence.actions]

        if dated_from != [expected]:
            raise AssertionError(
                f"Expected one action dated from [{expected}], got {dated_from}.")

        return True

    return assertion


def _dates_its_one_action_at(expected: datetime) -> Assertion[IncidentEvidence]:
    def assertion(evidence: IncidentEvidence) -> bool:
        dated = [action.taken_at for action in evidence.actions]

        if dated != [expected]:
            raise AssertionError(
                f"Expected one action dated [{expected}], got {dated}.")

        return True

    return assertion


def _carries_no_recovery() -> Assertion[IncidentEvidence]:
    def assertion(evidence: IncidentEvidence) -> bool:
        if evidence.recorded_recovery_at is not None:
            raise AssertionError(
                f"Expected no recovery recorded, got [{evidence.recorded_recovery_at}].")

        return True

    return assertion


def _carries_the_recovery(expected: datetime) -> Assertion[IncidentEvidence]:
    def assertion(evidence: IncidentEvidence) -> bool:
        if evidence.recorded_recovery_at != expected:
            raise AssertionError(
                f"Expected the recovery recorded at [{expected}], got "
                f"[{evidence.recorded_recovery_at}].")

        return True

    return assertion


def _carries_the_report(at: datetime, by: str) -> Assertion[IncidentEvidence]:
    """The resolution reported at `at` by `by`, pointing at the timeline's line
    of that report."""
    def assertion(evidence: IncidentEvidence) -> bool:
        resolution = evidence.resolution
        if resolution is None or (resolution.at, resolution.by) != (at, by):
            raise AssertionError(
                f"Expected the resolution reported at [{at}] by [{by}], got [{resolution}].")

        line = evidence.timeline[resolution.line] if resolution.line is not None else None
        if line is None or line.at != at or not line.outside_the_walk:
            raise AssertionError(
                f"Expected the resolution to point at its report's line, dated [{at}], "
                f"got [{line}].")

        return True

    return assertion


def _carries_no_report() -> Assertion[IncidentEvidence]:
    def assertion(evidence: IncidentEvidence) -> bool:
        if evidence.resolution is not None:
            raise AssertionError(
                f"Expected no resolution reported, got [{evidence.resolution}].")

        return True

    return assertion


def _was_escalated(*, expected: bool) -> Assertion[IncidentEvidence]:
    def assertion(evidence: IncidentEvidence) -> bool:
        if evidence.escalated != expected:
            raise AssertionError(
                f"Expected the evidence to say Argus {'' if expected else 'never '}handed the "
                f"incident to a person, and it says it "
                f"{'did' if evidence.escalated else 'did not'}.")

        return True

    return assertion


def _was_disproven(*, expected: bool) -> Assertion[IncidentEvidence]:
    def assertion(evidence: IncidentEvidence) -> bool:
        if evidence.disproven != expected:
            raise AssertionError(
                f"Expected the evidence to say Argus {'' if expected else 'never '}closed the "
                f"incident as disproven, and it says it "
                f"{'did' if evidence.disproven else 'did not'}.")

        return True

    return assertion


def _recommends(expected: str) -> Assertion[IncidentEvidence]:
    def assertion(evidence: IncidentEvidence) -> bool:
        if evidence.recommended_action != expected:
            raise AssertionError(
                f"Expected the evidence to recommend [{expected}], got "
                f"[{evidence.recommended_action}].")

        return True

    return assertion


def _names_whose_service_failed(expected: ServiceDependency) -> Assertion[IncidentEvidence]:
    def assertion(evidence: IncidentEvidence) -> bool:
        if evidence.whose_service_failed != expected:
            raise AssertionError(
                f"Expected the evidence to name [{expected}] as the service that failed, "
                f"got [{evidence.whose_service_failed}].")

        return True

    return assertion


def _was_watched_and_never_recovered(*, expected: bool) -> Assertion[IncidentEvidence]:
    def assertion(evidence: IncidentEvidence) -> bool:
        if evidence.watched_and_never_recovered != expected:
            raise AssertionError(
                f"Expected the evidence to say the incident was "
                f"{'' if expected else 'not '}watched and never seen to recover, and "
                f"it says it was{'' if evidence.watched_and_never_recovered else ' not'}.")

        return True

    return assertion


def _carries_the_rule(expected: str) -> Assertion[IncidentEvidence]:
    def assertion(evidence: IncidentEvidence) -> bool:
        if evidence.rule != expected:
            raise AssertionError(
                f"Expected the rule that paged, [{expected}], got [{evidence.rule}].")

        return True

    return assertion


def _carries_the_alert_finding(expected: str | None) -> Assertion[IncidentEvidence]:
    def assertion(evidence: IncidentEvidence) -> bool:
        if evidence.alert_finding != expected:
            raise AssertionError(
                f"Expected the alert's finding [{expected}], got [{evidence.alert_finding}].")

        return True

    return assertion


def _carries_the_stated_onset(expected: datetime | None) -> Assertion[IncidentEvidence]:
    def assertion(evidence: IncidentEvidence) -> bool:
        if evidence.onset_stated_by_the_alert != expected:
            raise AssertionError(
                f"Expected the onset the alert stated, [{expected}], got "
                f"[{evidence.onset_stated_by_the_alert}].")

        return True

    return assertion


def _carries_the_onset(expected: datetime) -> Assertion[IncidentEvidence]:
    def assertion(evidence: IncidentEvidence) -> bool:
        if evidence.onset_at != expected:
            raise AssertionError(
                f"Expected the onset [{expected}], got [{evidence.onset_at}].")

        return True

    return assertion


def _carries_the_anchor(expected: datetime) -> Assertion[IncidentEvidence]:
    def assertion(evidence: IncidentEvidence) -> bool:
        if evidence.anchored_at != expected:
            raise AssertionError(
                f"Expected the minute the investigation looked from [{expected}], got "
                f"[{evidence.anchored_at}].")

        return True

    return assertion


def _carries_no_anchor() -> Assertion[IncidentEvidence]:
    def assertion(evidence: IncidentEvidence) -> bool:
        if evidence.anchored_at is not None:
            raise AssertionError(
                f"Expected no minute looked from where an onset was published, got "
                f"[{evidence.anchored_at}].")

        return True

    return assertion


def _carries_no_onset() -> Assertion[IncidentEvidence]:
    def assertion(evidence: IncidentEvidence) -> bool:
        if evidence.onset_at is not None:
            raise AssertionError(
                f"Expected no onset where none was published, got "
                f"[{evidence.onset_at}] - the alert's own time would date the "
                f"loss from after the damage began.")

        return True

    return assertion


def _carries_the_proposal_at(expected: str) -> Assertion[IncidentEvidence]:
    def assertion(evidence: IncidentEvidence) -> bool:
        proposed = evidence.pull_request.url if evidence.pull_request else None

        if proposed != expected:
            raise AssertionError(
                f"Expected the fix proposed at [{expected}], got [{proposed}].")

        return True

    return assertion


def _carries_no_proposal() -> Assertion[IncidentEvidence]:
    def assertion(evidence: IncidentEvidence) -> bool:
        if evidence.pull_request is not None:
            raise AssertionError(
                f"Expected no fix proposed, got [{evidence.pull_request}].")

        return True

    return assertion


def _carries_what_code_fix_said(expected: str | None) -> Assertion[IncidentEvidence]:
    def assertion(evidence: IncidentEvidence) -> bool:
        reading = evidence.code_reading

        if reading is None or reading.explanation != expected:
            raise AssertionError(
                f"Expected what Code-Fix said of the code to be [{expected}], got "
                f"[{reading}].")

        return True

    return assertion


def _carries_nothing_of_a_reading_of_the_code() -> Assertion[IncidentEvidence]:
    """No reading, and so no fix of one that needs code outside."""
    def assertion(evidence: IncidentEvidence) -> bool:
        if evidence.code_reading is not None or evidence.fix_needs_code_outside:
            raise AssertionError(
                f"Expected no reading of the code and no fix needing code outside, got "
                f"[{evidence.code_reading}] and [{evidence.fix_needs_code_outside}].")

        return True

    return assertion


def _carries_as_they_ran(expected: list[FileAsItRan]) -> Assertion[IncidentEvidence]:
    def assertion(evidence: IncidentEvidence) -> bool:
        reading = evidence.code_reading

        if reading is None or reading.as_it_ran != expected:
            raise AssertionError(
                f"Expected the files Code-Fix's reading names, as they ran, to be "
                f"{expected}, got [{reading}].")

        return True

    return assertion


def _carries_the_uses_outside(expected: list[CodeUse]) -> Assertion[IncidentEvidence]:
    def assertion(evidence: IncidentEvidence) -> bool:
        reading = evidence.code_reading

        if reading is None or reading.uses_outside != expected:
            raise AssertionError(
                f"Expected how the code outside Code-Fix's patch uses what it changes "
                f"to be {expected}, got [{reading}].")

        return True

    return assertion


def _carries_what_code_fix_read(branch: str | None,
                                *, holds_what_ran: bool | None) -> Assertion[IncidentEvidence]:
    def assertion(evidence: IncidentEvidence) -> bool:
        reading = evidence.code_reading

        if reading is None or (reading.branch_read,
                               reading.holds_what_ran) != (branch, holds_what_ran):
            raise AssertionError(
                f"Expected Code-Fix to have read [{branch}], holding what ran "
                f"[{holds_what_ran}], got [{reading}].")

        return True

    return assertion


def _carries_a_fix_unproposed_on(*, unproposed: bool,
                                 branch: str | None) -> Assertion[IncidentEvidence]:
    def assertion(evidence: IncidentEvidence) -> bool:
        reading = evidence.code_reading

        if reading is None or (reading.unproposed,
                               reading.branch_written) != (unproposed, branch):
            raise AssertionError(
                f"Expected the evidence to carry a fix unproposed [{unproposed}] on "
                f"[{branch}], got [{reading}].")

        return True

    return assertion


def _carries_a_fix_needing_code_outside(*, expected: bool) -> Assertion[IncidentEvidence]:
    def assertion(evidence: IncidentEvidence) -> bool:
        if evidence.fix_needs_code_outside is not expected:
            raise AssertionError(
                f"Expected the evidence to carry a fix needing code outside the "
                f"repository [{expected}], got [{evidence.fix_needs_code_outside}].")

        return True

    return assertion


def _carries_the_leads(expected: list[ThreadMessage]) -> Assertion[IncidentEvidence]:
    def assertion(evidence: IncidentEvidence) -> bool:
        if evidence.leads != expected:
            raise AssertionError(
                f"Expected the evidence to carry the leads "
                f"{[(lead.text, lead.weighing) for lead in expected]}, and it carried "
                f"{[(lead.text, lead.weighing) for lead in evidence.leads]}."
            )

        return True

    return assertion


def _said_formed(candidate: Hypothesis) -> HypothesisFormed:
    """The account's line saying `candidate` was formed - one hypothesis, seen
    twice: here, and among the incident's candidates."""
    return HypothesisFormed(incident_id=DONT_CARE_INCIDENT_ID,
                            hypothesis_id=candidate.id,
                            summary=candidate.summary,
                            failure_mode=candidate.failure_mode,
                            confidence=candidate.confidence,
                            subject=None,
                            rank=candidate.rank,
                            number=candidate.number)


def _the_lines_name_the_candidates(expected: list[list[int]]) -> Assertion[IncidentEvidence]:
    def assertion(evidence: IncidentEvidence) -> bool:
        named = [entry.candidates for entry in evidence.timeline if entry.candidates]

        if named != expected:
            raise AssertionError(
                f"Expected the lines to name the candidates at {expected}, got {named}.")

        return True

    return assertion


def _the_timeline_closes_on_lines_without_a_place(*saying: str) -> Assertion[IncidentEvidence]:
    """The last lines say each of `saying`, in that order, and none of them
    says where a candidate sits. By their words, so a line that names no
    candidate at all does not pass for one whose candidate has no place."""
    def assertion(evidence: IncidentEvidence) -> bool:
        closing = evidence.timeline[-len(saying):]
        carried = [(line.text, line.candidates, line.for_candidate) for line in closing]

        if len(closing) != len(saying) or any(
                words not in line.text or line.candidates or line.for_candidate is not None
                for words, line in zip(saying, closing, strict=True)):
            raise AssertionError(
                f"Expected the timeline to close on lines saying {list(saying)}, each with no "
                f"candidate's place, got {carried}")

        return True

    return assertion


def _its_one_action_carries_no_candidate() -> Assertion[IncidentEvidence]:
    def assertion(evidence: IncidentEvidence) -> bool:
        carried = [action.candidate for action in evidence.actions]

        if carried != [None]:
            raise AssertionError(
                f"Expected one action, carrying no candidate, got the candidates {carried}")

        return True

    return assertion


def _carries_the_candidates(expected: list[CandidateRecord]) -> Assertion[IncidentEvidence]:
    def assertion(evidence: IncidentEvidence) -> bool:
        if evidence.candidates != expected:
            raise AssertionError(
                f"Expected the evidence to carry the candidates {expected}, and it "
                f"carried {evidence.candidates}."
            )

        return True

    return assertion


def _carries_the_log_entries(expected: list[DatedEntry]) -> Assertion[IncidentEvidence]:
    def assertion(evidence: IncidentEvidence) -> bool:
        if evidence.log_entries != expected:
            raise AssertionError(
                f"Expected the log entries {expected}, got {evidence.log_entries}."
            )

        return True

    return assertion


def _the_logs_were_read_until(expected: datetime | None) -> Assertion[IncidentEvidence]:
    def assertion(evidence: IncidentEvidence) -> bool:
        if evidence.log_reading_ended != expected:
            raise AssertionError(
                f"Expected the logs to have been read until {expected}, and the evidence "
                f"says {evidence.log_reading_ended}.")

        return True

    return assertion


def _the_logs_were_narrowed_to(expected: list[str]) -> Assertion[IncidentEvidence]:
    def assertion(evidence: IncidentEvidence) -> bool:
        if evidence.logs_narrowed_to != expected:
            raise AssertionError(
                f"Expected the logs to have been narrowed to {expected}, and the evidence "
                f"says {evidence.logs_narrowed_to}.")

        return True

    return assertion


def _the_changes_were_read_until(expected: datetime | None) -> Assertion[IncidentEvidence]:
    def assertion(evidence: IncidentEvidence) -> bool:
        if evidence.change_reading_ended != expected:
            raise AssertionError(
                f"Expected the changes to have been read until {expected}, and the evidence "
                f"says {evidence.change_reading_ended}.")

        return True

    return assertion


def _carries_the_changes(expected: list[ChangeEvent]) -> Assertion[IncidentEvidence]:
    def assertion(evidence: IncidentEvidence) -> bool:
        if evidence.changes != expected:
            raise AssertionError(
                f"Expected the evidence to carry the changes {expected}, and it "
                f"carried {evidence.changes}."
            )

        return True

    return assertion


def _carries_as_the_walk_s_alone(expected: list[ChangeEvent]) -> Assertion[IncidentEvidence]:
    def assertion(evidence: IncidentEvidence) -> bool:
        if evidence.changes_the_walk_alone_read != expected:
            raise AssertionError(
                f"Expected the evidence to carry {expected} as read by the walk alone, and "
                f"it carried {evidence.changes_the_walk_alone_read}."
            )

        return True

    return assertion


def _carries_the_deployment_changes(
        expected: list[DeploymentChangesRecord]) -> Assertion[IncidentEvidence]:
    def assertion(evidence: IncidentEvidence) -> bool:
        if evidence.deployment_changes != expected:
            raise AssertionError(
                f"Expected the evidence to carry what each deployment read changed, "
                f"{expected}, and it carried {evidence.deployment_changes}."
            )

        return True

    return assertion


def _carries_each_deployment_read_as(
        expected: list[tuple[str, DeploymentComparison, str | None]]
        ) -> Assertion[IncidentEvidence]:
    def assertion(evidence: IncidentEvidence) -> bool:
        carried = [(record.revision, record.comparison, record.service)
                   for record in evidence.deployment_changes]

        if carried != expected:
            raise AssertionError(
                f"Expected the evidence to carry each deployment read as {expected} - "
                f"whether it was compared, and of which service - and it carried {carried}."
            )

        return True

    return assertion


def _carries_one_action_whose_verdict_was(expected: Verdict) -> Assertion[IncidentEvidence]:
    def assertion(evidence: IncidentEvidence) -> bool:
        verdicts = [action.verdict for action in evidence.actions]

        if verdicts != [expected]:
            raise AssertionError(
                f"Expected one action, whose verdict was [{expected}], got {verdicts}.")

        return True

    return assertion


def _a_message_understood_as(meaning: Meaning, words: str, ts: str) -> ThreadMessage:
    """Something a person wrote in the incident's thread, understood as
    `meaning` - the message named by `ts`."""
    return ThreadMessage(incident_id=DONT_CARE_INCIDENT_ID,
                         message=a_chat_message(THE_CHAT_PLATFORM, "C-some-channel", ts),
                         person_id="U-some-person",
                         text=words,
                         written_at=parse_iso("2026-08-20T11:05:00Z"),
                         meaning=meaning)


def _a_diff_of(revision: str, *, against: str, changed: FileRead,
               lists_every_file: bool) -> DeploymentChanges:
    """What the deploy of `revision` changed against the one deployed before it,
    `against`: one file, as the read tier reads it."""
    return DeploymentChanges(
        opening=[f"Deployment of revision {revision} to io-shop, compared against {against} - "
                 f"the revision deployed before it."],
        sides=[Side(files=[changed])],
        lists_every_file=lists_every_file)


def _the_record_of(revision: str, changes: DeploymentChanges) -> DeploymentChangesRecord:
    """What the evidence holds of a read of what `revision` changed: its lines,
    its claim, and its files."""
    return DeploymentChangesRecord(revision=revision, said=changes.said,
                                   lists_every_file=changes.lists_every_file,
                                   files=changes.files)


def _a_read_of(revision: str, changes: DeploymentChanges) -> DeploymentChangesRead:
    """What the Investigator publishes on reading what `revision` changed: the
    lines the model read, and the sides they were said from."""
    return DeploymentChangesRead(incident_id=DONT_CARE_INCIDENT_ID, revision=revision,
                                 said=changes.said, sides=changes.sides,
                                 lists_every_file=changes.lists_every_file,
                                 comparison=DeploymentComparison.COMPARED,
                                 service=NOT_RECORDED,
                                 deployed_at=None)


def _an_incident_a_person_ended(after: list[IncidentStatus]) -> IncidentSnapshot:
    """An incident the walk moved through `after`, in order, and a person then
    reported resolved - with no move of the walk's own after their report."""
    the_walks_moves = [
        StatusChanged(incident_id=DONT_CARE_INCIDENT_ID, to_status=status,
                      at=STARTED_AT + timedelta(minutes=minutes),
                      reported=None)
        for minutes, status in enumerate(after, start=1)
    ]

    return an_ended_incident(account=[
        AlertAcknowledged(incident_id=DONT_CARE_INCIDENT_ID, alert=an_alert(),
                          at=STARTED_AT + UNTIL_ITS_LINE_IS_SAID),
        *the_walks_moves,
        StatusChanged(incident_id=DONT_CARE_INCIDENT_ID,
                      to_status=IncidentStatus.RESOLVED,
                      reported=Report(by="some person", channel=ReportChannel.CHAT_PLATFORM,
                                      platform=THE_CHAT_PLATFORM),
                      at=ENDED_AT + UNTIL_ITS_LINE_IS_SAID)
    ])


def _the_timeline_holds(who: str, text: str) -> Assertion[IncidentEvidence]:
    def assertion(evidence: IncidentEvidence) -> bool:
        said = [(entry.who, entry.text) for entry in evidence.timeline]

        if (who, text) not in said:
            raise AssertionError(f"Expected [{who}] saying [{text}] on the timeline, got {said}.")

        return True

    return assertion


def _no_line_of_the_timeline_says(words: str) -> Assertion[IncidentEvidence]:
    def assertion(evidence: IncidentEvidence) -> bool:
        saying = [entry.text for entry in evidence.timeline if words in entry.text]

        if saying:
            raise AssertionError(f"Expected no line of the timeline saying [{words}], "
                                 f"got {saying}.")

        return True

    return assertion


def _told_in_its_thread(thread: RecordedReference,
                        platform: str) -> Assertion[FirstTold | None]:
    """Told on that platform, at the moment the thread's own record says it was
    written down."""
    def assertion(told: FirstTold | None) -> bool:
        expected = FirstTold(platform=platform, at=thread.recorded_at)

        if told != expected:
            raise AssertionError(f"Expected the incident first told as {expected}, got {told}.")

        return True

    return assertion


def _says_people_wrote(*, expected: bool) -> Assertion[IncidentEvidence]:
    def assertion(evidence: IncidentEvidence) -> bool:
        if evidence.people_wrote != expected:
            raise AssertionError(
                f"Expected people_wrote to be [{expected}], got [{evidence.people_wrote}].")

        return True

    return assertion


def _spans_the_incident(incident: IncidentSnapshot) -> Assertion[IncidentEvidence]:
    return all_of(
        _starts_at(incident.created_at),
        _ends_at(incident.ended_at)
    )


def _starts_at(expected: object) -> Assertion[IncidentEvidence]:
    def assertion(evidence: IncidentEvidence) -> bool:
        if evidence.started_at != expected:
            raise AssertionError(
                f"Expected the evidence to start at [{expected}], got [{evidence.started_at}].")

        return True

    return assertion


def _ends_at(expected: object) -> Assertion[IncidentEvidence]:
    def assertion(evidence: IncidentEvidence) -> bool:
        if evidence.ended_at != expected:
            raise AssertionError(
                f"Expected the evidence to end at [{expected}], got [{evidence.ended_at}].")

        return True

    return assertion


def _mentions_among(reading: Callable[[IncidentEvidence], list[str]],
                    expected: str) -> Assertion[IncidentEvidence]:
    """One value of the bundle, whichever list it belongs in.

    The lists differ in what they hold and not in how they are checked, so the
    test names what to read and the text and nothing else.
    """
    def assertion(evidence: IncidentEvidence) -> bool:
        lines = reading(evidence)

        if not any(expected in line for line in lines):
            raise AssertionError(f"Expected [{expected}] among {lines}.")

        return True

    return assertion


def _mentions_none_among(reading: Callable[[IncidentEvidence], list[str]],
                         unwanted: str) -> Assertion[IncidentEvidence]:
    def assertion(evidence: IncidentEvidence) -> bool:
        lines = reading(evidence)

        if any(unwanted in line for line in lines):
            raise AssertionError(f"Expected [{unwanted}] in none of {lines}.")

        return True

    return assertion


def _only_the_lines_calling_an_agent_in_are_carried_as_such(at: datetime
                                                            ) -> Assertion[IncidentEvidence]:
    """Every line saying an agent was called in carried as one, the line
    dated `at` among them, and no other line."""
    def assertion(evidence: IncidentEvidence) -> bool:
        wrong = [entry.text for entry in evidence.timeline
                 if entry.an_agent_called_in != entry.text.startswith("Called in the ")]
        dated = [entry.at for entry in evidence.timeline if entry.an_agent_called_in]

        if wrong or at not in dated:
            raise AssertionError(
                f"Expected every line calling an agent in, the one at [{at}] among them, "
                f"carried as such and no other line; wrongly carried {wrong}, and those "
                f"carried are dated {dated}.")

        return True

    return assertion


def _only_the_lines_dated_are_outside_the_walk(expected: list[datetime]
                                               ) -> Assertion[IncidentEvidence]:
    def assertion(evidence: IncidentEvidence) -> bool:
        outside = [entry.at for entry in evidence.timeline if entry.outside_the_walk]

        if outside != expected:
            raise AssertionError(
                f"Expected only the lines dated {expected} carried as outside the walk, "
                f"got {outside}.")

        return True

    return assertion


def _the_looks_carried_are(looked: list[RecoveryChecked],
                           expected: list[RecoveryChecked]) -> Assertion[IncidentEvidence]:
    """Which of the looks the timeline tells, found by when each was taken."""
    def assertion(evidence: IncidentEvidence) -> bool:
        taken_at = {look.at for look in looked}
        carried = [entry.at for entry in evidence.timeline if entry.at in taken_at]

        if carried != [look.at for look in expected]:
            raise AssertionError(
                f"Expected the looks taken at {[look.at for look in expected]} carried, "
                f"got {carried}.")

        return True

    return assertion


def _the_reads_of(channel: RetrievalChannel, *, asked: int, answered: int,
                  asked_of_the_other: int) -> list[IncidentEvent]:
    """An investigation's reads of `channel` as the account records them: the
    request it publishes before each, and the reading it publishes once one is
    answered - each answer bringing nothing back, so only the reading says one
    came. Then the requests it made of the other channel it reads."""
    other = (RetrievalChannel.LOGS if channel is RetrievalChannel.CHANGES
             else RetrievalChannel.CHANGES)
    answer: IncidentEvent = (
        ChangesRetrieved(incident_id=DONT_CARE_INCIDENT_ID, window_start=SOME_WINDOW_START,
                         window_end=SOME_WINDOW_END, changes=[])
        if channel is RetrievalChannel.CHANGES
        else LogsRetrieved(incident_id=DONT_CARE_INCIDENT_ID, window_start=SOME_WINDOW_START,
                           window_end=SOME_WINDOW_END, entries=[]))

    return [*(RetrievalRequested(incident_id=DONT_CARE_INCIDENT_ID, channel=channel,
                                 window_start=SOME_WINDOW_START, window_end=SOME_WINDOW_END)
              for _ in range(asked)),
            *(answer for _ in range(answered)),
            *(RetrievalRequested(incident_id=DONT_CARE_INCIDENT_ID, channel=other,
                                 window_start=SOME_WINDOW_START, window_end=SOME_WINDOW_END)
              for _ in range(asked_of_the_other))]


def _timeline_begins_with(expected: str) -> Assertion[IncidentEvidence]:
    def assertion(evidence: IncidentEvidence) -> bool:
        said = [entry.text for entry in evidence.timeline]

        if not said or expected not in said[0]:
            raise AssertionError(
                f"Expected the timeline to open on [{expected}], got {said}.")

        return True

    return assertion


def _timeline_ends_with(expected: str) -> Assertion[IncidentEvidence]:
    """Where the incident finished, in the account's own words.

    Both ends rather than one: a timeline holding only its first line is in
    order trivially, and the order is the whole claim.
    """
    def assertion(evidence: IncidentEvidence) -> bool:
        said = [entry.text for entry in evidence.timeline]

        if not said or expected not in said[-1]:
            raise AssertionError(
                f"Expected the timeline to close on [{expected}], got {said}.")

        return True

    return assertion


def _the_timeline_closes_on_a_line_that_may_rule_out(*, expected: bool
                                                     ) -> Assertion[IncidentEvidence]:
    def assertion(evidence: IncidentEvidence) -> bool:
        last = evidence.timeline[-1] if evidence.timeline else None
        carried = last.may_rule_out if last is not None else None

        if carried is not expected:
            raise AssertionError(
                f"Expected the timeline to close on a line saying it [{expected}] may support "
                f"a rule-out; got {carried!r}.")

        return True

    return assertion


def _the_timeline_closes_on_a_put_back(expected: str) -> Assertion[IncidentEvidence]:
    def assertion(evidence: IncidentEvidence) -> bool:
        last = evidence.timeline[-1] if evidence.timeline else None
        carried = last.put_back if last is not None else None

        if carried != expected:
            raise AssertionError(
                f"Expected the timeline to close on a line whose undo did [{expected}]; "
                f"got {carried!r}.")

        return True

    return assertion


def _the_timeline_closes_on_a_line(*, kind: str, channel: RetrievalChannel | None,
                                   rules_out: str) -> Assertion[IncidentEvidence]:
    def assertion(evidence: IncidentEvidence) -> bool:
        last = evidence.timeline[-1] if evidence.timeline else None
        carried = (last.kind, last.channel, last.rules_out) if last is not None else None

        if carried != (kind, channel, rules_out):
            raise AssertionError(
                f"Expected the timeline to close on a line of kind [{kind}], channel "
                f"[{channel}], ruling out [{rules_out}]; got {carried}.")

        return True

    return assertion


def _an_action_owed_back(completed_as: Verdict | None) -> _Attempt:
    """One rollback made, refuted and owed back, on a candidate of its own -
    completed as `completed_as` with the put-back never run, or left there by a
    run lost first where `None`."""
    candidate = _a_candidate(failure_mode=FailureMode.BAD_DEPLOYMENT)

    return _Attempt(candidate, _an_action_for(
        candidate, ROLL_BACK_DEPLOYMENT, A_ROLLBACK_THAT_SUSPENDED_SYNC.service,
        outcome=completed_as,
        undo_descriptor=A_ROLLBACK_THAT_SUSPENDED_SYNC,
        progress=ActionProgress.PUTTING_BACK,
        # Only completing an action says what it left.
        left_behind_known=completed_as is not None,
        performed_at=DONT_CARE_MOMENT_IT_WAS_MADE,
        put_back_because=SOME_FINDING))


def _put_back_by_the_cleanup(attempt: _Attempt) -> _Attempt:
    """`attempt` once the cleanup after the incident has put its change back,
    and kept so on the action."""
    return attempt._replace(
        action=attempt.action.model_copy(update={"undone": Undone.RESTORED}))
