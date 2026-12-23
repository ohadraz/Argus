"""The door a node writes the incident record through, and only a node.

Not the module's only door to it, and not meant to be. A walk being started, a
withdrawal undoing what a walk did, and a finished incident being read back for
its postmortem all reach the incident record's roles directly - none of them
happens inside a node, and each says at its own site why it reads what it does.
Two more siblings reach roles that are not the incident's story at all: the run
queue and the exchange-rate cache. One write here is not the incident record
either - what the incident tried, filed for long-term memory - and it is here
because a node makes it.

So the line this draws is the one a graph cares about. A node is handed its
collaborators and has to be assertable with no database behind it; the process
around the graph is where a database is a fact of life.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from core.models import ClaimedFix, Hypothesis, IncidentStatus, ThreadMessage
from incident_events import (
    ActionTaken,
    ExecutiveSynopsisWithheld,
    ExecutiveSynopsisWritten,
    IncidentEvent,
    LeadWeighed,
    PostmortemWritten,
)
from incident_memory import filing
from incident_memory.composing import VERDICTS_THAT_JUDGE_AN_ACTION
from incident_memory.records import RememberedIncident
from incident_record import (
    PublisherFor,
    incident_reads_over,
    publish_beside,
    the_current_step,
    the_walks_writes_on,
)
from mitigation_contract import (
    ActionProgress,
    ActionType,
    ClaimAnswer,
    Planned,
    TakenAction,
    UndoDescriptor,
    Undone,
    Verdict,
    WhatArgusDid,
    the_identity_recorded,
)
from postgres import Connections, unit_of_work
from postmortem_contract import ExecutiveSynopsisDocument, PostmortemDocument
from postmortem_writing import said_off_the_page

from orchestrator.gathering import what_became_of
from orchestrator.walk.ports import ClaimedAction


class Records:
    """Every write a node makes, against one source of connections.

    One object rather than nine functions taking a tenth argument: each of its
    methods is already the shape of the `Protocol` a node asks for, so a bound
    method goes straight in where the node expects a collaborator and the
    database stops appearing in any node's signature.

    Built once where the graph is assembled, from whatever that process holds -
    a pool while Argus is running, a single connection in a script.

    A connection per method, which is what lets a node ask one question without
    holding anything open between them - and also why `gather_evidence` is not
    here. Its reads of one incident are one answer, taken on one connection
    held at one moment (`postgres.at_one_moment`) so that they describe the
    same incident; through this object they would be a connection and a moment
    each, which is a worse account of an incident for the sake of one idiom.
    """

    def __init__(self,
                 connections: Connections,
                 publisher_for: PublisherFor) -> None:
        self._connections = connections
        self._publisher_for = publisher_for
        self._reads = incident_reads_over(connections)

    def hypothesis(self, hypothesis: Hypothesis, /) -> None:
        """Writes a candidate the Investigator formed - refusing one formed
        outside a step of the walk.

        A node's candidate always belongs to a step, and a row carrying none is
        one a step run again would never discard: the interrupted attempt's
        candidates would stand beside the second attempt's, under the same
        numbers. Refused here, by the walk's one writer of candidates, rather
        than by the table, which rows written outside a walk reach too.
        """
        if the_current_step() is None:
            raise RuntimeError(
                f"candidate {hypothesis.id} of incident {hypothesis.incident_id} was "
                f"formed outside any step of the walk"
            )

        with unit_of_work(self._connections) as work:
            the_walks_writes_on(work).hypothesis(hypothesis)

    def discard_the_interrupted_attempt(self,
                                        incident_id: str,
                                        step: int,
                                        saying: IncidentEvent, /) -> bool:
        """Takes back what an interrupted attempt at one step of the walk wrote,
        says so where it wrote anything, and answers whether it had.

        The lines it said and the candidates it formed - the rows a step run
        again writes again. Nothing else: an action claimed is a change in the
        world the step resumes from, the calls it made were spent, and memory
        and a lead's weighing are written over by the second attempt anyway.

        `saying` is published in the same write, and only where something was
        taken back: a channel already carried the interrupted attempt's lines,
        and the line is what tells it why the step is told again. Published
        after the discard, separately, a worker stopping between the two would
        leave the next attempt with nothing to discard - and so nothing to say.
        """
        with unit_of_work(self._connections) as work:
            taken_back = the_walks_writes_on(work).take_back_step(incident_id, step)

            if taken_back:
                publish_beside(work, saying, self._publisher_for(work))

        return taken_back > 0

    def outcome(self, hypothesis_id: str, *, tested: bool, result: str) -> None:
        with unit_of_work(self._connections) as work:
            the_walks_writes_on(work).outcome(hypothesis_id, tested=tested, result=result)

    def transition(
        self,
        incident_id: str,
        to_status: IncidentStatus,
        narrating: IncidentEvent
    ) -> bool:
        """Moves the incident, and says so, in one write - and answers whether
        it moved.

        `narrating` is required rather than optional because there is no such
        thing as a transition nobody accounts for: the account is what the
        incident is read from, and a status that arrived without a sentence
        about it is a row a human cannot act on.

        The status is the whole of the write. What moved it, why, and how sure
        it was live in the event rather than in columns beside the status -
        there is one account of an incident now, and a second one shaped like a
        table is how the two came to disagree.

        One connection for both, so the two commit together - and the account
        written last, inside a savepoint of its own, so it can fail without
        taking the transition with it.

        A move the row refused is not said either. An incident a person withdrew
        while the node was running stays withdrawn, and a line announcing the
        status the node would have written is the account contradicting the
        row it accounts for.
        """
        with unit_of_work(self._connections) as work:
            moved = the_walks_writes_on(work).transition(incident_id, to_status,
                                                         at=narrating.at)

            if moved:
                publish_beside(work, narrating, self._publisher_for(work))

        return moved

    def claim_action(
        self,
        incident_id: str,
        hypothesis_id: str,
        action_type: ActionType,
        subject: str | None,
        at: datetime,
        *,
        planned: Planned[Any] | None = None
    ) -> ClaimAnswer:
        with unit_of_work(self._connections) as work:
            return the_walks_writes_on(work).claim(
                incident_id,
                hypothesis_id=hypothesis_id,
                action_type=action_type,
                subject=subject,
                at=at,
                planned=planned
            )

    def complete_action(
        self,
        incident_id: str,
        hypothesis_id: str,
        outcome: Verdict,
        undo_descriptor: UndoDescriptor | None,
        narrating: IncidentEvent,
        *,
        performed: bool = True,
        left_behind_known: bool,
        undone: Undone | None = None,
        reconciliation_put_back: bool | None = None
    ) -> None:
        """Records what came of the action, and says so, in one write.

        The same pairing a transition gets, for the same reason and in the same
        order: the verdict is written first and the sentence about it second,
        inside a savepoint. Published separately - and it used to be published
        *first* - a walk that stopped in between announced a verdict that was
        never recorded against the action it was about.
        """
        with unit_of_work(self._connections) as work:
            the_walks_writes_on(work).complete(
                incident_id,
                hypothesis_id=hypothesis_id,
                outcome=outcome,
                undo_descriptor=undo_descriptor,
                performed=performed,
                left_behind_known=left_behind_known,
                undone=undone,
                reconciliation_put_back=reconciliation_put_back
            )
            publish_beside(work, narrating, self._publisher_for(work))

    def advance_action(
        self,
        incident_id: str,
        hypothesis_id: str,
        to: ActionProgress,
        undo_descriptor: UndoDescriptor | None,
        performed_at: datetime | None = None
    ) -> None:
        """Moves a claimed action on, and says nothing about it.

        Nothing said, unlike a completion: the change being made is announced
        before it is taken, and a resumed walk's answer is narrated by the walk
        that reached it. This is the row catching up.

        `performed_at` is the walk's moment for the change, on its own clock -
        `None` for a resumed walk's answer, which was not there when it was made.
        """
        with unit_of_work(self._connections) as work:
            the_walks_writes_on(work).advance(
                incident_id,
                hypothesis_id=hypothesis_id,
                to=to,
                undo_descriptor=undo_descriptor,
                performed_at=performed_at
            )

    def plan_the_claim(self,
                       incident_id: str,
                       hypothesis_id: str,
                       planned: Planned[Any]) -> None:
        """Writes the plan a resumed walk takes its action on onto a claim
        written with none, and says nothing about it.

        Committed on its own, before the write, so the plan the write compares
        with lives on the claim - the next walk to find it asks after the
        change on it. Nothing said, as `advance_action` says nothing.
        """
        with unit_of_work(self._connections) as work:
            the_walks_writes_on(work).plan_the_claim(
                incident_id,
                hypothesis_id=hypothesis_id,
                planned=planned
            )

    def owe_a_put_back(self, incident_id: str, hypothesis_id: str, because: str) -> None:
        """Records a refuted change as owed back, with what the wait found, and
        says nothing about it.

        Committed on its own, before the put-back is attempted, so a worker that
        dies during the put-back leaves the change owed back on record. Nothing
        said, as `advance_action` says nothing: the verdict is narrated once,
        when the attempt completes.
        """
        with unit_of_work(self._connections) as work:
            the_walks_writes_on(work).owe_a_put_back(
                incident_id,
                hypothesis_id=hypothesis_id,
                because=because
            )

    def claimed_action(self,
                       incident_id: str,
                       hypothesis_id: str) -> ClaimedAction | None:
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
            put_back_because=taken_action.put_back_because
        )

    def claim_fix(self, incident_id: str, fix: ClaimedFix, /, *,
                  at: datetime) -> ClaimedFix:
        """Claims the fix Code-Fix is about to write, and answers the claim that
        stands - this one, or one an earlier attempt wrote first."""
        with unit_of_work(self._connections) as work:
            return the_walks_writes_on(work).claim_fix(incident_id, fix, at=at)

    def claimed_fix(self, incident_id: str, /) -> ClaimedFix | None:
        """The fix an earlier attempt at Code-Fix claimed, where one did."""
        return self._reads.claimed_fix(incident_id)

    def action_announced(self, incident_id: str, hypothesis_id: str, /) -> bool:
        """Whether the account already holds the line saying an action was taken
        for this candidate of this incident.

        A resumed walk announces a change only where none is on file for its
        claim: the dead worker announced it whether or not its own advance
        landed, and two lines would read as Argus acting twice. Keyed as the
        claim is - one candidate's on one incident - so a line of another
        candidate's, or of another incident's, is no line of this claim's.
        """
        told = self._reads.account(incident_id)

        return any(isinstance(event, ActionTaken) and event.hypothesis_id == hypothesis_id
                   for event in told)

    def postmortem(self, incident_id: str, document: PostmortemDocument, /) -> None:
        """Stores the write-up, and says that there is one, in one write.

        The account needs the event for the reason every other step here does:
        nothing in the walk tells anybody anything, so a postmortem nobody
        published is a postmortem only somebody already looking at the page
        would ever find.

        The summary travels on the event rather than being read back from the
        row, so that a destination says what the document said at the moment
        it was written - as it is said off the page, since a destination has
        none of the rows its labels lead to - and beside the row, inside a savepoint, so a
        subscriber having a bad day cannot lose the document itself. The row
        is stamped with the event's moment, so the page's author line and the
        account's line are one instant.
        """
        summary = document.executive_summary
        written = PostmortemWritten(
            incident_id=incident_id,
            cause_in_plain_words=document.cause_in_plain_words,
            executive_summary=said_off_the_page(summary) if summary is not None else None,
            engineer_minutes=document.engineer_minutes
        )

        with unit_of_work(self._connections) as work:
            the_walks_writes_on(work).postmortem(incident_id, document, at=written.at)
            publish_beside(work, written, self._publisher_for(work))

    def synopsis(self, incident_id: str, synopsis: ExecutiveSynopsisDocument, /) -> None:
        """Stores the executive synopsis, and says that there is one - or that
        it was given up, and why - in one write.

        Said with no word of it, unlike the postmortem: the synopsis shows pay,
        and the account is read by everyone. Whoever sends it reads the row.
        """
        said: ExecutiveSynopsisWritten | ExecutiveSynopsisWithheld = (
            ExecutiveSynopsisWritten(incident_id=incident_id) if synopsis.overview is not None
            else ExecutiveSynopsisWithheld(incident_id=incident_id,
                                           reason=synopsis.withheld_because or ""))

        with unit_of_work(self._connections) as work:
            the_walks_writes_on(work).synopsis(incident_id, synopsis, at=said.at)
            publish_beside(work, said, self._publisher_for(work))

    def memory(self, record: RememberedIncident, /) -> None:
        """Files what this incident tried, for long-term memory to be given.

        A row rather than the store itself, and here beside the incident's own
        rows for the reason they are here: it is a node's write, made on a
        connection the fence refuses for a run another claim holds. The store
        is filled from these rows by a process of its own.
        """
        with self._connections() as work:
            filing.file(work, record)

    def weighing(self, lead: ThreadMessage, /) -> None:
        """Keeps what the Investigator made of a lead, then says so.

        One write, as the pairs above are: the standing first, and the line
        after it inside a savepoint - so a sentence nobody could write costs
        the timeline a line, and never the standing the next round, Code-Fix
        and the postmortem read.

        A lead carrying no weighing is refused rather than skipped: the
        findings hand back only leads they weighed, and one without is a
        caller saying something was concluded when nothing was.
        """
        if lead.weighing is None:
            raise ValueError(f"lead {lead.message} carries no weighing to keep")

        with unit_of_work(self._connections) as work:
            the_walks_writes_on(work).weighed(lead.message, lead.weighing)
            publish_beside(work, LeadWeighed(
                incident_id=lead.incident_id,
                message=lead.message,
                standing=lead.weighing.standing,
                reason=lead.weighing.reason
            ), self._publisher_for(work))

    def leads(self, incident_id: str, /) -> list[ThreadMessage]:
        """What people told this incident in its thread, as leads, with what an
        investigation last made of each.

        Here beside the weighing for `actions_taken`'s reason: it is the rows
        the weighing writes to, read back, and a second object holding one
        query against them would be a second place that knows where a lead
        lives.
        """
        return self._reads.leads(incident_id)

    def actions_taken(self, incident_id: str, /) -> list[TakenAction]:
        """Every action stored against this incident, with what each reached.

        A read among writes, as `leads` is. It belongs beside them
        because it is the same table the claim and the completion above wrote
        to, read back once the incident is over - and a second object holding
        one query against one of these tables would be a second place that
        knows where an action lives.
        """
        return self._reads.actions(incident_id)

    def what_argus_did(self, incident_id: str, /) -> list[WhatArgusDid]:
        """Every action this incident judged, in the order taken, with its
        verdict and whether its change still stands.

        Off the rows rather than the walk's state, because the row is what
        says whether a change was put back - and in the write-up's words for
        it, so Code-Fix and the write-up say one action one way.

        Kept as memory keeps them: an action that reached no verdict says
        nothing about the cause, and one on no subject, or of a kind this
        version cannot name, is not an action anybody can be told of.
        """
        return [
            WhatArgusDid(identity=identity, verdict=taken.outcome, standing=what_became_of(taken))
            for taken in self.actions_taken(incident_id)
            if isinstance(taken.outcome, Verdict)
            and taken.outcome in VERDICTS_THAT_JUDGE_AN_ACTION
            and taken.subject
            and (identity := the_identity_recorded(taken.type, taken.subject)) is not None
        ]
