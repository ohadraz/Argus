"""Rolling a deployment back through the platform (spec §7.3, §12.1).

The Argo CD adapter's rollback, the port's `rollbacks` - the write tier's third
action. Everything above the port sees an application name going in and a
record of what changed coming back.

The deployment rather than its configuration, because a revision carries the
code and the configuration it shipped with and the platform returns both
together. So one tool answers a configuration changed into a broken state and
new code that broke it alike; which of the two it was is the mode the
Investigator named, and it decides what fix remains, not what is called here.

Shaped like Argo CD's own rollback, which re-syncs the application to an entry
in its own deployment history. That is what makes this admissible as a generic
mitigation rather than an infrastructure change somebody has to approve - the
revision it applies was reviewed and ran before, so Argus is replaying
somebody's change rather than authoring one. Nothing is written to the
repository the revision came from, and nothing here may write one.

Several asks of the platform rather than one, because its own rules make it so.
It is asked two facts nobody above this port holds: which entry is currently
deployed, and whether it is reconciling the application itself. Automated sync
is then suspended, because a real Argo CD *refuses* a rollback while it is on
and would in any case re-apply the revision being rolled away from at the next
pass. Only then is the rollback asked for. How each is asked is the client's
(`client.ArgoCdClient`), and nothing here names a route.

Which is also why this mitigates without resolving, and why the descriptor it
returns records two things. The repository still holds the change that caused
the incident - a values file or the source, according to what broke - and the
deployment is merely no longer running it, with reconciliation off so that it
stays that way. Both have to be put back by a withdrawal, and only this module
ever knew either. It records the deployment it rolled back to beside them, which
is what that withdrawal compares the platform against.

A withdrawal puts back only what is still Argus's, and reads the platform before
it writes to find out. Still Argus's is the newest entry in the history being
Argus's own rollback - by the account Argus signs in as, of the revision it went
to, straight after the entry it found running - and the Deployment running the
images the platform renders for that revision. The images because a `kubectl set
image` or a `rollout undo` leaves no entry in the history and changes exactly
them; images alone because the live template carries defaulted fields git never
states. A deployment already back on what Argus found - that revision from that
whole source, as the platform itself tells one sync from another - running what
that renders, needs no rollback. Anything
else is somebody's change since, and is left as they set it - with the
reconciliation Argus suspended left suspended too, because resuming it would
have the platform re-apply git over them. What is read decides it; the marks on
the platform's objects are not read.

What this cannot see is a hand edit that leaves every image alone - an
environment variable changed with `kubectl edit` - which reads as Argus's. An
admission webhook that rewrites images reads as a person's change on every
rollback, which overwrites nothing and escalates each one. And resuming the
reconciliation re-applies git to every object of the application, so a person's
change to another of its objects, made while Argus held it off, is reverted with
it. An application deployed from several sources is beyond it altogether: the
platform records such a deployment with no single revision, so its history
cannot be read, and its rollback is refused and its put-back left to a person.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from enum import Enum, auto
from typing import Final, Protocol, assert_never

from mitigation_contract import (
    ChangeFound,
    ChangeRefused,
    DeploymentRef,
    DeploymentRestored,
    DeploymentRollbackUndo,
    Made,
    NotMade,
    OnAnApplication,
    Planned,
    a_change_made_since,
    a_refusal_saying_what_it_left,
    an_exhausted_action,
    with_what_it_left,
)

from deployment_platform.argocd.server import (
    Applied,
    ArgoCdServer,
    HistoryEntry,
    MarkedObject,
    RequestedSync,
    SyncOperations,
    SyncPhase,
    SyncRun,
)
from deployment_platform.argocd.sync_switch import (
    Switch,
    suspend_where_it_is_to_be,
    suspension_still_stands,
    the_switch,
    this_claim_s_suspension_stands,
    tried,
)
from deployment_platform.failures import DeploymentPlatformError
from deployment_platform.port import Mark
from deployment_platform.refusing import a_platform_refusal

logger = logging.getLogger(__name__)

# Where a run stands that was stopped - being terminated, or ended so. Somebody
# stops one, or the platform's own sync timeout where one is set; a stop of the
# timeout's that takes more than one pass ends in the same words a person's
# does, so the two are not told apart, and neither is written over.
_STOPPED: Final = frozenset({SyncPhase.TERMINATING, SyncPhase.TERMINATED})
# What a stopped run is said as having been: who stopped it is not known.
_STOPPED_BY: Final = "by somebody or by the platform's own sync timeout where one is set"
# Why nobody can say whose a rollback is whose newest entry is Argus's own, of a
# deployment it did not roll back to: Argus's account is Argus's, whichever walk
# or person used it, so it is no change of somebody else's - and not this rollback.
_ARGUS_S_ACCOUNT_ELSEWHERE: Final = (
    "Argus's account, of a deployment this rollback did not return to"
)
# How the platform's own sync is said where an account would be.
_THE_PLATFORM_S_OWN: Final = "the platform's own sync"


class RollbackStanding(Enum):
    """Where a rollback stands that nobody else has changed since."""

    # The rollback Argus made is still what the platform runs.
    STILL_ARGUS_S = auto()
    # The deployment is already on the revision Argus found it on.
    ALREADY_BACK = auto()
    # The platform is running a sync nobody else asked for and that is not this
    # rollback - its own, or Argus's to another revision - which a put-back
    # cannot be asked beside.
    MID_SYNC = auto()
    # Argus's own rollback, asked or running and not yet in the history: Argus's
    # change on its way, and nothing a put-back can be asked beside either.
    UNDER_WAY = auto()
    # The entry Argus found running is no longer in the history, so what it
    # applied - what being back would be - cannot be read.
    NOT_ESTABLISHED = auto()


class NoEarlierRevision(ChangeRefused):
    """The application has nothing to roll back to.

    Raised rather than answered with a no-op, and raised *before* anything is
    changed. An application on its first deployment has no earlier entry, and
    a caller told "done" would record a mitigation that never happened and
    then judge the service against it.

    Marked as an exhausted action, as a scale-out past the ceiling is: the
    action has nowhere to go and nothing was touched, so the walk tries its
    next explanation rather than reaching a human, and what it records says
    nothing was changed.
    """


class RollbackRefused(ChangeRefused):
    """The platform would not perform the rollback."""


def _refusing(said: str, error: DeploymentPlatformError, *,
              asked_to_change: bool,
              left_behind: DeploymentRollbackUndo | None
              ) -> RollbackRefused:
    """This module's refusal, of the kind `a_platform_refusal` decides.

    `left_behind` is what the failure cost, where it cost anything. A platform
    that refuses after reconciliation was suspended has left this application
    un-reconciled and recorded nowhere else, so the suspension travels on every
    refusal after it - a caller told only that the rollback failed would pass
    over the application believing the estate untouched.
    """
    return RollbackRefused(a_platform_refusal(
        said, error, asked_to_change=asked_to_change, left_behind=left_behind
    ))


def plan_rollback(application: str,
                  platform: ArgoCdServer) -> Planned[DeploymentRollbackUndo]:
    """The rollback of `application` to make, worked out and dated - and nothing
    changed.

    The entry returned to is worked out from the history alone, the way
    `argocd app rollback APPNAME` chooses with its id omitted, once the history
    is read for what it is. The platform adds an entry on every full sync, so a
    run of entries applying one source at one revision is one deployment, and
    the entry returned to is the last of the run before the one running. One
    source at one revision as the platform compares two syncs - the revision
    and the whole source - so a source edited at one commit is a deployment of
    its own. Where what the newest run changed from the one before it - its
    revision, or its whole source - goes back to a value an earlier run held,
    the newest run is itself a return - a rollback already made, whoever made
    it, a revert, or a deployment made again - and rolling back from it would
    roll forward to what that return went away from, so it is refused as having
    nothing earlier to return to. Nobody's account is read for that.

    Dated by the platform's clock, read before anything it dates. An application
    with nothing to return to raises here, before a claim is written for it.
    """
    try:
        since = platform.now(application)
        history = platform.history_of(application)
    except DeploymentPlatformError as error:
        raise _refusing(f"could not read [{application}]: {error}", error,
                        asked_to_change=False, left_behind=None) from error

    previous = _the_entry_to_return_to(history)

    if previous is None:
        raise NoEarlierRevision(
            an_exhausted_action(
                f"[{application}] has no revision before the one it is running that "
                f"a rollback could return to, so there is nothing to roll back to"
            )
        )

    running = history[-1]

    try:
        was_reconciling_itself = platform.is_syncing_itself(application)
    except DeploymentPlatformError as error:
        raise _refusing(
            f"could not read whether [{application}] syncs itself: {error}", error,
            asked_to_change=False, left_behind=None
        ) from error

    return Planned(
        descriptor=DeploymentRollbackUndo(
            application=application,
            was_on=_ref(running),
            was_reconciling_itself=was_reconciling_itself,
            rolled_back_to=_ref(previous)
        ),
        since=since
    )


def roll_back_deployment(planned: Planned[DeploymentRollbackUndo],
                         platform: ArgoCdServer,
                         mark: Mark,
                         argus_account: str) -> DeploymentRollbackUndo:
    """Makes the rollback `planned` describes, where the platform still stands as
    the plan found it, and reports what that cost.

    The suspension carries `mark`. The rollback cannot: the platform records
    under whose account it was made - `argus_account`, for Argus's - and its
    request has nowhere to put more.

    Every comparison is made before anything is written. A plan naming either
    deployment by an id that names no entry is refused plainly, nothing written.
    Then the platform is compared with the plan - a compare and swap. Since the
    plan, for the history, is every entry after the one the plan found running,
    by identity rather than by time: the history is append-only and numbered,
    that entry was its newest when the plan read it, and the platform dates an
    entry by a clock other than the one that dated the plan. Where that entry
    has left the history, every entry in it is taken as since, since carrying
    too much of the claim's out there is safe and carrying too little is not.
    For syncs, which carry no number, since the plan is by its `since`.

    The entry the plan found running still the newest, by its number and of its
    revision, with no sync asked by a named account, is the one case that
    writes, and only there is the plan held to this module's own rule: the
    entry it returns to has to be the one the rule gives over that history, of
    the revision it names - anything else is refused plainly, nothing written.
    Written, it is to the entry the plan names, never one worked out again. This
    rollback already made is answered with the plan and nothing written, its
    plan not held to the rule - the platform may since have trimmed from its
    history an entry the rule reads: every
    entry since the plan Argus's, applying what the entry the plan returns to
    applied, or - before the platform has written that entry - a sync applying
    it asked by Argus's account and not yet finished, or one running or
    finished since the plan. A sync of Argus's that failed is not made, and
    leaves nothing behind it. Anything else is somebody's change since - any
    entry since the plan that is not this rollback's among it, named or not,
    even where it applies what the plan found; a sync another account asked for
    that is still being run, or started since the plan however it ended; and
    this rollback's own sync being terminated or ended by termination - by
    somebody, or by the platform's own sync timeout where one is set, which
    ends in the same words - which says the rollback was asked: refused with
    nothing written.

    Every refusal after the platform is read carries the plan where this
    claim's suspension or rollback shows part of it landed, so a re-ask finding
    this claim's work out there never says it left nothing. An entry naming
    nobody is the platform's own sync of a source somebody changed, and is
    somebody's change like any other. A sync of its own still being run is
    refused plainly, nothing written, because a rollback asked beside it can
    only come back as an answer nobody can read. The sync switch is held to the
    same rule (`sync_switch`).

    With no `argus_account` to look for, Argus's own entries cannot be told from
    anybody's. Where no named account has deployed or asked for a sync since the
    plan, the rollback is written as above; where one has, nobody can say whose
    it was, and the refusal says nothing it cannot establish - not said to be
    all it left, and carrying the suspension where this claim's still stands.

    The answer is the plan dated, on the platform's own clock, by when the
    change was made: the rollback's answer, for one written here; for one
    already made, Argus's entry in the history - unknown where its time cannot
    be read - else the start of the sync Argus asked for, else nothing - a sync
    still only asked has no moment yet. `None` is unknown, never a time.

    Raises rather than half-succeeding. A platform that refuses the rollback
    after sync was suspended leaves the suspension in place and says so -
    quietly restoring it would hide a state somebody has to know about.
    """
    descriptor = planned.descriptor
    application = descriptor.application
    target_entry, compared = _compared_with_the_plan(
        planned, platform, mark, knows_argus_s_account=bool(argus_account))

    if compared.made:
        logger.info("deployment already rolled back", extra={
            "application": application, "to_history_id": target_entry
        })
        return descriptor.model_copy(update={"written_at": compared.made_at})

    suspend_where_it_is_to_be(application, compared.switch, platform, mark, _refusing_a_change)

    try:
        answered_at = platform.roll_back(application, target_entry)
    except DeploymentPlatformError as error:
        logger.warning("rollback refused", extra={
            "application": application, "sync_suspended": descriptor.was_reconciling_itself
        })
        raise _refusing(
            f"[{application}] could not be rolled back to history entry "
            f"[{target_entry}]: {error}",
            error,
            asked_to_change=True,
            left_behind=descriptor if descriptor.was_reconciling_itself else None
        ) from error

    logger.info("deployment rolled back", extra={
        "application": application,
        "from_history_id": descriptor.was_on.id,
        "to_history_id": target_entry
    })

    return descriptor.model_copy(update={"written_at": answered_at})


def whether_it_was_made(planned: Planned[DeploymentRollbackUndo],
                        platform: ArgoCdServer,
                        action_id: str,
                        argus_account: str
                        ) -> Made[DeploymentRollbackUndo] | NotMade[DeploymentRollbackUndo]:
    """Whether the rollback `planned` describes was made - the write's own
    compare on the plan, made, as the plan found it, or changed since, with the
    write left out, for a walk resumed after the worker that claimed it died.
    Not `what_became_of_the_rollback`, which asks a different question of a
    different moment.

    Made is answered with what the write would answer, dated as it dates it:
    by Argus's entry, else by the start of Argus's run of it, else `None` for a
    rollback the platform has taken and not yet started. The entry the plan
    found running still the newest, with nothing of this rollback's in the
    history or under way, is nothing landed - carrying the plan where this claim's suspension of
    the sync stands, since that is the claim's all the same, and nothing where
    it does not. Anything else is refused exactly as the write refuses it on
    the same estate, since the two are one compare - an empty `argus_account`,
    and an id that names no entry, among it.

    `action_id` is the claim the sync switch is compared under, as the write's
    mark is. Writes nothing.
    """
    _, compared = _compared_with_the_plan(
        planned, platform, action_id, knows_argus_s_account=bool(argus_account))

    if not compared.made:
        return NotMade[DeploymentRollbackUndo](left_behind=compared.left_behind)

    return Made[DeploymentRollbackUndo](
        descriptor=planned.descriptor.model_copy(update={"written_at": compared.made_at}),
        made_at=compared.made_at
    )


@dataclass(frozen=True)
class _Compared:
    """A rollback's plan held against what was found: where the sync switch
    stands, whether the rollback is already made - and when the platform says
    it was, where it says - or still to make, and what of the claim's is out
    there."""

    switch: Switch
    made: bool
    made_at: datetime | None
    left_behind: DeploymentRollbackUndo | None


@dataclass(frozen=True)
class _SinceThePlan:
    """What the platform shows has happened to an application since a rollback of
    it was planned, read once, and what that comes to - each conclusion by its
    name, so a refusal asks for the one it is about.

    What of the claim's is out there (`left_behind`) is a conclusion too, so every
    refusal that follows the reads carries it.
    """

    descriptor: DeploymentRollbackUndo
    # The two deployments the plan names, each with its entry where the history
    # still holds it.
    was_on: _Deployment
    rolled_back_to: _Deployment
    syncing_now: bool
    switch: Switch
    # The suspension under this claim's mark is in place now.
    suspension_stands: bool
    requested: RequestedSync | None
    # The platform's last run, only where it started since the plan.
    last_run_since: SyncRun | None
    history: list[HistoryEntry]

    @property
    def newest(self) -> HistoryEntry | None:
        return self.history[-1] if self.history else None

    @property
    def entries(self) -> list[HistoryEntry]:
        """The entries since the plan, by identity: those after the one found
        running, which was the newest when the plan read it. Where it has left
        the history, all of it - carrying too much of the claim's is safe."""
        found_running = self.was_on.entry

        return (self.history if found_running is None
                else self.history[self.history.index(found_running) + 1:])

    @property
    def this_rollback_s(self) -> list[HistoryEntry]:
        return [entry for entry in self.entries
                if entry.made_by_argus and self.rolled_back_to.is_applied_by(entry)]

    @property
    def somebody_s(self) -> list[HistoryEntry]:
        return [entry for entry in self.entries if entry not in self.this_rollback_s]

    @property
    def named(self) -> list[HistoryEntry]:
        """The entries since the plan naming an account. Only one of these can be
        Argus's rollback, so only one leaves whose it is an open question; one
        naming nobody is somebody's change."""
        return [entry for entry in self.entries if entry.initiated_by]

    @property
    def a_named_account_synced(self) -> bool:
        return (
            (self.requested is not None and self.requested.initiated_by is not None)
            or (self.last_run_since is not None
                and self.last_run_since.initiated_by is not None)
        )

    @property
    def asked(self) -> bool:
        """Whether the sync asked and not yet finished is one applying what the
        plan returns to, asked by Argus's account - which, pending, is the
        rollback whose answer was lost."""
        return (self.requested is not None and bool(self.requested.made_by_argus)
                and self.rolled_back_to.is_applied_by(self.requested))

    @property
    def this_rollback_s_run(self) -> SyncRun | None:
        """The last run since the plan, where it is one applying what the plan
        returns to asked by Argus's account - however it stands."""
        run = self.last_run_since

        if run is None or not run.made_by_argus or not self.rolled_back_to.is_applied_by(run):
            return None

        return run

    @property
    def landing_run(self) -> SyncRun | None:
        """This rollback's run, where it is running or done - a sync that failed
        made nothing, and one terminated - by somebody, or by the platform's own
        sync timeout where one is set - is not Argus's to read as done."""
        run = self.this_rollback_s_run

        if run is None or run.phase not in (SyncPhase.RUNNING, SyncPhase.SUCCEEDED):
            return None

        return run

    @property
    def under_way(self) -> bool:
        return self.asked or self.landing_run is not None

    @property
    def stopped(self) -> bool:
        """Whether this rollback's own run is being terminated or ended so, which
        only somebody does, or the platform's own sync timeout."""
        run = self.this_rollback_s_run

        return run is not None and run.phase in _STOPPED

    @property
    def performed(self) -> bool:
        """Whether the rollback was asked, is running or is done - or was stopped,
        which only a sync that was asked can be: the change itself has been made,
        whatever came of it after."""
        return bool(self.this_rollback_s) or self.under_way or self.stopped

    @property
    def left_behind(self) -> DeploymentRollbackUndo | None:
        """The plan, where this claim's suspension or rollback is out there."""
        return self.descriptor if self.performed or self.suspension_stands else None

    @property
    def somebody_asked(self) -> bool:
        return (self.requested is not None and self.requested.initiated_by is not None
                and not self.asked)

    @property
    def somebody_ran(self) -> bool:
        """Whether another account started a sync since the plan, however it
        ended - or this rollback's own was stopped."""
        return self.stopped or (
            self.last_run_since is not None
            and self.last_run_since.initiated_by is not None
            and not self.last_run_since.made_by_argus
        )

    @property
    def somebody_acted(self) -> bool:
        return bool(self.somebody_s) or self.somebody_asked or self.somebody_ran

    @property
    def nobody_else_s(self) -> bool:
        return self.was_on.entry is not None and not self.somebody_acted

    @property
    def made(self) -> bool:
        """Whether this rollback is already made, and nobody else has acted."""
        return self.nobody_else_s and (
            self.newest in self.this_rollback_s
            # The history gains its entry only once the sync finishes.
            or (self.under_way and self.newest == self.was_on.entry)
        )

    @property
    def still_as_found(self) -> bool:
        """The compare the swap is made on: the entry found running, by its number
        and of its revision, still the newest, and nothing of this rollback's."""
        return (self.nobody_else_s and not self.this_rollback_s and not self.under_way
                and self.newest == self.was_on.entry)

    @property
    def stands_as_found(self) -> bool:
        """Whether the revision and the sync stand as the plan found them,
        whoever put them there."""
        return (self.newest is not None
                and self.syncing_now is self.descriptor.was_reconciling_itself
                and self.was_on.is_applied_by(self.newest))

    @property
    def stands_as_left(self) -> bool:
        """Whether the revision and the sync stand as the rollback leaves them,
        whoever put them there."""
        return (self.newest is not None and not self.syncing_now
                and self.rolled_back_to.is_applied_by(self.newest))


