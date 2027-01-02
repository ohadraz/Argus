"""The mitigation step run again after the worker running it died.

An attempt writes down each thing it does as it does it, and the step is
checkpointed only once it has returned - after waiting for anybody asked to
confirm the incident is over. A worker that dies in between leaves a claim to
pick the attempt up from and a step to run again, and the step begins by taking
back what it will say again.

What the discard takes back and what a resumed attempt says are each pinned in
their own suites. What only these cases can say is that they meet: the step the
walk runs, over the real discard and the real ledger, leaves an account that
tells the action, the looks at the service and the verdict once each.
"""

from __future__ import annotations

from contextlib import nullcontext
from datetime import timedelta
from functools import partial
from typing import Any, Final, cast
from unittest.mock import MagicMock, create_autospec

import pytest
from argus_testkit import Assertion, Scenario, all_of, attempting, calling
from core import utc_now
from core.models import Alert, IncidentStatus
from incident_events import (
    ActionTaken,
    AgentInvoked,
    IncidentEvent,
    MitigationResumed,
    RecoveryChecked,
    StatusChanged,
    StepRunAgain,
    VerdictReached,
)
from incident_record import AttemptsOnRecord, events_into, events_into_connection
from incident_record.repository import events, hypotheses, incidents
from investigation_contract import FailureMode, Hypothesis
from mitigation import (
    Arrival,
    Attempts,
    Resuming,
    SettleTheRefutation,
    StillArgusS,
    TakeAction,
    WatchWhatWasPerformed,
    WhetherItWasMade,
)
from mitigation_contract import FlagUndo, Outcome, RevertFeatureFlag, Undone, Verdict
from orchestrator.records import Records
from orchestrator.walk.discarding import discarding_the_interrupted_step
from orchestrator.walk.mitigating import mitigation_node
from orchestrator.walk.narrating import waits_for_nobody, with_status
from orchestrator.walk.state import (
    ActionInFlight,
    CandidateCursor,
    IncidentState,
    RoundEvidence,
    WhatWasLearnt,
)
from orchestrator.walk.stepping import stepped
from postgres import connect_from_env

# How long a put-back is waited for, where every one is in force at once.
DONT_CARE_HOW_LONG = timedelta(minutes=3)

SOME_FLAG: Final = "kuki-flag"
THE_WAY_BACK: Final = FlagUndo(flag=SOME_FLAG, was_enabled=True)
SOME_ALERT: Final = Alert(service="io-shop", alert_name="HighErrorRate")
# How far into the walk the step is, which is the number its rows are found by.
SOME_STEP: Final = 4
# The minute the watch looked at the service from.
SOME_MINUTE: Final = "2026-12-23T18:57:00Z"
# What the watch found that left the change owing its put-back.
SOME_FINDING: Final = "the rule that fired was still firing"
DONT_CARE_SUMMARY: Final = "dont care"
DONT_CARE_DETAIL: Final = "dont care"
DONT_CARE_CONFIDENCE: Final = 0.9
DONT_CARE_ROUND_BUDGET: Final = 3
DONT_CARE_METRICS_WINDOW: Final = timedelta(days=15)
DONT_CARE_STEP_NAME: Final = "mitigation"


@pytest.mark.component
def test_a_settled_attempt_s_step_run_again_keeps_what_the_attempt_did_and_reached(
    a_clean_database: None
) -> None:
    the_incident = _an_incident_reverting_a_flag()
    the_look = _a_look_at_the_service(the_incident)
    take = _an_agent_putting_its_refuted_change_back(the_look)

    Scenario() \
        .given(
            calling(attempting(lambda: _the_mitigation_step(
                take, wait_for_people=_the_worker_dies)(the_incident)))
        ) \
        .when(
            lambda: _the_mitigation_step(take, wait_for_people=waits_for_nobody)(the_incident)
        ) \
        .then(all_of(
            _the_action_was_taken_once(take),
            _the_account_reads(
                [AgentInvoked, ActionTaken, RecoveryChecked, VerdictReached,
                 StepRunAgain, MitigationResumed, StatusChanged],
                the_incident.incident_id
            ),
            _the_looks_told_are([the_look], the_incident.incident_id)
        ))


