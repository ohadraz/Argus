"""A candidate explanation: what Argus would actually do about it, and what
an attempt at it found out.

Named here rather than in either module that asks, because both do. The walk
asks what would be tried to skip a candidate this incident has already
answered, and long-term memory asks it to demote one an earlier incident
answered and was no better for: one question, so one type. What an attempt
found out is the Mitigator's to say and the record's to keep.
"""

from __future__ import annotations

from dataclasses import dataclass

from investigation_contract import Hypothesis
from pydantic import BaseModel

from mitigation_contract.action import ActionIdentity
from mitigation_contract.experiment import Experiment


class WhatWouldBeTried(BaseModel):
    """One candidate, beside the identity of the action that answers it.

    The pair rather than the candidate alone, because a candidate is prose and
    what it is compared against is not. `WhatWasTried` is the record of an
    action; this is the same shape before the fact, and putting the two in the
    same vocabulary is the whole reason either can be matched against the
    other. Compared as candidates, a restart was never comparable at all - the
    model's words for a leak are not the name of a service, and no two
    incidents write them the same way.

    `identity` is `None` where nothing would be done: no strategy answers the
    cause, or the one that does found nothing to act on. That is not a
    candidate that was tried before - it is one that cannot be tried now - so
    nothing matches it and nothing demotes it. The walk still offers it, and
    the gate still refuses it, which is where an unanswerable candidate has
    always been accounted for.

    `experiment` is what memory matches, and `identity` what the walk matches
    within the incident. It is `None` where the identity is, and for a rollback
    where no deployment was read: the service would be rolled back all the same,
    and from which revision nobody knows. A flag's says which way it would be switched.

    `ends_the_trying` is whether the gate would end the walk's trying at this
    candidate rather than pass on to the next, so that whatever sits behind it
    is never tried. Not the same as having no action: a candidate the evidence
    gave nothing to act on has none and the walk goes on past it, and one whose
    action nothing could confirm, or whose metrics nobody could read, has one
    and the walk stops there.

    It may be said of a candidate the gate would turn away for another reason
    and pass on from, and is never missing where the gate would end it: so an
    order may hold a candidate in its place for nothing, and never puts one out
    of reach.
    """

    candidate: Hypothesis
    identity: ActionIdentity | None
    experiment: Experiment | None
    ends_the_trying: bool


@dataclass(frozen=True)
class CandidateResult:
    """What an attempt found out about its candidate, as the candidate's own row
    keeps it: tested, with the verdict, or passed over untested, with why.

    The two together, because either alone is ambiguous: a verdict reads as an
    explanation settled and a refusal's reason as one never tried, and only
    `tested` says which."""

    tested: bool
    result: str