def _compared_with_the_plan(planned: Planned[DeploymentRollbackUndo],
                            platform: ArgoCdServer,
                            claim: Mark | str,
                            *,
                            knows_argus_s_account: bool) -> tuple[int, _Compared]:
    """What the platform is now, held against `planned` for `claim` - every
    comparison `roll_back_deployment` makes before it writes, raising as it
    raises - with the entry the rollback returns to. The write and the claimed
    read share it, so the two cannot come to read one estate two ways."""
    refs = _refs_or_refused(planned.descriptor)
    found = _read_since_the_plan(planned, refs, platform, claim)

    _refuse_beside_the_platform_s_own_sync(found)

    if not knows_argus_s_account:
        _refuse_where_a_named_account_acted(found)

    _refuse_what_changed_since(found)
    _refuse_another_entry_than_the_rule_s(found)

    return refs.rolled_back_to.entry_id, _Compared(
        switch=found.switch,
        made=found.made,
        made_at=(_when_argus_s_rollback_landed(found.this_rollback_s, found.landing_run)
                 if found.made else None),
        left_behind=found.left_behind
    )


def _refs_or_refused(descriptor: DeploymentRollbackUndo) -> _Refs:
    """Both deployments `descriptor` names, read - refused where either names no
    entry, before anything is asked of the platform."""
    refs = _refs_of(descriptor)

    if refs is not None:
        return refs

    named, what = ((descriptor.rolled_back_to, "returns to")
                   if _entry_ref_of(descriptor.rolled_back_to) is None
                   else (descriptor.was_on, "found running"))
    raise RollbackRefused(a_refusal_saying_what_it_left(
        f"the rollback of [{descriptor.application}] {what} [{named.id}], which "
        f"names no entry of the platform's history",
        left_behind=None
    ))


