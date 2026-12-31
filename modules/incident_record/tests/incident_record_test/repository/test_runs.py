from __future__ import annotations

import threading
from collections.abc import Callable
from contextlib import ExitStack, nullcontext
from datetime import timedelta
from functools import partial
from typing import Any

import psycopg
import pytest
from argus_testkit import (
    Assertion,
    Kept,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    calling,
    eventually,
    the_answer_was,
)
from core import Fence, RunLost, utc_now
from core.models import Alert, IncidentStatus, Urgency
from core.stored import NewerShape
from incident_events import NobodyHasStarted
from incident_record import ChangeInFlight, Run
from incident_record.repository import events, incidents, runs
from postgres import connect_from_env, fence, translating

from incident_record_test.framework import (
    autocommitting,
    no_column_is_empty,
    written_and_rolled_back,
)

# Long enough that nothing in this test expires on its own: what is being
# measured here is who gets the run, not what happens when a holder goes quiet.
A_GENEROUS_LEASE = timedelta(minutes=5)

# Short enough to have expired by the time it is tested against, without the
# test waiting for it: a lease already in the past is the state a worker that
# stopped mid-walk leaves behind, and it is arranged rather than waited for.
A_LEASE_ALREADY_OVER = timedelta(seconds=-1)

# How long a write waits for a lock before it is refused rather than left
# hanging: what tells a lock the write shares from one that shuts it out.
A_MOMENT_TO_WAIT_FOR_A_LOCK = "500ms"

# A wait before trying again that nothing in this test outlasts, and one already
# over by the time the run is looked for - arranged rather than waited for, as
# the leases are.
A_WAIT_NOTHING_OUTLASTS = timedelta(hours=1)
A_WAIT_ALREADY_OVER = timedelta(seconds=-1)

# Far longer than a moment to wait for a lock: a statement still waiting by then
# was not stopped by its lock timeout, and is cancelled rather than left to hang
# the suite - which fails as the wrong error instead of never ending.
LONG_PAST_A_MOMENT = "10s"

# How many of the oldest runs waiting a claim considers. Mirrors the private
# bound in `runs.claim`, which is not imported: a test reading it would agree
# with whatever it said.
THE_RUNS_A_CLAIM_CONSIDERS = 16

# More settled runs than a claim considers, and all older than the runs
# waiting: a claim that considered runs it cannot take would consider these
# alone, lock them, and claim nothing.
MANY_SETTLED_RUNS = THE_RUNS_A_CLAIM_CONSIDERS * 2

DONT_CARE_REASON = "the walk ran out of tool calls"

# How long a hold started on its own thread is given to reach the lock a claim
# keeps, and how often it is looked for there - looked for rather than slept
# on, so the test waits only as long as the hold takes.
LONG_ENOUGH_TO_START_WAITING = timedelta(seconds=5)
OFTEN_ENOUGH_TO_SEE_IT_WAITING = timedelta(milliseconds=10)

# How long that hold waits behind the claim before it is refused: past the time
# it is given to start waiting, so it is still waiting when the claim commits.
A_WHILE_TO_WAIT_BEHIND_A_CLAIM = LONG_ENOUGH_TO_START_WAITING * 2

# Past the hold's own lock timeout, so a hold that never ends fails the test
# rather than hanging it.
LONG_ENOUGH_FOR_THE_HOLD_TO_END = A_WHILE_TO_WAIT_BEHIND_A_CLAIM * 2


@pytest.mark.integration
def test_a_queued_run_is_claimed_by_one_worker_and_not_by_a_second() -> None:
    # Two workers at once is not the demo's shape, but a restart overlapping
    # its predecessor is - and an incident walked twice spends two mitigations
    # on one fault. The claim is what makes the second worker harmless, so it
    # is asserted from two connections rather than reasoned about from one.
    some_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    one_worker = "worker-that-got-there-first"
    another_worker = "worker-that-came-second"

    with (
        connect_from_env() as conn,
        connect_from_env() as another_conn
    ):
        an_enqueued_run_for = partial(_an_enqueued_run_for, conn)

        Scenario() \
            .given(
                incident_id := an_enqueued_run_for(some_alert)
            ) \
            .when(
                lambda: (
                    runs.claim(conn, one_worker, A_GENEROUS_LEASE),
                    runs.claim(another_conn, another_worker, A_GENEROUS_LEASE)
                )
            ) \
            .then(all_of(
                _exactly_one_worker_claimed_it(),
                _the_claimed_run_is_for(incident_id)
            ))


@pytest.mark.integration
def test_a_critical_incident_behind_a_warning_is_claimed_first() -> None:
    # A walk can take most of an hour, and one worker walks one incident at a time: in the
    # order they arrived, an outage waits for the warning's fix.
    a_warning = Alert(service="kuki-service", alert_name="DiskFilling", urgency=Urgency.LAST)
    one_that_names_none = Alert(service="kuki-service", alert_name="SomethingIsOff")
    a_critical_one = Alert(service="kuki-service", alert_name="HighErrorRate",
                           urgency=Urgency.FIRST)
    dont_care_worker = "some-worker"

    with connect_from_env() as conn:
        Scenario() \
            .given(
                the_warning := _an_incident_in_line_since(conn, a_warning, minutes_ago=3),
                the_unsaid := _an_incident_in_line_since(conn, one_that_names_none,
                                                         minutes_ago=2),
                the_outage := _an_incident_in_line_since(conn, a_critical_one, minutes_ago=1)
            ) \
            .when(
                lambda: [_the_incident_claimed(conn, dont_care_worker) for _ in range(3)]
            ) \
            .then(
                the_answer_was([the_outage, the_unsaid, the_warning])
            )


@pytest.mark.integration
def test_of_two_incidents_as_urgent_the_older_is_claimed_first() -> None:
    dont_care_worker = "some-worker"
    some_alert = Alert(service="kuki-service", alert_name="HighErrorRate",
                       urgency=Urgency.FIRST)

    with connect_from_env() as conn:
        Scenario() \
            .given(
                the_newer := _an_incident_in_line_since(conn, some_alert, minutes_ago=1),
                the_older := _an_incident_in_line_since(conn, some_alert, minutes_ago=2)
            ) \
            .when(
                lambda: [_the_incident_claimed(conn, dont_care_worker) for _ in range(2)]
            ) \
            .then(
                the_answer_was([the_older, the_newer])
            )


@pytest.mark.integration
def test_an_incident_no_worker_has_taken_for_long_enough_is_found_waiting() -> None:
    some_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    long_enough = timedelta(minutes=2)

    with connect_from_env() as conn:
        Scenario() \
            .given(
                the_one_waiting := _an_incident_in_line_since(conn, some_alert, minutes_ago=3),
                _an_incident_in_line_since(conn, some_alert, minutes_ago=1)
            ) \
            .when(
                lambda: [each.incident_id for each in runs.nobody_has_started(
                    conn, long_enough, and_nobody_was_told_by=NobodyHasStarted.KIND
                )]
            ) \
            .then(
                the_answer_was([the_one_waiting])
            )


@pytest.mark.integration
@pytest.mark.parametrize("since", ["taken", "requeued", "told", "ended"])
def test_an_incident_is_not_found_waiting_where_it_was(since: str) -> None:
    # Taken up once, it was started on, though it waits again. Ended by a person before
    # anybody started, there is nothing to start. And it is told once.
    some_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        incident_id = _an_incident_in_line_since(conn, some_alert, minutes_ago=3)
        what_happened = {
            "taken": lambda: runs.claim(conn, "some-worker", A_GENEROUS_LEASE),
            "requeued": lambda: _taken_and_requeued(conn),
            "told": lambda: events.record(
                conn, NobodyHasStarted(incident_id=incident_id, since=utc_now())
            ),
            "ended": lambda: incidents.transition(conn, incident_id, IncidentStatus.WITHDRAWN,
                                                  at=utc_now())
        }

        Scenario() \
            .given(
                calling(what_happened[since])
            ) \
            .when(
                lambda: runs.nobody_has_started(
                    conn, timedelta(minutes=2), and_nobody_was_told_by=NobodyHasStarted.KIND
                )
            ) \
            .then(
                the_answer_was([])
            )


@pytest.mark.integration
def test_a_run_whose_lease_ran_out_is_taken_up_again() -> None:
    # The worker that took this run is gone - killed, restarted, redeployed -
    # and nothing said so. The lease is what says so, and without it a single
    # crash parks an incident mid-investigation forever.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    the_worker_that_stopped = "worker-that-was-killed-mid-walk"
    the_worker_that_came_after = "worker-that-started-next"

    with connect_from_env() as conn:
        an_enqueued_run_for = partial(_an_enqueued_run_for, conn)

        Scenario() \
            .given(
                incident_id := an_enqueued_run_for(dont_care_alert),
                calling(lambda: runs.claim(conn, the_worker_that_stopped, A_LEASE_ALREADY_OVER))
            ) \
            .when(
                lambda: runs.claim(conn, the_worker_that_came_after, A_GENEROUS_LEASE)
            ) \
            .then(all_of(
                _a_run_was_claimed(),
                _the_run_is_for(incident_id),
                _the_run_is_held_by(the_worker_that_came_after)
            ))


@pytest.mark.integration
def test_a_run_still_being_walked_is_not_taken_from_its_worker() -> None:
    # The other half of the same rule, and the half that costs something when
    # it is wrong: an investigation legitimately takes minutes, and a run
    # taken back while its worker is still walking it is the duplicate walk the
    # claim exists to prevent.
    dont_care_alert = Alert(service="buki-service", alert_name="HighErrorRate")
    the_worker_still_walking_it = "worker-that-is-still-working"
    dont_care_worker = "worker-looking-for-something-to-do"

    with connect_from_env() as conn:
        an_enqueued_run_for = partial(_an_enqueued_run_for, conn)

        Scenario() \
            .given(
                an_enqueued_run_for(dont_care_alert),
                calling(lambda: runs.claim(conn, the_worker_still_walking_it, A_GENEROUS_LEASE))
            ) \
            .when(
                lambda: runs.claim(conn, dont_care_worker, A_GENEROUS_LEASE)
            ) \
            .then(
                _nothing_was_claimed()
            )


