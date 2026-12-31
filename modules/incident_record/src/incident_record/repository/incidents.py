from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping
from datetime import datetime
from typing import Any, Final, LiteralString

import psycopg
from core.models import Alert, IncidentStatus, Urgency
from core.stored import Shapes, Unreadable, up_to_date
from core.telemetry import ARGUS_INCIDENT_ID
from postgres import RunState
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from incident_record.incident import (
    CurrentIncidentUnreadable,
    HistoryPage,
    Incident,
    IncidentStanding,
)
from incident_record.repository.advisory_locks import AdvisoryLock
from incident_record.repository.rows import (
    reading_what_was_stored,
    the_row_returned,
    the_status_held,
    where_it_stands,
)
from incident_record.repository.shapes import ALERT, RECORD_SHAPES
from incident_record.tracing import NO_TRACE_CONTEXT

logger = logging.getLogger(__name__)

# What a whole incident is read from: where it stands, and its alert with the
# shape it was written in.
_INCIDENT_COLUMNS: Final = (
    "id, status, created_at, ended_at, alert_payload, shape, trace_context"
)
# What where an incident stands is read from, and nothing a lookup that
# decides by it does not read.
_STANDING_COLUMNS: Final = "id, status, created_at, ended_at"
# An incident with anywhere left to go, as SQL. One at a status that only a newer Argus
# knows is among them: it is not known to be over. In the words of the index
# `incident_unfinished_idx`, and as text rather than a parameter: Postgres uses that index
# only for a question it can see asks for no more than the index holds, and it does not
# see into a parameter.
_STATUSES_THAT_END_ONE: Final = ", ".join(
    f"'{status}'" for status in IncidentStatus if status.is_terminal()
)
_UNFINISHED: Final = f"status NOT IN ({_STATUSES_THAT_END_ONE})"
# An incident Argus is still at work on, as SQL: its run waits for a worker or is with one.
# One that has not ended and has no such run is one nobody is on - its run failed, and its
# escalation could not be written.
_AT_WORK_ON_IT: Final = (
    "EXISTS (SELECT 1 "
    "          FROM incident_run run "
    "         WHERE run.incident_id = incident.id "
    f"           AND run.state IN ('{RunState.QUEUED}', '{RunState.RUNNING}'))"
)
# The incidents the history lists after one of them. Its moment is asked for apart
# from the comparison, which is what lets the index answer it.
_AFTER_THAT_ONE: Final = (
    "WHERE (created_at, id) < "
    "      ((SELECT created_at FROM incident WHERE id = %(before)s), %(before)s) "
)


def take_in_alone(conn: psycopg.Connection, service: str) -> None:
    """Waits until no other transaction is taking in an alert for `service`,
    then holds that off until this transaction ends.

    Whether an alert opens an incident or joins one is decided by what is
    already there, so two deliveries deciding at once would each find nothing
    and open two. One at a time, the second finds the first's incident.

    By service alone, not by rule as well: a reminder of a firing names no rule,
    and must wait for the delivery of that firing all the same.

    Held by the transaction rather than the session, so it is let go at the
    commit or the rollback. A process keeps its connections between requests,
    and a hold that lasted as long as the connection would keep the service's
    alerts waiting on a connection nobody is using. Two services whose names
    hash alike wait for each other - never two incidents for one fault.
    """
    conn.execute(
        f"SELECT pg_advisory_xact_lock({int(AdvisoryLock.INTAKE_FOR_A_SERVICE)}, hashtext(%s))",
        (service,)
    )


def hold_intake_off(conn: psycopg.Connection, incident_id: str) -> None:
    """Waits until no other transaction is taking in an alert for the incident's service,
    then holds that off until this one ends, as `take_in_alone` does for a delivery.

    By the service in its column, so that an incident whose alert cannot be read is held
    for too."""
    conn.execute(
        f"SELECT pg_advisory_xact_lock({int(AdvisoryLock.INTAKE_FOR_A_SERVICE)}, "
        "                              hashtext(alert_service)) "
        "  FROM incident WHERE id = %s",
        (incident_id,)
    )


