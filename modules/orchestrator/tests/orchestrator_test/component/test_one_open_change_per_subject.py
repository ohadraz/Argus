"""One change of Argus's open on a subject at a time, across incidents.

Two incidents blaming one flag would each change it, and the first one's
put-back would undo the second's change - or the second would overwrite the
first's confirmed mitigation, or move the flag inside the first's verification
wait, so that the first's verdict measured the second's change. The database
refuses the second claim, and the walk escalates, naming the incident whose
change it is.

Every part of that is pinned somewhere smaller: the refusal against a real row in
the actions repository's suite, the answer through the attempt ledger in its
own, the escalation over a stand-in claim in the attempt's. What only this case
can say is that they are wired together: that the node, handed the attempts the
graph is assembled with over the real ledger, escalates on a refusal the real
index makes - and that the subject is free again once the first change is put
back.
"""

from __future__ import annotations

from contextlib import AbstractContextManager, nullcontext
from datetime import timedelta
from typing import Final, cast
from unittest.mock import MagicMock, create_autospec

import pytest
from argus_testkit import Assertion, Scenario, all_of, calling
from core import utc_now
from core.models import Alert, IncidentStatus
from incident_events import ActionRefused, ActionTaken, Publisher
from incident_record import AttemptsOnRecord, IsStillWanted, events_into_connection
from incident_record.repository import events, hypotheses, incidents, taken_actions
from investigation_contract import FailureMode, Hypothesis
from mitigation import Arrival, Attempts, Resuming, TakeAction
from mitigation_contract import (
    Action,
    ClaimAnswer,
    Claimed,
    FlagUndo,
    Refusal,
    RevertFeatureFlag,
    Undone,
    why_it_was_refused,
)
from orchestrator.walk.deltas import StateDelta
from orchestrator.walk.mitigating import mitigation_node
from orchestrator.walk.state import (
    ActionInFlight,
    CandidateCursor,
    Escalated,
    IncidentState,
    RoundEvidence,
    WhatWasLearnt,
)
from postgres import connect_from_env

# How long a put-back is waited for, where every one is in force at once.
DONT_CARE_HOW_LONG = timedelta(minutes=3)

# The flag both incidents blame.
THE_CONTESTED_FLAG: Final = "kuki-flag"
THE_WAY_BACK: Final = FlagUndo(flag=THE_CONTESTED_FLAG, was_enabled=True)

# How many characters of an incident's id a line names it by.
SHORT_INCIDENT_ID: Final = 8

DONT_CARE_ALERT: Final = Alert(service="io-shop", alert_name="HighErrorRate")
DONT_CARE_SUMMARY: Final = "dont care"
DONT_CARE_CONFIDENCE: Final = 0.9


@pytest.mark.component
def test_a_change_to_a_flag_another_incident_s_change_holds_escalates_naming_it(
    a_clean_database: None
) -> None:
    ledger = AttemptsOnRecord(connect_from_env, publisher_for=events_into_connection)
    first_incident_id = _an_incident()
    _a_change_made_to_the_flag_in(first_incident_id, ledger)
    the_second_candidate = _a_candidate_blaming_the_flag(_an_incident())
    second = _an_incident_reverting_the_flag(the_second_candidate)
    take = cast(MagicMock, create_autospec(TakeAction, instance=True))

    Scenario() \
        .given(
            second
        ) \
        .when(
            lambda: _mitigating(second, ledger, take)
        ) \
        .then(all_of(
            _it_escalated_because(_held_by_the_incident(first_incident_id)),
            _nothing_was_taken(take),
            _no_action_was_written_for(second.incident_id),
            _the_account_tells_the_refusal_naming(the_second_candidate, first_incident_id)
        ))


@pytest.mark.component
def test_a_subject_whose_change_was_put_back_is_claimed_by_a_third_incident(
    a_clean_database: None
) -> None:
    ledger = AttemptsOnRecord(connect_from_env, publisher_for=events_into_connection)
    first_incident_id = _an_incident()
    the_first_change = _a_change_made_to_the_flag_in(first_incident_id, ledger)
    second = _an_incident_reverting_the_flag(_a_candidate_blaming_the_flag(_an_incident()))
    _mitigating(second, ledger, _nothing_is_taken())
    third = _a_candidate_blaming_the_flag(_an_incident())

    Scenario() \
        .given(
            calling(lambda: _put_back(the_first_change))
        ) \
        .when(
            lambda: ledger.claim(third.incident_id,
                                 hypothesis_id=third.id,
                                 action_type=_the_revert().action_type,
                                 subject=THE_CONTESTED_FLAG,
                                 at=utc_now(),
                                 subject_of=None,
                                 planned=None)
        ) \
        .then(
            _it_was_claimed()
        )


def _held_by_the_incident(open_in: str) -> str:
    """What the escalation says, where another incident holds the other change:
    the refusal's own sentence, then whose the other change is."""
    return (f"{why_it_was_refused(Refusal.SUBJECT_ALREADY_OPEN)} - incident "
            f"{open_in[:SHORT_INCIDENT_ID]}'s")


def _an_incident() -> str:
    with connect_from_env() as conn:
        return incidents.create(conn, DONT_CARE_ALERT, at=utc_now())


def _a_candidate_blaming_the_flag(incident_id: str) -> Hypothesis:
    """A candidate on file, as the claim's row refers to it."""
    candidate = Hypothesis(incident_id=incident_id, summary=DONT_CARE_SUMMARY,
                           failure_mode=FailureMode.FEATURE_FLAG_TOGGLE,
                           confidence=DONT_CARE_CONFIDENCE,
                           supporting_evidence=[], subject=THE_CONTESTED_FLAG)

    with connect_from_env() as conn:
        hypotheses.record(conn, candidate)

    return candidate