@pytest.mark.integration
def test_only_runs_waiting_or_being_walked_are_unsettled() -> None:
    # Asked by whoever is about to change what a walk acts on: whether any walk
    # is still live. A run waiting to be taken is as live as one being walked -
    # a worker takes it the moment one is free - and a run that finished or
    # failed acts on nothing again.
    dont_care_alert = Alert(service="io-shop", alert_name="HighErrorRate")
    dont_care_reason = "the walk ran out of tool calls"

    with connect_from_env() as conn:
        Scenario() \
            .given(
                a_finished_run := _a_claimed_run_for(conn, dont_care_alert),
                a_failed_run := _a_claimed_run_for(conn, dont_care_alert),
                a_run_being_walked := _a_claimed_run_for(conn, dont_care_alert),
                a_waiting_incident_id := _an_enqueued_run_for(conn, dont_care_alert),
                calling(lambda: runs.finish(conn, a_finished_run)),
                calling(lambda: runs.fail(conn, a_failed_run, dont_care_reason))
            ) \
            .when(
                lambda: runs.get_unsettled_runs(conn)
            ) \
            .then(
                _the_runs_are_for({a_run_being_walked.incident_id, a_waiting_incident_id})
            )


@pytest.mark.integration
def test_a_run_taken_back_is_held_under_a_later_epoch_than_the_claim_it_replaced() -> None:
    # A lease says when a holder may be presumed gone, and cannot stop one that
    # was only paused from carrying on once it wakes. The epoch is what tells
    # that holder the run is no longer its own.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        Scenario() \
            .given(
                _an_enqueued_run_for(conn, dont_care_alert),
                the_paused_claim := _a_claim_by(conn, "worker-that-was-paused",
                                                A_LEASE_ALREADY_OVER)
            ) \
            .when(
                lambda: runs.claim(conn, "worker-that-came-after", A_GENEROUS_LEASE)
            ) \
            .then(
                _a_later_epoch_than(the_paused_claim)
            )


@pytest.mark.integration
def test_a_renewal_by_the_claim_holding_the_run_keeps_it_and_says_so() -> None:
    # Claimed with a lease already over, so only the renewal stands between the
    # run and the next worker looking for something to do.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        Scenario() \
            .given(
                _an_enqueued_run_for(conn, dont_care_alert),
                held := _a_claim_by(conn, "worker-still-walking-it", A_LEASE_ALREADY_OVER)
            ) \
            .when(
                lambda: (runs.renew(conn, held, A_GENEROUS_LEASE),
                         runs.claim(conn, "worker-looking-for-something-to-do",
                                    A_GENEROUS_LEASE))
            ) \
            .then(all_of(
                _the_renewal_said_the_run_is_still_held(),
                _nobody_else_took_it()
            ))


@pytest.mark.integration
def test_a_renewal_by_a_claim_since_taken_back_extends_nothing_and_says_so() -> None:
    # The holder that was paused wakes and renews. Extending the lease there
    # would keep the new holder's run from being taken back when that holder
    # stops - and the old one has nothing left to keep alive.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        Scenario() \
            .given(
                _an_enqueued_run_for(conn, dont_care_alert),
                the_lost_claim := _a_claim_by(conn, "worker-that-was-paused",
                                              A_LEASE_ALREADY_OVER),
                the_new_claim := _a_claim_by(conn, "worker-that-came-after",
                                             A_GENEROUS_LEASE)
            ) \
            .when(
                lambda: runs.renew(conn, the_lost_claim, A_GENEROUS_LEASE)
            ) \
            .then(all_of(
                _it_says_the_run_is_no_longer_held(),
                _the_lease_is_as_its_holder_left_it(conn, the_new_claim)
            ))


@pytest.mark.integration
def test_a_renewal_of_a_settled_run_extends_nothing_and_says_so() -> None:
    # A settled run is nobody's; a lease put back on it would read as a walk
    # still in progress.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        Scenario() \
            .given(
                settled := _a_claimed_run_for(conn, dont_care_alert),
                calling(lambda: runs.finish(conn, settled))
            ) \
            .when(
                lambda: runs.renew(conn, settled, A_GENEROUS_LEASE)
            ) \
            .then(all_of(
                _it_says_the_run_is_no_longer_held(),
                _the_run_has_no_lease(conn, settled.id)
            ))


@pytest.mark.integration
@pytest.mark.parametrize("settling", ["finish", "fail"])
def test_a_run_settled_by_the_claim_holding_it_is_settled_and_says_so(settling: str) -> None:
    # Claimed with a lease already over and taken up by nobody since: still
    # this claim's to settle, because the epoch says who holds a run and the
    # lease only when somebody else may take it. Refused here, the run would be
    # logged as lost, taken back once its lease was noticed, and walked again.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    some_reason = "the walk ran out of tool calls"

    with connect_from_env() as conn:
        Scenario() \
            .given(
                _an_enqueued_run_for(conn, dont_care_alert),
                held := _a_claim_by(conn, "worker-whose-lease-ran-out", A_LEASE_ALREADY_OVER)
            ) \
            .when(
                lambda: (runs.finish(conn, held) if settling == "finish"
                         else runs.fail(conn, held, some_reason))
            ) \
            .then(all_of(
                _it_says_the_run_was_settled(),
                _the_run_is_settled_as(conn, held.id,
                                       runs.RunState.DONE if settling == "finish"
                                       else runs.RunState.FAILED,
                                       None if settling == "finish" else some_reason)
            ))


@pytest.mark.integration
@pytest.mark.parametrize("settling", ["finish", "fail"])
def test_a_run_taken_back_is_not_settled_by_the_claim_it_replaced(settling: str) -> None:
    # The paused holder wakes and settles. Settling there would end a run
    # another worker is walking, and nothing would ever walk it again.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    dont_care_reason = "the walk ran out of tool calls"

    with connect_from_env() as conn:
        Scenario() \
            .given(
                _an_enqueued_run_for(conn, dont_care_alert),
                the_lost_claim := _a_claim_by(conn, "worker-that-was-paused",
                                              A_LEASE_ALREADY_OVER),
                the_new_claim := _a_claim_by(conn, "worker-that-came-after",
                                             A_GENEROUS_LEASE)
            ) \
            .when(
                lambda: (runs.finish(conn, the_lost_claim) if settling == "finish"
                         else runs.fail(conn, the_lost_claim, dont_care_reason))
            ) \
            .then(all_of(
                _it_says_the_run_was_not_settled(),
                _the_run_is_as_its_holder_left_it(conn, the_new_claim)
            ))


@pytest.mark.integration
def test_a_failure_recorded_by_the_claim_holding_the_run_is_on_it_while_it_is_still_held() -> None:
    # What the walk changed is still to be put back, and the write tier puts nothing
    # back for a run that is not running.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    some_reason = "the walk ran out of tool calls"

    with connect_from_env() as conn:
        Scenario() \
            .given(
                held := _a_claimed_run_for(conn, dont_care_alert)
            ) \
            .when(
                lambda: runs.record_the_failure(conn, held, some_reason)
            ) \
            .then(all_of(
                _it_says_the_failure_was_recorded(expected=True),
                _the_run_is_as_its_holder_left_it(
                    conn, held.model_copy(update={"failure_reason": some_reason}))
            ))


@pytest.mark.integration
def test_a_failure_is_not_recorded_by_a_claim_the_run_was_taken_back_from() -> None:
    # A reason on the run ends its walk, and that walk is another worker's now.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    dont_care_reason = "the walk ran out of tool calls"

    with connect_from_env() as conn:
        Scenario() \
            .given(
                _an_enqueued_run_for(conn, dont_care_alert),
                the_lost_claim := _a_claim_by(conn, "worker-that-was-paused",
                                              A_LEASE_ALREADY_OVER),
                the_new_claim := _a_claim_by(conn, "worker-that-came-after",
                                             A_GENEROUS_LEASE)
            ) \
            .when(
                lambda: runs.record_the_failure(conn, the_lost_claim, dont_care_reason)
            ) \
            .then(all_of(
                _it_says_the_failure_was_recorded(expected=False),
                _the_run_is_as_its_holder_left_it(conn, the_new_claim)
            ))


@pytest.mark.integration
def test_recording_a_failure_leaves_committing_it_to_the_caller() -> None:
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    dont_care_reason = "the walk ran out of tool calls"

    with connect_from_env() as conn:
        Scenario() \
            .given(
                held := _a_claimed_run_for(conn, dont_care_alert),
                calling(lambda: runs.record_the_failure(conn, held, dont_care_reason)),
                calling(conn.rollback)
            ) \
            .when(
                lambda: runs.get(conn, held.id)
            ) \
            .then(
                _the_run_holds(None)
            )


@pytest.mark.integration
def test_a_run_taken_back_with_a_failure_on_it_is_claimed_holding_it() -> None:
    # What tells the claim that the walk is over.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    some_reason = "the walk ran out of tool calls"

    with connect_from_env() as conn:
        Scenario() \
            .given(
                _an_enqueued_run_for(conn, dont_care_alert),
                stopped := _a_claim_by(conn, "worker-that-was-killed", A_LEASE_ALREADY_OVER),
                calling(lambda: runs.record_the_failure(conn, stopped, some_reason)),
                calling(conn.commit)
            ) \
            .when(
                lambda: runs.claim(conn, "worker-that-came-after", A_GENEROUS_LEASE)
            ) \
            .then(
                _the_run_holds(some_reason)
            )


@pytest.mark.integration
@pytest.mark.parametrize("settling", ["finish", "fail"])
def test_settling_a_run_leaves_committing_it_to_the_caller(settling: str) -> None:
    # A failed run's claims, its escalation and its failure are one moment, and
    # the caller is the one holding all three.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    dont_care_reason = "the walk ran out of tool calls"

    with connect_from_env() as conn:
        Scenario() \
            .given(
                held := _a_claimed_run_for(conn, dont_care_alert),
                calling(lambda: runs.finish(conn, held) if settling == "finish"
                        else runs.fail(conn, held, dont_care_reason)),
                calling(conn.rollback)
            ) \
            .when(
                lambda: runs.get(conn, held.id)
            ) \
            .then(
                _the_run_is_still_running()
            )


