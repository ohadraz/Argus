"""What an attempt is handed and what it meets, for the suites about the
attempt (`test_attempting.py`, `test_resuming.py`, `test_attempt_steps.py`).

A module of its own rather than more of `builders.py`, which builds what the
take and the watch beneath an attempt are handed: the attempt names the same
things differently - a plan of an *action* rather than of a descriptor, and a
walk's question as a stand-in a case turns off rather than a function that
answers - and one module holding both would hold two `a_plan_of`s.
"""

from __future__ import annotations

import itertools
from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from unittest.mock import MagicMock, create_autospec

from core import RunLost, the_second
from core.models import Alert
from investigation_contract import (
    EstablishedOnset,
    Evidence,
    FailureMode,
    HowTheMinuteIsKnown,
    Hypothesis,
)
from mitigation import AttemptFor, ChangeMade, Resuming, ports
from mitigation.autonomy import Admitted
from mitigation_contract import (
    AcceleratorPinUndo,
    Action,
    ActionProgress,
    AutoscalerUndo,
    ChangeFound,
    ClaimedAction,
    DeploymentRef,
    DeploymentRollbackUndo,
    FlagUndo,
    NotMade,
    Outcome,
    OutcomeUnknown,
    PinAutoscaler,
    PinToAccelerator,
    Planned,
    ReplicaUndo,
    RevertFeatureFlag,
    RollBackDeployment,
    ScaleOut,
    UndoDescriptor,
    Undone,
    UnreadVerdict,
    Verdict,
)

# The service every incident these builders make was paged about.
THE_SERVICE_THAT_ALERTED = "kuki-service"
DONT_CARE_FLAG = "dont-care-flag"
SOME_MOMENT_THE_CLAIM_WAS_WRITTEN = datetime(2026, 9, 4, 22, 15, tzinfo=UTC)
SOME_SERVICE = "io-shop"
# What a write refused for a lost run says.
A_NEWER_CLAIM_HOLDS_THE_RUN = "a newer claim holds this run"
# What the transport says of a call it sent and got no answer to.
DONT_CARE_WHAT_THE_TRANSPORT_SAID = "the call was sent and its answer never came back"
# The action row a claim answers with where this attempt wins it.
THE_ACTION_THIS_ATTEMPT_CLAIMED = "6f1c1d2e-0000-4000-8000-0000000000a1"
# The action row a claim answers with: the one a worker that is gone wrote.
THE_ACTION_AN_EARLIER_ATTEMPT_CLAIMED = "6f1c1d2e-0000-4000-8000-0000000000a0"
# When the write tier read the state a plan was worked out from: before the
# claim, which is the whole of what this moment says.
SOME_MOMENT_THE_PLAN_WAS_READ = SOME_MOMENT_THE_CLAIM_WAS_WRITTEN - timedelta(seconds=2)
# A refusal the write tier raised at the plan, in its own words.
SOME_REFUSAL_AT_THE_PLAN = (
    f"[{SOME_SERVICE}] is running [12] replicas, which is as large as Argus may make it"
)
# How far back the metrics are kept (`metrics_window_minutes`), for a resumed
# attempt asking whether they still reach back to when the incident began. The
# configured default, though only its relation to the onsets below matters.
THE_METRICS_KEPT = timedelta(minutes=360)
# The resumed attempt's clock, in the cases about where the incident began.
SOME_NOW = datetime(2026, 9, 5, 3, 0, tzinfo=UTC)
# An incident that began well inside what the metrics keep.
SOME_RECENT_ONSET = SOME_NOW - THE_METRICS_KEPT / 2
# The way back an earlier attempt's row kept for its change: the one the flag
# revert below (`an_action_with_an_undo_descriptor`) makes.
THE_WAY_BACK_THE_ROW_KEPT = FlagUndo(flag=DONT_CARE_FLAG, was_enabled=True)


