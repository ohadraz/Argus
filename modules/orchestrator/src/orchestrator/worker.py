"""The process that walks incidents.

It does one thing in a loop: take a run, walk it, settle it. Everything that
makes an investigation slow - the model, the retrieval, the wait for a service
to recover - happens here, in a process nobody is holding a connection open to.

A worker takes work rather than being given it, which is what makes a second
one harmless and a restart uneventful: the queue is the only coordination, and
a run whose worker stopped is simply the oldest thing nobody holds a lease on.

The process itself - its pools, its sessions to both tiers, its store, the
walk's collaborators - is built by its root, `apps.worker`, which hands
`work_forever` the walk and the unwind it runs.
"""

from __future__ import annotations

import logging
import socket
import threading
import time
from collections.abc import Callable, Generator
from contextlib import contextmanager
from datetime import timedelta
from os import getpid
from typing import Final

from core import DeclaredSettings, Fence, Holding, said_with_its_type, utc_now, was_lost
from core.models import IncidentStatus
from core.telemetry import ARGUS_RUN_ID
from incident_events import StatusChanged, publish
from incident_record import (
    NO_TRACE_CONTEXT,
    EndedByAPerson,
    NoLongerOpen,
    Run,
    events_into_connection,
    incident_reads_on,
    inside_the_incidents_trace,
    run_queue_on,
)
from mitigation import VERIFICATION_TIMEOUT_SECONDS
from opentelemetry import baggage, context
from opentelemetry.trace import Tracer
from postgres import Connections, StoreError, StoreUnavailable, UnitOfWork, atomic, fence
from pydantic import BaseModel, ConfigDict, Field

from orchestrator.later_tries import A_LATER_TRY_MAY_PASS
from orchestrator.renewing import between_renewals, keep_renewing

logger = logging.getLogger(__name__)

# How a walk is performed. Injected so that what this module does with a run -
# claim it, renew while it walks, settle it either way - can be tested without
# a graph, a model or an MCP server behind it.
type Walk = Callable[[str], None]

# How an incident that ended without finishing is put back. Injected for the
# same reason `Walk` is: what this module does with a run is assertable without
# a flag provider behind it.
type Unwind = Callable[[str], None]

# What the span one claimed run is worked inside is called.
RUN_SPAN: Final = "run"

# How many of Mitigation's longest waits with nothing measured a claim survives
# before another worker may take the run back. More than one, because a walk can
# verify more than one action; small enough that a worker killed mid-walk does
# not leave its incident sitting for an hour.
_LEASES_PER_LONGEST_WAIT: Final = 4

# How much longer each wait before trying again is than the one before.
_EACH_WAIT_OVER_THE_LAST: Final = 5


class RunSettings(DeclaredSettings):
    """How a worker takes runs: how long a claim holds, how long it waits on an
    empty queue, and how a run a later try may finish is tried again.

    Read by the worker's root and handed to `work_forever`, which is the only
    reader.
    """

    # How long a claim holds a run before another worker may take it back. A
    # worker renews this while it walks, so it bounds how long a *stopped*
    # worker's run sits unwalked - not how long a run may take.
    #
    # A multiple of the longest wait a walk takes with nothing measured
    # (`mitigation.VERIFICATION_TIMEOUT_SECONDS`), so a claim is not lost to one
    # of them while the renewal thread happens to be between renewals. The
    # renewal is what covers a *long* wait, and it has to be: how long a
    # verification watches is measured off the incident, so a service that will
    # not hold still is watched for as many clear minutes as its own rhythm
    # demands and no figure here bounds it.
    run_lease_seconds: float = Field(
        default=VERIFICATION_TIMEOUT_SECONDS * _LEASES_PER_LONGEST_WAIT, gt=0.0
    )

    # How long a worker waits before asking the queue again, having found it
    # empty. The wait a real alert pays before anything starts on it, so it is
    # short - and it is only paid when there is nothing to do, since a worker
    # that found work looks again immediately.
    run_poll_interval_seconds: float = Field(default=2.0, gt=0.0)

    # How many times a run is tried where its walk could not get an answer from
    # the model for now, or met a row a newer Argus wrote, and how long it waits
    # before the second try. Each wait after that is five times the one before.
    # Nothing else is tried again, since nothing else would be answered
    # differently a minute later. A try that asks the model is paid for, which
    # is why the count is small: three tries, each of which the model client
    # retries twice itself, is nine requests at most.
    run_attempts: int = Field(default=3, gt=0)
    run_first_retry_wait_seconds: float = Field(default=60.0, gt=0.0)


