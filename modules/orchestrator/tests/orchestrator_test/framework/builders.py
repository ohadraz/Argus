from __future__ import annotations

import random
import string
from collections.abc import Callable, Generator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from unittest.mock import MagicMock, create_autospec

from core import RunLost, new_id
from core.autonomy import Admitted
from core.models import (
    DISCARD_CACHE_ENTRIES,
    PIN_TO_ACCELERATOR,
    RESTART_SERVICE,
    REVERT_FEATURE_FLAG,
    ROLL_BACK_DEPLOYMENT,
    AcceleratorPinUndo,
    Action,
    ActionIdentity,
    ActionProgress,
    ActionType,
    Alert,
    AutoscalerUndo,
    ChangeEvent,
    ChangeFound,
    ChangeKind,
    DeploymentRollbackUndo,
    EstablishedOnset,
    Evidence,
    FailureMode,
    FlagUndo,
    HowTheMinuteIsKnown,
    Hypothesis,
    IncidentStatus,
    Meaning,
    NotMade,
    Outcome,
    Ownership,
    PinAutoscaler,
    PinToAccelerator,
    Planned,
    PodPlacement,
    RecordedPlacement,
    ReplicaUndo,
    RevertFeatureFlag,
    RollBackDeployment,
    ScaleOut,
    ServiceDependency,
    ThreadMessage,
    UndoDescriptor,
    Undone,
    UnreadVerdict,
    Verdict,
    Weighing,
    a_chat_message,
)
from incident_record.ending import EndedByAPerson
from mcp_transport import LostAfterSending
from mitigation import ChangeMade
from orchestrator.walk import ports
from orchestrator.walk.state import (
    ActionInFlight,
    CandidateCursor,
    IncidentState,
    RoundEvidence,
    WhatWasLearnt,
)

# The chat platform's name, as its adapter gives it - what a reader is
# told a report came from, and what its references are filed under.
THE_CHAT_PLATFORM = "Slack"


def an_incident_state(
    alert: Alert, status: IncidentStatus, incident_id: str | None = None
) -> IncidentState:
    if incident_id is None:
        incident_id = a_random_id()

    return IncidentState(incident_id=incident_id, alert=alert, status=status,
                         cursor=CandidateCursor(), evidence=RoundEvidence(),
                         history=WhatWasLearnt(), action=None, ending=None)


def a_random_id() -> str:
    letters = "".join(random.choices(string.ascii_lowercase, k=4))
    digits = "".join(random.choices(string.digits, k=3))

    return f"{letters}-{digits}"


def a_determined_hypothesis(incident_id: str,
                            confidence: float = 0.75,
                            failure_mode: FailureMode = FailureMode.FEATURE_FLAG_TOGGLE
                            ) -> Hypothesis:
    """A hypothesis that named a cause, which is all the walk asks of one.

    The confidence has a default because nothing decides on it any more - it is
    reported and never read - so a test that is not about it should not have to
    pick a number. The mode has one because most of the walk never reads it; a
    test about a part that does names it here rather than copying it in after.
    """
    return Hypothesis(
        incident_id=incident_id,
        summary="kukibuki hypothesis",
        failure_mode=failure_mode,
        confidence=confidence,
        supporting_evidence=[Evidence(claim="some log line", at=None)]
    )


def an_undetermined_hypothesis(incident_id: str) -> Hypothesis:
    """A hypothesis that found no cause - and so carries no confidence.

    Two builders rather than one with nullable arguments, because the model
    refuses to hold a cause without a confidence or the reverse: the two valid
    shapes are genuinely different objects.
    """
    return Hypothesis(
        incident_id=incident_id,
        summary="no cause determined from the evidence retrieved",
        failure_mode=None,
        confidence=None,
        supporting_evidence=[Evidence(claim="some log line", at=None)]
    )


def an_identity(action_type: ActionType, subject: str) -> ActionIdentity:
    """What the walk knows an action by: its kind and what it acts on.

    Here rather than in the file that first needed one, because what counts as
    the same action is the rule several suites are written about - the walk
    passes over a candidate it has already tried, and every one of those tests
    has to name the identity the same way to be testing that rule at all.
    """
    return ActionIdentity(action_type=action_type, subject=subject)


def reverting(flag: str) -> ActionIdentity:
    """Reverting a flag, as the walk identifies it."""
    return an_identity(REVERT_FEATURE_FLAG, flag)


def restarting(service: str) -> ActionIdentity:
    """Restarting a service, as the walk identifies it."""
    return an_identity(RESTART_SERVICE, service)


