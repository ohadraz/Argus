from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, nullcontext
from datetime import timedelta
from typing import Any, Literal, TypedDict, Unpack, override
from unittest.mock import Mock, call, create_autospec

import psycopg
import pytest
from agent_runtime import ModelUnavailable
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    as_handed,
    attempting,
    calling,
    one_record_was_logged,
)
from core import Fence, Holding, RunLost, utc_now
from core.models import Alert, IncidentStatus
from core.stored import NewerShape
from core.telemetry import ARGUS_INCIDENT_ID, ARGUS_RUN_ID
from incident_events import (
    ChangeUndone,
    JoinedAlertOutcome,
    JoinedAlertSettled,
    StatusChanged,
)
from incident_record import (
    EndedByAPerson,
    RuleAnswer,
    Run,
    ended_by_a_person_via,
    incident_reads_over,
)
from incident_record.repository import (
    events,
    hypotheses,
    incidents,
    joined_alerts,
    runs,
    taken_actions,
)
from incident_record.repository.shapes import ALERT, RECORD_SHAPES
from mitigation_contract import (
    RESTART_SERVICE,
    REVERT_FEATURE_FLAG,
    SCALE_OUT,
    ActionProgress,
    ActionType,
    Claimed,
    FlagUndo,
    SubjectOpen,
    Undone,
    WriteTierUnreachable,
)
from opentelemetry import baggage
from orchestrator import worker
from orchestrator.giving_back import Claims
from orchestrator.joined_rules import AskAfter, WhatWasAnswered
from postgres import (
    Connections,
    DatabaseSettings,
    StoreUnavailable,
    connect_from_env,
    fence,
    translating,
)

from orchestrator_test.framework.builders import a_determined_hypothesis
from orchestrator_test.framework.observing import Observed, observing

A_GENEROUS_LEASE = timedelta(minutes=5)

# How a run a later try may finish is tried again where the case is about
# something else: the deployment's own defaults, stated.
DONT_CARE_TRYING_AGAIN = worker.TryingAgain(attempts=3, first_wait=timedelta(seconds=60))

# How a worker paces itself where the case is about something else.
DONT_CARE_RUN_SETTINGS = as_handed(worker.RunSettings)(
    run_lease_seconds=A_GENEROUS_LEASE.total_seconds(),
    run_poll_interval_seconds=2.5,
    run_attempts=3,
    run_first_retry_wait_seconds=60
)

# Who takes a run back from a worker that was paused past its lease.
THE_WORKER_THAT_TOOK_IT_BACK = "worker-that-took-it-back"

# Where the worker's own lines are logged from.
THE_WORKER = "orchestrator.worker"

# What a worker's connections are called, and so what the database refuses a
# write from when it names no run. Stated rather than imported: it is the one
# word the worker and the schema agree on.
THE_WORKERS_CONNECTIONS = "argus-worker"

# Refused because a worker wrote without saying which run it writes for.
NO_RUN_HELD = "AR002"

# Refused because the run it was written for was taken back.
A_RUN_LOST = "AR001"

# A lease already over by the time it is written: the state a worker that was
# killed mid-walk leaves behind, arranged rather than waited for.
A_LEASE_ALREADY_OVER = timedelta(seconds=-1)

# A wait before a later try, over by the time it is written, for the same reason.
A_WAIT_ALREADY_OVER = timedelta(seconds=-1)

# Shorter than the walk that holds it, which is the whole point: with no
# renewal the run is taken back part-way through, and the assertion fails for
# the reason it exists.
A_LEASE_SHORTER_THAN_THE_WALK = timedelta(milliseconds=500)

# The context an incident kept from the span its alert was received in, as the
# propagator wrote it: a trace, and the span within it.
SOME_TRACE = "4bf92f3577b34da6a3ce929d0e0e4736"
SOME_SPAN = "00f067aa0ba902b7"
SOME_TRACE_CONTEXT = {"traceparent": f"00-{SOME_TRACE}-{SOME_SPAN}-01"}

# How a worker tries again a walk a later try may finish - the model could not
# answer for now, or a newer Argus wrote a row it met: three tries, the first
# wait a minute.
SOME_TRYING_AGAIN = worker.TryingAgain(attempts=3, first_wait=timedelta(minutes=1))

# Long enough for everything between a run being requeued and its wait being
# read, and far shorter than any wait it is told apart from.
A_MOMENT_THE_TEST_TAKES = timedelta(seconds=30)

# What the walks here fail with, which no case reads.
DONT_CARE_WHAT_WENT_WRONG = "a bug in a node nobody has written yet"

# What a walk ends with where a later try may get past it.
THE_MODEL_OUT_OF_REACH = ModelUnavailable("the model could not be reached for now")

# Why whether a person ended an incident cannot be read, for no reason that would
# go away by itself.
AN_UNREADABLE_ENDING = RuntimeError("no such ending")

# How long, in seconds, a worker on a thread of its own is given to reach its walk, and
# to end once let go. Only there so that one that does neither fails its case, not the
# suite.
LONG_ENOUGH_TO_END = 10.0

# Why a walk failed, as an earlier claim kept it on the run.
SOME_REASON = "LookupError: no such rule"


@pytest.fixture
def an_incident_that_cannot_be_escalated(a_clean_database: None) -> Iterator[None]:
    """A database that refuses to mark any incident escalated, for one test."""
    with connect_from_env() as conn:
        conn.execute("ALTER TABLE incident ADD CONSTRAINT never_escalated "
                     "CHECK (status <> 'escalated')")
        conn.commit()

    try:
        yield
    finally:
        with connect_from_env() as conn:
            conn.execute("ALTER TABLE incident DROP CONSTRAINT never_escalated")
            conn.commit()


@pytest.mark.component
def test_a_queued_run_is_walked_and_settled_by_the_worker(a_clean_database: None) -> None:
    # Nobody is waiting on an answer: the alert was acknowledged minutes ago
    # and its connection is long closed. What proves the walk happened is the
    # run's own state afterwards, which is the only record anything has.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    dont_care_worker = "a-worker"
    walked: list[str] = []

    def walk_recording_what_it_was_given(incident_id: str) -> None:
        walked.append(incident_id)

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        runs.enqueue(conn, incident_id)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=walk_recording_what_it_was_given,
                    unwind=_an_unwind_recording_what_it_was_given([]),
                    **_taken_with()
                )
            ) \
            .then(all_of(
                _the_worker_reports_it_took_work(),
                _the_incident_walked_was(walked, incident_id),
                _the_run_is_done(conn, incident_id)
            ))


@pytest.mark.component
def test_a_worker_with_nothing_to_take_says_so_rather_than_walking(a_clean_database: None) -> None:
    # The idle case, which is most of Argus's life. A worker that answered the
    # same way whether or not it found work would either sleep through a queued
    # incident or spin against an empty queue.
    dont_care_worker = "a-worker"

    def walk_that_must_not_be_called(incident_id: str) -> None:
        raise AssertionError(
            f"Expected nothing to be walked with an empty queue, got "
            f"[{incident_id}]."
        )

    Scenario() \
        .when(
            lambda: worker.take_one_run(
                dont_care_worker,
                A_GENEROUS_LEASE,
                walk=walk_that_must_not_be_called,
                unwind=_an_unwind_recording_what_it_was_given([]),
                **_taken_with()
            )
        ) \
        .then(
            _the_worker_reports_it_found_nothing()
        )


@pytest.mark.component
def test_a_claim_the_database_failed_is_out_of_reach_and_the_next_is_made_on_a_new_connection(
    a_clean_database: None
) -> None:
    # Whoever repeats this sleeps off the store out of reach and nothing of the
    # driver's, so a pass made on a connection held round it - where the driver's
    # error is still the driver's - would end the worker of an outage. And one held
    # from pass to pass would be the one that is gone.
    walked: list[str] = []

    with connect_from_env() as conn:
        queued = _a_queued_incident(conn)

    Scenario() \
        .given(
            a_worker := worker.Worker(
                connections=_connections_the_first_of_them_gone(),
                walk=walked.append,
                unwind=_an_unwind_that_must_not_be_called(),
                ended_by_a_person=ended_by_a_person_via(connect_from_env),
                ask_after=_nothing_to_ask,
                holding=Holding(),
                settings=DONT_CARE_RUN_SETTINGS
            )
        ) \
        .when(
            lambda: [attempting(a_worker.take_a_run)(), a_worker.take_a_run(),
                     a_worker.take_a_run()]
        ) \
        .then(all_of(
            _the_store_was_out_of_reach_and_then_it_answered([True, False]),
            _the_incident_walked_was(walked, queued)
        ))


@pytest.mark.component
def test_a_claim_refused_for_a_lost_run_is_a_lost_run_and_no_failure(
    a_clean_database: None
) -> None:
    # The refusal is the driver's error, an ordinary failure, until it leaves the
    # block its connection is held in. A pass handed a connection held outside it
    # would raise that, and be tried again as a fault.
    Scenario() \
        .given(
            a_worker := worker.Worker(
                connections=_connections_that_claim_for_a_lost_run(),
                walk=_a_walk_that_must_not_be_called(),
                unwind=_an_unwind_that_must_not_be_called(),
                ended_by_a_person=ended_by_a_person_via(connect_from_env),
                ask_after=_nothing_to_ask,
                holding=Holding(),
                settings=DONT_CARE_RUN_SETTINGS
            )
        ) \
        .when(attempting(a_worker.take_a_run, even=RunLost)) \
        .then(an_error_was_raised(RunLost))


@pytest.mark.component
def test_a_run_whose_walk_failed_is_recorded_as_failed_with_its_reason(
    a_clean_database: None
) -> None:
    # A walk can fail for reasons that have nothing to do with the incident -
    # the model refusing, an MCP server down, a bug in a node. What must not
    # happen is that it looks like an incident still being worked: the queue is
    # the only record anything has, and a silent failure there is an incident
    # nobody knows stopped.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    dont_care_worker = "a-worker"
    what_went_wrong = "the read MCP server refused the connection"

    def walk_that_fails(dont_care_incident_id: str) -> None:
        raise RuntimeError(what_went_wrong)

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        runs.enqueue(conn, incident_id)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=walk_that_fails,
                    unwind=_an_unwind_recording_what_it_was_given([]),
                    **_taken_with()
                )
            ) \
            .then(all_of(
                _the_run_is_failed(conn, incident_id, what_went_wrong),
                _the_incident_was_not_called_resolved(conn, incident_id)
            ))


@pytest.mark.component
def test_an_incident_whose_walk_failed_is_escalated_rather_than_left_mid_walk(
    a_clean_database: None
) -> None:
    # The run is not the incident. Its neighbour above asserts the queue
    # records the failure, which it does - and a person reading the incident
    # sees none of that: the walk set `mitigating` on the way in, raised, and
    # left it there. Nothing re-claims a failed run, so the status is not a
    # phase the incident is passing through. It is where the incident stays.
    #
    # `escalated` because that is what the walk means by "a human is needed and
    # Argus has no move left", and an exception nobody planned for is the
    # clearest case of it. What is wrong with `mitigating` is not that it is
    # untidy: it says Argus is acting, so the page offers no reason to look, and
    # the one incident that needs a person is the one that does not ask for one.
    #
    # Staged at `mitigating` rather than at whatever `create` leaves behind,
    # because that is the status the two observed failures stranded - a walk
    # that had taken an action and was in its verification wait when
    # the read it was waiting on raised.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    dont_care_worker = "a-worker"
    # A bare exception from the walk seam, and deliberately not a failure of
    # anything the walk does. A read that times out inside the verification
    # window is the failure that prompted this, and it is going to stop being
    # unhandled - so a test resting on it would be a test the next change
    # rewrites. What this asserts is the backstop: whatever goes unhandled,
    # wherever, the incident does not stay mid-walk.
    something_nobody_planned_for = "a bug in a node nobody has written yet"

    def walk_that_fails(dont_care_incident_id: str) -> None:
        raise RuntimeError(something_nobody_planned_for)

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        incidents.transition(conn, incident_id, IncidentStatus.MITIGATING, at=utc_now())
        runs.enqueue(conn, incident_id)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=walk_that_fails,
                    unwind=_an_unwind_recording_what_it_was_given([]),
                    **_taken_with()
                )
            ) \
            .then(all_of(
                _the_run_is_failed(conn, incident_id,
                                   something_nobody_planned_for),
                _the_incident_is(conn, incident_id, IncidentStatus.ESCALATED)
            ))


@pytest.mark.component
def test_an_incident_a_failed_walk_escalated_ends_when_its_account_says(
    a_clean_database: None
) -> None:
    # The row's end and the line saying the walk stopped are one instant: the
    # database's own clock dated the end before the line that announced it.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    dont_care_worker = "a-worker"

    def walk_that_fails(dont_care_incident_id: str) -> None:
        raise RuntimeError("dont care")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        incidents.transition(conn, incident_id, IncidentStatus.MITIGATING, at=utc_now())
        runs.enqueue(conn, incident_id)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=walk_that_fails,
                    unwind=_an_unwind_recording_what_it_was_given([]),
                    **_taken_with()
                )
            ) \
            .then(
                _it_ended_when_the_account_says_it_was(conn, incident_id,
                                                       IncidentStatus.ESCALATED)
            )


@pytest.mark.component
def test_a_run_that_failed_has_its_changes_put_back(a_clean_database: None) -> None:
    # Failed before the walk reached an ending: a change it made may be
    # standing for a reason nobody will now finish judging - a flag reverted,
    # its verification never read. A run that ends there having only written
    # "failed" in the queue leaves production altered, and the walk is not
    # coming back to tidy up, because the run it would have tidied up in is the
    # one that died.
    #
    # Unwinding is what the process does with an incident that ended without
    # finishing, and a run that failed before an ending ended without
    # finishing. That it is already the answer for a withdrawn incident is not
    # a reason to give a different one here: the world is in the same state
    # either way, and `unwind_incident` is written to be safe over an incident
    # that had already tidied up after itself.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    dont_care_worker = "a-worker"
    what_went_wrong = "a bug in a node nobody has written yet"
    unwound: list[str] = []

    def walk_that_fails(dont_care_incident_id: str) -> None:
        raise RuntimeError(what_went_wrong)

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        runs.enqueue(conn, incident_id)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=walk_that_fails,
                    unwind=_an_unwind_recording_what_it_was_given(unwound),
                    **_taken_with()
                )
            ) \
            .then(all_of(
                _the_incident_unwound_was(unwound, incident_id),
                _the_run_is_failed(conn, incident_id, what_went_wrong)
            ))


@pytest.mark.component
def test_an_unwind_that_fails_after_a_failed_run_still_records_the_failure(
    a_clean_database: None
) -> None:
    # Two failures in a row, and the second must not eat the first. The queue
    # is the only record anything has that this incident stopped; if putting
    # the changes back throws and takes the whole handler with it, the run
    # stays claimed until its lease expires and the reason it failed is never
    # written down anywhere.
    #
    # The reason recorded is the walk's, not the unwind's. What a human needs
    # to know is why the incident stopped being worked - that tidying up
    # afterwards also went wrong is a second fact, and it belongs in the log
    # rather than in place of the first.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    dont_care_worker = "a-worker"
    what_went_wrong = "a bug in a node nobody has written yet"

    def walk_that_fails(dont_care_incident_id: str) -> None:
        raise RuntimeError(what_went_wrong)

    def unwind_that_fails(dont_care_incident_id: str) -> None:
        raise RuntimeError("the flag provider could not be reached either")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        runs.enqueue(conn, incident_id)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=walk_that_fails,
                    unwind=unwind_that_fails,
                    **_taken_with()
                )
            ) \
            .then(
                _the_run_is_failed(conn, incident_id, what_went_wrong)
            )


@pytest.mark.component
def test_a_run_whose_incident_was_withdrawn_is_never_walked(a_clean_database: None) -> None:
    # Withdrawn before anybody took it: a person has it in hand, and a walk of
    # it would only stop at its first node.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    dont_care_worker = "a-worker"
    walked: list[str] = []

    def walk_recording_what_it_was_given(incident_id: str) -> None:
        walked.append(incident_id)

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        runs.enqueue(conn, incident_id)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                calling(lambda: _withdrawn_by_a_person(incident_id))
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=walk_recording_what_it_was_given,
                    unwind=_an_unwind_recording_what_it_was_given([]),
                    **_taken_with()
                )
            ) \
            .then(all_of(
                _the_worker_reports_it_took_work(),
                _nothing_was_walked(walked),
                _the_run_is_done(conn, incident_id)
            ))


@pytest.mark.component
def test_a_withdrawn_incident_has_its_changes_put_back(a_clean_database: None) -> None:
    # The other half of stopping. A walk halted mid-flight has left production
    # in a state it chose for a reason that no longer applies, and the run is
    # not finished until that is put back.
    dont_care_alert = Alert(service="buki-service", alert_name="HighErrorRate")
    dont_care_worker = "a-worker"
    unwound: list[str] = []

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        runs.enqueue(conn, incident_id)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                calling(lambda: _withdrawn_by_a_person(incident_id))
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=_a_walk_that_must_not_be_called(),
                    unwind=_an_unwind_recording_what_it_was_given(unwound),
                    **_taken_with()
                )
            ) \
            .then(
                _the_incident_unwound_was(unwound, incident_id)
            )


@pytest.mark.component
def test_an_incident_withdrawn_while_it_was_walked_is_unwound_afterwards(
    a_clean_database: None
) -> None:
    # The ordinary case, and the reason the question is asked twice: the walk
    # was live when it was claimed and stopped somewhere in the middle, so
    # nothing before it started could have known.
    dont_care_alert = Alert(service="muki-service", alert_name="HighErrorRate")
    dont_care_worker = "a-worker"
    unwound: list[str] = []

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        runs.enqueue(conn, incident_id)

        def walk_that_is_withdrawn_partway(withdrawn_id: str) -> None:
            _withdrawn_by_a_person(withdrawn_id)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=walk_that_is_withdrawn_partway,
                    unwind=_an_unwind_recording_what_it_was_given(unwound),
                    **_taken_with()
                )
            ) \
            .then(all_of(
                _the_incident_unwound_was(unwound, incident_id),
                _the_run_is_done(conn, incident_id)
            ))


@pytest.mark.component
def test_a_withdrawn_incident_whose_walk_then_failed_is_not_announced_escalated(
    a_clean_database: None
) -> None:
    # Withdrawn partway, and the walk raised on its way out. The person who
    # withdrew it has it in hand, so the row stays withdrawn - and the account
    # must not tell everyone watching that it was escalated to somebody.
    dont_care_alert = Alert(service="tuki-service", alert_name="HighErrorRate")
    dont_care_worker = "a-worker"

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        runs.enqueue(conn, incident_id)

        def walk_that_is_withdrawn_and_then_fails(withdrawn_id: str) -> None:
            _withdrawn_by_a_person(withdrawn_id)
            raise RuntimeError(DONT_CARE_WHAT_WENT_WRONG)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=walk_that_is_withdrawn_and_then_fails,
                    unwind=_an_unwind_recording_what_it_was_given([]),
                    **_taken_with()
                )
            ) \
            .then(
                _the_account_never_said_it_was(conn, incident_id, IncidentStatus.ESCALATED)
            )


@pytest.mark.component
def test_a_run_whose_incident_was_resolved_before_it_was_claimed_is_walked(
    a_clean_database: None
) -> None:
    # Resolved while it was still queued. Unlike a withdrawal, the person is
    # owed a write-up, and the walk is what writes one - so it is walked, and
    # it goes straight to remembering and the postmortem.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    dont_care_worker = "a-worker"
    walked: list[str] = []
    unwound: list[str] = []

    def walk_recording_what_it_was_given(incident_id: str) -> None:
        walked.append(incident_id)

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        runs.enqueue(conn, incident_id)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                calling(lambda: _resolved_by_a_person(incident_id))
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=walk_recording_what_it_was_given,
                    unwind=_an_unwind_recording_what_it_was_given(unwound),
                    **_taken_with()
                )
            ) \
            .then(all_of(
                _the_incident_walked_was(walked, incident_id),
                _nothing_was_unwound(unwound),
                _the_run_is_done(conn, incident_id)
            ))


@pytest.mark.component
def test_an_incident_resolved_while_it_was_walked_is_not_unwound(
    a_clean_database: None
) -> None:
    # The person who reported it over has the world as it is. Putting Argus's
    # changes back behind them would be Argus second-guessing the one report it
    # does not test.
    dont_care_alert = Alert(service="muki-service", alert_name="HighErrorRate")
    dont_care_worker = "a-worker"
    unwound: list[str] = []

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        runs.enqueue(conn, incident_id)

        def walk_that_is_resolved_partway(resolved_id: str) -> None:
            _resolved_by_a_person(resolved_id)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=walk_that_is_resolved_partway,
                    unwind=_an_unwind_recording_what_it_was_given(unwound),
                    **_taken_with()
                )
            ) \
            .then(all_of(
                _nothing_was_unwound(unwound),
                _the_run_is_done(conn, incident_id)
            ))