class TryingAgain(BaseModel):
    """How a run whose walk could not get an answer from the model for now, or
    met a row a newer Argus wrote, is tried again: `attempts` tries in all, the
    wait before the second one `first_wait`, and each wait after that five
    times the one before.

    `attempts` counts the first try, so one means never tried again.
    """

    model_config = ConfigDict(frozen=True)

    attempts: int
    first_wait: timedelta

    @classmethod
    def of(cls, settings: RunSettings) -> TryingAgain:
        return cls(attempts=settings.run_attempts,
                   first_wait=timedelta(seconds=settings.run_first_retry_wait_seconds))

    def wait_after(self, retries: int) -> timedelta:
        """The wait before the next try, once a run has been requeued `retries`
        times before."""
        # Named for its type: an int raised to an int is `Any` to mypy, since a
        # negative power would be a float.
        grown: int = _EACH_WAIT_OVER_THE_LAST ** retries

        return self.first_wait * grown


@contextmanager
def _the_claim_kept_alive(held: Run,
                          lease: timedelta,
                          connections: Connections) -> Generator[None]:
    """Renews this run's claim for as long as the body is running.

    Without this the walk simply lost the run part-way through. `claim` takes
    back a run whose lease has expired and *resumes* it from its checkpoint, so
    one incident was walked twice at once - two agents reading the same evidence,
    each free to act on the world, and every model call billed twice. It was
    found in a recording corpus, where one walk's answers had been stored under
    another walk's name because both were live together.

    On its own connection and in its own thread: the connection this worker
    claims with belongs to the caller, and a database connection is not two
    threads' to share. How it renews is `keep_renewing`'s.
    """
    stop = threading.Event()
    renewing = threading.Thread(
        target=keep_renewing, args=(held, lease, connections, stop.wait),
        name=f"renew-{held.id}", daemon=True
    )
    renewing.start()

    try:
        yield
    finally:
        stop.set()
        renewing.join(timeout=between_renewals(lease))


