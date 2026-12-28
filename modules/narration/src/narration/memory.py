"""What is said of incident memory: the earlier incidents recalled, the
candidates they reordered, and the record filed or not filed.
"""

from __future__ import annotations

from typing import assert_never

from incident_events import (
    CandidatesReordered,
    IncidentRemembered,
    RecalledIncident,
    RememberingFailed,
    SimilarIncidentsRecalled,
)
from mitigation_contract import what_the_action_does

from narration.lines import Said
from narration.voices import ARGUS

# This context's events, by which `narrating` hands one here.
MemoryEvent = (
    SimilarIncidentsRecalled
    | CandidatesReordered
    | IncidentRemembered
    | RememberingFailed
)


def said_of_memory(event: MemoryEvent) -> Said:
    """What is said of one event of this context, and by whom."""
    match event:
        case SimilarIncidentsRecalled():
            return _said_of_similar_incidents_recalled(event)
        case CandidatesReordered():
            return _said_of_candidates_reordered(event)
        case IncidentRemembered():
            return _said_of_incident_remembered(event)
        case RememberingFailed():
            return _said_of_remembering_failed(event)
        case _:
            assert_never(event)


def _said_of_similar_incidents_recalled(event: SimilarIncidentsRecalled) -> Said:
    who = ARGUS
    # How many, marked, rather than the ids. The count is what a reader
    # scanning a timeline can act on - whether memory had anything to say
    # about this incident at all - and a row of identifiers is a lookup
    # nobody performs mid-incident. The closest one is named in the
    # sentence, because it is the record the line after this may move a
    # candidate on the strength of.
    #
    # Named as the closest match rather than as the head of an order. One
    # match is the ordinary case, and "nearest first" is a claim about a
    # sequence that a single incident does not have.
    #
    # With what the closest one tried and what came of each, because
    # that is what a reader can use: an id alone sends them to look it
    # up, and an action this incident is about to take again, refuted
    # there, is a recurrence - the evidence that bears most on whether
    # the cause it answers is the cause at all. Said in the words the
    # line that filed it used, so the two read as one fact.
    found = len(event.recalled)
    closest = event.recalled[0]
    emphasis = f"{found} earlier incident{'s' if found != 1 else ''}"
    text = (
        f"Found {emphasis} like this one in memory, the closest match "
        f"being incident {closest.incident_id}{_what_it_tried(closest)}"
    )

    return Said(who=who, text=text, emphasis=emphasis)


def _said_of_candidates_reordered(event: CandidatesReordered) -> Said:
    who = ARGUS
    # The action, because what moved the candidate is that this action
    # was taken before and did not help - and the subject alone leaves
    # a reader unable to tell which experiment is being skipped. The
    # past incident is in the sentence rather than marked: it is where
    # the reason lives, not what the line is about.
    emphasis = what_the_action_does(event.action_type, event.subject)
    text = (
        f"Moved {emphasis} down the list - it was tried on incident "
        f"{event.on_the_strength_of} and refuted there"
    )

    return Said(who=who, text=text, emphasis=emphasis)


def _said_of_incident_remembered(event: IncidentRemembered) -> Said:
    who = ARGUS
    # The actions, because they are the whole content of what was
    # filed: a later incident reads this record to find out what was
    # done here, and the description it was found by is a fact about
    # searching rather than about the incident.
    #
    # Said the way `CandidatesReordered` says one, because the two
    # lines are about the same thing a record away from each other -
    # what this incident filed, and what a later one was spared.
    emphasis = ", ".join(
        what_the_action_does(identity.action_type, identity.subject)
        for identity in event.tried
    )
    text = f"Filed what was tried on this incident: {emphasis}"

    return Said(who=who, text=text, emphasis=emphasis)


def _said_of_remembering_failed(event: RememberingFailed) -> Said:
    who = ARGUS
    # The reason is set apart for the reason a refused message sets one
    # apart: a store that is down and a store nobody configured are
    # fixed by different people, and neither is fixed by knowing that
    # something failed.
    emphasis = event.refusal
    text = f"Could not file what was tried - {emphasis}"

    return Said(who=who, text=text, emphasis=emphasis)


def _what_it_tried(recalled: RecalledIncident) -> str:
    """What an incident memory found tried, and what each came to - ", which
    tried reverting checkout (refuted)" - or nothing where it tried nothing.

    Each action as `what_the_action_does` says it, the gerund the line filing
    it used; each verdict as the record has it, which is only ever one that was
    reached."""
    if not recalled.tried:
        return ""

    said = ", ".join(
        f"{what_the_action_does(attempt.identity.action_type, attempt.identity.subject)} "
        f"({attempt.verdict.value})"
        for attempt in recalled.tried
    )

    return f", which tried {said}"