@pytest.mark.component
def test_a_resolved_incident_whose_walk_then_failed_is_not_unwound(
    a_clean_database: None
) -> None:
    # The one place a resolution could undo what it promised to leave alone: a
    # failed run is unwound, and a write-up that raised after the person
    # reported the incident over is a failed run. The run is still recorded as
    # failed, and the incident stays as the person left it.
    dont_care_alert = Alert(service="tuki-service", alert_name="HighErrorRate")
    dont_care_worker = "a-worker"
    what_went_wrong = "the postmortem's model refused"
    unwound: list[str] = []

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        runs.enqueue(conn, incident_id)

        def walk_that_is_resolved_and_then_fails(resolved_id: str) -> None:
            _resolved_by_a_person(resolved_id)
            raise RuntimeError(what_went_wrong)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=walk_that_is_resolved_and_then_fails,
                    unwind=_an_unwind_recording_what_it_was_given(unwound),
                    **_taken_with()
                )
            ) \
            .then(all_of(
                _nothing_was_unwound(unwound),
                _the_run_is_failed(conn, incident_id, what_went_wrong),
                _the_incident_is(conn, incident_id, IncidentStatus.RESOLVED)
            ))


@pytest.mark.component
@pytest.mark.parametrize("ending", [IncidentStatus.MITIGATED, IncidentStatus.ESCALATED,
                                    IncidentStatus.RECOMMENDED, IncidentStatus.DISPROVEN])
def test_an_incident_its_walk_had_ended_is_left_as_the_walk_left_it_when_the_run_fails(
    ending: IncidentStatus, a_clean_database: None
) -> None:
    # The walk reached its ending and then failed in what comes after it - the
    # write-up above all. Escalating there would call a mitigated incident one a
    # person must take over, and putting the changes back would undo the fix the
    # walk confirmed. The incident stays as the walk left it, and only the run
    # says something went wrong.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    dont_care_worker = "a-worker"
    what_went_wrong = "the request did not match the recording"
    unwound: list[str] = []

    def walk_that_fails(dont_care_incident_id: str) -> None:
        raise RuntimeError(what_went_wrong)

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        incidents.transition(conn, incident_id, ending, at=utc_now())
        runs.enqueue(conn, incident_id)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=walk_that_fails,
                    unwind=_an_unwind_recording_what_it_was_given(unwound),
                    **_taken_with()
                )
            ) \
            .then(all_of(
                _the_run_is_failed(conn, incident_id, what_went_wrong),
                _the_incident_is(conn, incident_id, ending),
                _nothing_was_put_back(unwound),
                _the_account_never_said_it_was(conn, incident_id, IncidentStatus.ESCALATED)
            ))


@pytest.mark.component
@pytest.mark.parametrize("where", [IncidentStatus.MITIGATING, IncidentStatus.MITIGATED])
def test_a_walk_the_model_could_not_answer_for_now_is_requeued_to_try_again(
    where: IncidentStatus, a_clean_database: None
) -> None:
    # The model was overloaded, rate limited or out of reach when the walk
    # asked it - mid-mitigation, or in the write-up after the walk had
    # mitigated the incident. Nothing about the incident is wrong, and a minute
    # later the same question gets an answer. So the run goes back in line to
    # go on from where it stopped: the incident as it was, nothing put back,
    # and the walk's claims left for the walk that resumes to answer.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    dont_care_worker = "a-worker"
    unwound: list[str] = []

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        incidents.transition(conn, incident_id, where, at=utc_now())
        runs.enqueue(conn, incident_id)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=_a_walk_that_claims_an_action_and_fails(
                        failing_with=ModelUnavailable("the model could not be reached for now")
                    ),
                    unwind=_an_unwind_recording_what_it_was_given(unwound),
                    **_taken_with(trying_again=SOME_TRYING_AGAIN)
                )
            ) \
            .then(all_of(
                _the_run_waits_to_be_tried_again(conn, incident_id, retries=1),
                _the_incident_is(conn, incident_id, where),
                _nothing_was_put_back(unwound),
                _its_actions_are_seen_as(incident_id, [ActionProgress.CLAIMED])
            ))


@pytest.mark.component
@pytest.mark.parametrize(("retries_before", "last_try"),
                         [(0, False), (SOME_TRYING_AGAIN.attempts - 1, True)],
                         ids=["tries-left", "last-try"])
def test_a_walk_is_told_whether_it_is_its_run_s_last_try(
    retries_before: int, *, last_try: bool, a_clean_database: None
) -> None:
    # Asked by the write-up, through the process's holding: on the last try a
    # model out of reach ends the write-up, since no later try will write it.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    dont_care_worker = "a-worker"
    holding = Holding()
    told: list[bool] = []

    def walk_asking_whether_it_is_the_last(dont_care_incident_id: str) -> None:
        told.append(holding.on_its_last_try())

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        runs.enqueue(conn, incident_id)
        _requeued_before(conn, incident_id, retries_before)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=walk_asking_whether_it_is_the_last,
                    unwind=_an_unwind_recording_what_it_was_given([]),
                    **_taken_with(trying_again=SOME_TRYING_AGAIN, holding=holding)
                )
            ) \
            .then(
                lambda _: _told_in_turn(told, [last_try])
            )


@pytest.mark.component
@pytest.mark.parametrize("retries_before", [0, 1])
def test_a_run_requeued_waits_longer_each_time(
    retries_before: int, a_clean_database: None
) -> None:
    # A minute, then five: an outage that outlasted one wait is one a second
    # wait of the same length is likelier to land inside than past.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    dont_care_worker = "a-worker"

    def walk_the_model_could_not_answer(dont_care_incident_id: str) -> None:
        raise ModelUnavailable("the model could not be reached for now")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        runs.enqueue(conn, incident_id)
        _requeued_before(conn, incident_id, retries_before)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=walk_the_model_could_not_answer,
                    unwind=_an_unwind_recording_what_it_was_given([]),
                    **_taken_with(trying_again=SOME_TRYING_AGAIN)
                )
            ) \
            .then(
                _the_run_waits_about(conn, incident_id,
                                     SOME_TRYING_AGAIN.first_wait * 5 ** retries_before)
            )


@pytest.mark.component
def test_a_walk_the_model_could_not_answer_on_its_last_try_fails(a_clean_database: None) -> None:
    # Every try spent, and the model still out of reach: the run fails, as any
    # other failure does - and the incident the walk had mitigated stays so.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    dont_care_worker = "a-worker"
    what_went_wrong = "the model could not be reached for now"
    unwound: list[str] = []

    def walk_the_model_could_not_answer(dont_care_incident_id: str) -> None:
        raise ModelUnavailable(what_went_wrong)

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        incidents.transition(conn, incident_id, IncidentStatus.MITIGATED, at=utc_now())
        runs.enqueue(conn, incident_id)
        _requeued_before(conn, incident_id, SOME_TRYING_AGAIN.attempts - 1)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=walk_the_model_could_not_answer,
                    unwind=_an_unwind_recording_what_it_was_given(unwound),
                    **_taken_with(trying_again=SOME_TRYING_AGAIN)
                )
            ) \
            .then(all_of(
                _the_run_is_failed(conn, incident_id, what_went_wrong),
                _the_incident_is(conn, incident_id, IncidentStatus.MITIGATED),
                _nothing_was_put_back(unwound)
            ))


@pytest.mark.component
def test_a_walk_the_model_could_not_answer_on_its_last_try_mid_walk_is_escalated_and_put_back(
    a_clean_database: None
) -> None:
    # Every try spent before the walk reached an ending: the run fails as any
    # other failure there does - escalated, and its changes put back - with the
    # model's being out of reach as the reason.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    dont_care_worker = "a-worker"
    what_went_wrong = "the model could not be reached for now"
    unwound: list[str] = []

    def walk_the_model_could_not_answer(dont_care_incident_id: str) -> None:
        raise ModelUnavailable(what_went_wrong)

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        incidents.transition(conn, incident_id, IncidentStatus.MITIGATING, at=utc_now())
        runs.enqueue(conn, incident_id)
        _requeued_before(conn, incident_id, SOME_TRYING_AGAIN.attempts - 1)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=walk_the_model_could_not_answer,
                    unwind=_an_unwind_recording_what_it_was_given(unwound),
                    **_taken_with(trying_again=SOME_TRYING_AGAIN)
                )
            ) \
            .then(all_of(
                _the_run_is_failed(conn, incident_id, what_went_wrong),
                _the_incident_is(conn, incident_id, IncidentStatus.ESCALATED),
                _the_incident_unwound_was(unwound, incident_id)
            ))


@pytest.mark.component
def test_an_incident_nobody_can_read_fails_its_own_run_and_not_the_worker(
    a_clean_database: None
) -> None:
    # Raised out of the worker, it ended the process with the run still
    # claimed - and so the next worker, once the lease ran out, and the one
    # after that. Where the incident stands is still known, so it is handed to
    # a person and its changes are put back, as after any other failed walk.
    dont_care_worker = "a-worker"
    unwound: list[str] = []

    with connect_from_env() as conn:
        incident_id = _an_incident_mid_walk(conn)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                calling(lambda: _its_alert_cannot_be_read(conn, incident_id))
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=_a_walk_reading_its_incident(),
                    unwind=_an_unwind_recording_what_it_was_given(unwound),
                    **_taken_with(trying_again=SOME_TRYING_AGAIN)
                )
            ) \
            .then(all_of(
                _the_worker_reports_it_took_work(),
                _the_run_is_failed(conn, incident_id, "ValidationError"),
                _it_stands_at(conn, incident_id, IncidentStatus.ESCALATED),
                _the_incident_unwound_was(unwound, incident_id)
            ))


@pytest.mark.component
def test_an_incident_a_newer_argus_wrote_is_requeued_for_a_worker_that_knows_it(
    a_clean_database: None
) -> None:
    # Half-way through an upgrade, workers of both releases claim runs. The
    # older one cannot read what the newer one wrote, and nothing about the
    # incident is wrong: the run goes back in line, the incident as it was.
    dont_care_worker = "a-worker"
    unwound: list[str] = []

    with connect_from_env() as conn:
        incident_id = _an_incident_mid_walk(conn)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                calling(lambda: _its_alert_was_written_by_a_newer_argus(conn, incident_id))
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=_a_walk_reading_its_incident(),
                    unwind=_an_unwind_recording_what_it_was_given(unwound),
                    **_taken_with(trying_again=SOME_TRYING_AGAIN)
                )
            ) \
            .then(all_of(
                _the_worker_reports_it_took_work(),
                _the_run_waits_to_be_tried_again(conn, incident_id, retries=1),
                _it_stands_at(conn, incident_id, IncidentStatus.MITIGATING),
                _nothing_was_put_back(unwound)
            ))


@pytest.mark.component
def test_an_incident_a_newer_argus_wrote_goes_to_a_person_once_its_tries_are_spent(
    a_clean_database: None
) -> None:
    # No worker that knows it came: the upgrade was undone, perhaps. Requeued
    # again and again, the incident would wait for ever with nobody told.
    dont_care_worker = "a-worker"
    unwound: list[str] = []

    with connect_from_env() as conn:
        incident_id = _an_incident_mid_walk(conn)
        _requeued_before(conn, incident_id, SOME_TRYING_AGAIN.attempts - 1)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                calling(lambda: _its_alert_was_written_by_a_newer_argus(conn, incident_id))
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=_a_walk_reading_its_incident(),
                    unwind=_an_unwind_recording_what_it_was_given(unwound),
                    **_taken_with(trying_again=SOME_TRYING_AGAIN)
                )
            ) \
            .then(all_of(
                _the_run_is_failed(conn, incident_id, "NewerShape"),
                _it_stands_at(conn, incident_id, IncidentStatus.ESCALATED),
                _the_incident_unwound_was(unwound, incident_id)
            ))


@pytest.mark.component
def test_a_withdrawn_incident_whose_alert_cannot_be_read_still_has_its_changes_put_back(
    a_clean_database: None
) -> None:
    # Whether it was withdrawn and what it changed are both known without its
    # alert, and what it changed is still standing in production.
    dont_care_worker = "a-worker"
    unwound: list[str] = []

    with connect_from_env() as conn:
        incident_id = _an_incident_mid_walk(conn)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                calling(lambda: _withdrawn_by_a_person(incident_id)),
                calling(lambda: _its_alert_cannot_be_read(conn, incident_id))
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=_a_walk_that_must_not_be_called(),
                    unwind=_an_unwind_recording_what_it_was_given(unwound),
                    **_taken_with(trying_again=SOME_TRYING_AGAIN)
                )
            ) \
            .then(all_of(
                _the_incident_unwound_was(unwound, incident_id),
                _the_run_is_done(conn, incident_id)
            ))


@pytest.mark.component
def test_a_failed_run_whose_ending_cannot_be_read_is_not_unwound(
    a_clean_database: None
) -> None:
    # The database went away with the walk. Unwinding blind could undo the
    # mitigations of an incident a person resolved, which is the error a
    # resolution exists to prevent; leaving a change in place is the one of the
    # two a person can put right.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    dont_care_worker = "a-worker"
    what_went_wrong = "the database went away"
    unwound: list[str] = []

    def walk_that_fails(dont_care_incident_id: str) -> None:
        raise RuntimeError(what_went_wrong)

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        runs.enqueue(conn, incident_id)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=walk_that_fails,
                    unwind=_an_unwind_recording_what_it_was_given(unwound),
                    **_taken_with(ended_by_a_person=_readable_only_before_the_walk())
                )
            ) \
            .then(all_of(
                _nothing_was_unwound(unwound),
                _the_run_is_failed(conn, incident_id, what_went_wrong)
            ))


@pytest.mark.component
def test_a_failed_run_whose_incident_cannot_be_read_is_escalated_and_not_unwound(
    a_clean_database: None
) -> None:
    # The database could not say how the incident stood once the walk failed.
    # Putting back blind could undo the fix of an incident the walk had
    # mitigated; leaving a change in place is the one of the two a person can
    # put right. Whether to escalate is the statement's to decide, not the
    # read's, so a walk that stopped mid-way is still handed to a person rather
    # than left reading as work in progress.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    dont_care_worker = "a-worker"
    what_went_wrong = "a bug in a node nobody has written yet"
    unwound: list[str] = []

    def walk_that_fails(dont_care_incident_id: str) -> None:
        raise RuntimeError(what_went_wrong)

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        incidents.transition(conn, incident_id, IncidentStatus.MITIGATING, at=utc_now())
        runs.enqueue(conn, incident_id)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=walk_that_fails,
                    unwind=_an_unwind_recording_what_it_was_given(unwound),
                    **_taken_with(connections=_connections_refused_once_a_failure_is_recorded(
                        ConnectionError("the database went away")
                    ))
                )
            ) \
            .then(all_of(
                _nothing_was_put_back(unwound),
                _the_run_is_failed(conn, incident_id, what_went_wrong),
                _the_incident_is(conn, incident_id, IncidentStatus.ESCALATED)
            ))


@pytest.mark.component
def test_a_claim_a_failed_walk_left_open_is_settled_as_unknown(a_clean_database: None) -> None:
    # A failed run is never taken again, so no walk will answer a claim it left
    # open - and left as a claim, it reads as an action still in flight for
    # good. Settled with the run, so a connection of its own sees it.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    dont_care_worker = "a-worker"

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        runs.enqueue(conn, incident_id)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=_a_walk_that_claims_an_action_and_fails(),
                    unwind=_an_unwind_recording_what_it_was_given([]),
                    **_taken_with()
                )
            ) \
            .then(
                _its_actions_are_seen_as(incident_id, [ActionProgress.UNKNOWN])
            )


@pytest.mark.component
def test_an_escalation_whose_line_cannot_be_written_costs_the_failed_run_nothing(
    a_clean_database: None
) -> None:
    # The run's failure, its incident's escalation and the claims it left open are
    # one write, and the line telling of it is written among them: refused, it
    # is the one thing missing. A transaction it took down would leave the
    # run to be walked again for good, with nobody told why.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    dont_care_worker = "a-worker"

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        runs.enqueue(conn, incident_id)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=_a_walk_that_claims_an_action_and_fails(),
                    unwind=_an_unwind_recording_what_it_was_given([]),
                    **_taken_with(connections=_connections_no_line_can_be_written_on())
                )
            ) \
            .then(all_of(
                _the_run_is_failed(conn, incident_id, reason=RuntimeError.__name__),
                _the_incident_is(conn, incident_id, IncidentStatus.ESCALATED),
                _its_actions_are_seen_as(incident_id, [ActionProgress.UNKNOWN])
            ))


@pytest.mark.component
def test_an_escalation_that_cannot_be_written_costs_the_failed_run_nothing(
    an_incident_that_cannot_be_escalated: None
) -> None:
    # The escalation itself refused, where the case above refuses only the line that
    # tells of it. The run is still failed, with its reason, and the claim it left
    # open is still settled.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    dont_care_worker = "a-worker"

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        runs.enqueue(conn, incident_id)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=_a_walk_that_claims_an_action_and_fails(),
                    unwind=_an_unwind_recording_what_it_was_given([]),
                    **_taken_with()
                )
            ) \
            .then(all_of(
                _the_run_is_failed(conn, incident_id, reason=RuntimeError.__name__),
                _its_actions_are_seen_as(incident_id, [ActionProgress.UNKNOWN])
            ))


@pytest.mark.component
def test_a_dead_workers_claim_on_an_incident_withdrawn_meanwhile_is_settled_as_unknown(
    a_clean_database: None
) -> None:
    # The run taken back from a dead worker, and found withdrawn: unwound,
    # never walked, and finished - so nothing will ever answer the claim the
    # dead worker left open.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    the_worker_that_stopped = "worker-that-was-killed-mid-walk"
    the_worker_that_came_after = "worker-that-started-next"
    unwound: list[str] = []

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        runs.enqueue(conn, incident_id)
        runs.claim(conn, the_worker_that_stopped, A_LEASE_ALREADY_OVER)
        _an_action_claimed_on(conn, incident_id)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                calling(lambda: _withdrawn_by_a_person(incident_id))
            ) \
            .when(
                lambda: worker.take_one_run(
                    the_worker_that_came_after,
                    A_GENEROUS_LEASE,
                    walk=_a_walk_that_must_not_be_called(),
                    unwind=_an_unwind_recording_what_it_was_given(unwound),
                    **_taken_with()
                )
            ) \
            .then(all_of(
                _the_incident_unwound_was(unwound, incident_id),
                _its_actions_are_seen_as(incident_id, [ActionProgress.UNKNOWN])
            ))


@pytest.mark.component
def test_a_run_abandoned_mid_walk_is_taken_up_for_the_same_incident(a_clean_database: None) -> None:
    # The failure this exists to prevent is not "the run is lost" but "the run
    # is done twice": an incident picked up as a new one would investigate a
    # fault already investigated and mitigate one already mitigated. So what is
    # asserted is that the second worker walks the *same* incident, and that
    # nothing new was created for it to walk.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    the_worker_that_stopped = "worker-that-was-killed-mid-walk"
    the_worker_that_came_after = "worker-that-started-next"
    walked: list[str] = []

    def walk_recording_what_it_was_given(incident_id: str) -> None:
        walked.append(incident_id)

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        runs.enqueue(conn, incident_id)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                runs.claim(conn, the_worker_that_stopped, A_LEASE_ALREADY_OVER),
                calling(conn.commit)
            ) \
            .when(
                lambda: worker.take_one_run(
                    the_worker_that_came_after,
                    A_GENEROUS_LEASE,
                    walk=walk_recording_what_it_was_given,
                    unwind=_an_unwind_that_must_not_be_called(),
                    **_taken_with()
                )
            ) \
            .then(all_of(
                _the_incident_walked_was(walked, incident_id),
                _only_one_incident_exists(conn),
                _only_one_run_exists(conn)
            ))


@pytest.mark.component
def test_a_run_taken_back_says_so_in_the_log(
    a_clean_database: None, caplog: pytest.LogCaptureFixture
) -> None:
    # A worker killed outright writes nothing, so its end is nowhere in the log
    # unless the claim that finds its run says it.
    dont_care_worker = "a-worker"

    with connect_from_env() as conn:
        Scenario() \
            .given(
                incident_id := _a_queued_incident(conn),
                calling(lambda: _taken_back(conn, incident_id, times=1))
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=lambda dont_care_incident_id: None,
                    unwind=_an_unwind_that_must_not_be_called(),
                    **_taken_with()
                )
            ) \
            .then(
                one_record_was_logged(caplog, THE_WORKER, logging.WARNING, A_RUN_TAKEN_BACK,
                                      values={"taken_back": 1})
            )