class Acting:
    """Acts for whichever action it is handed, and notes into `happened` when
    each began and ended - beside whatever else a case notes there."""

    def __init__(self, happened: list[str] | None = None) -> None:
        self.happened = happened if happened is not None else []

    @contextmanager
    def __call__(self, action_id: str) -> Generator[None]:
        self.happened.append(f"acting for {action_id}")

        try:
            yield
        finally:
            self.happened.append(f"no longer acting for {action_id}")


# Counted up rather than drawn, so no two are ever the same and a failure names
# the same ones when it is run again. At a fixed width, so none is the start of
# another.
_IDS_GIVEN_OUT = itertools.count(1)


def a_new_id() -> str:
    return f"some-id-{next(_IDS_GIVEN_OUT):04}"


def a_determined_hypothesis(incident_id: str,
                            confidence: float = 0.75,
                            failure_mode: FailureMode = FailureMode.FEATURE_FLAG_TOGGLE
                            ) -> Hypothesis:
    """A hypothesis that named a cause, which is all an attempt asks of one.

    The confidence has a default because nothing decides on it - it is
    reported and never read - so a test that is not about it should not have to
    pick a number. The mode has one because the attempt never reads it.
    """
    return Hypothesis(
        incident_id=incident_id,
        summary="kukibuki hypothesis",
        failure_mode=failure_mode,
        confidence=confidence,
        supporting_evidence=[Evidence(claim="some log line", at=None)]
    )


def a_candidate_blaming(incident_id: str, flag: str) -> Hypothesis:
    """An explanation that names the flag it blames - what the candidate called
    it, which is not what the action it is answered by acts on."""
    some_confidence = 0.75

    return Hypothesis(incident_id=incident_id,
                      summary="kukibuki hypothesis",
                      failure_mode=FailureMode.FEATURE_FLAG_TOGGLE,
                      confidence=some_confidence,
                      supporting_evidence=[Evidence(claim="some log line", at=None)],
                      subject=flag)


def an_attempt_at(proposing: Action,
                  about: Hypothesis | None = None,
                  alert: Alert | None = None) -> AttemptFor:
    """An attempt at `proposing`, for an incident the investigation dated from
    no minute - about `about` and opened by `alert` where a case gives them."""
    incident_id = a_new_id()

    return AttemptFor(
        incident_id=incident_id,
        alert=alert or Alert(service=THE_SERVICE_THAT_ALERTED, alert_name="HighErrorRate"),
        hypothesis=about or a_determined_hypothesis(incident_id),
        action=proposing,
        incident_began=None
    )


def a_resumed_attempt(began: datetime = SOME_RECENT_ONSET,
                      proposing: Action | None = None,
                      about: Hypothesis | None = None) -> AttemptFor:
    """An attempt for an incident the investigation dated from `began` - at
    `proposing` and about `about` where a case gives them, and otherwise at a
    flag revert that keeps a way back."""
    attempt = an_attempt_at(proposing or an_action_with_an_undo_descriptor(), about=about)

    return AttemptFor(incident_id=attempt.incident_id, alert=attempt.alert,
                      hypothesis=attempt.hypothesis, action=attempt.action,
                      incident_began=a_measured_onset(began))


def a_measured_onset(instant: datetime) -> EstablishedOnset:
    """`instant` as the investigation dates an incident whose metrics showed it
    begin."""
    return EstablishedOnset(minute=the_second(instant),
                            how_known=HowTheMinuteIsKnown.MEASURED)


def an_action_with_an_undo_descriptor() -> RevertFeatureFlag:
    return RevertFeatureFlag(
        flag=DONT_CARE_FLAG,
        enabled=False,
        undo_descriptor=FlagUndo(flag=DONT_CARE_FLAG, was_enabled=True)
    )