@pytest.mark.component
def test_a_step_run_again_owing_its_put_back_keeps_the_looks_that_refuted_the_change(
    a_clean_database: None
) -> None:
    # Not watched again, so nothing would say the looks a second time: they are
    # the account's only record of what the service did after the change.
    the_incident = _an_incident_reverting_a_flag()
    the_look = _a_look_at_the_service(the_incident)
    take = _an_agent_dying_with_its_put_back_owed(the_look)
    estate = _an_estate_that_puts_the_change_back()

    Scenario() \
        .given(
            calling(attempting(lambda: _the_mitigation_step(
                take, wait_for_people=waits_for_nobody)(the_incident)))
        ) \
        .when(
            lambda: _the_mitigation_step(take, wait_for_people=waits_for_nobody,
                                         estate=estate)(the_incident)
        ) \
        .then(all_of(
            _the_action_was_taken_once(take),
            _the_account_reads(
                [AgentInvoked, ActionTaken, RecoveryChecked,
                 StepRunAgain, AgentInvoked, VerdictReached, StatusChanged],
                the_incident.incident_id
            ),
            _the_looks_told_are([the_look], the_incident.incident_id)
        ))


def _a_look_at_the_service(the_incident: IncidentState) -> RecoveryChecked:
    """The service still failing after the change, dated by the look's minute."""
    return RecoveryChecked(incident_id=the_incident.incident_id, minute=SOME_MINUTE,
                           recovered=False)


THE_REFUTATION: Final = Outcome(verdict=Verdict.REFUTED, detail=DONT_CARE_DETAIL,
                                undo_descriptor=THE_WAY_BACK, judged=True, performed=True,
                                left_behind_known=True, undone=Undone.RESTORED,
                                undone_detail="was put back ON",
                                reconciliation_put_back=None)


def _an_agent_putting_its_refuted_change_back(look: RecoveryChecked) -> MagicMock:
    """Makes the change, looks, sees it did not help, and puts it back. The look
    is said through the process's publisher, which the agent holds."""
    publish = events_into(connect_from_env)

    def taking(dont_care_admitted: object, /, **keywords: Any) -> Outcome:
        keywords["change_made"](THE_WAY_BACK)
        publish(look)

        return THE_REFUTATION

    take = cast(MagicMock, create_autospec(TakeAction, instance=True))
    take.side_effect = taking

    return take


def _an_estate_that_puts_the_change_back() -> Resuming:
    return Resuming(
        whether_it_was_made=create_autospec(WhetherItWasMade, instance=True),
        still_argus_s=create_autospec(StillArgusS, instance=True),
        watch=create_autospec(WatchWhatWasPerformed, instance=True),
        settle=create_autospec(SettleTheRefutation, instance=True,
                               return_value=THE_REFUTATION),
        metrics_window=DONT_CARE_METRICS_WINDOW
    )


def _an_agent_dying_with_its_put_back_owed(look: RecoveryChecked) -> MagicMock:
    """Makes the change, looks, sees it did not help, says so - and is never
    heard from again."""
    publish = events_into(connect_from_env)

    def taking(dont_care_admitted: object, /, **keywords: Any) -> Outcome:
        keywords["change_made"](THE_WAY_BACK)
        publish(look)
        keywords["put_back_owed"](SOME_FINDING)

        raise RuntimeError("the worker died")

    take = cast(MagicMock, create_autospec(TakeAction, instance=True))
    take.side_effect = taking

    return take