def _read_since_the_plan(planned: Planned[DeploymentRollbackUndo],
                         refs: _Refs,
                         platform: ArgoCdServer,
                         claim: Mark | str) -> _SinceThePlan:
    """Every read the comparison makes, in the one order it may make them -
    refused where one never came back."""
    descriptor = planned.descriptor
    application = descriptor.application

    # The mark before the switch it speaks for, and the deployment last of all: a
    # person's edit leaves the mark in place, and one of their deployments that
    # finished while the switch was read would otherwise be rolled back over.
    # The syncs before the history, as the put-back's check reads them: a sync
    # still running when the syncs are read is caught by its request, which the
    # platform keeps until the run completes, and one that finished before that
    # read is in the history read after it. Read the other way round, a sync
    # finishing between the two reads would show in neither, and the rollback
    # would be written over what it just deployed.
    try:
        switch_marked_by = platform.mark_on(application, MarkedObject.APPLICATION)
        syncing_now = platform.is_syncing_itself(application)
        operations = platform.sync_operations_of(application)
        history = platform.history_of(application)
    except DeploymentPlatformError as error:
        raise _refusing(
            f"could not read what [{application}] is now: {error}", error,
            asked_to_change=False, left_behind=None
        ) from error

    last_run = operations.last_run

    return _SinceThePlan(
        descriptor=descriptor,
        was_on=_Deployment(refs.was_on, _the_entry_of(refs.was_on, history)),
        rolled_back_to=_Deployment(refs.rolled_back_to,
                                   _the_entry_of(refs.rolled_back_to, history)),
        syncing_now=syncing_now,
        switch=the_switch(
            was_reconciling_itself=descriptor.was_reconciling_itself, syncing_now=syncing_now,
            marked_by=switch_marked_by, claim=claim
        ),
        suspension_stands=this_claim_s_suspension_stands(
            was_reconciling_itself=descriptor.was_reconciling_itself, syncing_now=syncing_now,
            marked_by=switch_marked_by, claim=claim
        ),
        requested=operations.requested,
        last_run_since=(last_run if last_run is not None
                        and last_run.started_at >= planned.since else None),
        history=history
    )


