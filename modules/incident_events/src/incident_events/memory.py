"""What earlier incidents told this one, and what this one left for the
next: the incidents recalled, the candidates they reordered, and the record
kept or not kept.

Internal to `incident_events`, which re-exports what a caller outside the
package names.
"""

from __future__ import annotations

from typing import ClassVar, Literal

from mitigation_contract import ActionIdentity, ActionType, WhatWasTried
from pydantic import BaseModel, Field

from incident_events.event import Event


class RecalledIncident(BaseModel):
    """An earlier incident memory found, and what it had tried when it was
    read.

    What it tried rather than what it was about: a recall that names an
    incident and says nothing of it sends a reader off to look it up, and the
    thing they would find there - an action, and whether it helped - is what
    this incident can use.

    `tried` may be empty in the type. A record is filed only for an incident
    that tried something, but the line saying a recall is read back from rows
    wherever a timeline is rendered, and a row is no place to find that rule
    broken.
    """

    incident_id: str
    tried: list[WhatWasTried]


class SimilarIncidentsRecalled(Event):
    """Memory was searched for incidents like this one, and these were found.

    The search rather than what came of it, and the two are different facts. A
    reordering is visible only where a round offered a candidate to move something
    behind, and how many candidates a round offers is the model's to decide - so a
    timeline whose only account of memory is `CandidatesReordered` says nothing at
    all about the walks where memory was read, found something, and had nowhere to
    move it. This is the line that says it was read.

    Nearest first, as the search returned them, because the order is the only
    thing here a reader could act on: the incident at the front is the one whose
    record most resembles this one, and a set would throw that away.

    Every match rather than one, which is the opposite of the choice
    `CandidatesReordered` makes, and for a reason that survives both: that line
    names the record a walk *acted on*, where this one accounts for what was
    available to act on. A reader asking why a candidate was spared wants one
    incident; a reader asking whether memory had anything to say wants all of
    them.

    Silent on an empty search, for the reason a reordering that moved nothing is
    silent: a line on every walk saying memory held nothing is a timeline nobody
    reads.
    """

    kind: Literal["similar-incidents-recalled"] = "similar-incidents-recalled"
    # What earlier incidents tried, which may rule a candidate out.
    MAY_RULE_OUT: ClassVar[bool] = True
    # Each incident with what it had tried when the walk read it. Not a copy of
    # the record to go stale when it is written to again: it is what this walk
    # was shown, which no later write changes. And it is the part a reader can
    # use - an id alone sends them to look the incident up, and what they would
    # find there is an action and whether it helped.
    #
    # At least one, in the type rather than in the caller that publishes this. The
    # silence on an empty search is a decision one publisher makes, and a row is
    # read back by everything that renders a timeline - which reads the nearest
    # incident off the front of this list, and would raise on a page and in a
    # postmortem a long way from whoever wrote the row.
    recalled: list[RecalledIncident] = Field(min_length=1)


class CandidatesReordered(Event):
    """Long-term memory moved this incident's candidates, and what moved them.

    Written only where the order actually changed. A walk that tried its
    second-best candidate first, with nothing saying why, is a walk a human
    reading the incident back cannot account for - and a walk that said so on
    every incident would be a timeline nobody reads.

    One past incident rather than all of them that matched. This line is read
    during an incident, and "because of these four" is a list nobody scanning a
    timeline follows.
    """

    kind: Literal["candidates-reordered"] = "candidates-reordered"
    # The order the candidates are tried in, which rules nothing out.
    MAY_RULE_OUT: ClassVar[bool] = False
    # The action that was tried before, not the candidate that would take it
    # again. Both halves, because the subject alone does not say what was done
    # to it: "moved checkout down the list" is true of a service somebody
    # restarted and of a flag somebody reverted, and a reader cannot tell from
    # the line which experiment this incident is being spared.
    action_type: ActionType
    subject: str
    on_the_strength_of: str


class IncidentRemembered(Event):
    """What was filed about this incident for the next one to read.

    The actions rather than the record. What a later walk gets from this is
    which things were done and how each turned out, and the description the
    record is found by is a fact about searching rather than about the incident.

    Each as its identity rather than as the subject it acted on, because the
    subject alone is half of what was filed: "filed what was tried: io-shop"
    says nothing about whether io-shop was a service somebody restarted or a
    flag somebody reverted, and a reader cannot tell one incident's record
    from the other's. It is the same halving `CandidatesReordered` carries the
    kind to avoid.

    Its own event rather than a clause on the postmortem's, because the two are
    written by different steps for different readers: one is a document a person
    opens, and this is a row nobody reads until an incident like this one
    happens again.
    """

    kind: Literal["incident-remembered"] = "incident-remembered"
    # That the incident was filed for later ones, which rules nothing out -
    # left "may" as before, since False would change which rule-outs are dropped.
    MAY_RULE_OUT: ClassVar[bool] = True
    tried: list[ActionIdentity]


class RememberingFailed(Event):
    """The incident ended and nothing was filed about what was tried.

    Costs this incident nothing - it is over - and costs the next one an
    advantage, which is exactly why it is said out loud. Silence here is
    indistinguishable from an incident that had nothing worth filing, and the
    two call for different things from whoever reads it.
    """

    kind: Literal["remembering-failed"] = "remembering-failed"
    # That filing the incident failed, which rules nothing out -
    # left "may" as before, since False would change which rule-outs are dropped.
    MAY_RULE_OUT: ClassVar[bool] = True
    refusal: str