def rolling_back(application: str) -> ActionIdentity:
    """Rolling a deployment back, as the walk identifies it.

    Here beside the other two because the same rule is asked about it: what the
    walk passes over, and now also which platform an action reaches the estate
    through - and a suite naming the identity its own way would be testing
    neither.
    """
    return an_identity(ROLL_BACK_DEPLOYMENT, application)


def holding_to_a_card(application: str) -> ActionIdentity:
    """Holding a deployment's pods to one card, as the walk identifies it.

    Addressed to the application and never to the card, which is what the
    kernel's own subject says: a pin to one card refuted and a pin to another is
    the same experiment on the same fleet.
    """
    return an_identity(PIN_TO_ACCELERATOR, application)


def discarding(service: str) -> ActionIdentity:
    """Throwing a service's stale cached figures away, as the walk identifies it.

    Addressed to the service and never to the keys, which is what the kernel's
    own subject says: the entries a check finds stale differ between one run and
    the next, so an identity carrying them would make every discard a different
    action and the cap on repeating one unreachable.
    """
    return an_identity(DISCARD_CACHE_ENTRIES, service)


def a_candidate_blaming(incident_id: str, flag: str) -> Hypothesis:
    """An explanation that names the flag it blames.

    Carries a subject where `a_determined_hypothesis` does not, which is the
    whole reason it exists separately: what the walk refuses to try twice is an
    *action*, not a hypothesis object, and for a flag the action is addressed to
    the name the candidate gives - so two candidates blaming the same flag are
    different findings answered by one experiment.
    """
    some_confidence = 0.75

    return Hypothesis(incident_id=incident_id,
                      summary="kukibuki hypothesis",
                      failure_mode=FailureMode.FEATURE_FLAG_TOGGLE,
                      confidence=some_confidence,
                      supporting_evidence=[Evidence(claim="some log line", at=None)],
                      subject=flag)


def a_leak_blamed_on(incident_id: str, prose: str) -> Hypothesis:
    """An explanation that a resource is leaking, in the model's own words.

    The subject is prose on purpose. It is what the real ones look like, and it
    is the reason a restart cannot be addressed to the candidate.
    """
    some_confidence = 0.75

    return Hypothesis(incident_id=incident_id,
                      summary="something is accumulating and never released",
                      failure_mode=FailureMode.RESOURCE_LEAK,
                      confidence=some_confidence,
                      supporting_evidence=[Evidence(claim="some log line", at=None)],
                      subject=prose)


def a_divergence_blamed_on(incident_id: str, prose: str) -> Hypothesis:
    """An explanation that cached copies have stopped agreeing with the records.

    The subject is prose for the reason the leak's is, and the consequence here
    is sharper: an entry in a store is addressed by a key, a key's format
    belongs to whoever wrote the store, and so the action answering this
    candidate can be worked out from nothing the candidate itself says. It is
    the one candidate a caller can fail to find an answer for while every other
    kind still gets one.
    """
    some_confidence = 0.75

    return Hypothesis(incident_id=incident_id,
                      summary="the cache is serving figures the ledger has moved past",
                      failure_mode=FailureMode.STATE_DIVERGENCE,
                      confidence=some_confidence,
                      supporting_evidence=[Evidence(claim="some log line", at=None)],
                      subject=prose)


def a_corruption_blamed_on(incident_id: str, subject: str) -> Hypothesis:
    """An explanation that what the service wrote is wrong, in the model's words.

    What it names is what the walk undoes, checked against the change
    histories: a revision the platform recorded is answered by a rollback, and
    prose by nothing. The mode names the damage rather than the change, so a
    candidate naming no recorded change has blamed nothing the walk may undo.
    """
    some_confidence = 0.75

    return Hypothesis(incident_id=incident_id,
                      summary="monthly totals have stopped keeping up with purchases",
                      failure_mode=FailureMode.SILENT_DATA_CORRUPTION,
                      confidence=some_confidence,
                      supporting_evidence=[Evidence(claim="some log line", at=None)],
                      subject=subject)


def an_accelerator_blamed_on(incident_id: str, prose: str) -> Hypothesis:
    """An explanation that a replica moved onto another card, in the model's
    words.

    The card is nowhere in it on purpose. Which card to hold the fleet to is read
    off the placement the round recorded, so a candidate naming one would let the
    candidate answer for a case that is about the placement.
    """
    some_confidence = 0.75

    return Hypothesis(incident_id=incident_id,
                      summary="one replica answers differently since it moved",
                      failure_mode=FailureMode.ACCELERATOR_HETEROGENEITY,
                      confidence=some_confidence,
                      supporting_evidence=[Evidence(claim="some log line", at=None)],
                      subject=prose)