def _refuse_beside_the_platform_s_own_sync(found: _SinceThePlan) -> None:
    """The platform's own sync, still being run: nobody's change, and nothing to
    roll back beside - the platform refuses a rollback asked while it runs, in
    words that say nothing of what lands."""
    if found.requested is None or found.requested.initiated_by is not None:
        return

    raise RollbackRefused(a_refusal_saying_what_it_left(
        f"[{found.descriptor.application}] is in the middle of a sync of its own, to revision "
        f"[{found.requested.revision}], and a rollback asked beside it could not be "
        f"told apart from it",
        found.left_behind
    ))


def _refuse_where_a_named_account_acted(found: _SinceThePlan) -> None:
    """With no account of Argus's to look for: whatever a named account did since
    the plan may be this rollback, and nobody can say."""
    if not found.named and not found.a_named_account_synced:
        return

    raise RollbackRefused(with_what_it_left(
        f"[{found.descriptor.application}] has {_who_deployed(found.named)} since the plan"
        f"{_and_who_asked(found.requested)}, and with no account of Argus's to look "
        f"for, nobody can say whether any of it was this rollback",
        found.left_behind
    ))


def _refuse_what_changed_since(found: _SinceThePlan) -> None:
    """Anything but this rollback already made or the estate as the plan found it
    - with the switch where that leaves it, which for one already made is no
    longer to suspend - is somebody's change since."""
    if (found.switch is not Switch.CHANGED_SINCE
            and (found.still_as_found
                 or (found.made and found.switch is not Switch.TO_SUSPEND))):
        return

    newest = found.newest
    raise RollbackRefused(a_change_made_since(
        f"[{found.descriptor.application}] is running revision "
        f"[{newest.revision if newest is not None else None}] with "
        f"{_who_deployed(found.somebody_s)} since the plan"
        f"{_and_who_asked(found.requested) if found.somebody_asked else ''}"
        f"{_and_who_ran(found.last_run_since) if found.somebody_ran else ''}, and "
        f"{'is' if found.syncing_now else 'is not'} syncing itself, "
        f"{_where_it_was_overtaken(found)}",
        found.left_behind,
        performed=found.performed
    ))


def _refuse_another_entry_than_the_rule_s(found: _SinceThePlan) -> None:
    """Only the branch that writes holds the plan to the rule, over the history
    as the plan found it: its newest is still the entry found running. A
    rollback already made writes nothing, and the platform may since have
    trimmed an entry the rule reads."""
    if not found.still_as_found:
        return

    the_rule_s = _the_entry_to_return_to(found.history)

    if (the_rule_s is not None
            and _entry_ref_of_entry(the_rule_s) == found.rolled_back_to.ref):
        return

    was_on, rolled_back_to = found.descriptor.was_on, found.descriptor.rolled_back_to
    raise RollbackRefused(a_refusal_saying_what_it_left(
        f"the rollback of [{found.descriptor.application}] asks to return to entry "
        f"[{rolled_back_to.id}] of revision [{rolled_back_to.revision}], which is not "
        f"the entry before entry [{was_on.id}] of revision "
        f"[{was_on.revision}] that it found running",
        found.left_behind
    ))


def _where_it_was_overtaken(found: _SinceThePlan) -> str:
    """Where a deployment somebody has overtaken since the rollback's plan stands,
    as the end of the sentence saying what it runs.

    Where the revision and the sync stand as the rollback leaves them
    (`stands_as_left`), only whose the deployment is and the mark on the sync say
    who put them there, so whichever is not this rollback's is what is said - or
    that somebody else has acted since, or that the history no longer holds the
    entry the plan found running, which leaves nothing to compare with. Where they
    stand as the plan found them (`stands_as_found`), what this rollback did before
    somebody put them back is said: its entries in the history, and with none of
    those that somebody else has acted since - asked before whether a sync of the
    rollback is still `under_way`, since the platform keeps the request of one
    somebody is terminating - or the suspension alone, by this action's mark.
    Anywhere else is where neither would have them."""
    newest = found.newest
    the_rollback = (f"the rollback from [{found.descriptor.was_on.revision}] to "
                    f"[{found.descriptor.rolled_back_to.revision}]")

    if found.stands_as_left and newest is not None:
        if newest not in found.this_rollback_s:
            return (f"which is where {the_rollback} leaves it, put there by {_whose(newest)} "
                    f"and not by this rollback")

        if found.somebody_acted:
            return f"which is where {the_rollback} leaves it, but not untouched since"

        if found.was_on.entry is None:
            return (f"which is where {the_rollback} leaves it, though the history no longer "
                    f"holds the entry it found running")

        return (f"which is where {the_rollback} leaves it, without this action's mark on "
                f"the sync")

    if found.stands_as_found:
        if found.this_rollback_s:
            return (f"which is where {the_rollback} found it, and the rollback was made and "
                    f"undone since")

        if found.somebody_acted:
            return f"which is where {the_rollback} found it, but not untouched since"

        if found.under_way:
            return (f"which is where {the_rollback} found it, with the rollback asked for and "
                    f"not yet in the history")

        return (f"which is where {the_rollback} found it, and by this action's mark the "
                f"suspension for it was made and undone since - by whom, nothing says")

    return f"which is not where {the_rollback} found it or would leave it"


