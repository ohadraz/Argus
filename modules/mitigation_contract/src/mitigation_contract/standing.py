"""Whether a change of Argus's still stands, as a value, and the sentence the
write-up, Code-Fix and whoever reads the incident's page are told it in.

Here rather than with any of them because all ask it of one row: the postmortem's
writer, the walk telling Code-Fix what it did, and the page. None works it out again.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Final, assert_never

from mitigation_contract.action import Verdict
from mitigation_contract.taken_action import ActionProgress, TakenAction
from mitigation_contract.undo_descriptor import (
    AcceleratorPinUndo,
    AutoscalerUndo,
    DeploymentRollbackUndo,
    FlagUndo,
    ReplicaUndo,
    UndoDescriptor,
)
from mitigation_contract.undone import Undone

# How a change is said that leaves nothing to put back - also what is said of the
# action's kind beside it, which a table saying both reads to say it once.
NOTHING_LEFT_TO_PUT_BACK: Final = "nothing to put back"

# Why a change was left as it was found: changed since, and not said by whom,
# which the row does not keep and the estate cannot always say. A suspension an
# earlier cleanup lifted, and stopped before writing so, was Argus's own doing,
# and a rollback whose sync the platform's own timeout stopped is left so too.
_CHANGED_SINCE_ARGUS_SET_IT: Final = "it had been changed since Argus set it"


class ChangeMade(StrEnum):
    """Whether the change an action was taken to make was made.

    `NEVER_SEEN_IN_EFFECT` is a flag's alone: its undo is its own write and nothing
    changes before it, so a row carrying one was taken by the provider, though its
    attempt ended without seeing the flag evaluate so.
    """

    MADE = "made"
    NEVER_SEEN_IN_EFFECT = "never-seen-in-effect"
    NOT_MADE = "not-made"
    NOT_KNOWN = "not-known"


class ChangeStanding(StrEnum):
    """How what an action changed stands, by the last thing Argus did or found.

    Of the change where it was made, and of whatever its attempt changed on the
    way where it was not: a suspension before a rollback that was refused.

    `LEFT_STANDING` is left as found with the reconciliation Argus suspended still
    suspended. `NOT_PUT_BACK` is a change found not to help whose put-back never
    ran, because the incident was ended first. `NOT_THERE` is one nobody could
    account for, asked after and not found. `MAY_STILL_BE_IN_PLACE` is one with
    no word of what became of it: a change is put back before its verdict is
    written, so a worker that died in between left it back and said nothing.
    `NOTHING_TO_PUT_BACK` is a kind that leaves nothing - a restart, a discard.
    `NOT_KNOWN` is an attempt that failed with nobody able to say whether it
    changed anything.
    """

    PUT_BACK = "put-back"
    LEFT_AS_FOUND = "left-as-found"
    LEFT_STANDING = "left-standing"
    NOT_PUT_BACK = "not-put-back"
    NOT_THERE = "not-there"
    STILL_IN_PLACE = "still-in-place"
    MAY_STILL_BE_IN_PLACE = "may-still-be-in-place"
    NOTHING_CHANGED = "nothing-changed"
    NOTHING_TO_PUT_BACK = "nothing-to-put-back"
    NOT_KNOWN = "not-known"


@dataclass(frozen=True)
class HowItStands:
    """Whether an action's change was made, and how it stands. Two values because
    they are answered apart: what nobody can say was made can still be known to
    have been put back."""

    made: ChangeMade
    now: ChangeStanding


def how_it_stands(taken_action: TakenAction) -> HowItStands:
    """Whether an action's change was made and how it stands, off its row alone.

    Read off what putting it back did, wherever that settled it, and never off the
    verdict or how far the attempt got: read by those, a change the cleanup put
    back is still in place, and a refuted one whose put-back never ran is back.
    """
    taken_action = as_it_was_found(taken_action)

    return HowItStands(made=_whether_it_was_made(taken_action),
                       now=_how_it_stands_now(taken_action))


def as_it_was_found(taken_action: TakenAction) -> TakenAction:
    """The row as it reads once the cleanup has answered for it: a change nobody
    could account for, asked after when its incident was unwound. Every other
    row as it is, one the cleanup never answered for included.

    Not found, what that says of whether it was made is its kind's
    (`_would_show_it_was_undone`). A change to a deployment was never made, and
    left nothing: the row keeps how far its attempt got, which is as much as
    that attempt could say, and read by it alone the document says nobody knows,
    and that there is something to put back. A flag's change may have been made
    and put back by a cleanup that stopped before writing so, and stays in doubt.

    On every other answer it stays in doubt too, and is read as that alone,
    however its attempt ended. A write whose answer was lost says not performed
    on its row, and read by it the document says the change was not made, beside
    what the cleanup did with a change that may have been.

    Only a kind with a way back. A discard owes no undo either, and what it may
    have removed is still in doubt."""
    if (taken_action.undone is None
            or not taken_action.has_a_way_back
            or not taken_action.nobody_can_account_for_it()):
        return taken_action

    if (taken_action.undone is Undone.NO_UNDO_WAS_OWED
            and taken_action.planned is not None
            and _would_show_it_was_undone(taken_action.planned.descriptor)):
        return taken_action.model_copy(update={
            "progress": ActionProgress.NOT_PERFORMED,
            "left_behind_known": True,
            "undo_descriptor": None
        })

    return taken_action.model_copy(update={"progress": ActionProgress.UNKNOWN})


def what_became_of(taken_action: TakenAction) -> str:
    """Whether an action's change still stands (`how_it_stands`), as Code-Fix is
    told it, as the postmortem is written and as the incident's page shows it: told
    in any other words, they say one action two ways.

    A change put back, or left as found, says that it did not help where it was
    judged so. The verdict is the row's own and no part of how the change stands,
    which is why it is read here.
    """
    stands = how_it_stands(taken_action)
    did_not_help = (taken_action.outcome is Verdict.REFUTED
                    and stands.made in (ChangeMade.MADE, ChangeMade.NOT_KNOWN))

    match stands.now:
        case ChangeStanding.PUT_BACK:
            if did_not_help:
                return "put back when it did not help"

            return _beside_whether_it_was_made(
                stands.made,
                "put back",
                on_the_way="was put back",
                # What was put back is whatever it changed: the cleanup may have
                # found the change, or only the sync stopped for it, and the row
                # does not keep which.
                in_doubt="whatever it changed was put back"
            )
        case ChangeStanding.LEFT_AS_FOUND:
            if did_not_help:
                return f"left as found when it did not help: {_CHANGED_SINCE_ARGUS_SET_IT}"

            return _beside_whether_it_was_made(
                stands.made,
                f"left as found: {_CHANGED_SINCE_ARGUS_SET_IT}",
                on_the_way=f"was left as found: {_CHANGED_SINCE_ARGUS_SET_IT}",
                in_doubt="left as found: it had been changed since Argus planned its change"
            )
        case ChangeStanding.LEFT_STANDING:
            # Not said to be put back, nor still in place: a reader would take the
            # subject for Argus's, or go looking for a change of Argus's to undo,
            # and miss that sync is still off.
            in_doubt = stands.made is ChangeMade.NOT_KNOWN

            return (f"{'not known whether it was made; ' if in_doubt else ''}"
                    f"left as it was found, changed since Argus "
                    f"{'planned its change' if in_doubt else 'set it'}, and the automated "
                    f"sync Argus suspended is still suspended: resuming it would "
                    f"overwrite what was found")
        case ChangeStanding.NOT_PUT_BACK:
            return ("did not help, and was not put back: the incident was ended before "
                    "it could be, so it is still in place")
        case ChangeStanding.NOT_THERE:
            return ("the change was not there when Argus asked after it, so nothing "
                    "was put back")
        case ChangeStanding.STILL_IN_PLACE:
            return _beside_whether_it_was_made(
                stands.made,
                "still in place",
                on_the_way="is still in place",
                in_doubt="what it changed on the way is still in place"
            )
        case ChangeStanding.MAY_STILL_BE_IN_PLACE:
            return ("not known whether it was made" if stands.made is ChangeMade.NOT_KNOWN
                    else "may still be in place")
        case ChangeStanding.NOTHING_CHANGED:
            return "nothing was changed"
        case ChangeStanding.NOTHING_TO_PUT_BACK:
            return NOTHING_LEFT_TO_PUT_BACK
        case ChangeStanding.NOT_KNOWN:
            return "not known whether anything was changed"
        case _:
            assert_never(stands.now)


def _beside_whether_it_was_made(made: ChangeMade, stands: str, *,
                                on_the_way: str, in_doubt: str) -> str:
    """How a change stands, after whether it was made where that has to be said:
    `stands` of the change itself, `on_the_way` of what an attempt changed without
    making it, and `in_doubt` where nobody can say which."""
    match made:
        case ChangeMade.MADE:
            return stands
        case ChangeMade.NEVER_SEEN_IN_EFFECT:
            return f"made at the provider but never seen in effect; {stands}"
        case ChangeMade.NOT_MADE:
            return f"not made; what it changed on the way {on_the_way}"
        case ChangeMade.NOT_KNOWN:
            return f"not known whether it was made; {in_doubt}"
        case _:
            assert_never(made)


def _whether_it_was_made(taken_action: TakenAction) -> ChangeMade:
    """Whether the change was made, off a row read as the cleanup left it.

    An action never performed was not made only where its row knows what the
    attempt left. A change request whose answer was lost, or a failure that said
    nothing of the estate, leaves it in doubt."""
    made = taken_action.its_change_was_made()
    if made:
        return ChangeMade.MADE

    if made is False and isinstance(taken_action.undo_descriptor, FlagUndo):
        return ChangeMade.NEVER_SEEN_IN_EFFECT

    if taken_action.nobody_can_account_for_it():
        return ChangeMade.NOT_KNOWN

    return ChangeMade.NOT_MADE


def _how_it_stands_now(taken_action: TakenAction) -> ChangeStanding:
    """How what the action changed stands, off a row read as the cleanup left it."""
    never_performed = taken_action.its_change_was_made() is False
    refuted = taken_action.outcome is Verdict.REFUTED

    match taken_action.undone:
        case Undone.RESTORED:
            return ChangeStanding.PUT_BACK
        case Undone.LEFT_AS_FOUND:
            return ChangeStanding.LEFT_AS_FOUND
        case Undone.LEFT_STANDING if not never_performed:
            return ChangeStanding.LEFT_STANDING
        # A refuted change was judged, so not finding it is no word on whether it
        # was ever made.
        case Undone.NO_UNDO_WAS_OWED if (taken_action.has_a_way_back and not refuted
                                         and taken_action.nobody_can_account_for_it()):
            return ChangeStanding.NOT_THERE
        case (Undone.LEFT_STANDING | Undone.NOT_ESTABLISHED | Undone.NO_UNDO_WAS_OWED
              | None):
            pass
        case _:
            assert_never(taken_action.undone)

    if never_performed:
        if taken_action.undo_descriptor is not None:
            return ChangeStanding.STILL_IN_PLACE

        return (ChangeStanding.NOTHING_CHANGED if taken_action.left_behind_known
                else ChangeStanding.NOT_KNOWN)

    if not taken_action.has_a_way_back:
        return ChangeStanding.NOTHING_TO_PUT_BACK

    if refuted and taken_action.undone is None:
        return ChangeStanding.NOT_PUT_BACK

    if taken_action.its_change_was_made() is None or taken_action.outcome is None:
        return ChangeStanding.MAY_STILL_BE_IN_PLACE

    return ChangeStanding.STILL_IN_PLACE


def _would_show_it_was_undone(change: UndoDescriptor) -> bool:
    """Whether the estate, asked after `change` once it was made and put back,
    says so rather than answering as it does for one never made.

    A deployment's change does: what Argus writes to the platform carries the
    claim's mark, which putting it back leaves there, and a rollback is an entry
    in the platform's history besides. A flag's does not. Its
    provider keeps who changed it and to what, and Argus's own changes ending
    where the plan found the flag are answered as no change at all."""
    match change:
        case (DeploymentRollbackUndo() | ReplicaUndo() | AutoscalerUndo()
              | AcceleratorPinUndo()):
            return True
        case FlagUndo():
            return False
        case _:
            assert_never(change)