def take_one_run(work: UnitOfWork,
                 claimed_by: str,
                 lease: timedelta,
                 walk: Walk,
                 unwind: Unwind,
                 ended_by_a_person: EndedByAPerson,
                 connections: Connections,
                 tracer: Tracer | None = None,
                 holding: Holding | None = None,
                 *,
                 trying_again: TryingAgain) -> bool:
    """Takes one run if there is one, walks it, and says whether it found any.

    Answers `False` for an empty queue rather than blocking on it, so the
    waiting is the caller's to decide - a loop that sleeps, a test that does
    not.

    A walk that raises because the model could not be reached for now is
    requeued to be tried again, as `trying_again` says. Nothing about the
    incident is wrong, and the same question a minute later gets an answer:
    the run is resumed from its
    checkpoint by whichever claim takes it next, so the incident stays where
    the walk had taken it and nothing it changed is put back. Its last try
    fails as any other failure does - and the walk is told it is the last
    (`Holding.on_its_last_try`), so that a write-up the model cannot be
    reached for ends the write-up rather than the run.

    A walk that raises because a row was written by a newer Argus is requeued
    the same way. During an upgrade workers of both releases claim runs, and
    the newer one reads what this one cannot. Its tries are counted too: where
    no such worker comes - the upgrade was undone - the incident has to reach a
    person rather than wait for ever. A put-back that meets such a row is
    requeued so too, and waits though its incident is withdrawn.

    Any other walk that raises settles the run as failed and does not re-raise:
    one incident Argus could not finish must not stop it working on the next,
    and the failure is recorded where the incident can be read beside it. An
    incident whose row nobody can read is one of these, which is why nothing
    here reads the whole incident before the walk does: what is asked of it
    outside the walk is its trace and where it stands, and neither needs the
    alert it holds.
    Before the walk reached an ending, the incident is also escalated and
    unwound, because a run that failed there is a run that ended without
    finishing - the same thing a withdrawal makes of one, and the same answer:
    a change it made may be standing for a reason nobody will now finish
    judging, and no later run is coming to tidy up after the one that died.
    After an ending of the walk's own - mitigated, escalated, recommended,
    disproven - neither: the walk failed in what comes after its ending, the
    write-up above all, and escalating a mitigated incident or putting back the
    fix it confirmed would undo what the walk had finished.

    The same question is asked either side of the walk: has a person ended
    this incident, and how. An incident withdrawn before anybody claimed it is
    never walked: a person has it in hand, and a walk of it would only stop at
    its first node. One withdrawn partway through is walked, stops at its next
    node boundary, and is unwound on the way out. One nobody stopped is walked
    and leaves the world as the walk left it.

    A resolution is walked whenever it came, and never unwound. The person who
    reported the incident over is owed the write-up, which only the walk
    writes, and has the world as it is - putting Argus's changes back behind
    them would be Argus second-guessing the one report it does not test. That
    holds for a run that failed too, which is the one place it could slip: a
    failed run is otherwise unwound.

    Unwinding here rather than inside the walk because it is not part of
    investigating anything: it is what the process does with an incident that
    ended without finishing, and it has to happen for a run that was never
    walked at all.

    The whole run - walk, unwind and settling - is one span continuing the
    trace the incident kept from its alert, so an incident is one trace however
    many runs it takes. The run's id is in the baggage beside the incident's,
    for every log line written anywhere inside it. `tracer` defaults to the
    process's own.

    And all of it is written for this claim of the run (`core.fencing`):
    the run is what the process is `holding` while it is worked, which fences
    every connection the walk is handed as it is handed out, and this worker's
    own connection is fenced with it until the run is settled. A store that
    refuses a write because the run was taken back meanwhile has said the run
    is lost, wherever it said it, and is answered as `RunLost` is - with
    nothing written after it. `holding` is the process's own where the walk's
    connections are fenced by it, and nobody's otherwise.
    """
    claimed = run_queue_on(work).claim(claimed_by, lease)
    # At once, and whether or not there was a run to take: a claim nobody else
    # can see yet is a run a second worker takes as well, and an empty claim
    # left open would hold this connection's transaction across the wait for
    # the next one.
    work.commit()

    if claimed is None:
        return False

    held = Fence(run_id=claimed.id, epoch=claimed.epoch)
    held_by = holding if holding is not None else Holding()
    # Asked once, of the one rule: the walk is told it, so that what it writes
    # on its last try has no later one to wait for, and a failure a later try
    # may get past is requeued on any other.
    last_try = claimed.retries + 1 >= trying_again.attempts

    # Read on a connection of its own, so that `work` is the claim's, the
    # fence's and the settling's alone.
    with connections() as reading:
        kept = incident_reads_on(reading).trace_context(claimed.incident_id)

    with (
        inside_the_incidents_trace(claimed.incident_id,
                                   kept if kept is not None else NO_TRACE_CONTEXT,
                                   RUN_SPAN, tracer=tracer) as span,
        _the_run_in_the_baggage(claimed.id),
        held_by.of(held, last_try=last_try),
        _fenced(work, held)
    ):
        span.set_attribute(ARGUS_RUN_ID, claimed.id)
        logger.info("run claimed", extra={"worker": claimed_by})
        # Whether what fails is the putting back, whose wait a withdrawal does
        # not end: it is the withdrawal's own work that has to wait.
        putting_back = False

        try:
            with _the_claim_kept_alive(claimed, lease, connections):
                walked = ended_by_a_person(claimed.incident_id) is not IncidentStatus.WITHDRAWN

                if walked:
                    walk(claimed.incident_id)

                if ended_by_a_person(claimed.incident_id) is IncidentStatus.WITHDRAWN:
                    logger.info("incident withdrawn, unwinding", extra={"walked": walked})
                    putting_back = True
                    unwind(claimed.incident_id)
        except Exception as failure:
            if was_lost(failure):
                _the_run_was_lost()
            elif isinstance(failure, A_LATER_TRY_MAY_PASS) and not last_try:
                _requeue_to_try_again(work, claimed, failure, trying_again,
                                      though_withdrawn=putting_back)
            else:
                logger.exception("run failed")
                _settle_the_failure(work, claimed, failure, unwind, ended_by_a_person,
                                    connections)
        else:
            if _settled_as_finished(work, claimed):
                logger.info("run finished")
            else:
                _the_run_was_lost()

    return True