def the_action_came_back(take: MagicMock,
                         verdict: Verdict,
                         undo_descriptor: UndoDescriptor | None = None,
                         *, judged: bool = True,
                         because: str | None = None,
                         performed: bool = True,
                         left_behind_known: bool = True,
                         not_performed_because: str | None = None,
                         undone: Undone | None = None,
                         undone_detail: str | None = None,
                         reconciliation_put_back: bool | None = None) -> None:
    """The agent answers with `verdict` - telling of the change as it makes it,
    as the real one does, wherever the action was performed."""
    outcome = Outcome(verdict=verdict,
                      detail="dont care",
                      undo_descriptor=undo_descriptor,
                      judged=judged,
                      because=because,
                      performed=performed,
                      left_behind_known=left_behind_known,
                      not_performed_because=not_performed_because,
                      undone=undone,
                      undone_detail=undone_detail,
                      reconciliation_put_back=reconciliation_put_back)

    def taking(dont_care_admitted: Admitted[Action], /, **keywords: object) -> Outcome:
        change_made = cast(ChangeMade, keywords["change_made"])
        if performed:
            change_made(undo_descriptor)

        return outcome

    take.side_effect = taking


def noting_when_it_is_taken(take: MagicMock, happened: list[str]) -> None:
    """`take` answering as the case set it, and noting into `happened` when it
    was asked - so a case can say what was in force around it."""
    answering = take.side_effect

    def taking(admitted: Admitted[Action], /, **keywords: object) -> Outcome:
        happened.append("taken")

        return cast(Outcome, answering(admitted, **keywords))

    take.side_effect = taking


def no_longer_wanted(still_wanted: MagicMock) -> None:
    """A person ended the incident: no next step is wanted."""
    still_wanted.return_value = False


def a_plan_refused_as(verdict: Verdict) -> Outcome:
    """What planning answers for a plan the write tier refused: the outcome the
    same refusal from the write was recorded as - nothing performed, nothing
    judged, nothing left behind."""
    return Outcome(verdict=verdict,
                   detail=f"did not scale [{SOME_SERVICE}] out - {SOME_REFUSAL_AT_THE_PLAN}",
                   not_performed_because=SOME_REFUSAL_AT_THE_PLAN,
                   judged=False,
                   performed=False,
                   left_behind_known=True,
                   undo_descriptor=None,
                   undone=None,
                   reconciliation_put_back=None)


def the_claim_cannot_be_written(ledger: MagicMock) -> None:
    """Neither move of a claim can be written, nor the line that goes with a
    change made: the database went away."""
    ledger.mark_performed.side_effect = RuntimeError("the database went away")
    ledger.mark_unaccounted.side_effect = RuntimeError("the database went away")


def the_claim_is_refused_for_a_lost_run(ledger: MagicMock) -> None:
    """Neither move of a claim is written: a newer claim holds the run."""
    ledger.mark_performed.side_effect = RunLost(A_NEWER_CLAIM_HOLDS_THE_RUN)
    ledger.mark_unaccounted.side_effect = RunLost(A_NEWER_CLAIM_HOLDS_THE_RUN)


def an_agent_whose_answer_was_lost() -> MagicMock:
    """An agent whose write the tier was asked for and never answered, and that
    the transport could not ask again for an answer."""
    take = cast(MagicMock, create_autospec(ports.TakeAction, instance=True))
    take.side_effect = OutcomeUnknown(DONT_CARE_WHAT_THE_TRANSPORT_SAID)

    return take


def the_put_back_cannot_be_owed(ledger: MagicMock) -> None:
    ledger.owe_a_put_back.side_effect = RuntimeError("the database went away")


def the_put_back_is_refused_for_a_lost_run(ledger: MagicMock) -> None:
    ledger.owe_a_put_back.side_effect = RunLost(A_NEWER_CLAIM_HOLDS_THE_RUN)


