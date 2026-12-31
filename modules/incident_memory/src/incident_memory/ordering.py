"""What memory is allowed to do to a walk, which is to change an order.

An action that was taken on a similar incident and did not help sends the
candidate that would take it again behind the others that can still be tried.
Everything else keeps the order confidence gave it, so a walk with no matching
record behaves exactly as a walk with no memory at all - which is what lets the
benchmark (§21) compare the two.

**Demoted, never removed.** A past incident is evidence about a past incident,
the same flag can break the service twice, and a walk that refused to try the
only candidate it had - on the strength of a different incident's result - would
end in an escalation it had the means to avoid. The candidates that can be tried
are the same with memory and without it; only the order differs.

Which is why nothing moves past a candidate the gate ends the trying at. The
walk goes no further than that one, so a candidate put behind it would have been
removed, whatever the list went on saying.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from mitigation_contract import Experiment, Verdict, WhatWouldBeTried

from incident_memory.records import RememberedIncident


@dataclass(frozen=True)
class Reordering:
    """The candidates in the order to try them, and what moved them.

    `on_the_strength_of` is the past incident whose record demoted something,
    and `None` where nothing moved - which is the ordinary case and the one that
    must stay silent. A walk that tried its second-best candidate first with
    nothing saying why is a walk a human reading the incident back cannot
    account for; a walk that says so on every incident is a timeline nobody
    reads.
    """

    # Handed back in the shape they arrived in, still paired with what each
    # would be answered with. The caller asked that question to put it here,
    # and asking it a second time to recover the candidates alone would be the
    # walk holding two answers it has to keep in step.
    candidates: list[WhatWouldBeTried]
    # The action that moved a candidate, beside the record that moved it. Both
    # or neither: a line saying an order changed without saying what changed
    # places is a line a reader cannot check against the list in front of them.
    #
    # The experiment rather than its subject, because the subject is what the
    # reader cannot check. "Moved checkout down the list" is true of a service
    # somebody restarted and of a flag somebody reverted, and the two are not
    # the same evidence.
    moved: Experiment | None
    on_the_strength_of: str | None


def demoting_what_was_refuted(candidates: Sequence[WhatWouldBeTried],
                              recalled: Sequence[RememberedIncident]) -> Reordering:
    """The candidates again, with anything refuted before moved back - behind
    the others it can still be tried after, and no further.

    Each candidate arrives beside the action that answers it, and it is the
    action that is matched. Asked of the candidates themselves the question was
    unanswerable: what a model calls a leak is prose, and no two incidents
    write the same prose, so a service restarted on both of them looked like
    two unrelated subjects. Asked of the action, "restarting checkout did not
    help last time" is evidence the walk can act on.

    A rollback is matched by the revision it takes away as well, since rolling
    back one deployment says nothing of another, and a flag's revert by the way it
    switches the flag; one whose revision or direction is not known, here or in the
    record, matches nothing (`Experiment`).

    A candidate that ends the trying stands where it is, refuted before or not,
    and each stretch between two of them is ordered by itself. Moving one back
    would let the walk reach what sits behind it, and moving another past it
    would put that one out of reach; either way memory would have changed what
    is tried.

    Stable on both sides of a split: candidates memory says nothing about keep
    their order among themselves, and so do the demoted ones. Demotion is
    relative, so demoting every candidate demotes none of them - and the walk
    still tries them all, which is the point.

    A candidate nothing would be done about is never demoted. There is no action
    for a record to match it against, and moving it would be moving it for a
    reason nobody could read back.
    """
    refuted_by = _what_refuted_each_action(recalled)
    reordered: list[WhatWouldBeTried] = []
    stretch: list[WhatWouldBeTried] = []

    for entry in candidates:
        if entry.ends_the_trying:
            reordered += [*_the_refuted_last(stretch, refuted_by), entry]
            stretch = []
        else:
            stretch.append(entry)

    reordered += _the_refuted_last(stretch, refuted_by)

    # The first candidate that actually moved, and below it the record that
    # moved it. One of each rather than all of them: the line this becomes is
    # read during an incident, and "because of these four" is a list a person
    # scanning a timeline does not follow. The first place the two orders differ
    # held a demoted one, since nothing else gives its place up - and it is
    # looked for by place, because a refuted candidate with nothing to move
    # behind has not moved.
    moved = next((was.experiment for was, now in zip(candidates, reordered, strict=True)
                  if was is not now), None)

    return Reordering(
        candidates=reordered,
        moved=moved,
        on_the_strength_of=refuted_by[moved] if moved is not None else None
    )


def _the_refuted_last(stretch: Sequence[WhatWouldBeTried],
                      refuted_by: Mapping[Experiment, str]) -> list[WhatWouldBeTried]:
    """These candidates with the ones refuted before behind the rest, each half
    in the order it came in."""
    return sorted(stretch, key=lambda entry: entry.experiment in refuted_by)


def _what_refuted_each_action(
    recalled: Sequence[RememberedIncident]
) -> dict[Experiment, str]:
    """Each action the nearest incident to judge it refuted, and which incident
    that was.

    The nearest, whichever way it judged: `recalled` arrives ordered by
    similarity, and the more alike incident is the better evidence. So a
    confirmation there answers for the action, and a refutation on one less
    alike demotes nothing. An incident that never took the action says nothing
    about it, however near.

    Within one incident the last attempt is the one that counts, `tried` being
    in the order they were taken: a restart that did not help and then did is a
    restart that helped.

    A refutation or a confirmation, and nothing else: those are the only
    verdicts a record can carry, because nothing else was ever a judgement about
    the action.
    """
    judged = {
        experiment: (attempt.verdict, incident.incident_id)
        # Farthest first, so that what the nearest one says is said last.
        for incident in reversed(recalled)
        for attempt in incident.tried
        if (experiment := attempt.experiment) is not None
    }

    return {
        experiment: incident_id
        for experiment, (verdict, incident_id) in judged.items()
        if verdict is Verdict.REFUTED
    }
