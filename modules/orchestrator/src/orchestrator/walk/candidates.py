"""Which explanation is worth an experiment next, and what would be done about it.

Shared by the two nodes that ask it: the investigation, choosing which of
the candidates it just formed to start on, and the walk, choosing which of
them to try after one was refuted. One question with one answer, so a
candidate the walk would skip is never the one the investigation begins
with.

What an action is worked out from is built here too, for those two, the
proposal node, the gate and the state's own question of which records nobody
read, so that all five reason from the same circumstances.

So is what ends the trying. The gate ends it, and the investigation has to
know where it will before the gate is reached, because an order that puts a
candidate behind such a one has removed it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Final

from core.models import Alert
from evidence_contract import (
    ChangeEvent,
    DeploymentChanges,
    RecordedFlagChange,
    RecordedPlacement,
    ServiceDependency,
)
from investigation_contract import EstablishedOnset, Hypothesis, MinutesSinceTheOnset
from mitigation import propose_action
from mitigation_contract import (
    Action,
    ActionType,
    Attempt,
    Circumstances,
    Platform,
    Refusal,
    WhatWouldBeTried,
    the_experiment_of,
    the_identity_of,
    the_kind,
)

# The refusals that are the diagnosis saying Argus takes nothing for this kind
# of failure, for one reason or the other. Both end the mitigation phase the
# same way; what differs is the sentence, and a reader's next call.
THE_MODE_HAS_NO_MITIGATION = frozenset({
    Refusal.SOMEBODY_ELSES_SERVICE,
    Refusal.WOULD_UNDO_A_MEANT_CHANGE
})

_THE_FLAGS_HISTORY: Final = "the history of the flags"
_THE_DEPLOYS_HISTORY: Final = "the history of the deploys"

# The refusals for a record nobody could read, each with what went unread, as the
# walk says it where every candidate was refused so. The gate goes on past such a
# refusal: the next candidate may need another record, or none.
A_RECORD_NOBODY_READ: Final[Mapping[Refusal, tuple[str, ...]]] = {
    Refusal.FLAG_HISTORY_NOT_READ: (_THE_FLAGS_HISTORY,),
    Refusal.DEPLOY_HISTORY_NOT_READ: (_THE_DEPLOYS_HISTORY,),
    Refusal.NEITHER_HISTORY_READ: (_THE_FLAGS_HISTORY, _THE_DEPLOYS_HISTORY),
    Refusal.PLACEMENT_NOT_READ: ("where the service's replicas run",)
}


def the_circumstances(alert: Alert,
                      flag_changes: Sequence[RecordedFlagChange] | None,
                      deployments: Sequence[ChangeEvent] | None,
                      placement: RecordedPlacement | None,
                      deployment_changes: Mapping[str, DeploymentChanges],
                      onset: EstablishedOnset | None,
                      minutes_since_the_onset: MinutesSinceTheOnset,
                      dependencies: Sequence[ServiceDependency]
                      ) -> Circumstances:
    """What every candidate in a round is answered from.

    Built here, once, for the four nodes that ask what a candidate would be
    answered with - the investigation ordering its candidates, the walk choosing
    the next one, the proposal node answering the one chosen, and the gate
    saying why nothing answered it. Built by each of them, they could come to
    disagree, and the walk would skip a candidate on the strength of an action
    the proposal node then declines to take.

    The alert's service, because an action addressed to a service is addressed
    to the one the incident is about. The alert's keys for the same reason and
    one more: an entry in a store is addressed by a key nothing in Argus may
    compose, so the addresses the evidence carried are the only thing a discard
    can be worked out from. Both histories are what the round read.

    A history or a placement nobody could read is carried as `None`, never as
    empty: an empty history says nothing changed, and an empty placement that
    the service runs on no pod. Which candidates that stops is each strategy's
    to say. The alert's keys are carried as empty: an alert that mentions no
    cache says nothing about entries.

    What each deployment looked into changed, and the minute the incident is
    dated from, are what a deploy that carried a blamed file is found by: its
    diff names the file, and it came by the end of the onset. Neither looked
    into nor dated, and no deploy carried anything.

    What is known of the minutes from there on says how that minute was dated: where
    none was published it is the first silent one, and what began the incident may
    have come after it.

    The register's entries are what a dependency at fault is addressed from. One nobody
    could read is carried as empty, as the round holds it: there is no name to vouch for.
    """
    return Circumstances(
        service=alert.service,
        flag_changes=flag_changes,
        stale_entry_keys=alert.stale_entry_keys or (),
        deployments=deployments,
        placement=placement,
        deployment_changes=deployment_changes,
        onset=onset.minute if onset is not None else None,
        readings_stop_at_the_onset=(
            minutes_since_the_onset is MinutesSinceTheOnset.NONE_PUBLISHED
        ),
        dependencies=dependencies
    )


def why_nothing_could_confirm(action_type: ActionType,
                              *,
                              dated_by_the_alert: bool,
                              minutes_since_the_onset: MinutesSinceTheOnset) -> Refusal | None:
    """Which refusal says that nothing would tell afterwards whether an action of
    this kind worked, or `None` where something would.

    The alert dated the incident, so no series departed and there is no level to
    watch coming back; and the action would report nothing of its own. Then the
    minutes decide: read, they already say all they will; none published, their
    return is the confirmation; not read, nobody knows which of the two it is.

    An action whose answer is a statement about the world rather than an
    acknowledgement of a request has already said what it did, and asking a flat
    window to agree would be asking the one channel that cannot speak.

    Read off the kind rather than off an answer, because there is no answer yet:
    this is decided before anything is performed, which is why it is a property
    of the kind, declared beside what admits one unasked.
    """
    if not dated_by_the_alert or the_kind(action_type).reports_what_it_changed:
        return None

    match minutes_since_the_onset:
        case MinutesSinceTheOnset.READ:
            return Refusal.NOTHING_COULD_CONFIRM_IT
        case MinutesSinceTheOnset.NOT_READ:
            return Refusal.METRICS_NOT_READ
        case MinutesSinceTheOnset.NONE_PUBLISHED:
            return None


def what_each_would_do(candidates: Sequence[Hypothesis],
                       circumstances: Circumstances,
                       *,
                       dated_by_the_alert: bool,
                       minutes_since_the_onset: MinutesSinceTheOnset
                       ) -> list[WhatWouldBeTried]:
    """Every candidate, beside the action that answers it and whether the gate
    would end the trying there.

    Asked of Mitigation rather than guessed at here, because which action
    answers which cause is Mitigation's to say and asking it twice is how the
    two answers come to differ. It is the same question the proposal node asks
    a few nodes later, of the one candidate that got there - asked of all of
    them, and early, because both readers of the answer run before any
    proposal has been made.

    Free of I/O and free of a model, for the same reason `propose_action` is:
    the circumstances arrive as a value.

    A record nobody could read leaves without an action only the candidates whose
    action needs it. A mode Argus takes nothing for ends the trying all the same:
    the gate reads that off the diagnosis.
    """
    proposals = ((candidate, propose_action(candidate, circumstances))
                 for candidate in candidates)

    return [
        WhatWouldBeTried(
            candidate=candidate,
            identity=None if isinstance(answered, Refusal) else the_identity_of(answered),
            experiment=(None if isinstance(answered, Refusal)
                        else the_experiment_of(answered, circumstances)),
            ends_the_trying=_the_gate_would_end_it_at(
                answered,
                dated_by_the_alert=dated_by_the_alert,
                minutes_since_the_onset=minutes_since_the_onset
            )
        )
        for candidate, answered in proposals
    ]


def _the_gate_would_end_it_at(answered: Action | Refusal,
                              *,
                              dated_by_the_alert: bool,
                              minutes_since_the_onset: MinutesSinceTheOnset) -> bool:
    """Whether the gate, handed a candidate answered so, would end the trying: a
    refusal where it is the diagnosis saying Argus takes nothing for the mode, an
    action where nothing could confirm it, or nobody could read whether anything
    would.

    Whether the action is admitted is the gate's alone, and whether it was taken
    already is `the_next_worth_trying`'s: neither is asked here. An action either
    would turn away does not end the trying, but is answered here as though it did,
    where nothing could confirm it. That errs towards leaving an order alone: it can keep a
    candidate in its place, and never put one out of reach.
    """
    if isinstance(answered, Refusal):
        return answered in THE_MODE_HAS_NO_MITIGATION

    return why_nothing_could_confirm(
        answered.action_type,
        dated_by_the_alert=dated_by_the_alert,
        minutes_since_the_onset=minutes_since_the_onset
    ) is not None


def the_next_worth_trying(
    candidates: Sequence[WhatWouldBeTried],
    attempts: Sequence[Attempt],
    start: int,
    unreachable_platforms: Sequence[Platform]
) -> tuple[int, Hypothesis] | None:
    """The first candidate from `start` onwards that is worth an experiment,
    with the index it sits at - or `None` when the list is spent.

    Every explanation that names a cause is worth one, however far down the list
    it sits: the list is ordered by confidence, so a later candidate is only
    ever reached once the ones the model believed more have been tried and
    refuted, and by then the ranking has already been proved wrong about the
    ones above it.

    Two things disqualify a candidate. One names no cause: there is nothing to
    change on its account, which is a different answer from being unsure. The
    other would do what has already been done - the same action on the same
    subject earlier in this incident, after which the service did not recover -
    and doing it again would be Argus running the same experiment expecting a
    different world. That can happen across rounds, where a later investigation
    is free to reach the same conclusion as the first: the refutation is offered
    to it as evidence, but nothing obliges it to change its mind, and nothing
    should oblige the walk to keep acting on it either.

    That is the whole of what bounds repetition: one incident takes one action on
    one subject once, and nothing after this asks again. What a repeatable
    mitigation risks is not irreversibility but being repeated - a restart can be
    taken again and again, each one buying a few minutes.

    Matched on the action's identity - its kind and its subject as one value - rather
    than on the candidate's own subject. The two subjects are alike for a flag - what
    the model blames is the flag's name, and the action is addressed to that same
    name - and unalike for anything addressed to a service, where the candidate holds
    prose about the symptom. And both halves of the identity, since restarting one
    service says nothing about whether another may be, and a flag put back and a
    service restarted are different experiments.

    A third thing disqualifies one, and it is the only one that is not about the
    candidate at all: the platform its action would act through is not answering. Most
    generic mitigations reach the estate through the deployment platform, so a platform
    that failed one of them has failed every candidate that needs it - and trying the
    next of them buys a second failure and a verification window. What it does not do is
    end the walk: the flag revert acts through something else, and an incident whose
    next candidate is one is still an incident Argus can mitigate.

    `unreachable_platforms` is empty until something has actually failed, which is
    the only way it can be right. Nothing asks a platform in advance whether it is
    up, because the answer would be about a moment other than the one an action is
    taken in.

    A candidate nothing would be done about is passed over here as it always was,
    by `is_actionable`, and never asked which platform it acts through - there is
    no action to ask about, and asking anyway is the crash this ordering avoids.
    """
    already_tried = {attempt.identity for attempt in attempts}
    unreachable = set(unreachable_platforms)

    for index in range(start, len(candidates)):
        entry = candidates[index]

        if not entry.candidate.is_actionable() or entry.identity in already_tried:
            continue

        if entry.identity is not None and \
                the_kind(entry.identity.action_type).platform in unreachable:
            continue

        return index, entry.candidate

    return None
