"""What Argus knows how to do about one kind of cause (spec §7.3, §13).

Proposing is policy, and policy has no lifetime: which action answers which
cause is a fact about Argus, not about the process it is running in. So a
strategy is built here, at import, and carries nothing that has to be reached
over a network. Performing an action is the other half and is not here - that
is I/O, it already has its seam in the Orchestrator's `Collaborators`, and a
registry built to dispatch between one member would be the second action type's
machinery bought before the second action type.

One question is asked of a strategy: `propose_action` holds a cause and asks
what to do about it. Whether Argus may then take that action unasked is a
different question with a different answer, and it lives in `mitigation.autonomy`,
the one module of the Mitigator that the rest of it may neither ask for an
admission nor build one with - a strategy says what would help, and has no
business also saying what is permitted.

A strategy that proposes nothing says why, as a `Refusal`: it is the one that looked,
and a reason worked out afterwards by anything else would be a guess at what it found.
What no strategy is there to see - no candidate, no cause named, a mode Argus takes
nothing for (`why_no_mitigation_answers`) - is `propose_action`'s, before it asks one.
What Argus can do is all said here, which is what keeps the gate from holding its own copy
of it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Protocol

from anomaly import the_end_of_the_onset
from change_attribution import (
    the_change_it_is,
    the_changes_named,
    the_deploys_that_carried,
    the_diffs_that_carry,
    the_first_of_each_run,
)
from evidence_contract import (
    AudienceChange,
    ChangeEvent,
    DeploymentComparison,
    FileRead,
    FlagChange,
    RecordedFlagChange,
    the_changed_file_it_names,
    the_entries_named,
    the_switches_among,
)
from investigation_contract import FailureMode, Hypothesis
from mitigation_contract import (
    Action,
    Circumstances,
    DeployedAgain,
    DiscardCacheEntries,
    FlagUndo,
    PinAutoscaler,
    PinToAccelerator,
    Refusal,
    RestartService,
    RevertFeatureFlag,
    RollBackDeployment,
    ScaleOut,
)

from mitigation.accelerators import the_accelerator_to_pin_to

__all__ = [
    "DEFAULT_STRATEGIES",
    "NO_MITIGATION_BECAUSE",
    "DiscardCacheEntriesStrategy",
    "MitigationStrategy",
    "PinAutoscalerStrategy",
    "PinToAcceleratorStrategy",
    "RestartDependencyStrategy",
    "RestartServiceStrategy",
    "RollBackDeploymentStrategy",
    "RevertFeatureFlagStrategy",
    "ScaleOutStrategy",
    "Strategies",
    "UndoTheRecordedChangeStrategy",
    "deployed_after_the_blamed",
    "Reasons",
    "the_audience_change_it_began_with",
    "why_no_mitigation_answers"
]


class MitigationStrategy(Protocol):
    """One generic mitigation, and the cause it answers."""

    # Both positional. A protocol that fixes a parameter's *name* obliges every
    # implementation to repeat it, which is a real constraint on a stand-in whose
    # whole point is that it ignores what it is handed - `dont_care_hypothesis`
    # is the right name there and an error against a protocol spelling it
    # `hypothesis`.
    #
    # Everything but the candidate arrives as one value. Most strategies read
    # one or two parts of it, and a new kind of evidence is a field there rather
    # than a parameter every strategy has to spell whether or not it reads it.
    #
    # Never `None`: a strategy that proposes nothing says why, and a new one does
    # not type-check until it does.
    def propose(self,
                hypothesis: Hypothesis,
                circumstances: Circumstances,
                /) -> Action | Refusal: ...


class RevertFeatureFlagStrategy:
    """Answering a flag that was toggled by reverting it.

    Which flag comes from the hypothesis, confirmed against what the provider
    recorded as changing - never from Argus's configuration and never from
    which flags are currently on. A configured flag name would hardcode the
    demo's answer into the Mitigator, and current state cannot see half the
    problem: a flag switched off into an incident is off now, exactly like
    every flag that has been off for a year.
    """

    def propose(self,
                hypothesis: Hypothesis,
                circumstances: Circumstances) -> Action | Refusal:
        """The switch to reverse, or why there is none: the flag changed only since the
        incident began, it was put back since then, the change was to who gets it, or
        the flags' history holds no change of what the candidate named
        (`_why_no_flag_is_reverted`).

        Reading the Investigator's conclusion is not a second investigation.
        This stays a pure function of the hypothesis and the changes handed to
        it: no retrieval, no model, and no judgement of its own about what
        caused the incident. Which way the flag moved still comes from the
        record, never from the hypothesis, so prose that described the toggle
        backwards cannot turn a flag the wrong way.

        A flag changed more than once counts once, and what is undone is the change
        the incident began with (`_what_it_began_with`). Where somebody has put it back
        since (`_was_put_back`), undoing that would bring the fault back, as rolling
        back from a return would (`deployment_platform.policy`).

        Where that change was to who gets the flag, the switch before it is undone, if the
        history holds it: the flag was on as its audience changed, so off is a state the
        service ran in. With no such switch it is a person's to put back, since Argus
        switches a flag and nothing else.

        Only a flag the hypothesis named. A window holding one change is not a
        candidate blaming it: the walk reads the history over a window of its own,
        and its one change can be a flag the Investigator never saw - reverted, it
        would be Argus acting on a cause nobody weighed.

        The flag is the alerting service's: it was found in that service's
        history, which is what the changes handed here are.
        """
        changes = _the_changes_of(hypothesis.subject, circumstances)

        if not changes:
            return _why_no_flag_is_reverted(hypothesis, circumstances)

        change = _what_it_began_with(changes, circumstances)

        if change is None:
            return Refusal.FLAG_CHANGED_ONLY_SINCE

        if _was_put_back(change, changes):
            return Refusal.FLAG_ALREADY_PUT_BACK

        switch = _the_switch_to_undo(change, changes)

        if switch is None:
            return Refusal.FLAG_AUDIENCE_CHANGED

        return RevertFeatureFlag(
            flag=switch.flag,
            service=circumstances.service,
            enabled=not switch.enabled,
            undo_descriptor=FlagUndo(
                flag=switch.flag,
                service=circumstances.service,
                was_enabled=switch.enabled
            )
        )


class RestartServiceStrategy:
    """Answering a leak by restarting the thing that is leaking.

    The textbook generic mitigation: it reclaims what accumulated without
    knowing what accumulated it, which is exactly why it can be applied before
    the cause is understood - and exactly why it mitigates rather than
    resolves. The fault is still in the code when the new process comes up, and
    the climb starts again.

    The service comes from the alert and from nowhere else. Not from Argus's
    configuration, which would hardcode one deployment's answer into the Mitigator
    - and not from the hypothesis, whose subject is the model's description of
    what is accumulating rather than the name of anything that can be
    addressed. Those descriptions are prose: "kuki heap (memory_used_bytes /
    heap of 2048MiB limit)" is one a model actually wrote, and a restart sent
    to it asks a platform about a resource nobody has. The alert, by contrast,
    names a service because that is what an alert is about.
    """

    def propose(self,
                hypothesis: Hypothesis,
                circumstances: Circumstances) -> Action:
        """The service to restart - the one the incident is about.

        Neither the hypothesis nor the recorded flag changes are read. A leak
        is not something a flag did - no toggle causes a heap to grow, and a
        flag that happened to move during the climb is a coincidence this must
        not act on - and what the candidate calls the leak is a description,
        not an address.

        Always an action. A leak the model found no words for is still a leak in
        a service the alert names, and there is nothing left for this to fail to
        identify.
        """
        return RestartService(service=circumstances.service)


class RollBackDeploymentStrategy:
    """Answering a change that was deployed into a broken state by putting the
    deployment back on the revision before it.

    The generic mitigation that restores neither a value nor a process but a
    revision. What it restores was already deployed and already reviewed, which
    is what admits it unasked - Argus replays somebody's change rather than
    authoring one, and writing to the repository would be the other thing
    entirely.

    More than one mode is answered here, and that is not a compromise: a revision
    carries the code and the configuration it shipped with, so the platform's
    rollback is one operation over both. A configuration changed into a broken
    state and new code that broke it are different accounts of an incident and
    different fixes afterwards - a values file, or the service's source - and
    the same thing to do about it now.

    Like a restart and unlike a flag revert, the subject comes from the alert and from
    nowhere else, for the reason `RestartServiceStrategy` gives: the hypothesis's
    describes what went wrong, or names a revision only for the record to be compared
    against.

    Which revision to return to is named nowhere here, because nothing at this
    layer could name it honestly: a deployment history lives with the platform,
    behind the write tier, and a strategy inventing an entry would be
    inventing a state to ship. The platform goes back from the newest, so where
    that is not the one blamed there is nothing to propose.
    """

    def propose(self,
                hypothesis: Hypothesis,
                circumstances: Circumstances) -> Action | Refusal:
        """The deployment to roll back - the one the incident is about - or why not,
        where the newest is not the one the candidate blames (`_why_the_newest_stays`).

        The recorded flag changes are not read. What was deployed is not something a
        flag did, and a flag that happened to move while the broken revision was
        running is a coincidence this must not act on.

        An action wherever nothing says otherwise. A fault in what was deployed that
        the model found no words for is still a fault in a deployment the alert names,
        and one whose deploys could not be read is still the newest as far as anybody
        knows.
        """
        refusal = _why_the_newest_stays(hypothesis, circumstances)

        return refusal if refusal is not None else RollBackDeployment(
            service=circumstances.service)


class RestartDependencyStrategy:
    """Answering a neighbour's fault by restarting the neighbour.

    The same call the leak is answered with, addressed somewhere else - and that
    is the whole of what is new here. `RestartService` already carries the
    service it acts on; what changes is where that name comes from.

    It comes from the hypothesis, and this is the one strategy where that is
    right. None of the three above takes an address from the hypothesis's
    `subject`, and that is sound: a subject is never an address. Where it names
    a flag or a revision it is compared against the record to say which change
    was blamed, and the address comes from the record or the alert; otherwise it
    describes what went wrong, and a platform call sent to a description asks
    about a resource nobody has. `faulting_service` is a
    different field for exactly that reason - an address rather than a
    description. The model copies it from the service register, which is the only place
    the name a platform knows a service by is written, and what it copied is looked up
    there again: in another case, or by its host, it is still that service.

    Not from the alert, which is the point of the whole mode: the alerting
    service is well. A strategy that fell back to it when the hypothesis named
    nothing would restart the one process the incident has established is
    healthy, and would then read that service's unchanged telemetry as evidence
    that restarting does not help - a wrong action and a wrong conclusion drawn
    from it.

    Whether Argus may then touch the service named is a different question with a
    different answer, and it is not asked here: a strategy says what would help,
    and `mitigation.autonomy` says what is permitted. That separation is why this one can
    propose a restart of anything the investigation blamed without also being the
    thing that decides how far Argus's authority reaches.
    """

    def propose(self,
                hypothesis: Hypothesis,
                circumstances: Circumstances) -> Action | Refusal:
        """The dependency to restart, or `NO_MITIGATION_PROPOSED` where the evidence
        names none.

        A refusal rather than a restart of the alerting service, for the reason
        above. It is the honest account: the mode has an answer in general and
        this particular diagnosis did not say what to apply it to.

        Of the circumstances the register alone is read, for the name it lists the
        service under, in however many entries. One it does not list, or that could be
        either of two services, keeps the name it was given, for the gate to refuse. The
        alerting service is the one thing this must never fall back to, and a neighbour
        being slow is not something a flag did: one that happened to move meanwhile is a
        coincidence this must not act on.
        """
        if hypothesis.faulting_service is None:
            return Refusal.NO_MITIGATION_PROPOSED

        listed_as = {entry.name for entry in the_entries_named(hypothesis.faulting_service,
                                                               circumstances.dependencies)}

        return RestartService(service=listed_as.pop() if len(listed_as) == 1
                              else hypothesis.faulting_service)


class ScaleOutStrategy:
    """Answering load that outgrew its capacity by adding capacity.

    The only generic mitigation that adds something rather than restoring something.
    That is not a weaker kind of answer: Google SRE's own list of generic mitigations
    names adding capacity beside draining, rolling back and restarting, and what admits
    any of them unasked is membership of the declared set rather than what they leave
    behind.

    It answers the other half of resource exhaustion. A leak is answered by
    reclaiming what accumulated, which a restart does without knowing what
    accumulated it; a deployment meeting load it was never sized for has nothing
    to reclaim, and a restart of it buys a moment before the traffic returns it
    to where it was. Two modes, because what dispatches on a mode is the choice
    of mitigation.

    The deployment comes from the alert and from nowhere else, for the reason
    `RestartServiceStrategy` gives: the hypothesis's subject describes what ran out of
    room.

    How many replicas to ask for is named nowhere here, for a stronger version
    of the reason a rollback names no revision. A target count is meaningless
    without the count it replaces, that count is live state only the write tier
    can read, and a strategy asserting "six" would be asserting the deployment
    is running three - a fact no evidence in front of it carries, and one that
    stops being true the moment anybody has scaled anything.
    """

    def propose(self,
                hypothesis: Hypothesis,
                circumstances: Circumstances) -> Action:
        """The deployment to make larger - the one the incident is about.

        Neither the hypothesis nor the recorded flag changes are read. Traffic
        arriving is not something a toggle did, and a flag that happened to move
        while the load climbed is a coincidence this must not act on.

        Always an action. A shortfall the model found no words for is still a
        shortfall in a deployment the alert names, and there is nothing left for
        this to fail to identify.
        """
        return ScaleOut(service=circumstances.service)


class PinAutoscalerStrategy:
    """Answering a controller that will not settle by taking away its room to shrink.

    The generic mitigation that stops something rather than adding or restoring
    something. The set's criterion is unchanged by that, as it was unchanged by the one
    that adds: what admits an action unasked is membership of the declared set, never
    what kind of change it makes.

    It answers the other half of capacity, and the half is not a smaller version of
    the first. A deployment that outgrew its size has too little capacity and is
    answered by more of it; this one has enough capacity twice in every three
    minutes and cannot keep it, so more would be taken away as fast as it arrived.
    The scale-out is not merely insufficient here - it is the action the incident
    is made of, performed by Argus instead of by the controller.

    Which is why this cannot be the scale-out with a different target. The replica
    count belongs to the autoscaler, so the only write that holds it is one aimed
    at what the autoscaler is allowed to do, and an action that raised a floor
    while calling itself a scale-out would leave a reader of the record unable to
    say which of the two owns the number.

    The deployment comes from the alert and from nowhere else, for the reason
    `RestartServiceStrategy` gives: the hypothesis's subject describes what would not
    settle.

    How high to raise the floor is named nowhere here, for the scale-out's reason
    and one more. A floor is meaningless without the ceiling it is raised to meet,
    that ceiling is live state only the write tier can read - and it is a bound
    somebody declared for this deployment, so it is not Argus's to choose even in
    principle.
    """

    def propose(self,
                hypothesis: Hypothesis,
                circumstances: Circumstances) -> Action:
        """The deployment whose autoscaler to hold - the one the incident is about.

        Neither the hypothesis nor the recorded flag changes are read. A controller
        oscillating is not something a toggle did, and a flag that happened to move
        while the count went up and down is a coincidence this must not act on.

        Always an action. A control loop the model found no words for is still a
        control loop on a deployment the alert names, and there is nothing left for
        this to fail to identify.
        """
        return PinAutoscaler(service=circumstances.service)


class DiscardCacheEntriesStrategy:
    """Answering copies that stopped agreeing with their records by throwing them away.

    The generic mitigation that removes something rather than restoring, adding or
    stopping something. The set's criterion is unchanged by that, as it was unchanged by
    the one that adds and the one that stops: what admits an action unasked is
    membership of the declared set, never the kind of change it makes. This is the
    member most likely to be read as a weakening, because removing data sounds heavier
    than reverting a value - and it is not, because what it removes was derived from
    records it never touches.

    It is also the one strategy whose action is addressed by something the
    evidence had to name. Every other is addressed to a flag the provider recorded, or
    to a service the alert or the register named - the pin to a card holding that
    service to a card the recorded placement names. An entry in a store is addressed by
    a key, a key's format belongs to whoever wrote the store, and so there is no
    honest way for Argus to work one out. The check that found the divergence
    built those keys in order to compare the copies, which is why it can hand them
    over and this cannot derive them.

    So this is the one strategy that reads `stale_entry_keys`, and where there are
    none it refuses: the mode is right and the evidence did not say what to act on.
    A discard of nothing
    would reach the store, be refused by it, and be reported as a store that could
    not be reached - which would narrow the walk away from every action on a store
    that is perfectly well.
    """

    def propose(self,
                hypothesis: Hypothesis,
                circumstances: Circumstances) -> Action | Refusal:
        """The entries to discard, or `NO_MITIGATION_PROPOSED` where the evidence
        named none.

        The keys are passed through exactly as they arrived - same keys, same
        order, duplicates included. A `set` here would answer with a collection of
        the same size for a different set of entries, and that is the one
        corruption the receipt cannot expose: the store would report a count,
        the count would look right, and entries the check found would still be
        wrong with nobody left looking at them.

        Neither the hypothesis nor the recorded flag changes are read. A copy that
        fell behind is not something a toggle did, and a flag that moved while it
        drifted is a coincidence this must not act on. The service comes from the
        alert, as a restart's does, because the store holds that service's copies
        and the model's `subject` is a description rather than an address.
        """
        if not circumstances.stale_entry_keys:
            return Refusal.NO_MITIGATION_PROPOSED

        return DiscardCacheEntries(
            service=circumstances.service, keys=tuple(circumstances.stale_entry_keys)
        )


class UndoTheRecordedChangeStrategy:
    """Answering damage a change left behind by undoing the change the
    candidate named, as the record holds it.

    Every other strategy here answers a mode that is itself a statement about
    what kind of thing went wrong - a flag, a revision, a heap, a controller. A
    mode that names the damage instead says nothing of the sort: wrong data can
    be written by a flag somebody turned on, by a revision somebody deployed, by
    a migration or by a person at a console. So the mode chooses the family of
    answers - undo the change - and the candidate's subject chooses which
    member, confirmed against the record.

    The flag revert answers where a recorded change matches the flag the
    candidate named, and the rollback where it named a revision the platform
    recorded deploying - a subject names one or the other, never both. Or where
    it named a setting, or a file, that one recorded deploy carried by the end of
    the onset: which deploy carried it is `change_attribution`'s to say, and the
    write-up asks it the same. The rollback is addressed to the alerting service
    as every rollback is.

    Neither is a default. Where the candidate named no recorded change, nothing
    is proposed - even with one change in the record. The walk reads the
    histories over a window of its own, so that change can be one the
    Investigator never saw, and undoing it would be acting on a cause nobody
    weighed; a rollback recommended for it sends a person to undo somebody
    else's work for a fault it may not have caused.
    """

    def propose(self,
                hypothesis: Hypothesis,
                circumstances: Circumstances) -> Action | Refusal:
        """The flag revert where the candidate named a recorded flag change,
        else the rollback where it named a recorded revision, or a setting or a
        file one recorded revision carried, else why neither.

        More than one revision that carried it, and the diffs cannot say which to
        undo: `CARRIED_BY_SEVERAL_DEPLOYS`. Only those that could have begun the incident
        are counted (`_the_deploys_that_carried_it`), since any other leaves nothing
        to choose between. One the platform did not record is not the deploy a
        rollback of the service returns. Where no revision carried it, the reason is
        the flag revert's own, which looks in every record that was read, unless the
        deploys were not (`_why_no_change_is_undone`).

        A flag somebody has put back, and one whose audience was changed, is answered so,
        whatever the deploys did: it is what the candidate named."""
        flag_revert = RevertFeatureFlagStrategy().propose(hypothesis, circumstances)

        if (not isinstance(flag_revert, Refusal)
                or flag_revert in (Refusal.FLAG_ALREADY_PUT_BACK,
                                   Refusal.FLAG_AUDIENCE_CHANGED)):
            return flag_revert

        carriers = _the_deploys_that_carried_it(hypothesis, circumstances)

        if _names_a_revision_to_roll_back(hypothesis, circumstances) or len(carriers) == 1:
            return RollBackDeploymentStrategy().propose(hypothesis, circumstances)

        if carriers:
            return Refusal.CARRIED_BY_SEVERAL_DEPLOYS

        return _why_no_change_is_undone(hypothesis, circumstances, flag_revert)


class PinToAcceleratorStrategy:
    """Answering a replica moved onto another card by holding the deployment to
    the card the fleet ran on.

    A drain, as a generic mitigation: pods move off a class of hardware and nothing
    deployed changes. Admitted on the ground every member is - somebody declared it -
    and named beside rolling back, restarting and adding capacity on Google SRE's own
    list.

    The deployment comes from the alert, as every action addressed to a service's
    platform does. The card comes from the placement the round recorded against
    its onset and from nowhere else: not the hypothesis, whose subject is prose,
    and not a read made now, after the walk may already have moved the pods.

    Which card is decided by `the_accelerator_to_pin_to`, and where it names none
    this proposes nothing. That reaches the gate as no mitigation proposed, the
    walk moves on, and an ambiguous placement ends with a person - which is how
    "the evidence does not say which card" is escalated without a route of its own.
    A placement nobody could read is refused as that.
    """

    def propose(self,
                hypothesis: Hypothesis,
                circumstances: Circumstances) -> Action | Refusal:
        """The deployment to hold and the card to hold it to, or why not:
        `PLACEMENT_NOT_READ` where nobody could read the placement, and
        `NO_MITIGATION_PROPOSED` where it does not name one card unambiguously.

        Neither the hypothesis nor the recorded histories are read. A replica the
        platform moved is not something a flag or a deployment did, and one that
        happened to move meanwhile is a coincidence this must not act on.
        """
        if circumstances.placement is None:
            return Refusal.PLACEMENT_NOT_READ

        card = the_accelerator_to_pin_to(circumstances.placement)

        if card is None:
            return Refusal.NO_MITIGATION_PROPOSED

        return PinToAccelerator(service=circumstances.service, accelerator=card)


Strategies = Mapping[FailureMode, MitigationStrategy]
Reasons = Mapping[FailureMode, Refusal]

# Which mitigation answers which cause. A mode absent from this is one Argus
# takes nothing for, and each of those is absent deliberately rather than
# pending - `NO_MITIGATION_BECAUSE` below says why, one mode at a time.
#
# Many-to-one, and the modes a returned deployment answers show it: a revision
# carries the code and the configuration it shipped with, so returning the
# deployment answers a bad deploy and a broken value alike. A mode is a
# distinction a reader of an incident makes, never one this mapping makes for
# them - what separates those two is the account the incident gives and the fix
# left afterwards, not what is done about it now.
#
# An in-flight compatibility break reaches this strategy for a reason neither of those
# shares, and it is worth reading before anybody concludes the mapping is merely
# loose. For a bad deploy and a broken value, returning the deployment *removes*
# the thing that was wrong. For an in-flight compatibility break nothing that was
# deployed is wrong: each revision alone would work, and what returning the
# deployment does is get every replica onto one of them. One call, two things
# achieved - and the record says which in the hypothesis rather than in the
# action, because the narration dispatches on what was done and what was done is
# identical whichever it is. A line that varied with the diagnosis would put a
# verdict in a sentence about a call the platform answered the same way.
#
# The two restarts are the other shape of the same thing, and they are two
# strategies rather than one because they differ in something a caller cannot
# supply: where the service comes from. A leak is in the service that alerted, so
# that strategy is handed the name; a neighbour's fault is somewhere the alert
# never mentioned, so that one reads the address the investigation wrote down.
# Both produce the same kind of action, which is why the declared set of generic
# mitigations (`mitigation.autonomy`) is unaffected by this mode arriving.
#
# The two halves of resource exhaustion are the one place the mapping's own
# distinctions are load-bearing in the other direction: a leak and a saturated
# deployment look alike on a latency graph and are answered by opposite things,
# so they map to different strategies and a reader who cannot tell them apart
# gets the wrong one. That is what the mode is for.
#
# A flapping autoscaler sharpens that to a point. It *is* a saturated deployment at the
# bottom of every cycle, so the near-miss is not a careless reading of different
# evidence - it is the same evidence, read a minute too early. And the wrong answer is
# worse here than anywhere else in this mapping: a scale-out against a controller that
# owns the count is the incident performed by Argus rather than an action that merely
# fails to help. What separates them is one series, and it is retrievable.
DEFAULT_STRATEGIES: Strategies = {
    FailureMode.BAD_DEPLOYMENT: RollBackDeploymentStrategy(),
    FailureMode.FEATURE_FLAG_TOGGLE: RevertFeatureFlagStrategy(),
    FailureMode.RESOURCE_LEAK: RestartServiceStrategy(),
    FailureMode.CONFIG_INDUCED_FAILURE: RollBackDeploymentStrategy(),
    FailureMode.INTERNAL_DEPENDENCY_FAILURE: RestartDependencyStrategy(),
    FailureMode.DEMAND_SATURATION: ScaleOutStrategy(),
    FailureMode.AUTOSCALING_PATHOLOGY: PinAutoscalerStrategy(),
    FailureMode.IN_FLIGHT_COMPATIBILITY_BREAK: RollBackDeploymentStrategy(),
    # The change the candidate named, as the record holds it, undone - and the one entry
    # here whose action the gate will decline. That refusal is the gate's
    # judgement and not this table's: a mode absent from this mapping proposes
    # nothing, and the incident then ends saying a person is needed without
    # saying what for. Named here so there is something to recommend.
    FailureMode.SILENT_DATA_CORRUPTION: UndoTheRecordedChangeStrategy(),
    # The only mode returning a deployment where what comes back is the sight of the
    # service rather than its behaviour. Nothing about the service got worse; a revision
    # changed what reaches the scrape, and returning it is what restores the readings.
    # So what confirms this action is the rows existing again rather than a level coming
    # down, which is the one place in this table where the action and what judges it
    # come apart.
    FailureMode.MONITORING_BLIND_SPOT: RollBackDeploymentStrategy(),
    # The only entry here whose action is addressed by something no other mode's
    # evidence carries. Every other strategy can be handed an incident and work out what
    # to act on; this one is handed the addresses or proposes nothing, because a cache
    # key is not Argus's to compose.
    FailureMode.STATE_DIVERGENCE: DiscardCacheEntriesStrategy(),
    # The mode returning a deployment whose requests never failed: the revision made the
    # answers worse while every request still succeeded as fast as before. Returning it
    # restores the answers, and what confirms that is the rule that paged - whose series
    # is the only one that moved.
    FailureMode.OUTPUT_QUALITY_DEGRADATION: RollBackDeploymentStrategy(),
    # The near-miss of the entry above. Both are answers that got worse while every
    # request still succeeded as fast as before; what separates them is whether a
    # revision or a placement changed at the onset, and the two are undone by opposite
    # kinds of action.
    FailureMode.ACCELERATOR_HETEROGENEITY: PinToAcceleratorStrategy()
}


# Why each mode with no strategy has none. A table beside the one above rather
# than a value inside it, because a mapping named for strategies that also held
# refusals would be the word meaning two things - and every mode is in exactly
# one of the two, which a test asks of the whole set.
#
# Two reasons, and they send a reader to different people. Every mitigation
# above acts on Argus's own deployment, and another company's outage is
# reachable by none of them: the day something is registered for it, that will
# be a claim that Argus can shed load or fail over, which is a mitigation
# somebody has to build and defend rather than a gap to be filled in. The drift
# is the opposite case - a rollback reaches it and would bring the sight back,
# and is declined because the revision it returns is a change somebody meant.
NO_MITIGATION_BECAUSE: Reasons = {
    FailureMode.UPSTREAM_DEPENDENCY_FAILURE: Refusal.SOMEBODY_ELSES_SERVICE,
    FailureMode.MONITORING_CONFIGURATION_DRIFT: Refusal.WOULD_UNDO_A_MEANT_CHANGE
}


def why_no_mitigation_answers(failure_mode: FailureMode,
                              strategies: Strategies = DEFAULT_STRATEGIES,
                              because: Reasons = NO_MITIGATION_BECAUSE
                              ) -> Refusal | None:
    """Why Argus takes nothing for this kind of failure, or `None` where a
    mitigation answers it.

    Asked by `propose_action`, which tells an incident Argus takes
    nothing for from one whose mode a mitigation does answer. They end differently and mean
    different things to whoever picks the incident up - and the first has two
    reasons, which mean different things again.

    Answered here rather than by the gate reading these mappings itself, for the
    reason the mappings are here at all: which cause has an answer is policy,
    and policy kept in two places is policy that comes to differ.

    A subscript rather than a `get`: a mode in neither table is one nobody has
    decided about, and saying "nothing answers this" of it would be inventing
    the decision. It raises instead, before anything is tried or said.

    A mode, never `None`. A candidate that determined no mode has nothing to look
    up, which is a gap in the investigation rather than a statement about what
    can be done - and the gate settles that before it asks.
    """
    if failure_mode in strategies:
        return None

    return because[failure_mode]


def _why_no_flag_is_reverted(hypothesis: Hypothesis, circumstances: Circumstances) -> Refusal:
    """Why no flag is reverted for a candidate whose subject is no flag that was read
    as changing.

    The flags' history alone stops a revert. The deploys are asked only whether they
    hold what the candidate names, which is then no flag at all: unread, they change
    nothing, since no deploy is undone here."""
    if (hypothesis.subject is None
            or _another_record_holds_it(hypothesis, hypothesis.subject, circumstances)):
        return Refusal.NO_MITIGATION_PROPOSED

    return (Refusal.FLAG_HISTORY_NOT_READ if circumstances.flag_changes is None
            else Refusal.NAMED_CHANGE_NOT_RECORDED)


def _why_no_change_is_undone(hypothesis: Hypothesis,
                             circumstances: Circumstances,
                             no_flag_reverted: Refusal) -> Refusal:
    """Why neither a flag nor a deploy is undone for a candidate that either could
    answer, where no deploy that was read made its change: `no_flag_reverted`, the flag
    revert's own reason, unless the deploys were not read.

    Then they are what would say, and the flags beside them where those went unread too
    and nothing that was read says the name is no flag."""
    if circumstances.deployments is not None or hypothesis.subject is None:
        return no_flag_reverted

    return (Refusal.NEITHER_HISTORY_READ if no_flag_reverted is Refusal.FLAG_HISTORY_NOT_READ
            else Refusal.DEPLOY_HISTORY_NOT_READ)


def _another_record_holds_it(hypothesis: Hypothesis,
                             subject: str,
                             circumstances: Circumstances) -> bool:
    """Whether a record that was read, other than the flags' history, holds what the
    candidate names - the deploy history, or a diff: naming it among the files a deploy
    changed, or moving the setting it is. A diff counts whether or not the deploys were
    read, and a deploy whenever it was made, since the record holds one made too late
    to be to blame as well."""
    return (bool(the_changes_named(hypothesis, _the_deploys_read(circumstances)))
            or _the_file_named(subject, circumstances) is not None
            or bool(the_diffs_that_carry(hypothesis, _the_files_changed(circumstances))))


def deployed_after_the_blamed(hypothesis: Hypothesis,
                              circumstances: Circumstances) -> DeployedAgain | None:
    """The revision the candidate blames and the one that runs, where they differ - or
    `None`, and `None` too where several carried what it blames, since nobody can tell
    which of them it was."""
    blamed = _the_blamed_that_a_rollback_would_leave(hypothesis, circumstances)

    if len(blamed) != 1:
        return None

    return DeployedAgain(began_with=blamed[0].reference,
                         running=_the_deploys_read(circumstances)[-1].reference)


def the_audience_change_it_began_with(hypothesis: Hypothesis,
                                      circumstances: Circumstances) -> AudienceChange | None:
    """The change to who gets the flag the candidate names, where that is what the
    incident began with - `None` where it began with a switch, or no change of the flag
    that was read began it."""
    changes = _the_changes_of(hypothesis.subject, circumstances)
    change = _what_it_began_with(changes, circumstances) if changes else None

    return change if isinstance(change, AudienceChange) else None


def _why_the_newest_stays(hypothesis: Hypothesis, circumstances: Circumstances) -> Refusal | None:
    """Why the newest deployment is not rolled back, or `None` where nothing says it is
    not the one blamed.

    That it was deployed since the incident began, and that a rollback returns to the one
    blamed, is said only where both are true: a revision merely synced again since then
    was running before, one between the two is what a rollback would return to, and one
    whose own settings may have changed since is what the platform goes back to itself
    (`_a_rollback_leaves_the_newest_revision`)."""
    if _only_its_settings_would_go_back(hypothesis, circumstances):
        return Refusal.NEWEST_DEPLOY_NOT_BLAMED

    blamed = _the_blamed_that_a_rollback_would_leave(hypothesis, circumstances)

    if not blamed:
        return None

    if len(blamed) > 1:
        return Refusal.CARRIED_BY_SEVERAL_DEPLOYS

    deploys = _the_deploys_read(circumstances)
    *before, newest = the_first_of_each_run(deploys)
    end = _the_end_of_its_onset(circumstances)

    return (Refusal.DEPLOYED_AGAIN_SINCE
            if end is not None and newest.occurred_at > end
            and before[-1].reference == blamed[0].reference
            and _a_rollback_leaves_the_newest_revision(deploys, circumstances)
            else Refusal.NEWEST_DEPLOY_NOT_BLAMED)


def _a_rollback_leaves_the_newest_revision(deploys: Sequence[ChangeEvent],
                                           circumstances: Circumstances) -> bool:
    """Whether what the platform goes back to from the newest of `deploys` is known to be
    another revision: the newest is the one that put its revision out, or what it changed
    was read and is not the platform's settings alone. Deployed again with its changes
    unread, it may have changed those, and the revision would stay."""
    newest = deploys[-1]

    if the_first_of_each_run(deploys)[-1] is newest:
        return True

    changes = circumstances.deployment_changes.get(newest.reference)

    return changes is not None and changes.comparison is not DeploymentComparison.SAME_REVISION


def _only_its_settings_would_go_back(hypothesis: Hypothesis,
                                     circumstances: Circumstances) -> bool:
    """Whether the newest deployment changed the platform's settings alone, under a
    revision whose own diff carried what the candidate blames: a rollback returns to
    that revision with its older settings, and what is blamed stays.

    Not where the candidate names a deployment. Deploying the revision again is then as
    much what it blames as deploying it was."""
    deploys = _the_deploys_read(circumstances)

    if not deploys or the_changes_named(hypothesis, deploys):
        return False

    newest = deploys[-1].reference
    changes = circumstances.deployment_changes.get(newest)

    return (changes is not None
            and changes.comparison is DeploymentComparison.SAME_REVISION
            and any(deploy.reference == newest for deploy in
                    _the_deploys_that_carried_it(hypothesis, circumstances)))


def _the_blamed_that_a_rollback_would_leave(hypothesis: Hypothesis,
                                            circumstances: Circumstances) -> list[ChangeEvent]:
    """The deployment the candidate blames, where the newest is another - none where it is
    the newest, or nothing says which it is, and several where several carried it.

    The newest of those it names. Where it names none, those that carried the setting or
    the file it blames. Where none did, the newest that ran by the end of the onset, and
    then only where one was deployed since: everything made by then could have begun the
    incident, and the platform goes back from the newest of it. Not where the readings
    stop at the onset, since what ended them may have come after that minute."""
    deploys = the_first_of_each_run(_the_deploys_read(circumstances))

    if not deploys:
        return []

    named = the_changes_named(hypothesis, deploys)
    blamed = (named or _the_deploys_that_carried_it(hypothesis, circumstances)
              or _the_newest_by_the_onset(deploys, circumstances))

    if deploys[-1].reference in {deploy.reference for deploy in blamed}:
        return []

    return named[-1:] or blamed


def _the_newest_by_the_onset(deploys: Sequence[ChangeEvent],
                             circumstances: Circumstances) -> list[ChangeEvent]:
    """The newest of `deploys` made by the end of the onset, none where nothing dates it
    or the readings stop there."""
    end = _the_end_of_its_onset(circumstances)

    if end is None or circumstances.readings_stop_at_the_onset:
        return []

    return [deploy for deploy in deploys if deploy.occurred_at <= end][-1:]


def _the_deploys_read(circumstances: Circumstances) -> Sequence[ChangeEvent]:
    """The recorded deploys, oldest first, none where their history could not be read: what follows
    from its going unread is said once, in `_why_no_change_is_undone`."""
    return circumstances.deployments or ()


def _the_file_named(subject: str, circumstances: Circumstances) -> str | None:
    """The file `subject` names among those a diff read changed - itself, or
    the one a setting it names lives in - or `None` where it names none."""
    paths = [read.path for changes in circumstances.deployment_changes.values()
             for read in changes.files]

    return the_changed_file_it_names(subject, paths)


def _names_a_revision_to_roll_back(hypothesis: Hypothesis, circumstances: Circumstances) -> bool:
    """Whether the candidate names a revision the platform recorded deploying: as
    its subject, or as the state it moved to where that was deployed by the end of
    the onset - one deployed since then did not begin the incident."""
    end = _the_end_of_its_onset(circumstances)
    deploys = _the_deploys_read(circumstances)
    its_subject = the_change_it_is(hypothesis.subject, deploys)

    return any(deployment.reference == its_subject
               or end is None or deployment.occurred_at <= end
               for deployment in the_changes_named(hypothesis, deploys))


def _the_deploys_that_carried_it(hypothesis: Hypothesis,
                                 circumstances: Circumstances) -> list[ChangeEvent]:
    """The recorded deploys that carried what the candidate blames and could have begun the
    incident: those made by the end of its onset, and every one where nothing dates it or
    the readings stop there, since what ended them may have come after that minute."""
    return the_deploys_that_carried(
        hypothesis, _the_deploys_read(circumstances), _the_files_changed(circumstances),
        by=(None if circumstances.readings_stop_at_the_onset
            else _the_end_of_its_onset(circumstances))
    )


def _the_files_changed(circumstances: Circumstances) -> dict[str, Sequence[FileRead]]:
    """The files each deploy changed, by its revision, for those whose diff was read."""
    return {revision: changes.files
            for revision, changes in circumstances.deployment_changes.items()}


def _the_end_of_its_onset(circumstances: Circumstances) -> datetime | None:
    """The latest a change can have come and still have begun the incident, or
    `None` where nothing dates it."""
    return (the_end_of_the_onset(circumstances.onset)
            if circumstances.onset is not None else None)


def _the_changes_of(flag: str | None, circumstances: Circumstances) -> list[RecordedFlagChange]:
    """The recorded changes of the flag so named, oldest first, and none where the
    flags' history could not be read."""
    return [change for change in circumstances.flag_changes or () if change.flag == flag]


