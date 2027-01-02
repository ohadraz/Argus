"""The kind of action taken on the flag provider: a flag put to the state it was in."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from functools import partial
from typing import override

from core import Now, said_in_its_words, utc_now
from evidence_contract import flag_state_name
from mitigation_contract import (
    FLAG_CHANGES,
    ChangeFound,
    ChangeRefusalKind,
    ChangeRefused,
    FlagUndo,
    OnAFlag,
    Planned,
    RevertFeatureFlag,
    UndoDescriptor,
    WriteTierUnreachable,
)

from mitigation.actions import UndoAttempt, Undone
from mitigation.arriving import Arrival, HasArrived, an_action_in_force_at_once
from mitigation.kinds.kind import LeavesAChange
from mitigation.tier_ports import PerformingWrites, PuttingBack, RolloutReader

logger = logging.getLogger(__name__)


class RevertFeatureFlagKind(LeavesAChange[RevertFeatureFlag, OnAFlag, FlagUndo]):
    """Setting a flag to a state, and setting it back.

    `takes` is how long after its write a flag is in force on the service, and `now`
    the clock that is counted on: nothing, for a service that reads its flags on every
    request, and otherwise as long as the service holds what it read.
    """

    its = FLAG_CHANGES

    def __init__(self, takes: timedelta = timedelta(0), now: Now = utc_now) -> None:
        self._takes = takes
        self._now = now

    @override
    def asks(self, action: RevertFeatureFlag, /) -> OnAFlag:
        return OnAFlag(flag=action.flag, service=action.service, enabled=action.enabled)

    @override
    def said(self, action: RevertFeatureFlag, descriptor: FlagUndo, /) -> str:
        return f"set flag [{action.flag}] {flag_state_name(enabled=action.enabled)}"

    def still_argus_s(self,
                      planned: Planned[FlagUndo] | None,
                      descriptor: FlagUndo,
                      writes: PerformingWrites, /) -> ChangeFound:
        # A flag's history is read from the plan's own read, so a claim that
        # kept no plan leaves nothing to read it from.
        if planned is None:
            return ChangeFound(
                still_argus_s=None,
                found=f"the claim on flag [{descriptor.flag}] keeps no plan to read its "
                      f"history from"
            )

        return writes.flag_still_argus_s(planned, descriptor)

    def intent(self, action: RevertFeatureFlag, /) -> str:
        return f"set flag [{action.flag}] {flag_state_name(enabled=action.enabled)}"

    def arrival(self, action: RevertFeatureFlag, left_behind: UndoDescriptor | None,
                rollouts: RolloutReader, /) -> HasArrived:
        """Nothing to wait for where the service reads its flags fresh on every
        request, and otherwise for as long as it holds them.

        Counted from when the arrival is asked for, which follows the write. So a walk
        resumed on a flag already written waits the whole of it again: later than it
        had to, and never too early.
        """
        return self._in_force_once_the_service_reads_it()

    def put_back_arrival(self, descriptor: FlagUndo, rollouts: RolloutReader, /) -> HasArrived:
        """As long as the change itself took: a flag put back is a flag written."""
        return self._in_force_once_the_service_reads_it()

    def _in_force_once_the_service_reads_it(self) -> HasArrived:
        if not self._takes:
            return an_action_in_force_at_once

        return partial(self._how_the_flag_is_arriving, in_force_at=self._now() + self._takes)

    def _how_the_flag_is_arriving(self, *, in_force_at: datetime) -> Arrival:
        return Arrival.ARRIVED if self._now() >= in_force_at else Arrival.STILL_ARRIVING

    def undo(self, descriptor: FlagUndo, putting_back: PuttingBack, /) -> UndoAttempt:
        """Puts one flag back, where it is still Argus's to put back.

        Whether anybody but Argus changed it since is asked of the provider's
        event log, and nothing else can answer it - current state cannot, since
        a flag somebody switched and switched back reads exactly like one nobody
        touched, and the provider serves current state from a cache that lags
        the change that matters most. A read that failed is nobody can say, as
        the tier's own answer of nobody can say is: neither is "nobody has been
        in here", and the difference is putting a change back or overwriting a
        person.

        Put back as an action sets a flag: planned, and the plan written. The
        tier writes a flag only from a plan, and a put-back has no claim to have
        carried one, so the plan is read here - before the event log is asked,
        and its answer held until the log has answered. In that order no change
        falls between the two reads: one made before the question is one the
        question sees, and one made since the plan's read is one the write
        refuses. The other way about, a flag somebody changed after the question
        and before the plan is planned from as though Argus had left it so.

        What the plan answered is looked at only once nobody but Argus is known
        to have changed the flag, whichever answer it was: a plan that failed
        says nothing of a flag that is somebody else's by then. A flag the plan
        found already in the state asked for is put back, with nothing written:
        nobody but Argus has changed it since Argus set it, so a flag already
        back can only be Argus's own put-back having landed - one whose answer
        was lost, asked again - and refusing it as spent would report a change
        that is back where Argus found it as one nobody can account for.
        """
        flag = descriptor.flag
        was_enabled = descriptor.was_enabled
        written_at = descriptor.written_at

        if written_at is None:
            logger.warning("flag change carries no write time", extra={"subject": flag})

            return UndoAttempt(
                subject=flag,
                outcome=Undone.NOT_ESTABLISHED,
                detail=(
                    "was not written: the change does not record when Argus made it, "
                    "so whether anybody has changed it since cannot be asked"
                )
            )

        planned: Planned[FlagUndo] | None = None
        not_planned: Exception | None = None

        try:
            planned = putting_back.plan(
                self.its, OnAFlag(flag=flag, service=descriptor.service, enabled=was_enabled)
            )
        except ChangeRefused as refused:
            # Spent is already back, which is as asked if nobody else did it.
            if refused.kind is not ChangeRefusalKind.EXHAUSTED:
                not_planned = refused
        except WriteTierUnreachable:
            raise
        except Exception as failed:
            not_planned = failed

        try:
            changed = putting_back.was_flag_changed_by_others_since(
                descriptor.service, flag, written_at
            )
        except WriteTierUnreachable:
            raise
        except Exception:
            logger.warning("flag history could not be read", exc_info=True,
                           extra={"flag": flag})
            changed = None

        if changed is None:
            logger.warning("outside change could not be established", extra={"subject": flag})

            return UndoAttempt(
                subject=flag,
                outcome=Undone.NOT_ESTABLISHED,
                detail=(
                    "was not written: whether anybody changed it since Argus set it "
                    "could not be established"
                )
            )

        if changed:
            logger.info("flag left as found", extra={"subject": flag})

            return UndoAttempt(
                subject=flag,
                outcome=Undone.LEFT_AS_FOUND,
                detail=(
                    "was left as found: it has been changed from outside since Argus "
                    "set it"
                )
            )

        if not_planned is not None:
            return _not_put_back(descriptor, not_planned)

        try:
            if planned is not None:
                putting_back.make(self.its, planned)
        except WriteTierUnreachable:
            raise
        except Exception as error:
            return _not_put_back(descriptor, error)

        return UndoAttempt(
            subject=flag,
            outcome=Undone.RESTORED,
            detail=f"was put back {flag_state_name(enabled=was_enabled)}"
        )

    def put_back_as(self, descriptor: FlagUndo, /) -> str:
        return flag_state_name(enabled=descriptor.was_enabled)


def _not_put_back(descriptor: FlagUndo, because: Exception) -> UndoAttempt:
    """A flag that is still Argus's and could not be put back, `because` being what its
    plan or its write raised."""
    logger.warning("restore failed", exc_info=because, extra={"subject": descriptor.flag})

    return UndoAttempt(
        subject=descriptor.flag,
        outcome=Undone.NOT_ESTABLISHED,
        detail=(
            f"could not be put back {flag_state_name(enabled=descriptor.was_enabled)}: "
            f"{said_in_its_words(because)}"
        )
    )