@pytest.mark.component
def test_a_run_claimed_for_the_first_time_is_not_logged_as_taken_back(
    a_clean_database: None, caplog: pytest.LogCaptureFixture
) -> None:
    dont_care_worker = "a-worker"

    with connect_from_env() as conn:
        Scenario() \
            .given(
                _a_queued_incident(conn)
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=lambda dont_care_incident_id: None,
                    unwind=_an_unwind_that_must_not_be_called(),
                    **_taken_with()
                )
            ) \
            .then(
                _it_was_never_logged(caplog, A_RUN_TAKEN_BACK)
            )


@pytest.mark.component
def test_an_incident_whose_run_was_taken_back_twice_is_put_back_and_not_walked_again(
    a_clean_database: None
) -> None:
    # The walk may be what stops the worker, or how it ended what cannot be
    # written. Walked again without end, it would pay for the same step each time
    # and use up every restart the worker is given, for every other incident too.
    dont_care_worker = "a-worker"
    walked: list[str] = []
    unwound: list[str] = []

    with connect_from_env() as conn:
        Scenario() \
            .given(
                incident_id := _a_queued_incident(conn),
                calling(lambda: _taken_back(conn, incident_id, times=2))
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=walked.append,
                    unwind=unwound.append,
                    **_taken_with()
                )
            ) \
            .then(all_of(
                _it_was_not_walked(walked),
                _the_incident_unwound_was(unwound, incident_id),
                _the_run_is_failed(conn, incident_id, NOT_WALKED_AGAIN.format(times=2)),
                _the_incident_is(conn, incident_id, IncidentStatus.ESCALATED),
                _it_was_escalated_saying(conn, incident_id, NOT_WALKED_AGAIN.format(times=2))
            ))


@pytest.mark.component
@pytest.mark.parametrize("times", [3, 5])
def test_an_incident_whose_run_was_taken_back_three_times_or_more_is_left_as_it_stands_and_said(
    times: int, a_clean_database: None
) -> None:
    # By then the putting back may be what stops the worker. Nothing comes later
    # to put the change back, so it is said, and holds its subject until a person
    # ends the incident. Five, because a settling refused leaves a run taken back
    # more often than any limit, and it is not walked for that.
    dont_care_worker = "a-worker"
    walked: list[str] = []
    unwound: list[str] = []

    with connect_from_env() as conn:
        Scenario() \
            .given(
                incident_id := _a_queued_incident(conn),
                calling(lambda: _a_flag_was_changed_for(incident_id)),
                calling(lambda: _taken_back(conn, incident_id, times=times))
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=walked.append,
                    unwind=unwound.append,
                    **_taken_with()
                )
            ) \
            .then(all_of(
                _it_was_not_walked(walked),
                _nothing_was_put_back(unwound),
                _its_changes_are_said_and_kept_as(conn, incident_id, [Undone.NOT_ESTABLISHED]),
                _a_later_claim_on(REVERT_FEATURE_FLAG, SOME_FLAG, is_refused_for=incident_id),
                _the_run_is_failed(conn, incident_id, NOTHING_PUT_BACK.format(times=times)),
                _the_incident_is(conn, incident_id, IncidentStatus.ESCALATED),
                _it_was_escalated_saying(conn, incident_id,
                                         NOTHING_PUT_BACK.format(times=times))
            ))


@pytest.mark.component
def test_a_run_requeued_twice_by_its_own_claims_is_walked(
    a_clean_database: None
) -> None:
    # A model out of reach is no worker stopping: the tries an outage is owed and
    # the claims a run may lose are two counts.
    dont_care_worker = "a-worker"
    walked: list[str] = []

    with connect_from_env() as conn:
        Scenario() \
            .given(
                incident_id := _a_queued_incident(conn),
                calling(lambda: _requeued_by_its_own_claims(conn, times=2))
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=walked.append,
                    unwind=_an_unwind_that_must_not_be_called(),
                    **_taken_with()
                )
            ) \
            .then(all_of(
                _the_incident_walked_was(walked, incident_id),
                _the_run_is_done(conn, incident_id)
            ))


@pytest.mark.component
def test_an_incident_whose_run_was_given_back_twice_is_walked(a_clean_database: None) -> None:
    # Two redeployments within one incident's walk. Counted as two workers that died,
    # they would hand it to a person with nothing wrong with its walk.
    dont_care_worker = "a-worker"
    walked: list[str] = []

    with connect_from_env() as conn:
        Scenario() \
            .given(
                incident_id := _a_queued_incident(conn),
                calling(lambda: _given_back(conn, times=2))
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=walked.append,
                    unwind=_an_unwind_that_must_not_be_called(),
                    **_taken_with()
                )
            ) \
            .then(all_of(
                _the_incident_walked_was(walked, incident_id),
                _the_run_is_done(conn, incident_id),
                _the_account_never_said_it_was(conn, incident_id, IncidentStatus.ESCALATED)
            ))


@pytest.mark.component
def test_a_run_given_back_with_a_failure_on_it_is_put_back_and_not_walked(
    a_clean_database: None
) -> None:
    # Its worker was told to stop while putting back what the walk changed.
    dont_care_worker = "a-worker"
    unwound: list[str] = []

    with connect_from_env() as conn:
        Scenario() \
            .given(
                incident_id := _a_queued_incident(conn),
                calling(lambda: _given_back(conn, times=1, holding=SOME_REASON))
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=_a_walk_that_must_not_be_called(),
                    unwind=unwound.append,
                    **_taken_with()
                )
            ) \
            .then(all_of(
                _the_incident_unwound_was(unwound, incident_id),
                _the_run_failed_saying(conn, incident_id, SOME_REASON)
            ))


@pytest.mark.component
def test_a_worker_told_to_stop_in_the_middle_of_a_walk_has_its_run_taken_at_once(
    a_clean_database: None
) -> None:
    # Its walk is not stopped: it may be waiting for a model's answer. So it goes on
    # while the next worker walks the same incident, and what it does once it has its
    # answer is refused - here that it finished, which would settle the next one's run.
    walked: list[str] = []
    found: list[tuple[str | None, int]] = []

    with connect_from_env() as conn, _a_worker_held_in_its_walk() as (stopping, its_end):
        def walk_once_the_first_was_let_go(incident_id: str) -> None:
            walked.append(incident_id)
            its_end()
            run = runs.get_run_for_incident(conn, incident_id)
            assert run is not None
            found.append((run.state, run.epoch))
            conn.rollback()

        Scenario() \
            .given(
                incident_id := _the_incident_of_the_only_run(conn),
                calling(stopping.stop)
            ) \
            .when(
                _a_worker(walk=walk_once_the_first_was_let_go).take_a_run
            ) \
            .then(all_of(
                _the_worker_reports_it_took_work(),
                _the_incident_walked_was(walked, incident_id),
                _the_second_claim_was_walking_it_still(found),
                _the_run_is_done(conn, incident_id)
            ))


@pytest.mark.component
def test_a_worker_told_to_stop_takes_no_other_run(a_clean_database: None) -> None:
    # A run it took after giving one back would wait for its lease with nobody
    # walking it.
    with connect_from_env() as conn:
        Scenario() \
            .given(
                a_worker := _a_worker(walk=_a_walk_that_must_not_be_called()),
                incident_id := _a_queued_incident(conn),
                calling(a_worker.stop)
            ) \
            .when(
                a_worker.take_a_run
            ) \
            .then(all_of(
                _the_worker_reports_it_found_nothing(),
                _the_run_waits_to_be_taken(conn, incident_id)
            ))


@pytest.mark.component
def test_a_withdrawn_incident_whose_run_was_taken_back_twice_is_put_back_as_any_other(
    a_clean_database: None
) -> None:
    # It is never walked, so there is no walk to give up on.
    dont_care_worker = "a-worker"
    walked: list[str] = []
    unwound: list[str] = []

    with connect_from_env() as conn:
        Scenario() \
            .given(
                incident_id := _a_queued_incident(conn),
                calling(lambda: _taken_back(conn, incident_id, times=2)),
                calling(lambda: _withdrawn_by_a_person(incident_id))
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=walked.append,
                    unwind=unwound.append,
                    **_taken_with()
                )
            ) \
            .then(all_of(
                _it_was_not_walked(walked),
                _the_incident_unwound_was(unwound, incident_id),
                _the_run_is_done(conn, incident_id)
            ))


@pytest.mark.component
def test_a_withdrawn_incident_whose_run_was_taken_back_three_times_is_left_as_it_stands_and_said(
    a_clean_database: None
) -> None:
    # Its run never walks and is taken back all the same, so what stops the
    # worker is the putting back. A withdrawn incident is ended by nobody again,
    # so its change holds the flag from no other incident.
    dont_care_worker = "a-worker"
    walked: list[str] = []
    unwound: list[str] = []

    with connect_from_env() as conn:
        Scenario() \
            .given(
                incident_id := _a_queued_incident(conn),
                calling(lambda: _a_flag_was_changed_for(incident_id)),
                calling(lambda: _taken_back(conn, incident_id, times=3)),
                calling(lambda: _withdrawn_by_a_person(incident_id))
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=walked.append,
                    unwind=unwound.append,
                    **_taken_with()
                )
            ) \
            .then(all_of(
                _it_was_not_walked(walked),
                _nothing_was_put_back(unwound),
                _its_changes_are_said_and_kept_as(conn, incident_id, [Undone.NOT_ESTABLISHED]),
                _a_later_claim_on(REVERT_FEATURE_FLAG, SOME_FLAG, is_refused_for=NOBODY),
                _the_run_is_failed(conn, incident_id, NOTHING_PUT_BACK.format(times=3)),
                _the_incident_is(conn, incident_id, IncidentStatus.WITHDRAWN),
                _the_account_never_said_it_was(conn, incident_id, IncidentStatus.ESCALATED)
            ))


@pytest.mark.component
@pytest.mark.parametrize("times", [2, 3])
@pytest.mark.parametrize("ending", [IncidentStatus.MITIGATED, IncidentStatus.RESOLVED])
def test_an_incident_that_had_ended_keeps_its_ending_and_its_changes_once_its_run_is_given_up_on(
    ending: IncidentStatus, times: int, a_clean_database: None
) -> None:
    # What is left of its walk is the write-up, and that is what stops the worker.
    # The fix its walk confirmed, or the changes a person was promised would stay,
    # are nothing to put back, nor to tell anybody to go and look at.
    dont_care_worker = "a-worker"
    walked: list[str] = []
    unwound: list[str] = []

    with connect_from_env() as conn:
        Scenario() \
            .given(
                incident_id := _a_queued_incident(conn),
                calling(lambda: _a_flag_was_changed_for(incident_id)),
                calling(lambda: _it_ended(incident_id, ending)),
                calling(lambda: _taken_back(conn, incident_id, times=times))
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=walked.append,
                    unwind=unwound.append,
                    **_taken_with()
                )
            ) \
            .then(all_of(
                _it_was_not_walked(walked),
                _nothing_was_put_back(unwound),
                _its_changes_are_said_and_kept_as(conn, incident_id, NOTHING_SAID),
                _the_run_is_failed(conn, incident_id, NOT_WALKED_AGAIN.format(times=times)),
                _the_incident_is(conn, incident_id, ending),
                _the_account_never_said_it_was(conn, incident_id, IncidentStatus.ESCALATED)
            ))


@pytest.mark.component
def test_a_run_still_being_walked_keeps_its_claim(a_clean_database: None) -> None:
    # The mirror of the test above, and the one that was missing. A lease says
    # how long before a *stopped* worker's run is taken back; it is not a budget
    # for the walk, which Code-Fix alone is allowed to outlast. So the claim has
    # to be renewed while the walk runs - and until it was, a walk that outlived
    # its lease had the same run taken up beneath it and resumed from its
    # checkpoint: two walks of one incident, both calling the model, both free to
    # act on the world.
    #
    # Found in a recording corpus, of all places. One walk's answers were stored
    # under another walk's name, because both were live at once.
    #
    # The lease is shorter than the walk on purpose, so the renewal has to happen
    # for this to hold rather than merely be allowed to.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    the_worker_walking_it = "worker-part-way-through-a-long-walk"
    the_worker_that_came_after = "worker-that-should-find-nothing"
    taken_from_under_it: list[str] = []

    def walk_outlasting_its_lease(dont_care_incident_id: str) -> None:
        time.sleep(A_LEASE_SHORTER_THAN_THE_WALK.total_seconds() * 3)

        with connect_from_env() as second:
            claimed = runs.claim(second, the_worker_that_came_after, A_GENEROUS_LEASE)

            if claimed is not None:
                taken_from_under_it.append(claimed.incident_id)

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        runs.enqueue(conn, incident_id)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(incident_id) \
            .when(
                lambda: worker.take_one_run(
                    the_worker_walking_it,
                    A_LEASE_SHORTER_THAN_THE_WALK,
                    walk=walk_outlasting_its_lease,
                    unwind=_an_unwind_that_must_not_be_called(),
                    **_taken_with()
                )
            ) \
            .then(_no_second_worker_took_the_run(taken_from_under_it))


@pytest.mark.component
def test_a_run_is_worked_inside_the_trace_its_incident_kept(a_clean_database: None) -> None:
    # Which is what makes an incident one trace from its alert: the run's span
    # is a child of the span the alert was received in, however long after and
    # in whichever process, and the walk's span hangs from the run's.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    dont_care_worker = "a-worker"
    observed = observing()

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, trace_context=SOME_TRACE_CONTEXT,
                                       at=utc_now())
        runs.enqueue(conn, incident_id)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=lambda dont_care_incident_id: None,
                    unwind=_an_unwind_recording_what_it_was_given([]),
                    tracer=observed.tracer,
                    **_taken_with()
                )
            ) \
            .then(
                _the_run_continued_the_trace_its_incident_kept(observed, conn, incident_id)
            )


@pytest.mark.component
def test_a_walk_runs_with_its_incident_and_its_run_in_the_baggage(
    a_clean_database: None
) -> None:
    # So every log line written anywhere in the walk - in a node, in an agent,
    # in a server answering one of its tool calls - says whose incident it was
    # and which run of it, without anybody passing either down.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    dont_care_worker = "a-worker"
    seen: list[dict[str, object]] = []

    def walk_recording_the_baggage(dont_care_incident_id: str) -> None:
        seen.append(dict(baggage.get_all()))

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        runs.enqueue(conn, incident_id)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=walk_recording_the_baggage,
                    unwind=_an_unwind_recording_what_it_was_given([]),
                    **_taken_with()
                )
            ) \
            .then(
                _the_walk_saw_its_incident_and_run(seen, conn, incident_id)
            )


@pytest.mark.component
def test_a_run_is_logged_as_it_is_claimed_and_as_it_finishes(
    a_clean_database: None, caplog: pytest.LogCaptureFixture
) -> None:
    # The two ends of a run, and which worker held it - the first thing asked
    # of a run that is taking too long is where it is.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    some_worker = "some-host/4242"

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        runs.enqueue(conn, incident_id)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                calling(lambda: caplog.set_level(logging.INFO)),
                incident_id
            ) \
            .when(
                lambda: worker.take_one_run(
                    some_worker,
                    A_GENEROUS_LEASE,
                    walk=lambda dont_care_incident_id: None,
                    unwind=_an_unwind_recording_what_it_was_given([]),
                    **_taken_with()
                )
            ) \
            .then(all_of(
                one_record_was_logged(caplog, THE_WORKER, logging.INFO, "run claimed",
                                      values={"worker": some_worker}),
                one_record_was_logged(caplog, THE_WORKER, logging.INFO, "run finished")
            ))


@pytest.mark.component
def test_a_run_whose_walk_failed_is_logged_with_what_failed(
    a_clean_database: None, caplog: pytest.LogCaptureFixture
) -> None:
    # Work lost: the incident stops being worked, and a person has to look.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    dont_care_worker = "a-worker"

    def walk_that_fails(dont_care_incident_id: str) -> None:
        raise RuntimeError("some failure nobody planned for")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        runs.enqueue(conn, incident_id)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=walk_that_fails,
                    unwind=_an_unwind_recording_what_it_was_given([]),
                    **_taken_with()
                )
            ) \
            .then(
                one_record_was_logged(caplog, THE_WORKER, logging.ERROR, "run failed",
                                      failure=RuntimeError)
            )


@pytest.mark.component
def test_an_unwind_that_failed_after_a_failed_run_is_logged_with_what_failed(
    a_clean_database: None, caplog: pytest.LogCaptureFixture
) -> None:
    # The worse of the two failures: whatever the walk changed may still be
    # changed, and nothing else is going to put it back.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    dont_care_worker = "a-worker"

    def walk_that_fails(dont_care_incident_id: str) -> None:
        raise RuntimeError("some failure nobody planned for")

    def unwind_that_fails(dont_care_incident_id: str) -> None:
        raise ConnectionError("some provider that could not be reached")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        runs.enqueue(conn, incident_id)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=walk_that_fails,
                    unwind=unwind_that_fails,
                    **_taken_with()
                )
            ) \
            .then(
                one_record_was_logged(caplog, THE_WORKER, logging.ERROR,
                                      "changes could not be put back after a failed run",
                                      failure=ConnectionError)
            )


@pytest.mark.component
def test_a_failed_run_left_alone_because_a_person_resolved_it_is_logged(
    a_clean_database: None, caplog: pytest.LogCaptureFixture
) -> None:
    # A failed run is otherwise put back, so a reader of the log seeing a
    # failure and no unwind needs to be told it was deliberate.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    dont_care_worker = "a-worker"

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        runs.enqueue(conn, incident_id)

        def walk_that_is_resolved_and_then_fails(resolved_id: str) -> None:
            _resolved_by_a_person(resolved_id)
            raise RuntimeError("some failure nobody planned for")
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                calling(lambda: caplog.set_level(logging.INFO)),
                incident_id
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=walk_that_is_resolved_and_then_fails,
                    unwind=_an_unwind_recording_what_it_was_given([]),
                    **_taken_with()
                )
            ) \
            .then(
                one_record_was_logged(caplog, THE_WORKER, logging.INFO,
                                      "incident resolved by a person, leaving its changes "
                                      "in place")
            )


@pytest.mark.component
def test_a_run_requeued_to_try_again_is_logged_with_what_failed(
    a_clean_database: None, caplog: pytest.LogCaptureFixture
) -> None:
    # Not work lost, so not "run failed": the run will be taken up again, and a
    # reader needs to know which try this was and why.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    dont_care_worker = "a-worker"

    def walk_the_model_could_not_answer(dont_care_incident_id: str) -> None:
        raise ModelUnavailable("the model could not be reached for now")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        runs.enqueue(conn, incident_id)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=walk_the_model_could_not_answer,
                    unwind=_an_unwind_recording_what_it_was_given([]),
                    **_taken_with(trying_again=SOME_TRYING_AGAIN)
                )
            ) \
            .then(all_of(
                one_record_was_logged(caplog, THE_WORKER, logging.WARNING,
                                      "run requeued to try again", values={"retries": 1},
                                      failure=ModelUnavailable),
                _it_was_never_logged(caplog, "run failed")
            ))


@pytest.mark.component
def test_a_failed_run_left_alone_because_its_walk_had_ended_it_is_logged(
    a_clean_database: None, caplog: pytest.LogCaptureFixture
) -> None:
    # A failed run is otherwise escalated and put back, so a reader of the log
    # seeing neither needs to be told it was deliberate.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    dont_care_worker = "a-worker"

    def walk_that_fails(dont_care_incident_id: str) -> None:
        raise RuntimeError("some failure nobody planned for")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        incidents.transition(conn, incident_id, IncidentStatus.MITIGATED, at=utc_now())
        runs.enqueue(conn, incident_id)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                calling(lambda: caplog.set_level(logging.INFO)),
                incident_id
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=walk_that_fails,
                    unwind=_an_unwind_recording_what_it_was_given([]),
                    **_taken_with()
                )
            ) \
            .then(
                one_record_was_logged(caplog, THE_WORKER, logging.INFO,
                                      "incident ended by its walk, leaving it as the walk "
                                      "left it")
            )


