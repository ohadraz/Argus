"""Which explanation is worth an experiment next, and what would be done about it.

Shared by the two nodes that ask it: the investigation, choosing which of
the candidates it just formed to start on, and the walk, choosing which of
them to try after one was refuted. One question with one answer, so a
candidate the walk would skip is never the one the investigation begins
with.

What an action is worked out from is built here too, for those two, the
proposal node and the gate, so that all four reason from the same
circumstances.

So is what ends the trying. The gate ends it, and the investigation has to
know where it will before the gate is reached, because an order that puts a
candidate behind such a one has removed it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from core import parse_iso
from core.models import Alert
from evidence_contract import ChangeEvent, DeploymentChanges, FlagChange, RecordedPlacement
from investigation_contract import EstablishedOnset, Hypothesis
from mitigation import propose_action, why_nothing_was_proposed
from mitigation_contract import (
    Action,
    ActionType,
    Attempt,
    Circumstances,
    Platform,
    Refusal,
    WhatWouldBeTried,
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


def the_circumstances(alert: Alert,
                      flag_changes: Sequence[FlagChange] | None,
                      deployments: Sequence[ChangeEvent] | None,
                      placement: RecordedPlacement | None,
                      deployment_changes: Mapping[str, DeploymentChanges],
                      onset: EstablishedOnset | None
                      ) -> Circumstances | None:
    """What every candidate in a round is answered from, or `None` where the
    flag history could not be read.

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

    `None` where the provider could not be read, and then nothing is done about
    anything. Not because every kind of action needs the history - a restart
    does not - but because "I could not find out what changed" and "nothing
    changed" lead to the same place, no action and a human, and acting on the
    one as though it were the other is not something to do in production.

    The alert's keys and an unread platform history are both carried as empty.
    An alert that mentions no cache says nothing about entries rather than
    claiming none is stale, and the one mode that reads deployments proposes a
    rollback only where one was recorded - so neither absence has anything to
    tell a strategy that an empty sequence does not.

    The placement is the exception, carried as `None` rather than as empty. An
    empty placement would say the service runs on no pod, and the strategy that
    reads it would find no replica that moved - an outage read as an all-clear.

    What each deployment looked into changed, and the minute the incident is
    dated from, are what a deploy that carried a blamed file is found by: its
    diff names the file, and it came by the end of the onset. Neither looked
    into nor dated, and no deploy carried anything.
    """
    if flag_changes is None:
        return None

    return Circumstances(
        service=alert.service,
        flag_changes=flag_changes,
        stale_entry_keys=alert.stale_entry_keys or (),
        deployments=deployments or (),
        placement=placement,
        deployment_changes=deployment_changes,
        onset=parse_iso(onset.minute) if onset is not None else None
    )


def nothing_could_confirm(action_type: ActionType,
                          *,
                          dated_by_the_alert: bool,
                          readings_cover_the_incident: bool) -> bool:
    """Whether nothing would say afterwards that an action of this kind worked.

    All three are needed: the alert dated the incident, so no series departed
    and there is no level to watch coming back; the readings already cover it,
    so none is still to arrive; and the action would report nothing of its own.
    One whose answer is a statement about the world rather than an
    acknowledgement of a request has already said what it did, and asking a flat
    window to agree would be asking the one channel that cannot speak.

    Read off the kind rather than off an answer, because there is no answer yet:
    this is decided before anything is performed, which is why it is a property
    of the kind, declared beside what admits one unasked.
    """
    return (dated_by_the_alert
            and readings_cover_the_incident
            and not the_kind(action_type).reports_what_it_changed)


def what_each_would_do(candidates: Sequence[Hypothesis],
                       circumstances: Circumstances | None,
                       *,
                       dated_by_the_alert: bool,
                       readings_cover_the_incident: bool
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

    No circumstances - a flag history nobody could read - and nothing would be
    done about anything, because this has to answer the same question the
    proposal node will, and that node proposes nothing at all then. A mode Argus
    takes nothing for ends the trying all the same: the gate reads that off the
    diagnosis and not off the history.
    """
    proposals = (
        (candidate,
         propose_action(candidate, circumstances) if circumstances is not None else None)
        for candidate in candidates
    )

    return [
        WhatWouldBeTried(
            candidate=candidate,
            identity=the_identity_of(action) if action is not None else None,
            ends_the_trying=_the_gate_would_end_it_at(
                candidate, action, circumstances,
                dated_by_the_alert=dated_by_the_alert,
                readings_cover_the_incident=readings_cover_the_incident
            )
        )
        for candidate, action in proposals
    ]


def _the_gate_would_end_it_at(candidate: Hypothesis,
                              action: Action | None,
                              circumstances: Circumstances | None,
                              *,
                              dated_by_the_alert: bool,
                              readings_cover_the_incident: bool) -> bool:
    """Whether the gate, handed this candidate and this action, would end the
    trying.

    Whether the action is admitted, and how often it was taken already, are the
    gate's alone and not asked here. An action it would turn away for either
    does not end the trying, but is answered here as though it did, where nothing
    could confirm it. That errs towards leaving an order alone: it can keep a
    candidate in its place, and never put one out of reach.
    """
    if action is None:
        return why_nothing_was_proposed(candidate, circumstances) in THE_MODE_HAS_NO_MITIGATION

    return nothing_could_confirm(action.action_type,
                                 dated_by_the_alert=dated_by_the_alert,
                                 readings_cover_the_incident=readings_cover_the_incident)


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

    Matched on the action rather than on the candidate's own subject, which is
    what it used to be. The two are alike for a flag - what the model blames is
    the flag's name, and the action is addressed to that same name - and
    unalike for anything addressed to a service, where the candidate holds
    prose about the symptom. A restart already tried therefore disqualified
    nothing, and the gate's cap was the only thing standing between the walk
    and restarting the same service once per candidate.

    A third thing disqualifies one, and it is the only one that is not about the
    candidate at all: the platform its action would act through is not answering.
    Five of the seven generic mitigations reach the estate through the deployment
    platform, so a platform that failed one of them has failed every candidate
    that needs it - and trying the next of them buys a second failure and a
    verification window. What it does not do is end the walk: the flag revert
    acts through something else, and an incident whose next candidate is one is
    still an incident Argus can mitigate.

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
