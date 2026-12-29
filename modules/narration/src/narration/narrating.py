"""An incident's recorded account, shaped into the lines a reader follows.

Every event becomes exactly one line. Nothing here decides what an event meant,
groups two of them into a conclusion, or drops one it finds uninteresting - the
moment this module had an opinion about the investigation, the page would be a
second investigator.

Two exceptions, and both are counting rather than judging: candidates formed in
one breath are gathered onto one line, because an investigation ranks them
against one another and split apart they read as separate findings; and
identical looks at a service that has not recovered are counted rather than
repeated, because a dozen rows saying one unchanged thing push everything else
off the screen.

What is said of an event is said by the module of its context, under the name
`incident_events` keeps that context's events by; the line it becomes is laid
out in `laying_out`.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final, assert_never

from incident_events import (
    FixAttempted,
    HypothesisFormed,
    IncidentEvent,
    RecoveryChecked,
    stored_kind_of,
)

from narration.candidates import a_candidate_line, how_many_candidates
from narration.conversation import ConversationEvent, said_of_conversation
from narration.fix import said_of_fix_attempted
from narration.investigation import InvestigationEvent, said_of_investigation
from narration.laying_out import the_line
from narration.lifecycle import LifecycleEvent, said_of_lifecycle
from narration.lines import NarrationLine, Said
from narration.memory import MemoryEvent, said_of_memory
from narration.mitigation import MitigationEvent, said_of_mitigation
from narration.write_up import WriteUpEvent, said_of_write_up

_HYPOTHESIS_FORMED: Final[str] = stored_kind_of(HypothesisFormed)
_RECOVERY_CHECKED: Final[str] = stored_kind_of(RecoveryChecked)


def build_narration(events: Sequence[IncidentEvent]) -> list[NarrationLine]:
    """Shapes an incident's recorded account into the lines a reader follows.

    The order is the one the events were published in, kept rather than
    re-imposed: the account is a sequence, and a view that sorted it again
    would be telling a different story from the one that happened.

    Every event becomes exactly one line. Nothing here decides what an event
    meant, groups two of them into a conclusion, or drops one it finds
    uninteresting - the moment this function had an opinion about the
    investigation, the page would be a second investigator.
    """
    narration: list[NarrationLine] = []

    for event in events:
        if isinstance(event, HypothesisFormed) and _still_the_same_finding(narration):
            narration[-1] = _also_carrying(narration[-1], event)
            continue

        line = a_narration_line(event)

        if _says_the_same_as_the_last_look(line, narration):
            narration[-1] = _looked_again(narration[-1], event)
            continue

        narration.append(line)

    return narration


def each_wait_told_once(narration: list[NarrationLine]) -> list[NarrationLine]:
    """The narration with every wait for recovery told by its last look alone.

    For a destination that numbers the walk's lines. How many looks a wait
    took, and which of them a person's message fell between, is a matter of
    timing - so told look by look, one walk numbers differently from one run to
    the next. The last look is the one that says what the wait came to; the
    looks before it said only that it had not yet, and are told by no line.

    A wait is the run of looks with no other line of the walk's between them.
    A line outside the walk stays where it fell and ends no wait.
    """
    return [line for position, line in enumerate(narration)
            if not (line.kind == _RECOVERY_CHECKED
                    and _the_walk_looks_again(narration[position + 1:]))]


def a_narration_line(event: IncidentEvent) -> NarrationLine:
    """One event, said in words, by somebody."""
    return the_line(event, _said_of(event))


def _said_of(event: IncidentEvent) -> Said:
    """What the event's own context says of it.

    By type, and each context a `match` over its own events, rather than a
    lookup keyed on `kind`, so a new event type that nobody wrote a line for is
    a type error rather than a line that silently reads "unknown".
    """
    if isinstance(event, LifecycleEvent):
        return said_of_lifecycle(event)

    if isinstance(event, InvestigationEvent):
        return said_of_investigation(event)

    if isinstance(event, MitigationEvent):
        return said_of_mitigation(event)

    if isinstance(event, FixAttempted):
        return said_of_fix_attempted(event)

    if isinstance(event, WriteUpEvent):
        return said_of_write_up(event)

    if isinstance(event, MemoryEvent):
        return said_of_memory(event)

    if isinstance(event, ConversationEvent):
        return said_of_conversation(event)

    assert_never(event)


def _still_the_same_finding(narration: list[NarrationLine]) -> bool:
    """Whether the line just written is the candidates this one belongs with.

    Consecutive only. Two candidates with something in between were formed in
    two different rounds of the walk - the second after the first was tried and
    refuted - and folding those together would say the investigation had known
    both at once.
    """
    return bool(narration) and narration[-1].kind == _HYPOTHESIS_FORMED


def _says_the_same_as_the_last_look(line: NarrationLine,
                                    narration: list[NarrationLine]) -> bool:
    """Whether this look at the service found what the one before it found.

    The wait re-reads every few seconds and, until the moment it recovers, has
    the same thing to say each time. A dozen identical rows push everything
    else off the screen to report one unchanged fact.
    """
    return (
        line.kind == _RECOVERY_CHECKED
        and bool(narration)
        and narration[-1].kind == _RECOVERY_CHECKED
        and narration[-1].text == line.text
    )


def _the_walk_looks_again(after: list[NarrationLine]) -> bool:
    """Whether the walk's next line, whatever lies outside the walk before it,
    is another look."""
    following = next((line for line in after if not line.outside_the_walk), None)

    return following is not None and following.kind == _RECOVERY_CHECKED


def _looked_again(line: NarrationLine, event: IncidentEvent) -> NarrationLine:
    """One more identical look, counted rather than repeated.

    The count is kept because it is the sign of life: "looked six times" says
    Argus is waiting and working, where a single unrepeated line at the bottom
    of a still page reads as one that has stopped.
    """
    return line.model_copy(update={"repeated": line.repeated + 1,
                                   "tells": [*line.tells, event.id]})


def _also_carrying(line: NarrationLine, event: HypothesisFormed) -> NarrationLine:
    """The candidates line, with one more candidate on it."""
    candidates = [*line.candidates, a_candidate_line(event)]

    return line.model_copy(update={
        "candidates": candidates,
        "text": how_many_candidates(len(candidates)),
        "tells": [*line.tells, event.id]
    })


def said_in_full(line: NarrationLine) -> str:
    """One line as a single sentence, for a destination with no page around it.

    A page shows a line's move as two struck-through and picked-out states and
    lays its candidates out beneath it; a document or a message has only the
    sentence, so both are said in words there - or the line ends on "moved"
    and on a colon promising a list that never comes.
    """
    said = line.text.rstrip()

    if line.moved_to:
        said = f"{said} from {line.moved_from} to {line.moved_to}"

    if line.candidates:
        said = f"{said} " + "; ".join(candidate.summary for candidate in line.candidates)

    return said
