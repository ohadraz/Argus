"""Making a deployment larger through the platform (spec §7.3, §12.1, §13).

The Argo CD adapter's scale-out, the port's `scale_outs` - the write tier's fourth
action, and the only one that adds something rather than restoring something.
Everything above the port sees an application name going in and a record of what
changed coming back.

Shaped like Argo CD's own scaling, which is not an endpoint of its own: `scale` is
a built-in resource action for `apps/Deployment`, the same route the restart goes
through. So this adapter learns one more action rather than a second platform,
where patching Kubernetes' own scale subresource would have put a Kubernetes
client in an adapter that has needed only Argo CD. How it is asked is the
client's (`client.ArgoCdClient`).

The count is the platform's to tell and this module's to derive. The repository
says what the deployment is asked to converge on and the platform says what it is
running, and those are different numbers the moment anybody scales - so the count
to replace is read from the live resource, doubled, and bounded by the port's
ceiling (`THE_MOST_REPLICAS_ARGUS_MAY_ASK_FOR`). Nothing above the port could have
named it honestly: a target is meaningless without the count it replaces, and an
agent asserting one would be asserting a fact no evidence in front of it carries.

Planned before it is made. The plan reads the count and whether the platform is
reconciling the application, works out the count to ask for, is dated by the
platform's own clock, and changes nothing - so a claim can carry it before
anything in the estate moves. The write takes the plan rather than working it out
again, and reads the platform once more before it writes: what it finds decides
whether the change is still to be made, was already made under this claim's mark,
or has been overtaken by somebody's change since.

Several asks rather than one, because the platform's own rules make it so. The
reconciliation is suspended before the count is written - Argo CD puts a live
replica count straight back at its next sync, so a scale-out taken under automated
sync is a mitigation with a timer on it and a service that returns to saturation
at a moment nothing in the record explains. Only then is the action run.

Reconciliation is one instance of a general rule and not the rule itself:
**anything that re-derives the state a mitigation just set has to be suspended or
changed before it is set**, and a repository is only one such thing. A live
autoscaler owns the replica count too, and re-derives it from its own metric
within a sync period.

This module deliberately does nothing about that, and the restraint is the point.
A scale-out is not the mitigation for a deployment whose count a controller is
moving - that is a different failure mode with a different answer, and the answer
patches the controller rather than working around it (`pinning.py`). A scale-out
that suspended an autoscaler to make itself stick would be one action quietly
becoming two, and it would be the wrong mode's answer arriving by the back door.
So an autoscaler here is left exactly as it was found, recorded nowhere in the
descriptor, and a scale-out aimed at a flapping deployment is left to be refuted
the way any action the evidence does not bear out is refuted: the count is
re-derived, the service does not recover, and the walk moves on.

Which is also why this mitigates without resolving, and why the descriptor it
returns records two things. The repository still asks for the size that was too
small, and reconciliation is off so that nothing re-applies it. Both have to be put
back by a withdrawal, and only this module ever knew either. It records the count
it asked for beside them, which is what that withdrawal compares the live count
with.

A withdrawal puts back only what is still Argus's, and reads the platform before
it writes to find out. A count still the one Argus asked for, under the mark of
the action that asked for it, is put back; one already back where Argus found it
needs no write; any other - the very count Argus asked for without that mark among
them - is somebody's since, and is left as they set it - with the reconciliation
Argus suspended left suspended too, because resuming it would have the platform
re-apply git over them.
Where an autoscaler owns the count, the count is the controller's whatever it
reads, and nobody's to put back: only the sync is.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from core import said_in_its_words
from mitigation_contract import (
    CapacityRestored,
    ChangeFound,
    ChangeRefused,
    Made,
    NotMade,
    OnAnApplication,
    Planned,
    ReplicaUndo,
    a_change_made_since,
    a_refusal_saying_what_it_left,
    an_exhausted_action,
)

from deployment_platform.argocd.server import (
    ArgoCdServer,
    Autoscaler,
    MarkedObject,
    MarkFound,
)
from deployment_platform.argocd.sync_switch import (
    Switch,
    is_this_claim_s,
    suspend_where_it_is_to_be,
    suspension_still_stands,
    the_switch,
    this_claim_s_suspension_stands,
    tried,
)
from deployment_platform.failures import DeploymentPlatformError
from deployment_platform.port import THE_MOST_REPLICAS_ARGUS_MAY_ASK_FOR, Mark
from deployment_platform.refusing import a_platform_refusal

logger = logging.getLogger(__name__)


class AlreadyAtItsLargest(ChangeRefused):
    """The deployment is already as large as Argus may make it.

    Raised rather than answered with a no-op, and raised *before* anything is
    changed. A caller told "done" would record a mitigation that never happened
    and then judge the service against it - and the honest account is the one a
    refusal gives: the action Argus has for this cause is exhausted, so the walk
    moves on to another candidate.

    Marked as an exhausted action on the way out, which is what lets the walk do
    that. The tool worked, the estate was read correctly, and nothing was
    changed; a caller that could not tell this from a platform it failed to reach
    would wake a human over an answer.
    """


class ScaleRefused(ChangeRefused):
    """The platform would not report the size, or would not change it."""


def _refusing(said: str, error: DeploymentPlatformError, *,
              asked_to_change: bool,
              left_behind: ReplicaUndo | None) -> ScaleRefused:
    """This module's refusal, of the kind `a_platform_refusal` decides.

    `left_behind` is what the failure cost, where it cost anything. This is the
    action most likely to fail part-way - it reads, suspends, and only then acts
    - so the suspension travels on every refusal after it, and the caller still
    knows a deployment is sitting un-reconciled.
    """
    return ScaleRefused(a_platform_refusal(
        said, error, asked_to_change=asked_to_change, left_behind=left_behind
    ))


def plan_scale_out(application: str, platform: ArgoCdServer) -> Planned[ReplicaUndo]:
    """The scale-out of `application` to make, worked out and dated - and
    nothing changed.

    Doubling rather than a figure somebody chose: what a saturated deployment
    needs is more capacity than it has, and the multiple of its current size is
    the only expression of that which does not need to know what the traffic is
    doing. Bounded by the ceiling above, which it reaches rather than exceeds.

    The count is the one the Deployment is asked to run, read from the live
    resource and not from the repository: after one scale-out the two disagree,
    and the number a doubling has to start from is the one in force. A platform
    that cannot say it is refused rather than guessed - a guess of one would
    halve a shop serving three.

    Dated by the platform's clock, read before anything it dates. A deployment
    already at the ceiling raises here, before a claim is written for it.
    """
    try:
        since = platform.now(application)
        running = platform.rollout_of(application).replicas_wanted
    except DeploymentPlatformError as error:
        raise _refusing(
            f"could not read what [{application}] is running: {said_in_its_words(error)}", error,
            asked_to_change=False, left_behind=None
        ) from error

    _refuse_where_it_is_as_large_as_it_may_be(application, running)

    try:
        was_reconciling_itself = platform.is_syncing_itself(application)
    except DeploymentPlatformError as error:
        raise _refusing(
            f"could not read whether [{application}] syncs itself: "
            f"{said_in_its_words(error)}", error,
            asked_to_change=False, left_behind=None
        ) from error

    return Planned(
        descriptor=ReplicaUndo(
            application=application,
            was_replicas=running,
            replicas_asked_for=_twice(running),
            was_reconciling_itself=was_reconciling_itself
        ),
        since=since
    )


def scale_out(planned: Planned[ReplicaUndo],
              platform: ArgoCdServer,
              mark: Mark) -> ReplicaUndo:
    """Makes the scale-out `planned` describes, where the platform still stands
    as the plan found it, and reports what that cost - every write carrying
    `mark`.

    Every comparison is made before anything is written. A count still the one
    the plan found, under no mark of this claim's, is written; the count the plan
    asked for under this claim's mark is this scale-out already made, answered
    with the plan and nothing written twice; anything else is somebody's change
    since, refused with nothing written - carrying the plan where this claim's
    marks show part of it landed. The sync switch is held to the same rule
    (`sync_switch`).

    Under an autoscaler the count is the controller's to move, so it is no
    evidence either way: this claim's mark alone says the scale-out was made, and
    a count moved since the plan is doubled from where it is now - refused as
    exhausted where that is already as large as Argus may make it.

    The plan is held to this module's own rule again here rather than trusted -
    a doubling of the count it found, within the ceiling, and larger than that
    count - and refused plainly, nothing written, where it is not: the plan is
    the caller's data, and the rule is this module's.

    A scale-out written here is answered dated by the platform's answer to it,
    on its own clock; one already made is answered undated, since the platform
    keeps no moment of its own for a patch and the mark's moment is Argus's.

    Raises rather than half-succeeding. A platform that refuses the action after
    sync was suspended leaves the suspension in place and says so - quietly
    restoring it would hide a state somebody has to know about.
    """
    descriptor = planned.descriptor
    application = descriptor.application
    found, compared = _compared_with_the_plan(planned, platform, mark)
    running, asked_for, left_behind = found.running, compared.asked_for, compared.left_behind

    if compared.made:
        logger.info("deployment already scaled out", extra={
            "application": application, "to_replicas": asked_for
        })
        # Undated: the platform keeps no moment of its own for the patch, and
        # the mark's is Argus's clock.
        return descriptor.model_copy(update={"written_at": None})

    undo, to_replicas = descriptor, asked_for

    if running != descriptor.was_replicas:
        # The autoscaler moved it since the plan, and that is its routine move
        # rather than somebody's: the scale-out doubles from where it is now.
        if left_behind is not None and running >= THE_MOST_REPLICAS_ARGUS_MAY_ASK_FOR:
            # Spent, but not untouched: this claim's suspension stands, and an
            # exhausted action says it left nothing. Refused plainly instead,
            # carrying the plan that puts it back.
            raise ScaleRefused(a_refusal_saying_what_it_left(
                f"[{application}] is running [{running}] replicas, which is as "
                f"large as Argus may make it ([{THE_MOST_REPLICAS_ARGUS_MAY_ASK_FOR}])",
                left_behind
            ))

        _refuse_where_it_is_as_large_as_it_may_be(application, running)
        to_replicas = _twice(running)
        undo = descriptor.model_copy(update={
            "was_replicas": running, "replicas_asked_for": to_replicas
        })

    suspend_where_it_is_to_be(application, compared.switch, platform, mark, _refusing_a_change)

    try:
        answered_at = platform.scale(application, to_replicas, mark)
    except DeploymentPlatformError as error:
        logger.warning("scale-out refused", extra={
            "application": application, "sync_suspended": undo.was_reconciling_itself
        })
        raise _refusing(
            f"[{application}] could not be scaled to [{to_replicas}] replicas: "
            f"{said_in_its_words(error)}",
            error,
            asked_to_change=True,
            left_behind=undo if undo.was_reconciling_itself else None
        ) from error

    logger.info("deployment scaled out", extra={
        "application": application, "from_replicas": undo.was_replicas,
        "to_replicas": to_replicas
    })

    return undo.model_copy(update={"written_at": answered_at})


def _refuse_where_it_is_as_large_as_it_may_be(application: str, running: int) -> None:
    """Raises `AlreadyAtItsLargest` where `running` is at the ceiling or past it."""
    if running >= THE_MOST_REPLICAS_ARGUS_MAY_ASK_FOR:
        raise AlreadyAtItsLargest(
            an_exhausted_action(
                f"[{application}] is running [{running}] replicas, which is as "
                f"large as Argus may make it "
                f"([{THE_MOST_REPLICAS_ARGUS_MAY_ASK_FOR}])"
            )
        )


def _refusing_a_change(said: str, error: DeploymentPlatformError) -> ScaleRefused:
    """This module's refusal of a change it asked for, with nothing before it
    left behind."""
    return _refusing(said, error, asked_to_change=True, left_behind=None)


def whether_it_was_made(planned: Planned[ReplicaUndo],
                        platform: ArgoCdServer,
                        action_id: str
                        ) -> Made[ReplicaUndo] | NotMade[ReplicaUndo]:
    """Whether the scale-out `planned` describes was made under the claim
    `action_id` - the write's own rule on the plan, with the write left out,
    for a walk resumed after the worker that claimed it died.

    Made is answered with what the write would answer, dated by the moment the
    claim's mark on the count says it was written - the only record of when,
    and `None` where the mark says none. The count still where the plan found
    it, under no mark of the claim's, is nothing landed: the write is still to
    make - carrying the plan where the claim's suspension of the sync stands,
    since that is the claim's all the same. Anything else is refused exactly as
    the write refuses it on the same estate - changed since, a read that never
    came back, a plan this module's rule does not give - since the two are one
    compare. Writes nothing.
    """
    found, compared = _compared_with_the_plan(planned, platform, action_id)

    if not compared.made:
        return NotMade[ReplicaUndo](left_behind=compared.left_behind)

    return Made[ReplicaUndo](
        descriptor=planned.descriptor.model_copy(update={"written_at": None}),
        made_at=None if found.count_marked_by is None else found.count_marked_by.written_at
    )


def still_argus_s(descriptor: ReplicaUndo,
                  platform: ArgoCdServer,
                  action_id: str) -> ChangeFound:
    """Whether the scale-out `descriptor` records is still as Argus left it -
    the write's own "made" rule, read and not acted on, for a walk resumed after
    the worker that made it died.

    The count it asked for under the claim `action_id`'s mark - or, under an
    autoscaler, the mark alone - and the sync switch where the scale-out left
    it, is still Argus's. Anything else is somebody's change since, saying what
    was found: the count moved, the count right under no mark of the claim's,
    the sync running again, or both halves gone. A read that never came back,
    and a scale-out recorded without the count it asked for, are questions
    nobody can answer. Writes nothing.
    """
    application = descriptor.application
    asked_for = descriptor.replicas_asked_for

    if asked_for is None:
        return ChangeFound(
            still_argus_s=None,
            found=f"the scale-out of [{application}] was recorded without the count it "
                  f"asked for"
        )

    try:
        found = _what_is_there(application, platform)
    except DeploymentPlatformError as error:
        logger.warning("change ownership check failed", exc_info=True,
                       extra={"application": application})
        return ChangeFound(still_argus_s=None,
                           found=f"could not read what [{application}] is now: "
                                 f"{said_in_its_words(error)}")

    compared = _compared(descriptor, asked_for, found, action_id)

    if compared.made:
        return ChangeFound(still_argus_s=True)

    return ChangeFound(
        still_argus_s=False,
        found=_what_became_of_it(descriptor, found, compared)
    )


@dataclass(frozen=True)
class _Found:
    """What the platform says of a scale-out's deployment now: the count it
    runs, its autoscaler, whether it reconciles itself, and the marks on the
    Deployment and on the Application."""

    running: int
    autoscaler: Autoscaler | None
    syncing_now: bool
    count_marked_by: MarkFound | None
    switch_marked_by: MarkFound | None


@dataclass(frozen=True)
class _Compared:
    """A scale-out's plan held against what was found: the count it asks for,
    where the sync switch stands, whether the claim's count landed, whether the
    change is made or somebody's since, and what of the claim's is out there."""

    asked_for: int
    switch: Switch
    count_landed: bool
    made: bool
    changed_since: bool
    left_behind: ReplicaUndo | None


def _what_is_there(application: str, platform: ArgoCdServer) -> _Found:
    """The reads a scale-out is compared with. Raises `DeploymentPlatformError`
    where any of them fails.

    Each mark before the value it speaks for, and the count last of all. A person's
    edit leaves the mark in place, so one made between the two reads is seen in
    the value; read the other way round, it would be written over as Argus's own.
    """
    autoscaler = platform.autoscaler_of(application)
    count_marked_by = platform.mark_on(application, MarkedObject.DEPLOYMENT)
    switch_marked_by = platform.mark_on(application, MarkedObject.APPLICATION)
    syncing_now = platform.is_syncing_itself(application)
    running = platform.rollout_of(application).replicas_wanted

    return _Found(
        running=running,
        autoscaler=autoscaler,
        syncing_now=syncing_now,
        count_marked_by=count_marked_by,
        switch_marked_by=switch_marked_by
    )


def _compared(descriptor: ReplicaUndo,
              asked_for: int,
              found: _Found,
              claim: Mark | str) -> _Compared:
    """The one rule the write, the claimed read and the performed read share:
    made is the count asked for under `claim`'s mark - under an autoscaler the
    mark alone, since the controller moves a count within a sync period of any
    write - with the switch where the change needs it; as the plan found it is
    the count it found under no mark of `claim`'s; anything else is changed
    since."""
    count_landed = is_this_claim_s(found.count_marked_by, claim)
    left_behind = descriptor if count_landed or this_claim_s_suspension_stands(
        was_reconciling_itself=descriptor.was_reconciling_itself, syncing_now=found.syncing_now,
        marked_by=found.switch_marked_by, claim=claim
    ) else None
    switch = the_switch(was_reconciling_itself=descriptor.was_reconciling_itself,
                        syncing_now=found.syncing_now,
                        marked_by=found.switch_marked_by, claim=claim)
    under_an_autoscaler = found.autoscaler is not None
    made = count_landed and (under_an_autoscaler or found.running == asked_for)
    still_as_found = not count_landed and (
        under_an_autoscaler or found.running == descriptor.was_replicas
    )
    changed_since = switch is Switch.CHANGED_SINCE or not (made or still_as_found) or (
        made and switch is Switch.TO_SUSPEND)

    return _Compared(asked_for=asked_for, switch=switch, count_landed=count_landed,
                     made=made and not changed_since, changed_since=changed_since,
                     left_behind=left_behind)


def _compared_with_the_plan(planned: Planned[ReplicaUndo],
                            platform: ArgoCdServer,
                            claim: Mark | str) -> tuple[_Found, _Compared]:
    """What the platform is now, held against `planned` for `claim` - every
    comparison the write makes before it writes, raising as it raises.

    The plan is held to this module's own rule from its own "was" first - a
    doubling, bounded by the ceiling, and larger than what it found - and
    refused plainly where it is not. A read that fails is refused as the
    platform's failure says. Somebody's change since is refused as changed
    since, carrying what of the claim's is out there - worked out before the
    refusal, so it carries it.
    """
    descriptor = planned.descriptor
    application = descriptor.application
    asked_for = descriptor.replicas_asked_for

    if asked_for is None or asked_for != _twice(descriptor.was_replicas) or (
            asked_for <= descriptor.was_replicas):
        raise ScaleRefused(a_refusal_saying_what_it_left(
            f"the scale-out of [{application}] asks for [{asked_for}] replicas from "
            f"[{descriptor.was_replicas}], which is not twice that within the "
            f"[{THE_MOST_REPLICAS_ARGUS_MAY_ASK_FOR}] Argus may ask for",
            left_behind=None
        ))

    try:
        found = _what_is_there(application, platform)
    except DeploymentPlatformError as error:
        raise _refusing(
            f"could not read what [{application}] is now: {said_in_its_words(error)}", error,
            asked_to_change=False, left_behind=None
        ) from error

    compared = _compared(descriptor, asked_for, found, claim)

    if compared.changed_since:
        raise ScaleRefused(a_change_made_since(
            _where_it_was_overtaken(descriptor, found, compared),
            compared.left_behind,
            performed=compared.count_landed
        ))

    return found, compared


def _what_became_of_it(descriptor: ReplicaUndo,
                       found: _Found,
                       compared: _Compared) -> str:
    """What was found, for a scale-out that was made and is no longer as Argus left
    it: the mark that is missing where all else stands as it was left, and
    otherwise that it does not."""
    as_it_stands = _as_it_stands(descriptor.application, found)
    the_scale_out = f"the scale-out from [{descriptor.was_replicas}] to [{compared.asked_for}]"

    if found.running == compared.asked_for and not found.syncing_now:
        return f"{as_it_stands}, {_the_missing_mark(the_scale_out, compared)}"

    return f"{as_it_stands}, which is not where {the_scale_out} left it"


def _where_it_was_overtaken(descriptor: ReplicaUndo,
                            found: _Found,
                            compared: _Compared) -> str:
    """What was found, for a scale-out somebody has overtaken since its plan.

    Where the count and the sync stand as the scale-out leaves them, only the marks
    say who put them there, so the one that is missing is what is said. Where they
    stand as the plan found them, this action's mark says it was here before
    somebody put them back. Anywhere else is where neither would have them."""
    as_it_stands = _as_it_stands(descriptor.application, found)
    the_scale_out = f"the scale-out from [{descriptor.was_replicas}] to [{compared.asked_for}]"

    if found.running == compared.asked_for and not found.syncing_now:
        return f"{as_it_stands}, {_the_missing_mark(the_scale_out, compared)}"

    if found.running == descriptor.was_replicas and (
            found.syncing_now is descriptor.was_reconciling_itself):
        undone = the_scale_out if compared.count_landed else f"the suspension for {the_scale_out}"

        return (f"{as_it_stands}, which is where {the_scale_out} found it, and by this "
                f"action's mark {undone} was made and undone since - by whom, nothing says")

    return f"{as_it_stands}, which is not where {the_scale_out} found it or would leave it"


def _the_missing_mark(the_scale_out: str, compared: _Compared) -> str:
    """What sets a count and a sync standing where the scale-out leaves them apart
    from the scale-out itself: which of the two carries no mark of this action's."""
    unmarked = [*([] if compared.count_landed else ["count"]),
                *(["sync"] if compared.switch is Switch.CHANGED_SINCE else [])]

    return (f"which is where {the_scale_out} leaves it, without this action's mark on the "
            f"{' or the '.join(unmarked)}")


