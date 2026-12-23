"""What there is to read about one incident.

Every reader that composes an answer about an incident - the postmortem's
evidence, the incident's page, the walk asking what an earlier attempt staked -
reads it through this one role, so that what it reads is one incident: its row,
its account, its candidates, its actions, what people told it, its write-ups,
what its walk spent, and whether Argus is still at work on it.

Built two ways, because readers hold two things. `incident_reads_on` reads on
a unit of work its caller already holds, and nothing here commits: several reads
on it are one moment where the caller holds it inside `postgres.at_one_moment`,
and otherwise each sees what was committed when it ran. `incident_reads_over`
is for a caller that holds only where connections come from, and asks one
question at a time, each on a connection of its own. Neither opens anything
when it is built.
"""

from __future__ import annotations

from typing import Protocol

from conversation_contract import ThreadMessage
from fix_contract import ClaimedFix
from incident_events import IncidentEvent
from investigation_contract import Hypothesis
from mitigation_contract import TakenAction, UnreadableAction
from postgres import Connections, RunState, UnitOfWork
from postgres.driver import driver_of
from postmortem_contract import ExecutiveSynopsis, Postmortem

from incident_record.incident import Incident, IncidentStanding
from incident_record.repository import (
    conversation,
    events,
    fix_claims,
    hypotheses,
    incidents,
    postmortems,
    replay,
    runs,
    synopses,
    taken_actions,
)


class IncidentReads(Protocol):
    """One incident, as there is to read about it."""

    def incident(self, incident_id: str, /) -> Incident | None:
        """The incident's own row, or `None` where there is no such incident.
        Raises where its alert cannot be read."""
        ...

    def standing(self, incident_id: str, /) -> IncidentStanding | None:
        """Where the incident stands, or `None` where there is no such incident.
        For a caller that decides by that alone: it answers whether or not the
        incident's alert can be read."""
        ...

    def trace_context(self, incident_id: str, /) -> dict[str, str] | None:
        """The trace the incident kept from its alert, or `None` where there is
        no such incident. Answers as `standing` does, whatever the alert holds."""
        ...

    def account(self, incident_id: str, /) -> list[IncidentEvent]:
        """Everything the incident's account says, in the order it was said.
        Raises where any line of it cannot be read."""
        ...

    def readable_account(self, incident_id: str, /) -> list[IncidentEvent]:
        """What of the incident's account can be read, in the order it was said.
        For looking something up in it, never for telling it: a line that
        cannot be read is left out, and nothing says so."""
        ...

    def candidates(self, incident_id: str, /) -> list[Hypothesis]:
        """Every candidate the incident's rounds formed, in the order formed."""
        ...

    def actions(self, incident_id: str, /) -> list[TakenAction]:
        """Every action stored against the incident, with what each reached.
        Raises where any of them cannot be read."""
        ...

    def each_action(self, incident_id: str, /) -> list[TakenAction | UnreadableAction]:
        """Every action stored against the incident, one that cannot be read in
        its place as what stopped it. For putting each of them back, never for
        telling what was done."""
        ...

    def action_for(self, incident_id: str, hypothesis_id: str, /) -> TakenAction | None:
        """The action claimed for one candidate of the incident, where one was."""
        ...

    def claimed_fix(self, incident_id: str, /) -> ClaimedFix | None:
        """The fix Code-Fix claimed for the incident, where it claimed one."""
        ...

    def leads(self, incident_id: str, /) -> list[ThreadMessage]:
        """What people told the incident in its thread, as leads."""
        ...

    def postmortem(self, incident_id: str, /) -> Postmortem | None:
        """The incident's write-up, where one was written."""
        ...

    def synopsis(self, incident_id: str, /) -> ExecutiveSynopsis | None:
        """The incident's executive synopsis, where one was written."""
        ...

    def tokens_spent(self, incident_id: str, /) -> int:
        """How many tokens the incident's walk spent on the model."""
        ...

    def still_at_work(self, incident_id: str, /) -> bool:
        """Whether Argus has work left to do on the incident: its latest run is
        waiting to be walked, or being walked. A run goes on past its incident's
        ending, and one that failed is never taken up again."""
        ...


