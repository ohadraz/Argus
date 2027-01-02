"""The process that walks incidents.

It does one thing over and over: take a run, walk it, settle it. Everything that
makes an investigation slow - the model, the retrieval, the wait for a service
to recover - happens here, in a process nobody is holding a connection open to.

A worker takes work rather than being given it, which is what makes a second
one harmless and a restart uneventful: the queue is the only coordination, and
a run whose worker stopped is simply the oldest thing nobody holds a lease on.

The process itself - its pools, its sessions to both tiers, its store, the
walk's collaborators - is built by its root, `apps.worker`, which hands
`Worker` the walk and the unwind it runs, and repeats it.
"""

from __future__ import annotations

import logging
import socket
import threading
from collections.abc import Callable, Generator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import timedelta
from functools import partial
from os import getpid
from typing import Final

from core import DeclaredSettings, Fence, Holding, RunLost, said_with_its_type, utc_now
from core.models import IncidentStatus
from core.telemetry import ARGUS_RUN_ID
from incident_events import JoinedAlertSettled, StatusChanged
from incident_record import (
    NO_TRACE_CONTEXT,
    EndedByAPerson,
    NoLongerOpen,
    Run,
    events_into_connection,
    incident_reads_on,
    inside_the_incidents_trace,
    publish_beside,
    run_queue_on,
)
from mitigation import VERIFICATION_TIMEOUT_SECONDS
from opentelemetry import baggage, context
from opentelemetry.trace import Tracer
from postgres import Connections, StoreUnavailable, UnitOfWork, atomic, fence, unit_of_work
from pydantic import BaseModel, ConfigDict, Field

from orchestrator.giving_back import Claims, give_back
from orchestrator.joined_rules import AskAfter, WhatWasAnswered
from orchestrator.later_tries import A_LATER_TRY_MAY_PASS
from orchestrator.renewing import between_renewals, keep_renewing
from orchestrator.unwinding import (
    say_what_may_still_stand,
    taken_actions_from,
    undone_recorded_through,
)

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

# How many claims of a run may end with nothing settled before the incident is
# not walked again, and before nothing is put back for it either. What ended them
# may be the walk itself, and after that the putting back. So one incident ends
# its worker three times at most, of the five times a deployment starts a process
# again (spec §19), and is given to a person with the worker still up.
#
# Two walks and not more: each is paid for, and uses one of the five. Two and not
# one, because the common reason is no fault of the incident's - a machine that
# failed. A worker told to stop gives its run back, which is not counted
# (`give_back`), unless a change was being made for the run at that moment.
_TAKEN_BACK_TOO_OFTEN_TO_WALK: Final = 2
_TAKEN_BACK_TOO_OFTEN_TO_PUT_BACK: Final = 3

# How much longer each wait before trying again is than the one before.
_EACH_WAIT_OVER_THE_LAST: Final = 5


class TakenBackTooOften(Exception):
    """A run whose claims ended `times` times with nothing settled, so its
    incident is not walked again - nor, where `nothing_put_back`, are its changes
    put back.

    Its words are the reason a person is given for the incident being theirs."""

    def __init__(self, times: int, *, nothing_put_back: bool) -> None:
        super().__init__(
            f"the worker died, or could not record how the run ended, {times} times, "
            f"so the incident was not walked again"
            f"{', and this time nothing was put back' if nothing_put_back else ''}"
        )


class RunSettings(DeclaredSettings):
    """How a worker takes runs: how long a claim holds, how long it waits on an
    empty queue, and how a run a later try may finish is tried again.

    Built by the worker's root and handed whole to `Worker`, which reads all of it
    but the wait on an empty queue: that the root alone reads, for its loop.
    """

    # How long a claim holds a run before another worker may take it back. A
    # worker renews this while it walks, so it bounds how long a *dead*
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
    # the model or the database for now, or met a row a newer Argus wrote, and
    # how long it waits before the second try. Each wait after that is five times
    # the one before. The tries are the run's, whichever of the three each of
    # them met. Nothing else is tried again, since nothing else would be answered
    # differently a minute later. A try that asks the model is paid for, which
    # is why the count is small: a try starts the step it stopped in again, and
    # the Investigator, Code-Fix and the write-up are one step each, so each pays
    # for its whole conversation again. The model client's own two retries of a
    # request are inside every try.
    run_attempts: int = Field(default=3, gt=0)
    run_first_retry_wait_seconds: float = Field(default=60.0, gt=0.0)


