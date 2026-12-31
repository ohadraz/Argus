"""Where an attempt is written down as it goes: the claim on a candidate, how far
the change got, and what came of it - and what a walk resumed after its worker
died reads back of them.

A port, declared here by the attempt that writes through it and implemented
by the incident record without naming it, as every port a walk is handed is.
The record may not install the Mitigator, and the Mitigator may not open a
connection: whoever builds the attempt hands it a ledger over the connections
its process holds, fenced as every write of the walk is fenced.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Protocol

from incident_events import ActionRefused, ActionTaken, VerdictReached
from mitigation_contract import (
    ActionType,
    CandidateResult,
    ClaimAnswer,
    ClaimedAction,
    Planned,
    UndoDescriptor,
    Undone,
    Verdict,
)


class AttemptLedger(Protocol):
    """The attempt's rows: the claim on one candidate of one incident, written
    before anything is done and moved on as the attempt learns more, what the
    candidate learnt of it, and the claim a resumed walk reads back. The
    attempt writes no other row.

    Every write is its own commit. A worker can die between any two of them,
    and the row is what the next walk resumes from - so each step is on record
    the moment it is known, and nothing waits on a step after it. A change made
    is in one commit with the line that says so, both or neither, so a row that
    says its change was made is one whose change the account already tells of.
    """

    def claimed_action(self, incident_id: str, hypothesis_id: str, /) -> ClaimedAction | None:
        """What an earlier attempt on this candidate staked, and what came of it
        - `None` where no claim was ever written."""
        ...

    def claim(self,
              incident_id: str,
              hypothesis_id: str,
              # The tag, not a string. Every caller already holds one - the action
              # it is about to take - so the wider type buys nothing except the
              # ability to claim a row for a kind of action no renderer has words
              # for.
              action_type: ActionType,
              # What the action changes, named while the attempt still holds it.
              # Everything that reads an incident back asks this of the row - the
              # write-up says what was done, and long-term memory keeps which
              # actions were taken and what each attempt was worth, reading the
              # kind above and the subject here as one identity - and neither can
              # recover it from anywhere else.
              subject: str | None,
              # When the claim is written, on the attempt's clock rather than the
              # database's - the one a replay's simulated clock moves. Not when the
              # action was taken: that is its announcement's.
              at: datetime,
              *,
              # Whose the subject is, where its name alone does not say
              # (`ActionKind.subject_of`): a change left open on one service's flag is
              # none on another's of that name.
              subject_of: str | None,
              # The change the claim is taken to make, worked out before it, and
              # when the platform said what it was worked out from - `None` for an
              # action with nothing to plan, or a plan the tier refused. Written
              # with the claim and by nothing after.
              planned: Planned[Any] | None) -> ClaimAnswer:
        """Claims the right to act on one candidate, before anything is done.

        Answers `Claimed`, with the claim's id, where this attempt is the one
        that takes the action - what its writes are marked with.
        `AlreadyClaimed` means an earlier attempt already claimed it - which an
        attempt only ever sees when its walk has been resumed inside the
        mitigation step, since the claim is written before the action and
        outlives the worker that wrote it. `SubjectOpen` means another change to
        the same subject may still stand - another incident's, or this one's own
        from an earlier candidate - and nothing was claimed.
        """
        ...

    def plan(self, incident_id: str, hypothesis_id: str, planned: Planned[Any]) -> None:
        """Writes onto a claim written with no plan the plan a resumed attempt
        takes its action on, before the write - the plan lives on the claim,
        and the write compares with it. Only onto a claim still carrying
        none."""
        ...

    def mark_performed(self,
                       incident_id: str,
                       hypothesis_id: str,
                       undo_descriptor: UndoDescriptor | None,
                       narrating: ActionTaken,
                       *,
                       performed_at: datetime | None) -> None:
        """Moves a claim on to its change made, with what would put it back and
        when it was made, and says so: the row and the line stand together or
        neither does, and a failure of either is raised.

        Two moments write it: the change being made, before the wait, dated on
        the attempt's own clock; and a resumed attempt finding the change made,
        dated by when the estate says it was - or at no moment, `None`, where
        the estate gives none. Only a claim moves.
        """
        ...

    def mark_unaccounted(self,
                         incident_id: str,
                         hypothesis_id: str,
                         undo_descriptor: UndoDescriptor | None) -> None:
        """Moves a claim on to nobody can say whether its change was made,
        keeping what may have been left behind - so the next walk to find it
        reads the answer rather than asking again. Only a claim moves."""
        ...

    def owe_a_put_back(self, incident_id: str, hypothesis_id: str, because: str) -> None:
        """Records a change the wait refuted as owed back, with what the wait
        found, before the put-back is attempted.

        Only a change made and not yet settled moves: a worker that dies putting
        it back leaves a claim saying the change is owed back and why.
        """
        ...

    def settle(self,
               incident_id: str,
               hypothesis_id: str,
               outcome: Verdict,
               undo_descriptor: UndoDescriptor | None,
               narrating: VerdictReached,
               *,
               performed: bool,
               left_behind_known: bool,
               undone: Undone | None,
               reconciliation_put_back: bool | None,
               learnt: CandidateResult | None,
               untold: ActionTaken | None) -> None:
        """Records what came of an action already claimed, and what its candidate
        learnt of it, and says so.

        `narrating` because the verdict and the line reporting it are one fact,
        and two writes of one fact can end up disagreeing about it: the verdict
        is written first and the line beside it, in one commit.

        `learnt` is in that commit too, for the candidate's own row: written
        after it, a worker dying in between would leave the action settled and
        its candidate untested for good, since a resumed attempt reads the
        verdict back and settles nothing. `None` where nothing was judged and no
        reason was given, which leaves the row as it was.

        `untold` is the line of a change made that `mark_performed` could not
        keep, said before the verdict's - `None` where the account has it, or
        there was no change. As the verdict's own line, one that cannot be
        written costs the settlement nothing.

        `left_behind_known` is whether the descriptor is the whole of what the
        attempt left behind. `undone` is what the attempt's own putting back
        did, `None` where it attempted none, and `reconciliation_put_back`
        whether that left the reconciliation Argus suspended as Argus found it -
        `None` where nobody answered. None of them is defaulted, for the reason
        `Outcome`'s are not: a settlement that forgot one would say something
        nobody decided.
        """
        ...

    def pass_over(self,
                  hypothesis_id: str,
                  because: str,
                  narrating: ActionRefused) -> None:
        """Records a candidate passed over untested, its action refused before
        anything was claimed for it, and says so: `because` on the candidate's
        own row and the refusal's line beside it, in one commit, as a
        settlement's are."""
        ...