def _as_it_stands(application: str, found: _Found) -> str:
    """The deployment's count and its reconciliation, as a sentence says them."""
    return (f"[{application}] is asked to run [{found.running}] replicas and "
            f"{'is' if found.syncing_now else 'is not'} syncing itself")


def restore_replica_count(descriptor: ReplicaUndo,
                          platform: ArgoCdServer,
                          mark: Mark) -> CapacityRestored:
    """Puts back both of the things a scale-out changed, where they are still
    Argus's, and says which it managed - every write carrying `mark`, as the
    scale-out's did.

    A pair rather than an exception, for the reason the rollback's restore answers
    one: a restore can half-succeed and the half that fails is the quiet one. The
    caller turns the pair into a verdict; this reports facts.

    The platform is read before anything is written, and what it says decides how
    much is. A live count still the one Argus asked for, on a Deployment carrying
    `mark`'s action, is put back. One already back where Argus found it needs no
    write, and counts as put back. Any other is somebody's change since: nothing is
    written, sync is not resumed, and the answer says what was found and whether
    Argus's suspension still stands. Writing over it would be this module deciding
    that somebody else's change should not stand, which is not its question to
    answer.

    Both the count and the mark, because neither says it alone: a person can set
    the very count Argus asked for, and a person's edit leaves Argus's mark where
    it was. Every count Argus writes carries its mark in the same patch, so the
    count without the mark is never Argus's own. The mark is read first and the
    count last, so a count somebody sets in between is seen, and left.

    Where an autoscaler owns the count, no count is written whatever it reads: a
    figure written here would be re-derived within a sync period, and a count a
    controller replaces is one Argus is not responsible for. The sync Argus
    suspended is still Argus's, and is resumed; the answer says the count was left
    to its autoscaler.

    A read that never came back writes nothing and claims nothing - neither half
    back, nothing found - and neither does a descriptor recorded without the count
    it asked for, since whether the live count is still Argus's cannot be asked
    without it. A put-back made blind is the one the check exists to prevent.

    The count first and reconciliation second, which is the order that leaves
    nothing to chance. Re-enabling sync first would have the platform set the
    count back on its own - to the same number, and unverifiably, at a moment
    nothing here chose.
    """
    application = descriptor.application
    asked_for = descriptor.replicas_asked_for

    if asked_for is None:
        logger.error("replica count not restored: whose change it is cannot be told", extra={
            "application": application, "missing": "replicas_asked_for"
        })
        return _said(_nothing_established(), application)

    try:
        autoscaler = platform.autoscaler_of(application)
    except DeploymentPlatformError:
        logger.exception("restore check failed",
                         extra={"application": application, "read": "the autoscaler"})
        return _said(_nothing_established(), application)

    if autoscaler is not None:
        logger.info("replica count left to its autoscaler", extra={
            "application": application, "autoscaler": autoscaler.name
        })
        return _with_reconciliation_put_back(descriptor, platform, mark, count=True,
                                       left_to_its_autoscaler=True)

    try:
        marked_by = platform.mark_on(application, MarkedObject.DEPLOYMENT)
        running = platform.rollout_of(application).replicas_wanted
    except DeploymentPlatformError:
        logger.exception("restore check failed",
                         extra={"application": application, "read": "the count and its mark"})
        return _said(_nothing_established(), application)

    if running == asked_for:
        if not is_this_claim_s(marked_by, mark):
            return _left_as_somebody_set_it(
                f"[{application}] is asked to run [{running}] replicas, which is the "
                f"count Argus asked for, without this action's mark on it",
                descriptor, platform
            )

        return _with_reconciliation_put_back(
            descriptor, platform, mark,
            count=tried(
                application, "count",
                lambda: platform.scale(application, descriptor.was_replicas, mark),
                logger
            )
        )

    if running == descriptor.was_replicas:
        # Already where Argus found it, whoever put it there: nothing is written
        # for the count, and it counts as put back.
        return _with_reconciliation_put_back(descriptor, platform, mark, count=True)

    return _left_as_somebody_set_it(
        f"[{application}] is asked to run [{running}] replicas, which is neither "
        f"the [{descriptor.was_replicas}] Argus found nor the [{asked_for}] it asked for",
        descriptor, platform
    )


