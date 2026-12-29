"""The door a node writes the incident record through, and only a node.

Not the module's only door to it, and not meant to be. A walk being started, a
withdrawal undoing what a walk did, and a finished incident being read back for
its postmortem all reach the incident record's roles directly - none of them
happens inside a node, and each says at its own site why it reads what it does.
Two more siblings reach roles that are not the incident's story at all: the run
queue and the exchange-rate cache. One write here is not the incident record
either - what the incident tried, filed for long-term memory - and it is here
because a node makes it. And one write a node causes is not here: the rows of
the action the mitigation step hands over, which the Mitigator's attempt writes
through the ledger it is built with (`incident_record.AttemptsOnRecord`), over
the same connections and the same fence.

So the line this draws is the one a graph cares about. A node is handed its
collaborators and has to be assertable with no database behind it; the process
around the graph is where a database is a fact of life.
"""

from __future__ import annotations

import logging
from datetime import datetime

from conversation_contract import ThreadMessage
from core.models import IncidentStatus
from fix_contract import ClaimedFix
from incident_events import (
    ExecutiveSynopsisWithheld,
    ExecutiveSynopsisWritten,
    IncidentEvent,
    LeadWeighed,
    PostmortemWritten,
)
from incident_memory import VERDICTS_THAT_JUDGE_AN_ACTION, RememberedIncident, file_a_memory
from incident_record import (
    PublisherFor,
    incident_reads_over,
    publish_beside,
    the_current_step,
    the_walks_writes_on,
)
from investigation_contract import Hypothesis
from mitigation_contract import (
    TakenAction,
    Verdict,
    WhatArgusDid,
    the_identity_recorded,
    what_became_of,
)
from postgres import Connections, unit_of_work
from postmortem_contract import (
    ExecutiveSynopsisDocument,
    PostmortemDocument,
    said_off_the_page,
)

logger = logging.getLogger(__name__)


class Records:
    """What a node writes to the record, and the few things it reads from it, against
    one source of connections.

    One object rather than a function for each with the connections as one more
    argument: every method is already the shape of the `Protocol` a node asks for, so a
    bound method goes straight in where the node expects a collaborator and the
    database stops appearing in any node's signature.

    Built once where the graph is assembled, from whatever that process holds -
    a pool while Argus is running, a single connection in a script.

    A connection per method, which is what lets a node ask one question without
    holding anything open between them - and also why the read a postmortem is
    written from is not here (`incident_record.HistoryOnRecord`). Its reads of
    one incident are one answer, taken on one connection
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
        one a step run again would never discard: the interrupted step's
        candidates would stand beside the second telling's, under the same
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

    def discard_the_interrupted_step(self,
                                     incident_id: str,
                                     step: int,
                                     saying: IncidentEvent, /) -> bool:
        """Takes back what an interrupted step of the walk will write again,
        says so where it wrote anything, and answers whether it had.

        The lines it will say again and the candidates it formed. Nothing else:
        an attempt is picked up from its claim, so the change it made, the looks
        it took and the verdict it reached stand, the calls it made were spent,
        and memory and a lead's weighing are written over by the step run again
        anyway.

        `saying` is published in the same write, and wherever the step had
        written anything, taken back or not: a channel already carried the
        interrupted step's lines, an attempt picked up says again who was called
        in, and the line is what tells either reader why. Published
        after the discard, separately, a worker stopping between the two would
        leave the step's next run with nothing to discard - and so nothing to say.
        """
        with unit_of_work(self._connections) as work:
            written = the_walks_writes_on(work).take_back_step(incident_id, step)

            if written:
                publish_beside(work, saying, self._publisher_for(work))

        return written > 0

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

    def claim_fix(self, incident_id: str, fix: ClaimedFix, /, *,
                  at: datetime) -> ClaimedFix:
        """Claims the fix Code-Fix is about to write, and answers the claim that
        stands - this one, or one the interrupted step wrote first."""
        with unit_of_work(self._connections) as work:
            return the_walks_writes_on(work).claim_fix(incident_id, fix, at=at)

    def claimed_fix(self, incident_id: str, /) -> ClaimedFix | None:
        """The fix an interrupted Code-Fix step claimed, where one did."""
        return self._reads.claimed_fix(incident_id)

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

        logger.info("postmortem written")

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

        if synopsis.overview is not None:
            logger.info("executive synopsis written")
        else:
            logger.info("executive synopsis withheld",
                        extra={"why": synopsis.withheld_because})

    def memory(self, record: RememberedIncident, /) -> None:
        """Files what this incident tried, for long-term memory to be given.

        A row rather than the store itself, and here beside the incident's own
        rows for the reason they are here: it is a node's write, made on a
        connection the fence refuses for a run another claim holds. The store
        is filled from these rows by a process of its own.
        """
        with self._connections() as work:
            file_a_memory(work, record)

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

        A read among writes, as `leads` is. It belongs beside them because
        what it reads back once the incident is over are the rows the walk's
        attempts wrote - and a second object holding one query against them
        would be a second place that knows where an action lives.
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