def an_estate_nobody_checks() -> Resuming:
    """What a resumed attempt reads and carries on with, in a case about
    something else: nothing of a claim landed, a change told as made is still
    Argus's, and the watch and the put-back answer as they would."""
    whether_made = cast(MagicMock, create_autospec(ports.WhetherItWasMade, instance=True))
    whether_made.return_value = NotMade(left_behind=None)
    still_argus_s = cast(MagicMock, create_autospec(ports.StillArgusS, instance=True))
    still_argus_s.return_value = ChangeFound(still_argus_s=True)
    watch = cast(MagicMock, create_autospec(ports.WatchWhatWasPerformed, instance=True))
    watch.return_value = an_outcome(Verdict.CONFIRMED)
    settle = cast(MagicMock, create_autospec(ports.SettleTheRefutation, instance=True))
    settle.return_value = an_outcome(Verdict.REFUTED)

    return Resuming(whether_it_was_made=whether_made, still_argus_s=still_argus_s,
                    watch=watch, settle=settle, metrics_window=THE_METRICS_KEPT)


def an_outcome(verdict: Verdict,
               undo_descriptor: UndoDescriptor | None = THE_WAY_BACK_THE_ROW_KEPT,
               undone: Undone | None = None) -> Outcome:
    return Outcome(verdict=verdict, detail="dont care", undo_descriptor=undo_descriptor,
                   judged=True, performed=True, left_behind_known=True, undone=undone,
                   reconciliation_put_back=None)


def mocked(port: object) -> MagicMock:
    return cast(MagicMock, port)


def a_plan_for(action: Action) -> Planned[Any]:
    """A plan of the change `action` makes, read before its claim."""
    match action:
        case RevertFeatureFlag():
            descriptor: UndoDescriptor = FlagUndo(flag=action.flag,
                                                  was_enabled=not action.enabled)
        case RollBackDeployment():
            descriptor = DeploymentRollbackUndo(
                service=action.service,
                was_on=DeploymentRef(id="7", revision="b2"),
                rolled_back_to=DeploymentRef(id="6", revision="a1"),
                was_reconciling_itself=True,
                deployed_as=None)
        case ScaleOut():
            descriptor = ReplicaUndo(service=action.service, was_replicas=3,
                                     replicas_asked_for=6, was_reconciling_itself=True,
                                     deployed_as=None)
        case PinAutoscaler():
            descriptor = AutoscalerUndo(service=action.service, was_min_replicas=2,
                                        min_replicas_asked_for=8, was_reconciling_itself=True,
                                        deployed_as=None)
        case PinToAccelerator():
            descriptor = AcceleratorPinUndo(service=action.service,
                                            was_pinned_to=None, pinned_to=action.accelerator,
                                            was_reconciling_itself=True,
                                            deployed_as=None)
        case _:
            raise AssertionError(f"Expected an action that plans, got [{action}].")

    return Planned(descriptor=descriptor, since=SOME_MOMENT_THE_PLAN_WAS_READ)


def an_earlier_attempt_s_claim(
        nothing_recorded: Verdict | UnreadVerdict | None,
        written_at: datetime = SOME_MOMENT_THE_CLAIM_WAS_WRITTEN,
        progress: ActionProgress = ActionProgress.CLAIMED,
        planned: Planned[Any] | None = None,
        undo_descriptor: UndoDescriptor | None = None,
        performed_at: datetime | None = None,
        put_back_because: str | None = None) -> ClaimedAction:
    """The claim a worker that is gone wrote, as the ledger read it back.

    `nothing_recorded` is what it left against it - an outcome, or `None` where
    it stopped between taking the action and saying what happened. `progress`
    is how far the row says it got - a claim and nothing more, unless a case
    says otherwise - and `planned` the plan it was written with, none unless a
    case gives one. `undo_descriptor`, `performed_at` and `put_back_because` are
    what the row says of a change it was told was made and, where it got that
    far, owed back.
    """
    return ClaimedAction(
        outcome=nothing_recorded, claimed_at=written_at, progress=progress,
        action_id=THE_ACTION_AN_EARLIER_ATTEMPT_CLAIMED, planned=planned,
        undo_descriptor=undo_descriptor, performed_at=performed_at,
        put_back_because=put_back_because)