@contextmanager
def _fenced(work: UnitOfWork, held: Fence) -> Generator[None]:
    """`work` writes for `held` while the run is worked, and for nothing after -
    however the run ended, its being lost included."""
    fence(work, held)

    try:
        yield
    finally:
        fence(work, None)


def _requeue_to_try_again(work: UnitOfWork,
                          held: Run,
                          failure: Exception,
                          trying_again: TryingAgain,
                          *,
                          though_withdrawn: bool) -> None:
    """Requeues a run to be tried again, committed - or, where the run
    was taken back, does nothing and says so. Its wait is kept though the
    incident is withdrawn where `though_withdrawn`."""
    if not run_queue_on(work).try_again_later(held, trying_again.wait_after(held.retries),
                                              though_withdrawn=though_withdrawn):
        work.rollback()
        _the_run_was_lost()
        return

    work.commit()
    logger.warning("run requeued to try again", extra={"retries": held.retries + 1},
                   exc_info=failure)


def _settle_the_failure(work: UnitOfWork,
                        held: Run,
                        failure: Exception,
                        unwind: Unwind,
                        ended_by_a_person: EndedByAPerson,
                        connections: Connections) -> None:
    """Puts back what a failed walk changed and settles its run as failed - or,
    where either finds the run taken back, does neither and says so.

    Puts nothing back where the walk had already ended the incident itself -
    see `take_one_run` - nor where how the incident stands cannot be read.
    Whether it is escalated is not this read's to say: the statement that
    escalates refuses an incident that has ended, so a read that failed leaves
    nothing standing mid-walk.
    """
    if _to_be_put_back(connections, held.incident_id):
        try:
            _put_back_what_it_changed(unwind, ended_by_a_person, held.incident_id)
        except Exception as error:
            if not was_lost(error):
                raise

            _the_run_was_lost()
            return

    if not _settled_as_failed(work, held, failure):
        _the_run_was_lost()


def _to_be_put_back(connections: Connections, incident_id: str) -> bool:
    """Whether a failed run's changes are still to be put back as far as its
    walk is concerned: not where the walk reached an ending of its own, whose
    fix putting back would undo.

    A person's endings are `_put_back_what_it_changed`'s to answer, and an
    incident with no row is one there is nothing to keep. Read on a connection
    of its own, so that the worker's is the settling's alone. Where it cannot
    be read, nothing is put back: undoing the fix of an incident the walk had
    mitigated is the error this exists to prevent, and a change left in place
    is one a person can put right.
    """
    try:
        with connections() as reading:
            incident = incident_reads_on(reading).standing(incident_id)
    except Exception:
        logger.exception("how the incident stood could not be read after a failed run, "
                         "so nothing was put back")
        return False

    if (incident is not None and incident.status.is_terminal()
            and not incident.status.is_a_persons_ending()):
        logger.info("incident ended by its walk, leaving it as the walk left it")
        return False

    return True


def _settled_as_failed(work: UnitOfWork,
                       held: Run,
                       failure: Exception) -> bool:
    """Settles a run whose walk failed, and answers whether this claim still
    held it to settle.

    One transaction, committed once: the claims it left open, the incident
    handed to a person, and the run's failure. A failed run is never taken
    again, so a claim it left open would read as an action in flight for good;
    and the three are one moment, so a reader never finds the run failed with
    its incident still mid-walk. The failure is written last, so every write
    before it is made while the run still reads as this claim's.

    Where the run was taken back, none of it is written: the incident is
    another walk's now, and failing it, escalating it or settling its claims
    from here would end that walk part-way through. The fence on `work` is
    what says so, refusing the first write; the run's failure is written only
    for the claim that holds it, as a second guard.
    """
    try:
        with atomic(work) as settling:
            run_queue_on(work).settle_claims(held.incident_id)
            _the_incident_needs_a_person(work, held.incident_id, failure)
            # After the escalation, which refuses an incident a person ended:
            # a withdrawal landing before it is then seen by this write, which
            # asks the incident's status itself.
            _no_longer_open_once_settled(work, held.incident_id)
            settled = run_queue_on(work).fail(held, said_with_its_type(failure))

            if not settled:
                settling.abandon()
    except StoreError as refused:
        if not was_lost(refused):
            raise

        return False

    return settled