@pytest.mark.integration
def test_a_run_is_not_taken_back_while_a_write_for_its_claim_is_still_open() -> None:
    # The holder's lease is over, but a write it made for the run has not ended.
    # Taking the run back now would let that write land under the new holder's
    # walk, so the claim passes the run over rather than waiting on it.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with (
        connect_from_env() as conn,
        connect_from_env() as the_holders_conn
    ):
        Scenario() \
            .given(
                _an_enqueued_run_for(conn, dont_care_alert),
                held := _a_claim_by(conn, "worker-that-was-paused", A_LEASE_ALREADY_OVER),
                calling(lambda: _a_write_left_open_for(the_holders_conn, held))
            ) \
            .when(
                lambda: runs.claim(conn, "worker-looking-for-something-to-do", A_GENEROUS_LEASE)
            ) \
            .then(
                _nothing_was_taken_back()
            )

        the_holders_conn.rollback()


@pytest.mark.integration
def test_a_run_taken_back_once_its_claims_write_ended_refuses_that_claims_next_one() -> None:
    # The write ended, the run was taken back, and the paused holder writes
    # again: refused, and told as the lost run it is.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with (
        connect_from_env() as conn,
        connect_from_env() as the_holders_conn
    ):
        Scenario() \
            .given(
                _an_enqueued_run_for(conn, dont_care_alert),
                held := _a_claim_by(conn, "worker-that-was-paused", A_LEASE_ALREADY_OVER),
                calling(lambda: _a_write_left_open_for(the_holders_conn, held)),
                calling(the_holders_conn.commit)
            ) \
            .when(
                lambda: (_taken_back_by(conn, "worker-that-came-after"),
                         attempting(lambda: _a_write_said_by_the_store(the_holders_conn, held),
                                    even=RunLost)())
            ) \
            .then(all_of(
                _it_was_taken_back_by("worker-that-came-after"),
                _the_next_write_was_refused_as_a_lost_run()
            ))

        the_holders_conn.rollback()


@pytest.mark.integration
@pytest.mark.parametrize("since", ["nothing", "taken-back", "settled", "handed-back"])
def test_a_run_is_held_by_a_claim_only_while_the_run_is_still_at_it(since: str) -> None:
    # Asked between a walk's turns, so a walk paused past its lease learns it
    # lost the run before it pays for another turn of a model.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        Scenario() \
            .given(
                _an_enqueued_run_for(conn, dont_care_alert),
                held := _a_claim_by(conn, "worker-that-was-paused", A_LEASE_ALREADY_OVER),
                calling(lambda: _and_since(conn, held, since))
            ) \
            .when(
                lambda: runs.is_held(conn, Fence(run_id=held.id, epoch=held.epoch))
            ) \
            .then(
                _it_says_held(expected=since == "nothing")
            )


@pytest.mark.integration
@pytest.mark.parametrize("since", ["nothing", "taken-back", "settled", "handed-back"])
def test_a_change_is_held_for_a_claim_only_while_the_run_is_still_at_it(since: str) -> None:
    # Asked by the write tier before it changes the world for a walk: a change
    # made for a claim the run has moved past is a second walk acting on an
    # incident somebody else is walking.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    dont_care_worker = "worker-that-was-paused"

    with (
        connect_from_env() as conn,
        autocommitting(connect_from_env()) as the_tiers_conn,
        ExitStack() as the_change
    ):
        Scenario() \
            .given(
                _an_enqueued_run_for(conn, dont_care_alert),
                held := _a_claim_by(conn, dont_care_worker, A_LEASE_ALREADY_OVER),
                calling(lambda: _and_since(conn, held, since))
            ) \
            .when(
                lambda: the_change.enter_context(runs.hold_for_a_change(
                    the_tiers_conn, Fence(run_id=held.id, epoch=held.epoch)
                ))
            ) \
            .then(
                _it_says_held(expected=since == "nothing")
            )


@pytest.mark.integration
@pytest.mark.parametrize("change", ["being-made", "done"])
def test_a_run_held_for_a_change_is_not_taken_back_until_the_change_is_done(
    change: str
) -> None:
    # Its lease is over, so any worker looking would take it - and a change
    # half made for one claim while the next claim starts walking is the
    # duplicate walk the epoch exists to stop. The run waits for the change:
    # the claim comes inside the hold while the change is being made, and after
    # the hold has let go once it is done.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    dont_care_paused_worker = "worker-that-was-paused"
    dont_care_worker = "worker-that-came-after"

    with (
        connect_from_env() as conn,
        autocommitting(connect_from_env()) as the_tiers_conn,
        ExitStack() as the_change
    ):
        Scenario() \
            .given(
                _an_enqueued_run_for(conn, dont_care_alert),
                held := _a_claim_by(conn, dont_care_paused_worker, A_LEASE_ALREADY_OVER),
                calling(lambda: the_change.enter_context(runs.hold_for_a_change(
                    the_tiers_conn, Fence(run_id=held.id, epoch=held.epoch)
                ))),
                calling(the_change.close if change == "done" else lambda: None)
            ) \
            .when(
                lambda: runs.claim(conn, dont_care_worker, A_GENEROUS_LEASE)
            ) \
            .then(
                _taken_back(expected=change == "done")
            )


@pytest.mark.integration
@pytest.mark.parametrize("change", ["being-made", "done"])
def test_a_run_requeued_while_held_for_a_change_is_not_taken_again_until_the_change_is_done(
    change: str
) -> None:
    # The walk gave up on the model and requeued its run while the tier was
    # still making a change for it. The wait is already over, so any worker
    # looking would take it - and the next claim would walk on while a change
    # made for the last one is still landing. The run waits for the change, as
    # one whose lease ran out does.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    dont_care_worker = "worker-looking-for-something-to-do"

    with (
        connect_from_env() as conn,
        autocommitting(connect_from_env()) as the_tiers_conn,
        ExitStack() as the_change
    ):
        Scenario() \
            .given(
                held := _a_claimed_run_for(conn, dont_care_alert),
                calling(lambda: the_change.enter_context(runs.hold_for_a_change(
                    the_tiers_conn, Fence(run_id=held.id, epoch=held.epoch)
                ))),
                calling(lambda: runs.try_again_later(conn, held, A_WAIT_ALREADY_OVER,
                                                     though_withdrawn=False)),
                calling(conn.commit),
                calling(the_change.close if change == "done" else lambda: None)
            ) \
            .when(
                lambda: runs.claim(conn, dont_care_worker, A_GENEROUS_LEASE)
            ) \
            .then(
                _taken_again(expected=change == "done")
            )


@pytest.mark.integration
def test_a_run_held_for_a_change_under_its_id_in_upper_case_is_not_taken_back() -> None:
    # One run, however its id is spelled. A hold keyed on the spelling would
    # keep a lock the claim never asks after, and the run would be taken back
    # with its change half made.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    dont_care_paused_worker = "worker-that-was-paused"
    dont_care_worker = "worker-that-came-after"

    with (
        connect_from_env() as conn,
        autocommitting(connect_from_env()) as the_tiers_conn,
        ExitStack() as the_change
    ):
        Scenario() \
            .given(
                _an_enqueued_run_for(conn, dont_care_alert),
                held := _a_claim_by(conn, dont_care_paused_worker, A_LEASE_ALREADY_OVER),
                calling(lambda: the_change.enter_context(runs.hold_for_a_change(
                    the_tiers_conn, Fence(run_id=held.id.upper(), epoch=held.epoch)
                )))
            ) \
            .when(
                lambda: runs.claim(conn, dont_care_worker, A_GENEROUS_LEASE)
            ) \
            .then(
                _taken_back(expected=False)
            )


@pytest.mark.integration
def test_a_hold_that_waits_behind_a_claim_says_the_run_is_no_longer_held() -> None:
    # The paused worker's change arrives while the next worker's claim of its
    # run is still being made. The hold waits for that claim, and reads the run
    # only once it has the lock - in a statement of its own, so it reads the
    # epoch the claim moved on, not the one it started waiting under.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    dont_care_paused_worker = "worker-that-was-paused"
    dont_care_worker = "worker-that-came-after"
    answered: Kept[bool | Exception] = Kept()

    # The claim's connection is let go first on the way out, so a test that
    # failed before committing it ends the hold's wait rather than closing a
    # connection a thread is still waiting on.
    with (
        connect_from_env() as conn,
        autocommitting(connect_from_env()) as the_tiers_conn,
        connect_from_env() as the_next_workers_conn
    ):
        Scenario() \
            .given(
                _an_enqueued_run_for(conn, dont_care_alert),
                held := _a_claim_by(conn, dont_care_paused_worker, A_LEASE_ALREADY_OVER),
                the_tiers_pid := the_tiers_conn.info.backend_pid,
                the_hold := _a_hold_on_its_own_thread(
                    the_tiers_conn, Fence(run_id=held.id, epoch=held.epoch), answered
                ),
                calling(lambda: runs.claim(the_next_workers_conn, dont_care_worker,
                                           A_GENEROUS_LEASE)),
                calling(lambda: _waiting_at_most(the_tiers_conn,
                                                 A_WHILE_TO_WAIT_BEHIND_A_CLAIM)),
                calling(the_hold.start),
                calling(lambda: eventually(
                    _waiting_on_a_lock(conn, the_tiers_pid),
                    timeout=LONG_ENOUGH_TO_START_WAITING.total_seconds(),
                    interval=OFTEN_ENOUGH_TO_SEE_IT_WAITING.total_seconds()
                )(None))
            ) \
            .when(
                lambda: _the_claim_committed_under(the_next_workers_conn, the_hold, answered)
            ) \
            .then(
                _it_says_held(expected=False)
            )