@pytest.mark.component
def test_a_failed_run_whose_incident_cannot_be_read_is_logged_with_what_failed(
    a_clean_database: None, caplog: pytest.LogCaptureFixture
) -> None:
    # Nothing was put back, and whether anything should have been is unknown.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    dont_care_worker = "a-worker"

    def walk_that_fails(dont_care_incident_id: str) -> None:
        raise RuntimeError("some failure nobody planned for")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        runs.enqueue(conn, incident_id)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=walk_that_fails,
                    unwind=_an_unwind_recording_what_it_was_given([]),
                    **_taken_with(connections=_connections_refused_once_a_failure_is_recorded(
                        ConnectionError("the database went away")
                    ))
                )
            ) \
            .then(
                one_record_was_logged(caplog, THE_WORKER, logging.ERROR,
                                      "how the incident stood could not be read after a "
                                      "failed run, so nothing was put back",
                                      failure=ConnectionError)
            )


@pytest.mark.component
def test_a_failed_run_whose_ending_cannot_be_read_is_logged_with_what_failed(
    a_clean_database: None, caplog: pytest.LogCaptureFixture
) -> None:
    # Nothing was put back, and whether anything should have been is unknown -
    # a change of Argus's may still be standing, and somebody has to look.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    dont_care_worker = "a-worker"

    def walk_that_fails(dont_care_incident_id: str) -> None:
        raise RuntimeError("some failure nobody planned for")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        runs.enqueue(conn, incident_id)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=walk_that_fails,
                    unwind=_an_unwind_recording_what_it_was_given([]),
                    **_taken_with(ended_by_a_person=_readable_only_before_the_walk())
                )
            ) \
            .then(
                one_record_was_logged(caplog, THE_WORKER, logging.ERROR,
                                      "whether a person ended the incident could not be "
                                      "read after a failed run, so nothing was put back",
                                      failure=RuntimeError)
            )


@pytest.mark.component
@pytest.mark.parametrize("walked", [False, True])
def test_a_withdrawn_incident_is_logged_as_it_is_unwound(
    *, walked: bool, a_clean_database: None, caplog: pytest.LogCaptureFixture
) -> None:
    # Withdrawn before the walk, or during it: the same line, saying which,
    # because "never investigated" and "stopped partway" send a reader to
    # different places.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    dont_care_worker = "a-worker"

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        runs.enqueue(conn, incident_id)

        def walk_that_is_withdrawn_partway(withdrawn_id: str) -> None:
            _withdrawn_by_a_person(withdrawn_id)

        if not walked:
            incidents.withdraw(conn, incident_id, at=utc_now())
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                calling(lambda: caplog.set_level(logging.INFO)),
                incident_id
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=walk_that_is_withdrawn_partway,
                    unwind=_an_unwind_recording_what_it_was_given([]),
                    **_taken_with()
                )
            ) \
            .then(
                one_record_was_logged(caplog, THE_WORKER, logging.INFO,
                                      "incident withdrawn, unwinding",
                                      values={"walked": walked})
            )


@pytest.mark.component
def test_no_connection_is_held_while_a_run_is_walked(a_clean_database: None) -> None:
    # One held through the walk is dead after an outage the walk itself rode out,
    # and is the one the run's end would be written on. And a transaction left
    # open on it would keep DDL waiting for as long as the walk takes.
    dont_care_worker = "a-worker"
    in_use: list[psycopg.Connection] = []
    in_use_while_walking: list[int] = []

    def walk_counting_the_connections(dont_care_incident_id: str) -> None:
        in_use_while_walking.append(len(in_use))

    with connect_from_env() as conn:
        incident_id = _a_queued_incident(conn)

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=walk_counting_the_connections,
                    unwind=_an_unwind_recording_what_it_was_given([]),
                    **_taken_with(connections=_connections_noted_in(in_use))
                )
            ) \
            .then(
                _none_was_in_use(in_use_while_walking)
            )


@pytest.mark.component
def test_a_failed_walk_whose_run_was_taken_back_leaves_both_to_the_new_holder(
    a_clean_database: None, caplog: pytest.LogCaptureFixture
) -> None:
    # The worker was paused past its lease, and the run was taken back while it
    # was. Failing the run, escalating the incident or settling its claims would
    # be the old holder ending a walk somebody else is part-way through.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    dont_care_worker = "worker-that-was-paused"

    def walk_that_loses_its_run_then_fails(incident_id: str) -> None:
        _an_action_claimed_on_its_own_connection(incident_id)
        _the_run_taken_from_under_it(incident_id)

        raise RuntimeError("dont care")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        incidents.transition(conn, incident_id, IncidentStatus.MITIGATING, at=utc_now())
        runs.enqueue(conn, incident_id)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=walk_that_loses_its_run_then_fails,
                    unwind=_an_unwind_recording_what_it_was_given([]),
                    **_taken_with()
                )
            ) \
            .then(all_of(
                _the_run_is_held_by(conn, incident_id, THE_WORKER_THAT_TOOK_IT_BACK),
                _the_incident_is(conn, incident_id, IncidentStatus.MITIGATING),
                _its_actions_are_seen_as(incident_id, [ActionProgress.CLAIMED]),
                one_record_was_logged(caplog, THE_WORKER, logging.WARNING,
                                      "run lost, leaving it to whoever holds it now")
            ))


@pytest.mark.component
def test_a_finished_walk_whose_run_was_taken_back_leaves_it_to_the_new_holder(
    a_clean_database: None, caplog: pytest.LogCaptureFixture
) -> None:
    # The same, for a walk that went on to its end: finishing the run would end
    # it under the walk that took it back.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    dont_care_worker = "worker-that-was-paused"

    def walk_that_loses_its_run(incident_id: str) -> None:
        _an_action_claimed_on_its_own_connection(incident_id)
        _the_run_taken_from_under_it(incident_id)

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        runs.enqueue(conn, incident_id)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=walk_that_loses_its_run,
                    unwind=_an_unwind_recording_what_it_was_given([]),
                    **_taken_with()
                )
            ) \
            .then(all_of(
                _the_run_is_held_by(conn, incident_id, THE_WORKER_THAT_TOOK_IT_BACK),
                _its_actions_are_seen_as(incident_id, [ActionProgress.CLAIMED]),
                one_record_was_logged(caplog, THE_WORKER, logging.WARNING,
                                      "run lost, leaving it to whoever holds it now")
            ))


@pytest.mark.component
def test_a_walk_the_model_could_not_answer_whose_run_was_taken_back_leaves_it_to_the_new_holder(
    a_clean_database: None, caplog: pytest.LogCaptureFixture
) -> None:
    # Paused past its lease, the run taken back, and only then the model's
    # failure arrives. Requeueing the run from here would take it from the
    # worker walking it now.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    dont_care_worker = "worker-that-was-paused"

    def walk_that_loses_its_run_then_cannot_get_an_answer(incident_id: str) -> None:
        _the_run_taken_from_under_it(incident_id)

        raise ModelUnavailable("the model could not be reached for now")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        runs.enqueue(conn, incident_id)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=walk_that_loses_its_run_then_cannot_get_an_answer,
                    unwind=_an_unwind_recording_what_it_was_given([]),
                    **_taken_with(trying_again=SOME_TRYING_AGAIN)
                )
            ) \
            .then(all_of(
                _the_run_is_held_by(conn, incident_id, THE_WORKER_THAT_TOOK_IT_BACK),
                one_record_was_logged(caplog, THE_WORKER, logging.WARNING,
                                      "run lost, leaving it to whoever holds it now"),
                _it_was_never_logged(caplog, "run requeued to try again")
            ))


@pytest.mark.component
def test_a_walk_told_its_run_was_lost_is_neither_put_back_nor_settled(
    a_clean_database: None, caplog: pytest.LogCaptureFixture
) -> None:
    # Told by a store that refused its write. What the walk changed is the new
    # holder's to judge now, and putting it back from here would undo a walk
    # still under way.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    some_worker = "worker-that-was-paused"
    unwound: list[str] = []

    def walk_told_its_run_was_lost(incident_id: str) -> None:
        _an_action_claimed_on_its_own_connection(incident_id)

        raise RunLost("a newer claim holds this run")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        incidents.transition(conn, incident_id, IncidentStatus.MITIGATING, at=utc_now())
        runs.enqueue(conn, incident_id)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: worker.take_one_run(
                    some_worker,
                    A_GENEROUS_LEASE,
                    walk=walk_told_its_run_was_lost,
                    unwind=_an_unwind_recording_what_it_was_given(unwound),
                    **_taken_with()
                )
            ) \
            .then(all_of(
                _nothing_was_put_back(unwound),
                _the_run_is_held_by(conn, incident_id, some_worker),
                _the_incident_is(conn, incident_id, IncidentStatus.MITIGATING),
                _its_actions_are_seen_as(incident_id, [ActionProgress.CLAIMED]),
                one_record_was_logged(caplog, THE_WORKER, logging.WARNING,
                                      "run lost, leaving it to whoever holds it now"),
                _it_was_never_logged(caplog, "run failed")
            ))


@pytest.mark.component
@pytest.mark.parametrize("withdrawn", [False, True], ids=["walk-failed", "withdrawn"])
def test_an_unwind_told_its_run_was_lost_settles_nothing_and_says_so_once(
    *, withdrawn: bool, a_clean_database: None, caplog: pytest.LogCaptureFixture
) -> None:
    # The put-back's own write refused: a lost run, not changes that could not
    # be put back - and no escalation follows it.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    some_worker = "worker-that-was-paused"

    def walk(incident_id: str) -> None:
        if withdrawn:
            with connect_from_env() as conn:
                incidents.withdraw(conn, incident_id, at=utc_now())
        else:
            raise RuntimeError("dont care")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        incidents.transition(conn, incident_id, IncidentStatus.MITIGATING, at=utc_now())
        runs.enqueue(conn, incident_id)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: worker.take_one_run(
                    some_worker,
                    A_GENEROUS_LEASE,
                    walk=walk,
                    unwind=_an_unwind_told_its_run_was_lost(),
                    **_taken_with()
                )
            ) \
            .then(all_of(
                _the_run_is_held_by(conn, incident_id, some_worker),
                _the_incident_was_not_escalated(conn, incident_id),
                one_record_was_logged(caplog, THE_WORKER, logging.WARNING,
                                      "run lost, leaving it to whoever holds it now"),
                _it_was_never_logged(caplog, "changes could not be put back after a failed run")
            ))


@pytest.mark.component
@pytest.mark.parametrize("ended", ["walked", "withdrawn", "failed"])
def test_a_run_is_held_by_the_process_for_as_long_as_it_is_worked_and_no_longer(
    ended: str, a_clean_database: None
) -> None:
    # What every connection the walk and the unwind are handed is fenced with:
    # the run as this claim holds it, and between runs none. The unwind writes
    # through the same pool as the walk, after a withdrawal and in the put-back
    # after a failed walk alike.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    dont_care_worker = "a-worker"
    holding = Holding()
    held_during: list[Fence | None] = []

    def walk_seeing_what_is_held(dont_care_incident_id: str) -> None:
        held_during.append(holding.current())

        if ended == "failed":
            raise RuntimeError("dont care")

    def unwind_seeing_what_is_held(dont_care_incident_id: str) -> None:
        held_during.append(holding.current())

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        runs.enqueue(conn, incident_id)

        if ended == "withdrawn":
            incidents.withdraw(conn, incident_id, at=utc_now())
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=walk_seeing_what_is_held,
                    unwind=unwind_seeing_what_is_held,
                    **_taken_with(holding=holding)
                )
            ) \
            .then(
                _held_while_worked_and_not_after(conn, incident_id, held_during, holding,
                                                 times_asked=2 if ended == "failed" else 1)
            )


@pytest.mark.component
@pytest.mark.parametrize("ended", ["walked", "withdrawn", "failed"])
def test_a_run_s_incident_is_known_to_the_process_for_as_long_as_it_is_worked(
    ended: str, a_clean_database: None
) -> None:
    # What every call made to a tool server is filed under: the walk's calls, a
    # withdrawal's put-backs and those after a failed walk alike, and between
    # runs none.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    dont_care_worker = "a-worker"
    holding = Holding()
    known_during: list[str | None] = []

    def walk_seeing_whose_run_it_is(dont_care_incident_id: str) -> None:
        known_during.append(holding.current_incident())

        if ended == "failed":
            raise RuntimeError("dont care")

    def unwind_seeing_whose_run_it_is(dont_care_incident_id: str) -> None:
        known_during.append(holding.current_incident())

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        runs.enqueue(conn, incident_id)

        if ended == "withdrawn":
            incidents.withdraw(conn, incident_id, at=utc_now())
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=walk_seeing_whose_run_it_is,
                    unwind=unwind_seeing_whose_run_it_is,
                    **_taken_with(holding=holding)
                )
            ) \
            .then(
                _its_incident_was_known_while_worked_and_not_after(
                    known_during, holding,
                    expected=[incident_id] * (2 if ended == "failed" else 1))
            )


@pytest.mark.component
@pytest.mark.parametrize("ended", ["settled", "lost", "not-requeued"])
def test_a_connection_a_run_s_end_was_written_on_is_given_back_writing_for_no_run(
    ended: str, a_clean_database: None
) -> None:
    # Whether the run was settled on it, found lost there, or could not be
    # requeued: a write on the connection between runs is a worker's write for
    # nothing, and refused. The last leaves its transaction failed, where the
    # database refuses even the statement that takes the fence down.
    dont_care_worker = "a-worker"

    with (
        connect_from_env() as setting_up,
        connect_from_env() as somebody_else,
        _a_connection_named(THE_WORKERS_CONNECTIONS) as conn
    ):
        incident_id = _a_queued_incident(setting_up)

        Scenario() \
            .given(
                calling(lambda: _waits_for_no_lock(conn))
            ) \
            .when(
                lambda: (attempting(lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk={
                        "settled": _a_walk_with_nothing_to_do,
                        "lost": _the_run_taken_from_under_it,
                        "not-requeued": _a_walk_whose_run_is_then_locked_by(somebody_else)
                    }[ended],
                    unwind=_an_unwind_recording_what_it_was_given([]),
                    **_taken_with(connections=lambda: nullcontext(conn))
                ))(), attempting(lambda: _a_write_on(conn, incident_id))())
            ) \
            .then(
                _the_write_after_it_was_refused_as(NO_RUN_HELD)
            )


@pytest.mark.component
def test_a_walk_whose_write_was_refused_for_a_lost_run_is_neither_put_back_nor_settled(
    a_clean_database: None, caplog: pytest.LogCaptureFixture
) -> None:
    # The database refused it rather than anything in the walk noticing, and what
    # reaches the worker is the refusal as the walk's connection says it.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    some_worker = "worker-that-was-paused"
    holding = Holding()
    unwound: list[str] = []

    def walk_that_writes_after_its_run_was_taken(incident_id: str) -> None:
        with connect_from_env() as walking, translating(lambda: nullcontext(walking))():
            fence(walking, holding.current())
            _the_run_taken_from_under_it(incident_id)
            _a_write_on(walking, incident_id)

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        incidents.transition(conn, incident_id, IncidentStatus.MITIGATING, at=utc_now())
        runs.enqueue(conn, incident_id)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: worker.take_one_run(
                    some_worker,
                    A_GENEROUS_LEASE,
                    walk=walk_that_writes_after_its_run_was_taken,
                    unwind=_an_unwind_recording_what_it_was_given(unwound),
                    **_taken_with(holding=holding)
                )
            ) \
            .then(all_of(
                _nothing_was_put_back(unwound),
                _the_run_is_held_by(conn, incident_id, THE_WORKER_THAT_TOOK_IT_BACK),
                _the_incident_is(conn, incident_id, IncidentStatus.MITIGATING),
                one_record_was_logged(caplog, THE_WORKER, logging.WARNING,
                                      "run lost, leaving it to whoever holds it now"),
                _it_was_never_logged(caplog, "run failed")
            ))


@pytest.mark.component
def test_a_requeue_the_database_failed_is_out_of_reach_and_leaves_the_run_claimed(
    a_clean_database: None
) -> None:
    # Whoever repeats this sleeps off a store out of reach and no other failure.
    # The run is taken back when its lease ends, as undisturbed as a requeue
    # would have left it.
    some_worker = "a-worker"

    with connect_from_env() as conn, connect_from_env() as somebody_else:
        incident_id = _a_queued_incident(conn)

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                attempting(lambda: worker.take_one_run(
                    some_worker,
                    A_GENEROUS_LEASE,
                    walk=_a_walk_whose_run_is_then_locked_by(somebody_else),
                    unwind=_an_unwind_that_must_not_be_called(),
                    **_taken_with(connections=_connections_that_wait_for_no_lock(),
                                  trying_again=SOME_TRYING_AGAIN)
                ))
            ) \
            .then(all_of(
                an_error_was_raised(StoreUnavailable),
                _the_run_is_held_by(conn, incident_id, some_worker)
            ))


@pytest.mark.component
def test_a_fence_that_could_not_be_released_is_logged_and_the_run_s_end_stands(
    a_clean_database: None, caplog: pytest.LogCaptureFixture
) -> None:
    # The run's end is committed, and only then is the connection gone. Raised, the
    # failure would report as undone what was written, and stop the worker's pass
    # over it.
    dont_care_worker = "a-worker"

    with connect_from_env() as conn:
        incident_id = _a_queued_incident(conn)

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=_a_walk_with_nothing_to_do,
                    unwind=_an_unwind_that_must_not_be_called(),
                    **_taken_with(connections=_connections_gone_once_no_run_is_running)
                )
            ) \
            .then(all_of(
                _the_worker_reports_it_took_work(),
                _the_run_is_done(conn, incident_id),
                one_record_was_logged(caplog, THE_WORKER, logging.WARNING,
                                      "run's fence could not be released",
                                      failure=psycopg.OperationalError)
            ))


@pytest.mark.component
@pytest.mark.parametrize("fails", [True, False], ids=["stopped-by-it", "rode-it-out"])
def test_a_walk_the_database_went_away_under_ends_as_the_walk_did(
    *, fails: bool, a_clean_database: None
) -> None:
    # The server hung up on every connection the worker had. What the walk made of
    # that is what the run comes to: tried again a minute later with nothing put
    # back, or finished - and either is written on a connection taken since.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    dont_care_worker = "a-worker"
    unwound: list[str] = []

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        incidents.transition(conn, incident_id, IncidentStatus.MITIGATING, at=utc_now())
        runs.enqueue(conn, incident_id)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=_a_walk_the_server_hung_up_during(fails=fails),
                    unwind=_an_unwind_recording_what_it_was_given(unwound),
                    **_taken_with(
                        connections=lambda: _a_connection_named(THE_WORKERS_CONNECTIONS),
                        trying_again=SOME_TRYING_AGAIN
                    )
                )
            ) \
            .then(all_of(
                (_the_run_waits_to_be_tried_again(conn, incident_id, retries=1) if fails
                 else _the_run_is_done(conn, incident_id)),
                _the_incident_is(conn, incident_id, IncidentStatus.MITIGATING),
                _nothing_was_put_back(unwound)
            ))


@pytest.mark.component
def test_a_failure_is_on_its_run_before_anything_is_put_back(a_clean_database: None) -> None:
    # Undone first, a worker that stopped in between would leave a run that is
    # walked again, on a change that is no longer there. The run is still running
    # by then: the write tier puts nothing back for one that is not.
    dont_care_worker = "a-worker"
    found: list[tuple[runs.RunState, str | None]] = []

    def unwind_reading_the_run(incident_id: str) -> None:
        with connect_from_env() as reading:
            run = runs.get_run_for_incident(reading, incident_id)

        assert run is not None
        found.append((run.state, run.failure_reason))

    with connect_from_env() as conn:
        incident_id = _a_queued_incident(conn)

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=_a_walk_failing_with(RuntimeError("the read server is down")),
                    unwind=unwind_reading_the_run,
                    **_taken_with()
                )
            ) \
            .then(
                _the_run_was_found_as(found, (runs.RunState.RUNNING,
                                              "RuntimeError: the read server is down"))
            )


@pytest.mark.component
def test_a_failure_that_could_not_be_recorded_puts_nothing_back(a_clean_database: None) -> None:
    # Whatever the walk changed is still in place, which is what the walk that
    # resumes will read. Nothing says the walk is over, so it is walked again.
    some_worker = "a-worker"
    unwound: list[str] = []

    with connect_from_env() as conn, connect_from_env() as somebody_else:
        incident_id = _a_queued_incident(conn)

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                attempting(lambda: worker.take_one_run(
                    some_worker,
                    A_GENEROUS_LEASE,
                    walk=_a_walk_whose_run_is_then_locked_by(
                        somebody_else, failing_with=RuntimeError("dont care")
                    ),
                    unwind=unwound.append,
                    **_taken_with(connections=_connections_that_wait_for_no_lock())
                ))
            ) \
            .then(all_of(
                an_error_was_raised(StoreUnavailable),
                _nothing_was_put_back(unwound),
                _the_run_holds_no_failure(conn, incident_id),
                _the_run_is_held_by(conn, incident_id, some_worker)
            ))