class TryingAgain(BaseModel):
    """How a run whose walk could not get an answer from the model or the
    database for now, or met a row a newer Argus wrote, is tried again:
    `attempts` tries in all, the wait before the second one `first_wait`, and
    each wait after that five times the one before.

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

    In its own thread, and on connections of its own: one renewal's is given back
    before the next is taken, and a database connection is not two threads' to
    share. How it renews is `keep_renewing`'s.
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


def take_one_run(claimed_by: str,
                 lease: timedelta,
                 walk: Walk,
                 unwind: Unwind,
                 ended_by_a_person: EndedByAPerson,
                 connections: Connections,
                 tracer: Tracer | None = None,
                 *,
                 holding: Holding,
                 trying_again: TryingAgain,
                 claims: Claims,
                 ask_after: AskAfter) -> bool:
    """Takes one run if there is one, walks it, and says whether it found any.

    Answers `False` for an empty queue rather than blocking on it, so the
    waiting is the caller's to decide - a loop that sleeps, a test that does
    not.

    A walk that raises because the model, the database or Argus's own write server
    could not be reached for now is requeued to be tried again, as `trying_again`
    says. Nothing about the incident is wrong, and the same question a minute later
    gets an answer: the run is resumed from its checkpoint by whichever claim takes
    it next, so the incident stays where the walk had taken it and nothing it
    changed is put back. A requeue the database is still too far away to take is raised, and the
    run is taken back once its lease ends, as undisturbed. Its last try fails as
    any other failure does - and the walk is told it is the last
    (`Holding.on_its_last_try`), so that a write-up the model cannot be reached
    for ends the write-up rather than the run.

    A walk that raises because a row was written by a newer Argus is requeued
    the same way. During an upgrade workers of both releases claim runs, and
    the newer one reads what this one cannot. Its tries are counted too: where
    no such worker comes - the upgrade was undone - the incident has to reach a
    person rather than wait for ever. A put-back that meets such a row, or finds
    Argus's own write server away, is requeued so too, and waits though its incident
    is withdrawn.

    A run whose claims keep ending with nothing settled is not taken up without
    end: the walk may be what ends the worker, or its end may be what cannot be
    written, and each time the step it stopped at is paid for again. Taken back
    twice, its incident is not walked: this claim fails it as a walk that raised
    is failed, below. Taken back a third time, the putting back may be what ends
    the worker, so nothing is put back either, and what may still stand is said
    instead (`say_what_may_still_stand`). A withdrawn incident is never walked,
    so only the second holds for it. Claims are counted whatever each was doing
    when it ended, so a run lost twice in its walk has its putting back tried once.
    A claim that gave its run back, its worker told to stop, is not one of them.

    A walk that failed is over from the moment the failure is on its run, which is
    before anything it changed is put back: walked again after that, the walk would
    go on from a change that is no longer there, and judge the service without it.
    So a run claimed with a failure on it - its worker died, lost the database or the
    write server, or met a row of a newer Argus while putting back or settling - is
    put back and settled from there, as its incident stands by then, and never
    walked. Where the failure cannot be written, nothing is put back: the run is
    taken back once its lease ends, and walked with its changes still in place.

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

    No connection is held while the run is walked. The claim takes one and gives
    it back, and so does each write that ends the run: a walk outlives an outage,
    and a connection held through one is dead by the time the run's end is to be
    written on it.

    And all of it is written for this claim of the run (`core.fencing`):
    the run is what the process is `holding` while it is worked, which fences
    every connection the walk is handed as it is handed out, and the writes that
    end the run are fenced with it too, whatever `connections` they are made on
    (`_writing_for`). A store that
    refuses a write because the run was taken back meanwhile raises `RunLost`,
    wherever the write was made, and it is answered here and nowhere else - with
    nothing written after it. `holding` is the one the walk's connections are
    fenced by: any other fences nothing the walk writes.

    `claims` is what the claim is made through, so that none is made once the
    worker is told to stop.

    Alerts of other rules may have joined the incident while it was going on
    (`incident_record.intake`), and what becomes of each is settled with the run. So
    before a run settles, whichever way, `ask_after` asks their rules whether they still
    fire, once the walk and the putting back are over and with the claim still held. Where
    one still has time to stop, the run is put back in line until that time is over instead
    of settled, and the claim that takes it next asks again: nothing is walked again, and
    neither a try nor a claim taken back is counted for it. A withdrawn incident's are left
    with whoever withdrew it.
    """
    # Committed before anything is done about it, and whether or not there was a
    # run to take: a claim nobody else can see yet is a run a second worker takes
    # as well.
    def claim() -> Run | None:
        with unit_of_work(connections) as claiming:
            return run_queue_on(claiming).claim(claimed_by, lease)

    claimed = claims.make(claim)

    if claimed is None:
        return False

    # Asked once, of the one rule: the walk is told it, so that what it writes
    # on its last try has no later one to wait for, and a failure a later try
    # may get past is requeued on any other.
    last_try = claimed.retries + 1 >= trying_again.attempts

    with connections() as reading:
        kept = incident_reads_on(reading).trace_context(claimed.incident_id)

    with (
        inside_the_incidents_trace(claimed.incident_id,
                                   kept if kept is not None else NO_TRACE_CONTEXT,
                                   RUN_SPAN, tracer=tracer) as span,
        _the_run_in_the_baggage(claimed.id),
        holding.of(_the_claim_of(claimed), incident_id=claimed.incident_id, last_try=last_try)
    ):
        span.set_attribute(ARGUS_RUN_ID, claimed.id)
        logger.info("run claimed", extra={"worker": claimed_by})

        if claimed.taken_back > 0:
            # A worker killed outright wrote nothing, so this is the one line that
            # says it ended.
            logger.warning("earlier claims of this run ended with nothing settled",
                           extra={"taken_back": claimed.taken_back})

        nothing_put_back = claimed.taken_back >= _TAKEN_BACK_TOO_OFTEN_TO_PUT_BACK
        worked = _RunWorked(
            run=claimed, lease=lease, connections=connections,
            unwind=(_saying_what_may_still_stand(connections) if nothing_put_back
                    else unwind),
            ended_by_a_person=ended_by_a_person, ask_after=ask_after
        )
        settle_the_failure = partial(
            _settle_the_failure, worked,
            left_to_a_later_claim=((StoreUnavailable,) if nothing_put_back
                                   else A_LATER_TRY_MAY_PASS),
            # Whether a worker of a newer release may be the next to claim the run, for
            # an alert that only it can read. Not once this is the run's last try, or its
            # claims are spent.
            a_newer_argus_may_come=not (last_try or nothing_put_back)
        )

        # Round the settling as well as the walk: either may be told that the run
        # was taken back.
        try:
            if claimed.failure_reason is not None:
                logger.warning("run had failed already, so it is not walked again",
                               extra={"reason": claimed.failure_reason})
                settle_the_failure(
                    _with_nothing_put_back(claimed) if nothing_put_back
                    else claimed.failure_reason
                )
            else:
                _walk_to_its_end(worked, walk,
                                 trying_again=trying_again,
                                 last_try=last_try,
                                 nothing_put_back=nothing_put_back,
                                 settle_the_failure=settle_the_failure)
        except RunLost:
            # Said once, whichever write was told it, and nothing is written about the
            # run after it.
            logger.warning("run lost, leaving it to whoever holds it now")

    return True


@dataclass(frozen=True, kw_only=True)
class _RunWorked:
    """A claimed run, and what both its walk and the settling of its failure need.

    `unwind` puts back what the run changed, or, where its putting back may be what ends
    the worker, says what may still stand."""

    run: Run
    lease: timedelta
    connections: Connections
    unwind: Unwind
    ended_by_a_person: EndedByAPerson
    ask_after: AskAfter


def _walk_to_its_end(worked: _RunWorked,
                     walk: Walk,
                     *,
                     trying_again: TryingAgain,
                     last_try: bool,
                     nothing_put_back: bool,
                     settle_the_failure: Callable[[str], None]) -> None:
    """Walks a claimed run and settles how it ended: finished, failed, or requeued
    to be tried again. Which of them is `take_one_run`'s to describe, and why.

    A walk that raised is settled here and not raised on. What is raised is
    `RunLost`, where the run was taken back and nothing more may be written about
    it, and a failure to write how the run ended, which leaves it to the claim that
    takes it back."""
    claimed, connections = worked.run, worked.connections
    # Whether what fails is the putting back, whose wait a withdrawal does
    # not end: it is the withdrawal's own work that has to wait.
    putting_back = False

    try:
        with _the_claim_kept_alive(claimed, worked.lease, connections):
            to_be_walked = (
                worked.ended_by_a_person(claimed.incident_id) is not IncidentStatus.WITHDRAWN
            )

            if nothing_put_back or (
                    to_be_walked and claimed.taken_back >= _TAKEN_BACK_TOO_OFTEN_TO_WALK):
                raise TakenBackTooOften(claimed.taken_back,
                                        nothing_put_back=nothing_put_back)

            if to_be_walked:
                walk(claimed.incident_id)

            if worked.ended_by_a_person(claimed.incident_id) is IncidentStatus.WITHDRAWN:
                logger.info("incident withdrawn, unwinding", extra={"walked": to_be_walked})
                putting_back = True
                worked.unwind(claimed.incident_id)

            answered = worked.ask_after(claimed.incident_id, last_try=last_try)
    except Exception as failure:
        if isinstance(failure, A_LATER_TRY_MAY_PASS) and not last_try:
            _requeue_to_try_again(claimed, failure, trying_again, connections,
                                  though_withdrawn=putting_back)
            return

        logger.exception("run failed")
        reason = said_with_its_type(failure)
        _record_the_failure(claimed, reason, connections)
        settle_the_failure(reason)
    else:
        if _put_back_until_a_rule_has_had_its_time(claimed, answered, connections):
            return

        _settle_as_finished(claimed, answered, connections,
                            a_newer_argus_may_come=not last_try)
        logger.info("run finished")


def _the_claim_of(run: Run) -> Fence:
    """The claim `run` was taken with, as what is written for it says it."""
    return Fence(run_id=run.id, epoch=run.epoch)


@contextmanager
def _writing_for(held: Run, connections: Connections) -> Generator[UnitOfWork]:
    """A connection taken for one write about the run, fenced for the claim that
    holds it, committed as the block ends and given back unfenced.

    Where the block raises, nothing of it is kept, and what it raised is what is
    raised. Fenced here though a worker's pool fences what it hands out, since
    `connections` may be any. The queue's own table is behind no fence, so what
    is written to it asks for the claim itself.
    """
    with connections() as work:
        fence(work, _the_claim_of(held))

        try:
            yield work
            work.commit()
        finally:
            _unfenced(work)


def _unfenced(work: UnitOfWork) -> None:
    """Takes the fence off a connection whose write is committed, or has failed.

    Rolled back first. Taking a fence off commits, which would keep the half of a
    write that failed part-way, and a failed transaction refuses every statement
    until it is over. A failure to take it off is logged and never raised: the
    write is already committed, or its own failure is the one to tell.
    """
    try:
        work.rollback()
        fence(work, None)
    except Exception:
        logger.warning("run's fence could not be released", exc_info=True)


def _saying_what_may_still_stand(connections: Connections) -> Unwind:
    """In place of the unwind, for a run whose putting back may be what ends the
    worker: each change that may still stand, said and kept as such."""
    return lambda incident_id: say_what_may_still_stand(
        incident_id, taken_actions_from(connections), undone_recorded_through(connections)
    )


def _requeue_to_try_again(held: Run,
                          failure: Exception,
                          trying_again: TryingAgain,
                          connections: Connections,
                          *,
                          though_withdrawn: bool) -> None:
    """Requeues a run to be tried again, committed. Its wait is kept though the
    incident is withdrawn where `though_withdrawn`. Raises `RunLost` where the run
    was taken back, with nothing requeued."""
    with _writing_for(held, connections) as work:
        requeued = run_queue_on(work).try_again_later(
            held, trying_again.wait_after(held.retries), though_withdrawn=though_withdrawn
        )
        _still_this_claims(written=requeued)

    logger.warning("run requeued to try again", extra={"retries": held.retries + 1},
                   exc_info=failure)


def _put_back_until_a_rule_has_had_its_time(held: Run,
                                            answered: WhatWasAnswered,
                                            connections: Connections) -> bool:
    """Whether a rule that joined the incident still has time to stop firing, and the run
    was put back in line until it is over, committed. Raises `RunLost` where the run was
    taken back, with nothing put back in line."""
    if answered.wait is None:
        return False

    with _writing_for(held, connections) as work:
        _still_this_claims(
            written=run_queue_on(work).wait_before_settling(held, answered.wait)
        )

    logger.info("run put back until a rule that joined its incident has had its time",
                extra={"wait_s": answered.wait.total_seconds()})

    return True


def _asked_after(ask_after: AskAfter,
                 incident_id: str,
                 left_to_a_later_claim: tuple[type[Exception], ...],
                 *,
                 last_try: bool) -> WhatWasAnswered:
    """What the rules that joined the incident of a failed run say.

    A failure `left_to_a_later_claim` is raised, for that claim to ask again. Any other is
    logged and is why none was asked: the run's own failure is what has to be recorded, and
    an alert whose rule was not asked is taken up all the same."""
    try:
        return ask_after(incident_id, last_try=last_try)
    except left_to_a_later_claim:
        raise
    except Exception as failure:
        logger.exception("rules that joined the incident could not be asked after a failed run")

        return WhatWasAnswered(unasked_because=said_with_its_type(failure))


def _with_nothing_put_back(failed: Run) -> str:
    """Why a run failed, for one whose failure was on it already and whose changes
    this claim leaves as they stand: the reason as it was kept, and that.

    This time, since an earlier claim may have put some of them back before it
    ended."""
    return (f"{failed.failure_reason} - and this time nothing was put back: the worker "
            f"died, or could not record how the run ended, {failed.taken_back} times")


def _record_the_failure(held: Run, reason: str, connections: Connections) -> None:
    """Keeps on the run why its walk failed, committed. Raises where it could not
    be written, with nothing put back - `RunLost` where the run was taken back."""
    with _writing_for(held, connections) as work:
        _still_this_claims(written=run_queue_on(work).record_the_failure(held, reason))


def _settle_the_failure(worked: _RunWorked,
                        reason: str,
                        *,
                        left_to_a_later_claim: tuple[type[Exception], ...],
                        a_newer_argus_may_come: bool) -> None:
    """Puts back what a failed walk changed and settles its run as failed for
    `reason`, which the run already holds - or, where the run was taken back,
    raises `RunLost` from whichever of the two was told so, which `take_one_run`
    answers.

    Puts nothing back where the walk had already ended the incident itself -
    see `take_one_run` - nor where how the incident stands cannot be read.
    Whether it is escalated is not this read's to say: the statement that
    escalates refuses an incident that has ended, so a read that failed leaves
    nothing standing mid-walk.

    A failure `left_to_a_later_claim` while putting back is raised, and nothing is
    settled: the reason is on the run, so the claim that takes it back finishes
    this. What was put back by then is passed over there where its row says so, and
    asked after again where it does not. That is what a later try may get past
    (`A_LATER_TRY_MAY_PASS`) - a database or Argus's own write server out of reach, a
    row a newer release wrote - until so many claims have ended that this one puts
    nothing back: then the database alone, since a worker of that release has had its
    turns, and the write server is asked nothing.

    The rules that joined the incident are asked before it settles, and where one still
    has time to stop the run is put back in line instead: the reason is on it, so the
    claim that takes it next comes here again.

    The claim is kept alive while putting back, which may be as long as the change
    was, and while asking, and not while settling: a renewal just after it would find a
    run nobody holds, and say it was lost.
    """
    held, connections = worked.run, worked.connections

    with _the_claim_kept_alive(held, worked.lease, connections):
        if _to_be_put_back(connections, held.incident_id, left_to_a_later_claim):
            _put_back_what_it_changed(worked.unwind, worked.ended_by_a_person,
                                      held.incident_id, left_to_a_later_claim)

        answered = _asked_after(worked.ask_after, held.incident_id, left_to_a_later_claim,
                                last_try=not a_newer_argus_may_come)

    if not _put_back_until_a_rule_has_had_its_time(held, answered, connections):
        _settle_as_failed(held, reason, answered, connections,
                          a_newer_argus_may_come=a_newer_argus_may_come)


def _to_be_put_back(connections: Connections,
                    incident_id: str,
                    left_to_a_later_claim: tuple[type[Exception], ...]) -> bool:
    """Whether a failed run's changes are still to be put back as far as its
    walk is concerned: not where the walk reached an ending of its own, whose
    fix putting back would undo.

    A person's endings are `_put_back_what_it_changed`'s to answer, and an
    incident with no row is one there is nothing to keep. A failure
    `left_to_a_later_claim` is raised, for that claim to ask again. Where it cannot
    be read for any other reason, nothing is put back: undoing the fix of an
    incident the walk had mitigated is the error this exists to prevent, and a
    change left in place is one a person can put right.
    """
    try:
        with connections() as reading:
            incident = incident_reads_on(reading).standing(incident_id)
    except left_to_a_later_claim:
        raise
    except Exception:
        logger.exception("how the incident stood could not be read after a failed run, "
                         "so nothing was put back")
        return False

    if (incident is not None and incident.status.is_terminal()
            and not incident.status.is_a_persons_ending()):
        logger.info("incident ended by its walk, leaving it as the walk left it")
        return False

    return True


def _settle_as_failed(held: Run,
                      reason: str,
                      answered: WhatWasAnswered,
                      connections: Connections,
                      *,
                      a_newer_argus_may_come: bool) -> None:
    """Settles a run whose walk failed. Raises `RunLost` where the run was taken
    back, with none of it written.

    One transaction, committed once: the claims it left open, the incident
    handed to a person, the alerts that joined it, and the run's failure. A failed
    run is never taken again, so a claim it left open would read as an action in
    flight for good, and an alert it left would be one nobody follows up; and they
    are one moment, so a reader never finds the run failed with its incident still
    mid-walk. The failure is written last, so every write before it is made while
    the run still reads as this claim's - and intake is held off first, since an
    alert arriving meanwhile waits for what is decided here.

    Where the run was taken back, none of it is written: the incident is
    another walk's now, and failing it, escalating it or settling its claims
    from here would end that walk part-way through. The fence is what
    says so, refusing the first write; the run's failure is written only for the
    claim that holds it, as a second guard, and one not written takes the rest of
    the transaction with it.
    """
    with _writing_for(held, connections) as work, atomic(work):
        run_queue_on(work).hold_intake_off(held.incident_id)
        run_queue_on(work).settle_claims(held.incident_id)
        _the_incident_needs_a_person(work, held.incident_id, reason)
        # After the escalation, which refuses an incident a person ended:
        # a withdrawal landing before it is then seen by this write, which
        # asks the incident's status itself.
        _no_longer_open_once_settled(work, held.incident_id)
        settled = _joined_alerts_settled(work, held.incident_id, answered,
                                         a_newer_argus_may_come=a_newer_argus_may_come)
        _still_this_claims(written=run_queue_on(work).fail(held, reason))

    _log_what_became_of(settled)


def _settle_as_finished(held: Run,
                        answered: WhatWasAnswered,
                        connections: Connections,
                        *,
                        a_newer_argus_may_come: bool) -> None:
    """Settles a run walked to its end, in one commit. Raises `RunLost` where the
    run was taken back, with none of it written.

    A run that finished has normally answered every claim it made. The one it
    has not is the run taken back from a dead worker and found withdrawn -
    unwound, never walked, and finished with the dead worker's claim still open.
    """
    with _writing_for(held, connections) as work, atomic(work):
        run_queue_on(work).hold_intake_off(held.incident_id)
        run_queue_on(work).settle_claims(held.incident_id)
        _no_longer_open_once_settled(work, held.incident_id)
        settled = _joined_alerts_settled(work, held.incident_id, answered,
                                         a_newer_argus_may_come=a_newer_argus_may_come)
        _still_this_claims(written=run_queue_on(work).finish(held))

    _log_what_became_of(settled)


def _joined_alerts_settled(work: UnitOfWork,
                           incident_id: str,
                           answered: WhatWasAnswered,
                           *,
                           a_newer_argus_may_come: bool) -> list[JoinedAlertSettled]:
    """The alerts that joined the incident, settled by what their rules answered, and what
    was said of each. Committing is the settling's.

    Before the run is settled, since the database takes a worker's write only while its
    run is still held. Raises `NewerShape` where a worker of a newer release may read one
    that arrived after the asking: nothing is settled then, and the run is taken back."""
    return run_queue_on(work).settle_joined_alerts(
        incident_id, answered.answers, unasked_because=answered.unasked_because,
        a_newer_argus_may_come=a_newer_argus_may_come
    )


def _log_what_became_of(settled: Sequence[JoinedAlertSettled]) -> None:
    """Said once the settling has committed, so no line speaks of an incident that was
    rolled back."""
    for each in settled:
        logger.info("alert that had joined the incident settled", extra={
            "rule": each.rule, "became": each.became, "taken_up_by": each.taken_up_by
        })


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


def _still_this_claims(*, written: bool) -> None:
    """Raises `RunLost` where a write for this claim found the run another claim's.

    The queue's writes answer that rather than raise it, since the run's own table is
    behind no fence. Raised here, a run lost at any write is told one way: inside the
    write's own block, so what was written before it in that block goes too."""
    if not written:
        raise RunLost("a newer claim holds this run")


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
                                 reason: str) -> None:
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
    crashed - would be one more thing every reader has to learn in order to
    discover that it means what `escalated` already means.

    In the transaction that settles the run, and inside a block of its own
    within it: the failure is the record that must survive, and a transition
    that could not be written must not take it down - the block is rolled back
    alone, and the run's failure is still written after it. So a failed run
    whose incident could not be moved is possible, and logged. Committing is
    the settling's, which writes this, the claims and the failure as one. The
    transition and the sentence explaining it are one write, for the reason
    `transition` gives: the column says where the incident is, and the event is
    the only thing that says what put it there. A sentence that cannot be
    written costs the account that line, and the transition nothing.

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
                                      detail=f"the walk stopped without finishing: {reason}",
                                      reported=None)
            escalated = run_queue_on(work).escalate_unless_ended(incident_id, at=narrating.at)

            if escalated:
                publish_beside(work, narrating, events_into_connection(work))
    except Exception:
        logger.exception("incident could not be marked escalated after its run failed")