@pytest.mark.integration
def test_a_second_change_for_a_run_held_for_one_is_refused_within_its_lock_timeout() -> None:
    # Two changes at once for one run are two hands on one incident. The second
    # is told so once its moment is up, rather than waiting out a restart.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with (
        connect_from_env() as conn,
        autocommitting(connect_from_env()) as the_tiers_conn,
        autocommitting(connect_from_env()) as another_of_the_tiers_conns,
        ExitStack() as the_change,
        ExitStack() as the_second_change
    ):
        Scenario() \
            .given(
                held := _a_claimed_run_for(conn, dont_care_alert),
                calling(lambda: the_change.enter_context(runs.hold_for_a_change(
                    the_tiers_conn, Fence(run_id=held.id, epoch=held.epoch)
                ))),
                calling(lambda: _waiting_a_moment_at_most(another_of_the_tiers_conns))
            ) \
            .when(attempting(
                lambda: the_second_change.enter_context(runs.hold_for_a_change(
                    another_of_the_tiers_conns, Fence(run_id=held.id, epoch=held.epoch)
                ))
            )) \
            .then(
                an_error_was_raised(ChangeInFlight)
            )


@pytest.mark.integration
@pytest.mark.parametrize("asking", [
    lambda conn, held: runs.renew(conn, held, A_GENEROUS_LEASE),
    lambda conn, held: runs.finish(conn, held),
    lambda conn, held: runs.fail(conn, held, DONT_CARE_REASON),
    lambda conn, held: runs.try_again_later(conn, held, A_WAIT_NOTHING_OUTLASTS,
                                            though_withdrawn=False),
    lambda conn, held: runs.wait_before_settling(conn, held, A_WAIT_NOTHING_OUTLASTS)
], ids=["renew", "finish", "fail", "try_again_later", "wait_before_settling"])
def test_a_run_held_for_a_change_is_renewed_or_settled_by_its_claim_without_waiting(
    asking: Callable[[psycopg.Connection, Run], bool]
) -> None:
    # The walk goes on while the tier makes its change: it renews its lease, and
    # it may end or give up on the model before the change is done. Made to wait,
    # a walk's renewal would sit out a restart while its lease ran out. Its
    # connection waits a moment at most, so a wait is refused as a lock it could
    # not have rather than hanging the suite.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with (
        connect_from_env() as conn,
        autocommitting(connect_from_env()) as the_tiers_conn,
        ExitStack() as the_change
    ):
        Scenario() \
            .given(
                held := _a_claimed_run_for(conn, dont_care_alert),
                calling(lambda: _waiting_a_moment_at_most(conn)),
                calling(lambda: the_change.enter_context(runs.hold_for_a_change(
                    the_tiers_conn, Fence(run_id=held.id, epoch=held.epoch)
                )))
            ) \
            .when(
                lambda: asking(conn, held)
            ) \
            .then(
                _it_said_the_claim_still_held_the_run()
            )


@pytest.mark.integration
def test_a_claim_locks_no_more_runs_than_are_waiting_to_be_claimed() -> None:
    # The settled runs pile up behind every incident ever walked, oldest first.
    # A claim that considered runs it cannot take would spend its few on them,
    # lock them, and claim nothing - and the queue would stall with runs
    # waiting in it.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    some_runs_waiting = 2
    dont_care_worker = "worker-looking-for-something-to-do"

    with (
        connect_from_env() as conn,
        connect_from_env() as a_workers_conn
    ):
        Scenario() \
            .given(
                calling(lambda: _settled_runs_for(conn, dont_care_alert, MANY_SETTLED_RUNS)),
                calling(lambda: _runs_waiting_for(conn, dont_care_alert, some_runs_waiting))
            ) \
            .when(
                lambda: runs.claim(a_workers_conn, dont_care_worker, A_GENEROUS_LEASE)
            ) \
            .then(all_of(
                _a_waiting_run_was_claimed(),
                _locks_held_by_the_claim_at_most(conn, a_workers_conn, some_runs_waiting)
            ))


@pytest.mark.integration
def test_a_claim_locks_fewer_runs_than_are_waiting_where_more_wait_than_it_considers() -> None:
    # A backlog - the worker down for an hour while alerts kept coming. A claim
    # that tried every run waiting would hold a lock for each of them for its
    # transaction's length, however long the backlog grew.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    some_more_than_a_claim_considers = THE_RUNS_A_CLAIM_CONSIDERS + 1
    dont_care_worker = "worker-looking-for-something-to-do"

    with (
        connect_from_env() as conn,
        connect_from_env() as a_workers_conn
    ):
        Scenario() \
            .given(
                calling(lambda: _runs_waiting_for(conn, dont_care_alert,
                                                  some_more_than_a_claim_considers))
            ) \
            .when(
                lambda: runs.claim(a_workers_conn, dont_care_worker, A_GENEROUS_LEASE)
            ) \
            .then(all_of(
                _a_waiting_run_was_claimed(),
                _locks_held_by_the_claim_at_most(conn, a_workers_conn,
                                                 some_more_than_a_claim_considers - 1)
            ))


@pytest.mark.integration
def test_a_run_held_for_a_change_still_takes_the_writes_of_the_claim_holding_it() -> None:
    # The walk writes on while the tier makes its change - a checkpoint saved in
    # the background among them - so the change keeps the run from being taken
    # back without keeping its own claim from writing for as long as a restart
    # takes.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    dont_care_worker = "worker-holding-it"

    with (
        connect_from_env() as conn,
        autocommitting(connect_from_env()) as the_tiers_conn,
        connect_from_env() as the_holders_conn,
        ExitStack() as the_change
    ):
        Scenario() \
            .given(
                _an_enqueued_run_for(conn, dont_care_alert),
                held := _a_claim_by(conn, dont_care_worker, A_GENEROUS_LEASE),
                calling(lambda: the_change.enter_context(runs.hold_for_a_change(
                    the_tiers_conn, Fence(run_id=held.id, epoch=held.epoch)
                ))),
                calling(lambda: _fenced_and_waiting_a_moment_at_most(the_holders_conn, held))
            ) \
            .when(attempting(
                lambda: _a_write_committed_on(the_holders_conn, held)
            )) \
            .then(
                _the_write_was_made()
            )


@pytest.mark.integration
def test_a_run_requeued_by_the_claim_holding_it_waits_unheld_and_says_so() -> None:
    # The walk could not get an answer from the model for now. The run goes back
    # in line with nobody holding it, counted as one more try, so a later claim
    # picks it up where the walk stopped.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        Scenario() \
            .given(
                held := _a_claimed_run_for(conn, dont_care_alert)
            ) \
            .when(
                lambda: runs.try_again_later(conn, held, A_WAIT_NOTHING_OUTLASTS,
                                             though_withdrawn=False)
            ) \
            .then(all_of(
                _it_says_the_run_was_requeued(expected=True),
                _the_run_waits_unheld_after_retries(conn, held.id, retries=1)
            ))


@pytest.mark.integration
def test_a_run_requeued_is_not_taken_before_its_wait_is_over() -> None:
    # A model that could not answer a moment ago is asked again only once the
    # wait is over: taken at once, the run would be asked into the same outage.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        Scenario() \
            .given(
                held := _a_claimed_run_for(conn, dont_care_alert),
                calling(lambda: runs.try_again_later(conn, held, A_WAIT_NOTHING_OUTLASTS,
                                                     though_withdrawn=False)),
                calling(conn.commit)
            ) \
            .when(
                lambda: runs.claim(conn, "worker-looking-for-something-to-do", A_GENEROUS_LEASE)
            ) \
            .then(
                _nothing_was_claimed()
            )


@pytest.mark.integration
def test_a_run_requeued_is_taken_again_once_its_wait_is_over() -> None:
    # Under a later epoch, as any claim is, and with the try it was requeued
    # after counted - which is what lets the worker tell its last try from the
    # ones before.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    the_worker_that_came_after = "worker-that-started-next"

    with connect_from_env() as conn:
        Scenario() \
            .given(
                held := _a_claimed_run_for(conn, dont_care_alert),
                calling(lambda: runs.try_again_later(conn, held, A_WAIT_ALREADY_OVER,
                                                     though_withdrawn=False)),
                calling(conn.commit)
            ) \
            .when(
                lambda: runs.claim(conn, the_worker_that_came_after, A_GENEROUS_LEASE)
            ) \
            .then(all_of(
                _a_run_was_claimed(),
                _the_run_is_held_by(the_worker_that_came_after),
                _a_later_epoch_than(held),
                _claimed_after_retries(1)
            ))


@pytest.mark.integration
def test_a_run_never_claimed_before_says_it_was_never_taken_back() -> None:
    # The claim that reads it is one of the claims its epoch counts.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        Scenario() \
            .given(
                _an_enqueued_run_for(conn, dont_care_alert)
            ) \
            .when(
                lambda: runs.claim(conn, "worker-that-took-it", A_GENEROUS_LEASE)
            ) \
            .then(
                _taken_back_before(times=0)
            )


@pytest.mark.integration
def test_a_run_counts_the_claims_it_was_taken_back_from_and_none_that_requeued_it() -> None:
    # A claim that asked for a later try ended as it meant to. Counted as one a
    # worker stopped in, an outage of the model would use up what a run is given
    # for its workers stopping.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        Scenario() \
            .given(
                held := _a_claimed_run_for(conn, dont_care_alert),
                calling(lambda: runs.try_again_later(conn, held, A_WAIT_ALREADY_OVER,
                                                     though_withdrawn=False)),
                calling(conn.commit),
                calling(lambda: _a_claim_by(conn, "worker-that-was-killed-mid-walk",
                                            A_LEASE_ALREADY_OVER))
            ) \
            .when(
                lambda: runs.claim(conn, "worker-that-started-next", A_GENEROUS_LEASE)
            ) \
            .then(
                _taken_back_before(times=1)
            )