def _an_incident_reverting_a_flag() -> IncidentState:
    """An incident on file at its mitigation step, the candidate blaming the flag
    the gate admitted a revert of."""
    with connect_from_env() as conn:
        incident_id = incidents.create(conn, SOME_ALERT, at=utc_now())
        candidate = Hypothesis(incident_id=incident_id, summary=DONT_CARE_SUMMARY,
                               failure_mode=FailureMode.FEATURE_FLAG_TOGGLE,
                               confidence=DONT_CARE_CONFIDENCE,
                               supporting_evidence=[], subject=SOME_FLAG)
        hypotheses.record(conn, candidate)

    return IncidentState(
        incident_id=incident_id,
        alert=SOME_ALERT,
        status=IncidentStatus.MITIGATING,
        cursor=CandidateCursor(hypothesis=candidate),
        evidence=RoundEvidence(),
        history=WhatWasLearnt(),
        action=ActionInFlight(proposed_action=RevertFeatureFlag(
            flag=SOME_FLAG, enabled=False, undo_descriptor=THE_WAY_BACK)),
        ending=None,
        steps=SOME_STEP
    )


def _the_mitigation_step(take: MagicMock,
                         *,
                         wait_for_people: Any,
                         estate: Resuming | None = None) -> Any:
    """The mitigation node as the graph registers it: numbered, its interrupted
    telling taken back before it runs, and anybody asked waited for after."""
    records = Records(connect_from_env, publisher_for=events_into_connection)
    attempts = Attempts(
        ledger=AttemptsOnRecord(connect_from_env, publisher_for=events_into_connection),
        take=take,
        plan=lambda dont_care_action, /, **dont_care_keywords: None,
        estate=(estate if estate is not None
                else cast(Resuming, create_autospec(Resuming, instance=True))),
        acting_for=lambda dont_care_action_id: nullcontext(),
        publisher=events_into(connect_from_env),
        put_back_arrivals=lambda _, /: (
            lambda: Arrival.ARRIVED
        ),
        put_back_waited_for=DONT_CARE_HOW_LONG
    )

    return stepped(with_status(
        partial(mitigation_node, attempts=attempts,
                still_wanted=lambda dont_care_incident_id, /: True),
        max_rounds=DONT_CARE_ROUND_BUDGET,
        transition_incident=records.transition,
        ended_by_a_person=lambda dont_care_incident_id, /: None,
        discard=discarding_the_interrupted_step(DONT_CARE_STEP_NAME,
                                                records.discard_the_interrupted_step),
        wait_for_people=wait_for_people
    ))


def _the_worker_dies(dont_care_incident_id: str, /) -> bool:
    """The wait a worker never comes back from, its attempt settled."""
    raise RuntimeError("the worker died")


def _the_account_of(incident_id: str) -> list[IncidentEvent]:
    with connect_from_env() as conn:
        return events.get_by_incident(conn, incident_id)


def _the_action_was_taken_once(take: MagicMock) -> Assertion[object]:
    def assertion(dont_care_result: object) -> bool:
        if take.call_count != 1:
            raise AssertionError(
                f"Expected the action taken once, by the attempt that settled, it was "
                f"taken [{take.call_count}] times."
            )

        return True

    return assertion


def _the_account_reads(expected: list[type[IncidentEvent]],
                       incident_id: str) -> Assertion[object]:
    def assertion(dont_care_result: object) -> bool:
        told = [type(event) for event in _the_account_of(incident_id)]

        if told != expected:
            raise AssertionError(f"Expected the account to read {expected}, got {told}.")

        return True

    return assertion


def _the_looks_told_are(expected: list[RecoveryChecked], incident_id: str) -> Assertion[object]:
    """The very looks, rather than looks saying the same."""
    def assertion(dont_care_result: object) -> bool:
        looks = [event for event in _the_account_of(incident_id)
                 if isinstance(event, RecoveryChecked)]

        if looks != expected:
            raise AssertionError(f"Expected the looks told to be {expected}, got {looks}.")

        return True

    return assertion