def _put_back_what_it_changed(unwind: Unwind,
                              ended_by_a_person: EndedByAPerson,
                              incident_id: str,
                              left_to_a_later_claim: tuple[type[Exception], ...]) -> None:
    """Unwinds an incident whose run failed, and survives failing to.

    Unless a person resolved it. The resolution promised to leave every change
    in place, and a write-up that raised after the report is a failed run like
    any other - so this is the one place the promise could be broken. Where the
    ending cannot be read, nothing is put back either: a change left in place
    is one a person can put right, and undoing a resolution's mitigations is
    the error the check exists to prevent.

    Except a failure `left_to_a_later_claim`, for either: it is raised, since the
    claim that takes the run back can ask again, and put back what this one could not.

    Guarded against every other failure, because one is unlikely to go away. An
    unwind that raised it each time would leave the run claimed and unsettled
    until its claims were spent, and the incident with nobody on it meanwhile.
    Two failures in a row must not cost more than one.

    Logged rather than swallowed. That putting the changes back also went
    wrong is a second fact about the incident and a worse one - somebody has
    to go and look - but it is not the reason the run failed, and it does not
    belong in the queue in place of it.

    A lost run is not a failure to put anything back, and goes through: the run
    is another claim's, and nothing more is written.
    """
    try:
        ending = ended_by_a_person(incident_id)
    except left_to_a_later_claim:
        raise
    except Exception:
        logger.exception("whether a person ended the incident could not be read "
                         "after a failed run, so nothing was put back")
        return

    if ending is IncidentStatus.RESOLVED:
        logger.info("incident resolved by a person, leaving its changes in place")
        return

    try:
        unwind(incident_id)
    except left_to_a_later_claim:
        raise
    except Exception:
        logger.exception("changes could not be put back after a failed run")