@pytest.mark.integration
@pytest.mark.parametrize("ended", ["withdrawn", "resolved"])
def test_a_run_waiting_to_be_tried_again_is_taken_at_once_only_once_its_incident_is_withdrawn(
    ended: str
) -> None:
    # Withdrawn while its run waits out a retry: what the walk does next is put
    # back what it changed, which asks nothing of what it was waiting for, and
    # Argus's changes would otherwise stand until the wait was over. Resolved,
    # the walk goes on to the write-up, which needs the model the wait is for.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        Scenario() \
            .given(
                held := _a_claimed_run_for(conn, dont_care_alert),
                calling(lambda: runs.try_again_later(conn, held, A_WAIT_NOTHING_OUTLASTS,
                                                     though_withdrawn=False)),
                calling(conn.commit),
                calling(lambda: incidents.withdraw(conn, held.incident_id, at=utc_now())
                        if ended == "withdrawn"
                        else incidents.resolve(conn, held.incident_id, at=utc_now()))
            ) \
            .when(
                lambda: runs.claim(conn, "worker-looking-for-something-to-do", A_GENEROUS_LEASE)
            ) \
            .then(
                _taken_at_once(expected=ended == "withdrawn")
            )


@pytest.mark.integration
def test_a_put_back_waiting_to_be_tried_again_waits_though_its_incident_is_withdrawn() -> None:
    # It is the putting back that could not be done for now - a change a newer
    # Argus wrote - so the withdrawal that asked for it does not end the wait.
    # Taken at once, it would fail again and spend its tries in a moment.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        Scenario() \
            .given(
                held := _a_claimed_run_for(conn, dont_care_alert),
                calling(lambda: incidents.withdraw(conn, held.incident_id, at=utc_now())),
                calling(lambda: runs.try_again_later(conn, held, A_WAIT_NOTHING_OUTLASTS,
                                                     though_withdrawn=True)),
                calling(conn.commit)
            ) \
            .when(
                lambda: runs.claim(conn, "worker-looking-for-something-to-do", A_GENEROUS_LEASE)
            ) \
            .then(
                _taken_at_once(expected=False)
            )


@pytest.mark.integration
def test_a_run_waiting_to_be_tried_again_holds_up_no_run_behind_it() -> None:
    # The oldest run is waiting out its five minutes, and a new incident's run
    # is queued behind it. A claim that stopped at the first run in line would
    # leave the new incident unwalked for as long as the old one waits.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        Scenario() \
            .given(
                held := _a_claimed_run_for(conn, dont_care_alert),
                calling(lambda: runs.try_again_later(conn, held, A_WAIT_NOTHING_OUTLASTS,
                                                     though_withdrawn=False)),
                calling(conn.commit),
                the_next_incident_id := _an_enqueued_run_for(conn, dont_care_alert)
            ) \
            .when(
                lambda: runs.claim(conn, "worker-looking-for-something-to-do", A_GENEROUS_LEASE)
            ) \
            .then(all_of(
                _a_run_was_claimed(),
                _the_run_is_for(the_next_incident_id)
            ))


@pytest.mark.integration
def test_a_run_taken_back_is_not_requeued_by_the_claim_it_replaced() -> None:
    # The paused holder wakes, finds its model call failed, and requeues the
    # run. Doing so would take the run from the worker walking it now.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        Scenario() \
            .given(
                _an_enqueued_run_for(conn, dont_care_alert),
                the_lost_claim := _a_claim_by(conn, "worker-that-was-paused",
                                              A_LEASE_ALREADY_OVER),
                the_new_claim := _a_claim_by(conn, "worker-that-came-after",
                                             A_GENEROUS_LEASE)
            ) \
            .when(
                lambda: runs.try_again_later(conn, the_lost_claim, A_WAIT_ALREADY_OVER,
                                             though_withdrawn=False)
            ) \
            .then(all_of(
                _it_says_the_run_was_requeued(expected=False),
                _the_run_is_as_its_holder_left_it(conn, the_new_claim)
            ))


@pytest.mark.integration
def test_requeueing_a_run_leaves_committing_it_to_the_caller() -> None:
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        Scenario() \
            .given(
                held := _a_claimed_run_for(conn, dont_care_alert),
                calling(lambda: runs.try_again_later(conn, held, A_WAIT_ALREADY_OVER,
                                                     though_withdrawn=False)),
                calling(conn.rollback)
            ) \
            .when(
                lambda: runs.get(conn, held.id)
            ) \
            .then(
                _the_run_is_still_running()
            )


@pytest.mark.integration
def test_a_run_handed_back_waits_with_no_holder_no_lease_and_no_try_counted() -> None:
    # Its worker was told to stop, which says nothing of the incident: no wait is
    # owed, and neither count a run is given up on moves on.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        Scenario() \
            .given(
                held := _a_claimed_run_for(conn, dont_care_alert)
            ) \
            .when(
                lambda: runs.hand_back(conn, held)
            ) \
            .then(all_of(
                _it_says_the_run_was_handed_back(expected=True),
                _the_run_is_as_its_holder_left_it(conn, held.model_copy(update={
                    "state": runs.RunState.QUEUED, "claimed_by": None, "leased_until": None,
                    "handed_back": 1
                }))
            ))


@pytest.mark.integration
def test_a_run_handed_back_is_taken_at_once_by_the_next_claim() -> None:
    # A redeployment starts the next worker within seconds of the last one's end.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    the_worker_that_came_after = "worker-that-started-next"

    with connect_from_env() as conn:
        Scenario() \
            .given(
                held := _a_claimed_run_for(conn, dont_care_alert),
                calling(lambda: _handed_back(conn, held))
            ) \
            .when(
                lambda: runs.claim(conn, the_worker_that_came_after, A_GENEROUS_LEASE)
            ) \
            .then(all_of(
                _taken_at_once(expected=True),
                _the_run_is_held_by(the_worker_that_came_after),
                _a_later_epoch_than(held)
            ))


@pytest.mark.integration
@pytest.mark.parametrize("change", ["being-made", "done"])
def test_a_run_held_for_a_change_is_handed_back_only_once_the_change_is_done(
    change: str
) -> None:
    # A change can take longer than a stopping process is given, so the hand-back is
    # refused rather than made to wait - its connection waits a moment at most, and a
    # wait fails the case. The lease then covers the run.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with (
        connect_from_env() as conn,
        autocommitting(connect_from_env()) as the_tiers_conn,
        ExitStack() as the_change
    ):
        Scenario() \
            .given(
                held := _a_claimed_run_for(conn, dont_care_alert),
                calling(lambda: _waiting_a_moment_at_most(conn)),
                calling(lambda: the_change.enter_context(runs.hold_for_a_change(
                    the_tiers_conn, Fence(run_id=held.id, epoch=held.epoch)
                ))),
                calling(the_change.close if change == "done" else lambda: None)
            ) \
            .when(
                lambda: runs.hand_back(conn, held)
            ) \
            .then(all_of(
                _it_says_the_run_was_handed_back(expected=change == "done"),
                _the_run_is_as_its_holder_left_it(
                    conn, held if change == "being-made" else held.model_copy(update={
                        "state": runs.RunState.QUEUED, "claimed_by": None,
                        "leased_until": None, "handed_back": 1
                    }))
            ))


@pytest.mark.integration
@pytest.mark.parametrize("since", ["settled", "requeued", "taken-back"])
def test_a_run_no_longer_its_claims_is_not_handed_back(since: str) -> None:
    # A worker told to stop hands back the last run it claimed without asking
    # whether it has settled: the statement asks. A settled run put back in line
    # would be walked again, and one taken back is another worker's.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        Scenario() \
            .given(
                _an_enqueued_run_for(conn, dont_care_alert),
                held := _a_claim_by(conn, "worker-told-to-stop", A_LEASE_ALREADY_OVER),
                as_it_stands := _the_run_as_it_stands_since(conn, held, since)
            ) \
            .when(
                lambda: runs.hand_back(conn, held)
            ) \
            .then(all_of(
                _it_says_the_run_was_handed_back(expected=False),
                _the_run_is_as_its_holder_left_it(conn, as_it_stands)
            ))


@pytest.mark.integration
def test_a_run_counts_none_of_the_claims_that_handed_it_back_as_taken_back() -> None:
    # Counted, two redeployments within one incident's walk would hand it to a
    # person. The claim a killed worker held is counted still.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        Scenario() \
            .given(
                _an_enqueued_run_for(conn, dont_care_alert),
                calling(lambda: _handed_back(conn, _a_claim_by(conn, "worker-told-to-stop",
                                                               A_GENEROUS_LEASE))),
                calling(lambda: _handed_back(conn, _a_claim_by(conn, "worker-that-came-after",
                                                               A_GENEROUS_LEASE))),
                calling(lambda: _a_claim_by(conn, "worker-that-was-killed-mid-walk",
                                            A_LEASE_ALREADY_OVER))
            ) \
            .when(
                lambda: runs.claim(conn, "worker-that-started-next", A_GENEROUS_LEASE)
            ) \
            .then(
                _taken_back_before(times=1)
            )


@pytest.mark.integration
def test_a_failure_kept_on_a_run_is_on_it_still_once_it_was_handed_back() -> None:
    # Its worker was told to stop while putting back what the walk changed. Without
    # the reason, the next claim would walk on from a change that is no longer there.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    some_reason = "the walk ran out of tool calls"

    with connect_from_env() as conn:
        Scenario() \
            .given(
                held := _a_claimed_run_for(conn, dont_care_alert),
                calling(lambda: runs.record_the_failure(conn, held, some_reason)),
                calling(lambda: _handed_back(conn, held))
            ) \
            .when(
                lambda: runs.claim(conn, "worker-that-started-next", A_GENEROUS_LEASE)
            ) \
            .then(
                _the_run_holds(some_reason)
            )


@pytest.mark.integration
def test_handing_back_a_run_leaves_committing_it_to_the_caller() -> None:
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        Scenario() \
            .given(
                held := _a_claimed_run_for(conn, dont_care_alert),
                calling(lambda: runs.hand_back(conn, held)),
                calling(conn.rollback)
            ) \
            .when(
                lambda: runs.get(conn, held.id)
            ) \
            .then(
                _the_run_is_still_running()
            )