@pytest.mark.component
def test_a_run_whose_settling_failed_is_settled_by_the_next_claim_and_not_walked_again(
    a_clean_database: None
) -> None:
    # The put-back worked, and the database went away before the run was settled.
    # Walked again, Argus would judge a service whose fix it has just removed, and
    # call the right cause refuted.
    dont_care_worker = "a-worker"
    walked: list[str] = []
    unwound: list[str] = []

    with connect_from_env() as conn:
        Scenario() \
            .given(
                incident_id := _a_queued_incident(conn),
                calling(attempting(lambda: worker.take_one_run(
                    "the-worker-that-lost-the-database",
                    A_GENEROUS_LEASE,
                    walk=_a_walk_failing_with(RuntimeError(DONT_CARE_WHAT_WENT_WRONG)),
                    unwind=unwound.append,
                    **_taken_with(connections=_connections_refused_once_a_failure_is_recorded(
                        StoreUnavailable("the database went away", sqlstate=None), but=1
                    ))
                ))),
                calling(lambda: _its_lease_ran_out(incident_id))
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=walked.append,
                    unwind=unwound.append,
                    **_taken_with()
                )
            ) \
            .then(all_of(
                _it_was_not_walked(walked),
                _it_was_put_back_times(unwound, incident_id, times=2),
                _the_run_failed_saying(conn, incident_id,
                                       f"RuntimeError: {DONT_CARE_WHAT_WENT_WRONG}"),
                _it_was_escalated_saying(conn, incident_id,
                                         f"RuntimeError: {DONT_CARE_WHAT_WENT_WRONG}")
            ))


@pytest.mark.component
def test_a_database_that_went_away_during_a_put_back_leaves_the_run_unsettled(
    a_clean_database: None
) -> None:
    # Settled, the changes would stand with nobody coming to put them back. The
    # failure is on the run, so the claim that takes it back puts back what this
    # one could not.
    some_worker = "a-worker"

    with connect_from_env() as conn:
        incident_id = _a_queued_incident(conn)

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                attempting(lambda: worker.take_one_run(
                    some_worker,
                    A_GENEROUS_LEASE,
                    walk=_a_walk_failing_with(RuntimeError(DONT_CARE_WHAT_WENT_WRONG)),
                    unwind=_an_unwind_failing_with(
                        StoreUnavailable("the database went away", sqlstate=None)
                    ),
                    **_taken_with()
                ))
            ) \
            .then(all_of(
                an_error_was_raised(StoreUnavailable),
                _the_run_is_held_by(conn, incident_id, some_worker),
                _the_incident_was_not_escalated(conn, incident_id)
            ))


@pytest.mark.component
@pytest.mark.parametrize("out_of_reach", ["how-it-stands", "whether-a-person-ended-it"])
def test_a_database_out_of_reach_when_asked_whether_to_put_back_leaves_the_run_unsettled(
    out_of_reach: str, a_clean_database: None
) -> None:
    # Not "nothing to put back": nobody could say, and a later claim can ask.
    some_worker = "a-worker"
    unwound: list[str] = []
    went_away = StoreUnavailable("the database went away", sqlstate=None)

    with connect_from_env() as conn:
        incident_id = _a_queued_incident(conn)

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                attempting(lambda: worker.take_one_run(
                    some_worker,
                    A_GENEROUS_LEASE,
                    walk=_a_walk_failing_with(RuntimeError(DONT_CARE_WHAT_WENT_WRONG)),
                    unwind=unwound.append,
                    **(_taken_with(
                        connections=_connections_refused_once_a_failure_is_recorded(went_away))
                       if out_of_reach == "how-it-stands" else
                       _taken_with(ended_by_a_person=_readable_only_before_the_walk(went_away)))
                ))
            ) \
            .then(all_of(
                an_error_was_raised(StoreUnavailable),
                _nothing_was_put_back(unwound),
                _the_run_is_held_by(conn, incident_id, some_worker)
            ))


@pytest.mark.component
@pytest.mark.parametrize("met_by", ["how-it-stands", "whether-a-person-ended-it", "the-put-back"])
def test_a_row_a_newer_release_wrote_met_while_putting_back_leaves_the_run_unsettled(
    met_by: str, a_clean_database: None
) -> None:
    # A worker of that release reads it, and may be the next to claim the run. Settled,
    # the changes would stand with nobody coming to put them back.
    some_worker = "a-worker"
    dont_care_unwound: list[str] = []
    a_newer_row = NewerShape("some row was written by a newer Argus")

    with connect_from_env() as conn:
        incident_id = _a_queued_incident(conn)

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                attempting(lambda: worker.take_one_run(
                    some_worker,
                    A_GENEROUS_LEASE,
                    walk=_a_walk_failing_with(RuntimeError(DONT_CARE_WHAT_WENT_WRONG)),
                    unwind=(_an_unwind_failing_with(a_newer_row) if met_by == "the-put-back"
                            else dont_care_unwound.append),
                    **(_taken_with(
                        connections=_connections_refused_once_a_failure_is_recorded(a_newer_row))
                       if met_by == "how-it-stands" else
                       _taken_with(ended_by_a_person=_readable_only_before_the_walk(a_newer_row))
                       if met_by == "whether-a-person-ended-it" else
                       _taken_with())
                ))
            ) \
            .then(all_of(
                an_error_was_raised(NewerShape),
                _the_run_is_held_by(conn, incident_id, some_worker),
                _the_incident_was_not_escalated(conn, incident_id)
            ))


@pytest.mark.component
def test_a_failed_run_whose_put_back_finds_the_write_server_away_is_left_unsettled(
    a_clean_database: None
) -> None:
    # Its changes can be put back once the server is there again. Settled, they would
    # stand with nobody coming to put them back.
    some_worker = "a-worker"

    with connect_from_env() as conn:
        incident_id = _a_queued_incident(conn)

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                attempting(lambda: worker.take_one_run(
                    some_worker,
                    A_GENEROUS_LEASE,
                    walk=_a_walk_failing_with(RuntimeError(DONT_CARE_WHAT_WENT_WRONG)),
                    unwind=_an_unwind_failing_with(WriteTierUnreachable("no session")),
                    **_taken_with()
                ))
            ) \
            .then(all_of(
                an_error_was_raised(WriteTierUnreachable),
                _the_run_is_held_by(conn, incident_id, some_worker),
                _the_incident_was_not_escalated(conn, incident_id)
            ))


@pytest.mark.component
def test_a_failed_run_taken_back_three_times_reaches_a_person_whatever_status_it_stands_at(
    a_clean_database: None
) -> None:
    # The upgrade that added the status was undone, so no worker that reads it is
    # coming. Left for one, the run would be taken back for ever and nobody told.
    dont_care_worker = "a-worker"
    unwound: list[str] = []
    some_reason = f"RuntimeError: {DONT_CARE_WHAT_WENT_WRONG}"

    with connect_from_env() as conn:
        Scenario() \
            .given(
                incident_id := _a_queued_incident(conn),
                calling(lambda: _failed_and_never_settled(incident_id, some_reason)),
                calling(lambda: _taken_back(conn, incident_id, times=2)),
                calling(lambda: _it_stands_at_a_status_a_newer_argus_added(conn, incident_id))
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=_a_walk_that_must_not_be_called(),
                    unwind=unwound.append,
                    **_taken_with()
                )
            ) \
            .then(all_of(
                _nothing_was_put_back(unwound),
                _the_run_is_failed(conn, incident_id, some_reason),
                _the_incident_is(conn, incident_id, IncidentStatus.ESCALATED)
            ))


@pytest.mark.component
@pytest.mark.parametrize(
    ("ended_as", "put_back", "ends_at", "escalated"),
    [
        (None, True, IncidentStatus.ESCALATED, True),
        (IncidentStatus.WITHDRAWN, True, IncidentStatus.WITHDRAWN, False),
        (IncidentStatus.RESOLVED, False, IncidentStatus.RESOLVED, False),
        (IncidentStatus.MITIGATED, False, IncidentStatus.MITIGATED, False)
    ],
    ids=["mid-walk", "withdrawn", "resolved", "ended-by-its-walk"]
)
def test_a_run_claimed_with_a_failure_on_it_is_settled_as_its_incident_stands(
    ended_as: IncidentStatus | None, *, put_back: bool, ends_at: IncidentStatus,
    escalated: bool, a_clean_database: None
) -> None:
    # The walk is over whatever became of its incident since. What is still owed is
    # asked of the incident as it stands when the run is claimed.
    dont_care_worker = "a-worker"
    walked: list[str] = []
    unwound: list[str] = []

    with connect_from_env() as conn:
        Scenario() \
            .given(
                incident_id := _a_queued_incident(conn),
                calling(lambda: _failed_and_never_settled(incident_id, SOME_REASON)),
                calling(lambda: _it_came_to(incident_id, ended_as))
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=walked.append,
                    unwind=unwound.append,
                    **_taken_with()
                )
            ) \
            .then(all_of(
                _it_was_not_walked(walked),
                _it_was_put_back_times(unwound, incident_id, times=1 if put_back else 0),
                _the_run_failed_saying(conn, incident_id, SOME_REASON),
                _the_incident_is(conn, incident_id, ends_at),
                (_it_was_escalated_saying(conn, incident_id, SOME_REASON) if escalated
                 else _the_incident_was_not_escalated(conn, incident_id))
            ))


@pytest.mark.component
def test_a_failure_whose_changes_are_left_after_three_claims_says_so_beside_its_reason(
    a_clean_database: None
) -> None:
    # Why the walk failed is still the reason, and that its changes were left this
    # time is added: an earlier claim may have put some of them back.
    dont_care_worker = "a-worker"
    unwound: list[str] = []
    left_this_time = (f"{SOME_REASON} - and this time nothing was put back: the worker died, "
                      f"or could not record how the run ended, 3 times")

    with connect_from_env() as conn:
        Scenario() \
            .given(
                incident_id := _a_queued_incident(conn),
                calling(lambda: _a_flag_was_changed_for(incident_id)),
                calling(lambda: _taken_back(conn, incident_id, times=2)),
                calling(lambda: _failed_and_never_settled(incident_id, SOME_REASON))
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=_a_walk_that_must_not_be_called(),
                    unwind=unwound.append,
                    **_taken_with()
                )
            ) \
            .then(all_of(
                _nothing_was_put_back(unwound),
                _its_changes_are_said_and_kept_as(conn, incident_id, [Undone.NOT_ESTABLISHED]),
                _the_run_failed_saying(conn, incident_id, left_this_time),
                _it_was_escalated_saying(conn, incident_id, left_this_time)
            ))


@pytest.mark.component
def test_a_claim_is_kept_alive_while_its_changes_are_put_back(a_clean_database: None) -> None:
    # A put-back can take as long as the change did. A lease that ran out under it
    # would hand the run to a second worker putting the same changes back.
    dont_care_worker = "a-worker"
    taken: list[str] = []

    def unwind_outlasting_the_lease(dont_care_incident_id: str) -> None:
        time.sleep(A_LEASE_SHORTER_THAN_THE_WALK.total_seconds() * 2)

        with connect_from_env() as another:
            claimed = runs.claim(another, "a-second-worker", A_GENEROUS_LEASE)

        if claimed is not None:
            taken.append(claimed.id)

    with connect_from_env() as conn:
        incident_id = _a_queued_incident(conn)

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_LEASE_SHORTER_THAN_THE_WALK,
                    walk=_a_walk_failing_with(RuntimeError(DONT_CARE_WHAT_WENT_WRONG)),
                    unwind=unwind_outlasting_the_lease,
                    **_taken_with()
                )
            ) \
            .then(
                _no_second_worker_took_the_run(taken)
            )


class _TakenWith(TypedDict):
    """What a run is taken with, beside who takes it, how it is walked and how it
    is unwound."""

    ended_by_a_person: EndedByAPerson
    connections: Connections
    holding: Holding
    trying_again: worker.TryingAgain
    claims: Claims
    ask_after: AskAfter


class _Instead(TypedDict, total=False):
    """Any of `_TakenWith`, named by a case that takes a run with it instead."""

    ended_by_a_person: EndedByAPerson
    connections: Connections
    holding: Holding
    trying_again: worker.TryingAgain
    claims: Claims
    ask_after: AskAfter


def _taken_with(**instead: Unpack[_Instead]) -> _TakenWith:
    """What a run is taken with, as a case about something else needs it: the
    database this suite runs on, a holding nothing else reads, the tries a
    deployment gives by default, claims nobody puts an end to, and no alert of another
    rule to ask after. A case names what it takes a run with instead."""
    built = _TakenWith(ended_by_a_person=ended_by_a_person_via(connect_from_env),
                       connections=connect_from_env,
                       holding=Holding(),
                       trying_again=DONT_CARE_TRYING_AGAIN,
                       claims=Claims(),
                       ask_after=_nothing_to_ask)
    built.update(instead)

    return built


def _a_connection_named(application: str) -> psycopg.Connection:
    return psycopg.connect(DatabaseSettings().database_url, application_name=application)


def _waits_for_no_lock(conn: psycopg.Connection) -> None:
    """Has a statement on `conn` fail at once where a row it writes is locked."""
    conn.execute("SET lock_timeout = '1ms'")
    conn.commit()


def _connections_that_wait_for_no_lock() -> Connections:
    """Connections as a process's pool hands them out, on each of which a statement
    fails at once where a row it writes is locked."""
    def connect() -> psycopg.Connection:
        conn = connect_from_env()
        _waits_for_no_lock(conn)

        return conn

    return translating(connect)


def _a_walk_whose_run_is_then_locked_by(
    somebody_else: psycopg.Connection,
    failing_with: Exception = THE_MODEL_OUT_OF_REACH
) -> Callable[[str], None]:
    """A walk that ends `failing_with` its failure - one a later try may get past,
    unless a case says another - and its run's row locked by `somebody_else` for as
    long as that connection keeps its transaction."""
    def walk(incident_id: str) -> None:
        somebody_else.execute("SELECT 1 FROM incident_run WHERE incident_id = %s FOR UPDATE",
                              (incident_id,))
        raise failing_with

    return walk


def _a_walk_with_nothing_to_do(dont_care_incident_id: str) -> None:
    """A walk that reaches its end at once."""


def _a_walk_failing_with(failure: Exception) -> Callable[[str], None]:
    def walk(dont_care_incident_id: str) -> None:
        raise failure

    return walk


def _an_unwind_failing_with(failure: Exception) -> Callable[[str], None]:
    def unwind(dont_care_incident_id: str) -> None:
        raise failure

    return unwind


def _a_walk_the_server_hung_up_during(*, fails: bool) -> Callable[[str], None]:
    """A walk during which the server closed every connection the worker had open,
    ending in the store's word for that where it `fails`."""
    def walk(dont_care_incident_id: str) -> None:
        with connect_from_env() as another:
            another.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                            "WHERE application_name = %s", (THE_WORKERS_CONNECTIONS,))

        if fails:
            raise StoreUnavailable("the server closed the connection", sqlstate=None)

    return walk


class _GoneOnceNoRunIsRunning(psycopg.Connection[Any]):
    """A connection the server closes the moment a commit on it leaves no run
    running: what was committed stands, and nothing after it is answered."""

    @override
    def commit(self) -> None:
        super().commit()

        with connect_from_env() as another:
            another.execute(
                "SELECT pg_terminate_backend(%s) WHERE EXISTS (SELECT 1 FROM incident_run) "
                "AND NOT EXISTS (SELECT 1 FROM incident_run WHERE state IN (%s, %s))",
                (self.info.backend_pid, runs.RunState.RUNNING, runs.RunState.QUEUED)
            )


def _connections_gone_once_no_run_is_running() -> psycopg.Connection:
    return _GoneOnceNoRunIsRunning.connect(DatabaseSettings().database_url)


def _connections_noted_in(in_use: list[psycopg.Connection]) -> Connections:
    """Connections to the database, each in `in_use` from when it is taken to when it
    is given back."""
    @contextmanager
    def connections() -> Iterator[psycopg.Connection]:
        with connect_from_env() as conn:
            in_use.append(conn)

            try:
                yield conn
            finally:
                in_use.remove(conn)

    return connections


def _a_write_on(conn: psycopg.Connection, incident_id: str) -> None:
    conn.execute("UPDATE incident SET status = status WHERE id = %s", (incident_id,))
    conn.commit()


def _held_while_worked_and_not_after(conn: psycopg.Connection,
                                     incident_id: str,
                                     held_during: list[Fence | None],
                                     holding: Holding,
                                     times_asked: int) -> Assertion[bool]:
    """The run as its claim holds it, each time the walk or the unwind looked,
    and nothing once the run was over."""
    def assertion(_took_work: object) -> bool:
        run = runs.get_run_for_incident(conn, incident_id)
        expected = [None if run is None else Fence(run_id=run.id, epoch=run.epoch)] * times_asked
        held_after = holding.current()

        if held_during != expected or held_after is not None:
            raise AssertionError(
                f"Expected the run held as {expected} while it was worked and nothing "
                f"after; held {held_during} during and [{held_after}] after."
            )

        return True

    return assertion


def _its_incident_was_known_while_worked_and_not_after(known_during: list[str | None],
                                                       holding: Holding,
                                                       *,
                                                       expected: list[str]) -> Assertion[bool]:
    """The run's incident, each time the walk or the unwind asked, and none once
    the run was over."""
    def assertion(_took_work: object) -> bool:
        known_after = holding.current_incident()

        if known_during != expected or known_after is not None:
            raise AssertionError(
                f"Expected the incident known as {expected} while its run was worked and none "
                f"after; known as {known_during} during and [{known_after}] after."
            )

        return True

    return assertion


def _the_write_after_it_was_refused_as(sqlstate: str) -> Assertion[Any]:
    def assertion(took_work_then_refused: Any) -> bool:
        _, refused = took_work_then_refused
        found = refused.sqlstate if isinstance(refused, psycopg.Error) else None

        if found != sqlstate:
            raise AssertionError(
                f"Expected a write on the worker's connection after its run refused as "
                f"[{sqlstate}], got [{found}] from "
                f"[{None if refused is None else f'{type(refused).__name__}: {refused}'}]."
            )

        return True

    return assertion


def _an_action_claimed_on_its_own_connection(incident_id: str) -> None:
    with connect_from_env() as conn:
        _an_action_claimed_on(conn, incident_id)


def _connections_no_line_can_be_written_on() -> Connections:
    """Connections on each of which the database refuses every line of an account: a
    temporary table of the account's name stands before it there, holding none of
    its columns, and goes with the connection."""
    def connect() -> psycopg.Connection:
        conn = connect_from_env()
        conn.execute("CREATE TEMPORARY TABLE incident_event (dont_care INTEGER)")
        conn.commit()

        return conn

    return connect


def _the_run_taken_from_under_it(incident_id: str) -> None:
    """The run's lease run out while its holder was paused, and the run taken
    back by another worker."""
    with connect_from_env() as conn:
        with conn.cursor() as cursor:
            cursor.execute("UPDATE incident_run SET leased_until = now() - interval '1 second' "
                           "WHERE incident_id = %s", (incident_id,))
        conn.commit()

        claimed = runs.claim(conn, THE_WORKER_THAT_TOOK_IT_BACK, A_GENEROUS_LEASE)
        assert claimed is not None


@pytest.mark.component
def test_a_withdrawn_incident_s_changes_stop_being_open_when_its_run_finishes(
    a_clean_database: None
) -> None:
    # Taken back from a dead worker and found withdrawn: unwound, and whatever
    # the unwind could not put back is left to the person who withdrew it. A
    # withdrawn incident is neither resolved nor withdrawn again, so nothing
    # else would ever stop its changes holding their subjects.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    the_worker_that_stopped = "worker-that-was-killed-mid-walk"
    the_worker_that_came_after = "worker-that-started-next"

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        runs.enqueue(conn, incident_id)
        runs.claim(conn, the_worker_that_stopped, A_LEASE_ALREADY_OVER)
        _a_change_made_on(conn, incident_id, REVERT_FEATURE_FLAG, SOME_FLAG)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                calling(lambda: _withdrawn_by_a_person(incident_id))
            ) \
            .when(
                lambda: worker.take_one_run(
                    the_worker_that_came_after,
                    A_GENEROUS_LEASE,
                    walk=_a_walk_that_must_not_be_called(),
                    unwind=_an_unwind_recording_what_it_was_given([]),
                    **_taken_with()
                )
            ) \
            .then(
                _a_later_claim_on(REVERT_FEATURE_FLAG, SOME_FLAG, is_refused_for=NOBODY)
            )