@dataclass(frozen=True, kw_only=True)
class Worker:
    """What takes runs, over what its process holds and the walk its root built.

    Built once and asked for one run at a time (`take_a_run`), for its process
    to repeat until it tells the worker to `stop`. What a walk needs, the walk was
    given when it was built.
    """

    connections: Connections
    walk: Walk
    unwind: Unwind
    ended_by_a_person: EndedByAPerson
    ask_after: AskAfter
    holding: Holding
    settings: RunSettings
    claims: Claims = field(default_factory=Claims)

    def take_a_run(self) -> bool:
        """Takes one run if there is one, works it, and says whether it found
        any - which is whether to look again at once, since a wait between two
        waiting runs would be added to an incident that was already in line.

        Each connection is taken for the claim, or for one write that ends the
        run, and given back, never handed in. The database's failure is said in
        the store's words only as it leaves the block that holds the connection
        (`postgres.store`), and so is a run taken back: one held round this whole
        pass would give the driver's error for both, which nobody sleeps off, and
        a lost run would be tried again.

        A claim or a settling the database failed is raised. A run it had claimed
        is taken back when its lease runs out, as from any worker that stopped
        answering for one.
        """
        return take_one_run(this_worker(),
                            timedelta(seconds=self.settings.run_lease_seconds),
                            self.walk, self.unwind, self.ended_by_a_person,
                            self.connections, holding=self.holding,
                            trying_again=TryingAgain.of(self.settings), claims=self.claims,
                            ask_after=self.ask_after)

    def stop(self) -> None:
        """Takes no more runs, and gives back the one being walked (`give_back`), so
        that the next worker takes it at once.

        The walk itself goes on until the process ends, which is to be at once:
        nothing it does from here is kept."""
        give_back(self.claims, self.connections)


def this_worker() -> str:
    """Who a claim is held by, in a form a person reading the table can act on.

    The host and the process, because the question asked of a stuck run is
    always "is that still running, and where" - and a random id answers neither
    half of it.
    """
    return f"{socket.gethostname()}/{getpid()}"