def create(conn: psycopg.Connection,
           alert: Alert,
           trace_context: Mapping[str, str] = NO_TRACE_CONTEXT,
           *,
           at: datetime) -> str:
    """Creates the Incident row (spec §7.1's single-writer rule, §11.1).

    `at` is the moment of the event that opens the incident's account, so the
    row and the account are on one clock: every reader that measures from the
    row - the page's elapsed time, the postmortem's durations - measures what
    the account says. Required, and the column has no default: a row stamped
    by the database's own clock instead is the two clocks disagreeing again.

    `trace_context` is the trace the alert arrived in, as the propagator wrote
    it, and is what every later walk of the incident continues. Empty where
    the incident was started outside any trace.

    `acknowledged`, not `investigating`: this runs where the alert is received,
    and the walk it queues belongs to a worker that has not taken it yet.
    Writing `investigating` here would date an investigation from the moment
    Argus heard about the incident rather than from the moment one began.

    Committing is the caller's, for the reason it is `transition`'s: the line
    that accounts for this incident is published on the same connection, and a
    commit here would put the row beyond reach of its own first sentence. A
    crash between the two would otherwise leave an incident whose account
    begins nowhere.

    The alert is written in the shape this release writes it in, and its rule
    and service beside it, which are what an incident is looked up by."""
    with conn.cursor() as cursor:
        cursor.execute(
            "INSERT INTO incident (alert_payload, shape, alert_rule, alert_service, "
            "                      urgency, status, trace_context, created_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (Jsonb(alert.model_dump(mode="json")), RECORD_SHAPES.current(ALERT),
             alert.rule, alert.service, alert.urgency, IncidentStatus.ACKNOWLEDGED,
             Jsonb(dict(trace_context)), at)
        )
        row = the_row_returned(cursor.fetchone())
        return str(row[0])


def transition(
    conn: psycopg.Connection,
    incident_id: str,
    to_status: IncidentStatus,
    *,
    at: datetime
) -> bool:
    """Updates `Incident.status` (spec §7.1, §11.1's single-writer rule), and
    says whether it did.

    For a status the incident is actually entering. Work that is worth
    recording and moved nothing is published as the acting node's own event,
    and writes nothing here at all.

    Never over a person's ending - a withdrawal or a resolution. A person ends
    an incident from outside the walk, so the walk can be halfway through a
    step when it happens - and the step finishing afterwards would write its
    own status over that person's decision: a withdrawn incident walked on with
    nothing ever put back, or a resolved one reported as still mitigating, or
    escalated by a walk that failed after the person had already finished the
    job. The guard is in the statement rather than in a read before it,
    because a read and a write are two moments and a withdrawal can land
    between them. `False` is how the caller learns the incident was not
    moved, and that nothing is to be said about a move that did not happen.

    The status alone. What moved it, why, and how sure it was are the
    `StatusChanged` its caller publishes on this same connection - one account
    of the incident rather than a column-shaped copy of one beside it.

    A transition into a terminal status also stamps `ended_at`, in the same
    statement rather than in a second one: the two facts are one event, and a
    status written without its time would leave an incident that has ended
    looking like one still running. A transition into any other status clears
    it, for the same reason the other way round: a walk's step run again from
    its checkpoint can take a different road than it took when interrupted -
    on from `disproven` to `mitigating` - and an incident still being worked
    must not carry the end the interrupted step wrote.

    `at` is the moment of the `StatusChanged` that narrates the move, so the
    end the row says and the end the account says are one instant: a duration
    measured between two clocks is a duration measuring the difference between
    them, and the database's `now()` is the moment its transaction began.

    Committing is the caller's. The event that narrates this transition is
    written on the same connection, and a commit here would put the transition
    beyond reach of the account before the account existed.
    """
    ends_the_incident = to_status.is_terminal()
    a_persons_endings = [status for status in IncidentStatus if status.is_a_persons_ending()]

    with conn.cursor() as cursor:
        cursor.execute(
            "UPDATE incident "
            "   SET status = %s, ended_at = CASE WHEN %s THEN %s ELSE NULL END "
            " WHERE id = %s AND status <> ALL(%s)",
            (to_status, ends_the_incident, at, incident_id, a_persons_endings)
        )

        return cursor.rowcount == 1


def walk_in_shape(conn: psycopg.Connection, incident_id: str, shape: int) -> int:
    """Marks the incident as walked by a release that saves a walk's state in
    `shape`, and answers the newest shape it has been walked in.

    An answer later than `shape` is a newer release's walk, and the mark is
    left as that one made it. One statement rather than a read and a write,
    which are two moments a newer worker's mark could land between.

    Committing is the caller's, and is owed before the walk does anything: what
    the mark guards is everything the walk writes from here.
    """
    with conn.cursor() as cursor:
        cursor.execute(
            "UPDATE incident "
            "   SET walk_shape = GREATEST(walk_shape, %s) "
            " WHERE id = %s "
            "RETURNING walk_shape",
            (shape, incident_id)
        )
        newest: int = the_row_returned(cursor.fetchone())[0]

    return newest