@pytest.mark.component
def test_a_withdrawn_incident_s_changes_stop_being_open_when_its_run_fails(
    a_clean_database: None
) -> None:
    dont_care_alert = Alert(service="tuki-service", alert_name="HighErrorRate")
    dont_care_worker = "a-worker"

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        runs.enqueue(conn, incident_id)

        def walk_that_changes_a_flag_is_withdrawn_and_then_fails(withdrawn_id: str) -> None:
            with connect_from_env() as walking:
                _a_change_made_on(walking, withdrawn_id, REVERT_FEATURE_FLAG, SOME_FLAG)

            _withdrawn_by_a_person(withdrawn_id)
            raise RuntimeError(DONT_CARE_WHAT_WENT_WRONG)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=walk_that_changes_a_flag_is_withdrawn_and_then_fails,
                    unwind=_an_unwind_recording_what_it_was_given([]),
                    **_taken_with()
                )
            ) \
            .then(
                _a_later_claim_on(REVERT_FEATURE_FLAG, SOME_FLAG, is_refused_for=NOBODY)
            )


@pytest.mark.component
@pytest.mark.parametrize("fails", [False, True], ids=["finished", "failed"])
def test_a_settle_stops_only_the_changes_with_no_way_back_being_open(
    *, fails: bool, a_clean_database: None
) -> None:
    # The incident goes on - mitigated, escalated - and its flag change stands
    # until it is put back or a person resolves it. A restart leaves nothing
    # standing, and no walk will finish one this run left in flight.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    dont_care_worker = "a-worker"

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        runs.enqueue(conn, incident_id)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=_a_walk_that_changes_a_flag_and_restarts(fails=fails),
                    unwind=_an_unwind_recording_what_it_was_given([]),
                    **_taken_with()
                )
            ) \
            .then(all_of(
                _a_later_claim_on(REVERT_FEATURE_FLAG, SOME_FLAG, is_refused_for=incident_id),
                _a_later_claim_on(SCALE_OUT, SOME_SERVICE, is_refused_for=NOBODY)
            ))


@pytest.mark.component
def test_a_failed_run_s_settle_reads_its_incident_withdrawn_during_the_unwind(
    a_clean_database: None
) -> None:
    # A person withdraws the incident while the failed run is being unwound.
    # The settle reads the incident's status itself, after the unwind, rather
    # than going by what the run knew before it: it finds the incident
    # withdrawn, and every change the run left stops holding its subject.
    dont_care_alert = Alert(service="muki-service", alert_name="HighErrorRate")
    dont_care_worker = "a-worker"

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        runs.enqueue(conn, incident_id)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=_a_walk_that_changes_a_flag_and_restarts(fails=True),
                    unwind=_an_unwind_a_person_withdraws_the_incident_during(),
                    **_taken_with()
                )
            ) \
            .then(all_of(
                _the_incident_is(conn, incident_id, IncidentStatus.WITHDRAWN),
                _a_later_claim_on(REVERT_FEATURE_FLAG, SOME_FLAG, is_refused_for=NOBODY),
                _a_later_claim_on(SCALE_OUT, SOME_SERVICE, is_refused_for=NOBODY)
            ))


@pytest.mark.component
def test_a_restart_a_failed_walk_left_made_holds_its_application_open_no_longer(
    a_clean_database: None
) -> None:
    # Made and never judged: the settling moves only claims, and an unwind
    # writes nothing for a restart, so only the settling's own write leaves
    # the application to the next incident's claim.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    dont_care_worker = "a-worker"

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        runs.enqueue(conn, incident_id)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=_a_walk_that_restarts_and_fails(),
                    unwind=_an_unwind_recording_what_it_was_given([]),
                    **_taken_with()
                )
            ) \
            .then(
                _a_later_claim_on(SCALE_OUT, SOME_SERVICE, is_refused_for=NOBODY)
            )


# The flag and the service the walks here change.
SOME_FLAG = "kuki-flag"
SOME_SERVICE = "io-shop"
# No incident holds a subject open: a later claim on it is claimed.
NOBODY = None


def _a_change_made_on(conn: psycopg.Connection,
                      incident_id: str,
                      action_type: ActionType,
                      subject: str) -> None:
    """A change claimed for a candidate of the incident's and made, standing -
    by the real writers, as a walk writes them."""
    candidate = a_determined_hypothesis(incident_id)
    hypotheses.record(conn, candidate)
    taken_actions.claim(conn, incident_id, hypothesis_id=candidate.id,
                        action_type=action_type, subject=subject, at=utc_now(), subject_of=None,
                                           planned=None)
    taken_actions.advance(conn, incident_id, hypothesis_id=candidate.id,
                          to=ActionProgress.PERFORMED,
                          undo_descriptor=(FlagUndo(flag=subject, was_enabled=True)
                                           if action_type == REVERT_FEATURE_FLAG else None),
                          performed_at=None)


def _a_walk_that_changes_a_flag_and_restarts(*, fails: bool) -> Callable[[str], None]:
    """A walk that switched a flag off and restarted the service, and stopped
    before judging either - finishing, or failing where `fails`."""
    def walk(incident_id: str) -> None:
        with connect_from_env() as walking:
            _a_change_made_on(walking, incident_id, REVERT_FEATURE_FLAG, SOME_FLAG)
            _a_change_made_on(walking, incident_id, RESTART_SERVICE, SOME_SERVICE)

        if fails:
            raise RuntimeError(DONT_CARE_WHAT_WENT_WRONG)

    return walk


def _a_walk_that_restarts_and_fails() -> Callable[[str], None]:
    def walk(incident_id: str) -> None:
        with connect_from_env() as walking:
            _a_change_made_on(walking, incident_id, RESTART_SERVICE, SOME_SERVICE)

        raise RuntimeError(DONT_CARE_WHAT_WENT_WRONG)

    return walk


def _an_unwind_a_person_withdraws_the_incident_during() -> Callable[[str], None]:
    """An unwind that puts nothing back, during which a person withdraws the
    incident - after the failed run's put-back has read how it stood."""
    def unwind(incident_id: str) -> None:
        _withdrawn_by_a_person(incident_id)

    return unwind


def _a_later_claim_on(action_type: ActionType,
                      subject: str,
                      *,
                      is_refused_for: str | None) -> Assertion[bool]:
    """What a claim on `subject`, by an incident of its own made afterwards,
    finds on a connection of its own: refused, naming the incident
    `is_refused_for` - or claimed, where that is `NOBODY`."""
    def assertion(_took_work: object) -> bool:
        dont_care_alert = Alert(service="nuki-service", alert_name="HighErrorRate")

        with connect_from_env() as conn:
            a_later_incident = incidents.create(conn, dont_care_alert, at=utc_now())
            candidate = a_determined_hypothesis(a_later_incident)
            hypotheses.record(conn, candidate)
            answered = taken_actions.claim(conn, a_later_incident, hypothesis_id=candidate.id,
                                           action_type=action_type, subject=subject,
                                           at=utc_now(), subject_of=None,
                                                                   planned=None)

        found = (isinstance(answered, Claimed) if is_refused_for is NOBODY
                 else answered == SubjectOpen(open_in=is_refused_for))

        if not found:
            wanted = ("claimed" if is_refused_for is NOBODY
                      else f"refused, naming [{is_refused_for}]")
            raise AssertionError(
                f"Expected a later claim on [{subject}] {wanted}, got [{answered}]."
            )

        return True

    return assertion


def _withdrawn_by_a_person(incident_id: str) -> None:
    """Withdrawn as a person withdraws one: on a connection of their own, and
    committed before the worker next asks how the incident stands."""
    with connect_from_env() as withdrawing:
        incidents.withdraw(withdrawing, incident_id, at=utc_now())


def _resolved_by_a_person(incident_id: str) -> None:
    """Resolved as a person resolves one: on a connection of their own, and
    committed before the worker next asks how the incident stands."""
    with connect_from_env() as resolving:
        incidents.resolve(resolving, incident_id, at=utc_now())


# What the claim that finds a run taken back says in the log.
A_RUN_TAKEN_BACK = "earlier claims of this run ended with nothing settled"

# Why an incident is not walked, once its run was taken back too often - and what
# is added once nothing is put back for it either.
NOT_WALKED_AGAIN = (
    "TakenBackTooOften: the worker died, or could not record how the run ended, {times} "
    "times, so the incident was not walked again"
)
NOTHING_PUT_BACK = f"{NOT_WALKED_AGAIN}, and this time nothing was put back"

# What the account says of an incident's changes where it says nothing of them.
NOTHING_SAID: list[Undone] = []


def _taken_back(conn: psycopg.Connection, incident_id: str, *, times: int) -> None:
    """The incident's run claimed `times` times by workers that stopped and settled
    nothing: its next claim takes it back for the last of those times."""
    for _ in range(times):
        _claimed_by_a_worker_that_was_killed(conn, incident_id)
        conn.commit()


def _claimed_by_a_worker_that_was_killed(conn: psycopg.Connection, incident_id: str) -> Run:
    """The incident's run, claimed for a lease that is already over."""
    claimed = runs.claim(conn, "worker-that-was-killed", A_LEASE_ALREADY_OVER)

    if claimed is None or claimed.incident_id != incident_id:
        raise AssertionError(
            f"Expected the run of incident [{incident_id}] to be the one claimed, got {claimed}."
        )

    return claimed


def _requeued_by_its_own_claims(conn: psycopg.Connection, *, times: int) -> None:
    """The oldest run waiting claimed `times` times, each claim having asked for a
    later try whose wait is already over."""
    for _ in range(times):
        claimed = runs.claim(conn, "worker-whose-model-was-out-of-reach", A_GENEROUS_LEASE)
        assert claimed is not None

        if not runs.try_again_later(conn, claimed, A_WAIT_ALREADY_OVER, though_withdrawn=False):
            raise AssertionError(
                f"Expected the claim to hold its run still and requeue it, and it had lost "
                f"{claimed}."
            )

        conn.commit()


def _given_back(conn: psycopg.Connection, *, times: int, holding: str | None = None) -> None:
    """The oldest run waiting claimed `times` times, each claim's worker having been
    told to stop and given it back - `holding` why its walk failed, where given."""
    for _ in range(times):
        claimed = runs.claim(conn, "worker-told-to-stop", A_GENEROUS_LEASE)
        assert claimed is not None

        if holding is not None:
            runs.record_the_failure(conn, claimed, holding)

        if not runs.hand_back(conn, claimed):
            raise AssertionError(
                f"Expected the claim to hold its run still and give it back, and it had lost "
                f"{claimed}."
            )

        conn.commit()


def _a_worker(walk: Callable[[str], None]) -> worker.Worker:
    """A worker as its process holds one, putting nothing back."""
    return worker.Worker(
        connections=connect_from_env,
        walk=walk,
        unwind=_an_unwind_that_must_not_be_called(),
        ended_by_a_person=ended_by_a_person_via(connect_from_env),
        ask_after=_nothing_to_ask,
        holding=Holding(),
        settings=DONT_CARE_RUN_SETTINGS
    )


@contextmanager
def _a_worker_held_in_its_walk() -> Iterator[tuple[worker.Worker, Callable[[], None]]]:
    """A worker walking a new incident on a thread of its own, its walk waiting for an
    answer - and what lets it have that answer and waits until it has ended."""
    walking = threading.Event()
    answered = threading.Event()

    def walk_until_answered(dont_care_incident_id: str) -> None:
        walking.set()
        answered.wait()

    with connect_from_env() as conn:
        _a_queued_incident(conn)

    held = _a_worker(walk=walk_until_answered)
    taking = threading.Thread(target=held.take_a_run, daemon=True)

    def its_end() -> None:
        answered.set()
        taking.join(LONG_ENOUGH_TO_END)

        if taking.is_alive():
            raise AssertionError("Expected the worker told to stop to end once its walk had its "
                                 "answer, and it was still going.")

    taking.start()

    if not walking.wait(LONG_ENOUGH_TO_END):
        raise AssertionError("Expected the worker to be walking its incident, and it never was.")

    try:
        yield held, its_end
    finally:
        answered.set()
        taking.join(LONG_ENOUGH_TO_END)


def _the_incident_of_the_only_run(conn: psycopg.Connection) -> str:
    """The incident whose run is the one there is."""
    [run] = runs.get_unsettled_runs(conn)
    conn.rollback()

    return run.incident_id


def _the_second_claim_was_walking_it_still(
    found: list[tuple[str | None, int]]
) -> Assertion[bool]:
    def assertion(_took_work: object) -> bool:
        if found != [(runs.RunState.RUNNING, 2)]:
            raise AssertionError(
                f"Expected the run still running under its second claim once the first "
                f"worker's walk had ended, got (state, claim) {found}."
            )

        return True

    return assertion


def _the_run_waits_to_be_taken(conn: psycopg.Connection, incident_id: str) -> Assertion[bool]:
    def assertion(_took_work: object) -> bool:
        run = runs.get_run_for_incident(conn, incident_id)

        if run is None or run.state != runs.RunState.QUEUED:
            raise AssertionError(
                f"Expected the run left for another worker to take, got "
                f"[{None if run is None else run.state}]."
            )

        return True

    return assertion


def _a_flag_was_changed_for(incident_id: str) -> None:
    """A change the incident's walk made and nobody has judged, committed."""
    with connect_from_env() as walking:
        _a_change_made_on(walking, incident_id, REVERT_FEATURE_FLAG, SOME_FLAG)


def _it_ended(incident_id: str, ending: IncidentStatus) -> None:
    """The incident ended: resolved as a person resolves one, or moved to an
    ending of its own walk's."""
    if ending is IncidentStatus.RESOLVED:
        _resolved_by_a_person(incident_id)
        return

    with connect_from_env() as walking:
        incidents.transition(walking, incident_id, ending, at=utc_now())


def _failed_and_never_settled(incident_id: str, reason: str) -> None:
    """The incident's run claimed by a worker that kept why its walk failed, and
    stopped before it had settled."""
    with connect_from_env() as stopping:
        claimed = _claimed_by_a_worker_that_was_killed(stopping, incident_id)

        if not runs.record_the_failure(stopping, claimed, reason):
            raise AssertionError(
                f"Expected the claim to hold its run still and keep why its walk failed, and "
                f"it had lost {claimed}."
            )


def _its_lease_ran_out(incident_id: str) -> None:
    """The lease of the worker holding the incident's run, over."""
    with connect_from_env() as conn:
        conn.execute("UPDATE incident_run SET leased_until = now() + %s WHERE incident_id = %s",
                     (A_LEASE_ALREADY_OVER, incident_id))


def _it_came_to(incident_id: str, ending: IncidentStatus | None) -> None:
    """What became of the incident while nobody worked its run: an ending, or
    nothing."""
    if ending is IncidentStatus.WITHDRAWN:
        _withdrawn_by_a_person(incident_id)
    elif ending is not None:
        _it_ended(incident_id, ending)


def _it_was_put_back_times(unwound: list[str], incident_id: str, times: int) -> Assertion[bool]:
    def assertion(_took_work: object) -> bool:
        if unwound != [incident_id] * times:
            raise AssertionError(
                f"Expected incident [{incident_id}] put back [{times}] times, got {unwound}."
            )

        return True

    return assertion


def _the_run_was_found_as(found: list[tuple[runs.RunState, str | None]],
                          expected: tuple[runs.RunState, str]) -> Assertion[bool]:
    def assertion(_took_work: object) -> bool:
        if found != [expected]:
            raise AssertionError(
                f"Expected the putting back to find its run as {expected} (state, reason), "
                f"once, got {found}."
            )

        return True

    return assertion


def _the_run_holds_no_failure(conn: psycopg.Connection, incident_id: str) -> Assertion[bool]:
    def assertion(_took_work: object) -> bool:
        run = runs.get_run_for_incident(conn, incident_id)

        if run is None or run.failure_reason is not None:
            raise AssertionError(
                f"Expected a run holding no failure, got "
                f"[{None if run is None else run.failure_reason}]."
            )

        return True

    return assertion


def _the_run_failed_saying(conn: psycopg.Connection,
                           incident_id: str,
                           reason: str) -> Assertion[bool]:
    """The reason whole, since one passed on is passed on as it stood."""
    def assertion(_took_work: object) -> bool:
        run = runs.get_run_for_incident(conn, incident_id)
        found = None if run is None else (run.state, run.failure_reason)

        if found != (runs.RunState.FAILED, reason):
            raise AssertionError(
                f"Expected the run [{runs.RunState.FAILED}] for exactly [{reason}], got [{found}]."
            )

        return True

    return assertion


def _it_was_not_walked(walked: list[str]) -> Assertion[bool]:
    def assertion(_took_work: object) -> bool:
        if walked:
            raise AssertionError(f"Expected the incident not to be walked, got {walked}.")

        return True

    return assertion


def _its_changes_are_said_and_kept_as(conn: psycopg.Connection,
                                      incident_id: str,
                                      expected: list[Undone]) -> Assertion[bool]:
    """What the account says became of each of its changes, and that the rows keep
    the same - one that keeps nothing being one nothing was said of."""
    def assertion(_took_work: object) -> bool:
        said = [event.outcome for event in events.get_by_incident(conn, incident_id)
                if isinstance(event, ChangeUndone)]
        kept = [taken.undone for taken in taken_actions.get_by_incident(conn, incident_id)
                if taken.undone is not None]

        if (said, kept) != (expected, expected):
            raise AssertionError(
                f"Expected its changes said and kept as {expected}, got them said as {said} "
                f"and kept as {kept}."
            )

        return True

    return assertion


def _it_was_escalated_saying(conn: psycopg.Connection,
                             incident_id: str,
                             reason: str) -> Assertion[bool]:
    """The one line the channel gets, whole: which limit was reached is in how it
    ends."""
    def assertion(_took_work: object) -> bool:
        said = [event.detail for event in events.get_by_incident(conn, incident_id)
                if isinstance(event, StatusChanged)
                and event.to_status == IncidentStatus.ESCALATED]
        expected = f"the walk stopped without finishing: {reason}"

        if said != [expected]:
            raise AssertionError(
                f"Expected one line escalating the incident, saying [{expected}], got {said}."
            )

        return True

    return assertion


def _nothing_was_put_back(unwound: list[str]) -> Assertion[bool]:
    def assertion(_took_work: object) -> bool:
        if unwound:
            raise AssertionError(f"Expected nothing put back, got {unwound}.")

        return True

    return assertion


def _an_unwind_told_its_run_was_lost() -> Callable[[str], None]:
    def unwind(dont_care_incident_id: str) -> None:
        raise RunLost("a newer claim holds this run")

    return unwind


def _the_run_is_held_by(conn: psycopg.Connection,
                        incident_id: str,
                        holder: str) -> Assertion[bool]:
    def assertion(_took_work: object) -> bool:
        run = runs.get_run_for_incident(conn, incident_id)

        if run is None or run.state != runs.RunState.RUNNING or run.claimed_by != holder:
            raise AssertionError(
                f"Expected the run still running, held by [{holder}], got "
                f"[{None if run is None else (run.state, run.claimed_by)}]."
            )

        return True

    return assertion


def _the_incident_was_not_escalated(conn: psycopg.Connection,
                                    incident_id: str) -> Assertion[bool]:
    def assertion(_took_work: object) -> bool:
        incident = incidents.get(conn, incident_id)

        if incident is None or incident.status is IncidentStatus.ESCALATED:
            raise AssertionError(
                f"Expected a lost run's incident not to be escalated, got "
                f"[{None if incident is None else incident.status}]."
            )

        return True

    return assertion


def _it_was_never_logged(caplog: pytest.LogCaptureFixture, message: str) -> Assertion[bool]:
    def assertion(_took_work: object) -> bool:
        if any(record.getMessage() == message for record in caplog.records):
            raise AssertionError(f"Expected a lost run never to log [{message}], and it did.")

        return True

    return assertion


def _no_second_worker_took_the_run(taken: list[str]) -> Assertion[bool]:
    """That nobody could claim the run while its own worker was still walking it.

    Asserted as what a second worker *got* rather than as a lease timestamp: a
    renewal that moved the deadline but not far enough would satisfy a test
    reading the column and still hand the run away.
    """
    def assertion(dont_care_took_work: object) -> bool:
        if taken:
            raise AssertionError(
                f"Expected the run to stay claimed while it was walked; a second "
                f"worker took {taken}."
            )

        return True

    return assertion