def a_deployment() -> ChangeEvent:
    """A revision the platform recorded going out.

    Which revision and when are nobody's concern here: what reads it asks only
    whether the platform recorded one.
    """
    return ChangeEvent(
        kind=ChangeKind.DEPLOY,
        occurred_at="2026-09-27T09:14:00Z",
        reference="26f1d7e2c82ce2abff8f9b6424dc226f4f37fed2",
        summary="dont-care-summary"
    )


def a_placement() -> RecordedPlacement:
    """Where a service's pods were running, recorded against an onset.

    Two pods on two cards, one serving long before the onset and one placed at
    it, because that is the shape a placement is read for. Which pods and which
    cards are nobody's concern where this is used: what reads it there asks only
    whether the placement arrived.
    """
    onset = datetime(2026, 10, 7, 21, 41, tzinfo=UTC)

    return RecordedPlacement(
        onset=onset,
        pods=(
            PodPlacement(
                pod="io-shop-5b8c6d-x2kqp",
                node="gpu-v100-0",
                accelerator="Tesla-V100-SXM2-16GB",
                started_at=onset - timedelta(hours=2)
            ),
            PodPlacement(
                pod="io-shop-5b8c6d-r7wzt",
                node="gpu-a100-0",
                accelerator="NVIDIA-A100-SXM4-40GB",
                started_at=onset - timedelta(seconds=30)
            )
        )
    )


def nobody_ended_the_incident() -> EndedByAPerson:
    """A world in which no person has withdrawn the incident or resolved it.

    The one most tests need: a walk has to be allowed to proceed before
    anything about how it proceeds can be asked.
    """
    def ended_by_a_person(dont_care_incident_id: str, /) -> IncidentStatus | None:
        return None

    return ended_by_a_person


def a_person_ended_the_incident(ending: IncidentStatus) -> EndedByAPerson:
    """A world in which a person has ended the incident, as `ending`.

    Answers the same for every id rather than for a particular one: what the
    walk does with the ending is the subject, and a stub that could answer for
    the wrong incident would be testing the id-matching of the double instead.
    """
    def ended_by_a_person(dont_care_incident_id: str, /) -> IncidentStatus | None:
        return ending

    return ended_by_a_person


def a_lead(words: str,
           weighing: Weighing | None = None,
           ts: str = "1760000100.000200") -> ThreadMessage:
    """Something a person told the incident, understood as information - the
    message named by `ts`, where a test needs two of them.

    Its own incident rather than the walk's: the record keys an incident by a
    UUID and the walk's cases name theirs however they like, and nothing the
    walk does with a lead reads which incident it belongs to.
    """
    return ThreadMessage(incident_id=new_id(),
                         message=a_chat_message(THE_CHAT_PLATFORM, "C-some-channel", ts),
                         person_id="U-some-person",
                         text=words,
                         written_at=datetime(2026, 8, 20, 11, 5, tzinfo=UTC),
                         meaning=Meaning.INFORMATION,
                         weighing=weighing)


# The service every incident these builders make was paged about.
THE_SERVICE_THAT_ALERTED = "kuki-service"
DONT_CARE_FLAG = "dont-care-flag"
SOME_MOMENT_THE_CLAIM_WAS_WRITTEN = datetime(2026, 9, 4, 22, 15, tzinfo=UTC)
SOME_APPLICATION = "io-shop"
# What a write refused for a lost run says.
A_NEWER_CLAIM_HOLDS_THE_RUN = "a newer claim holds this run"
# What the transport says of a call it sent and got no answer to.
DONT_CARE_WHAT_THE_TRANSPORT_SAID = "the call was sent and its answer never came back"
# The action row a claim answers with: the one a worker that is gone wrote.
THE_ACTION_AN_EARLIER_ATTEMPT_CLAIMED = "6f1c1d2e-0000-4000-8000-0000000000a0"
# When the write tier read the state a plan was worked out from: before the
# claim, which is the whole of what this moment says.
SOME_MOMENT_THE_PLAN_WAS_READ = SOME_MOMENT_THE_CLAIM_WAS_WRITTEN - timedelta(seconds=2)
# A refusal the write tier raised at the plan, in its own words.
SOME_REFUSAL_AT_THE_PLAN = (
    f"[{SOME_APPLICATION}] is running [12] replicas, which is as large as Argus may make it"
)
# How far back the metrics are kept (`metrics_window_minutes`), for a resumed
# walk asking whether they still reach back to when the incident began. The
# configured default, though only its relation to the onsets below matters.
THE_METRICS_KEPT = timedelta(minutes=360)
# The resumed walk's clock, in the cases about where the incident began.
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