class _Applying(Protocol):
    """A history entry or a sync, as far as what it applies goes."""

    @property
    def revision(self) -> str | None: ...

    @property
    def applied(self) -> Applied | None: ...


@dataclass(frozen=True)
class _EntryRef:
    """A deployment a rollback names, its id read as the number the platform
    gave its entry."""

    entry_id: int
    revision: str


@dataclass(frozen=True)
class _Refs:
    """Both deployments a rollback names, read."""

    was_on: _EntryRef
    rolled_back_to: _EntryRef


def _entry_ref_of(ref: DeploymentRef) -> _EntryRef | None:
    """`ref` read - or `None` where its id names no entry of the platform's
    history, which no entry can then be."""
    try:
        return _EntryRef(entry_id=int(ref.id), revision=ref.revision)
    except ValueError:
        return None


def _refs_of(descriptor: DeploymentRollbackUndo) -> _Refs | None:
    """Both deployments `descriptor` names, read once where a check begins -
    or `None` where either names no entry."""
    was_on = _entry_ref_of(descriptor.was_on)
    rolled_back_to = _entry_ref_of(descriptor.rolled_back_to)

    if was_on is None or rolled_back_to is None:
        return None

    return _Refs(was_on=was_on, rolled_back_to=rolled_back_to)


def _entry_ref_of_entry(entry: HistoryEntry) -> _EntryRef:
    """`entry` as a rollback names it, read."""
    return _EntryRef(entry_id=entry.id, revision=entry.revision)


@dataclass(frozen=True)
class _Deployment:
    """A deployment a rollback names, with its entry where the history still
    holds it."""

    ref: _EntryRef
    entry: HistoryEntry | None

    def is_applied_by(self, applying: _Applying) -> bool:
        """Whether `applying` applies what this deployment applied - its whole
        source and revision, as the platform tells one sync from another, where
        the history still holds its entry. Once the platform has trimmed that
        entry from a full history - which a rollback's own entry does to the
        entry it returned to, wherever the history keeps few - by the revision
        alone. That is a cross-check, never what identifies an entry: this
        rollback's entry is told by where it stands, straight after the entry
        found running by its number, and by Argus's account, and the revision
        confirms it as it confirms the entry found running."""
        if self.entry is not None:
            return applying.applied == self.entry.applied

        return applying.revision == self.ref.revision


def _the_entry_of(ref: _EntryRef, history: list[HistoryEntry]) -> HistoryEntry | None:
    """The entry of `history` that `ref` names - by its number, and of the
    revision it names - or `None` where there is none."""
    return next((entry for entry in history
                 if entry.id == ref.entry_id and entry.revision == ref.revision), None)


def _ref(entry: HistoryEntry) -> DeploymentRef:
    """`entry` as a change records the deployment it is."""
    return DeploymentRef(id=str(entry.id), revision=entry.revision)


def _when_argus_s_rollback_landed(entries: list[HistoryEntry],
                                  run: SyncRun | None) -> datetime | None:
    """When the platform says this rollback, already made, was made - on its own
    clock: its history entry where it has written one, else when it started the
    sync Argus asked for, else `None` for a sync still only asked.

    The first entry, as the change is dated by its first landing - `None`
    where its time cannot be read, since unknown is never a time. Never the
    mark's moment, which is Argus's clock.
    """
    if entries:
        try:
            return datetime.fromisoformat(entries[0].deployed_at)
        except ValueError:
            return None

    return run.started_at if run is not None else None


def _and_who_asked(requested: RequestedSync | None) -> str:
    """A sync somebody asked for that is still being run, as a sentence adds it."""
    if requested is None:
        return ""

    return (f" and a sync to [{requested.revision}] asked by [{requested.initiated_by}] "
            f"still being run")


def _and_who_ran(run: SyncRun | None) -> str:
    """A sync somebody started since the plan, as a sentence adds it."""
    if run is None:
        return ""

    return (f" and a sync to [{run.revision}] by [{run.initiated_by}] started since, "
            f"now [{run.phase.name.lower()}]")


def _the_entry_to_return_to(history: list[HistoryEntry]) -> HistoryEntry | None:
    """The entry a rollback from the newest of `history` returns to: the last of
    the run before the one running - or `None` where there is none, or where the
    newest run is itself a return (`_is_a_return`)."""
    runs = _runs_of(history)

    if len(runs) < 2 or _is_a_return(runs):
        return None

    return runs[-2]


def _is_a_return(runs: list[HistoryEntry]) -> bool:
    """Whether the newest of `runs` goes back on something: whether either part
    of what it changed from the run before it - the revision, or the whole
    source - is back to a value an earlier run held.

    Either part apart, because a deployment goes back on either alone. Whole
    entries compared would miss a revision reverted while the source has moved
    on, and a rollback from that would re-apply the revision somebody
    reverted. And only what it changed, because a part it left alone holding
    an earlier value is no going back: a source edited at an unchanged
    revision is a change of its own to roll back."""
    newest, before = runs[-1].applied, runs[-2].applied
    earlier = [run.applied for run in runs[:-1]]

    return ((newest.revision != before.revision
             and newest.revision in {applied.revision for applied in earlier})
            or (newest.source != before.source
                and newest.source in {applied.source for applied in earlier}))


def _runs_of(history: list[HistoryEntry]) -> list[HistoryEntry]:
    """The last entry of each run applying one source at one revision, oldest
    first: consecutive entries applying the same are one deployment synced more
    than once. A revision alone is not one deployment - a source edited at one
    commit is a sync the platform runs and records as a deployment of its own."""
    runs: list[HistoryEntry] = []

    for entry in history:
        if runs and runs[-1].applied == entry.applied:
            runs[-1] = entry
        else:
            runs.append(entry)

    return runs


def _who_deployed(entries: list[HistoryEntry]) -> str:
    """Who made `entries`, as a sentence says them."""
    if not entries:
        return "no deployment by anybody else"

    accounts = ", ".join(sorted({_whose(entry) for entry in entries}))

    return f"deployments by {accounts}"


def _whose(entry: HistoryEntry) -> str:
    """The account that made `entry`, as a sentence says it - an entry naming
    nobody is the platform's own sync."""
    return f"[{entry.initiated_by}]" if entry.initiated_by else _THE_PLATFORM_S_OWN


def _refusing_a_change(said: str, error: DeploymentPlatformError) -> RollbackRefused:
    """This module's refusal of a change it asked for, with nothing before it
    left behind."""
    return _refusing(said, error, asked_to_change=True, left_behind=None)


