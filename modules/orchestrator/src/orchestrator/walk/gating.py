"""The one thing standing between a proposed action and the call that performs it."""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from functools import partial
from typing import TypedDict, assert_never

from evidence_contract import AudienceChange, ServiceDependency, the_entries_named
from incident_events import (
    ActionRecommended,
    ActionRefused,
    Publisher,
    publish,
)
from investigation_contract import Hypothesis, MinutesSinceTheOnset
from mitigation import (
    deployed_after_the_blamed,
    propose_action,
    the_audience_change_it_began_with,
)
from mitigation_contract import (
    WHAT_IS_TRUE_OF,
    Action,
    AfterARefusal,
    Circumstances,
    DeployedAgain,
    Refusal,
    SaidBeside,
    ScaleOut,
    the_identity_of,
    why_it_was_refused,
)

from orchestrator.walk.asking import what_scales_it
from orchestrator.walk.candidates import why_nothing_could_confirm
from orchestrator.walk.deltas import Narration, StateDelta
from orchestrator.walk.ports import Admit, HasComeBack, ReadWhatScales, RecordOutcome
from orchestrator.walk.routes import (
    FIXING_ROUTE,
    MITIGATING_ROUTE,
    NEXT_CANDIDATE_ROUTE,
)
from orchestrator.walk.state import (
    IncidentState,
    NoMitigationForTheMode,
    Recommended,
    the_circumstances_of,
)

logger = logging.getLogger(__name__)


