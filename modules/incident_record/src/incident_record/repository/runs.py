"""The queue of incidents waiting to be walked.

The alert endpoint writes a row here and answers; a worker takes it and invokes
the graph. That is the whole of it, and it is what makes an investigation
outlive the request that asked for one - a connection that timed out can no
longer be the only handle on a running incident.

Claiming is `FOR UPDATE SKIP LOCKED`, the standard Postgres queue claim: two
workers cannot take the same run, and a worker that dies mid-claim releases its
lock rather than wedging the row. The lease is a separate thing from the lock
and answers a question the lock cannot - whether the worker that took this run
is still walking it - because a dead worker's lock dies with its connection and
leaves nothing behind to distinguish it from a slow one.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from typing import Final

import psycopg
from core import Fence
from core.models import IncidentStatus
from core.stored import the_word

# Named here as well as in the database's package, where it lives because the
# schema's fence spells `running` too: a suite or a script that reads a run
# through this module takes its state from here.
from postgres import RunState as RunState
from psycopg.errors import LockNotAvailable
from psycopg.rows import class_row, dict_row

from incident_record.repository.advisory_locks import AdvisoryLock
from incident_record.repository.rows import the_row_returned
from incident_record.run import ChangeInFlight, Run, Waiting

# How many of the first runs in line a claim considers. More than
# can be held for a change at once - one per worker - so runs held at the head
# of the queue never keep a claim from the run behind them; few enough that the
# locks a claim tries are counted in tens, whatever the table has grown to.
_RUNS_A_CLAIM_CONSIDERS: Final = 16


# Every column a `Run` is read from, in its order.
_A_RUN: Final = ("id, incident_id, state, claimed_by, leased_until, epoch, failure_reason, "
                 "created_at, retries, not_before, handed_back")

# Whether `run` may be taken: waiting and due - or withdrawn, which waits for
# nothing but its own put-back - or walked by somebody whose lease ran out.
# Said once, because a claim asks it twice: of the runs it considers, and again
# of the one it locks.
_CLAIMABLE: Final = (
    "((run.state = %(queued)s AND (run.not_before IS NULL OR run.not_before <= now()"
    "                              OR (incident.status = %(withdrawn)s"
    "                                  AND NOT run.waits_though_withdrawn)))"
    " OR (run.state = %(running)s AND run.leased_until < now()))"
)


def _the_lock_on_the_change_to(run_id: str) -> str:
    """The advisory lock a run is held for a change by, for a run id said in SQL.

    One spelling for every caller, the id canonicalised on the way: the hold is
    handed the id as the walk said it, a claim reads it off the row, and a hash
    of two spellings of one uuid is two locks - a claim that stopped skipping
    the run its change is being made for, with nothing to say so. Two runs whose
    ids hash alike share a lock, which costs a claim a run it could have taken
    until the change is done - never a second walk.
    """
    return f"{int(AdvisoryLock.RUN_HELD_FOR_A_CHANGE)}, hashtext(({run_id})::uuid::text)"


def enqueue(conn: psycopg.Connection, incident_id: str) -> str:
    """Puts one incident in line to be walked, and returns the run's id.

    Committing is the caller's. The endpoint's whole promise is that the run
    outlives the request, so it commits the run before it answers.
    """
    with conn.cursor() as cursor:
        cursor.execute(
            "INSERT INTO incident_run (incident_id, state) VALUES (%s, %s) RETURNING id",
            (incident_id, RunState.QUEUED)
        )
        row = the_row_returned(cursor.fetchone())

    return str(row[0])


def claim(conn: psycopg.Connection,
          claimed_by: str,
          lease: timedelta) -> Run | None:
    """Takes one run to walk, or answers that there is nothing to take.

    The most urgent incident's first, and of two as urgent the older run's: how urgent
    is the alert's own word for it (`core.models.Urgency`). A steady stream of urgent
    incidents keeps the rest waiting, which is what urgent means.

    A second worker is harmless rather than merely unlikely: a run another
    worker is claiming is passed over rather than queued behind, so two workers
    starting together take two different runs and never the same one twice. The
    claiming worker holds the run's lock below (the change's), which this claim
    only tries; `SKIP LOCKED` passes over a row something else is writing - a
    renewal, a settling - in the same way.

    A run whose lease has run out is taken back, because the worker holding it
    is no longer walking it - a claim is renewed while a run is alive, so an
    expired lease means the holder stopped. It is resumed rather than restarted:
    the graph is invoked on the incident's own thread, and the checkpointer
    replays what was already done.

    Every claim moves the run's epoch on, a taking-back included, so the claim
    it replaced can tell it no longer holds the run.

    A run requeued to be tried again waits out its `not_before` first - unless
    its incident was withdrawn meanwhile. What a withdrawn incident's walk does
    next is put back what it changed, which asks nothing of what its walk was
    waiting for, and Argus's changes would otherwise stand until the wait was
    over. Not where the put-back is itself what was requeued
    (`try_again_later`): taken at once, it would spend its tries in a moment. A
    resolution keeps the wait: its walk goes on to the write-up, which needs
    what the wait is for.

    A run the write tier is changing the world for is passed over, whatever its
    lease says (`hold_for_a_change`): taken now, a second walk would start while
    the first one's change is still being made. Tried rather than waited on,
    for `SKIP LOCKED`'s reason, and held only until this claim commits - a hold
    arriving meanwhile waits for it, and then reads the epoch it moved on.

    Tried only of the first `_RUNS_A_CLAIM_CONSIDERS` runs that may be taken,
    chosen first in a subquery the lock cannot reach into. Asked of the table
    itself, the lock is tried of every run that may be taken, so a claim holds
    one for every run in the backlog until it commits, from a lock table every
    other lock shares. So a claim tries as many as it reads before one is free -
    first in line first, as the plan reads them, so usually the one it takes and any
    held ahead of it - and never more than it considers, each let go at its
    commit. A try that fails takes nothing; one it locked and then passed over -
    a row something else is writing, or a run no longer claimable when asked
    again - costs a hold arriving in that moment a moment's wait, never a run
    lost. The run is asked again whether it may be taken once it is locked,
    since another claim may have taken it between the choosing and the lock.
    """
    with conn.cursor(row_factory=class_row(Run)) as cursor:
        cursor.execute(
            "UPDATE incident_run SET state = %(running)s, claimed_by = %(claimed_by)s, "
            "leased_until = now() + %(lease)s, epoch = epoch + 1 "
            "WHERE id = ("
            "    SELECT run.id FROM ("
            "        SELECT run.id, run.created_at, incident.urgency"
            "        FROM incident_run run JOIN incident ON incident.id = run.incident_id"
            f"       WHERE {_CLAIMABLE}"
            "        ORDER BY incident.urgency, run.created_at"
            "        LIMIT %(considered)s"
            "    ) considered"
            "    JOIN incident_run run ON run.id = considered.id"
            "    JOIN incident ON incident.id = run.incident_id"
            f"   WHERE pg_try_advisory_xact_lock({_the_lock_on_the_change_to('considered.id')})"
            f"     AND {_CLAIMABLE}"
            "    ORDER BY considered.urgency, considered.created_at"
            "    LIMIT 1"
            "    FOR UPDATE OF run SKIP LOCKED"
            ") "
            f"RETURNING {_A_RUN}",
            {"running": RunState.RUNNING, "claimed_by": claimed_by, "lease": lease,
             "queued": RunState.QUEUED, "withdrawn": IncidentStatus.WITHDRAWN,
             "considered": _RUNS_A_CLAIM_CONSIDERS}
        )
        claimed = cursor.fetchone()

    return claimed


def nobody_has_started(conn: psycopg.Connection,
                       longer_than: timedelta,
                       *,
                       and_nobody_was_told_by: str) -> list[Waiting]:
    """The incidents whose run has waited `longer_than` with no worker having ever taken
    it, the longest first - leaving out each whose account holds an event of the kind
    named, and each a person has ended meanwhile.

    Measured on the database's clock, which is the one a run is stamped by.
    """
    with conn.cursor(row_factory=class_row(Waiting)) as cursor:
        cursor.execute(
            "SELECT run.incident_id::text AS incident_id, run.created_at AS since "
            "FROM incident_run run JOIN incident ON incident.id = run.incident_id "
            "WHERE run.state = %(queued)s AND run.epoch = 0 "
            "  AND incident.status = %(acknowledged)s "
            "  AND run.created_at < now() - %(longer_than)s "
            "  AND NOT EXISTS (SELECT 1 FROM incident_event said "
            "                  WHERE said.incident_id = run.incident_id "
            "                    AND said.kind = %(told_by)s) "
            "ORDER BY run.created_at",
            {"queued": RunState.QUEUED, "acknowledged": IncidentStatus.ACKNOWLEDGED,
             "longer_than": longer_than, "told_by": and_nobody_was_told_by}
        )

        return cursor.fetchall()


def renew(conn: psycopg.Connection, held: Run, lease: timedelta) -> bool:
    """Says the worker holding this run is still walking it, and answers
    whether it still holds it.

    An investigation legitimately takes minutes, so a lease set once at claim
    time would either be long enough to keep a dead worker's run from being
    taken back for as long, or short enough to let a live worker's run be taken from it.
    Renewing is what lets it be short.

    Only the claim that holds the run renews it: one whose run was taken back,
    or settled, extends nothing and is told so - a lease extended by the holder
    it was taken from would keep the new holder's run from being taken back
    when that holder stops.
    """
    with conn.cursor() as cursor:
        cursor.execute(
            "UPDATE incident_run SET leased_until = now() + %s "
            "WHERE id = %s AND epoch = %s AND state = %s RETURNING id",
            (lease, held.id, held.epoch, RunState.RUNNING)
        )
        still_held = cursor.fetchone() is not None

    return still_held


def finish(conn: psycopg.Connection, held: Run) -> bool:
    """Marks a run walked to its end, whatever end the graph reached, and
    answers whether this claim still held it to mark.

    Nothing about whether the incident was resolved: a walk that escalated is
    as finished as one that resolved, and the incident's own status is where
    that difference is recorded.
    """
    return _settle(conn, held, RunState.DONE, failure_reason=None)


def record_the_failure(conn: psycopg.Connection, held: Run, reason: str) -> bool:
    """Keeps why a run's walk failed, the run still being worked, and answers
    whether this claim still held it to keep that on.

    Before anything the walk changed is put back, so that a claim taking the run
    from a worker that stopped in between finds that the walk is over. The run
    stays `running`, because the write tier changes nothing for one that is not,
    and the putting back is still to come. So a reason is no sign that a run has
    settled: its state says that.

    Only by the claim that holds the run, as settling is. Committing is the
    caller's.
    """
    with conn.cursor() as cursor:
        cursor.execute(
            "UPDATE incident_run SET failure_reason = %s "
            "WHERE id = %s AND epoch = %s AND state = %s RETURNING id",
            (reason, held.id, held.epoch, RunState.RUNNING)
        )

        return cursor.fetchone() is not None


def fail(conn: psycopg.Connection, held: Run, reason: str) -> bool:
    """Records that a run stopped badly, and why, and answers whether this
    claim still held it to record.

    The reason is stored rather than logged, because an incident whose run
    failed has to be tellable from one still being worked - and a log line is
    not something the incident can be read alongside.
    """
    return _settle(conn, held, RunState.FAILED, failure_reason=reason)


def try_again_later(conn: psycopg.Connection,
                    held: Run,
                    wait: timedelta,
                    *,
                    though_withdrawn: bool) -> bool:
    """Requeues a run to be taken again once `wait` is over, counted as one
    more try, and answers whether this claim still held it to requeue.

    For a walk that could not get an answer from the model, the database or
    Argus's own write server for now, or met a row a newer Argus wrote. The next
    claim resumes it from its checkpoint, where it stopped, so nothing the walk did
    is undone or done again - its claims on actions included, which the resumed walk answers as it
    would a dead worker's.

    The wait ends where the incident is withdrawn, unless `though_withdrawn`,
    which is for a run whose putting back is what has to wait.

    No reason is written, since a run tried again has not failed. One already on it -
    its walk failed, and what came after is what has to wait - stays.

    Only by the claim that holds the run, as settling is, and for the same
    reason: one since taken back would take the run from the worker walking it.
    Committing is the caller's.
    """
    with conn.cursor() as cursor:
        cursor.execute(
            "UPDATE incident_run SET state = %s, retries = retries + 1, "
            "not_before = now() + %s, waits_though_withdrawn = %s, "
            "claimed_by = NULL, leased_until = NULL "
            "WHERE id = %s AND epoch = %s AND state = %s RETURNING id",
            (RunState.QUEUED, wait, though_withdrawn, held.id, held.epoch, RunState.RUNNING)
        )

        return cursor.fetchone() is not None


def wait_before_settling(conn: psycopg.Connection, held: Run, wait: timedelta) -> bool:
    """Puts a run whose work is done back in line until `wait` is over, and answers
    whether this claim still held it to put back.

    For an incident that is over while a rule that joined it still has time to stop
    firing. The worker takes other runs meanwhile, and the next claim of this one asks the
    rule again.

    Nothing went wrong, so it is none of the run's tries, and the claim that gave it back
    is not one that ended with nothing settled: `handed_back` moves on with the epoch. A
    reason kept on the run stays on it, so a walk that failed is not begun again.

    Only by the claim that holds the run, as settling is. Committing is the caller's.
    """
    with conn.cursor() as cursor:
        cursor.execute(
            "UPDATE incident_run SET state = %s, handed_back = handed_back + 1, "
            "not_before = now() + %s, waits_though_withdrawn = false, "
            "claimed_by = NULL, leased_until = NULL "
            "WHERE id = %s AND epoch = %s AND state = %s RETURNING id",
            (RunState.QUEUED, wait, held.id, held.epoch, RunState.RUNNING)
        )

        return cursor.fetchone() is not None


def hand_back(conn: psycopg.Connection, held: Run) -> bool:
    """Puts a run back in line to be taken at once, its worker having been told to
    stop, and answers whether it did.

    The next claim resumes it from its checkpoint, as one taken back. Not where
    the claim no longer holds it, and not where the write tier is making a change
    for it (`hold_for_a_change`): that is tried and never waited for, since a
    change can take longer than a stopping process is given. The lease then covers
    the run.

    A reason kept on the run stays on it, so a walk that is over is not begun
    again. Committing is the caller's.
    """
    with conn.cursor() as cursor:
        cursor.execute(
            "UPDATE incident_run SET state = %(queued)s, handed_back = handed_back + 1, "
            "claimed_by = NULL, leased_until = NULL "
            "WHERE id = %(run_id)s AND epoch = %(epoch)s AND state = %(running)s "
            f"AND pg_try_advisory_xact_lock({_the_lock_on_the_change_to('%(run_id)s')}) "
            "RETURNING id",
            {"queued": RunState.QUEUED, "running": RunState.RUNNING,
             "run_id": held.id, "epoch": held.epoch}
        )

        return cursor.fetchone() is not None


def is_held(conn: psycopg.Connection, held: Fence) -> bool:
    """Whether the run is still at the claim `held` names, and still being
    walked.

    A read and nothing more: no lock is taken, because what asks is a walk
    deciding whether its next turn is worth paying for, and a run taken back a
    moment after the answer is caught by the next write, which the database
    refuses.
    """
    with conn.cursor() as cursor:
        cursor.execute(
            "SELECT 1 FROM incident_run WHERE id = %s AND epoch = %s AND state = %s",
            (held.run_id, held.epoch, RunState.RUNNING)
        )

        return cursor.fetchone() is not None


@contextmanager
def hold_for_a_change(conn: psycopg.Connection, held: Fence) -> Iterator[bool]:
    """Whether the run is still at the claim `held` names, and still being
    walked - and, where it is, the run kept so until the block ends.

    Asked by the write tier before it changes the world for a walk. Kept, not
    only read, because a run taken back between the answer and the change would
    have the change made for a claim that no longer holds it. So a long change
    can outlast the lease: the run is still not taken back until it is done.

    Kept by an advisory lock the session holds, which a claim skips and a
    hand-back gives way to, rather than by a lock on the run's row. A row lock
    lives only inside a transaction, and a transaction left open for the length
    of a restart holds back the event log for every incident (`events.get_since`
    shows nothing newer than the oldest transaction still running). An advisory
    lock is no transaction's, so `conn` is meant to be one that commits each
    statement as it is said. The walk's own fenced writes never meet it, and
    neither does a renewal or a settling. A claim skipping the run is what keeps
    a second walk off it, and a hand-back giving way what keeps it from being put
    in line in the middle of its change.

    Taken first, and in a statement of its own. A claim holds the lock for as
    long as it takes to commit, so a hold can find itself waiting on one - and a
    read in the same statement would have taken its snapshot before the wait,
    missing the epoch the claim moved on and keeping the run for a claim that
    no longer holds it. Read after, it sees what the claim committed.

    Waited on for no longer than `conn`'s `lock_timeout`, which is the caller's
    to set: above any claim's commit, and far below any change. Held longer than
    that, the run has a change being made for it already, and `ChangeInFlight`
    says so rather than waiting to make it a second time.

    Let go however the block ends; a connection that could not let go is the
    caller's to close, which lets go too.
    """
    lock = _the_lock_on_the_change_to("%(run_id)s")

    with conn.cursor() as cursor:
        try:
            cursor.execute(f"SELECT pg_advisory_lock({lock})", {"run_id": held.run_id})
        except LockNotAvailable as held_already:
            raise ChangeInFlight(
                f"a change for run [{held.run_id}] is already being made"
            ) from held_already

        try:
            cursor.execute(
                "SELECT 1 FROM incident_run WHERE id = %s AND epoch = %s AND state = %s",
                (held.run_id, held.epoch, RunState.RUNNING)
            )

            yield cursor.fetchone() is not None
        finally:
            cursor.execute(f"SELECT pg_advisory_unlock({lock})", {"run_id": held.run_id})


def get(conn: psycopg.Connection, run_id: str) -> Run | None:
    """One run by its id."""
    with conn.cursor(row_factory=class_row(Run)) as cursor:
        cursor.execute(
            f"SELECT {_A_RUN} FROM incident_run WHERE id = %s",
            (run_id,)
        )

        return cursor.fetchone()


def get_run_for_incident(conn: psycopg.Connection, incident_id: str) -> Run | None:
    """The most recent run recorded for one incident.

    Named for what it looks up by, rather than sharing `get`'s name: the
    argument is not the run's identity, and one incident can have been walked
    more than once.

    Raises `NewerShape` at a state this reader does not know. The queue's own
    reads choose their runs by the states they know, and cannot meet one.
    """
    with conn.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            f"SELECT {_A_RUN} FROM incident_run "
            "WHERE incident_id = %s ORDER BY created_at DESC LIMIT 1",
            (incident_id,)
        )
        row = cursor.fetchone()

    if row is None:
        return None

    state = the_word(RunState, row["state"], "a run's [state]")

    return Run.model_validate({**row, "state": state})


def get_unsettled_runs(conn: psycopg.Connection) -> list[Run]:
    """Every run still waiting to be walked or being walked, oldest first.

    Both, because a run waiting is as live as one being walked: a worker takes
    it the moment one is free, and acts on whatever is there when it does. A
    run that finished or failed acts on nothing again.
    """
    with conn.cursor(row_factory=class_row(Run)) as cursor:
        cursor.execute(
            f"SELECT {_A_RUN} FROM incident_run "
            "WHERE state IN (%s, %s) ORDER BY created_at",
            (RunState.QUEUED, RunState.RUNNING)
        )

        return cursor.fetchall()


def _settle(conn: psycopg.Connection,
            held: Run,
            state: RunState,
            failure_reason: str | None) -> bool:
    """How a run stops, either way - only by the claim that holds it.

    The lease is released with it: a settled run is nobody's, and leaving a
    worker's name on it would make a finished run look like one being walked by
    somebody who never let go.

    A claim since taken back settles nothing: the run is another worker's to
    walk, and settling it here would end that walk where nothing would ever
    take it up again. The lease does not decide that - the epoch does - so a
    holder whose lease ran out with nobody taking the run settles it still.

    Committing is the caller's. A failed run's claims, its escalation and its
    failure are one moment, and the caller is the one holding all three.
    """
    with conn.cursor() as cursor:
        cursor.execute(
            "UPDATE incident_run SET state = %s, failure_reason = %s, "
            "claimed_by = NULL, leased_until = NULL "
            "WHERE id = %s AND epoch = %s AND state = %s RETURNING id",
            (state, failure_reason, held.id, held.epoch, RunState.RUNNING)
        )

        return cursor.fetchone() is not None