def _the_revert() -> RevertFeatureFlag:
    return RevertFeatureFlag(flag=THE_CONTESTED_FLAG, enabled=False,
                             undo_descriptor=THE_WAY_BACK)


def _a_change_made_to_the_flag_in(incident_id: str, ledger: AttemptsOnRecord) -> str:
    """The flag switched off for the incident's candidate, and standing - the
    claim the first incident's attempt writes, and the step it writes once the
    agent says the change was made. Answers the change's own id."""
    candidate = _a_candidate_blaming_the_flag(incident_id)
    answer = ledger.claim(incident_id, hypothesis_id=candidate.id,
                          action_type=_the_revert().action_type,
                          subject=THE_CONTESTED_FLAG, at=utc_now(), subject_of=None,
                                       planned=None)
    assert isinstance(answer, Claimed)
    ledger.mark_performed(incident_id, hypothesis_id=candidate.id,
                          undo_descriptor=THE_WAY_BACK, performed_at=utc_now(),
                          narrating=ActionTaken(
                              incident_id=incident_id, hypothesis_id=candidate.id,
                              action_type=_the_revert().action_type,
                              subject=THE_CONTESTED_FLAG,
                              candidate_number=None))

    return answer.action_id


def _an_incident_reverting_the_flag(candidate: Hypothesis) -> IncidentState:
    """`candidate`'s incident at mitigation, the candidate blaming the flag the
    gate admitted a revert of."""
    return IncidentState(incident_id=candidate.incident_id,
                         alert=DONT_CARE_ALERT,
                         status=IncidentStatus.MITIGATING,
                         cursor=CandidateCursor(hypothesis=candidate),
                         evidence=RoundEvidence(),
                         history=WhatWasLearnt(),
                         action=ActionInFlight(proposed_action=_the_revert()),
                         ending=None)


def _mitigating(state: IncidentState,
                ledger: AttemptsOnRecord,
                take: TakeAction) -> StateDelta:
    """The node, handed attempts over the ledger the graph is assembled with, and
    with stand-ins for everything the claim decides is never reached."""
    still_wanted = cast(MagicMock, create_autospec(IsStillWanted, instance=True))
    still_wanted.return_value = True

    return mitigation_node(state,
                           attempts=Attempts(ledger=ledger,
                                             take=take,
                                             plan=_no_plan,
                                             estate=cast(Resuming,
                                                         create_autospec(Resuming,
                                                                         instance=True)),
                                             acting_for=_acting_for_whichever,
                                             publisher=create_autospec(Publisher, instance=True),
                                             put_back_arrivals=lambda _, /: (
                                                 lambda: Arrival.ARRIVED
                                             ),
                                             put_back_waited_for=DONT_CARE_HOW_LONG),
                           still_wanted=still_wanted)


def _put_back(action_id: str) -> None:
    """What a withdrawal's cleanup writes once it has put the change back."""
    with connect_from_env() as conn:
        taken_actions.record_undone(conn, action_id, Undone.RESTORED, reconciliation_put_back=None)


def _nothing_is_taken() -> MagicMock:
    return cast(MagicMock, create_autospec(TakeAction, instance=True))


def _no_plan(dont_care_action: Action, /, **dont_care_keywords: object) -> None:
    """The write tier answering with no plan, which the claim never looks at."""


def _acting_for_whichever(dont_care_action_id: str) -> AbstractContextManager[None]:
    return nullcontext()


def _it_escalated_because(expected: str) -> Assertion[StateDelta]:
    def assertion(delta: StateDelta) -> bool:
        said = delta.narration.said() if delta.narration is not None else None
        if not isinstance(delta.ending, Escalated) or said != expected:
            raise AssertionError(
                f"Expected the walk to escalate saying [{expected}], and it reported "
                f"[{delta.ending!r}] saying [{said}]."
            )

        return True

    return assertion


def _nothing_was_taken(take: MagicMock) -> Assertion[StateDelta]:
    def assertion(_: StateDelta) -> bool:
        if take.called:
            raise AssertionError(
                f"Expected no action taken on a subject another incident's change "
                f"holds, and the agent was asked to take one: {take.call_args}."
            )

        return True

    return assertion


def _no_action_was_written_for(incident_id: str) -> Assertion[StateDelta]:
    def assertion(_: StateDelta) -> bool:
        with connect_from_env() as conn:
            written = taken_actions.get_by_incident(conn, incident_id)

        if written:
            raise AssertionError(
                f"Expected no action written for the refused incident, got {written}."
            )

        return True

    return assertion


def _the_account_tells_the_refusal_naming(candidate: Hypothesis,
                                          open_in: str) -> Assertion[StateDelta]:
    """One refusal told for an open subject, about `candidate` - by its id and
    the number a reader knows it by - naming `open_in`."""
    def assertion(_: StateDelta) -> bool:
        with connect_from_env() as conn:
            told = events.get_by_incident(conn, candidate.incident_id)

        refusals = [(event.hypothesis_id, event.candidate_number, event.refusal, event.open_in)
                    for event in told if isinstance(event, ActionRefused)]
        wanted = [(candidate.id, candidate.number, Refusal.SUBJECT_ALREADY_OPEN, open_in)]

        if refusals != wanted:
            raise AssertionError(
                f"Expected one refusal saying the subject was open in incident "
                f"[{open_in}], as {wanted}, got {refusals}."
            )

        return True

    return assertion


def _it_was_claimed() -> Assertion[ClaimAnswer]:
    def assertion(answer: ClaimAnswer) -> bool:
        if not isinstance(answer, Claimed):
            raise AssertionError(
                f"Expected a subject whose change was put back to be claimed, got "
                f"[{answer}]."
            )

        return True

    return assertion