def _settled_as_finished(work: UnitOfWork, held: Run) -> bool:
    """Settles a run walked to its end, and answers whether this claim still
    held it to settle - in one commit, or in none where it was taken back.

    A run that finished has normally answered every claim it made. The one it
    has not is the run taken back from a dead worker and found withdrawn -
    unwound, never walked, and finished with the dead worker's claim still open.
    """
    try:
        with atomic(work) as settling:
            run_queue_on(work).settle_claims(held.incident_id)
            _no_longer_open_once_settled(work, held.incident_id)
            settled = run_queue_on(work).finish(held)

            if not settled:
                settling.abandon()
    except StoreError as refused:
        if not was_lost(refused):
            raise

        return False

    return settled


def _no_longer_open_once_settled(work: UnitOfWork, incident_id: str) -> None:
    """The incident's changes that stop being open on their subjects once its
    run settles, finished or failed (spec §11.1).

    Every change of a kind with no way back - nothing of a restart or a
    discard stands, and a settled run finishes none it left in flight. And,
    where the incident is withdrawn, every change: a withdrawn incident is
    neither resolved nor withdrawn again, so what its unwind left standing
    would otherwise hold its subjects open for ever. Whether it is withdrawn is
    asked in the write, not read before it. Committing is the settling's.
    """
    at = utc_now()
    run_queue_on(work).no_longer_open(incident_id, at,
                                      which=NoLongerOpen.KINDS_WITH_NO_WAY_BACK)
    run_queue_on(work).no_longer_open(incident_id, at,
                                      which=NoLongerOpen.ROWS_OF_A_WITHDRAWN_INCIDENT)


def _the_run_was_lost() -> None:
    """Says once that this run is another claim's now, and that nothing was
    written about it from here."""
    logger.warning("run lost, leaving it to whoever holds it now")


@contextmanager
def _the_run_in_the_baggage(run_id: str) -> Generator[None]:
    """The run's id in the baggage for as long as the run is worked, and gone after."""
    named = context.attach(baggage.set_baggage(ARGUS_RUN_ID, run_id))

    try:
        yield
    finally:
        context.detach(named)


def _the_incident_needs_a_person(work: UnitOfWork,
                                 incident_id: str,
                                 failure: Exception) -> None:
    """Moves an incident whose walk stopped to `escalated`, and says why.

    The run being marked failed is a fact about the queue, and nothing reads the
    queue to find out how an incident is going. Without this the incident keeps
    whatever status the walk had set on the way in - `mitigating`, most often,
    since that is where the longest waits are - and a failed run is terminal, so
    nothing re-claims it. That status is then not a phase the incident is passing
    through. It is where the incident stays, reading as work in progress that
    nothing is going to pick up.

    `escalated` because it is what the walk already means by "a person is needed
    and Argus has no move left", and an exception nobody planned for is the
    plainest case of it. The alternative - a status of its own for a walk that
    crashed - would be a sixth thing every reader has to learn in order to
    discover that it means what `escalated` already means.

    In the transaction that settles the run, and inside a block of its own
    within it: the failure is the record that must survive, and a transition
    that could not be written must not take it down - the block is rolled back
    alone, and the run's failure is still written after it. So a failed run
    whose incident could not be moved is possible, and logged. Committing is
    the settling's, which writes this, the claims and the failure as one. The
    transition and the sentence explaining it are one write, for the reason
    `transition` gives: the column says where the incident is, and the event is
    the only thing that says what put it there.

    The exception's type and message are the whole of the detail. A stack trace
    is what the log is for; what a person reading the incident needs is which
    kind of failure it was, because a refused model, a database that went away
    and a bug in a node ask for three different responses.

    Swallows its own failure, and has to: this runs inside the handler for a
    walk that already failed, and a database that will not take the transition
    would otherwise replace a recorded failure with an unrecorded one. The log
    is the fallback, which is where this sat in its entirety before.

    Not over any ending, and not said about one either. A person who withdrew
    or resolved the incident has it in hand, and a walk that reached an ending
    of its own and failed after it - in the write-up - stopped nowhere: a line
    telling everyone watching that a mitigated incident was escalated would
    contradict both. The row refuses the move, and the move goes first for
    that reason: whether there is anything to say is its answer.
    """
    try:
        with atomic(work):
            narrating = StatusChanged(incident_id=incident_id,
                                      to_status=IncidentStatus.ESCALATED,
                                      detail=f"the walk stopped without finishing: "
                                             f"{said_with_its_type(failure)}")
            escalated = run_queue_on(work).escalate_unless_ended(incident_id, at=narrating.at)

            if escalated:
                publish(narrating, events_into_connection(work))
    except Exception:
        logger.exception("incident could not be marked escalated after its run failed")