def escalate_unless_ended(conn: psycopg.Connection, incident_id: str, *, at: datetime) -> bool:
    """Moves an incident whose walk stopped without finishing to `escalated`,
    stamping its end, and says whether it did.

    Never from an ending - a person's, as `transition` refuses, nor the walk's
    own. A walk that mitigated the incident and failed after it, in the
    write-up, stopped nowhere: escalating it would call a mitigated incident
    one a person must take over, and re-stamp when it ended. In the statement
    rather than a read before it, for the reason `transition` gives - and
    because a read that failed would leave a walk that did stop unescalated,
    reading as work in progress that nothing is going to pick up.

    Committing is the caller's, as `transition`'s is.
    """
    endings = [status for status in IncidentStatus if status.is_terminal()]

    with conn.cursor() as cursor:
        cursor.execute(
            "UPDATE incident SET status = %s, ended_at = %s "
            " WHERE id = %s AND status <> ALL(%s)",
            (IncidentStatus.ESCALATED, at, incident_id, endings)
        )

        return cursor.rowcount == 1


def withdraw(conn: psycopg.Connection, incident_id: str, *, at: datetime) -> bool:
    """Withdraws an incident from Argus, and says whether it took effect.

    `at` is the moment of the `StatusChanged` that says so, as `transition`'s
    is.

    The one status written from outside the walk. Every other status an
    incident reaches is derived from work the walk did and written by the walk
    itself; this one records something the walk cannot observe - that somebody
    has the failure in hand - so it is written here and the walk finds out by
    reading it back.

    The refusal is the point of the `WHERE`. An incident that resolved was
    resolved by a mitigation still holding the service up, and withdrawing it
    would put the failure back; an incident already withdrawn has had its
    actions undone once, and undoing them again would fight whoever has changed
    them since. Both are refused by the same clause, and refused in the same
    statement that would have made the change - a read followed by a write
    would let two callers both find the incident live and both withdraw it.

    The answer is what tells them apart, and callers act on it: the endpoint
    reports it, and the walk's unwind runs only for the withdrawal that took
    effect, so a second press is not a second undo.

    The account is published only where the status moved: a line claiming the
    incident entered `withdrawn` when it was already there is a claim about the
    incident that is not true.
    """
    withdrawable = [status for status in IncidentStatus if status.accepts_withdrawal()]

    with conn.cursor() as cursor:
        cursor.execute(
            "UPDATE incident SET status = %s, ended_at = %s "
            " WHERE id = %s AND status = ANY(%s)",
            (IncidentStatus.WITHDRAWN, at, incident_id, withdrawable)
        )
        withdrawn = cursor.rowcount == 1

    return withdrawn


def resolve(conn: psycopg.Connection, incident_id: str, *, at: datetime) -> bool:
    """Records that a person reported the incident resolved, and says whether
    it took effect.

    `at` is the moment of the `StatusChanged` that says so, as `transition`'s
    is.

    Written here rather than derived by the walk, for the reason a withdrawal
    is: the walk never concludes `resolved` (spec §10), and what this records -
    that somebody finished the job - is a fact its own state cannot hold. The
    walk finds out by reading it back.

    Accepted from every status `accepts_resolution` names, the terminal endings
    Argus reached by stopping included, and refused for the rest in the same
    statement that would have made the change - a read followed by a write
    would let the walk land a status in between.

    The end an incident already had is kept. Argus having escalated it is when
    its part ended, the postmortem was written to that end and is not
    rewritten, and an end restamped here would put the document out of step
    with its own durations. An incident still running ends now.

    Committing is the caller's, as `transition`'s is.
    """
    resolvable = [status for status in IncidentStatus if status.accepts_resolution()]

    with conn.cursor() as cursor:
        cursor.execute(
            "UPDATE incident SET status = %s, ended_at = COALESCE(ended_at, %s) "
            " WHERE id = %s AND status = ANY(%s)",
            (IncidentStatus.RESOLVED, at, incident_id, resolvable)
        )
        resolved = cursor.rowcount == 1

    return resolved


