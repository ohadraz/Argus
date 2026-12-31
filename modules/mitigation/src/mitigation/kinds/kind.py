"""What every kind of action answers, and what every kind of change does (spec §7.3, §13).

`ActionKind` is asked of a kind that performs an action, and `UndoableKind` of one that
leaves a change behind. What the second share is `LeavesAChange`: each plans, makes and
asks after its change through its row, all of them the same way.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, NamedTuple, Protocol

from mitigation_contract import ChangeFound, ChangeKind, Made, NotMade, Planned, UndoDescriptor
from pydantic import BaseModel

from mitigation.actions import Action, UndoAttempt
from mitigation.arriving import HasArrived
from mitigation.tier_ports import PerformingWrites, PuttingBack, RolloutReader


class Performed(NamedTuple):
    """What performing one action produced, in the two forms everything after
    it needs.

    `said` is the action in words, and it is built where the action's own
    fields are still in hand - every verdict below quotes it, and a detail
    assembled from an action three branches later is one that has to re-derive
    which kind it was.

    `undo_descriptor` is `None` for an action that changed no persistent state.
    Absent rather than empty: a restart leaves nothing behind, and there is no
    honest descriptor for nothing. What tells that apart from a change nobody
    accounted for is the kind, recorded on the row before the action ran.
    """

    said: str
    undo_descriptor: UndoDescriptor | None


class ActionKind[A, P](Protocol):
    """Everything about one kind of action that differs from every other kind.

    `A` is the action, and `P` what it is performed from: `Planned` of the
    change it makes, for a kind that leaves one, and `None` for a restart and a
    discard, which leave the write nothing to compare and have no plan.

    Separate from `UndoableKind` rather than a base of it, because two kinds
    leave nothing behind - a restart and a discard - and a kind made to answer
    how its change is put back would have to invent an answer for nothing.
    """

    def perform(self, action: A, planned: P, writes: PerformingWrites, /) -> Performed:
        """Does the one thing this action is, from its plan, and says what it
        did.

        A kind phrases its own account of its own write, because the two are one
        decision: the words a verdict quotes have to describe the call that was
        actually made.
        """
        ...

    def intent(self, action: A, /) -> str:
        """The action in words, for a failure that happened before it did
        anything.

        Separate from `Performed.said`, which reports what *was* done. The two
        differ in tense and in what they may claim: this one is quoted by an
        escalation, where nothing happened and a sentence saying it did would be
        a record of a change nobody made.
        """
        ...

    def arrival(self, action: A, left_behind: UndoDescriptor | None,
                rollouts: RolloutReader, /) -> HasArrived:
        """What the wait has to see before this action's change is in force.

        `left_behind` is what the write produced, or `None` where it left nothing to
        put back: the one place that says what was asked for, where the action does not.
        """
        ...


class UndoableKind[U](Protocol):
    """How one kind of change is planned, made from its plan, and put back, for
    a kind that leaves one.

    The action is `Any` here because this protocol is named for the change -
    `U`, what puts it back - and a kind is found by its change as often as by
    its action (`kind_undoing`). Each kind's own methods take its own action.
    """

    def plan(self, action: Any, writes: PerformingWrites, /) -> Planned[U]:
        """Asks the write tier to work out this action's change, before it is
        claimed, and answers with what it worked out.

        Through the write tier because that is where the write it is handed back
        to compares the estate with it: one port for the read and the compare.
        Nothing is worked out here, and nothing is written - a change made
        before the claim is one no row records. The tier's refusals - an action
        already spent, a platform not answering - are raised as the tier raised
        them, for whoever planned it to read by their type.
        """
        ...

    def perform(self, action: Any, planned: Planned[U], writes: PerformingWrites, /) -> Performed:
        """Makes the change its plan worked out, and says what it did.

        Handed the plan the claim carries, and no other: the write compares the
        estate with it before it changes anything, so a plan worked out again
        here would be compared against a state nobody wrote down. A change
        somebody else made since the plan is refused by the tier, and the
        refusal raised as it was raised.
        """
        ...

    def said(self, action: Any, descriptor: U, /) -> str:
        """The change made, in words, from the action and what puts it back.

        What `perform` says of its own write, and what a walk holding only the
        action and the row's way back says of the same change - so a change put
        back by a resumed walk is said in the words the walk that made it used.
        From the descriptor rather than the plan, since the write reports what
        it found, which is what the change was made from.
        """
        ...

    def whether_it_was_made(self, planned: Planned[U], writes: PerformingWrites, /
                            ) -> Made[U] | NotMade[U]:
        """Asks the write tier whether the claim's change on `planned` was made -
        the write's own rule on the plan, with the write left out - for a walk
        resumed after the worker that claimed it died.

        What the tier answers is the answer: made, with when, or not made, with
        what of the claim's is out there all the same. Its refusals - somebody's
        change since, an estate nobody can read - are raised as it raised them,
        for whoever asked to read by their type. Writes nothing.
        """
        ...

    def still_argus_s(self,
                      planned: Planned[U] | None,
                      descriptor: U,
                      writes: PerformingWrites, /) -> ChangeFound:
        """Asks the write tier whether the change `descriptor` records, made from
        `planned`, is still as Argus left it - the write's own "made" rule, read
        and not acted on, for a walk resumed after the worker that made it died.

        Both the plan and the change, because a flag's history is read from the
        plan's own read; every other kind asks of the change alone, and so asks
        whether or not the claim kept a plan. What the tier answers is the
        answer, and nothing is written.
        """
        ...

    def undo(self, descriptor: U, putting_back: PuttingBack, /) -> UndoAttempt:
        """Puts one change of this kind back, where it is still Argus's to put
        back, and says what became of it."""
        ...

    def put_back_as(self, descriptor: U, /) -> str:
        """How the sentence ends when a refuted change really was put back.

        Per kind, because the kinds end the sentence differently: a flag was put
        back *on* or *off*, and a deployment was put back *to* a revision. One
        phrasing covering both would have to be vague enough to say neither.
        """
        ...

    def put_back_arrival(self, descriptor: U, rollouts: RolloutReader, /) -> HasArrived:
        """What a wait has to see before this kind's put-back is in force.

        Not always what `arrival` waits for: a scale-out has arrived once there are
        enough replicas, and its put-back once there are no more than enough.
        """
        ...


class KindOf(Protocol):
    """Which kind an action is, for a caller that takes one."""

    def __call__(self, action: Action, /) -> ActionKind[Any, Any]: ...


class UndoingKindOf(Protocol):
    """Which kind puts a recorded change back, for a caller that puts one back."""

    def __call__(self, descriptor: UndoDescriptor, /) -> UndoableKind[Any]: ...


class LeavesAChange[Act, Asked: BaseModel, Record: UndoDescriptor](ABC):
    """A kind that leaves a change behind: planned, made and asked after through
    its row.

    Generic in the action, in what its plan is asked for with and in the record
    that puts the change back, and the row ties the last two together: a kind
    that handed its row another kind's request, or a plan of another kind's
    record, is a type error. So no kind writes these calls for itself, and none
    can ask for its own change through another's tool.

    `UndoableKind` is what the rest of the package asks of a kind, and says what
    each method owes; this is how those with a row answer alike.
    """

    @property
    @abstractmethod
    def its(self) -> ChangeKind[Asked, Record]:
        """The kind's row: what its plan is asked for with, what its change
        records, and the tools each question is asked through."""

    @abstractmethod
    def asks(self, action: Act, /) -> Asked:
        """What the change is asked for with, read off the action proposing it."""

    @abstractmethod
    def said(self, action: Act, descriptor: Record, /) -> str:
        """The change made, in words. See `UndoableKind.said`."""

    def plan(self, action: Act, writes: PerformingWrites, /) -> Planned[Record]:
        return writes.plan(self.its, self.asks(action))

    def perform(self, action: Act, planned: Planned[Record], writes: PerformingWrites, /
                ) -> Performed:
        made = writes.make(self.its, planned)

        # Said off the write's answer and not the plan: the two can differ, and
        # what was changed is what the write found.
        return Performed(said=self.said(action, made), undo_descriptor=made)

    def whether_it_was_made(self, planned: Planned[Record], writes: PerformingWrites, /
                            ) -> Made[Record] | NotMade[Record]:
        return writes.was_made(self.its, planned)