def _the_run_is_failed(conn: psycopg.Connection,
                       incident_id: str,
                       reason: str) -> Assertion[bool]:
    def assertion(_took_work: object) -> bool:
        run = runs.get_run_for_incident(conn, incident_id)

        if run is None:
            raise AssertionError(f"No run found for incident [{incident_id}].")

        if run.state != runs.RunState.FAILED:
            raise AssertionError(
                f"Expected the run to be recorded as [{runs.RunState.FAILED}], "
                f"got [{run.state}]."
            )

        if run.failure_reason is None or reason not in run.failure_reason:
            raise AssertionError(
                f"Expected the recorded reason to say [{reason}], got "
                f"[{run.failure_reason}]."
            )

        return True

    return assertion


def _the_incident_is(conn: psycopg.Connection,
                     incident_id: str,
                     expected: IncidentStatus) -> Assertion[bool]:
    """The status a person reading the incident would see.

    Stated positively, unlike `_the_incident_was_not_called_resolved` beside it.
    That one rules out the single wrong answer a resolved incident would be, and
    passes for every status including the one this exists to refuse - an
    incident left in the phase its walk died in.
    """
    def assertion(_took_work: object) -> bool:
        incident = incidents.get(conn, incident_id)

        if incident is None:
            raise AssertionError(f"No incident found with id [{incident_id}].")

        if incident.status != expected:
            raise AssertionError(
                f"Expected incident [{incident_id}] to be [{expected}], and it "
                f"is [{incident.status}] - so a walk that stopped without "
                f"finishing has left it reading as work in progress that "
                f"nothing is going to pick up."
            )

        return True

    return assertion


def _the_incident_was_not_called_resolved(conn: psycopg.Connection,
                                          incident_id: str) -> Assertion[bool]:
    def assertion(_took_work: object) -> bool:
        incident = incidents.get(conn, incident_id)

        if incident is None:
            raise AssertionError(f"No incident found with id [{incident_id}].")

        if incident.status == IncidentStatus.RESOLVED:
            raise AssertionError(
                "Expected an incident whose walk failed not to be recorded as "
                "resolved."
            )

        return True

    return assertion


def _the_worker_reports_it_took_work() -> Assertion[bool]:
    def assertion(took_work: object) -> bool:
        if took_work is not True:
            raise AssertionError(
                f"Expected the worker to report it took a run, got [{took_work!r}]."
            )

        return True

    return assertion


def _the_worker_reports_it_found_nothing() -> Assertion[bool]:
    def assertion(took_work: object) -> bool:
        if took_work is not False:
            raise AssertionError(
                f"Expected the worker to report an empty queue, got [{took_work!r}]."
            )

        return True

    return assertion


def _the_incident_walked_was(walked: list[str], incident_id: str) -> Assertion[bool]:
    def assertion(_took_work: object) -> bool:
        if walked != [incident_id]:
            raise AssertionError(
                f"Expected the worker to walk incident [{incident_id}] exactly "
                f"once, got {walked}."
            )

        return True

    return assertion


def _the_run_is_done(conn: psycopg.Connection, incident_id: str) -> Assertion[bool]:
    def assertion(_took_work: object) -> bool:
        run = runs.get_run_for_incident(conn, incident_id)

        if run is None:
            raise AssertionError(f"No run found for incident [{incident_id}].")

        if run.state != runs.RunState.DONE:
            raise AssertionError(
                f"Expected the walked run to be settled as "
                f"[{runs.RunState.DONE}], got [{run.state}]."
            )

        if run.claimed_by is not None:
            raise AssertionError(
                f"Expected a settled run to be held by nobody, got "
                f"[{run.claimed_by}]."
            )

        return True

    return assertion


@pytest.mark.component
@pytest.mark.parametrize("met", [
    # A change a newer Argus wrote, which a worker of that release can put back.
    pytest.param(NewerShape("shape 2 of [undo-descriptor], and this reader knows up to 1"),
                 id="a-newer-change"),
    # A new version of the write server is some seconds of this.
    pytest.param(WriteTierUnreachable("no session"), id="the-write-server-away")
])
def test_a_put_back_a_later_try_may_finish_waits_though_its_incident_is_withdrawn(
    met: Exception, a_clean_database: None
) -> None:
    # A withdrawal ends any other wait, but this one is its own work's: taken again at
    # once, its tries would be gone before what it waits for came.
    dont_care_worker = "a-worker"

    with connect_from_env() as conn:
        incident_id = _an_incident_mid_walk(conn)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                calling(lambda: _withdrawn_by_a_person(incident_id)),
                calling(lambda: _taken_by_a_worker_whose_unwind_fails_with(met))
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=_a_walk_that_must_not_be_called(),
                    unwind=_an_unwind_that_must_not_be_called(),
                    **_taken_with(trying_again=SOME_TRYING_AGAIN)
                )
            ) \
            .then(all_of(
                _the_worker_reports_it_found_nothing(),
                _the_run_waits_to_be_tried_again(conn, incident_id, retries=1)
            ))


@pytest.mark.component
def test_a_last_try_that_finds_the_write_server_away_leaves_its_run_claimed(
    a_clean_database: None
) -> None:
    # Waiting in line, it would be a try more than the run has.
    some_worker = "a-worker"

    with connect_from_env() as conn:
        incident_id = _an_incident_mid_walk(conn)
        _requeued_before(conn, incident_id, SOME_TRYING_AGAIN.attempts - 1)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                calling(lambda: _withdrawn_by_a_person(incident_id))
            ) \
            .when(attempting(lambda: worker.take_one_run(
                some_worker,
                A_GENEROUS_LEASE,
                walk=_a_walk_that_must_not_be_called(),
                unwind=_an_unwind_failing_with(WriteTierUnreachable("no session")),
                **_taken_with(trying_again=SOME_TRYING_AGAIN)
            ))) \
            .then(all_of(
                an_error_was_raised(WriteTierUnreachable),
                _the_run_is_held_by(conn, incident_id, some_worker)
            ))


@pytest.mark.component
def test_changes_a_last_try_could_not_put_back_are_put_back_by_the_next_claim(
    a_clean_database: None
) -> None:
    # Settled there, the withdrawn incident's changes would stand with nobody coming to
    # put them back.
    dont_care_worker = "a-worker"
    put_back: list[str] = []

    with connect_from_env() as conn:
        incident_id = _an_incident_mid_walk(conn)
        _requeued_before(conn, incident_id, SOME_TRYING_AGAIN.attempts - 1)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                calling(lambda: _withdrawn_by_a_person(incident_id)),
                calling(attempting(lambda: worker.take_one_run(
                    "a-worker-whose-write-server-is-away",
                    A_GENEROUS_LEASE,
                    walk=_a_walk_that_must_not_be_called(),
                    unwind=_an_unwind_failing_with(WriteTierUnreachable("no session")),
                    **_taken_with(trying_again=SOME_TRYING_AGAIN)
                ))),
                calling(lambda: _its_lease_ran_out(incident_id))
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=_a_walk_that_must_not_be_called(),
                    unwind=_an_unwind_recording_what_it_was_given(put_back),
                    **_taken_with(trying_again=SOME_TRYING_AGAIN)
                )
            ) \
            .then(all_of(
                _the_worker_reports_it_took_work(),
                _the_incident_unwound_was(put_back, incident_id),
                _the_run_is_failed(conn, incident_id, "WriteTierUnreachable")
            ))


@pytest.mark.component
def test_a_withdrawal_ends_the_wait_of_a_walk_that_failed(a_clean_database: None) -> None:
    # What the walk changed stays on the live system for as long as the run waits.
    dont_care_worker = "a-worker"
    put_back: list[str] = []

    with connect_from_env() as conn:
        incident_id = _an_incident_mid_walk(conn)
        conn.commit()  # the worker claims it on a connection of its own

        Scenario() \
            .given(
                calling(lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=_a_walk_that_claims_an_action_and_fails(failing_with=THE_MODEL_OUT_OF_REACH),
                    unwind=_an_unwind_that_must_not_be_called(),
                    **_taken_with(trying_again=SOME_TRYING_AGAIN)
                )),
                calling(lambda: _withdrawn_by_a_person(incident_id))
            ) \
            .when(
                lambda: worker.take_one_run(
                    dont_care_worker,
                    A_GENEROUS_LEASE,
                    walk=_a_walk_that_must_not_be_called(),
                    unwind=_an_unwind_recording_what_it_was_given(put_back),
                    **_taken_with(trying_again=SOME_TRYING_AGAIN)
                )
            ) \
            .then(all_of(
                _the_worker_reports_it_took_work(),
                _the_incident_unwound_was(put_back, incident_id),
                _the_run_is_done(conn, incident_id)
            ))


@pytest.mark.component
def test_the_rules_that_joined_an_incident_are_asked_once_its_walk_is_over(
    a_clean_database: None
) -> None:
    # Asked while the incident goes on, a rule would answer before its fault was repaired.
    in_order: list[str] = []

    def ask(incident_id: str, /, *, last_try: bool) -> WhatWasAnswered:
        in_order.append(f"asked of {incident_id}")
        return WhatWasAnswered()

    with connect_from_env() as conn:
        incident_id = _a_queued_incident(conn)

        Scenario() \
            .when(
                lambda: _taken_once(walk=lambda walked: in_order.append(f"walked {walked}"),
                                    ask_after=ask)
            ) \
            .then(all_of(
                _in_order_were(in_order, [f"walked {incident_id}", f"asked of {incident_id}"]),
                _the_run_is_done(conn, incident_id)
            ))


@pytest.mark.component
@pytest.mark.parametrize(("retries_before", "last_try"), [
    (0, False), (SOME_TRYING_AGAIN.attempts - 1, True)
], ids=["a-later-try-may-come", "its-last"])
@pytest.mark.parametrize("walk_fails", [False, True], ids=["finished", "failed"])
def test_whoever_asks_the_rules_is_told_whether_a_later_try_may_come(
    a_clean_database: None, retries_before: int, *, last_try: bool, walk_fails: bool
) -> None:
    # An alert only a newer Argus reads is left to it while one may still claim the run.
    ask_after = create_autospec(AskAfter, instance=True, return_value=WhatWasAnswered())

    with connect_from_env() as conn:
        incident_id = _a_queued_incident(conn)
        _requeued_before(conn, incident_id, retries_before)

        Scenario() \
            .when(
                lambda: _taken_once(walk=(_a_walk_failing_with(LookupError("no such rule"))
                                          if walk_fails else _a_walk_with_nothing_to_do),
                                    ask_after=ask_after, trying_again=SOME_TRYING_AGAIN)
            ) \
            .then(
                _it_was_asked_once(ask_after, incident_id, last_try=last_try)
            )


@pytest.mark.component
@pytest.mark.parametrize("walk_fails", [False, True], ids=["finished", "failed"])
def test_an_alert_whose_rule_still_fires_is_taken_up_as_the_run_settles(
    a_clean_database: None, *, walk_fails: bool
) -> None:
    with connect_from_env() as conn:
        incident_id = _an_incident_another_rule_joined(conn)

        Scenario() \
            .when(
                lambda: _taken_once(walk=(_a_walk_failing_with(LookupError("no such rule"))
                                          if walk_fails else _a_walk_ending_it_as_mitigated),
                                    ask_after=_every_rule_says(JoinedAlertOutcome.STILL_FIRING))
            ) \
            .then(all_of(
                _the_run_failed_saying(conn, incident_id, SOME_REASON) if walk_fails
                else _the_run_is_done(conn, incident_id),
                _the_joined_alert_was_settled_as(conn, incident_id,
                                                 JoinedAlertOutcome.STILL_FIRING),
                _an_incident_of_its_own_waits_to_be_walked(conn, incident_id)
            ))


@pytest.mark.component
def test_a_run_waits_in_line_while_a_rule_still_has_time_to_stop(a_clean_database: None) -> None:
    # In line and not in a worker's hands: a rule may take twenty minutes, and other
    # incidents are waiting.
    some_time_left = timedelta(minutes=4)

    with connect_from_env() as conn:
        incident_id = _an_incident_another_rule_joined(conn)

        Scenario() \
            .when(
                lambda: _taken_once(
                    walk=_a_walk_ending_it_as_mitigated,
                    ask_after=_every_rule_says(JoinedAlertOutcome.STILL_FIRING,
                                               wait=some_time_left)
                )
            ) \
            .then(all_of(
                _the_run_waits_to_be_tried_again(conn, incident_id, retries=0),
                _the_run_waits_about(conn, incident_id, some_time_left),
                _no_joined_alert_was_settled(conn, incident_id)
            ))


@pytest.mark.component
def test_the_claim_after_a_rule_s_time_is_over_asks_it_again_and_settles(
    a_clean_database: None
) -> None:
    with connect_from_env() as conn:
        incident_id = _an_incident_another_rule_joined(conn)

        Scenario() \
            .given(
                calling(lambda: _taken_once(
                    walk=_a_walk_ending_it_as_mitigated,
                    ask_after=_every_rule_says(JoinedAlertOutcome.STILL_FIRING,
                                               wait=A_WAIT_ALREADY_OVER)
                ))
            ) \
            .when(
                lambda: _taken_once(walk=_a_walk_with_nothing_to_do,
                                    ask_after=_every_rule_says(JoinedAlertOutcome.STOPPED))
            ) \
            .then(all_of(
                _the_run_is_done(conn, incident_id),
                _the_joined_alert_was_settled_as(conn, incident_id, JoinedAlertOutcome.STOPPED),
                _only_one_incident_exists(conn)
            ))


@pytest.mark.component
def test_a_failed_run_that_waited_for_a_rule_is_settled_as_failed_and_not_walked_again(
    a_clean_database: None
) -> None:
    with connect_from_env() as conn:
        incident_id = _an_incident_another_rule_joined(conn)

        Scenario() \
            .given(
                calling(lambda: _taken_once(
                    walk=_a_walk_failing_with(LookupError("no such rule")),
                    ask_after=_every_rule_says(JoinedAlertOutcome.STILL_FIRING,
                                               wait=A_WAIT_ALREADY_OVER)
                ))
            ) \
            .when(
                lambda: _taken_once(walk=_a_walk_that_must_not_be_called(),
                                    ask_after=_every_rule_says(JoinedAlertOutcome.STOPPED))
            ) \
            .then(all_of(
                _the_run_failed_saying(conn, incident_id, SOME_REASON),
                _the_joined_alert_was_settled_as(conn, incident_id, JoinedAlertOutcome.STOPPED)
            ))


@pytest.mark.component
def test_a_failed_run_whose_rules_could_not_be_asked_still_fails_and_has_their_alerts_taken_up(
    a_clean_database: None
) -> None:
    with connect_from_env() as conn:
        incident_id = _an_incident_another_rule_joined(conn)

        Scenario() \
            .when(
                lambda: _taken_once(walk=_a_walk_failing_with(LookupError("no such rule")),
                                    ask_after=_an_asking_failing_with(RuntimeError("a bug")))
            ) \
            .then(all_of(
                _the_run_failed_saying(conn, incident_id, SOME_REASON),
                _the_joined_alert_was_settled_as(conn, incident_id,
                                                 JoinedAlertOutcome.COULD_NOT_BE_ASKED,
                                                 because="RuntimeError: a bug"),
                _an_incident_of_its_own_waits_to_be_walked(conn, incident_id)
            ))


@pytest.mark.component
@pytest.mark.parametrize("met", [
    pytest.param(StoreUnavailable("no database", sqlstate=None), id="the-database-away"),
    pytest.param(NewerShape("shape 9 of [alert]"), id="an-alert-of-a-newer-argus")
])
def test_a_failed_run_whose_asking_a_later_try_may_get_past_is_left_unsettled(
    a_clean_database: None, met: Exception
) -> None:
    some_worker = "a-worker"

    with connect_from_env() as conn:
        incident_id = _an_incident_another_rule_joined(conn)

        Scenario() \
            .when(attempting(
                lambda: _taken_once(walk=_a_walk_failing_with(LookupError("no such rule")),
                                    ask_after=_an_asking_failing_with(met),
                                    claimed_by=some_worker)
            )) \
            .then(all_of(
                an_error_was_raised(type(met)),
                _the_run_is_held_by(conn, incident_id, some_worker),
                _no_joined_alert_was_settled(conn, incident_id)
            ))


@pytest.mark.component
def test_a_finished_run_whose_joined_alert_only_a_newer_argus_reads_is_requeued_for_it(
    a_clean_database: None
) -> None:
    with connect_from_env() as conn:
        incident_id = _an_incident_another_rule_joined(conn)

        Scenario() \
            .when(
                lambda: _taken_once(walk=_a_walk_ending_it_as_mitigated,
                                    ask_after=_an_asking_failing_with(
                                        NewerShape("shape 9 of [alert]")),
                                    trying_again=SOME_TRYING_AGAIN)
            ) \
            .then(all_of(
                _the_run_waits_to_be_tried_again(conn, incident_id, retries=1),
                _no_joined_alert_was_settled(conn, incident_id)
            ))


@pytest.mark.component
@pytest.mark.parametrize(("retries_before", "is_settled"), [
    (0, False), (SOME_TRYING_AGAIN.attempts - 1, True)
], ids=["a-later-try-may-come", "its-last"])
def test_an_alert_a_newer_argus_wrote_since_the_asking_is_settled_on_the_last_try_alone(
    a_clean_database: None, retries_before: int, *, is_settled: bool
) -> None:
    # It arrived between the two, so the asking said nothing of it.
    some_worker = "a-worker"

    with connect_from_env() as conn:
        incident_id = _an_incident_another_rule_joined(conn)
        _requeued_before(conn, incident_id, retries_before)
        conn.execute("UPDATE joined_alert SET shape = 999")
        conn.commit()

        Scenario() \
            .when(attempting(
                lambda: _taken_once(walk=_a_walk_ending_it_as_mitigated,
                                    ask_after=_nothing_to_ask, claimed_by=some_worker,
                                    trying_again=SOME_TRYING_AGAIN)
            )) \
            .then(
                all_of(
                    _the_run_is_done(conn, incident_id),
                    _the_account_says_it_became(conn, incident_id,
                                                JoinedAlertOutcome.COULD_NOT_BE_READ)
                ) if is_settled else all_of(
                    an_error_was_raised(NewerShape),
                    _the_run_is_held_by(conn, incident_id, some_worker),
                    _no_joined_alert_was_settled(conn, incident_id)
                )
            )


@pytest.mark.component
def test_a_run_lost_while_its_rules_were_asked_leaves_their_alerts_to_the_new_holder(
    a_clean_database: None
) -> None:
    def ask(incident_id: str, /, *, last_try: bool) -> WhatWasAnswered:
        _the_run_taken_from_under_it(incident_id)

        return _every_rule_says(JoinedAlertOutcome.STILL_FIRING)(incident_id, last_try=last_try)

    with connect_from_env() as conn:
        incident_id = _an_incident_another_rule_joined(conn)

        Scenario() \
            .when(
                lambda: _taken_once(walk=_a_walk_ending_it_as_mitigated, ask_after=ask)
            ) \
            .then(all_of(
                _the_run_is_held_by(conn, incident_id, THE_WORKER_THAT_TOOK_IT_BACK),
                _no_joined_alert_was_settled(conn, incident_id),
                _only_one_incident_exists(conn)
            ))


@pytest.mark.component
def test_the_alerts_of_a_withdrawn_incident_are_left_with_the_person_and_open_nothing(
    a_clean_database: None
) -> None:
    with connect_from_env() as conn:
        incident_id = _an_incident_another_rule_joined(conn)

        Scenario() \
            .given(
                calling(lambda: _withdrawn_by_a_person(incident_id))
            ) \
            .when(
                lambda: _taken_once(walk=_a_walk_that_must_not_be_called(),
                                    unwind=_an_unwind_recording_what_it_was_given([]),
                                    ask_after=_nothing_to_ask)
            ) \
            .then(all_of(
                _the_run_is_done(conn, incident_id),
                _the_joined_alert_was_settled_as(conn, incident_id,
                                                 JoinedAlertOutcome.LEFT_WITH_THE_PERSON),
                _only_one_incident_exists(conn)
            ))


@pytest.mark.component
def test_what_became_of_a_joined_alert_is_logged_once_it_is_settled(
    a_clean_database: None, caplog: pytest.LogCaptureFixture
) -> None:
    with connect_from_env() as conn:
        _an_incident_another_rule_joined(conn)

        Scenario() \
            .given(
                calling(lambda: caplog.set_level(logging.INFO))
            ) \
            .when(
                lambda: _taken_once(walk=_a_walk_ending_it_as_mitigated,
                                    ask_after=_every_rule_says(JoinedAlertOutcome.STOPPED))
            ) \
            .then(
                one_record_was_logged(caplog, THE_WORKER, logging.INFO,
                                      "alert that had joined the incident settled",
                                      values={"rule": THE_JOINED_ALERT.rule,
                                              "became": JoinedAlertOutcome.STOPPED,
                                              "taken_up_by": None})
            )