def get_recent(conn: psycopg.Connection,
               limit: int,
               before: str | None = None,
               shapes: Shapes = RECORD_SHAPES) -> HistoryPage:
    """The newest `limit` incidents, or, given `before`, the newest of those that
    come after that incident in this order. None where there is no such incident.

    A history view opens on what just happened, so the ordering is the whole
    point of the name: oldest-first would put the incident somebody came looking
    for at the bottom of the page. By id where two opened in one moment, or a
    page ending between them would leave one out or show it twice.

    One whose row cannot be read - or was written by a newer Argus - is passed
    over with a warning rather than failing the list: one bad row would
    otherwise take every incident on the page with it. It counts towards `limit`,
    and the older ones are asked for from it where it is the last.
    """
    with conn.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            f"SELECT {_INCIDENT_COLUMNS} "
            "  FROM incident "
            f"{_AFTER_THAT_ONE if before is not None else ''}"
            "ORDER BY created_at DESC, id DESC "
            " LIMIT %(one_more)s",
            {"before": before, "one_more": limit + 1}
        )
        rows = cursor.fetchall()

    page = rows[:limit]

    return HistoryPage(incidents=_those_that_can_be_read(page, shapes),
                       older=str(page[-1]["id"]) if len(rows) > limit else None)


def get_current(conn: psycopg.Connection, shapes: Shapes = RECORD_SHAPES) -> Incident | None:
    """The incident a live view opens on: the newest one being worked on, where
    none is, the newest one waiting to be, and where none is open, the newest
    there has ever been.

    No stored pointer to a "current" incident, because a pointer is a second
    thing that can be wrong about which incident is running. The rule is a
    question the rows already answer. `get_open_besides` has the others that are
    open.

    One that waits comes after one being worked on, because a worker takes the
    most urgent first, and the older of two as urgent: the newest is most often
    the one nothing has happened to yet.

    The fallback matters as much as the rule. An incident that vanished from
    the front page the moment it resolved would leave the screen exactly when
    everybody in the room is looking at it.

    The unfinished are asked for first, and all of them only where there is none: a
    page that polls would otherwise sort every incident there has ever been, each
    time. `false` sorts before `true`, which puts those a worker has taken above those
    still acknowledged, newest first within each.

    Raises `CurrentIncidentUnreadable`, from what stopped it, where that
    incident's row cannot be read. The next one is not answered in its place: a
    live view showing another would hide that this one is there.
    """
    with conn.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            f"SELECT {_INCIDENT_COLUMNS} "
            "  FROM incident "
            f" WHERE {_UNFINISHED} "
            "ORDER BY status = %s, created_at DESC "
            " LIMIT 1",
            (IncidentStatus.ACKNOWLEDGED,)
        )
        row = cursor.fetchone()

        if row is None:
            cursor.execute(
                f"SELECT {_INCIDENT_COLUMNS} "
                "  FROM incident "
                "ORDER BY created_at DESC "
                " LIMIT 1"
            )
            row = cursor.fetchone()

    if row is None:
        return None

    # Any failure, for the reason `_read` gives.
    try:
        return _an_incident(row, shapes)
    except Exception as failure:
        raise CurrentIncidentUnreadable(str(row["id"])) from failure


def get_open_besides(conn: psycopg.Connection,
                     incident_id: str,
                     shapes: Shapes = RECORD_SHAPES) -> list[Incident]:
    """Every unfinished incident but this one, newest first.

    What a live view showing one incident leaves out: one notification about
    several services opens an incident for each.

    One whose row cannot be read is passed over with a warning, as `get_recent`
    does. One at a status that only a newer Argus knows is among them: it is not
    known to be over.
    """
    with conn.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            f"SELECT {_INCIDENT_COLUMNS} "
            "  FROM incident "
            f" WHERE {_UNFINISHED} "
            "   AND id <> %s "
            "ORDER BY created_at DESC",
            (incident_id,)
        )
        rows = cursor.fetchall()

    return _those_that_can_be_read(rows, shapes)