def _was_put_back(change: RecordedFlagChange, changes: Sequence[RecordedFlagChange]) -> bool:
    """Whether a flag's `changes`, oldest first, undid `change`, one of them.

    A switch is undone where the flag now stands the other way. A change to who gets the
    flag is undone where the flag was switched off since and stands so, or where its own rule
    was changed back since: a flag is given by several rules and a change names none, so
    each such change is of the same rule where it starts from what the last left there."""
    if isinstance(change, FlagChange):
        return the_switches_among(changes)[-1].enabled is not change.enabled

    since = changes[changes.index(change) + 1:]
    switched = the_switches_among(since)
    left_at = change.after

    for each in since:
        if isinstance(each, AudienceChange) and each.before == left_at:
            left_at = each.after

    return (bool(switched) and not switched[-1].enabled) or left_at == change.before


def _the_switch_to_undo(change: RecordedFlagChange,
                        changes: Sequence[RecordedFlagChange]) -> FlagChange | None:
    """The switch whose undoing takes `change`, one of a flag's `changes`, away: itself, or
    for a change to who gets the flag, the switch-on before it - `None` where the history
    holds none."""
    if isinstance(change, FlagChange):
        return change

    before = the_switches_among(changes[:changes.index(change)])

    return before[-1] if before and before[-1].enabled else None


def _what_it_began_with(changes: Sequence[RecordedFlagChange],
                        circumstances: Circumstances) -> RecordedFlagChange | None:
    """The one of a flag's `changes`, oldest first and at least one, that the incident
    began with, whichever kind it is: the newest made by the end of its onset, and the
    newest of all where no minute dates it.

    `None` where every one of them came since, so that none of them began it and the
    newest may be somebody's repair. Where the readings stop at the onset it is then the
    oldest of them: what ended them may have come after that minute, and a change that
    follows it is somebody's answer to it."""
    end = _the_end_of_its_onset(circumstances)

    if end is None:
        return changes[-1]

    if by_the_onset := [change for change in changes if change.occurred_at <= end]:
        return by_the_onset[-1]

    return changes[0] if circumstances.readings_stop_at_the_onset else None
