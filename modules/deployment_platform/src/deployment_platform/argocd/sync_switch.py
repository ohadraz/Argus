"""Where a planned change finds the platform's sync switch, compared with its plan,
and where its put-back finds it.

One rule for every action that suspends reconciliation before it changes live
state - the rollback, the scale-out and both pins - because the switch is one
switch, and four readings of it would come to say four things.

The plan recorded whether the platform was reconciling the application, and the
Application carries the mark of whatever last wrote the switch. Read together:

- found reconciling, still reconciling, under no mark of this claim's: the
  suspension is still to be written;
- found reconciling, off under this claim's mark: this claim suspended it, and
  the switch is where the change needs it;
- found off, still off: there was never anything to suspend;
- anything else is somebody's change since - a switch turned off under no mark of
  this claim's, one turned back on after this claim turned it off, or one turned
  on that the plan found off.

The put-back reads it once more, where it leaves a change as somebody set it:
whether the suspension it would have resumed still stands. Each step it writes
is tried alone, so one that fails leaves the other to be tried and said.

Here inside the adapter rather than in a `ReconciliationGuard` wrapped around
the port (spec §7.3): a platform that does not reconcile has none of this code
because its adapter has no such rule. A wrapper outside would split each change
across two layers that must agree - whether to pause turns on the change's own
plan and on Argus's mark on the application, and a put-back answers for both
halves at once. A second platform that reconciles is when the rule moves out to
be shared.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from enum import Enum, auto

from core import said_in_its_words
from mitigation_contract import PlatformUndo

from deployment_platform.argocd.logged import whose_it_is
from deployment_platform.argocd.server import ArgoCdServer, MarkFound
from deployment_platform.failures import DeploymentPlatformError
from deployment_platform.port import Mark


class Switch(Enum):
    """Where the sync switch stands for a change about to be written."""

    # Reconciling, as the plan found it: the change suspends it first.
    TO_SUSPEND = auto()
    # Already where the change needs it: off, by this claim or from before it.
    AS_NEEDED = auto()
    # Somebody else's switch since the plan.
    CHANGED_SINCE = auto()


def the_switch(*,
               was_reconciling_itself: bool,
               syncing_now: bool,
               marked_by: MarkFound | None,
               claim: Mark | str) -> Switch:
    """Where the switch stands, given what the plan found (`was_reconciling_itself`),
    what it reads now, and the mark the Application carries - compared with
    `claim`: the mark a write is made under, or the claim's id alone for a read
    that writes nothing."""
    this_claim_s = is_this_claim_s(marked_by, claim)

    if not was_reconciling_itself:
        return Switch.CHANGED_SINCE if syncing_now else Switch.AS_NEEDED

    if syncing_now:
        return Switch.CHANGED_SINCE if this_claim_s else Switch.TO_SUSPEND

    return Switch.AS_NEEDED if this_claim_s else Switch.CHANGED_SINCE


def this_claim_s_suspension_stands(*,
                                   was_reconciling_itself: bool,
                                   syncing_now: bool,
                                   marked_by: MarkFound | None,
                                   claim: Mark | str) -> bool:
    """Whether a suspension this claim wrote is in place now - which a refusal
    then carries, since only the plan says how to put it back."""
    return was_reconciling_itself and not syncing_now and is_this_claim_s(marked_by, claim)


def is_this_claim_s(marked_by: MarkFound | None, claim: Mark | str) -> bool:
    """Whether the mark found on an object names `claim` - a write's mark, or a
    read's claim by its id. The moment a mark says it was written plays no part:
    whose a change is does not wait on when."""
    action_id = claim.action_id if isinstance(claim, Mark) else claim

    return marked_by is not None and marked_by.action_id == action_id


def suspend_where_it_is_to_be(service: str,
                              switch: Switch,
                              platform: ArgoCdServer,
                              mark: Mark,
                              refusing: Callable[[str, DeploymentPlatformError], Exception]
                              ) -> None:
    """The suspension, carrying `mark`, where `switch` says it is still to be
    written - and the action's own refusal (`refusing`, handed what to say and the
    platform's failure) where the platform will not take it.

    Apart from the reads before it, because this is the first change an action
    asks for: a failure here may have suspended the sync, where a read cannot.
    """
    if switch is not Switch.TO_SUSPEND:
        return

    try:
        platform.suspend_sync(service, mark)
    except DeploymentPlatformError as error:
        raise refusing(
            f"could not suspend the sync of [{service}]: {said_in_its_words(error)}", error
        ) from error


def suspension_still_stands(record: PlatformUndo,
                            platform: ArgoCdServer,
                            logger: logging.Logger) -> bool | None:
    """Whether the reconciliation Argus suspended for the change `record` tells of still
    stands, where somebody set it since - read from the platform, `None` where the read fails.

    Read rather than taken from the descriptor, because only the platform knows:
    a person who reverted in git and turned sync back on has ended Argus's
    suspension themselves, and sync that was off before Argus came was never
    Argus's to have suspended. A read that fails establishes nothing, and is
    told to the action's own `logger`, as everything else of its put-back is.
    """
    try:
        syncing_now = platform.is_syncing_itself(record.service)
    except DeploymentPlatformError:
        logger.exception("restore check failed",
                         extra={**whose_it_is(record), "read": "automated sync"})
        return None

    return record.was_reconciling_itself and not syncing_now


def tried(record: PlatformUndo,
          step: str,
          call: Callable[[], object],
          logger: logging.Logger) -> bool:
    """Whether one step of putting back what `record` tells of - `call` - was made, a
    failure told to the action's own `logger` with the `step` it was rather than raised, so the
    step after it is still tried and the answer says which half is back."""
    try:
        call()
    except Exception:
        logger.exception("restore step failed",
                         extra={**whose_it_is(record), "step": step})
        return False

    return True
