from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any, assert_never

from core import UuidStr
from core.stored import Unreadable
from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from mitigation_contract.action import UnreadVerdict, Verdict
from mitigation_contract.planned import Planned
from mitigation_contract.undo_descriptor import UndoDescriptor
from mitigation_contract.undone import Undone


class ActionProgress(StrEnum):
    """How far an action got, as its row knows it.

    A fact of its own beside the verdict, because the verdict comes after the
    wait and the change comes before it - and the wait is where a worker dies.
    A row that learnt only at the end whether its change was made said nothing
    about the one attempt nobody else can account for.

    `claimed` is the row from its claim until anything more is known: the action
    about to be taken, or taken by a worker that stopped before it could say.
    `performed` is the change made, whatever came of it after. `putting-back` is
    a change made that the wait refuted and that left something to put back,
    recorded as owed back before the walk's own put-back is attempted - a
    completed row still here is one whose put-back never ran. `not-performed`
    is an attempt that ended before the action itself was done - a platform that
    did not answer, an action with nowhere left to go, an incident a person
    ended first, a write that raised - though it may have changed something on
    the way, which the undo descriptor carries where Argus knows what was left.
    `unknown` is a claim no walk will ever answer: the
    resumed walk could not tell whether the change was made, or the run ended
    with the claim still open. It is final, so nothing later reads it as a claim
    still waiting on its walk.

    Spelt as a verdict is, hyphenated, since both are stored.
    """

    CLAIMED = "claimed"
    PERFORMED = "performed"
    PUTTING_BACK = "putting-back"
    NOT_PERFORMED = "not-performed"
    UNKNOWN = "unknown"

    def its_change_was_made(self) -> bool | None:
        """Whether the change was made: yes, no, or nobody can say.

        The one answer every reader of a progress asks, given here so a step
        added later is a type error in this `match` rather than a comparison
        some reader made with the steps it knew. A change owed back was made;
        a claim, and a claim nobody will answer, may or may not have been.
        Whether a made change is still out there is not this question - that
        is read off what putting it back did.
        """
        match self:
            case ActionProgress.PERFORMED | ActionProgress.PUTTING_BACK:
                return True
            case ActionProgress.NOT_PERFORMED:
                return False
            case ActionProgress.CLAIMED | ActionProgress.UNKNOWN:
                return None
            case _:
                assert_never(self)


def nobody_can_account_for(*, made: bool | None, left_behind_known: bool) -> bool:
    """Whether nobody can say what became of an action's change: whether it was
    `made` is not known, or it was not made and what its attempt left on the
    way is not known.

    A change made is accounted for whatever came of it after, and so is one not
    made that is known to have left what its row says, nothing included.

    A function beside the row's own method, for a reader of a row it could not
    read whole, which holds these two facts and no `TakenAction`.
    """
    return made is None or (made is False and not left_behind_known)


class Claimed(BaseModel):
    """The claim was written: the action is this attempt's, under `action_id`,
    the id every write it makes is marked with."""

    model_config = ConfigDict(frozen=True)

    action_id: UuidStr


class AlreadyClaimed(BaseModel):
    """The candidate is already claimed - by an earlier attempt of this
    incident's walk, which holds it and its plan."""

    model_config = ConfigDict(frozen=True)


class SubjectOpen(BaseModel):
    """Another change to the same subject may still stand, so nothing was
    claimed: two changes open on one subject undo each other.

    `open_in` is the incident whose change it is - this incident's own, from
    an earlier candidate, included - or `None` where the claim was refused
    again and no open change was found to name.
    """

    model_config = ConfigDict(frozen=True)

    open_in: UuidStr | None


# What a claim answers with. A union of values rather than an id or nothing,
# because "nothing was claimed" means two things a walk does two different
# things about: resume the earlier attempt, or stand aside from another.
type ClaimAnswer = Claimed | AlreadyClaimed | SubjectOpen