def get_being_finished_besides(conn: psycopg.Connection,
                               incident_id: str,
                               shapes: Shapes = RECORD_SHAPES) -> list[Incident]:
    """Every incident but this one that is over and that Argus is still at work
    on, newest first.

    An incident ends before its run does: a change put back, the code fix and
    the write-up come after. A run waiting for a worker is work still to come, as
    one being walked is.

    One whose row cannot be read is passed over with a warning, as `get_recent`
    does.
    """
    terminal = [status for status in IncidentStatus if status.is_terminal()]

    with conn.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            f"SELECT {_INCIDENT_COLUMNS} "
            "  FROM incident "
            " WHERE status = ANY(%s) "
            "   AND id <> %s "
            f"   AND {_AT_WORK_ON_IT} "
            "ORDER BY created_at DESC",
            (terminal, incident_id)
        )
        rows = cursor.fetchall()

    return _those_that_can_be_read(rows, shapes)


def get_open_by_rule_and_service(conn: psycopg.Connection,
                                 rule: str,
                                 service: str) -> IncidentStanding | None:
    """The newest unfinished incident `rule` opened for `service` that Argus is still at
    work on, if any.

    What a rule firing again while Argus is still on its incident joins: the
    incident going on rather than a second one beside it. Finished incidents are
    not looked at - once one is over, the rule firing again is a new incident - and
    neither is one that never ended and has no run left, where nobody would look at it.
    Nor are other services': a rule watching several pages for each, and the
    service paged for is what an incident investigates.

    Where it stands, not the whole incident: the alert it holds is not read,
    so one whose alert cannot be read is still the incident a firing joins.

    Asked as `get_open_by_service` asks.
    """
    return _the_newest_open(conn, "alert_rule = %(rule)s AND alert_service = %(service)s",
                            {"rule": rule, "service": service})


def get_open_by_service(conn: psycopg.Connection,
                        service: str,
                        *,
                        besides: str | None = None) -> IncidentStanding | None:
    """The newest unfinished incident for `service` that Argus is still at work on,
    whichever rule opened it, if any - and none that is `besides`, for whoever is settling
    that one, whose run still reads as being walked.

    What an alert of another rule joins: one fault is often seen by several rules, and
    each opening an incident would have it investigated several times. Where it stands, as
    `get_open_by_rule_and_service` answers.

    Asked by the statuses this release knows to be unfinished: what is at another is
    a newer Argus's, and is not joined. That none has ended is said beside them for the
    index, and leaves out nothing they do not.
    """
    return _the_newest_open(
        conn, "alert_service = %(service)s AND id IS DISTINCT FROM %(besides)s::uuid",
        {"service": service, "besides": besides}
    )


def _the_newest_open(conn: psycopg.Connection,
                     which: LiteralString,
                     values: Mapping[str, str | None]) -> IncidentStanding | None:
    """The newest unfinished incident Argus is still at work on, of those `which` says, in
    SQL over `values`."""
    still_going = [status for status in IncidentStatus if not status.is_terminal()]

    with conn.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            f"SELECT {_STANDING_COLUMNS} "
            "  FROM incident "
            f" WHERE {which} "
            "   AND status = ANY(%(still_going)s) "
            f"   AND {_UNFINISHED} "
            f"   AND {_AT_WORK_ON_IT} "
            "ORDER BY created_at DESC "
            " LIMIT 1",
            {**values, "still_going": still_going}
        )
        row = cursor.fetchone()

    return where_it_stands(row) if row is not None else None


def raise_urgency(conn: psycopg.Connection, incident_id: str, urgency: Urgency) -> None:
    """Has the incident walked as soon as `urgency` asks for, where that is sooner than
    what it has: an alert that joins must not wait behind the one it joined."""
    conn.execute("UPDATE incident SET urgency = LEAST(urgency, %s) WHERE id = %s",
                 (urgency, incident_id))


def is_withdrawn(conn: psycopg.Connection, incident_id: str) -> bool:
    """Whether a person took the incident off Argus. Asked of the database rather than
    read, so a status only a newer Argus knows is an answer too."""
    with conn.cursor() as cursor:
        cursor.execute("SELECT status = %s FROM incident WHERE id = %s",
                       (IncidentStatus.WITHDRAWN, incident_id))
        withdrawn: bool = the_row_returned(cursor.fetchone())[0]

    return withdrawn


def is_at_work_on(conn: psycopg.Connection, incident_id: str) -> bool:
    """Whether Argus is still at work on the incident, whatever its status: its run waits
    for a worker, or is with one."""
    with conn.cursor() as cursor:
        cursor.execute(f"SELECT {_AT_WORK_ON_IT} FROM incident WHERE id = %s", (incident_id,))
        at_work: bool = the_row_returned(cursor.fetchone())[0]

    return at_work