@pytest.mark.integration
def test_a_run_with_a_wait_before_it_settles_waits_unheld_and_for_no_retry() -> None:
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        Scenario() \
            .given(
                held := _a_claimed_run_for(conn, dont_care_alert)
            ) \
            .when(
                lambda: runs.wait_before_settling(conn, held, A_WAIT_NOTHING_OUTLASTS)
            ) \
            .then(all_of(
                the_answer_was(expected=True),
                _the_run_waits_unheld_after_retries(conn, held.id, retries=0)
            ))


@pytest.mark.integration
def test_a_run_whose_wait_before_it_settles_is_not_over_is_not_claimed() -> None:
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        Scenario() \
            .given(
                held := _a_claimed_run_for(conn, dont_care_alert),
                calling(lambda: runs.wait_before_settling(conn, held, A_WAIT_NOTHING_OUTLASTS))
            ) \
            .when(
                lambda: runs.claim(conn, "worker-looking-for-work", A_GENEROUS_LEASE)
            ) \
            .then(
                _nothing_was_claimed()
            )


@pytest.mark.integration
def test_a_run_whose_wait_before_it_settled_is_over_is_claimed_as_never_taken_back() -> None:
    # Counted, a rule given its time twice would have the next claim hand a repaired
    # incident to a person.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        Scenario() \
            .given(
                held := _a_claimed_run_for(conn, dont_care_alert),
                calling(lambda: runs.wait_before_settling(conn, held, A_WAIT_ALREADY_OVER))
            ) \
            .when(
                lambda: runs.claim(conn, "worker-looking-for-work", A_GENEROUS_LEASE)
            ) \
            .then(all_of(
                _claimed_after_retries(0),
                _taken_back_before(times=0)
            ))


@pytest.mark.integration
def test_a_failure_kept_on_a_run_is_on_it_still_once_it_waited_before_settling() -> None:
    # Without the reason, the next claim would walk a walk that had failed.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    some_reason = "the walk ran out of tool calls"

    with connect_from_env() as conn:
        Scenario() \
            .given(
                held := _a_claimed_run_for(conn, dont_care_alert),
                calling(lambda: runs.record_the_failure(conn, held, some_reason)),
                calling(lambda: runs.wait_before_settling(conn, held, A_WAIT_ALREADY_OVER))
            ) \
            .when(
                lambda: runs.claim(conn, "worker-looking-for-work", A_GENEROUS_LEASE)
            ) \
            .then(
                _the_run_holds(some_reason)
            )


@pytest.mark.integration
@pytest.mark.parametrize("since", ["settled", "requeued", "taken-back"])
def test_a_run_no_longer_its_claims_is_given_no_wait_before_it_settles(since: str) -> None:
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        Scenario() \
            .given(
                _an_enqueued_run_for(conn, dont_care_alert),
                held := _a_claim_by(conn, "worker-that-was-paused", A_LEASE_ALREADY_OVER),
                as_it_stands := _the_run_as_it_stands_since(conn, held, since)
            ) \
            .when(
                lambda: runs.wait_before_settling(conn, held, A_WAIT_ALREADY_OVER)
            ) \
            .then(all_of(
                the_answer_was(expected=False),
                _the_run_is_as_its_holder_left_it(conn, as_it_stands)
            ))


@pytest.mark.integration
def test_a_wait_before_settling_leaves_committing_it_to_the_caller() -> None:
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        Scenario() \
            .given(
                held := _a_claimed_run_for(conn, dont_care_alert),
                calling(lambda: runs.wait_before_settling(conn, held, A_WAIT_ALREADY_OVER)),
                calling(conn.rollback)
            ) \
            .when(
                lambda: runs.get(conn, held.id)
            ) \
            .then(
                _the_run_is_still_running()
            )


@pytest.mark.integration
def test_an_incidents_run_in_a_state_only_a_newer_argus_knows_is_said_to_be_newer() -> None:
    some_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, some_alert, at=utc_now())

        Scenario() \
            .given(
                calling(lambda: runs.enqueue(conn, incident_id)),
                calling(lambda: conn.execute(
                    "UPDATE incident_run SET state = 'a-word-yet-to-come' "
                    " WHERE incident_id = %s", (incident_id,)
                ))
            ) \
            .when(attempting(
                lambda: runs.get_run_for_incident(conn, incident_id)
            )) \
            .then(
                an_error_was_raised(NewerShape)
            )


def _the_run_waits_unheld_after_retries(conn: psycopg.Connection,
                                        run_id: str,
                                        retries: int) -> Assertion[Any]:
    """Queued after being requeued `retries` times, held by nobody, and not to be
    taken yet."""
    def assertion(_requeued: Any) -> bool:
        run = runs.get(conn, run_id)
        found = (None if run is None
                 else (run.state, run.retries, run.claimed_by, run.leased_until))
        waiting = run is not None and run.not_before is not None and run.not_before > utc_now()

        if found != (runs.RunState.QUEUED, retries, None, None) or not waiting:
            raise AssertionError(
                f"Expected run [{run_id}] queued after [{retries}] retries, with no holder, "
                f"no lease and a wait not yet over, got (state, retries, holder, lease) "
                f"[{found}] waiting until [{None if run is None else run.not_before}]."
            )

        return True

    return assertion


def _it_says_the_run_was_requeued(*, expected: bool) -> Assertion[Any]:
    def assertion(requeued: Any) -> bool:
        if requeued is not expected:
            raise AssertionError(
                f"Expected requeueing the run to say it {"was" if expected else "was not"} "
                f"requeued, and it said [{requeued}]."
            )

        return True

    return assertion


def _it_says_the_run_was_handed_back(*, expected: bool) -> Assertion[Any]:
    def assertion(handed_back: Any) -> bool:
        if handed_back is not expected:
            raise AssertionError(
                f"Expected handing back the run to say it {"was" if expected else "was not"} "
                f"handed back, and it said [{handed_back}]."
            )

        return True

    return assertion


def _the_run_as_it_stands_since(conn: psycopg.Connection, held: Run, since: str) -> Run:
    """The run `held` claimed, as its row stands once `since` has happened to it."""
    _and_since(conn, held, since)
    run = runs.get(conn, held.id)
    assert run is not None

    return run


def _taken_at_once(*, expected: bool) -> Assertion[Any]:
    def assertion(claimed: Any) -> bool:
        if (claimed is not None) is not expected:
            raise AssertionError(
                f"Expected the waiting run {"taken at once" if expected else "left to wait"}, "
                f"and it was claimed by [{claimed.claimed_by if claimed else None}]."
            )

        return True

    return assertion


def _claimed_after_retries(retries: int) -> Assertion[Any]:
    def assertion(claimed: Any) -> bool:
        if claimed is None or claimed.retries != retries:
            raise AssertionError(
                f"Expected the run claimed after [{retries}] retries, got "
                f"[{None if claimed is None else claimed.retries}]."
            )

        return True

    return assertion


def _taken_back_before(*, times: int) -> Assertion[Any]:
    def assertion(claimed: Any) -> bool:
        if claimed is None or claimed.taken_back != times:
            raise AssertionError(
                f"Expected the claimed run to say it was taken back [{times}] times before, "
                f"got [{None if claimed is None else claimed.taken_back}]."
            )

        return True

    return assertion


def _fenced_and_waiting_a_moment_at_most(conn: psycopg.Connection, held: Run) -> None:
    """The holder's connection, fenced for its claim, and refusing rather than
    hanging on a lock it cannot have."""
    fence(conn, Fence(run_id=held.id, epoch=held.epoch))
    _waiting_a_moment_at_most(conn)


def _waiting_a_moment_at_most(conn: psycopg.Connection) -> None:
    """`conn` refusing a lock it cannot have once a moment is up - and, should
    anything outlast that moment anyway, cancelled long past it rather than
    left to hang."""
    conn.execute(f"SET lock_timeout = '{A_MOMENT_TO_WAIT_FOR_A_LOCK}'")
    conn.execute(f"SET statement_timeout = '{LONG_PAST_A_MOMENT}'")
    conn.commit()


def _waiting_at_most(conn: psycopg.Connection, wait: timedelta) -> None:
    """`conn` refusing a lock it cannot have once `wait` is up."""
    conn.execute(f"SET lock_timeout = '{int(wait.total_seconds() * 1000)}ms'")
    conn.commit()


def _a_hold_on_its_own_thread(conn: psycopg.Connection,
                              held: Fence,
                              answered: Kept[bool | Exception]) -> threading.Thread:
    """The tier's hold for `held`, on a thread of its own and not yet started -
    what it says, or what it raised, kept in `answered`."""
    def hold() -> None:
        try:
            with runs.hold_for_a_change(conn, held) as still_held:
                answered.take(still_held)
        except Exception as refused:
            answered.take(refused)

    return threading.Thread(target=hold, daemon=True)


def _the_claim_committed_under(the_claims_conn: psycopg.Connection,
                               the_hold: threading.Thread,
                               answered: Kept[bool | Exception]) -> object:
    """The claim a hold waits behind, committed - and what the hold said once
    it had had long enough to end, or that it was still waiting."""
    the_claims_conn.commit()
    the_hold.join(LONG_ENOUGH_FOR_THE_HOLD_TO_END.total_seconds())

    return answered.only() if answered.taken else "nothing - it was still waiting"


def _waiting_on_a_lock(conn: psycopg.Connection, pid: int) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        with conn.cursor() as cursor:
            cursor.execute(
                "SELECT count(*) FROM pg_locks "
                "WHERE locktype = 'advisory' AND NOT granted AND pid = %s",
                (pid,)
            )
            row = cursor.fetchone()
            assert row is not None
            waiting = int(row[0])

        if not waiting:
            raise AssertionError(
                f"Expected the hold on [{pid}] waiting on the claim's lock, and it was not."
            )

        return True

    return assertion


def _it_said_the_claim_still_held_the_run() -> Assertion[Any]:
    def assertion(still_held: Any) -> bool:
        if still_held is not True:
            raise AssertionError(
                f"Expected the claim told it still held the run while a change was "
                f"held for it, and it was told [{still_held}]."
            )

        return True

    return assertion


