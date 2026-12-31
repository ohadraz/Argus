"""What the Mitigator asks of the two tiers: a port for each read and for the writes.

Nothing here imports a tier: what the worker's root puts in each is said below. The two
histories of what was changed have theirs beside the reads that use them
(`recent_changes.py`), and whether a change has reached the service is not a tier's to
say (`arriving.py`)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Protocol

from evidence_contract import AlertRuleStanding, MetricBucket, RolloutProgress
from mitigation_contract import (
    CacheEntriesDiscarded,
    ChangeFound,
    ChangeKind,
    FlagUndo,
    Made,
    NotMade,
    Planned,
    PlatformChangeKind,
    PlatformUndo,
    PutBack,
    RestartedService,
    UndoDescriptor,
)
from pydantic import BaseModel

# The service's own account of itself, and the ways to change what it does.
# `Protocol` rather than a `Callable` alias throughout, because a test stands
# each in with `create_autospec`. A composition root binds each read to the
# tier's own method for it - `ReadTier.get_alert_rule` satisfies `RuleReader` -
# and hands over the write tier itself, which is a `PerformingWrites` and a
# `PuttingBack` as it stands, so nothing sits between the two to re-spell a call.


class MetricsFetcher(Protocol):
    """One service's metrics, read for the rule that paged.

    The rule rather than the series it watches: what that series is called in
    the metrics backend's own language is the read tier's to work out, and
    nothing on this side of the port speaks it. `None` for an alert naming no
    rule, which is read for the five fixed series alone.

    Unanchored deliberately. The verdict asks whether the minutes since the
    action sit at the service's baseline, and the baseline is the incident's
    own quiet stretch - a window narrowed to post-action minutes alone would
    have no departure to contrast with. Keyword-only, because the read tier's
    own call takes the alert's time and a window beside it, all the same type: a
    positional seam would type-check against it and send the rule as the
    alert's time.
    """

    def __call__(self, *, service: str, rule: str | None) -> list[MetricBucket]: ...


class RuleReader(Protocol):
    """Where an alert rule stands, by the reference the alert carried.

    What an action on an incident paged by a series alert is judged by: the
    rule defines what is acceptable for the service. `service` is the one the
    incident is on: a rule may watch several, and what its series measures is said
    of a service.
    """

    def __call__(self, rule: str, /, *, service: str) -> AlertRuleStanding: ...


class PlansAndMakes(Protocol):
    """A change planned, and made from its plan: what performing an action asks,
    and what putting a flag back asks alike.

    Each call takes the kind's row first, `its`, and the row carries the types:
    what the plan is asked for with, and the record the plan, the write and the
    way back all hold. So a plan of one kind handed to another's write, or a pin
    to a card asked for with no card, is a type error.
    """

    def plan[Asked: BaseModel, Record: UndoDescriptor](
        self, its: ChangeKind[Asked, Record], asked: Asked, /
    ) -> Planned[Record]:
        """Works a change out before it is claimed, and changes nothing.

        `asked` is all the caller holds of it. The rest - the revision to return
        to, the count or the floor to ask for, the state a flag is in - is the
        tier's to read, through credentials only it has, so naming it here would
        be this layer asserting a fact about live state it cannot see. Refused as
        spent where there is nothing left of the change to make.
        """
        ...

    def make[Asked: BaseModel, Record: UndoDescriptor](
        self, its: ChangeKind[Asked, Record], planned: Planned[Record], /
    ) -> Record:
        """Makes the change its plan worked out, and answers with the record that
        puts it back.

        Handed the plan the claim carries, because the write compares the estate
        with it before it changes anything, and refuses where somebody else has
        changed the thing since. The record is the write's own, and can differ
        from the plan's where an autoscaler moved a count between the two. A
        change to the deployment platform records *two* things, since a platform
        reconciling the application itself would put it straight back: the kind's
        own prior state, and that the reconciliation was suspended for it.
        """
        ...


class PerformingWrites(PlansAndMakes, Protocol):
    """What performing a mitigation asks of the write tier, and what a walk
    resumed after its worker died asks about one an earlier worker performed.

    Named for the role and not for the tier. A tier-shaped name would invite in
    whether somebody else changed a flag, and the put-backs with it - and those
    belong to putting a change back rather than to making one, which is a
    different moment with a different caller. `PuttingBack` holds the second, and
    the tier is both.

    The plans are here, though each is a read, because a plan is asked of the
    tier that writes from it: it is what that write compares the estate with,
    read through the same port the compare reads through. The two reads of a
    change already claimed are here for the same reason: each is its write's own
    "made" rule, asked without the write.
    """

    def is_there(self) -> None:
        """Raises `WriteTierUnreachable` where the tier is not there to be asked,
        and asks nothing of the estate: what an action with nothing to plan asks
        before it is claimed."""
        ...

    def was_made[Asked: BaseModel, Record: UndoDescriptor](
        self, its: ChangeKind[Asked, Record], planned: Planned[Record], /
    ) -> Made[Record] | NotMade[Record]:
        """Whether the change a claim planned was made: made, or not made,
        carrying what of the claim's is out there all the same. Refuses where the
        write would. A read."""
        ...

    def still_argus_s[Asked: BaseModel, Record: PlatformUndo, Answer: PutBack](
        self, its: PlatformChangeKind[Asked, Record, Answer], record: Record, /
    ) -> ChangeFound:
        """Whether a change Argus made to the deployment platform is still as
        Argus left it - the put-back's own check, asked on its own, under the
        claim the call is made for. A read.

        Of the platform's kinds alone. A flag's is asked with its plan beside the
        record (`flag_still_argus_s`), so a flag handed here is a type error.
        """
        ...

    def flag_still_argus_s(self, planned: Planned[FlagUndo], descriptor: FlagUndo, /
                           ) -> ChangeFound:
        """Whether a flag change Argus made is still as Argus left it, over the
        provider's history since the claim's plan.

        Handed the plan beside the change, because the history is read from the
        plan's own read, as the write reads it. A read.
        """
        ...

    def restart_service(self, service: str, /) -> RestartedService:
        """Brings a service back under a new process.

        It answers with what came up rather than with nothing, because a restart
        that was accepted and never happened is indistinguishable from the
        symptoms alone. No undo descriptor, and no room for one - there is
        nothing a restart leaves behind for anybody to put back.
        """
        ...

    def discard_cache_entries(self,
                              service: str,
                              keys: Sequence[str], /) -> CacheEntriesDiscarded:
        """Throws away the copies a check found disagreeing with their records.

        Whose cache they are in, the keys, and nothing else. The keys are addresses
        rather than descriptions, and they come from the evidence that named them: a
        key's format belongs to whoever wrote the store, so nothing above this
        composes one, and a parameter that could match a key it was not given - a
        pattern, a prefix - would be a blast radius its caller could not state.

        It answers with how many of those keys existed and are now gone, which
        makes this the one write here whose own answer is evidence rather than an
        acknowledgement: a store saying how many copies it removed has stated the
        thing the incident was about. So the figure is the store's and never the
        caller's. Fewer than were named is not a failure - something else may
        already have discarded them, and an entry absent is what the incident
        needed - but it has to be reported honestly, because that figure is what
        an attempt is confirmed from and what the account of the incident reads
        out.
        """
        ...


class PuttingBack(PlansAndMakes, Protocol):
    """What putting a change back asks of the write tier.

    Apart from `PerformingWrites` because they happen at a different moment and
    for a different caller: a refuted action puts its own change back after the
    wait, and a withdrawal puts back every change an incident made, long after
    the writes that made them.

    A change to the deployment platform has a put-back of its own: two pieces of
    prior state and a platform that refuses one order of them, so the tier
    performs it as one operation. A flag is put back by being planned and set, as
    an action sets one, once nobody else is known to have changed it - three
    calls, which the flag's kind composes. All of it is the write tier's, because
    the provider serves its audit log to write credentials alone.
    """

    def put_back[Asked: BaseModel, Record: PlatformUndo, Answer: PutBack](
        self, its: PlatformChangeKind[Asked, Record, Answer], record: Record, /
    ) -> Answer:
        """Puts a deployment back the way Argus found it: both of the things the
        change changed.

        It answers with which of them it managed rather than with nothing. A
        restore that half-succeeded is not a restore, and the caller has to be
        able to say which half is still changed - "the revision is back and
        reconciliation is still suspended" is a sentence somebody can act on,
        where "it did not work" is not.
        """
        ...

    def was_flag_changed_by_others_since(self,
                                         service: str | None,
                                         flag: str,
                                         since: datetime, /) -> bool | None:
        """Whether somebody other than Argus changed a service's flag since a given moment,
        or `None` where the tier says nobody can say.

        What an undo consults before it writes: a change made after Argus's own is
        somebody's deliberate decision, and putting the flag back would replace it
        with a state nobody chose. A read that failed raises; the flag's kind
        decides what that comes to.
        """
        ...


class RolloutReader(Protocol):
    """How far a service's rollout has got, as counts.

    What an action that changes a Deployment waits on: the revision reaching
    every replica, or the replicas asked for being available. Which of the two counts
    answers is the kind's to say; this only reads them.
    """

    def __call__(self, service: str, /) -> RolloutProgress: ...