def tier_gate_node(
    state: IncidentState,
    record_outcome: RecordOutcome,
    admit: Admit,
    has_come_back: HasComeBack,
    what_scales: ReadWhatScales,
    publisher: Publisher
) -> StateDelta:
    """Refuses to let an action reach its call unless it is pre-authorised, aimed
    within the estate, confirmable, for an incident that is not over, and, where it is a
    scale-out, one the autoscaler would let stand (spec §13).

    Five questions rather than one, and the reason none of them is answered by
    the code that performs the write: a guarantee enforced by the code it
    constrains is a convention, not a guarantee. The first two are the autonomy
    policy's (`mitigation.autonomy.admit`), a module of the Mitigator's package
    that the rest of the package can neither ask for an admission nor reach the
    key of - the layering guard and an import contract hold that from outside
    it, and its own test pins the declared set. What admits an action is
    membership of the closed set of generic mitigations - a kind somebody
    declared and defended - and not any property of the particular action,
    however it is labelled, and then that it is aimed within the estate. The
    other three are this walk's. An incident with no action at all has nothing
    for this stage to admit.

    What this returns for an admitted action is nothing. The proof the policy
    builds is not carried on to the action's node, because a walk's state is
    checkpointed as data and a proof read back from a checkpoint is one anybody
    could have written there: the node that takes the action asks the policy
    again, of the same action, alert and register, and is answered as this was.

    Most rejections are recorded and the walk moves on, rather than ending the incident.
    The gate is judging *this* action, and the explanations after it on the list may be
    answered by a mitigation that is admitted - stopping there would let one
    unauthorised proposal spend the whole of Argus's autonomy. Where nothing follows,
    the node that decides that says so.

    The rest stop instead, because none finds the candidate wrong. Three reject
    the possibility of confirming *any* action on this incident - nothing would say
    whether it worked, nobody can read whether anything would, or the service is back
    and would be whatever was done - so the next candidate would be refused for the
    same reason and would overwrite the recommendation with its own on the way past.
    One is a service at its autoscaler's ceiling: the candidate stands, what answers it is
    a higher ceiling, and that is a person's to raise. The others are the diagnosis
    saying Argus takes no mitigation for this kind of failure - the fault is in
    another company's service, or the one action that reaches it would undo a
    change somebody meant: the candidate in hand is the likeliest explanation
    still standing, and acting on a less likely one would be acting against it.

    A refusal the walk moves on from takes the incident nowhere - a rejection is the end
    of this attempt, not of the incident, so the status is `mitigating` before and
    after. The ones that stop do move it, because none is an attempt that failed but an
    ending: four leave a recommendation and the others a mode Argus takes nothing for,
    and the status derives from each. So this node narrates in exactly those cases and
    in no other, a narration for a move that did not happen being a line in the account
    describing nothing.

    The refusal is published from here rather than returned as a sentence for
    somebody else to write down: this is the only place that knows a refusal
    happened.

    Admission is a question about the kind; where the action is aimed is a
    question about the instance, and the two are asked separately because they
    fail for different reasons. A kind nobody pre-authorised asks somebody to
    widen a declared set; an address outside the estate usually asks somebody to
    correct an entry in the service register. Until a mitigation could be aimed
    at a service the alert never named there was nothing here to ask - the
    subject came from the alert, so it was by construction something Argus was
    already acting on.

    Whether this incident has already taken the action is not asked here: a candidate
    whose action was taken is passed over before anything is proposed for it
    (`candidates.the_next_worth_trying`).

    Silently passing an ungated action would be the failure this node exists to
    make impossible; silently dropping it would leave an incident that simply
    stopped.
    """
    proposed = state.action.proposed_action if state.action is not None else None
    candidate = state.cursor.hypothesis
    refusal = _why_the_action_cannot_proceed(
        proposed,
        admit,
        state.alert.service,
        state.evidence.dependencies,
        candidate,
        # As the proposal node built them, so the gate says why nothing was
        # proposed from the record the proposal was made against.
        the_circumstances_of(state),
        # The two facts confirmability is read off. Dated by the alert rather
        # than measured from the service's own series, and what the metrics said of
        # the incident's minutes - both properties of the evidence, and neither a
        # judgement about the action.
        dated_by_the_alert=state.alert.stated_onset is not None,
        minutes_since_the_onset=state.evidence.minutes_since_the_onset,
        has_come_back=partial(has_come_back, state.alert, state.history.onset)
    )
    ceiling = (_the_ceiling_reached(proposed, what_scales, state, publisher)
               if refusal is None and isinstance(proposed, ScaleOut) else None)
    if ceiling is not None:
        refusal = Refusal.AT_ITS_AUTOSCALER_S_CEILING

    if refusal is None:
        return StateDelta()

    # Where nothing was proposed there is no action to name, and what the candidate
    # blames is what tells one such line from the next.
    blamed = candidate.subject if candidate is not None else None
    candidate_id = candidate.id if candidate is not None else None
    candidate_number = candidate.number if candidate is not None else None

    logger.info("action refused", extra={
        "refusal": refusal,
        "failure_mode": candidate.failure_mode if candidate is not None else None,
        "action_type": proposed.action_type if proposed is not None else None,
        "subject": proposed.subject if proposed is not None else blamed
    })

    # The candidate's own row says it was never put to the question, and why.
    if candidate is not None:
        record_outcome(candidate.id,
                       tested=False,
                       result=why_it_was_refused(refusal))

    facts = WHAT_IS_TRUE_OF[refusal]
    publish(
        ActionRefused(
            incident_id=state.incident_id,
            hypothesis_id=candidate_id,
            candidate_number=candidate_number,
            refusal=refusal,
            **_what_is_said_beside(facts.beside, candidate, ceiling, state)
        ),
        publisher
    )

    # Kept only for the refusals that leave the action standing. The others either
    # reject something Argus should not do - and passing one of those on would be
    # telling a person to go and do the thing Argus was stopped from doing - or
    # had no action to pass on.
    recommended = (
        proposed
        if facts.then is AfterARefusal.THE_ACTION_RECOMMENDED else None
    )

    if recommended is not None:
        # A second event rather than a field on the refusal above, because the
        # two are different findings: that one says something did not happen
        # and why, and this is the only thing anybody can act on.
        publish(
            ActionRecommended(
                incident_id=state.incident_id,
                hypothesis_id=candidate_id,
                candidate_number=candidate_number,
                action_type=recommended.action_type,
                subject=the_identity_of(recommended).subject,
                autoscaler_ceiling=ceiling
            ),
            publisher
        )

    if facts.then is AfterARefusal.NOTHING_FOR_THE_MODE:
        # The other refusals that end the mitigation phase, and they move the
        # incident, so they are narrated as the recommendation is.
        return StateDelta(
            proposed_action=None,
            ending=NoMitigationForTheMode(
                # Whose fault it was, so Code-Fix is not asked to write a change
                # around another company's outage: the refusal's line says whom
                # to ask instead.
                somebody_elses_fault_for=(
                    candidate_id if facts.beside is SaidBeside.WHOM_TO_ASK else None)
            ),
            narration=Narration(action="no mitigation taken")
        )

    return StateDelta(
        proposed_action=None,
        ending=Recommended(action=recommended) if recommended is not None else None,
        # Only where there is a recommendation, because only then does this
        # return move the incident. The other refusals that reach it end an
        # attempt and leave the status where it was, and the walk refuses a move
        # nothing accounts for - which is how this was found, one case after the
        # ending was written.
        #
        # What was done alone, without the reason: the refusal's own line gives
        # it one line above, and said again on the move the account reads the
        # same sentence twice in a row.
        narration=(
            Narration(action="action recommended")
            if recommended is not None else None
        )
    )