def _settled_runs_for(conn: psycopg.Connection, alert: Alert, count: int) -> None:
    """`count` runs walked to their end, finished and failed in turn, committed.

    Settled in SQL of their own rather than claimed and then settled: a claim
    that broke on settled runs would otherwise break here, in the setup, and
    the case would never reach the claim it is asking about.
    """
    for each in range(count):
        run_id = runs.enqueue(conn, incidents.create(conn, alert, at=utc_now()))
        state, reason = ((runs.RunState.FAILED, DONT_CARE_REASON) if each % 2
                         else (runs.RunState.DONE, None))
        conn.execute("UPDATE incident_run SET state = %s, failure_reason = %s WHERE id = %s",
                     (state, reason, run_id))

    conn.commit()


def _runs_waiting_for(conn: psycopg.Connection, alert: Alert, count: int) -> None:
    """`count` runs waiting to be claimed, committed, so a worker on another
    connection sees them."""
    for _ in range(count):
        _an_enqueued_run_for(conn, alert)

    conn.commit()


def _a_waiting_run_was_claimed() -> Assertion[Any]:
    def assertion(claimed: Any) -> bool:
        if claimed is None:
            raise AssertionError(
                "Expected one of the runs waiting claimed, and nothing was claimed."
            )

        return True

    return assertion


def _locks_held_by_the_claim_at_most(conn: psycopg.Connection,
                                     the_claims_conn: psycopg.Connection,
                                     most: int) -> Assertion[Any]:
    """Asked of `conn` while the claim's transaction on `the_claims_conn` is
    still open, which is where its locks live."""
    def assertion(_claimed: Any) -> bool:
        with conn.cursor() as cursor:
            cursor.execute(
                "SELECT count(*) FROM pg_locks "
                "WHERE locktype = 'advisory' AND granted AND pid = %s",
                (the_claims_conn.info.backend_pid,)
            )
            row = cursor.fetchone()
            assert row is not None
            held = int(row[0])

        if held > most:
            raise AssertionError(
                f"Expected the claim to hold at most [{most}] advisory locks, and it "
                f"held [{held}]."
            )

        return True

    return assertion


def _a_write_committed_on(conn: psycopg.Connection, held: Run) -> None:
    _a_write_on(conn, held)
    conn.commit()


def _the_write_was_made() -> Assertion[Exception | None]:
    def assertion(error: Exception | None) -> bool:
        if error is not None:
            raise AssertionError(
                f"Expected the holder's write made while its run was held for a change, "
                f"and it was refused: [{type(error).__name__}: {error}]."
            )

        return True

    return assertion


def _taken_back(*, expected: bool) -> Assertion[Any]:
    def assertion(claimed: Any) -> bool:
        if (claimed is not None) is not expected:
            raise AssertionError(
                f"Expected the run {"taken back once the change was done" if expected
                                    else "left alone while the change was being made"}, "
                f"and it was claimed by [{claimed.claimed_by if claimed else None}]."
            )

        return True

    return assertion


def _taken_again(*, expected: bool) -> Assertion[Any]:
    def assertion(claimed: Any) -> bool:
        if (claimed is not None) is not expected:
            raise AssertionError(
                f"Expected the requeued run {"taken again once the change was done" if expected
                                             else "left to wait while the change was being made"}, "
                f"and it was claimed by [{claimed.claimed_by if claimed else None}]."
            )

        return True

    return assertion


def _and_since(conn: psycopg.Connection, held: Run, since: str) -> None:
    """What happened to the run after `held` claimed it."""
    if since == "taken-back":
        _a_claim_by(conn, "worker-that-came-after", A_GENEROUS_LEASE)
    elif since == "settled":
        runs.finish(conn, held)
        conn.commit()
    elif since == "handed-back":
        _handed_back(conn, held)
    elif since == "requeued":
        runs.try_again_later(conn, held, A_WAIT_ALREADY_OVER, though_withdrawn=False)
        conn.commit()


def _handed_back(conn: psycopg.Connection, held: Run) -> None:
    """The run handed back by its claim and committed, as a worker told to stop
    commits it."""
    if not runs.hand_back(conn, held):
        raise AssertionError(f"Expected the claim to hold its run still and hand it back, "
                             f"and it had lost {held}.")

    conn.commit()


def _it_says_held(*, expected: bool) -> Assertion[Any]:
    def assertion(held: Any) -> bool:
        if held is not expected:
            raise AssertionError(
                f"Expected the run {"still" if expected else "no longer"} held by the "
                f"claim, got [{held!r}]."
            )

        return True

    return assertion


def _a_write_left_open_for(conn: psycopg.Connection, held: Run) -> None:
    """A write the holder makes for its claim, its transaction not yet ended."""
    fence(conn, Fence(run_id=held.id, epoch=held.epoch))
    _a_write_on(conn, held)


def _taken_back_by(conn: psycopg.Connection, worker: str) -> Run | None:
    """The run claimed by `worker`, and committed at once, as a worker commits
    its claim. Left open, the claim would make the paused holder's next write
    wait on it instead of meeting it."""
    claimed = runs.claim(conn, worker, A_GENEROUS_LEASE)
    conn.commit()

    return claimed


def _a_write_on(conn: psycopg.Connection, held: Run) -> None:
    conn.execute("UPDATE incident SET status = status WHERE id = %s", (held.incident_id,))


def _a_write_said_by_the_store(conn: psycopg.Connection, held: Run) -> None:
    """The same write on `conn` handed out as a pool hands out its own, so that a
    refusal is said in the store's words."""
    with translating(lambda: nullcontext(conn))():
        _a_write_on(conn, held)


def _nothing_was_taken_back() -> Assertion[Any]:
    def assertion(claimed: Any) -> bool:
        if claimed is not None:
            raise AssertionError(
                f"Expected the run passed over while a write for its claim was open, and "
                f"[{claimed.claimed_by}] took it."
            )

        return True

    return assertion


def _it_was_taken_back_by(worker: str) -> Assertion[Any]:
    def assertion(claimed_then_refused: Any) -> bool:
        claimed, _ = claimed_then_refused

        if claimed is None or claimed.claimed_by != worker:
            raise AssertionError(
                f"Expected the run taken back by [{worker}] once the write had ended, got "
                f"[{None if claimed is None else claimed.claimed_by}]."
            )

        return True

    return assertion


def _the_next_write_was_refused_as_a_lost_run() -> Assertion[Any]:
    def assertion(claimed_then_refused: Any) -> bool:
        _, refused = claimed_then_refused

        if not isinstance(refused, RunLost):
            raise AssertionError(
                f"Expected the paused holder's next write refused as a lost run, got "
                f"[{None if refused is None else f'{type(refused).__name__}: {refused}'}]."
            )

        return True

    return assertion


def _it_says_the_run_was_settled() -> Assertion[Any]:
    def assertion(settled: Any) -> bool:
        if settled is not True:
            raise AssertionError(
                f"Expected settling to say the run was settled, and it said [{settled}]."
            )

        return True

    return assertion


def _it_says_the_failure_was_recorded(*, expected: bool) -> Assertion[Any]:
    def assertion(recorded: Any) -> bool:
        if recorded is not expected:
            raise AssertionError(
                f"Expected recording the failure to answer [{expected}], and it "
                f"answered [{recorded}]."
            )

        return True

    return assertion


def _the_run_holds(reason: str | None) -> Assertion[Any]:
    """The run read or claimed holds `reason`, or no failure where it is `None`."""
    def assertion(run: Any) -> bool:
        if run is None or run.failure_reason != reason:
            raise AssertionError(
                f"Expected a run holding [{reason}] as its failure, got "
                f"[{None if run is None else run.failure_reason}]."
            )

        return True

    return assertion


def _it_says_the_run_was_not_settled() -> Assertion[Any]:
    def assertion(settled: Any) -> bool:
        if settled is not False:
            raise AssertionError(
                f"Expected settling by a claim since taken back to say nothing was "
                f"settled, and it said [{settled}]."
            )

        return True

    return assertion


def _the_run_is_settled_as(conn: psycopg.Connection,
                           run_id: str,
                           state: runs.RunState,
                           reason: str | None) -> Assertion[Any]:
    """Settled in `state` for `reason`, and held by nobody."""
    def assertion(_settled: Any) -> bool:
        run = runs.get(conn, run_id)
        found = (None if run is None
                 else (run.state, run.failure_reason, run.claimed_by, run.leased_until))

        if found != (state, reason, None, None):
            raise AssertionError(
                f"Expected run [{run_id}] settled as [{state}] for [{reason}], with no "
                f"holder and no lease, got (state, reason, holder, lease) [{found}]."
            )

        return True

    return assertion


def _the_run_is_as_its_holder_left_it(conn: psycopg.Connection,
                                      holder: Run) -> Assertion[Any]:
    def assertion(_settled: Any) -> bool:
        run = runs.get(conn, holder.id)

        if run != holder:
            raise AssertionError(
                f"Expected the run as its holder left it, [{holder}], got [{run}]."
            )

        return True

    return assertion


def _the_run_is_still_running() -> Assertion[Any]:
    def assertion(run: Any) -> bool:
        if run is None or run.state != runs.RunState.RUNNING:
            raise AssertionError(
                f"Expected the run still running once the settling was rolled back, got "
                f"[{None if run is None else run.state}]."
            )

        return True

    return assertion


def _a_later_epoch_than(replaced: Run) -> Assertion[Any]:
    def assertion(claimed: Any) -> bool:
        if claimed is None or claimed.epoch <= replaced.epoch:
            raise AssertionError(
                f"Expected the run taken back to be held under a later epoch than "
                f"[{replaced.epoch}], got "
                f"[{None if claimed is None else claimed.epoch}]."
            )

        return True

    return assertion


def _the_renewal_said_the_run_is_still_held() -> Assertion[Any]:
    def assertion(renewed_then_claimed: Any) -> bool:
        still_held, _ = renewed_then_claimed

        if still_held is not True:
            raise AssertionError(
                f"Expected the renewal to say the run is still held, and it said "
                f"[{still_held}]."
            )

        return True

    return assertion