def restore_deployment(descriptor: DeploymentRollbackUndo,
                       platform: ArgoCdServer,
                       mark: Mark,
                       argus_account: str) -> DeploymentRestored:
    """Puts back both of the things a rollback changed, where they are still
    Argus's, and says which it managed - the resumed sync carrying `mark`, as
    the suspension did.

    A pair rather than an exception, because a restore can half-succeed and
    the half that fails is the quiet one: a deployment whose revision is back
    looks right from every angle a reader has, while receiving nothing
    anybody ships to it because the reconciliation Argus suspended is still
    suspended. The caller turns the pair into a verdict; this reports facts.

    The platform is read before anything is written, and what it says decides
    how much is. A rollback still Argus's - the newest entry Argus's by the
    platform's word (`made_by_argus`), straight after the entry it found
    running, applying what the entry it returned to applied - or its revision,
    where the platform has trimmed that entry from a full history - and the
    Deployment running what that revision renders - is put back. A deployment already back
    on what Argus found - the revision and whole source of the entry it found
    running - running what that renders, needs no rollback, and counts as put
    back. Anything else is
    somebody's change since: nothing is written, sync is not resumed, and the
    answer says what was found and whether Argus's suspension still stands. A
    sync of Argus's - the rollback or an earlier put-back - that is being
    terminated or has been is among it: somebody stops a sync, or the
    platform's own sync timeout where one is set, in the same words, and a
    put-back asked beside a person's stop would overrule what they did. Writing
    over it would be this module deciding that somebody else's change should
    not stand, which is not its question to answer.

    A read that never came back writes nothing and claims nothing - neither
    half back, nothing found - and neither does an empty `argus_account`, since
    whose the newest entry is cannot be asked without it, nor an entry found
    running that the platform's history no longer holds, or that names no entry
    of it, since what being back would be cannot be read. A put-back made blind
    is the one the check exists to prevent. Nor does a platform in the middle of
    a sync of its own, or of Argus's rollback not yet finished: nobody else's
    change, and nothing a rollback can be asked beside.

    The revision first and reconciliation second, which is the order the
    platform allows: automated sync refuses a rollback, so re-enabling it
    before returning to the earlier entry would make the second step
    impossible.
    """
    application = descriptor.application
    refs = _refs_of(descriptor)

    if refs is None:
        logger.error("deployment not restored: whose change it is cannot be told", extra={
            "application": application, "unreadable": "a deployment's id"
        })
        return _said(_nothing_established(), application)

    # No history entry is ever made by nobody, so with no account to look for,
    # Argus's own rollback would read as somebody else's and be left standing.
    if not argus_account:
        logger.error("deployment not restored: whose change it is cannot be told", extra={
            "application": application, "missing": "argus_account"
        })
        return _said(_nothing_established(), application)

    try:
        found = _in_words_where_said(_read_what_became_of(descriptor, refs, platform).found)
    except DeploymentPlatformError:
        logger.exception("restore check failed",
                         extra={"application": application, "read": "the deployment"})
        return _said(_nothing_established(), application)

    # Every standing by name, so the one branch that writes is reached by the one
    # standing that is Argus's to put back, and a standing added later is a type
    # error here rather than a rollback written over whatever it means.
    match found:
        case str():
            return _left_as_somebody_set_it(found, descriptor, platform)
        case RollbackStanding.MID_SYNC | RollbackStanding.UNDER_WAY:
            # Nobody else's change, and nothing that can be put back while it
            # runs: the put-back goes to a person, as one that could not be made
            # does.
            logger.warning("restore impossible mid-sync", extra={"application": application})
            return _said(_nothing_established(), application)
        case RollbackStanding.NOT_ESTABLISHED:
            logger.error("deployment not restored: what it ran before cannot be read", extra={
                "application": application, "missing": "the entry found running"
            })
            return _said(_nothing_established(), application)
        case RollbackStanding.ALREADY_BACK:
            # Already where Argus found it, whoever put it there: nothing is
            # written for the revision, and it counts as put back.
            revision = True
        case RollbackStanding.STILL_ARGUS_S:
            revision = tried(
                application, "revision",
                lambda: platform.roll_back(application, refs.was_on.entry_id),
                logger
            )
        case _:
            assert_never(found)

    if not descriptor.was_reconciling_itself:
        # It was already off when Argus found it, so leaving it off *is* the
        # restore. Turning it on because that is the usual arrangement would be
        # Argus starting something it did not stop.
        return _said(
            DeploymentRestored(revision_put_back=revision, reconciliation_put_back=True),
            application
        )

    return _said(
        DeploymentRestored(
            revision_put_back=revision,
            reconciliation_put_back=tried(
                application, "automated sync",
                lambda: platform.resume_sync(application, mark),
                logger
            )
        ),
        application
    )


def what_became_of_the_rollback(descriptor: DeploymentRollbackUndo,
                                platform: ArgoCdServer) -> RollbackStanding | str:
    """Where the rollback `descriptor` records stands now, or - where it is
    somebody's change since - what was found, said.

    One check for its two callers - the put-back, before it writes anything,
    and a walk resumed after the worker that made the rollback died, before it
    watches it again - so the two cannot come to read one platform two ways.

    Reads the syncs first, the last run before the request, and the history
    straight after them, then holds them all against the two entries this
    rollback names - each sync and entry compared with what an entry applied,
    the platform's own test of one sync against another. A sync of Argus's
    applying either that somebody is terminating or has terminated is their
    change, said as what was found - read off the run first, because the
    platform keeps the request while a run is terminated, and the request alone
    would read as Argus's change on its way. A put-back somebody stopped is not
    already back. An entry found running that the history no longer holds is
    not established: what being back would be cannot be read. The history gains
    its entry only when a sync finishes, so a sync of Argus's already asked for
    or running shows only in the syncs: one applying what Argus found is the
    put-back whose answer was lost, taken as the revision put back rather than
    asked again; one applying what the rollback returned to is the rollback
    itself still under way; Argus's applying anything else, and the platform's
    own, are nobody else's change and nothing a put-back can be asked beside. A
    sync somebody else asked for and that is still being run is their change.
    Then the history, then the images: those the platform renders for the revision
    the newest entry says it should be on, and the Deployment's own last of all.
    A render takes the platform long enough for somebody's deployment to finish
    under it, so the syncs and the history are read again once it is back, and
    those are what the answer is made of.

    The newest entry is back where Argus found it where it applies what the
    entry found running applied. It is Argus's rollback only where it applies
    what the entry returned to applied and the entry before it is the one found
    running, by its number and of its revision; Argus's rollback anywhere else
    is somebody's change, said as what was found. One by Argus's account
    applying anything else is not this rollback, and is said so. Whose an entry
    or a sync is, the platform says (`made_by_argus`), and with no account of
    Argus's configured nothing is Argus's. Raises `DeploymentPlatformError`
    where any read fails, so the caller can write nothing on it. Either
    deployment named by an id that names no entry is not established, and
    nothing is read.
    """
    refs = _refs_of(descriptor)

    if refs is None:
        return RollbackStanding.NOT_ESTABLISHED

    return _in_words_where_said(_read_what_became_of(descriptor, refs, platform).found)


@dataclass(frozen=True)
class _WhatBecame:
    """Where a rollback was `found` to stand, and the syncs and the history that
    say so."""

    found: RollbackStanding | str | _ArgusSAccountElsewhere
    operations: SyncOperations
    history: list[HistoryEntry]