def get_newest_by_names_and_service(conn: psycopg.Connection,
                                    kind: str,
                                    values: Iterable[str],
                                    service: str) -> IncidentStanding | None:
    """The newest incident for `service` holding any of these names of this
    kind, whatever its status, if any.

    What an alert arriving again is matched to: a reminder of a firing joins
    the incident that firing opened. Every status is looked at, because
    whether an ending lets a reminder join is the caller's to decide. The
    newest, because a firing reminded of after Argus opened a second incident
    for it is held by both, and the newer is the latest word about it. Only
    `service`'s, because one alert group spans every service its rule watches
    and an incident holds every firing its notification carried.

    Where it stands, not the whole incident, as `get_open_by_rule_and_service`
    answers.
    """
    with conn.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            f"SELECT {_STANDING_COLUMNS} "
            "  FROM incident "
            " WHERE alert_service = %s "
            "   AND id IN (SELECT incident_id FROM incident_reference "
            "               WHERE kind = %s AND value = ANY(%s)) "
            "ORDER BY created_at DESC "
            " LIMIT 1",
            (service, kind, list(values))
        )
        row = cursor.fetchone()

    return where_it_stands(row) if row is not None else None


def get(conn: psycopg.Connection,
        incident_id: str,
        shapes: Shapes = RECORD_SHAPES) -> Incident | None:
    """The incident, brought up to the shapes `shapes` are at.

    Raises `RowUnreadable` where its row cannot be read - `NewerShape` where a
    newer Argus wrote its alert or its status: one incident asked for by name
    is not passed over, and read in part it would be read wrong.
    """
    with conn.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            f"SELECT {_INCIDENT_COLUMNS} "
            "  FROM incident "
            " WHERE id = %s",
            (incident_id,)
        )
        row = cursor.fetchone()

    if row is None:
        return None

    with reading_what_was_stored():
        return _an_incident(row, shapes)


def get_standing(conn: psycopg.Connection, incident_id: str) -> IncidentStanding | None:
    """Where the incident stands, whatever its alert holds: the alert is not
    read, so one whose alert cannot be read still answers.

    Raises `NewerShape` at a status this reader does not know."""
    with conn.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            f"SELECT {_STANDING_COLUMNS} "
            "  FROM incident "
            " WHERE id = %s",
            (incident_id,)
        )
        row = cursor.fetchone()

    return where_it_stands(row) if row is not None else None


def get_trace_context(conn: psycopg.Connection, incident_id: str) -> dict[str, str] | None:
    """The trace the incident kept from its alert, or `None` where there is no
    such incident. Its alert is not read, for `get_standing`'s reason."""
    with conn.cursor() as cursor:
        cursor.execute("SELECT trace_context FROM incident WHERE id = %s", (incident_id,))
        row = cursor.fetchone()

    return row[0] if row is not None else None


def _an_incident(row: dict[str, Any], shapes: Shapes) -> Incident:
    """The incident a row of `_INCIDENT_COLUMNS` holds, its alert brought up to
    date before it is read - and its status asked before that, so a row a newer
    Argus moved is said to be newer whatever its alert holds."""
    status = the_status_held(row)
    alert = up_to_date(ALERT, row["shape"], row["alert_payload"], shapes)

    return Incident(id=row["id"],
                    status=status,
                    created_at=row["created_at"],
                    ended_at=row["ended_at"],
                    alert=Alert.model_validate(alert),
                    trace_context=row["trace_context"])


def _those_that_can_be_read(rows: Iterable[dict[str, Any]], shapes: Shapes) -> list[Incident]:
    """The incidents these rows hold, in their order, each that cannot be read
    passed over with a warning."""
    readable = []

    for row in rows:
        read = _read(row, shapes)

        if isinstance(read, Unreadable):
            logger.warning("incident passed over: its row cannot be read", extra={
                ARGUS_INCIDENT_ID: str(row["id"]), "why": read.why, "newer": read.newer
            })
        else:
            readable.append(read)

    return readable


def _read(row: dict[str, Any], shapes: Shapes) -> Incident | Unreadable:
    """The incident a row holds, or what stopped it being read.

    Any failure, not a list of them, for the reason `core.stored.up_to_date` gives.
    """
    try:
        return _an_incident(row, shapes)
    except Exception as failure:
        return Unreadable.of(failure)