def _nobody_else_took_it() -> Assertion[Any]:
    def assertion(renewed_then_claimed: Any) -> bool:
        _, claimed = renewed_then_claimed

        if claimed is not None:
            raise AssertionError(
                f"Expected the renewed run to stay its holder's, and [{claimed.claimed_by}] "
                f"took it."
            )

        return True

    return assertion


def _it_says_the_run_is_no_longer_held() -> Assertion[Any]:
    def assertion(still_held: Any) -> bool:
        if still_held is not False:
            raise AssertionError(
                f"Expected the renewal to say the run is no longer held, and it said "
                f"[{still_held}]."
            )

        return True

    return assertion


def _the_lease_is_as_its_holder_left_it(conn: psycopg.Connection,
                                        holder: Run) -> Assertion[Any]:
    def assertion(_still_held: Any) -> bool:
        run = runs.get(conn, holder.id)
        found = None if run is None else run.leased_until

        if found != holder.leased_until:
            raise AssertionError(
                f"Expected the lease to stay as its holder left it, "
                f"[{holder.leased_until}], got [{found}]."
            )

        return True

    return assertion


def _the_run_has_no_lease(conn: psycopg.Connection, run_id: str) -> Assertion[Any]:
    def assertion(_still_held: Any) -> bool:
        run = runs.get(conn, run_id)
        found = None if run is None else run.leased_until

        if found is not None:
            raise AssertionError(
                f"Expected the settled run to have no lease, got [{found}]."
            )

        return True

    return assertion


def _the_runs_are_for(incident_ids: set[str]) -> Assertion[Any]:
    def assertion(unsettled: Any) -> bool:
        found = {run.incident_id for run in unsettled}

        if found != incident_ids:
            raise AssertionError(
                f"Expected the unsettled runs to be for incidents "
                f"{sorted(incident_ids)}, got {sorted(found)}."
            )

        return True

    return assertion


def _a_run_was_claimed() -> Assertion[Any]:
    def assertion(claimed: Any) -> bool:
        if claimed is None:
            raise AssertionError(
                "Expected the run to be claimable once its lease had run out, "
                "but nothing was claimed."
            )

        return True

    return assertion


def _nothing_was_claimed() -> Assertion[Any]:
    def assertion(claimed: Any) -> bool:
        if claimed is not None:
            raise AssertionError(
                f"Expected no run to be claimable while its worker is still "
                f"walking it, but run [{claimed.id}] was taken from "
                f"[{claimed.claimed_by}]."
            )

        return True

    return assertion


def _the_run_is_for(incident_id: str) -> Assertion[Any]:
    def assertion(claimed: Any) -> bool:
        if claimed.incident_id != incident_id:
            raise AssertionError(
                f"Expected the run taken back to be for incident "
                f"[{incident_id}], got [{claimed.incident_id}]."
            )

        return True

    return assertion


def _the_run_is_held_by(worker: str) -> Assertion[Any]:
    def assertion(claimed: Any) -> bool:
        if claimed.claimed_by != worker:
            raise AssertionError(
                f"Expected the run taken back to be held by [{worker}], got "
                f"[{claimed.claimed_by}]."
            )

        return True

    return assertion


@pytest.mark.integration
def test_a_claimed_run_leaves_no_column_of_its_row_empty_but_its_failure() -> None:
    # The first of two, because no row a run rests in carries everything: one that
    # was claimed has a holder and a lease and has not failed, and settling one
    # that failed clears both.
    #
    # `failure_reason` is named here rather than skipped silently, and a column
    # nobody has thought about is in neither list - so it fails both of these
    # until something writes it.
    some_alert = Alert(service="io-shop", alert_name="HighErrorRate")
    some_worker = "worker-that-took-it"

    with connect_from_env() as conn:
        an_enqueued_run_for = partial(_an_enqueued_run_for, conn)

        Scenario() \
            .given(
                incident_id := an_enqueued_run_for(some_alert)
            ) \
            .when(
                lambda: runs.claim(conn, some_worker, A_GENEROUS_LEASE)
            ) \
            .then(
                no_column_is_empty(conn, "incident_run", "incident_id", incident_id,
                                   except_for=["failure_reason", "not_before"])
            )


@pytest.mark.integration
def test_a_failed_run_leaves_no_column_of_its_row_empty_but_its_lease() -> None:
    # The other half. A run that failed says why, and says nothing about a
    # holder or a lease - it has neither any more, and a row claiming
    # otherwise would have a worker still walking an incident nobody is
    # walking.
    some_alert = Alert(service="io-shop", alert_name="HighErrorRate")
    some_reason = "the walk ran out of tool calls"

    with connect_from_env() as conn:
        an_enqueued_run_for = partial(_an_enqueued_run_for, conn)
        incident_id = an_enqueued_run_for(some_alert)
        claimed = runs.claim(conn, "worker-that-took-it", A_GENEROUS_LEASE)
        assert claimed is not None

        Scenario() \
            .when(
                lambda: runs.fail(conn, claimed, some_reason)
            ) \
            .then(
                no_column_is_empty(conn, "incident_run", "incident_id", incident_id,
                                   except_for=["claimed_by", "leased_until", "not_before"])
            )


@pytest.mark.integration
def test_an_enqueueing_rolled_back_by_its_caller_leaves_nothing_in_line() -> None:
    # Committing is the caller's. A run that committed on its own would stand
    # after its caller rolled back, and a worker would walk an incident nothing
    # asked it to.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        Scenario() \
            .given(
                incident_id := incidents.create(conn, dont_care_alert, at=utc_now()),
                calling(written_and_rolled_back(
                    conn, lambda: runs.enqueue(conn, incident_id)
                ))
            ) \
            .when(
                lambda: runs.get_unsettled_runs(conn)
            ) \
            .then(
                _the_runs_are_for(set())
            )


@pytest.mark.integration
def test_a_claim_rolled_back_by_its_caller_leaves_the_run_waiting() -> None:
    # Committing is the caller's. A claim that committed on its own would stand
    # after its caller rolled back: a run held by a worker that never took it,
    # and kept from every other until its lease ran out.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        Scenario() \
            .given(
                incident_id := _an_enqueued_run_for(conn, dont_care_alert),
                the_waiting_run := runs.get_run_for_incident(conn, incident_id),
                calling(written_and_rolled_back(
                    conn, lambda: runs.claim(conn, "worker-whose-claim-was-rolled-back",
                                             A_GENEROUS_LEASE)
                ))
            ) \
            .when(
                lambda: runs.get_run_for_incident(conn, incident_id)
            ) \
            .then(
                the_answer_was(the_waiting_run)
            )


@pytest.mark.integration
def test_a_renewal_rolled_back_by_its_caller_leaves_the_run_as_it_was() -> None:
    # Committing is the caller's. A renewal that committed on its own would
    # stand after its caller rolled back, and keep the run from the next worker
    # on a lease its holder rolled back. Claimed with a lease already over, so a
    # renewal that stood shows.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        Scenario() \
            .given(
                _an_enqueued_run_for(conn, dont_care_alert),
                held := _a_claim_by(conn, "worker-still-walking-it", A_LEASE_ALREADY_OVER),
                calling(written_and_rolled_back(
                    conn, lambda: runs.renew(conn, held, A_GENEROUS_LEASE)
                ))
            ) \
            .when(
                lambda: runs.get(conn, held.id)
            ) \
            .then(
                the_answer_was(held)
            )


def _an_enqueued_run_for(conn: psycopg.Connection, alert: Alert) -> str:
    """An incident with a run waiting to be walked - the state the webhook
    leaves behind, and the only state a worker has anything to do in."""
    incident_id = incidents.create(conn, alert, at=utc_now())
    runs.enqueue(conn, incident_id)

    return incident_id


def _an_incident_in_line_since(conn: psycopg.Connection,
                               alert: Alert,
                               *,
                               minutes_ago: int) -> str:
    """An incident queued that long ago by the database's clock, which stamps a run."""
    incident_id = _an_enqueued_run_for(conn, alert)

    with conn.cursor() as cursor:
        cursor.execute("UPDATE incident_run SET created_at = now() - %s WHERE incident_id = %s",
                       (timedelta(minutes=minutes_ago), incident_id))

    conn.commit()

    return incident_id


def _the_incident_claimed(conn: psycopg.Connection, worker: str) -> str | None:
    claimed = runs.claim(conn, worker, A_GENEROUS_LEASE)
    conn.commit()

    return claimed.incident_id if claimed is not None else None


def _taken_and_requeued(conn: psycopg.Connection) -> None:
    held = runs.claim(conn, "some-worker", A_GENEROUS_LEASE)
    assert held is not None
    runs.try_again_later(conn, held, A_WAIT_ALREADY_OVER, though_withdrawn=False)


def _a_claimed_run_for(conn: psycopg.Connection, alert: Alert) -> Run:
    """An incident whose run a worker has taken and is walking - committed, as
    a worker commits its claim the moment it makes it."""
    _an_enqueued_run_for(conn, alert)
    claimed = runs.claim(conn, "worker-that-took-it", A_GENEROUS_LEASE)
    assert claimed is not None
    conn.commit()

    return claimed


def _a_claim_by(conn: psycopg.Connection, worker: str, lease: timedelta) -> Run:
    """The oldest run waiting, claimed by `worker` for `lease` - and committed,
    as a worker commits its claim the moment it makes it."""
    claimed = runs.claim(conn, worker, lease)
    assert claimed is not None
    conn.commit()

    return claimed


def _exactly_one_worker_claimed_it() -> Assertion[Any]:
    def assertion(claims: Any) -> bool:
        claimed = [claim for claim in claims if claim is not None]

        if len(claimed) != 1:
            raise AssertionError(
                f"Expected exactly 1 of the 2 workers to claim the run, got "
                f"{len(claimed)}."
            )

        return True

    return assertion


def _the_claimed_run_is_for(incident_id: str) -> Assertion[Any]:
    def assertion(claims: Any) -> bool:
        claimed = next(claim for claim in claims if claim is not None)

        if claimed.incident_id != incident_id:
            raise AssertionError(
                f"Expected the claimed run to be for incident [{incident_id}], "
                f"got [{claimed.incident_id}]."
            )

        return True

    return assertion