def _put_back_what_it_changed(unwind: Unwind,
                              ended_by_a_person: EndedByAPerson,
                              incident_id: str) -> None:
    """Unwinds an incident whose run failed, and survives failing to.

    Unless a person resolved it. The resolution promised to leave every change
    in place, and a write-up that raised after the report is a failed run like
    any other - so this is the one place the promise could be broken. Where the
    ending cannot be read, nothing is put back either: a change left in place
    is one a person can put right, and undoing a resolution's mitigations is
    the error the check exists to prevent.

    Guarded because this runs inside the handler for a failure that has
    already happened. An unwind that raised from there would take the whole
    handler with it: the run would never be marked failed, so the one record
    saying this incident stopped being worked would not exist, and it would
    sit claimed until its lease expired. Two failures in a row must not cost
    more than one.

    Logged rather than swallowed. That putting the changes back also went
    wrong is a second fact about the incident and a worse one - somebody has
    to go and look - but it is not the reason the run failed, and it does not
    belong in the queue in place of it.

    All but a lost run, which is not a failure to put anything back: the run is
    another claim's, and the caller's answer to that is to write nothing more.
    """
    try:
        ending = ended_by_a_person(incident_id)
    except Exception:
        logger.exception("whether a person ended the incident could not be read "
                         "after a failed run, so nothing was put back")
        return

    if ending is IncidentStatus.RESOLVED:
        logger.info("incident resolved by a person, leaving its changes in place")
        return

    try:
        unwind(incident_id)
    except Exception as error:
        if was_lost(error):
            raise

        logger.exception("changes could not be put back after a failed run")


def work_forever(connections: Connections,
                 walk: Walk,
                 unwind: Unwind,
                 ended_by_a_person: EndedByAPerson,
                 holding: Holding,
                 settings: RunSettings,
                 *,
                 sleep: Callable[[float], None] = time.sleep) -> None:
    """Takes runs for as long as the process lives.

    Looks again immediately after taking work and waits only when it found
    none: the interval is the delay a queued incident pays before anything
    starts on it, and paying it between two waiting runs would add it to an
    incident that was already in line.

    Holds one connection for the queue and nothing else. What a walk needs, the
    walk was given when it was built - this loop's own connection is only ever
    the claim, the lease and the settling.

    A claim or a settling the database failed - a deadlock, a restart under
    the worker - is logged and slept off, and the next look is on a new
    connection. A worker that died of one would leave every incident after
    it queued until something restarted it, and in the e2e stack nothing
    does; a run it had claimed is taken back when its lease runs out, as
    from any worker that stopped answering for one. A warning, because nobody has to
    act. Only the database failing to answer for now
    (`StoreUnavailable`, which a deadlock and a lost connection both
    are): anything else is a fault, and ends the process where somebody will
    see it.

    `settings` is how the loop paces itself, read by the process's root.
    `sleep` is how its wait is spent, injected so that a test can end a loop
    that never returns.
    """
    lease = timedelta(seconds=settings.run_lease_seconds)
    idle_wait = settings.run_poll_interval_seconds
    trying_again = TryingAgain.of(settings)
    me = this_worker()

    while True:
        try:
            with connections() as work:
                while True:
                    if not take_one_run(work, me, lease, walk, unwind, ended_by_a_person,
                                        connections, holding=holding,
                                        trying_again=trying_again):
                        sleep(idle_wait)
        except StoreUnavailable:
            logger.warning("taking a run failed", exc_info=True)

        sleep(idle_wait)


def this_worker() -> str:
    """Who a claim is held by, in a form a person reading the table can act on.

    The host and the process, because the question asked of a stuck run is
    always "is that still running, and where" - and a random id answers neither
    half of it.
    """
    return f"{socket.gethostname()}/{getpid()}"