def an_incident_in(status: IncidentStatus) -> IncidentState:
    some_alert = Alert(service=THE_SERVICE_THAT_ALERTED, alert_name="HighErrorRate")

    return an_incident_state(some_alert, status)


def a_mitigating_incident(proposing: Action | None = None,
                          about: Hypothesis | None = None,
                          listing: list[ServiceDependency] | None = None) -> IncidentState:
    """An incident whose action the gate let through.

    So the register is the one the gate admitted it against: where the action
    is aimed somewhere other than the service that alerted, the register lists
    that service as the organisation's own - unless a case hands a register of
    its own in `listing`, which is how it says the policy should refuse.
    """
    state = an_incident_in(IncidentStatus.MITIGATING)

    return state.model_copy(
        update={
            "cursor": CandidateCursor(
                hypothesis=about or a_determined_hypothesis(state.incident_id)
            ),
            "action": (ActionInFlight(proposed_action=proposing) if proposing is not None
                       else None),
            "evidence": RoundEvidence(
                dependencies=(listing if listing is not None
                              else a_register_vouching_for(proposing, state.alert.service))
            )
        }
    )


def a_register_vouching_for(action: Action | None,
                            alerting_service: str) -> list[ServiceDependency]:
    """The register the gate admitted `action` against: empty where it is aimed
    at the service that alerted or at no service, and otherwise listing the
    service it is aimed at as the organisation's own."""
    addressed_to = action.service_addressed if action is not None else None

    if addressed_to is None or addressed_to == alerting_service:
        return []

    return [a_dependency_of_ours(addressed_to)]


def a_dependency_of_ours(name: str) -> ServiceDependency:
    return ServiceDependency(
        name=name,
        purpose="something the alerting service calls while it serves a request",
        host=f"{name}.example",
        owner="some-team",
        ownership=Ownership.INTERNAL
    )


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
                         automated_sync_put_back: bool | None = None) -> None:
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
                      automated_sync_put_back=automated_sync_put_back)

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


def nobody_wants_it_any_more(still_wanted: MagicMock) -> None:
    """A person ended the incident: no next step is wanted."""
    still_wanted.return_value = False


def a_plan_refused_as(verdict: Verdict) -> Outcome:
    """What planning answers for a plan the write tier refused: the outcome the
    same refusal from the write was recorded as - nothing performed, nothing
    judged, nothing left behind."""
    return Outcome(verdict=verdict,
                   detail=f"did not scale [{SOME_APPLICATION}] out - {SOME_REFUSAL_AT_THE_PLAN}",
                   not_performed_because=SOME_REFUSAL_AT_THE_PLAN,
                   judged=False,
                   performed=False,
                   left_behind_known=True)


def an_advance_nobody_checks() -> MagicMock:
    """Somewhere for the claim to be moved on, in a case about something else."""
    return cast(MagicMock, create_autospec(ports.AdvanceAction, instance=True))


def the_claim_cannot_be_written(advance_action: MagicMock) -> None:
    advance_action.side_effect = RuntimeError("the database went away")


def the_claim_is_refused_for_a_lost_run(advance_action: MagicMock) -> None:
    advance_action.side_effect = RunLost(A_NEWER_CLAIM_HOLDS_THE_RUN)


def an_agent_whose_answer_was_lost() -> MagicMock:
    """An agent whose write the tier was asked for and never answered, and that
    the transport could not ask again for an answer."""
    take = cast(MagicMock, create_autospec(ports.TakeAction, instance=True))
    take.side_effect = LostAfterSending(DONT_CARE_WHAT_THE_TRANSPORT_SAID)

    return take


def an_owing_nobody_checks() -> MagicMock:
    """Somewhere for a put-back to be owed, in a case about something else."""
    return cast(MagicMock, create_autospec(ports.OweAPutBack, instance=True))


def the_put_back_cannot_be_owed(owe_a_put_back: MagicMock) -> None:
    owe_a_put_back.side_effect = RuntimeError("the database went away")


def the_put_back_is_refused_for_a_lost_run(owe_a_put_back: MagicMock) -> None:
    owe_a_put_back.side_effect = RunLost(A_NEWER_CLAIM_HOLDS_THE_RUN)