def _with_reconciliation_put_back(descriptor: ReplicaUndo,
                            platform: ArgoCdServer,
                            mark: Mark, *,
                            count: bool,
                            left_to_its_autoscaler: bool = False) -> CapacityRestored:
    """The answer once the count's half is settled as `count`: the sync resumed
    where Argus suspended it, carrying `mark`."""
    application = descriptor.application

    if not descriptor.was_reconciling_itself:
        # It was already off when Argus found it, so leaving it off *is* the
        # restore. Turning it on because that is the usual arrangement would be
        # Argus starting something it did not stop.
        return _said(
            CapacityRestored(count_put_back=count, reconciliation_put_back=True,
                             count_left_to_its_autoscaler=left_to_its_autoscaler),
            application
        )

    return _said(
        CapacityRestored(
            count_put_back=count,
            reconciliation_put_back=tried(
                application, "automated sync",
                lambda: platform.resume_sync(application, mark),
                logger
            ),
            count_left_to_its_autoscaler=left_to_its_autoscaler
        ),
        application
    )


def _left_as_somebody_set_it(because: str,
                             descriptor: ReplicaUndo,
                             platform: ArgoCdServer) -> CapacityRestored:
    """The answer for a count somebody changed since: nothing written, sync not
    resumed, `because` said - and whether the reconciliation Argus suspended
    still stands (`suspension_still_stands`). Where that cannot be read, the
    answer claims nothing.
    """
    application = descriptor.application
    still_suspended = suspension_still_stands(
        application, platform, logger,
        was_reconciling_itself=descriptor.was_reconciling_itself)

    if still_suspended is None:
        return _said(_nothing_established(), application)

    return _said(
        CapacityRestored(
            count_put_back=False,
            reconciliation_put_back=False,
            left_because=because,
            reconciliation_still_suspended=still_suspended
        ),
        application
    )