# Of another rule than the one the incident was opened for.
THE_JOINED_ALERT = Alert(service="kuki-service", alert_name="HighLatency", rule="latency-rule")


def _taken_once(walk: Callable[[str], None],
                *,
                unwind: Callable[[str], None] | None = None,
                claimed_by: str = "dont-care-worker",
                **instead: Unpack[_Instead]) -> bool:
    """A run taken by one worker, its unwind one with nothing to put back unless a case
    names another."""
    return worker.take_one_run(
        claimed_by, A_GENEROUS_LEASE, walk=walk,
        unwind=unwind if unwind is not None else _a_walk_with_nothing_to_do,
        **_taken_with(**instead)
    )


def _nothing_to_ask(dont_care_incident_id: str, /, *, last_try: bool) -> WhatWasAnswered:
    """What asking comes to where no alert joined the incident."""
    return WhatWasAnswered()


def _every_rule_says(
    became: Literal[JoinedAlertOutcome.STOPPED, JoinedAlertOutcome.STILL_FIRING],
    wait: timedelta | None = None
) -> AskAfter:
    """Every rule that joined answering the same, with `wait` left for one of them."""
    def ask(incident_id: str, /, *, last_try: bool) -> WhatWasAnswered:
        joined = incident_reads_over(connect_from_env).joined_alerts_to_ask_after(incident_id)

        return WhatWasAnswered([RuleAnswer(each, became) for each in joined], wait=wait)

    return ask


def _an_asking_failing_with(failure: Exception) -> AskAfter:
    def ask(dont_care_incident_id: str, /, *, last_try: bool) -> WhatWasAnswered:
        raise failure

    return ask


def _a_walk_ending_it_as_mitigated(incident_id: str) -> None:
    _it_ended(incident_id, IncidentStatus.MITIGATED)


def _an_incident_another_rule_joined(conn: psycopg.Connection) -> str:
    """An incident waiting to be walked, which `THE_JOINED_ALERT` has joined, committed."""
    incident_id = _a_queued_incident(conn)
    joined_alerts.keep(conn, incident_id, THE_JOINED_ALERT, at=utc_now())
    conn.commit()

    return incident_id


def _in_order_were(happened: list[str], expected: list[str]) -> Assertion[bool]:
    def assertion(_took_work: object) -> bool:
        if happened != expected:
            raise AssertionError(f"Expected [{expected}] in that order, got [{happened}].")

        return True

    return assertion


def _it_was_asked_once(ask_after: Mock, incident_id: str, *, last_try: bool) -> Assertion[bool]:
    def assertion(_took_work: object) -> bool:
        expected = [call(incident_id, last_try=last_try)]

        if ask_after.call_args_list != expected:
            raise AssertionError(f"Expected the rules to be asked by the calls [{expected}], "
                                 f"got [{ask_after.call_args_list}].")

        return True

    return assertion


def _what_was_said_of_joined_alerts(conn: psycopg.Connection,
                                    incident_id: str) -> list[JoinedAlertSettled]:
    return [event for event in events.get_by_incident(conn, incident_id)
            if isinstance(event, JoinedAlertSettled)]


def _the_joined_alert_was_settled_as(conn: psycopg.Connection,
                                     incident_id: str,
                                     became: JoinedAlertOutcome,
                                     *,
                                     because: str | None = None) -> Assertion[bool]:
    """Said once on the incident's account, by the alert's own name, and left to be asked
    after no longer."""
    def assertion(_took_work: object) -> bool:
        said = [(each.alert_name, each.became, each.because)
                for each in _what_was_said_of_joined_alerts(conn, incident_id)]
        left = joined_alerts.get_unsettled_by_incident(conn, incident_id)

        if said != [(THE_JOINED_ALERT.alert_name, became, because)] or left:
            raise AssertionError(
                f"Expected the joined alert settled as [{became}] because [{because}], got "
                f"[{said}] said and [{left}] left unsettled."
            )

        return True

    return assertion


def _the_account_says_it_became(conn: psycopg.Connection,
                                incident_id: str,
                                became: JoinedAlertOutcome) -> Assertion[Any]:
    def assertion(_took_work: object) -> bool:
        said = [each.became for each in _what_was_said_of_joined_alerts(conn, incident_id)]

        if said != [became]:
            raise AssertionError(f"Expected the account to say it became [{became}], got "
                                 f"[{said}].")

        return True

    return assertion


def _no_joined_alert_was_settled(conn: psycopg.Connection, incident_id: str) -> Assertion[Any]:
    def assertion(_took_work: object) -> bool:
        said = _what_was_said_of_joined_alerts(conn, incident_id)
        kept = conn.execute("SELECT settled_at FROM joined_alert").fetchall()

        if said or kept != [(None,)]:
            raise AssertionError(f"Expected the joined alert kept unsettled and nothing said, "
                                 f"got [{said}] said and settled at [{kept}].")

        return True

    return assertion


def _an_incident_of_its_own_waits_to_be_walked(conn: psycopg.Connection,
                                               incident_id: str) -> Assertion[bool]:
    """That the incident said to take the joined alert up was opened for it, with its walk
    in line."""
    def assertion(_took_work: object) -> bool:
        taken_up_by = [each.taken_up_by
                       for each in _what_was_said_of_joined_alerts(conn, incident_id)]
        opened: object = "none"

        if len(taken_up_by) == 1 and taken_up_by[0] is not None:
            incident = incidents.get(conn, taken_up_by[0])
            run = runs.get_run_for_incident(conn, taken_up_by[0])
            opened = (incident.alert if incident is not None else None,
                      run.state if run is not None else None)

        if opened != (THE_JOINED_ALERT, runs.RunState.QUEUED):
            raise AssertionError(f"Expected an incident for [{THE_JOINED_ALERT}] waiting to be "
                                 f"walked, got [{opened}].")

        return True

    return assertion


def _taken_by_a_worker_whose_unwind_fails_with(met: Exception) -> None:
    """The run taken once, by a worker that could not put back what there was."""
    worker.take_one_run(
        "a-worker-that-could-not-put-it-back",
        A_GENEROUS_LEASE,
        walk=_a_walk_that_must_not_be_called(),
        unwind=_an_unwind_failing_with(met),
        **_taken_with(trying_again=SOME_TRYING_AGAIN)
    )


def _an_incident_mid_walk(conn: psycopg.Connection) -> str:
    """An incident a walk had taken as far as mitigating, its run waiting to be
    taken up again."""
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
    incidents.transition(conn, incident_id, IncidentStatus.MITIGATING, at=utc_now())
    runs.enqueue(conn, incident_id)
    conn.commit()

    return incident_id


def _its_alert_cannot_be_read(conn: psycopg.Connection, incident_id: str) -> None:
    """Its stored alert holds nothing every alert has, at a shape the worker
    knows - so nobody can read it, rather than only a newer release."""
    conn.execute("UPDATE incident SET alert_payload = '{}' WHERE id = %s", (incident_id,))
    conn.commit()


def _its_alert_was_written_by_a_newer_argus(conn: psycopg.Connection, incident_id: str) -> None:
    """Its stored alert is at a shape one on from any this release knows."""
    conn.execute("UPDATE incident SET shape = %s WHERE id = %s",
                 (RECORD_SHAPES.current(ALERT) + 1, incident_id))
    conn.commit()


def _it_stands_at_a_status_a_newer_argus_added(conn: psycopg.Connection,
                                               incident_id: str) -> None:
    conn.execute("UPDATE incident SET status = 'a-word-yet-to-come' WHERE id = %s",
                 (incident_id,))
    conn.commit()


def _a_walk_reading_its_incident() -> Callable[[str], None]:
    """A walk that reads the incident it was given, as every walk does first,
    and does nothing else."""
    def walk(incident_id: str) -> None:
        with connect_from_env() as conn:
            incidents.get(conn, incident_id)

    return walk


def _it_stands_at(conn: psycopg.Connection,
                  incident_id: str,
                  expected: IncidentStatus) -> Assertion[bool]:
    """The incident's status, read without the alert no reader here can read."""
    def assertion(_took_work: object) -> bool:
        standing = incidents.get_standing(conn, incident_id)
        found = None if standing is None else standing.status

        if found != expected:
            raise AssertionError(
                f"Expected incident [{incident_id}] to stand at [{expected}], got [{found}]."
            )

        return True

    return assertion


def _a_walk_that_must_not_be_called() -> Callable[[str], None]:
    def walk(incident_id: str) -> None:
        raise AssertionError(
            f"Expected a withdrawn incident not to be walked, got [{incident_id}]."
        )

    return walk


def _an_action_claimed_on(conn: psycopg.Connection, incident_id: str) -> None:
    """A claim on a candidate of the incident's, written by the real writer and
    answered by nothing - what a walk leaves when it stops mid-action."""
    candidate = a_determined_hypothesis(incident_id)
    hypotheses.record(conn, candidate)
    taken_actions.claim(conn, incident_id, hypothesis_id=candidate.id,
                        action_type=REVERT_FEATURE_FLAG, subject="dont-care-flag",
                        at=utc_now(), subject_of=None,
                                           planned=None)


def _a_walk_that_claims_an_action_and_fails(
    failing_with: Exception | None = None
) -> Callable[[str], None]:
    """A walk that stopped mid-action the way an unforeseen failure stops one -
    or as `failing_with` stops it: its claim written, and nothing after it."""
    def walk(incident_id: str) -> None:
        with connect_from_env() as conn:
            _an_action_claimed_on(conn, incident_id)

        raise failing_with if failing_with is not None else RuntimeError("dont care")

    return walk


def _told_in_turn(told: list[bool], expected: list[bool]) -> bool:
    """That the walk was walked once, told each time whether it was the last."""
    if told != expected:
        raise AssertionError(
            f"Expected the walk told whether it was its run's last try {expected}, got "
            f"{told}.")

    return True


def _requeued_before(conn: psycopg.Connection, incident_id: str, retries: int) -> None:
    """The incident's run as one already requeued `retries` times."""
    conn.execute("UPDATE incident_run SET retries = %s WHERE incident_id = %s",
                 (retries, incident_id))
    conn.commit()


def _the_run_waits_to_be_tried_again(conn: psycopg.Connection,
                                     incident_id: str,
                                     retries: int) -> Assertion[bool]:
    """Back in line after being requeued `retries` times, held by nobody, and not
    to be taken yet."""
    def assertion(_took_work: object) -> bool:
        run = runs.get_run_for_incident(conn, incident_id)
        found = None if run is None else (run.state, run.retries, run.claimed_by)
        waiting = run is not None and run.not_before is not None and run.not_before > utc_now()

        if found != (runs.RunState.QUEUED, retries, None) or not waiting:
            raise AssertionError(
                f"Expected the run queued again after [{retries}] retries, held by nobody and "
                f"waiting, got (state, retries, holder) [{found}] waiting until "
                f"[{None if run is None else run.not_before}]."
            )

        return True

    return assertion


def _the_run_waits_about(conn: psycopg.Connection,
                         incident_id: str,
                         wait: timedelta) -> Assertion[bool]:
    """Not to be taken for `wait` from the moment it was requeued, as the
    database's own clock reads it - give or take the moments this test took."""
    def assertion(_took_work: object) -> bool:
        with conn.cursor() as cursor:
            cursor.execute("SELECT not_before - now() FROM incident_run WHERE incident_id = %s",
                           (incident_id,))
            row = cursor.fetchone()

        left = None if row is None else row[0]

        if left is None or not wait - A_MOMENT_THE_TEST_TAKES < left <= wait:
            raise AssertionError(
                f"Expected the run requeued for [{wait}], and it has [{left}] left to wait."
            )

        return True

    return assertion


def _its_actions_are_seen_as(incident_id: str,
                             expected: list[ActionProgress]) -> Assertion[bool]:
    """How far each of the incident's actions got, as a connection of its own
    reads them - which only a committed settling shows."""
    def assertion(_took_work: object) -> bool:
        with connect_from_env() as conn:
            seen = [taken.progress for taken in taken_actions.get_by_incident(conn, incident_id)]

        if seen != expected:
            raise AssertionError(f"Expected the incident's actions seen as {expected}, "
                                 f"got {seen}.")

        return True

    return assertion


def _an_unwind_recording_what_it_was_given(unwound: list[str]) -> Callable[[str], None]:
    def unwind(incident_id: str) -> None:
        unwound.append(incident_id)

    return unwind


def _nothing_was_walked(walked: list[str]) -> Assertion[bool]:
    def assertion(_took_work: object) -> bool:
        if walked:
            raise AssertionError(
                f"Expected a withdrawn incident not to be walked, got {walked}."
            )

        return True

    return assertion


def _the_incident_unwound_was(unwound: list[str],
                              incident_id: str) -> Assertion[bool]:
    def assertion(_took_work: object) -> bool:
        if unwound != [incident_id]:
            raise AssertionError(
                f"Expected incident [{incident_id}] to be unwound exactly once, "
                f"got {unwound}."
            )

        return True

    return assertion


def _nothing_was_unwound(unwound: list[str]) -> Assertion[bool]:
    def assertion(_took_work: object) -> bool:
        if unwound:
            raise AssertionError(
                f"Expected nothing to be put back for an incident a person "
                f"resolved, got {unwound}."
            )

        return True

    return assertion


def _a_queued_incident(conn: psycopg.Connection) -> str:
    incident_id = incidents.create(conn, Alert(service="kuki-service",
                                               alert_name="HighErrorRate"), at=utc_now())
    runs.enqueue(conn, incident_id)
    conn.commit()

    return incident_id


def _connections_the_first_of_them_gone() -> Connections:
    """Connections to the database as a process's pool hands them out, the
    first of them - the loop's own - closed before it is handed over: a
    database gone from under the claim."""
    opened: list[psycopg.Connection] = []

    def connect() -> psycopg.Connection:
        conn = connect_from_env()

        if not opened:
            conn.close()

        opened.append(conn)

        return conn

    return translating(connect)


def _connections_that_claim_for_a_lost_run() -> Connections:
    """Connections to the database as a process's pool hands them out, on each of
    which a claim is refused as a lost run's write is: a temporary table of the
    queue's name stands before it there, refusing every change, and goes with the
    connection."""
    def connect() -> psycopg.Connection:
        conn = connect_from_env()
        conn.execute("CREATE TEMPORARY TABLE incident_run (LIKE public.incident_run)")
        conn.execute(
            "CREATE FUNCTION pg_temp.refused_for_a_lost_run() RETURNS trigger LANGUAGE plpgsql "
            "AS $$ BEGIN RAISE EXCEPTION 'the run was taken back' "
            f"USING ERRCODE = '{A_RUN_LOST}'; END $$"
        )
        conn.execute(
            "CREATE TRIGGER refused BEFORE UPDATE ON pg_temp.incident_run "
            "FOR EACH STATEMENT EXECUTE FUNCTION pg_temp.refused_for_a_lost_run()"
        )
        conn.commit()

        return conn

    return translating(connect)


def _the_store_was_out_of_reach_and_then_it_answered(expected: list[bool]
                                                     ) -> Assertion[list[Any]]:
    def assertion(passes: list[Any]) -> bool:
        first, *then = passes

        if not isinstance(first, StoreUnavailable) or then != expected:
            raise AssertionError(
                f"Expected a [{StoreUnavailable.__name__}] and then {expected}, got "
                f"[{type(first).__name__}: {first}] and then {then}."
            )

        return True

    return assertion


def _connections_refused_once_a_failure_is_recorded(refusal: Exception,
                                                    *, but: int = 0) -> Connections:
    """Connections to the database until a failure is on a run and `but` more were
    taken since, the next one refused as `refusal`, and connections again after:
    with none more, the refused one is the read of how the incident stood; with
    one, it is the settling's."""
    taken_since: list[bool] = []

    def connections() -> psycopg.Connection:
        conn = connect_from_env()

        if conn.execute("SELECT 1 FROM incident_run WHERE failure_reason IS NOT NULL").fetchone():
            taken_since.append(True)

            if len(taken_since) == but + 1:
                conn.close()
                raise refusal

        conn.commit()

        return conn

    return connections


def _readable_only_before_the_walk(
    refusal: Exception = AN_UNREADABLE_ENDING
) -> EndedByAPerson:
    """Nobody's ending when the run is claimed, and refused as `refusal` after."""
    asked: list[str] = []

    def ended_by_a_person(incident_id: str, /) -> IncidentStatus | None:
        asked.append(incident_id)

        if len(asked) > 1:
            raise refusal

        return None

    return ended_by_a_person


def _an_unwind_that_must_not_be_called() -> Callable[[str], None]:
    def unwind(incident_id: str) -> None:
        raise AssertionError(
            f"Expected a resumed run nobody withdrew not to be unwound, got "
            f"[{incident_id}]."
        )

    return unwind


def _only_one_run_exists(conn: psycopg.Connection) -> Assertion[bool]:
    def assertion(_took_work: object) -> bool:
        with conn.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM incident_run")
            row = cursor.fetchone()

        if row is None or row[0] != 1:
            raise AssertionError(
                f"Expected the abandoned run to be taken up rather than "
                f"replaced, got {row[0] if row else 'no'} runs."
            )

        return True

    return assertion


def _only_one_incident_exists(conn: psycopg.Connection) -> Assertion[bool]:
    def assertion(_took_work: object) -> bool:
        with conn.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM incident")
            row = cursor.fetchone()

        if row is None or row[0] != 1:
            raise AssertionError(
                f"Expected the resumed incident to be the only one, got "
                f"{row[0] if row else 'no'} incidents."
            )

        return True

    return assertion


def _the_run_continued_the_trace_its_incident_kept(observed: Observed,
                                                   conn: psycopg.Connection,
                                                   incident_id: str) -> Assertion[bool]:
    def assertion(dont_care_took_work: object) -> bool:
        run = runs.get_run_for_incident(conn, incident_id)
        worked = [span for span in observed.spans() if span.name == "run"]
        said = [
            (
                (f"{span.parent.trace_id:032x}", f"{span.parent.span_id:016x}")
                if span.parent is not None else None,
                (span.attributes or {}).get(ARGUS_INCIDENT_ID),
                (span.attributes or {}).get(ARGUS_RUN_ID)
            )
            for span in worked
        ]
        expected = [((SOME_TRACE, SOME_SPAN), incident_id, run.id if run else None)]

        if said != expected:
            raise AssertionError(
                f"Expected one [run] span continuing the trace the incident kept, "
                f"naming the incident and the run, {expected}; the run spans were "
                f"{said}."
            )

        return True

    return assertion


def _the_walk_saw_its_incident_and_run(seen: list[dict[str, object]],
                                       conn: psycopg.Connection,
                                       incident_id: str) -> Assertion[bool]:
    def assertion(dont_care_took_work: object) -> bool:
        run = runs.get_run_for_incident(conn, incident_id)
        expected = {ARGUS_INCIDENT_ID: incident_id, ARGUS_RUN_ID: run.id if run else None}
        saw = [
            {key: carried.get(key) for key in (ARGUS_INCIDENT_ID, ARGUS_RUN_ID)}
            for carried in seen
        ]

        if saw != [expected]:
            raise AssertionError(
                f"Expected the walk to run once with {expected} in the baggage, "
                f"and it saw {saw}."
            )

        return True

    return assertion


def _none_was_in_use(in_use_while_walking: list[int]) -> Assertion[bool]:
    def assertion(dont_care_took_work: object) -> bool:
        if in_use_while_walking != [0]:
            raise AssertionError(
                f"Expected no connection in use as the run was walked, once, and there were "
                f"{in_use_while_walking}."
            )

        return True

    return assertion


def _it_ended_when_the_account_says_it_was(conn: psycopg.Connection,
                                           incident_id: str,
                                           status: IncidentStatus) -> Assertion[bool]:
    def assertion(_took_work: object) -> bool:
        said_at = [event.at for event in events.get_by_incident(conn, incident_id)
                   if isinstance(event, StatusChanged) and event.to_status == status]
        incident = incidents.get(conn, incident_id)
        ended_at = incident.ended_at if incident is not None else None

        if said_at != [ended_at]:
            raise AssertionError(
                f"Expected the incident to end at the moment its account says it was "
                f"[{status}], it ended at [{ended_at}] and was said to at {said_at}."
            )

        return True

    return assertion


def _the_account_never_said_it_was(conn: psycopg.Connection,
                                   incident_id: str,
                                   status: IncidentStatus) -> Assertion[bool]:
    def assertion(_took_work: object) -> bool:
        moves = [event.to_status
                 for event in events.get_by_incident(conn, incident_id)
                 if isinstance(event, StatusChanged)]

        if status in moves:
            raise AssertionError(
                f"Expected the account to say nothing about a move to [{status}] "
                f"the incident never made, got {moves}."
            )

        return True

    return assertion