class _OnAConnection:
    """The reads, on a connection somebody else holds and commits."""

    def __init__(self, work: UnitOfWork) -> None:
        self._conn = driver_of(work)

    def incident(self, incident_id: str, /) -> Incident | None:
        return incidents.get(self._conn, incident_id)

    def standing(self, incident_id: str, /) -> IncidentStanding | None:
        return incidents.get_standing(self._conn, incident_id)

    def trace_context(self, incident_id: str, /) -> dict[str, str] | None:
        return incidents.get_trace_context(self._conn, incident_id)

    def account(self, incident_id: str, /) -> list[IncidentEvent]:
        return events.get_by_incident(self._conn, incident_id)

    def readable_account(self, incident_id: str, /) -> list[IncidentEvent]:
        return events.get_readable_by_incident(self._conn, incident_id)

    def candidates(self, incident_id: str, /) -> list[Hypothesis]:
        return hypotheses.get_all_by_incident(self._conn, incident_id)

    def actions(self, incident_id: str, /) -> list[TakenAction]:
        return taken_actions.get_by_incident(self._conn, incident_id)

    def each_action(self, incident_id: str, /) -> list[TakenAction | UnreadableAction]:
        return taken_actions.get_each_by_incident(self._conn, incident_id)

    def action_for(self, incident_id: str, hypothesis_id: str, /) -> TakenAction | None:
        return taken_actions.get_action_for_hypothesis(self._conn, incident_id, hypothesis_id)

    def claimed_fix(self, incident_id: str, /) -> ClaimedFix | None:
        return fix_claims.get(self._conn, incident_id)

    def leads(self, incident_id: str, /) -> list[ThreadMessage]:
        return conversation.get_leads_by_incident(self._conn, incident_id)

    def postmortem(self, incident_id: str, /) -> Postmortem | None:
        return postmortems.get_by_incident(self._conn, incident_id)

    def synopsis(self, incident_id: str, /) -> ExecutiveSynopsis | None:
        return synopses.get_by_incident(self._conn, incident_id)

    def tokens_spent(self, incident_id: str, /) -> int:
        return replay.get_tokens_spent(self._conn, incident_id)

    def still_at_work(self, incident_id: str, /) -> bool:
        run = runs.get_run_for_incident(self._conn, incident_id)

        return run is not None and run.state in (RunState.QUEUED, RunState.RUNNING)


class _OverConnections:
    """The reads, each on a connection of its own from `connections`."""

    def __init__(self, connections: Connections) -> None:
        self._connections = connections

    def incident(self, incident_id: str, /) -> Incident | None:
        with self._connections() as work:
            return incident_reads_on(work).incident(incident_id)

    def standing(self, incident_id: str, /) -> IncidentStanding | None:
        with self._connections() as work:
            return incident_reads_on(work).standing(incident_id)

    def trace_context(self, incident_id: str, /) -> dict[str, str] | None:
        with self._connections() as work:
            return incident_reads_on(work).trace_context(incident_id)

    def account(self, incident_id: str, /) -> list[IncidentEvent]:
        with self._connections() as work:
            return incident_reads_on(work).account(incident_id)

    def readable_account(self, incident_id: str, /) -> list[IncidentEvent]:
        with self._connections() as work:
            return incident_reads_on(work).readable_account(incident_id)

    def candidates(self, incident_id: str, /) -> list[Hypothesis]:
        with self._connections() as work:
            return incident_reads_on(work).candidates(incident_id)

    def actions(self, incident_id: str, /) -> list[TakenAction]:
        with self._connections() as work:
            return incident_reads_on(work).actions(incident_id)

    def each_action(self, incident_id: str, /) -> list[TakenAction | UnreadableAction]:
        with self._connections() as work:
            return incident_reads_on(work).each_action(incident_id)

    def action_for(self, incident_id: str, hypothesis_id: str, /) -> TakenAction | None:
        with self._connections() as work:
            return incident_reads_on(work).action_for(incident_id, hypothesis_id)

    def claimed_fix(self, incident_id: str, /) -> ClaimedFix | None:
        with self._connections() as work:
            return incident_reads_on(work).claimed_fix(incident_id)

    def leads(self, incident_id: str, /) -> list[ThreadMessage]:
        with self._connections() as work:
            return incident_reads_on(work).leads(incident_id)

    def postmortem(self, incident_id: str, /) -> Postmortem | None:
        with self._connections() as work:
            return incident_reads_on(work).postmortem(incident_id)

    def synopsis(self, incident_id: str, /) -> ExecutiveSynopsis | None:
        with self._connections() as work:
            return incident_reads_on(work).synopsis(incident_id)

    def tokens_spent(self, incident_id: str, /) -> int:
        with self._connections() as work:
            return incident_reads_on(work).tokens_spent(incident_id)

    def still_at_work(self, incident_id: str, /) -> bool:
        with self._connections() as work:
            return incident_reads_on(work).still_at_work(incident_id)


def incident_reads_on(work: UnitOfWork) -> IncidentReads:
    """The incident's reads on `work`, which the caller holds: every read made
    through it sees what that connection sees - one moment inside
    `postgres.at_one_moment`, and otherwise the moment each read ran."""
    return _OnAConnection(work)


def incident_reads_over(connections: Connections) -> IncidentReads:
    """The incident's reads for a caller holding only where connections come
    from - each read on a connection of its own, none opened until asked."""
    return _OverConnections(connections)