def _read_what_became_of(descriptor: DeploymentRollbackUndo,
                         refs: _Refs,
                         platform: ArgoCdServer) -> _WhatBecame:
    """Where the rollback stands by what the platform says now - the syncs first,
    then the history straight after them, then the images where the two say it is
    for the images to settle.

    No render stands between the history the answer is made of and the answer:
    each is followed by both reads again, and what they say then is what counts.
    There are two revisions a render is ever asked for, the one found running and
    the one returned to, so there are two at most."""
    application = descriptor.application
    rendered: dict[str, dict[str, str]] = {}

    while True:
        operations = platform.sync_operations_of(application)
        history = platform.history_of(application)
        found = _what_became_of(descriptor, refs, operations, history)

        if not isinstance(found, _ForItsImagesToSettle):
            return _WhatBecame(found, operations, history)

        if found.revision in rendered:
            return _WhatBecame(
                _by_its_images(application, found, rendered[found.revision],
                               platform.images_running(application)),
                operations, history
            )

        rendered[found.revision] = platform.images_at(application, found.revision)


def _in_words_where_said(found: RollbackStanding | str | _ArgusSAccountElsewhere
                         ) -> RollbackStanding | str:
    """`found`, with a newest entry by Argus's account of another deployment
    said as what was found."""
    return found.said if isinstance(found, _ArgusSAccountElsewhere) else found


def still_argus_s(descriptor: DeploymentRollbackUndo,
                  platform: ArgoCdServer,
                  argus_account: str) -> ChangeFound:
    """Whether the rollback `descriptor` records is still as Argus left it, for
    a walk resumed after the worker that made it died - answered from
    `what_became_of_the_rollback`, the put-back's own check.

    Still Argus's, or Argus's own rollback still under way - whose arrival the
    watch waits on - is Argus's to watch. Already back where Argus found it,
    the platform reconciling the application again, a sync of Argus's somebody
    is terminating or has terminated, or anything else of somebody else's, is a
    change since, saying what was found; so is a rollback whose run of Argus's
    failed of itself, with no entry of it and the deployment not on it - said as
    that, rather than read as somebody having put it back. The platform in a
    sync of its own or of Argus's applying anything else, a newest entry by
    Argus's account of a deployment this rollback did not return to, an entry
    found running that the history no longer holds, a read that never came
    back, no account of Argus's to look for, and a deployment named by an id
    that names no entry are questions nobody can answer. Writes nothing.
    """
    application = descriptor.application

    # No history entry is ever made by nobody, so with no account to look for,
    # Argus's own rollback would read as somebody else's.
    if not argus_account:
        return ChangeFound(
            still_argus_s=None,
            found=f"with no account of Argus's to look for, whose the newest deployment "
                  f"of [{application}] is cannot be said"
        )

    refs = _refs_of(descriptor)

    if refs is None:
        return ChangeFound(
            still_argus_s=None,
            found=f"the rollback of [{application}] names a deployment by an id that "
                  f"names no entry of the platform's history, so whether it is still "
                  f"Argus's cannot be said"
        )

    try:
        became = _read_what_became_of(descriptor, refs, platform)
        syncing_now = platform.is_syncing_itself(application)
    except DeploymentPlatformError as error:
        logger.warning("change ownership check failed", exc_info=True,
                       extra={"application": application})
        return ChangeFound(still_argus_s=None,
                           found=f"could not read what [{application}] is now: {error}")

    found = became.found

    # The platform reconciling the application again re-applies git over the
    # rollback at its next pass, as it does over a patch kind's change: not
    # Argus's to watch any more, whoever turned it on.
    if syncing_now:
        return ChangeFound(
            still_argus_s=False,
            found=f"[{application}] is syncing itself again"
                  f"{'' if isinstance(found, RollbackStanding) else f', and {_in_words(found)}'}"
        )

    failed = _argus_s_failed_run(became.operations, _returned_to(refs, became.history))

    # Every standing by name, so "already back" is said only of a deployment
    # found back, and a standing added later is a type error here rather than
    # reported as a put-back nobody made.
    match found:
        case RollbackStanding.STILL_ARGUS_S | RollbackStanding.UNDER_WAY:
            return ChangeFound(still_argus_s=True)
        case RollbackStanding.MID_SYNC:
            return ChangeFound(
                still_argus_s=None,
                found=f"[{application}] is in the middle of a sync that is not this rollback, "
                      f"and what it lands is not known yet"
            )
        case _ArgusSAccountElsewhere():
            return ChangeFound(still_argus_s=None, found=found.said)
        case RollbackStanding.NOT_ESTABLISHED:
            return ChangeFound(
                still_argus_s=None,
                found=f"[{application}]'s history no longer holds entry "
                      f"[{descriptor.was_on.id}] of revision [{descriptor.was_on.revision}], "
                      f"which the rollback found running, so whether it is back there "
                      f"cannot be said"
            )
        case str() | RollbackStanding.ALREADY_BACK if failed is not None:
            return ChangeFound(
                still_argus_s=False,
                found=f"the rollback's run failed: the platform's last sync of "
                      f"[{application}] to revision [{descriptor.rolled_back_to.revision}], "
                      f"asked by Argus, ended [{failed.phase.name.lower()}], and no "
                      f"deployment of it was made"
            )
        case str():
            return ChangeFound(still_argus_s=False, found=found)
        case RollbackStanding.ALREADY_BACK:
            return ChangeFound(
                still_argus_s=False,
                found=f"[{application}] is already back on revision "
                      f"[{descriptor.was_on.revision}], where Argus found it"
            )
        case _:
            assert_never(found)