class _FieldsOfTheEvent(TypedDict, total=False):
    """The fields of an `ActionRefused` that hold what is said beside its sentence."""

    dependency: ServiceDependency | None
    deployed_again: DeployedAgain | None
    autoscaler_ceiling: int | None
    audience: AudienceChange | None


def _what_is_said_beside(beside: SaidBeside,
                         candidate: Hypothesis | None,
                         ceiling: int | None,
                         state: IncidentState) -> _FieldsOfTheEvent:
    """What the event carries for what is said beside a refusal's sentence, in the field
    that holds it, and nothing where nothing is."""
    match beside:
        case SaidBeside.NOTHING:
            return {}
        case SaidBeside.WHOM_TO_ASK:
            return {"dependency": _the_entry_blamed(candidate, state.evidence.dependencies)}
        case SaidBeside.WHICH_REVISIONS:
            return {"deployed_again": (
                deployed_after_the_blamed(candidate, the_circumstances_of(state))
                if candidate is not None else None)}
        case SaidBeside.BOTH_SETTINGS:
            return {"audience": (
                the_audience_change_it_began_with(candidate, the_circumstances_of(state))
                if candidate is not None else None)}
        case SaidBeside.THE_CEILING:
            return {"autoscaler_ceiling": ceiling}
        case SaidBeside.WHOSE_OPEN_CHANGE:
            # The claim's refusal, which finds whose as it is made. The gate makes none.
            return {}
        case _:
            assert_never(beside)


def _the_ceiling_reached(scale_out: ScaleOut,
                         what_scales: ReadWhatScales,
                         state: IncidentState,
                         publisher: Publisher) -> int | None:
    """The most replicas the service's autoscaler may ask for, where it runs that many
    already, or `None` where there is room for more or nothing sizes it.

    `None` too where the platform would not say, which is said: the scale-out goes ahead,
    and its wait ends by itself where the replicas are taken back.
    """
    scaling = what_scales_it(scale_out.service, what_scales, state, publisher)

    return scaling.ceiling if scaling is not None and scaling.is_at_its_ceiling else None


def _the_entry_blamed(hypothesis: Hypothesis | None,
                      dependencies: Sequence[ServiceDependency]) -> ServiceDependency | None:
    """The register's entry for the service a candidate blames, where it is
    another company's - or `None` where the register lists no such service.

    The first of several, since any of them says whom to ask. An entry the register
    marks as ours is not this: the refusal says the failure is another company's, and
    naming one of our own services beside it would contradict it.
    """
    if hypothesis is None or hypothesis.subject is None:
        return None

    return next((entry for entry in the_entries_named(hypothesis.subject, dependencies)
                 if not entry.is_ours), None)


