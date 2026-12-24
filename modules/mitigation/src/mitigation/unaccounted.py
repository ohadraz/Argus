"""Putting back a change nobody can account for: a claim its worker never
answered, or a write whose answer was lost (spec §7.3).

The plan such a row holds is what Argus set out to do and never what it did. So
the estate is asked first whether the change was made, with that plan, and what
it answers decides what is put back. Handed to a put-back unasked, the plan of a
change that never landed turns back on a sync somebody else switched off.

Beside `kinds` rather than in it, because this is a decision over the kinds and
no kind of its own: which one it is about is read off the plan, as it is for any
change put back.
"""

from __future__ import annotations

import logging
from typing import Any, NamedTuple, assert_never

from core import said_in_its_words
from core.replay import Replay
from mitigation_contract import (
    AcceleratorPinUndo,
    AutoscalerUndo,
    ChangeRefusalKind,
    ChangeRefused,
    DeploymentRollbackUndo,
    FlagUndo,
    Made,
    NotMade,
    Planned,
    ReplicaUndo,
    UndoDescriptor,
    Undone,
    said_of_its_sync,
)

from mitigation.actions import UndoAttempt
from mitigation.kinds import kind_undoing, undo_change
from mitigation.receipting import receipted_writes
from mitigation.tools import PerformingWrites, PuttingBack

__all__ = ["undo_unaccounted_change"]

logger = logging.getLogger(__name__)


class _Subject(NamedTuple):
    """What a plan was to change, and what a put-back that writes nothing says
    of the reconciliation: that nothing of Argus's stops it, or - for a flag,
    which suspends none - nothing."""

    name: str
    reconciliation_put_back: bool | None


def undo_unaccounted_change(planned: Planned[UndoDescriptor],
                            kept: UndoDescriptor | None,
                            /,
                            *,
                            writes: PerformingWrites,
                            putting_back: PuttingBack,
                            replay: Replay) -> UndoAttempt:
    """Asks the estate whether the change `planned` describes was made, and puts
    back what it says is out there.

    `planned` is the plan the claim stored, and `kept` what the row says was
    left behind, where a refusal or an earlier read said so. The question is the
    one a resumed walk asks of its claim, acting for the claim's own action: the
    tier tells Argus's change from a person's by that action's mark.

    Made, it is put back as any change is. Not made, only the suspension made
    for it is lifted, where that still stands. Where the subject was changed
    since, what the refusal says of Argus's is out there is put back on
    a put-back's own terms, which leave a person's value alone, and with nothing
    said it is left as found. Where nobody can say, what is known to have been
    left is put back - what this answer carried before what the row keeps, since
    it is the newer - and with neither, nothing is, and that is what is said.

    Nothing raises but a lost run, for `undo_change`'s reason: one change nobody
    can read must not stop the others being put back. `replay` is the incident's
    receipts: the question keeps one there, as each call of the put-back does.
    """
    subject = _what_was_to_be_changed(planned.descriptor)

    try:
        answer: Made[Any] | NotMade[Any] = kind_undoing(
            planned.descriptor
        ).whether_it_was_made(planned, receipted_writes(writes, replay))
    except Exception as error:
        carried = error.undo_descriptor if isinstance(error, ChangeRefused) else None

        if isinstance(error, ChangeRefused) and error.kind is ChangeRefusalKind.CHANGED_SINCE:
            if carried is not None:
                return undo_change(carried, putting_back, replay=replay)

            logger.info("unaccounted change left as found", extra={"subject": subject.name})

            return UndoAttempt(
                subject=subject.name,
                outcome=Undone.LEFT_AS_FOUND,
                detail=f"was left as found: {said_in_its_words(error)}",
                reconciliation_put_back=subject.reconciliation_put_back
            )

        logger.warning("whether an unaccounted change was made could not be read",
                       exc_info=True, extra={"subject": subject.name})

        return _where_nobody_can_say(
            subject, planned.descriptor, said_in_its_words(error),
            carried if carried is not None else kept, putting_back, replay
        )

    match answer:
        case Made():
            return undo_change(answer.descriptor, putting_back, replay=replay)
        case NotMade():
            return _where_it_was_not_made(subject, answer.left_behind, putting_back, replay)
        case _:
            assert_never(answer)


def _where_it_was_not_made(subject: _Subject,
                           left_behind: UndoDescriptor | None,
                           putting_back: PuttingBack,
                           replay: Replay) -> UndoAttempt:
    """The suspension made for the change lifted, where it still stands, and
    nothing put back where nothing does.

    Put back through the kind's own put-back, which writes nothing to a subject
    it finds where the plan found it and resumes the reconciliation. Its words
    are of a change put back, and none was made, so a restore is said in words
    of its own; any other answer says what stood in the way, and stands."""
    if left_behind is None:
        return UndoAttempt(
            subject=subject.name,
            outcome=Undone.NO_UNDO_WAS_OWED,
            detail="was found without the change Argus had set out to make, so nothing "
                   "was put back",
            reconciliation_put_back=subject.reconciliation_put_back
        )

    attempt = undo_change(left_behind, putting_back, replay=replay)

    if attempt.outcome is not Undone.RESTORED:
        return attempt

    return _said_instead(
        attempt,
        "was not changed, and its automated sync, which Argus had suspended to change "
        "it, was restored"
    )


def _where_nobody_can_say(subject: _Subject,
                          change: UndoDescriptor,
                          because: str,
                          left_behind: UndoDescriptor | None,
                          putting_back: PuttingBack,
                          replay: Replay) -> UndoAttempt:
    """What is known to have been left put back, though whether the change was
    made could not be read - `because`, in the tier's own words - and nothing
    written where nothing is known to have been.

    The suspension comes before the change, so where nobody can say whether the
    change was made, nobody can say of the suspension either, and that is said
    too: a deployment left with its sync suspended receives nothing anybody
    ships to it, whatever became of the change."""
    if left_behind is None:
        return UndoAttempt(
            subject=subject.name,
            outcome=Undone.NOT_ESTABLISHED,
            detail=f"may have been changed: whether it was could not be read ({because})"
                   f"{said_of_its_sync(change)}"
        )

    attempt = undo_change(left_behind, putting_back, replay=replay)

    if attempt.outcome is not Undone.RESTORED:
        return attempt

    return _said_instead(
        attempt,
        f"was put back as Argus found it, though whether its change was made could not "
        f"be read ({because})"
    )


def _said_instead(attempt: UndoAttempt, detail: str) -> UndoAttempt:
    """The same put-back in other words, the ending its kind gave it gone with
    the words it belonged to."""
    return attempt.model_copy(update={"detail": detail, "said_as": None})


def _what_was_to_be_changed(descriptor: UndoDescriptor) -> _Subject:
    """The subject a put-back of `descriptor` would name. Exhaustive, so a
    further kind of change is a type error here."""
    match descriptor:
        case FlagUndo():
            return _Subject(name=descriptor.flag, reconciliation_put_back=None)
        case (DeploymentRollbackUndo() | ReplicaUndo() | AutoscalerUndo()
              | AcceleratorPinUndo()):
            return _Subject(name=descriptor.application, reconciliation_put_back=True)
        case _:
            assert_never(descriptor)
