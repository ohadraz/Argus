"""What an earlier incident tried, as a later one is told it.

A contract because two parties name it: long-term memory files it and reads it
back, and the walk says it on the line that reports a recall - what the earlier
incident did is the one thing about it a reader of this one can act on.
"""

from __future__ import annotations

from pydantic import BaseModel

from mitigation_contract.action import ActionIdentity, Verdict
from mitigation_contract.experiment import Experiment, an_experiment


class WhatWasTried(BaseModel):
    """One action Argus took, and what taking it turned out to be worth.

    The action's identity rather than the subject alone, because the subject
    alone is only half of what was done. A flag reverted and a service
    restarted are different experiments, and a later incident told that
    "checkout" was tried and did not help learns nothing it can act on - it
    has to know which thing was done to it.

    `took_away` is the revision a rollback undid: `None` for every other kind, and
    for a rollback nobody recorded it of, as in a record kept before this was.
    `switched_on` is the same of a flag's revert: whether it left the flag on or off,
    since one that did not help says nothing of switching the flag the other way. What
    a later walk is compared against is all of it together (`experiment`): it asks
    what it would do about a candidate and matches the answer here.

    Only a reached verdict is expressible here. `Verdict` also spells the two
    ways no verdict was reached - an action that could not be performed, and one
    abandoned mid-measurement - and a record carrying either would say a subject
    was tried and failed when it was never tested. What is dropped is dropped
    when the record is composed, so nothing downstream has to remember the
    distinction.
    """

    identity: ActionIdentity
    verdict: Verdict
    took_away: str | None = None
    switched_on: bool | None = None

    @property
    def experiment(self) -> Experiment | None:
        """What this was, to be compared with what another incident ran or would run -
        `None` for a rollback of no recorded revision and for a revert of no recorded
        direction, which nobody can say is the same as another."""
        return an_experiment(self.identity, took_away=self.took_away,
                             switched_on=self.switched_on)