def resuming_nobody_checks() -> ports.Resuming:
    """What a resumed walk reads and carries on with, in a case about something
    else: nothing of a claim landed, a change told as made is still Argus's,
    nothing is on file, and the watch and the put-back answer as they would."""
    whether_made = cast(MagicMock, create_autospec(ports.WhetherItWasMade, instance=True))
    whether_made.return_value = NotMade(left_behind=None)
    still_argus_s = cast(MagicMock, create_autospec(ports.StillArgusS, instance=True))
    still_argus_s.return_value = ChangeFound(still_argus_s=True)
    watch = cast(MagicMock, create_autospec(ports.WatchWhatWasPerformed, instance=True))
    watch.return_value = an_outcome(Verdict.CONFIRMED)
    settle = cast(MagicMock, create_autospec(ports.SettleTheRefutation, instance=True))
    settle.return_value = an_outcome(Verdict.REFUTED)
    announced = cast(MagicMock, create_autospec(ports.ActionAnnounced, instance=True))
    announced.return_value = False
    plan_the_claim = cast(MagicMock, create_autospec(ports.PlanTheClaim, instance=True))

    return ports.Resuming(whether_it_was_made=whether_made, still_argus_s=still_argus_s,
                          watch=watch, settle=settle, announced=announced,
                          plan_the_claim=plan_the_claim, metrics_window=THE_METRICS_KEPT)


def an_outcome(verdict: Verdict,
               undo_descriptor: UndoDescriptor | None = THE_WAY_BACK_THE_ROW_KEPT,
               undone: Undone | None = None) -> Outcome:
    return Outcome(verdict=verdict, detail="dont care", undo_descriptor=undo_descriptor,
                   left_behind_known=True, undone=undone)


def mocked(port: object) -> MagicMock:
    return cast(MagicMock, port)


def the_minute_stated(instant: datetime) -> str:
    """`instant` as the investigation states a minute."""
    return instant.strftime("%Y-%m-%dT%H:%M:%SZ")


def a_resumed_incident(began: datetime = SOME_RECENT_ONSET,
                       proposing: Action | None = None,
                       about: Hypothesis | None = None,
                       listing: list[ServiceDependency] | None = None) -> IncidentState:
    """A mitigating incident the investigation dated from `began` - about
    `about` and with the register `listing` where a case gives them, as
    `a_mitigating_incident` takes them."""
    state = a_mitigating_incident(proposing=proposing or an_action_with_an_undo_descriptor(),
                                  about=about, listing=listing)

    return state.model_copy(update={"history": state.history.model_copy(update={
        "onset": EstablishedOnset(minute=the_minute_stated(began),
                                  how_known=HowTheMinuteIsKnown.MEASURED)
    })})


def the_clock_at(moment: datetime) -> Callable[[], datetime]:
    return lambda: moment


def a_plan_of(action: Action) -> Planned[Any]:
    """A plan of the change `action` makes, read before its claim."""
    match action:
        case RevertFeatureFlag():
            descriptor: UndoDescriptor = FlagUndo(flag=action.flag,
                                                  was_enabled=not action.enabled)
        case RollBackDeployment():
            descriptor = DeploymentRollbackUndo(
                application=action.application, was_on_history_id=7, was_on_revision="b2",
                rolled_back_to_revision="a1", rolled_back_to_history_id=6,
                was_syncing_itself=True)
        case ScaleOut():
            descriptor = ReplicaUndo(application=action.application, was_replicas=3,
                                     replicas_asked_for=6, was_syncing_itself=True)
        case PinAutoscaler():
            descriptor = AutoscalerUndo(application=action.application, was_min_replicas=2,
                                        min_replicas_asked_for=8, was_syncing_itself=True)
        case PinToAccelerator():
            descriptor = AcceleratorPinUndo(application=action.application,
                                            was_pinned_to=None, pinned_to=action.accelerator,
                                            was_syncing_itself=True)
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
        put_back_because: str | None = None) -> ports.ClaimedAction:
    """The claim a worker that is gone wrote, as the node read it.

    `nothing_recorded` is what it left against it - an outcome, or `None` where
    it stopped between taking the action and saying what happened. `progress`
    is how far the row says it got - a claim and nothing more, unless a case
    says otherwise - and `planned` the plan it was written with, none unless a
    case gives one. `undo_descriptor`, `performed_at` and `put_back_because` are
    what the row says of a change it was told was made and, where it got that
    far, owed back.
    """
    return ports.ClaimedAction(
        outcome=nothing_recorded, claimed_at=written_at, progress=progress,
        action_id=THE_ACTION_AN_EARLIER_ATTEMPT_CLAIMED, planned=planned,
        undo_descriptor=undo_descriptor, performed_at=performed_at,
        put_back_because=put_back_because)
