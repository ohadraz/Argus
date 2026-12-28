from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Final, Protocol, Self

from anomaly import the_end_of_the_onset
from core import DeclaredSettings, parse_iso, to_iso, utc_now
from core.replay import Replay, receipted
from evidence_contract import (
    AlertRuleStanding,
    ChangeEvent,
    FlagChange,
    FlagHistory,
    MetricBucket,
    RolloutProgress,
)
from mitigation_contract import (
    Action,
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
from pydantic import BaseModel, Field, model_validator

# The tiers' names for the two histories a round reads its window from: the
# write tier's flag history and the read tier's deploy history. Here beside the
# two functions that call them rather than in `receipting`, which imports this
# module - and what each receipt is filed under is the tier's call, not this
# side's window over its answer.
GET_RECENT_FLAG_CHANGES_TOOL: Final = "get_recent_flag_changes"
GET_CHANGE_EVENTS_TOOL: Final = "get_change_events"


class Arrival(StrEnum):
    """Whether the change an action made has taken effect on the service yet.

    Three answers because the wait has three ways out, and only one of them is a
    duration anybody could have picked. `ARRIVED` says the change is in force and
    the minutes from here describe it. `STILL_ARRIVING` says the platform is
    working on it, so the minutes so far describe the code being replaced and
    judging them would judge the wrong deployment. `WILL_NOT_ARRIVE` says the
    platform has stopped - a rolling update it is holding, or a Deployment it
    reports failed - so nothing is going to change by waiting longer.

    That third answer is what ends the wait before the time it is given. A rollout
    stopped part way never converges, so a loop holding only "arrived or not"
    would spend the whole of that time to say what the platform said at the
    start. A failed Deployment ends either wait; a pause ends only a rollback's,
    because the platform goes on scaling a paused Deployment.

    Whether the platform has looked at the change yet is asked first, because until
    it has, everything else it reports is of the rollout before. Then the counts: a
    rollout stopped *after* it finished has arrived, and neither state says anything
    about a change already in force on every replica. Both are states the platform
    reports, not lengths of time somebody judged, which is why they can be read here
    at all - spec §16 keeps the "has this taken too long" judgement away from the
    channel precisely because a replica count and a timestamp cannot support it.

    Not every action has anything to wait for. A flag the provider has
    acknowledged is in force on the next request, unless the deployment says its
    service holds its flags for a while; a restart answers with the new process's
    start time and so has already happened, and an autoscaler's floor is its own
    spec. Those arrive on acknowledgement, and `an_action_in_force_at_once` is what
    says so.
    """

    ARRIVED = "arrived"
    STILL_ARRIVING = "still-arriving"
    WILL_NOT_ARRIVE = "will-not-arrive"


class HasArrived(Protocol):
    """What the wait needs from whatever can say the change took effect.

    A `Protocol` rather than a `Callable` alias for the reason the other seams
    here are: a test stands one in, and a named port says what it is standing in
    for. Nothing is passed - which change is being waited on was decided when the
    action was performed, and a port that took the action again would let the two
    disagree about what is being waited for.
    """

    def __call__(self) -> Arrival: ...


def an_action_in_force_at_once() -> Arrival:
    """The arrival of a change that is in force as soon as it is acknowledged.

    A flag, a restart and an autoscaler floor are all of this kind, and for three
    different reasons that come to the same thing: a service that reads its flags
    fresh on every request has one in force as it is written, a restart is answered
    with the new process's start time so the tier that performed it has already
    waited, and an autoscaler's floor is a field on its own object rather than a
    state something has to converge on. A flag is of this kind only where
    `mitigation_flag_in_force_after_seconds` is nothing, which it is unless a
    deployment says otherwise.

    Named rather than written as a lambda at each call site, because "this action
    has nothing to wait for" is a claim about the action and deserves somewhere a
    reader can find the argument for it.
    """
    return Arrival.ARRIVED


# The flag history asked from a moment the caller says, rather than one
# configuration says: `fetch_recent_flag_changes` works the start out from the
# lookback and, where one was stated, the onset.
class FlagChangesSince(Protocol):
    def __call__(self, since: str) -> list[FlagChange]: ...


class DeploymentsBetween(Protocol):
    """What Mitigation needs from whatever reads a service's deploy history.

    A window rather than a moment, unlike the flag history above, because that
    is how the platform is asked: a history entry belongs to an application, and
    the read tier answers for a span of it. `excluding_argus_s_own` leaves out
    the deployments the platform says Argus started, which only its adapter can
    tell.
    """

    def __call__(self,
                 *,
                 service: str,
                 window_start: str,
                 window_end: str,
                 excluding_argus_s_own: bool) -> list[ChangeEvent]: ...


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

        Of the platform's four alone. A flag's is asked with its plan beside the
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

    def discard_cache_entries(self, keys: Sequence[str], /) -> CacheEntriesDiscarded:
        """Throws away the copies a check found disagreeing with their records.

        The keys and nothing else. They are addresses rather than descriptions,
        and they come from the evidence that named them: a key's format belongs
        to whoever wrote the store, so nothing above this composes one, and a
        parameter that could match a key it was not given - a pattern, a prefix,
        a service - would be a blast radius its caller could not state.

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
    calls, which the flag's kind composes, each with a receipt of its own. All of
    it is the write tier's, because the provider serves its audit log to write
    credentials alone.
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

    def was_flag_changed_by_others_since(self, flag: str, since: datetime, /) -> bool | None:
        """Whether somebody other than Argus changed a flag since a given moment,
        or `None` where the tier says nobody can say.

        What an undo consults before it writes: a change made after Argus's own is
        somebody's deliberate decision, and putting the flag back would replace it
        with a state nobody chose. A read that failed raises; the flag's kind
        decides what that comes to.
        """
        ...


# The longest Mitigation stands by with nothing measured: a change still
# arriving, a read tier not answering. Named because two settings are stated in
# terms of it - the wait itself, and the lease a stopped worker's run sits
# unwalked for (`orchestrator.worker.RunSettings`).
VERIFICATION_TIMEOUT_SECONDS: Final = 180.0


Clock = Callable[[], datetime]
Sleeper = Callable[[float], None]


class MitigationSettings(DeclaredSettings):
    """How Mitigation behaves against the provider and the service.

    How far back a window of recent changes reaches, how long it waits while
    nothing has been measured, and how often it may act on one subject. Not how
    long the service is watched for: that is measured off the window the service
    answers with - plus `metrics_reporting_lag_minutes`, how long after a minute
    ends the metrics source reports it, without which the wait ends before the
    minute that decides it can be read.

    Declared here because Mitigation is the reader the lag matters most to, and
    the worker - the one process that reads any of these - installs this
    package. The postmortem dates a recovery by the same lag, and is handed it
    by the worker's root rather than declaring it again.

    Not whose a change was. The platform's and the provider's adapters say so on
    each change, since only they know the name Argus goes by there.
    """

    # How far back Mitigation looks for the flag change or the deployment an
    # incident is about - one span for both histories, so that which change is
    # undone never depends on which of them reached further. Far shorter than
    # `change_lookback_minutes`, and deliberately so: that one asks "how far back
    # may a cause plausibly lie" for an investigation, where this asks "what did
    # someone just change" about an incident happening now. Widening it makes an
    # ambiguous environment - two flags changed, so no action - the common case
    # rather than the exception.
    mitigation_change_lookback_minutes: int = Field(default=60, gt=0)

    # How long Mitigation waits while nothing has been measured - a change still
    # arriving, a read tier that will not answer. It is not how long the service
    # is watched for: that is measured off the window the service answers with
    # (§16), because how many clear minutes a recovery has to show is a fact
    # about the incident and a flapping service needs more of them than any
    # figure anybody would pick. What is left here is the stretch with no window
    # to measure anything from, where a configured bound is the only bound there
    # is. Long enough to cover a rolling update reaching every replica.
    mitigation_verification_timeout_seconds: float = Field(
        default=VERIFICATION_TIMEOUT_SECONDS, gt=0.0
    )

    # How often one incident may apply one kind of mitigation to one subject.
    # The control a repeatable mitigation needs: a restart can be taken again
    # and again, each one buying a few minutes, and a restart loop is the
    # failure mode operators actually guard against. One by default, and low on
    # purpose - a second attempt on a subject the first did not fix is a
    # hypothesis the evidence has already answered, and the walk has other
    # candidates to spend its time on.
    mitigation_attempts_per_subject: int = Field(default=1, gt=0)

    # How long after a flag is written it is in force on the service. Nothing for a
    # service that reads its flags on every request; for one that holds what it read,
    # as long as it holds it. The minutes in between are served under the old value,
    # so a verdict read off them would put a right revert back.
    mitigation_flag_in_force_after_seconds: float = Field(default=0.0, ge=0.0)

    # How many minutes after a minute ends the metrics source reports it. One for
    # a real Prometheus, which answers a minute once it is over; mitigation's
    # recovery wait is extended by it, or the wait ends before the minute that
    # decides it can be read. Zero where the source also reports the minute in
    # progress, as the Target Environment's stand-in does by default.
    metrics_reporting_lag_minutes: int = Field(default=1, ge=0)

    @model_validator(mode="after")
    def _a_flag_is_in_force_within_the_wait(self) -> Self:
        """Refuses a flag that takes longer than a change is waited for: every
        revert would be handed to a person as one that never arrived."""
        if (self.mitigation_flag_in_force_after_seconds
                > self.mitigation_verification_timeout_seconds):
            raise ValueError(
                f"mitigation_flag_in_force_after_seconds "
                f"({self.mitigation_flag_in_force_after_seconds:g}) must be no longer than "
                f"mitigation_verification_timeout_seconds "
                f"({self.mitigation_verification_timeout_seconds:g}), which is how long a "
                f"change is waited for"
            )

        return self


class ArrivalFor(Protocol):
    """Which arrival a given action has to wait for.

    A seam of its own because the choice depends on the action and the binding
    does not: a walk binds this once over its read tier, and the kind is only
    known when an action is taken. Handed the incident's receipts, because the
    arrival it chooses may read the platform - a rollout's progress - and only
    the choosing knows it is a read.
    """

    def __call__(self, action: Action, /, *, replay: Replay) -> HasArrived: ...


class RolloutReader(Protocol):
    """How far a service's rollout has got, as counts.

    What an action that changes a Deployment waits on: the revision reaching
    every replica, or the replicas asked for being available. Which of the two counts
    answers is the kind's to say; this only reads them.
    """

    def __call__(self, service: str, /) -> RolloutProgress: ...


def fetch_recent_flag_changes(
    settings: MitigationSettings,
    fetch: FlagChangesSince,
    now: Clock = utc_now,
    *,
    onset: datetime | None,
    replay: Replay
) -> FlagHistory:
    """The flag toggles recorded over the configured lookback, oldest first -
    excluding the ones Argus itself made - and the window they were read over.

    The window is the one the changes were kept from, its end computed once and
    used for the question and the cut alike, so that what is said of the read
    is exactly what the list covers.

    A named function rather than `get_recent_flag_changes` passed directly,
    because the Mitigator needs exactly one of that tool's calling shapes - a
    window ending now - and a seam is only useful if a test can spec against
    the shape the caller actually uses. Deciding the window here also keeps
    `propose_action` free of both configuration and I/O.

    `fetch` is not defaulted. It is the provider reached over a connection
    somebody opened, and a default would be this module deciding where that
    provider is - which belongs to whoever started the process. The clock still
    is: a clock is not an address.

    Argus's own changes are dropped here rather than by the caller, because
    every caller wants the same thing: what somebody *else* did. Once Argus can
    act more than once on an incident, its own revert lands in this window, and
    a window carrying it makes the unambiguous case - one flag changed, so that
    is the one to revert - report two flags and refuse to act. Whose a change
    was is the provider's adapter's to say (`FlagChange.made_by_argus`); a
    change nobody can say of is kept, because the costly mistake is discarding a
    human's change - the real evidence - rather than keeping one of Argus's.

    `onset` moves the window back to end where the incident began, and is `None`
    for almost every incident. Ending it at the present asks what somebody
    *just* changed, which is the right question about an incident happening now
    and the wrong one about an incident a check found long afterwards: there the
    flag moved a week ago, a window ending now does not reach it, and the Mitigator
    proposes nothing about a flag that is still on.

    Anchored rather than widened, and the difference matters. The lookback is
    short on purpose - a wide window makes "two flags changed, so no action" the
    common case - so it keeps its lookback and ends with the onset. The upper bound
    is applied here because the provider is asked from a moment and answers to
    the present: without it, a window anchored a week back carries a week. What
    it drops is changes made after the incident began, which did not cause it,
    and that is the rule the Investigator's own default window already applies:
    it ends with the onset (`the_end_of_the_onset`), so a flag switched on a
    few seconds into the minute it broke is read by both.

    `replay` is the incident's receipts: the tier's call files one under its own
    name for each answer it returns (spec §4 principle 6). The receipt is of the
    tier's answer, before this side's window is cut from it, and a read that
    raised files nothing.
    """
    fetch = receipted(replay, GET_RECENT_FLAG_CHANGES_TOOL, fetch)

    lookback = timedelta(minutes=settings.mitigation_change_lookback_minutes)
    anchored_at = onset if onset is not None else now()
    window_starts_at = anchored_at - lookback
    window_ends_at = the_end_of_the_onset(onset) if onset is not None else anchored_at

    changes = fetch(since=to_iso(window_starts_at))

    return FlagHistory(
        changes=[change for change in changes
                 if change.made_by_argus is not True
                 and parse_iso(change.occurred_at) <= window_ends_at],
        since=window_starts_at,
        until=window_ends_at
    )


def fetch_recent_deployments(
    settings: MitigationSettings,
    fetch: DeploymentsBetween,
    service: str,
    now: Clock = utc_now,
    *,
    onset: datetime | None,
    replay: Replay
) -> list[ChangeEvent]:
    """The deployments of `service` recorded over the configured lookback,
    oldest first.

    The flag history's window, asked of the other change a service has: the
    same lookback, ending in the same place - with the onset where the alert stated
    one, now where it did not. Not a lookback of its own, because the question
    is the same one: what somebody changed just before this began. A mode that
    names the damage rather than the change is answered by undoing whichever of
    the two the record holds there, and the two records have to be read over
    one span or the answer depends on which of them reached further.

    Argus's own rollbacks are dropped, as its flag reverts are and for the same
    reason: where no onset was stated the window ends now, and a round after
    Argus rolled back would read its rollback as the newest deployment - and
    propose rolling that back. Which deployments are Argus's is the platform's
    adapter's to say - it knows the account Argus signs in as - so the read tier
    is asked to leave them out rather than told what Argus is called.

    `replay` keeps the incident's receipt of the tier's call, as the flag
    history's does.
    """
    fetch = receipted(replay, GET_CHANGE_EVENTS_TOOL, fetch)

    lookback = timedelta(minutes=settings.mitigation_change_lookback_minutes)
    anchored_at = onset if onset is not None else now()
    window_ends_at = the_end_of_the_onset(onset) if onset is not None else anchored_at

    return fetch(
        service=service,
        window_start=to_iso(anchored_at - lookback),
        window_end=to_iso(window_ends_at),
        excluding_argus_s_own=True
    )
