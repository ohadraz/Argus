"""An attempt at a mitigation, written down as it goes and read back: the
ledger the Mitigator's attempt writes its rows through, over the connections
the worker holds.

The port is the Mitigator's (`mitigation.AttemptLedger`), and this satisfies it
without naming it, as the walk's roles satisfy the walk's ports: the record may
not install the Mitigator. Every write is its own unit of work, committed before
the attempt goes on, because a worker can die between any two of them and the
row is what the next walk resumes from. The three that say anything say it in
the same unit: the settlement and a candidate passed over publish their line
beside what they write, which stands where the line fails, and a change made is
kept with its line or not at all, because the row is what tells the next walk
that the line is there.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from incident_events import ActionRefused, ActionTaken, VerdictReached
from mitigation_contract import (
    ActionProgress,
    ActionType,
    CandidateResult,
    ClaimAnswer,
    ClaimedAction,
    Planned,
    UndoDescriptor,
    Undone,
    Verdict,
)
from postgres import Connections, unit_of_work
from postgres.driver import driver_of

from incident_record.incident_reads import incident_reads_over
from incident_record.publishing import PublisherFor, publish_beside
from incident_record.repository import hypotheses, taken_actions


class AttemptsOnRecord:
    """The attempt's rows - the claim on a candidate, how far its change got, what
    came of it and what the candidate learnt - against one source of connections.

    Built once where the worker assembles the walk, over the connections its
    fence guards, so a write for a run another claim holds is refused here as
    every write of the walk is. A connection per method, as `Records` has, so
    an attempt asks one question without holding anything open between them.
    """

    def __init__(self, connections: Connections, publisher_for: PublisherFor) -> None:
        self._connections = connections
        self._publisher_for = publisher_for
        self._reads = incident_reads_over(connections)

    def claimed_action(self, incident_id: str, hypothesis_id: str, /) -> ClaimedAction | None:
        """What an earlier attempt on this candidate staked, and what came of it.

        One read, because it is one row. Asked for the verdict and the moment
        separately it was fetched twice to take one column each - and the two
        answers could come from either side of a write that landed between them.

        The outcome is passed on as it was read. It arrives as a value already
        - the row is parsed where the column is read, which is the one place
        that decides what an outcome Argus cannot spell is - so converting it
        again here would be this adapter holding an opinion about a policy it
        does not own, and the two conversions this replaced disagreed about
        exactly that.
        """
        taken_action = self._reads.action_for(incident_id, hypothesis_id)

        if taken_action is None:
            return None

        return ClaimedAction(
            action_id=taken_action.id,
            outcome=taken_action.outcome,
            claimed_at=taken_action.taken_at,
            progress=taken_action.progress,
            planned=taken_action.planned,
            undo_descriptor=taken_action.undo_descriptor,
            performed_at=taken_action.performed_at,
            put_back_because=taken_action.put_back_because,
            undone=taken_action.undone
        )

    def claim(self,
              incident_id: str,
              hypothesis_id: str,
              action_type: ActionType,
              subject: str | None,
              at: datetime,
              *,
              subject_of: str | None,
              planned: Planned[Any] | None) -> ClaimAnswer:
        """Claims the right to act on one candidate, or says whose it is - and
        says nothing about it: the agent is announced as called in once the
        claim is this attempt's."""
        with unit_of_work(self._connections) as work:
            return taken_actions.claim(driver_of(work), incident_id,
                                       hypothesis_id=hypothesis_id, action_type=action_type,
                                       subject=subject, at=at, subject_of=subject_of,
                                       planned=planned)

    def plan(self, incident_id: str, hypothesis_id: str, planned: Planned[Any]) -> None:
        """Writes the plan a resumed attempt takes its action on onto a claim
        written with none, and says nothing about it.

        Committed on its own, before the write, so the plan the write compares
        with lives on the claim - the next walk to find it asks after the
        change on it. Nothing said, as moving a claim on says nothing.
        """
        with unit_of_work(self._connections) as work:
            taken_actions.plan_the_claim(driver_of(work), incident_id,
                                         hypothesis_id=hypothesis_id, planned=planned)

    def mark_performed(self,
                       incident_id: str,
                       hypothesis_id: str,
                       undo_descriptor: UndoDescriptor | None,
                       narrating: ActionTaken,
                       *,
                       performed_at: datetime | None) -> None:
        """Moves a claim on to its change made, and says so, in one write that
        keeps both or neither.

        Neither where the line fails, unlike a settlement's: a resumed attempt
        takes a row that says its change was made for one whose line is on file
        and says nothing, so a row kept alone would leave the change untold for
        good. Whatever failed is raised, and the attempt that still holds the
        line hands it to the settlement (`settle`).

        `performed_at` is the attempt's moment for the change, on its own clock
        - or when the estate says it was made, `None` where it gives no moment.
        """
        with unit_of_work(self._connections) as work:
            taken_actions.advance(driver_of(work), incident_id, hypothesis_id=hypothesis_id,
                                  to=ActionProgress.PERFORMED,
                                  undo_descriptor=undo_descriptor, performed_at=performed_at)
            # Handed over rather than published beside it, which would keep the
            # row where the line fails.
            self._publisher_for(work)(narrating)

    def mark_unaccounted(self,
                         incident_id: str,
                         hypothesis_id: str,
                         undo_descriptor: UndoDescriptor | None) -> None:
        """Moves a claim on to nobody can say whether its change was made, and
        says nothing about it: the attempt that learnt it narrates it. No moment
        is written, there being no change anybody can date."""
        with unit_of_work(self._connections) as work:
            taken_actions.advance(driver_of(work), incident_id, hypothesis_id=hypothesis_id,
                                  to=ActionProgress.UNKNOWN,
                                  undo_descriptor=undo_descriptor, performed_at=None)

    def owe_a_put_back(self, incident_id: str, hypothesis_id: str, because: str) -> None:
        """Records a refuted change as owed back, with what the wait found, and
        says nothing about it.

        Committed on its own, before the put-back is attempted, so a worker that
        dies during the put-back leaves the change owed back on record. Nothing
        said: the verdict is narrated once, when the attempt settles.
        """
        with unit_of_work(self._connections) as work:
            taken_actions.owe_a_put_back(driver_of(work), incident_id,
                                         hypothesis_id=hypothesis_id, because=because)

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
        """Records what came of the action and what its candidate learnt of it,
        and says so, in one write.

        The same pairing a transition gets, for the same reason and in the same
        order: the verdict is written first and the sentence about it second,
        inside a savepoint. Published separately - and it used to be published
        *first* - a walk that stopped in between announced a verdict that was
        never recorded against the action it was about.

        `untold` is the line of a change made that `mark_performed` did not
        keep, told before the verdict on it and in a savepoint of its own. It is
        the line `mark_performed` was handed, so where that write stood after
        all - its commit's answer lost - the account refuses it a second time.
        """
        with unit_of_work(self._connections) as work:
            taken_actions.complete(driver_of(work), incident_id,
                                   hypothesis_id=hypothesis_id, outcome=outcome,
                                   undo_descriptor=undo_descriptor, performed=performed,
                                   left_behind_known=left_behind_known, undone=undone,
                                   reconciliation_put_back=reconciliation_put_back)

            if learnt is not None:
                hypotheses.record_outcome(driver_of(work), hypothesis_id,
                                          tested=learnt.tested, result=learnt.result)

            if untold is not None:
                publish_beside(work, untold, self._publisher_for(work))

            publish_beside(work, narrating, self._publisher_for(work))

    def pass_over(self,
                  hypothesis_id: str,
                  because: str,
                  narrating: ActionRefused) -> None:
        """Records why the candidate was passed over untested, and says so, in
        one write: the reason first and the refusal's line second, inside a
        savepoint, as a settlement's are."""
        with unit_of_work(self._connections) as work:
            hypotheses.record_outcome(driver_of(work), hypothesis_id, tested=False,
                                      result=because)
            publish_beside(work, narrating, self._publisher_for(work))