def _why_the_action_cannot_proceed(action: Action | None,
                                   admit: Admit,
                                   alerting_service: str,
                                   dependencies: Sequence[ServiceDependency],
                                   hypothesis: Hypothesis | None,
                                   circumstances: Circumstances,
                                   *,
                                   dated_by_the_alert: bool,
                                   minutes_since_the_onset: MinutesSinceTheOnset,
                                   has_come_back: Callable[[], bool]
                                   ) -> Refusal | None:
    """Which refusal this is, or `None` when there is none to give.

    The rejections reach their statuses for different reasons, and a human reading the
    incident needs to know which: a kind of failure Argus takes nothing for and why, a
    change the candidate named that the record does not hold, one that several recorded
    deploys made, a flag somebody has already put back, a record nobody could read,
    nothing to do about a cause that does have an answer, something to do that nobody
    pre-authorised, or something aimed at a service Argus may not touch. Answered as the value, so
    that the sentence a reader sees is derived from it in one place rather than written
    here and matched on somewhere else.

    Those where no action arrived are told apart by asking again what was asked when
    nothing was proposed, of the same candidate and the same record, which is the whole
    reason those two are read. The answer is the policy's rather than worked out
    locally: a gate keeping its own copy of what Argus can do is a second copy to fall
    out of step with the first.

    Should that answer be an action, which takes a worker upgraded between the two
    steps, it is not taken: what the gate judges is what was proposed to it, and
    nothing was.

    Admission is asked of the autonomy policy rather than read off the action.
    Nothing about an instance can put its kind in or out of the declared set,
    and an action that could answer for its own admissibility would be one that
    admits itself. The policy asks the kind and then where it is aimed, in the
    order the questions narrow, and answers with whichever refused: whether Argus
    does this sort of thing at all, then whether it may do it *there*.

    The policy is a seam a test replaces, because one of its refusals cannot be
    reached any other way: every action type Argus has is in the declared set,
    so a kind nobody pre-authorised cannot be built. A stand-in can only refuse
    - an admission is built by the policy alone - so replacing it never lets
    through what the real one would stop.

    Confirmability is asked after both, because it is not a question about the
    action at all. The kind may be pre-authorised, the subject Argus's to touch,
    and the action exactly right - and it still
    must not be taken if nothing would say afterwards whether it worked.
    Reporting that ahead of the others would tell somebody their register is
    fine and their declared set is fine about an action that was neither.

    It is known from two facts about the evidence, and it is still one inference
    rather than a policy with a knob. An onset stated by the alert means the
    metrics measured none, which means no series departed - so there is no level
    to watch coming back down. That much has always held. What it does not settle
    on its own is whether the channel can be watched coming back *at all*,
    because a channel returns in two ways: a level falling, or a reading
    existing.

    So the second fact is what is known of the incident's minutes. Where they were
    read, the channel is already saying everything it will ever say and will
    say the same thing after the change goes back; the only thing that would
    answer is whatever raised the alert, running again on a schedule Argus does
    not control - days away, or never. Where none was published, the channel is
    saying nothing yet and will say something, and its saying anything is the
    confirmation. Where nobody could read them, Argus does not know which of
    the two it is, and the change is left to a person with that as the reason.

    An action taken with nothing to judge it would be taken, reported and never
    judged, which is worse than one not taken because the incident looks handled.
    An action *refused* where the readings would have returned is the same cost
    the other way round: a change Argus could have made and confirmed within a
    minute, left as a recommendation, on an incident that reads as handled.

    Whether the service has come back is asked last, and only of an action nothing else
    refused, because it takes a read. An investigation and each wait
    for a verdict last minutes, and in any of them the incident may have ended. The
    action would then be watched on a service that is well, and confirmed by a recovery
    it had no part in.
    """
    if action is None:
        answered = propose_action(hypothesis, circumstances)

        return answered if isinstance(answered, Refusal) else Refusal.NO_MITIGATION_PROPOSED

    admission = admit(action, alerting_service=alerting_service, dependencies=dependencies)

    if isinstance(admission, Refusal):
        return admission

    unconfirmable = why_nothing_could_confirm(action.action_type,
                                              dated_by_the_alert=dated_by_the_alert,
                                              minutes_since_the_onset=minutes_since_the_onset)

    if unconfirmable is not None:
        return unconfirmable

    return Refusal.THE_SERVICE_CAME_BACK if has_come_back() else None


def route_after_gate(state: IncidentState) -> str:
    """Where the gate sends an incident: on to the action, or on to whatever
    comes after an action that will not be taken.

    A rejected action clears `proposed_action`, which is what distinguishes the
    two - the status is `mitigating` either way, because a rejection at the gate
    is not the end of the incident, only the end of this attempt.

    Unless the refusal was one that ends the mitigation phase instead of moving on to
    the next explanation: `tier_gate_node` says which those are, and why the next
    candidate is then not tried.

    Such an incident goes on to Code-Fix rather than out of the graph, for the reason a
    mitigation that *worked* goes there: nobody is going to take an action, so
    the fault is still where it was and still worth a patch. Here it is the
    only thing anybody gets.
    """
    if isinstance(state.ending, Recommended | NoMitigationForTheMode):
        return FIXING_ROUTE

    return MITIGATING_ROUTE if state.action is not None else NEXT_CANDIDATE_ROUTE