class TakenAction(BaseModel):
    id: UuidStr
    incident_id: UuidStr
    hypothesis_id: UuidStr | None
    type: str
    subject: str | None
    has_a_way_back: bool
    undo_descriptor: UndoDescriptor | None
    outcome: Verdict | UnreadVerdict | None
    taken_at: datetime
    # How far it got. A claim until anything more is written, which is every
    # row's state from the moment it exists.
    progress: ActionProgress = ActionProgress.CLAIMED
    # Whether `undo_descriptor` is the whole of what the attempt left behind -
    # nothing, where it is absent. False until somebody says otherwise, as the
    # row is from its claim: a worker that stopped after claiming may have made
    # the change.
    left_behind_known: bool = False
    # What putting the change back did - the walk's own undo after a
    # refutation, or the cleanup after the incident: restored; left as found,
    # because somebody changed it since; not established, where what it holds
    # could not be read; or no undo owed. `None` where nothing attempted an
    # undo. The cleanup puts back `None` and not established - a change that
    # may still be out there - passes over the rest, and keeps here what it did.
    # No undo owed too for a change nobody could account for, once the estate
    # was asked after it and it was not there.
    undone: Undone | None = None
    # Whether that putting back left the reconciliation Argus suspended as
    # Argus found it, true also where reconciliation was off and left off.
    # What tells the two halves of a put-back not established apart. `None`
    # where nobody answered: nothing put back, a kind that suspends no
    # reconciliation, an undo that raised - read as a reconciliation Argus
    # stopped still stopped.
    reconciliation_put_back: bool | None = None
    # The change the claim was taken to make, worked out before it, in the shape
    # that puts it back - what the write compares the estate with, and what a
    # resumed walk asks the estate about - and when the platform said what it
    # was worked out from, by its own clock. One value, so the change and its
    # moment are had together or not at all. Written with the claim and never
    # after: it is a plan, never a change made, which is `undo_descriptor`'s.
    # `None` for a kind that plans nothing - a restart, a discard.
    planned: Planned[UndoDescriptor] | None = None
    # When the walk recorded the change made, on the walk's own clock, never the
    # platform's: what a resumed walk dates the action by (its `acted_at`) where
    # the walk that announced it is gone. `None` until the change is recorded
    # made, and where a resumed walk only learnt that it landed.
    performed_at: datetime | None = None
    # What the wait found that left the change owing its put-back, in the
    # wait's own words - written with `putting-back` and never cleared.
    put_back_because: str | None = None

    def its_change_was_made(self) -> bool | None:
        """Whether this row's change was made, as its progress says."""
        return self.progress.its_change_was_made()

    def nobody_can_account_for_it(self) -> bool:
        """Whether nobody can say what became of this row's change
        (`nobody_can_account_for`)."""
        return nobody_can_account_for(made=self.its_change_was_made(),
                                      left_behind_known=self.left_behind_known)

    @model_validator(mode="before")
    @classmethod
    def _the_plan_this_row_records(cls, row: Any) -> Any:
        """The row's `plan` and `since` columns as the one value they are.

        The row keeps them in two columns, because one is the descriptor's JSON
        and the other a moment the database can compare; the model keeps them
        as one, because neither means anything without the other. Folded here,
        at the edge `class_row(TakenAction)` builds through, for the reason the
        outcome is converted here: every reader gets the same answer.

        One without the other is refused rather than read as no plan: the
        schema refuses to store it, so a row carrying it is not a row this
        table wrote.
        """
        if not isinstance(row, dict) or ("plan" not in row and "since" not in row):
            return row

        columns = dict(row)
        plan = columns.pop("plan", None)
        since = columns.pop("since", None)

        if (plan is None) != (since is None):
            raise ValueError(
                f"a plan and the moment it was read at come together, and this row "
                f"carries the plan [{plan}] read at [{since}]"
            )

        columns["planned"] = None if plan is None else {"descriptor": plan, "since": since}

        return columns

    @field_validator("outcome", mode="before")
    @classmethod
    def _the_outcome_this_row_records(cls,
                                      column: str | None
                                      ) -> Verdict | UnreadVerdict | None:
        """The column as a value, decided here and nowhere else.

        Every reader of this table comes through `class_row(TakenAction)`, so
        this is the edge between the text a row holds and the thing the walk,
        memory and the page each branch on. Converted by each of them instead,
        it was converted differently: one raised on a spelling it did not know
        and one passed the row over, which is two policies for one column and
        no way to tell which an incident got.

        `mode="before"` rather than a pass over the rows after the fetch: the
        cursor builds the model itself, so anything mapped afterwards would
        have to either give up `class_row` or walk every row again to change
        one field.

        A spelling no verdict has is kept rather than refused, because the row
        holding it is history and the incident holding *that* is one somebody
        is already looking at. Refusing it would take the dashboard, the
        postmortem and the undo down along with the one verdict nobody can
        read.
        """
        if column is None or isinstance(column, Verdict):
            return column

        try:
            return Verdict(column)
        except ValueError:
            return UnreadVerdict(column)


@dataclass(frozen=True)
class UnreadableAction:
    """An action whose row a reader could not read, and what of the row stands
    without it.

    For a reader that has to answer for every change an incident made, one it
    cannot read included: the cleanup puts back the others and says this one
    may still stand. Never for telling what the incident did, which is told
    wrong with an action missing.

    What stopped the read is nearly always a descriptor, which is a dump; the
    rest are columns of their own. `progress` and `undone` are `None` too where
    the column holds a word this reader does not know.
    """

    id: str
    subject: str | None
    has_a_way_back: bool
    # Whether the row holds what would put the change back, read or not: what
    # its attempt left behind, or - for a change nobody can account for - the
    # plan the estate is asked after it with.
    keeps_a_put_back: bool
    progress: ActionProgress | None
    undone: Undone | None
    # Whether `undone` holds a word this reader does not know: some undo has
    # answered for this change and said so, in a newer release's words.
    undone_is_unknown: bool
    unreadable: Unreadable

    def its_change_was_made(self) -> bool | None:
        """Whether this row's change was made, as its progress says - nobody
        can say, where its progress is not known either."""
        return self.progress.its_change_was_made() if self.progress is not None else None