def _what_became_of(descriptor: DeploymentRollbackUndo,
                    refs: _Refs,
                    operations: SyncOperations,
                    history: list[HistoryEntry]
                    ) -> (RollbackStanding | str | _ArgusSAccountElsewhere
                          | _ForItsImagesToSettle):
    """`what_became_of_the_rollback`, as far as the syncs `operations` and the
    `history` already read say it, which is all but the images - with a newest
    entry by Argus's account of another deployment kept apart from somebody's
    change, for `still_argus_s` to say nobody can answer it."""
    application = descriptor.application
    rolled_back_to = descriptor.rolled_back_to
    requested, run = operations.requested, operations.last_run
    found = _the_entry_of(refs.was_on, history)
    returned_to = _returned_to(refs, history)
    was_on = _Deployment(refs.was_on, found)

    # A sync of Argus's being terminated or terminated - as the write reads it.
    # Being terminated, the run comes before the request, which the platform
    # keeps for it. Ended, the platform has cleared its request, so a request
    # standing beside it was asked after it, and says what is happening now.
    if (run is not None and run.made_by_argus
            and (run.phase is SyncPhase.TERMINATING
                 or (run.phase is SyncPhase.TERMINATED and requested is None))):
        if returned_to.is_applied_by(run):
            return (
                f"the sync of [{application}] to revision [{rolled_back_to.revision}] that "
                f"Argus's rollback asked for was {_stopped(run.phase)}, {_STOPPED_BY}"
            )

        if was_on.is_applied_by(run):
            return (
                f"the sync of [{application}] back to revision "
                f"[{descriptor.was_on.revision}] that Argus's put-back asked for was "
                f"{_stopped(run.phase)}, {_STOPPED_BY}"
            )

    if found is None:
        return RollbackStanding.NOT_ESTABLISHED

    if (requested is not None and requested.made_by_argus
            and was_on.is_applied_by(requested)):
        return RollbackStanding.ALREADY_BACK

    if requested is not None:
        if requested.made_by_argus and returned_to.is_applied_by(requested):
            return RollbackStanding.UNDER_WAY

        # The platform's own sync, or one of Argus's applying neither entry this
        # rollback names: nobody else's change, and nothing to put back beside.
        if requested.initiated_by is None or requested.made_by_argus:
            return RollbackStanding.MID_SYNC

        return (
            f"a sync of [{application}] to revision [{requested.revision}], asked by "
            f"[{requested.initiated_by}], is still being run"
        )

    if run is not None and run.phase is SyncPhase.RUNNING and run.made_by_argus:
        if was_on.is_applied_by(run):
            return RollbackStanding.ALREADY_BACK

        if returned_to.is_applied_by(run):
            return RollbackStanding.UNDER_WAY

    # The entry found running is in the history, so it has a newest.
    newest = history[-1]

    if newest.applied == found.applied:
        return _ForItsImagesToSettle(RollbackStanding.ALREADY_BACK, found.revision)

    if newest.made_by_argus and returned_to.is_applied_by(newest):
        if history[-2:-1] == [found]:
            return _ForItsImagesToSettle(RollbackStanding.STILL_ARGUS_S, newest.revision)

        return (
            f"the newest deployment of [{application}] is Argus's return to revision "
            f"[{newest.revision}], but the one before it is not entry "
            f"[{descriptor.was_on.id}] of revision [{descriptor.was_on.revision}], which "
            f"the rollback found running"
        )

    if newest.made_by_argus:
        return _ArgusSAccountElsewhere(
            said=f"the newest deployment of [{application}] is by "
                 f"{_ARGUS_S_ACCOUNT_ELSEWHERE}: revision [{newest.revision}], where the "
                 f"rollback went to [{rolled_back_to.revision}]"
        )

    return (
        f"the newest deployment of [{application}] is of revision "
        f"[{newest.revision}], made by {_whose(newest)} rather than by Argus's own "
        f"rollback"
    )


def _returned_to(refs: _Refs, history: list[HistoryEntry]) -> _Deployment:
    """The deployment the rollback `refs` names returned to, with its entry
    where `history` still holds it."""
    return _Deployment(refs.rolled_back_to, _the_entry_of(refs.rolled_back_to, history))


@dataclass(frozen=True)
class _ArgusSAccountElsewhere:
    """A newest entry by Argus's own account, of a deployment this rollback did
    not return to: not this rollback, and not somebody else's change either -
    `said`, what was found."""

    said: str


@dataclass(frozen=True)
class _ForItsImagesToSettle:
    """What the syncs and the history say is `standing`, so long as the Deployment
    runs the images `revision` renders."""

    standing: RollbackStanding
    revision: str


def _in_words(found: str | _ArgusSAccountElsewhere) -> str:
    """What was found, said."""
    return found.said if isinstance(found, _ArgusSAccountElsewhere) else found


def _stopped(phase: SyncPhase) -> str:
    """How far somebody's stop of a run has got, as a sentence says it."""
    return "being terminated" if phase is SyncPhase.TERMINATING else "terminated"


def _argus_s_failed_run(operations: SyncOperations,
                        returned_to: _Deployment) -> SyncRun | None:
    """The platform's last run, where it is Argus's sync applying what the
    rollback returned to and it failed or errored - a rollback that never
    landed, whatever the history shows instead."""
    run = operations.last_run

    if run is None or run.phase not in (SyncPhase.FAILED, SyncPhase.ERROR):
        return None

    if not run.made_by_argus or not returned_to.is_applied_by(run):
        return None

    return run


def _by_its_images(application: str,
                   to_settle: _ForItsImagesToSettle,
                   rendered: dict[str, str],
                   running: dict[str, str]) -> RollbackStanding | str:
    """The standing `to_settle`, where the Deployment is `running` the images its
    revision `rendered` - or, where it runs others, what it runs, said: something
    set them that the history read just before did not show."""
    if running == rendered:
        return to_settle.standing

    return (
        f"[{application}] runs {_listed(running)}, where revision [{to_settle.revision}] "
        f"renders {_listed(rendered)} - images set since by no deployment its history showed"
    )


def _listed(images: dict[str, str]) -> str:
    """Each container and its image, in a stable order."""
    return ", ".join(f"[{container}] on [{image}]" for container, image in sorted(images.items()))


def _left_as_somebody_set_it(because: str,
                             descriptor: DeploymentRollbackUndo,
                             platform: ArgoCdServer) -> DeploymentRestored:
    """The answer for a rollback somebody changed since: nothing written, sync
    not resumed, `because` said - and whether the reconciliation Argus
    suspended still stands (`suspension_still_stands`). Where that cannot be
    read, the answer claims nothing.
    """
    application = descriptor.application
    still_suspended = suspension_still_stands(
        application, platform, logger,
        was_reconciling_itself=descriptor.was_reconciling_itself)

    if still_suspended is None:
        return _said(_nothing_established(), application)

    return _said(
        DeploymentRestored(
            revision_put_back=False,
            reconciliation_put_back=False,
            left_because=because,
            reconciliation_still_suspended=still_suspended
        ),
        application
    )


def _nothing_established() -> DeploymentRestored:
    """The answer where whose the rollback is could not be found out: nothing
    written, neither half back, nothing found."""
    return DeploymentRestored(revision_put_back=False, reconciliation_put_back=False)


def _said(restored: DeploymentRestored, application: str) -> DeploymentRestored:
    """`restored`, once the log has been told how much of it there is."""
    if restored.left_because is not None:
        logger.warning("deployment left as somebody set it", extra={
            "application": application,
            "found": restored.left_because,
            "reconciliation_still_suspended": restored.reconciliation_still_suspended
        })
    elif restored.revision_put_back and restored.reconciliation_put_back:
        logger.info("deployment restored", extra={"application": application})
    else:
        logger.warning("deployment not fully restored", extra={
            "application": application,
            "revision_put_back": restored.revision_put_back,
            "reconciliation_put_back": restored.reconciliation_put_back
        })

    return restored


class RollbacksOnArgoCd:
    """The port's `rollbacks` on one Argo CD server: each question answered by the
    function of this module that asks the server.

    `argus_account` is the account the server records Argus's own changes under,
    which is how a rollback's entry in the history is told to be Argus's.
    """

    def __init__(self, server: ArgoCdServer, argus_account: str) -> None:
        self._server = server
        self._argus_account = argus_account

    def plan(self, asked: OnAnApplication, /) -> Planned[DeploymentRollbackUndo]:
        return plan_rollback(asked.application, self._server)

    def make(self,
             planned: Planned[DeploymentRollbackUndo],
             mark: Mark,
             /) -> DeploymentRollbackUndo:
        return roll_back_deployment(planned, self._server, mark, self._argus_account)

    def was_made(self,
                 planned: Planned[DeploymentRollbackUndo],
                 action_id: str,
                 /) -> Made[DeploymentRollbackUndo] | NotMade[DeploymentRollbackUndo]:
        return whether_it_was_made(planned, self._server, action_id, self._argus_account)

    def still_argus_s(self, record: DeploymentRollbackUndo, /) -> ChangeFound:
        return still_argus_s(record, self._server, self._argus_account)

    def put_back(self, record: DeploymentRollbackUndo, mark: Mark, /) -> DeploymentRestored:
        return restore_deployment(record, self._server, mark, self._argus_account)