def _nothing_established() -> CapacityRestored:
    """The answer where whose the count is could not be found out: nothing
    written, neither half back, nothing found."""
    return CapacityRestored(count_put_back=False, reconciliation_put_back=False)


def _said(restored: CapacityRestored, application: str) -> CapacityRestored:
    """`restored`, once the log has been told how much of it there is."""
    if restored.left_because is not None:
        logger.warning("replica count left as somebody set it", extra={
            "application": application,
            "found": restored.left_because,
            "reconciliation_still_suspended": restored.reconciliation_still_suspended
        })
    elif restored.count_put_back and restored.reconciliation_put_back:
        logger.info("replica count restored", extra={"application": application})
    else:
        logger.warning("replica count not fully restored", extra={
            "application": application,
            "count_put_back": restored.count_put_back,
            "reconciliation_put_back": restored.reconciliation_put_back
        })

    return restored


def _twice(replicas: int) -> int:
    """Double the count, up to the ceiling and never past it."""
    return min(replicas * 2, THE_MOST_REPLICAS_ARGUS_MAY_ASK_FOR)


class ScaleOutsOnArgoCd:
    """The port's `scale_outs` on one Argo CD server: each question answered by
    the function of this module that asks the server."""

    def __init__(self, server: ArgoCdServer) -> None:
        self._server = server

    def plan(self, asked: OnAnApplication, /) -> Planned[ReplicaUndo]:
        return plan_scale_out(asked.application, self._server)

    def make(self, planned: Planned[ReplicaUndo], mark: Mark, /) -> ReplicaUndo:
        return scale_out(planned, self._server, mark)

    def was_made(self,
                 planned: Planned[ReplicaUndo],
                 action_id: str,
                 /) -> Made[ReplicaUndo] | NotMade[ReplicaUndo]:
        return whether_it_was_made(planned, self._server, action_id)

    def still_argus_s(self, record: ReplicaUndo, action_id: str, /) -> ChangeFound:
        return still_argus_s(record, self._server, action_id)

    def put_back(self, record: ReplicaUndo, mark: Mark, /) -> CapacityRestored:
        return restore_replica_count(record, self._server, mark)
