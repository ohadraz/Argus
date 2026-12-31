from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Any, Final

import psycopg
import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    calling,
    one_record_was_logged,
    the_answer_was,
)
from core import utc_now
from core.models import ALERT_FIRING, Alert, IncidentStatus, Reference, of_no_said_urgency
from core.stored import (
    FIRST_SHAPE,
    NewerShape,
    RowUnreadable,
    Shapes,
    Stored,
)
from core.telemetry import ARGUS_INCIDENT_ID
from incident_record import HistoryPage, Incident, IncidentStanding, Run
from incident_record.repository import incidents, references, runs
from incident_record.repository.shapes import ALERT, RECORD_SHAPES
from postgres import connect_from_env

from incident_record_test.framework import no_column_is_empty, written_and_rolled_back
from incident_record_test.framework.builders import (
    an_incident_created_for,
    an_incident_whose_alert_cannot_be_read,
)

# The logger the incident repository writes to, and what it says of a row a
# list passed over.
THE_REPOSITORY: Final = "incident_record.repository.incidents"
PASSED_OVER: Final = "incident passed over: its row cannot be read"

# A page of the history holding every incident a case opens.
MORE_THAN_THERE_ARE: Final = 1000

# What a step from an alert's shape to the next one writes, where no release
# has shipped a step: a value no alert here is written with, so an alert
# carrying it was brought up through the step and not read as it was stored.
SOME_SUMMARY_A_STEP_WROTE = "written by the step to the next shape"


# A firing an incident holds the name of, and the service it was opened for.
SOME_FIRING_IT_HOLDS = "some-firing"
SOME_SERVICE_IT_IS_FOR = "kuki-service"

DONT_CARE_WORKER = "dont-care-worker"
A_GENEROUS_LEASE = timedelta(minutes=5)

# The shape a release after the first one saves a walk's state in.
A_LATER_SHAPE = FIRST_SHAPE + 1


@pytest.mark.integration
def test_create_writes_the_incident_acknowledged() -> None:
    # `acknowledged`, not `investigating`: this runs where the alert is
    # received, and the walk it queues belongs to a worker that has not taken
    # it yet. The line saying the alert arrived is published by the intake
    # beside this, and asserted there.
    some_service = "kuki-service"
    some_alert_name = "HighErrorRate"
    some_alert = Alert(service=some_service, alert_name=some_alert_name)

    with connect_from_env() as conn:
        the_incident_is = partial(_the_incident_is, conn)

        Scenario() \
            .when(
                lambda: incidents.create(conn, some_alert, at=utc_now())
            ) \
            .then(
                the_incident_is("acknowledged")
            )


@pytest.mark.integration
def test_an_incident_opens_at_the_moment_it_is_given() -> None:
    # The moment of the line opening its account. Stamped by the database's own
    # clock instead, the row and the account disagree about when it began.
    some_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    some_moment = datetime(2026, 10, 21, 19, 12, 56, 123456, tzinfo=UTC)

    with connect_from_env() as conn:
        the_incident_opened_at = partial(_the_incident_opened_at, conn)

        Scenario() \
            .when(
                lambda: incidents.create(conn, some_alert, at=some_moment)
            ) \
            .then(
                the_incident_opened_at(some_moment)
            )


@pytest.mark.integration
def test_transition_updates_the_status() -> None:
    # The whole of what this writes. What moved the incident, why, and how sure
    # it was are published as the `StatusChanged` beside it, on the same
    # connection - asserted where that is published rather than here, because
    # here there is nothing left to hold them.
    some_service = "buki-service"
    some_alert_name = "HighErrorRate"
    some_alert = Alert(service=some_service, alert_name=some_alert_name)

    with connect_from_env() as conn:
        the_incident_is = partial(_the_incident_is, conn)

        Scenario() \
            .given(
                incident_id := an_incident_created_for(conn, some_alert)
            ) \
            .when(
                lambda: incidents.transition(
                    conn, incident_id, IncidentStatus.MITIGATING,
                    at=utc_now()
                )
            ) \
            .then(
                the_incident_is("mitigating", incident_id=incident_id)
            )


@pytest.mark.integration
def test_get_current_prefers_an_incident_that_has_not_finished() -> None:
    # Not simply the newest. An incident that resolved after this one opened has
    # nothing left to watch; the one still running is what a reader came for.
    with connect_from_env() as conn:
        # Created first, so it is also the *older* of the two - which is what
        # makes this a claim about "has not finished" rather than about "newest".
        still_running = incidents.create(
            conn, Alert(service="running", alert_name="HighErrorRate"),
            at=utc_now()
        )
        already_finished = incidents.create(
            conn, Alert(service="finished", alert_name="HighErrorRate"),
            at=utc_now()
        )
        incidents.transition(conn, already_finished, IncidentStatus.RESOLVED, at=utc_now())

        Scenario() \
            .given(
                still_running
            ) \
            .when(
                lambda: incidents.get_current(conn)
            ) \
            .then(
                _the_current_incident_was(still_running)
            )


@pytest.mark.integration
def test_get_current_prefers_an_incident_being_worked_on_to_a_newer_one_that_waits() -> None:
    # A worker takes the most urgent first, and the older of two as urgent, so the
    # newest is most often the one nothing has happened to yet.
    some_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        being_worked_on = an_incident_created_for(conn, some_alert)
        an_incident_created_for(conn, some_alert)

        Scenario() \
            .given(
                calling(lambda: incidents.transition(
                    conn, being_worked_on, IncidentStatus.INVESTIGATING, at=utc_now()))
            ) \
            .when(
                lambda: incidents.get_current(conn)
            ) \
            .then(
                _the_current_incident_was(being_worked_on)
            )


@pytest.mark.integration
def test_get_current_is_the_newest_of_those_being_worked_on() -> None:
    some_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        an_older = an_incident_created_for(conn, some_alert)
        a_newer = an_incident_created_for(conn, some_alert)
        incidents.transition(conn, an_older, IncidentStatus.INVESTIGATING, at=utc_now())
        incidents.transition(conn, a_newer, IncidentStatus.INVESTIGATING, at=utc_now())

        Scenario() \
            .given(
                an_older, a_newer
            ) \
            .when(
                lambda: incidents.get_current(conn)
            ) \
            .then(
                _the_current_incident_was(a_newer)
            )


@pytest.mark.integration
def test_get_current_falls_back_to_the_newest_when_nothing_is_running() -> None:
    # A resolved incident vanishing the moment it resolves would take it off the
    # screen exactly when everyone is looking at it.
    with connect_from_env() as conn:
        _no_incidents_at_all(conn)

        the_only_one_there_has_been = incidents.create(
            conn, Alert(service="io-shop", alert_name="HighErrorRate"),
            at=utc_now()
        )
        incidents.transition(conn, the_only_one_there_has_been, IncidentStatus.RESOLVED,
                             at=utc_now())

        Scenario() \
            .given(
                the_only_one_there_has_been
            ) \
            .when(
                lambda: incidents.get_current(conn)
            ) \
            .then(
                _the_current_incident_was(the_only_one_there_has_been)
            )


@pytest.mark.integration
def test_get_current_is_none_when_there_has_never_been_an_incident() -> None:
    # The state Argus is in most of the time, and the one the front page has to
    # say out loud rather than render as an empty frame.
    with connect_from_env() as conn:
        Scenario() \
            .given(
                calling(lambda: _no_incidents_at_all(conn))
            ) \
            .when(
                lambda: incidents.get_current(conn)
            ) \
            .then(
                _nothing_came_back()
            )


@pytest.mark.integration
def test_the_incidents_open_besides_one_are_the_unfinished_ones_newest_first() -> None:
    some_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        _no_incidents_at_all(conn)
        an_older, a_newer, finished, the_one_shown = (
            an_incident_created_for(conn, some_alert) for _each in range(4))
        incidents.transition(conn, finished, IncidentStatus.RESOLVED, at=utc_now())

        Scenario() \
            .given(
                the_one_shown
            ) \
            .when(
                lambda: incidents.get_open_besides(conn, the_one_shown)
            ) \
            .then(
                _the_incidents_are_in_order([a_newer, an_older])
            )


@pytest.mark.integration
def test_an_open_incident_that_cannot_be_read_is_passed_over_beside_the_one_shown(
    caplog: pytest.LogCaptureFixture
) -> None:
    some_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        _no_incidents_at_all(conn)
        readable = an_incident_created_for(conn, some_alert)
        unreadable = an_incident_whose_alert_cannot_be_read(conn, some_alert)
        the_one_shown = an_incident_created_for(conn, some_alert)

        Scenario() \
            .given(
                calling(lambda: caplog.set_level(logging.WARNING, logger=THE_REPOSITORY))
            ) \
            .when(
                lambda: incidents.get_open_besides(conn, the_one_shown)
            ) \
            .then(all_of(
                _the_incidents_are_in_order([readable]),
                one_record_was_logged(caplog, THE_REPOSITORY, logging.WARNING, PASSED_OVER,
                                      {ARGUS_INCIDENT_ID: unreadable, "newer": False})
            ))


@pytest.mark.integration
def test_an_incident_at_a_status_only_a_newer_argus_knows_is_not_left_out_without_a_word(
    caplog: pytest.LogCaptureFixture
) -> None:
    some_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        _no_incidents_at_all(conn)
        one_moved_on = an_incident_created_for(conn, some_alert)
        conn.execute("UPDATE incident SET status = 'a-word-yet-to-come' WHERE id = %s",
                     (one_moved_on,))
        the_one_shown = an_incident_created_for(conn, some_alert)

        Scenario() \
            .given(
                calling(lambda: caplog.set_level(logging.WARNING, logger=THE_REPOSITORY))
            ) \
            .when(
                lambda: incidents.get_open_besides(conn, the_one_shown)
            ) \
            .then(all_of(
                _the_incidents_are_in_order([]),
                one_record_was_logged(caplog, THE_REPOSITORY, logging.WARNING, PASSED_OVER,
                                      {ARGUS_INCIDENT_ID: one_moved_on, "newer": True})
            ))


@pytest.mark.integration
def test_the_incidents_being_finished_besides_one_are_over_with_a_run_still_going() -> None:
    some_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        _no_incidents_at_all(conn)
        done_with = _an_incident_with_a_run(conn, some_alert)
        runs.finish(conn, _the_run_a_worker_takes(conn))
        being_walked = _an_incident_with_a_run(conn, some_alert)
        _the_run_a_worker_takes(conn)
        waiting_for_a_worker = _an_incident_with_a_run(conn, some_alert)
        the_one_shown = _an_incident_with_a_run(conn, some_alert)
        still_open = _an_incident_with_a_run(conn, some_alert)
        for over in (done_with, being_walked, waiting_for_a_worker, the_one_shown):
            incidents.transition(conn, over, IncidentStatus.MITIGATED, at=utc_now())

        Scenario() \
            .given(
                the_one_shown, still_open
            ) \
            .when(
                lambda: incidents.get_being_finished_besides(conn, the_one_shown)
            ) \
            .then(
                _the_incidents_are_in_order([waiting_for_a_worker, being_walked])
            )


@pytest.mark.integration
def test_an_incident_being_finished_that_cannot_be_read_is_passed_over(
    caplog: pytest.LogCaptureFixture
) -> None:
    some_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        _no_incidents_at_all(conn)
        readable = _an_incident_with_a_run(conn, some_alert)
        unreadable = an_incident_whose_alert_cannot_be_read(conn, some_alert)
        runs.enqueue(conn, unreadable)
        the_one_shown = an_incident_created_for(conn, some_alert)
        for over in (readable, unreadable):
            incidents.transition(conn, over, IncidentStatus.MITIGATED, at=utc_now())

        Scenario() \
            .given(
                calling(lambda: caplog.set_level(logging.WARNING, logger=THE_REPOSITORY))
            ) \
            .when(
                lambda: incidents.get_being_finished_besides(conn, the_one_shown)
            ) \
            .then(all_of(
                _the_incidents_are_in_order([readable]),
                one_record_was_logged(caplog, THE_REPOSITORY, logging.WARNING, PASSED_OVER,
                                      {ARGUS_INCIDENT_ID: unreadable, "newer": False})
            ))


@pytest.mark.integration
def test_an_incident_that_resolved_records_when_it_ended() -> None:
    # How long an incident lasted is a figure the postmortem reports, so it is
    # recorded when it happens rather than inferred later from whichever row
    # was written last - an inference that changes silently the moment
    # anything is logged late.
    some_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        the_incident_records_an_end = partial(_the_incident_records_an_end, conn)

        Scenario() \
            .given(
                incident_id := an_incident_created_for(conn, some_alert)
            ) \
            .when(
                lambda: incidents.transition(
                    conn,
                    incident_id,
                    IncidentStatus.RESOLVED,
                    at=utc_now()
                )
            ) \
            .then(
                the_incident_records_an_end(incident_id)
            )


@pytest.mark.integration
def test_an_incident_that_escalated_records_when_it_ended() -> None:
    # Escalation is an ending too. An incident nobody could resolve still cost
    # what it cost, and a postmortem that could not say how long it ran would
    # be missing the figure for exactly the incidents that ran longest.
    some_alert = Alert(service="buki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        the_incident_records_an_end = partial(_the_incident_records_an_end, conn)

        Scenario() \
            .given(
                incident_id := an_incident_created_for(conn, some_alert)
            ) \
            .when(
                lambda: incidents.transition(
                    conn,
                    incident_id,
                    IncidentStatus.ESCALATED,
                    at=utc_now()
                )
            ) \
            .then(
                the_incident_records_an_end(incident_id)
            )


@pytest.mark.integration
def test_a_move_that_ends_an_incident_ends_it_at_the_moment_given() -> None:
    # The moment of the line saying so: the summary said Argus stopped at
    # 19:14:02, the database's transaction start, a second before that line.
    some_alert = Alert(service="buki-service", alert_name="HighErrorRate")
    some_moment = datetime(2026, 10, 21, 19, 14, 3, 456789, tzinfo=UTC)

    with connect_from_env() as conn:
        the_incident_ended_at = partial(_the_incident_ended_at, conn)

        Scenario() \
            .given(
                incident_id := an_incident_created_for(conn, some_alert)
            ) \
            .when(
                lambda: incidents.transition(conn, incident_id, IncidentStatus.ESCALATED,
                                             at=some_moment)
            ) \
            .then(
                the_incident_ended_at(incident_id, some_moment)
            )


@pytest.mark.integration
def test_a_withdrawal_ends_an_incident_at_the_moment_given() -> None:
    some_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    some_moment = datetime(2026, 10, 21, 19, 14, 3, 456789, tzinfo=UTC)

    with connect_from_env() as conn:
        the_incident_ended_at = partial(_the_incident_ended_at, conn)

        Scenario() \
            .given(
                incident_id := an_incident_created_for(conn, some_alert)
            ) \
            .when(
                lambda: incidents.withdraw(conn, incident_id, at=some_moment)
            ) \
            .then(
                the_incident_ended_at(incident_id, some_moment)
            )


@pytest.mark.integration
def test_a_resolution_ends_a_running_incident_at_the_moment_given() -> None:
    some_alert = Alert(service="muki-service", alert_name="HighErrorRate")
    some_moment = datetime(2026, 10, 21, 19, 14, 3, 456789, tzinfo=UTC)

    with connect_from_env() as conn:
        the_incident_ended_at = partial(_the_incident_ended_at, conn)

        Scenario() \
            .given(
                incident_id := an_incident_created_for(conn, some_alert)
            ) \
            .when(
                lambda: incidents.resolve(conn, incident_id, at=some_moment)
            ) \
            .then(
                the_incident_ended_at(incident_id, some_moment)
            )


@pytest.mark.integration
def test_an_incident_still_being_worked_records_no_end() -> None:
    # `fixing` is the case worth stating: it reads like an ending and is not
    # one - Code-Fix is still looking - so an incident stamped on the way into
    # it would report a duration for something still running.
    some_alert = Alert(service="muki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        the_incident_records_no_end = partial(_the_incident_records_no_end, conn)

        Scenario() \
            .given(
                incident_id := an_incident_created_for(conn, some_alert)
            ) \
            .when(
                lambda: incidents.transition(
                    conn,
                    incident_id,
                    IncidentStatus.FIXING,
                    at=utc_now()
                )
            ) \
            .then(
                the_incident_records_no_end(incident_id)
            )


@pytest.mark.integration
def test_a_move_back_to_work_clears_the_end_an_earlier_move_stamped() -> None:
    # A step run again from its checkpoint can take a different road than it
    # took when interrupted: the first found the alarm disproven, and the second,
    # asking the model again, goes on to mitigate. An incident still being
    # worked must not carry the end the first attempt wrote.
    some_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    the_first_attempts_moment = datetime(2026, 10, 21, 19, 14, 3, 456789, tzinfo=UTC)

    with connect_from_env() as conn:
        the_incident_records_no_end = partial(_the_incident_records_no_end, conn)

        Scenario() \
            .given(
                incident_id := an_incident_created_for(conn, some_alert),
                calling(lambda: incidents.transition(conn, incident_id,
                                                     IncidentStatus.DISPROVEN,
                                                     at=the_first_attempts_moment))
            ) \
            .when(
                lambda: incidents.transition(conn, incident_id, IncidentStatus.MITIGATING,
                                             at=utc_now())
            ) \
            .then(
                the_incident_records_no_end(incident_id)
            )


@pytest.mark.integration
def test_an_incident_ended_again_after_a_move_back_to_work_ends_at_the_last_moment() -> None:
    # The end the row says is the one the account's last move says: the first
    # attempt's end was taken back with its line, and the move that ends the
    # incident now is the one a duration is measured to.
    some_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    the_first_attempts_moment = datetime(2026, 10, 21, 19, 14, 3, 456789, tzinfo=UTC)
    the_last_moment = datetime(2026, 10, 21, 19, 22, 41, 123456, tzinfo=UTC)

    with connect_from_env() as conn:
        the_incident_ended_at = partial(_the_incident_ended_at, conn)

        Scenario() \
            .given(
                incident_id := an_incident_created_for(conn, some_alert),
                calling(lambda: incidents.transition(conn, incident_id,
                                                     IncidentStatus.DISPROVEN,
                                                     at=the_first_attempts_moment)),
                calling(lambda: incidents.transition(conn, incident_id,
                                                     IncidentStatus.MITIGATING,
                                                     at=utc_now()))
            ) \
            .when(
                lambda: incidents.transition(conn, incident_id, IncidentStatus.ESCALATED,
                                             at=the_last_moment)
            ) \
            .then(
                the_incident_ended_at(incident_id, the_last_moment)
            )


@pytest.mark.integration
def test_transition_says_that_it_took_effect() -> None:
    # The walk publishes a move and carries on only where the row actually
    # moved, so a transition that wrote nothing must not read the same as one
    # that did.
    some_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        Scenario() \
            .given(
                incident_id := an_incident_created_for(conn, some_alert)
            ) \
            .when(
                lambda: incidents.transition(conn, incident_id, IncidentStatus.MITIGATING,
                                             at=utc_now())
            ) \
            .then(
                _the_transition_reported(expected=True)
            )


@pytest.mark.integration
@pytest.mark.parametrize("to_status", [status for status in IncidentStatus
                                       if status is not IncidentStatus.WITHDRAWN])
def test_a_withdrawn_incident_is_not_moved_by_a_transition(to_status: IncidentStatus) -> None:
    # A person withdrew it while a step of the walk was still running. The step
    # finishing afterwards must not write over that decision - which is how a
    # withdrawn incident went back to `mitigating` and was never put back.
    some_alert = Alert(service="buki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        a_withdrawn_incident_for = partial(_a_withdrawn_incident_for, conn)
        the_incident_is = partial(_the_incident_is, conn)

        Scenario() \
            .given(
                incident_id := a_withdrawn_incident_for(some_alert)
            ) \
            .when(
                lambda: incidents.transition(conn, incident_id, to_status, at=utc_now())
            ) \
            .then(all_of(
                _the_transition_reported(expected=False),
                the_incident_is(IncidentStatus.WITHDRAWN, incident_id=incident_id)
            ))


@pytest.mark.integration
@pytest.mark.parametrize("to_status", [status for status in IncidentStatus
                                       if status is not IncidentStatus.RESOLVED])
def test_a_resolved_incident_is_not_moved_by_a_transition(to_status: IncidentStatus) -> None:
    # A person reported it resolved while a step of the walk was still running.
    # Their report is the fact, so the step finishing afterwards must not write
    # its own status over it - nor may the worker's `escalated` on a walk that
    # failed after the report.
    some_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        a_resolved_incident_for = partial(_a_resolved_incident_for, conn)
        the_incident_is = partial(_the_incident_is, conn)

        Scenario() \
            .given(
                incident_id := a_resolved_incident_for(some_alert)
            ) \
            .when(
                lambda: incidents.transition(conn, incident_id, to_status, at=utc_now())
            ) \
            .then(all_of(
                _the_transition_reported(expected=False),
                the_incident_is(IncidentStatus.RESOLVED, incident_id=incident_id)
            ))


@pytest.mark.integration
@pytest.mark.parametrize("status", [status for status in IncidentStatus
                                    if not status.is_terminal()])
def test_an_incident_still_being_worked_is_escalated_when_its_walk_stopped(
    status: IncidentStatus
) -> None:
    # The walk raised part-way through, and nothing will take its run again. An
    # incident left where the walk was - `mitigating`, most often - reads as
    # work in progress that nobody is going to pick up.
    some_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    some_moment = datetime(2026, 10, 28, 3, 50, 1, 234567, tzinfo=UTC)

    with connect_from_env() as conn:
        the_incident_is = partial(_the_incident_is, conn)
        the_incident_ended_at = partial(_the_incident_ended_at, conn)

        Scenario() \
            .given(
                incident_id := _an_incident_at(conn, some_alert, status)
            ) \
            .when(
                lambda: incidents.escalate_unless_ended(conn, incident_id, at=some_moment)
            ) \
            .then(all_of(
                _the_transition_reported(expected=True),
                the_incident_is(IncidentStatus.ESCALATED, incident_id=incident_id),
                the_incident_ended_at(incident_id, some_moment)
            ))


@pytest.mark.integration
@pytest.mark.parametrize("ending", [status for status in IncidentStatus if status.is_terminal()])
def test_an_incident_that_already_ended_is_not_escalated_when_its_walk_stopped(
    ending: IncidentStatus
) -> None:
    # The walk failed after an ending - its own, in the write-up after it
    # mitigated, or a person's. Escalating would call a mitigated incident one
    # a person must take over, and re-stamp when it ended. In the statement
    # rather than a read before it, as `transition` keeps a person's endings:
    # a read that failed would otherwise leave a stopped walk unescalated.
    some_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        the_incident_is = partial(_the_incident_is, conn)
        the_incident_still_ended_at = partial(_the_incident_still_ended_at, conn)

        Scenario() \
            .given(
                incident_id := _an_incident_ended_as(conn, some_alert, ending),
                ended_at := _when_it_ended(conn, incident_id)
            ) \
            .when(
                lambda: incidents.escalate_unless_ended(conn, incident_id, at=utc_now())
            ) \
            .then(all_of(
                _the_transition_reported(expected=False),
                the_incident_is(ending, incident_id=incident_id),
                the_incident_still_ended_at(incident_id, ended_at)
            ))


@pytest.mark.integration
def test_incidents_come_back_newest_first() -> None:
    # The history view opens on what just happened. Oldest-first would put the
    # incident somebody is looking for at the bottom of the page.
    an_older_alert = Alert(service="older-service", alert_name="HighErrorRate")
    a_newer_alert = Alert(service="newer-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        the_incidents_come_back = partial(_the_incidents_come_back, conn)

        older = an_incident_created_for(conn, an_older_alert)
        # `now()` is transaction time, so two incidents created in one
        # transaction share a timestamp and the ordering has nothing left to
        # break the tie - which is not how an incident is ever created.
        conn.commit()
        newer = an_incident_created_for(conn, a_newer_alert)

        Scenario() \
            .given(
                older, newer
            ) \
            .when(
                lambda: incidents.get_recent(conn, MORE_THAN_THERE_ARE)
            ) \
            .then(
                the_incidents_come_back(newest=newer, before=older)
            )


@pytest.mark.integration
def test_a_page_of_the_history_starts_where_the_one_before_it_ended() -> None:
    some_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    the_first_opened_at = utc_now()

    with connect_from_env() as conn:
        oldest, middle, newest = [
            incidents.create(conn, some_alert, at=the_first_opened_at + timedelta(minutes=minute))
            for minute in range(3)
        ]

        Scenario() \
            .given(
                oldest, middle, newest
            ) \
            .when(
                lambda: _every_page(conn, limit=2)
            ) \
            .then(
                _the_pages_are([[newest, middle], [oldest]])
            )


@pytest.mark.integration
def test_incidents_opened_in_one_moment_are_each_on_one_page_of_the_history() -> None:
    # A page that ended at a moment alone would leave out whatever else opened
    # in it, or show it twice.
    some_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    one_moment = utc_now()

    with connect_from_env() as conn:
        opened = [incidents.create(conn, some_alert, at=one_moment) for _ in range(3)]
        by_their_ids = sorted(opened, reverse=True)

        Scenario() \
            .given(
                *opened
            ) \
            .when(
                lambda: _every_page(conn, limit=1)
            ) \
            .then(
                _the_pages_are([[incident_id] for incident_id in by_their_ids])
            )


@pytest.mark.integration
def test_a_page_that_ends_at_an_incident_nobody_can_read_still_leads_to_the_older_ones() -> None:
    # The page ends at the last row read, not at the last incident shown: from the
    # last one shown, the row nobody can read would be read over again.
    some_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        older = an_incident_created_for(conn, some_alert)
        unreadable = an_incident_whose_alert_cannot_be_read(conn, some_alert)
        newer = an_incident_created_for(conn, some_alert)

        Scenario() \
            .given(
                older, unreadable, newer
            ) \
            .when(
                lambda: _every_page(conn, limit=2)
            ) \
            .then(
                _the_pages_are([[newer], [older]])
            )


@pytest.mark.integration
def test_a_page_holding_the_last_of_the_incidents_leads_nowhere() -> None:
    # As many as the page holds, and no more: a link here would open on nothing.
    some_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        some_incidents = [an_incident_created_for(conn, some_alert) for _ in range(2)]

        Scenario() \
            .given(
                *some_incidents
            ) \
            .when(
                lambda: incidents.get_recent(conn, limit=len(some_incidents)).older
            ) \
            .then(
                the_answer_was(None)
            )


@pytest.mark.integration
def test_a_running_incident_can_be_withdrawn() -> None:
    # Withdrawal is the one status set from outside the walk. Everything else
    # an incident becomes is derived from work the walk did and written by the
    # walk itself; this is written by whoever pressed the button.
    some_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        the_incident_is = partial(_the_incident_is, conn)
        the_incident_records_an_end = partial(_the_incident_records_an_end, conn)

        Scenario() \
            .given(
                incident_id := an_incident_created_for(conn, some_alert)
            ) \
            .when(
                lambda: incidents.withdraw(conn, incident_id, at=utc_now())
            ) \
            .then(all_of(
                the_incident_is(IncidentStatus.WITHDRAWN, incident_id=incident_id),
                the_incident_records_an_end(incident_id)
            ))


@pytest.mark.integration
def test_withdrawing_says_that_it_took_effect() -> None:
    # The answer is what the endpoint reports back and what the walk's own
    # unwind is conditioned on, so a withdrawal that silently did nothing must
    # not read the same as one that stopped an incident.
    some_alert = Alert(service="buki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:

        Scenario() \
            .given(
                incident_id := an_incident_created_for(conn, some_alert)
            ) \
            .when(
                lambda: incidents.withdraw(conn, incident_id, at=utc_now())
            ) \
            .then(
                _it_reported(expected=True)
            )


@pytest.mark.integration
def test_an_incident_that_already_ended_is_not_withdrawn() -> None:
    # A resolved incident was resolved by a mitigation that is holding the
    # service up. Withdrawing it would put the failure back.
    some_alert = Alert(service="muki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        a_resolved_incident_for = partial(_a_resolved_incident_for, conn)
        the_incident_is = partial(_the_incident_is, conn)

        Scenario() \
            .given(
                incident_id := a_resolved_incident_for(some_alert)
            ) \
            .when(
                lambda: incidents.withdraw(conn, incident_id, at=utc_now())
            ) \
            .then(all_of(
                _it_reported(expected=False),
                the_incident_is(IncidentStatus.RESOLVED, incident_id=incident_id)
            ))


@pytest.mark.integration
def test_withdrawing_twice_changes_nothing_the_second_time() -> None:
    # The page can be double-clicked and a teardown can withdraw what a case
    # already withdrew. Neither should write a second row, and neither should
    # move the end time the first one stamped.
    some_alert = Alert(service="tuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        a_withdrawn_incident_for = partial(_a_withdrawn_incident_for, conn)
        the_incident_is = partial(_the_incident_is, conn)
        the_incident_still_ended_at = partial(_the_incident_still_ended_at, conn)

        incident_id = a_withdrawn_incident_for(some_alert)

        Scenario() \
            .given(
                first_ended_at := _when_it_ended(conn, incident_id)
            ) \
            .when(
                lambda: incidents.withdraw(conn, incident_id, at=utc_now())
            ) \
            .then(all_of(
                _it_reported(expected=False),
                the_incident_is(IncidentStatus.WITHDRAWN, incident_id=incident_id),
                the_incident_still_ended_at(incident_id, first_ended_at)
            ))


@pytest.mark.integration
def test_a_running_incident_can_be_resolved() -> None:
    # A person reported it over. Their report is the fact, so the incident
    # ends at the moment they said so.
    some_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        the_incident_is = partial(_the_incident_is, conn)
        the_incident_records_an_end = partial(_the_incident_records_an_end, conn)

        Scenario() \
            .given(
                incident_id := an_incident_created_for(conn, some_alert)
            ) \
            .when(
                lambda: incidents.resolve(conn, incident_id, at=utc_now())
            ) \
            .then(all_of(
                _the_resolution_reported(expected=True),
                the_incident_is(IncidentStatus.RESOLVED, incident_id=incident_id),
                the_incident_records_an_end(incident_id)
            ))


@pytest.mark.integration
@pytest.mark.parametrize("ending", [IncidentStatus.MITIGATED,
                                    IncidentStatus.ESCALATED,
                                    IncidentStatus.RECOMMENDED])
def test_resolving_an_incident_argus_had_ended_keeps_its_end(ending: IncidentStatus) -> None:
    # Argus stopped, somebody carried on, and later reported it resolved. The
    # postmortem was written to the end Argus reached and is not rewritten, so
    # an end restamped here would put it out of step with its own durations.
    some_alert = Alert(service="buki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        the_incident_is = partial(_the_incident_is, conn)
        the_incident_still_ended_at = partial(_the_incident_still_ended_at, conn)

        incident_id = _an_incident_ended_as(conn, some_alert, ending)

        Scenario() \
            .given(
                argus_ended_it_at := _when_it_ended(conn, incident_id)
            ) \
            .when(
                lambda: incidents.resolve(conn, incident_id, at=utc_now())
            ) \
            .then(all_of(
                _the_resolution_reported(expected=True),
                the_incident_is(IncidentStatus.RESOLVED, incident_id=incident_id),
                the_incident_still_ended_at(incident_id, argus_ended_it_at)
            ))


@pytest.mark.integration
@pytest.mark.parametrize("ending", [IncidentStatus.RESOLVED,
                                    IncidentStatus.WITHDRAWN,
                                    IncidentStatus.DISPROVEN])
def test_an_incident_a_resolution_would_contradict_is_not_resolved(ending: IncidentStatus) -> None:
    # Resolved already is; withdrawn had its changes put back on a person's
    # say-so; disproven had no incident to resolve.
    some_alert = Alert(service="muki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        the_incident_is = partial(_the_incident_is, conn)

        Scenario() \
            .given(
                incident_id := _an_incident_ended_as(conn, some_alert, ending)
            ) \
            .when(
                lambda: incidents.resolve(conn, incident_id, at=utc_now())
            ) \
            .then(all_of(
                _the_resolution_reported(expected=False),
                the_incident_is(ending, incident_id=incident_id)
            ))


def _an_incident_with_a_run(conn: psycopg.Connection, alert: Alert) -> str:
    incident_id = an_incident_created_for(conn, alert)
    runs.enqueue(conn, incident_id)

    return incident_id


def _an_incident_whose_run_is(state: runs.RunState | None,
                              conn: psycopg.Connection,
                              alert: Alert) -> str:
    """An incident nobody has ended, its run as far as `state` - or with none."""
    if state is None:
        return an_incident_created_for(conn, alert)

    incident_id = _an_incident_with_a_run(conn, alert)

    if state is runs.RunState.QUEUED:
        return incident_id

    held = _the_run_a_worker_takes(conn)

    if state is runs.RunState.DONE:
        runs.finish(conn, held)
    elif state is runs.RunState.FAILED:
        runs.fail(conn, held, "dont care")

    return incident_id


def _the_run_a_worker_takes(conn: psycopg.Connection) -> Run:
    taken = runs.claim(conn, DONT_CARE_WORKER, A_GENEROUS_LEASE)

    if taken is None:
        raise AssertionError("Expected a run waiting to be taken, there was none.")

    return taken


def _no_incidents_at_all(conn: psycopg.Connection) -> None:
    """An empty table, which is the one state "the newest incident" cannot be
    set up into by adding a row."""
    with conn.cursor() as cursor:
        cursor.execute("TRUNCATE incident CASCADE")
    conn.commit()


@pytest.mark.integration
def test_get_returns_none_for_unknown_incident() -> None:
    with connect_from_env() as conn:
        Scenario() \
            .given(
                an_id_no_incident_was_ever_given := "00000000-0000-0000-0000-000000000000"
            ) \
            .when(
                lambda: incidents.get(conn, an_id_no_incident_was_ever_given)
            ) \
            .then(
                _nothing_came_back()
            )


@pytest.mark.integration
def test_an_incident_that_ended_leaves_no_column_of_its_row_empty() -> None:
    # Two writes, because no single one fills this row: the insert opens the
    # incident and the transition that ends it stamps when. Together they are
    # the complete life of an incident, and what comes of it is what every
    # reader of the table sees. An alert naming its rule, since one naming none
    # leaves the rule's column empty by right.
    some_alert = Alert(service="io-shop", alert_name="HighErrorRate", rule="some-rule")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, some_alert, at=utc_now())

        Scenario() \
            .when(
                lambda: incidents.transition(conn, incident_id, IncidentStatus.RESOLVED,
                                             at=utc_now())
            ) \
            .then(
                no_column_is_empty(conn, "incident", "id", incident_id)
            )


@pytest.mark.integration
def test_an_open_incident_is_found_by_the_rule_and_service_that_opened_it() -> None:
    # What a rule firing again while Argus is still on its incident joins.
    some_rule = "some-rule"
    some_service = "kuki-service"
    some_alert = Alert(service=some_service, alert_name="HighErrorRate", rule=some_rule)

    with connect_from_env() as conn:
        Scenario() \
            .given(
                incident_id := _an_incident_with_a_run(conn, some_alert)
            ) \
            .when(
                lambda: incidents.get_open_by_rule_and_service(conn, some_rule, some_service)
            ) \
            .then(
                _it_found(incident_id)
            )


@pytest.mark.integration
@pytest.mark.parametrize("ending", [status for status in IncidentStatus if status.is_terminal()])
def test_an_incident_that_ended_is_not_found_open(ending: IncidentStatus) -> None:
    # Once it is over, the rule firing again is a new incident - whichever way
    # it ended.
    some_rule = "some-rule"
    some_service = "kuki-service"
    some_alert = Alert(service=some_service, alert_name="HighErrorRate", rule=some_rule)

    with connect_from_env() as conn:
        incident_id = _an_incident_with_a_run(conn, some_alert)

        Scenario() \
            .given(
                calling(lambda: incidents.transition(conn, incident_id, ending, at=utc_now()))
            ) \
            .when(
                lambda: incidents.get_open_by_rule_and_service(conn, some_rule, some_service)
            ) \
            .then(
                _nothing_came_back()
            )


@pytest.mark.integration
def test_of_two_open_incidents_from_one_rule_the_newer_is_found() -> None:
    # Two open at once is two deliveries of one alert that raced each other in.
    # One answer either way, and it is the newer.
    some_rule = "some-rule"
    some_service = "kuki-service"
    some_alert = Alert(service=some_service, alert_name="HighErrorRate", rule=some_rule)

    with connect_from_env() as conn:
        older = _an_incident_with_a_run(conn, some_alert)
        # `now()` is transaction time, so two incidents created in one
        # transaction share a timestamp and nothing is left to break the tie.
        conn.commit()
        newer = _an_incident_with_a_run(conn, some_alert)

        Scenario() \
            .given(
                older, newer
            ) \
            .when(
                lambda: incidents.get_open_by_rule_and_service(conn, some_rule, some_service)
            ) \
            .then(
                _it_found(newer)
            )


@pytest.mark.integration
def test_another_rules_open_incident_is_not_found() -> None:
    some_rule = "some-rule"
    some_other_rule = "some-other-rule"
    some_service = "kuki-service"
    an_alert_from_another_rule = Alert(
        service=some_service, alert_name="HighErrorRate", rule=some_other_rule
    )

    with connect_from_env() as conn:
        Scenario() \
            .given(
                _an_incident_with_a_run(conn, an_alert_from_another_rule)
            ) \
            .when(
                lambda: incidents.get_open_by_rule_and_service(conn, some_rule, some_service)
            ) \
            .then(
                _nothing_came_back()
            )


@pytest.mark.integration
def test_the_same_rules_open_incident_for_another_service_is_not_found() -> None:
    # A rule watching several services pages for each one, and each is an
    # incident of its own: the service paged for is what Argus investigates.
    some_rule = "some-rule"
    some_service = "kuki-service"
    some_other_service = "buki-service"
    an_alert_for_another_service = Alert(
        service=some_other_service, alert_name="HighErrorRate", rule=some_rule
    )

    with connect_from_env() as conn:
        Scenario() \
            .given(
                _an_incident_with_a_run(conn, an_alert_for_another_service)
            ) \
            .when(
                lambda: incidents.get_open_by_rule_and_service(conn, some_rule, some_service)
            ) \
            .then(
                _nothing_came_back()
            )


@pytest.mark.integration
@pytest.mark.parametrize("rule", ["some-rule", None], ids=["of-a-rule", "of-no-rule"])
def test_an_open_incident_is_found_by_its_service_whatever_opened_it(rule: str | None) -> None:
    # What an alert of another rule joins.
    some_service = "kuki-service"

    with connect_from_env() as conn:
        Scenario() \
            .given(
                incident_id := _an_incident_with_a_run(
                    conn, Alert(service=some_service, alert_name="HighErrorRate", rule=rule))
            ) \
            .when(
                lambda: incidents.get_open_by_service(conn, some_service)
            ) \
            .then(
                _it_found(incident_id)
            )


@pytest.mark.integration
@pytest.mark.parametrize("ending", [status for status in IncidentStatus if status.is_terminal()])
def test_an_incident_that_ended_is_not_found_open_by_its_service(ending: IncidentStatus) -> None:
    some_service = "kuki-service"

    with connect_from_env() as conn:
        incident_id = _an_incident_with_a_run(
            conn, Alert(service=some_service, alert_name="HighErrorRate"))

        Scenario() \
            .given(
                calling(lambda: incidents.transition(conn, incident_id, ending, at=utc_now()))
            ) \
            .when(
                lambda: incidents.get_open_by_service(conn, some_service)
            ) \
            .then(
                _nothing_came_back()
            )


@pytest.mark.integration
def test_another_services_open_incident_is_not_found_by_this_service() -> None:
    with connect_from_env() as conn:
        Scenario() \
            .given(
                _an_incident_with_a_run(
                    conn, Alert(service="buki-service", alert_name="HighErrorRate"))
            ) \
            .when(
                lambda: incidents.get_open_by_service(conn, "kuki-service")
            ) \
            .then(
                _nothing_came_back()
            )


@pytest.mark.integration
def test_the_newest_open_incident_of_a_service_is_found_besides_the_one_named() -> None:
    some_service = "kuki-service"
    some_alert = Alert(service=some_service, alert_name="HighErrorRate")

    with connect_from_env() as conn:
        dont_care_oldest = _an_incident_with_a_run(conn, some_alert)
        conn.commit()
        older = _an_incident_with_a_run(conn, some_alert)
        conn.commit()
        newer = _an_incident_with_a_run(conn, some_alert)

        Scenario() \
            .given(
                dont_care_oldest, older, newer
            ) \
            .when(
                lambda: incidents.get_open_by_service(conn, some_service, besides=newer)
            ) \
            .then(
                _it_found(older)
            )


@pytest.mark.integration
def test_an_open_incident_a_worker_is_walking_is_found() -> None:
    some_rule = "some-rule"
    some_service = "kuki-service"
    some_alert = Alert(service=some_service, alert_name="HighErrorRate", rule=some_rule)

    with connect_from_env() as conn:
        Scenario() \
            .given(
                incident_id := _an_incident_with_a_run(conn, some_alert),
                _the_run_a_worker_takes(conn)
            ) \
            .when(
                lambda: (incidents.get_open_by_rule_and_service(conn, some_rule, some_service),
                         incidents.get_open_by_service(conn, some_service))
            ) \
            .then(
                _each_found(incident_id)
            )


@pytest.mark.integration
@pytest.mark.parametrize("over", [runs.RunState.DONE, runs.RunState.FAILED])
def test_an_open_incident_whose_run_is_over_is_not_found(over: runs.RunState) -> None:
    # One whose escalation could not be written: it never ends, and an alert that joined
    # it would be one nobody looks at.
    some_rule = "some-rule"
    some_service = "kuki-service"
    some_alert = Alert(service=some_service, alert_name="HighErrorRate", rule=some_rule)

    with connect_from_env() as conn:
        Scenario() \
            .given(
                _an_incident_whose_run_is(over, conn, some_alert)
            ) \
            .when(
                lambda: (incidents.get_open_by_rule_and_service(conn, some_rule, some_service),
                         incidents.get_open_by_service(conn, some_service))
            ) \
            .then(
                _each_found(None)
            )


@pytest.mark.integration
def test_an_older_open_incident_with_a_run_is_found_past_a_newer_one_without() -> None:
    some_service = "kuki-service"
    some_alert = Alert(service=some_service, alert_name="HighErrorRate")

    with connect_from_env() as conn:
        older = _an_incident_with_a_run(conn, some_alert)
        # `now()` is transaction time, so two incidents created in one
        # transaction share a timestamp and nothing is left to break the tie.
        conn.commit()
        newer_with_no_run = an_incident_created_for(conn, some_alert)

        Scenario() \
            .given(
                older, newer_with_no_run
            ) \
            .when(
                lambda: incidents.get_open_by_service(conn, some_service)
            ) \
            .then(
                _it_found(older)
            )


@pytest.mark.integration
@pytest.mark.parametrize(("state", "at_work"), [
    (runs.RunState.QUEUED, True), (runs.RunState.RUNNING, True),
    (runs.RunState.DONE, False), (runs.RunState.FAILED, False), (None, False)
])
def test_argus_is_at_work_on_an_incident_until_its_run_is_over(state: runs.RunState | None,
                                                               *,
                                                               at_work: bool) -> None:
    # Its own run: another incident's says nothing of this one.
    some_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        Scenario() \
            .given(
                incident_id := _an_incident_whose_run_is(state, conn, some_alert),
                _an_incident_with_a_run(conn, some_alert)
            ) \
            .when(
                lambda: incidents.is_at_work_on(conn, incident_id)
            ) \
            .then(
                the_answer_was(at_work)
            )


@pytest.mark.integration
@pytest.mark.parametrize(("status", "withdrawn"), [
    (status, status is IncidentStatus.WITHDRAWN) for status in IncidentStatus
])
def test_an_incident_is_withdrawn_where_a_person_took_it_off_argus(status: IncidentStatus,
                                                                   *,
                                                                   withdrawn: bool) -> None:
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        Scenario() \
            .given(
                incident_id := _an_incident_at(conn, dont_care_alert, status)
            ) \
            .when(
                lambda: incidents.is_withdrawn(conn, incident_id)
            ) \
            .then(
                the_answer_was(withdrawn)
            )


@pytest.mark.integration
@pytest.mark.parametrize(("service", "refused"), [("kuki-service", True),
                                                  ("buki-service", False)],
                         ids=["its-service", "another-service"])
def test_intake_held_off_for_an_incident_is_held_off_for_its_service_alone(
        service: str, *, refused: bool) -> None:
    some_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as settling, connect_from_env() as taking_in:
        incident_id = an_incident_created_for(settling, some_alert)
        settling.commit()

        Scenario() \
            .given(
                calling(lambda: incidents.hold_intake_off(settling, incident_id)),
                calling(lambda: taking_in.execute("SET lock_timeout = '1ms'"))
            ) \
            .when(
                attempting(lambda: incidents.take_in_alone(taking_in, service))
            ) \
            .then(
                an_error_was_raised(psycopg.errors.LockNotAvailable) if refused
                else the_answer_was(None)
            )


@pytest.mark.integration
@pytest.mark.parametrize("status", list(IncidentStatus))
def test_an_incident_is_found_by_a_name_it_holds_for_its_service(status: IncidentStatus) -> None:
    # What a reminder of a firing joins: the incident the firing opened,
    # however it ended. Whether its ending lets the reminder join is intake's
    # to decide, so every status is found here.
    some_service = "kuki-service"
    some_firing = _a_firing("fp-1@2026-10-14T15:59:00Z")

    with connect_from_env() as conn:
        incident_id = _an_incident_holding(conn, some_service, some_firing)

        Scenario() \
            .given(
                calling(lambda: _it_ended_as(conn, incident_id, status))
            ) \
            .when(
                lambda: incidents.get_newest_by_names_and_service(
                    conn, ALERT_FIRING, ["fp-unknown", some_firing.value], some_service
                )
            ) \
            .then(
                _it_found(incident_id)
            )


@pytest.mark.integration
def test_of_two_incidents_holding_a_name_the_newer_is_found() -> None:
    # A firing reminded of after a mitigation is held by the incident it
    # opened and by the one its reminder opened. The newer is the latest word
    # about it.
    some_service = "kuki-service"
    some_firing = _a_firing("fp-1@2026-10-14T15:59:00Z")

    with connect_from_env() as conn:
        older = _an_incident_holding(conn, some_service, some_firing)
        # `now()` is transaction time, so two incidents created in one
        # transaction share a timestamp and nothing is left to break the tie.
        conn.commit()
        newer = _an_incident_holding(conn, some_service, some_firing)

        Scenario() \
            .given(
                older, newer
            ) \
            .when(
                lambda: incidents.get_newest_by_names_and_service(
                    conn, ALERT_FIRING, [some_firing.value], some_service
                )
            ) \
            .then(
                _it_found(newer)
            )


@pytest.mark.integration
def test_another_services_incident_holding_the_name_is_not_found() -> None:
    # One alert group spans every service its rule watches, and a notification
    # carries every firing in it - so an incident holds firings that are not
    # its own service's.
    some_service = "kuki-service"
    some_firing = _a_firing("fp-1@2026-10-14T15:59:00Z")

    with connect_from_env() as conn:
        Scenario() \
            .given(
                _an_incident_holding(conn, "buki-service", some_firing)
            ) \
            .when(
                lambda: incidents.get_newest_by_names_and_service(
                    conn, ALERT_FIRING, [some_firing.value], some_service
                )
            ) \
            .then(
                _nothing_came_back()
            )


@pytest.mark.integration
def test_an_incident_holding_the_value_as_another_kind_is_not_found() -> None:
    some_service = "kuki-service"
    some_value = "fp-1@2026-10-14T15:59:00Z"

    with connect_from_env() as conn:
        Scenario() \
            .given(
                _an_incident_holding(conn, some_service, Reference(
                    source="some-monitor", kind="some-other-kind", value=some_value
                ))
            ) \
            .when(
                lambda: incidents.get_newest_by_names_and_service(
                    conn, ALERT_FIRING, [some_value], some_service
                )
            ) \
            .then(
                _nothing_came_back()
            )


@pytest.mark.integration
def test_a_name_no_incident_holds_finds_nothing() -> None:
    with connect_from_env() as conn:
        Scenario() \
            .given(
                _an_incident_holding(conn, "kuki-service",
                                     _a_firing("fp-1@2026-10-14T15:59:00Z"))
            ) \
            .when(
                lambda: incidents.get_newest_by_names_and_service(
                    conn, ALERT_FIRING, ["fp-2@2026-10-14T17:20:00Z"], "kuki-service"
                )
            ) \
            .then(
                _nothing_came_back()
            )


@pytest.mark.integration
def test_an_incident_is_read_back_with_the_alert_it_was_opened_for() -> None:
    some_alert = Alert(service="kuki-service", alert_name="HighErrorRate", rule="some-rule",
                       summary="5xx above 5% for 2 minutes")

    with connect_from_env() as conn:
        Scenario() \
            .given(
                incident_id := an_incident_created_for(conn, some_alert)
            ) \
            .when(
                lambda: incidents.get(conn, incident_id)
            ) \
            .then(
                _its_alert_is(some_alert)
            )


@pytest.mark.integration
def test_an_incident_written_in_an_older_shape_is_brought_up_before_it_is_read() -> None:
    # Read with the shapes of a release one step on: the row is at the shape
    # this release writes, which that release reads as one step behind.
    some_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    one_step_on = Shapes(upcasters={ALERT: [of_no_said_urgency, _a_step_writing_the_summary]})

    with connect_from_env() as conn:
        Scenario() \
            .given(
                incident_id := an_incident_created_for(conn, some_alert)
            ) \
            .when(
                lambda: incidents.get(conn, incident_id, one_step_on)
            ) \
            .then(
                _its_alert_is(some_alert.model_copy(update={"summary": SOME_SUMMARY_A_STEP_WROTE}))
            )


@pytest.mark.integration
def test_an_incident_written_by_a_newer_argus_is_not_read_as_this_one() -> None:
    # Read as the shape this release knows, whatever the newer one moved would
    # sit in the wrong field. One incident asked for by name is not passed
    # over, either: a page or a postmortem made of part of it would be wrong.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        Scenario() \
            .given(
                incident_id := _an_incident_written_by_a_newer_argus(conn, dont_care_alert)
            ) \
            .when(
                attempting(lambda: incidents.get(conn, incident_id))
            ) \
            .then(
                an_error_was_raised(NewerShape)
            )


@pytest.mark.integration
@pytest.mark.parametrize("read", [
    lambda conn, incident_id: incidents.get(conn, incident_id),
    lambda conn, incident_id: incidents.get_standing(conn, incident_id),
    lambda conn, _: incidents.get_newest_by_names_and_service(
        conn, ALERT_FIRING, [SOME_FIRING_IT_HOLDS], SOME_SERVICE_IT_IS_FOR)
], ids=["whole", "where-it-stands", "by-a-name-it-holds"])
def test_an_incident_at_a_status_only_a_newer_argus_knows_is_said_to_be_newer(
        read: Callable[[psycopg.Connection, str], object]) -> None:
    # Argus alone writes the status. Raised as a row nobody can read, the
    # incident's run would fail for good where a worker of the newer release
    # could have carried it on.
    with connect_from_env() as conn:
        incident_id = _an_incident_holding(conn, SOME_SERVICE_IT_IS_FOR,
                                           _a_firing(SOME_FIRING_IT_HOLDS))

        Scenario() \
            .given(
                calling(lambda: conn.execute(
                    "UPDATE incident SET status = 'a-word-yet-to-come' WHERE id = %s",
                    (incident_id,)
                ))
            ) \
            .when(
                attempting(lambda: read(conn, incident_id))
            ) \
            .then(
                an_error_was_raised(NewerShape)
            )


@pytest.mark.integration
def test_one_incident_asked_for_by_name_that_cannot_be_read_is_said_to_be_one() -> None:
    # So a page asked for this incident can say it is this incident, and not
    # that the database is down.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        Scenario() \
            .given(
                incident_id := an_incident_whose_alert_cannot_be_read(conn, dont_care_alert)
            ) \
            .when(
                attempting(lambda: incidents.get(conn, incident_id))
            ) \
            .then(
                an_error_was_raised(RowUnreadable)
            )


@pytest.mark.integration
def test_an_incident_whose_alert_cannot_be_read_is_passed_over_in_the_list(
    caplog: pytest.LogCaptureFixture
) -> None:
    # One bad row would otherwise take every incident there has ever been off
    # the history page.
    some_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        readable = an_incident_created_for(conn, some_alert)
        unreadable = an_incident_whose_alert_cannot_be_read(conn, some_alert)

        Scenario() \
            .given(
                calling(lambda: caplog.set_level(logging.WARNING, logger=THE_REPOSITORY))
            ) \
            .when(
                lambda: incidents.get_recent(conn, MORE_THAN_THERE_ARE)
            ) \
            .then(all_of(
                _the_incidents_listed_are([readable]),
                one_record_was_logged(caplog, THE_REPOSITORY, logging.WARNING, PASSED_OVER,
                                      {ARGUS_INCIDENT_ID: unreadable, "newer": False})
            ))


@pytest.mark.integration
def test_an_incident_written_by_a_newer_argus_is_passed_over_in_the_list(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Said as newer, so a reader of the log knows a release that knows its
    # shape would list it, where one that cannot be read is nobody's to list.
    some_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        readable = an_incident_created_for(conn, some_alert)
        newer = _an_incident_written_by_a_newer_argus(conn, some_alert)

        Scenario() \
            .given(
                calling(lambda: caplog.set_level(logging.WARNING, logger=THE_REPOSITORY))
            ) \
            .when(
                lambda: incidents.get_recent(conn, MORE_THAN_THERE_ARE)
            ) \
            .then(all_of(
                _the_incidents_listed_are([readable]),
                one_record_was_logged(caplog, THE_REPOSITORY, logging.WARNING, PASSED_OVER,
                                      {ARGUS_INCIDENT_ID: newer, "newer": True})
            ))


@pytest.mark.integration
def test_where_an_incident_stands_is_read_whatever_its_alert_holds() -> None:
    # What decides whether its changes are put back, and so what an incident
    # whose alert cannot be read is still owed.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        Scenario() \
            .given(
                incident_id := an_incident_whose_alert_cannot_be_read(conn, dont_care_alert),
                calling(lambda: incidents.transition(conn, incident_id, IncidentStatus.MITIGATING,
                                                     at=utc_now()))
            ) \
            .when(
                lambda: incidents.get_standing(conn, incident_id)
            ) \
            .then(
                _it_stands_at(incident_id, IncidentStatus.MITIGATING)
            )


@pytest.mark.integration
def test_the_trace_an_incident_kept_is_read_whatever_its_alert_holds() -> None:
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    some_trace_context = {"traceparent": "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01"}

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, some_trace_context, at=utc_now())

        Scenario() \
            .given(
                calling(lambda: conn.execute(
                    "UPDATE incident SET alert_payload = '{}' WHERE id = %s", (incident_id,)))
            ) \
            .when(
                lambda: incidents.get_trace_context(conn, incident_id)
            ) \
            .then(
                the_answer_was(some_trace_context)
            )


@pytest.mark.integration
def test_an_open_incident_whose_alert_cannot_be_read_is_still_found_by_its_rule() -> None:
    # The lookup decides by the rule and service, which are not the stored
    # alert. Parsing it anyway, one incident whose alert cannot be read would
    # stop every later firing of its rule from being taken in.
    some_rule = "some-rule"
    some_service = "kuki-service"
    some_alert = Alert(service=some_service, alert_name="HighErrorRate", rule=some_rule)

    with connect_from_env() as conn:
        Scenario() \
            .given(
                incident_id := an_incident_whose_alert_cannot_be_read(conn, some_alert),
                runs.enqueue(conn, incident_id)
            ) \
            .when(
                lambda: incidents.get_open_by_rule_and_service(conn, some_rule, some_service)
            ) \
            .then(
                _it_found(incident_id)
            )


@pytest.mark.integration
def test_an_incident_whose_alert_cannot_be_read_is_still_found_by_a_name_it_holds() -> None:
    some_service = "kuki-service"
    some_firing = _a_firing("fp-1@2026-10-14T15:59:00Z")

    with connect_from_env() as conn:
        incident_id = an_incident_whose_alert_cannot_be_read(
            conn, Alert(service=some_service, alert_name="HighErrorRate")
        )

        Scenario() \
            .given(
                calling(lambda: references.add(conn, incident_id, [some_firing]))
            ) \
            .when(
                lambda: incidents.get_newest_by_names_and_service(
                    conn, ALERT_FIRING, [some_firing.value], some_service
                )
            ) \
            .then(
                _it_found(incident_id)
            )


@pytest.mark.integration
def test_an_incident_walked_by_a_newer_release_answers_with_that_ones_shape() -> None:
    # The older worker reads in the answer that the walk is not its own, and
    # the mark it made on the way does not take the newer one's away: the next
    # older worker has to be told the same.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        Scenario() \
            .given(
                incident_id := an_incident_created_for(conn, dont_care_alert),
                calling(lambda: incidents.walk_in_shape(conn, incident_id, A_LATER_SHAPE))
            ) \
            .when(
                lambda: [incidents.walk_in_shape(conn, incident_id, FIRST_SHAPE),
                         incidents.walk_in_shape(conn, incident_id, FIRST_SHAPE)]
            ) \
            .then(
                the_answer_was([A_LATER_SHAPE, A_LATER_SHAPE])
            )


@pytest.mark.integration
def test_an_incident_walked_by_an_older_release_is_the_newer_ones_to_take_on() -> None:
    dont_care_alert = Alert(service="buki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        Scenario() \
            .given(
                incident_id := an_incident_created_for(conn, dont_care_alert),
                calling(lambda: incidents.walk_in_shape(conn, incident_id, FIRST_SHAPE))
            ) \
            .when(
                lambda: incidents.walk_in_shape(conn, incident_id, A_LATER_SHAPE)
            ) \
            .then(
                the_answer_was(A_LATER_SHAPE)
            )


@pytest.mark.integration
def test_a_withdrawal_rolled_back_by_its_caller_leaves_the_incident_as_it_was() -> None:
    # Committing is the caller's. A withdrawal that committed on its own would
    # stand after its caller rolled back: an incident ended, and no account of
    # it saying so.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        Scenario() \
            .given(
                incident_id := an_incident_created_for(conn, dont_care_alert),
                as_it_was := incidents.get(conn, incident_id),
                calling(written_and_rolled_back(
                    conn, lambda: incidents.withdraw(conn, incident_id, at=utc_now())
                ))
            ) \
            .when(
                lambda: incidents.get(conn, incident_id)
            ) \
            .then(
                the_answer_was(as_it_was)
            )


@pytest.mark.integration
def test_a_resolution_rolled_back_by_its_caller_leaves_the_incident_as_it_was() -> None:
    # Committing is the caller's. A resolution that committed on its own would
    # stand after its caller rolled back: an incident reported over, and no
    # account of it saying so.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        Scenario() \
            .given(
                incident_id := an_incident_created_for(conn, dont_care_alert),
                as_it_was := incidents.get(conn, incident_id),
                calling(written_and_rolled_back(
                    conn, lambda: incidents.resolve(conn, incident_id, at=utc_now())
                ))
            ) \
            .when(
                lambda: incidents.get(conn, incident_id)
            ) \
            .then(
                the_answer_was(as_it_was)
            )


def _a_firing(value: str) -> Reference:
    return Reference(source="some-monitor", kind=ALERT_FIRING, value=value)


def _a_step_writing_the_summary(raw: Stored) -> Stored:
    """Passes on anything it cannot write to, as a shipped step does."""
    if not isinstance(raw, dict):
        return raw

    return {**raw, "summary": SOME_SUMMARY_A_STEP_WROTE}


def _an_incident_written_by_a_newer_argus(conn: psycopg.Connection, alert: Alert) -> str:
    """An incident whose alert is at a shape one on from any this release
    knows, as a newer release would have written it."""
    incident_id = an_incident_created_for(conn, alert)
    conn.execute("UPDATE incident SET shape = %s WHERE id = %s",
                 (RECORD_SHAPES.current(ALERT) + 1, incident_id))

    return incident_id


def _its_alert_is(expected: Alert) -> Assertion[Incident | None]:
    def assertion(incident: Incident | None) -> bool:
        if incident is None:
            raise AssertionError("Expected the incident to be read back, got none.")

        if incident.alert != expected:
            raise AssertionError(
                f"Expected the incident's alert to be {expected}, got {incident.alert}."
            )

        return True

    return assertion


def _the_incidents_are_in_order(expected: list[str]) -> Assertion[list[Incident]]:
    def assertion(listed: list[Incident]) -> bool:
        listed_ids = [incident.id for incident in listed]

        if listed_ids != expected:
            raise AssertionError(
                f"Expected the incidents {expected}, in that order, got {listed_ids}."
            )

        return True

    return assertion


def _the_pages_are(expected: list[list[str]]) -> Assertion[list[HistoryPage]]:
    """That these pages were read, each holding these incidents in this order."""
    def assertion(read: list[HistoryPage]) -> bool:
        pages = [[incident.id for incident in page.incidents] for page in read]

        if pages != expected:
            raise AssertionError(f"Expected the pages {expected}, got {pages}.")

        return True

    return assertion


def _every_page(conn: psycopg.Connection, limit: int) -> list[HistoryPage]:
    """Every page of the history, each asked for by what the one before it answered.

    One more than there are incidents is as many as there can be, so a page that
    leads back to itself fails the case rather than holding it for ever.
    """
    pages = [incidents.get_recent(conn, limit)]

    while pages[-1].older is not None and len(pages) <= MORE_THAN_THERE_ARE:
        pages.append(incidents.get_recent(conn, limit, before=pages[-1].older))

    return pages


def _the_incidents_listed_are(expected: list[str]) -> Assertion[HistoryPage]:
    def assertion(listed: HistoryPage) -> bool:
        listed_ids = [incident.id for incident in listed.incidents]

        if sorted(listed_ids) != sorted(expected):
            raise AssertionError(
                f"Expected the incidents listed to be {sorted(expected)}, got "
                f"{sorted(listed_ids)}."
            )

        return True

    return assertion


def _an_incident_holding(conn: psycopg.Connection, service: str, name: Reference) -> str:
    incident_id = an_incident_created_for(conn, Alert(service=service,
                                                      alert_name="HighErrorRate"))
    references.add(conn, incident_id, [name])

    return incident_id


def _it_ended_as(conn: psycopg.Connection, incident_id: str, status: IncidentStatus) -> None:
    """The incident moved to `status` through the door that status comes
    through - or left where it started, for the status it starts in."""
    match status:
        case IncidentStatus.ACKNOWLEDGED:
            pass
        case IncidentStatus.RESOLVED:
            incidents.resolve(conn, incident_id, at=utc_now())
        case IncidentStatus.WITHDRAWN:
            incidents.withdraw(conn, incident_id, at=utc_now())
        case _:
            incidents.transition(conn, incident_id, status, at=utc_now())


def _the_incident_is(conn: psycopg.Connection,
                     status: str,
                     incident_id: str | None = None) -> Assertion[Any]:
    """The status the incident row carries.

    `incident_id` is optional for the reason it is above.
    """
    def assertion(result: Any) -> bool:
        the_incident = incident_id if incident_id is not None else result
        incident = incidents.get(conn, the_incident)

        if incident is None:
            raise AssertionError(f"No incident found with id [{the_incident}].")

        if incident.status != status:
            raise AssertionError(
                f"Expected status [{status!r}], got [{incident.status!r}]."
            )

        return True

    return assertion


def _the_current_incident_was(expected: str) -> Assertion[Incident | None]:
    """Which incident a live view would open on.

    The absence is reported separately from the wrong choice, because the two
    are different failures: nothing current at all is a front page with no
    incident on it, where the wrong one is a front page confidently showing
    somebody the incident they did not come for.
    """
    def assertion(current: Incident | None) -> bool:
        if current is None:
            raise AssertionError(f"Expected incident [{expected}] to be current, got none.")

        if current.id != expected:
            raise AssertionError(
                f"Expected incident [{expected}] to be current, got [{current.id}]."
            )

        return True

    return assertion


def _nothing_came_back() -> Assertion[IncidentStanding | None]:
    """That the repository answered with an absence rather than a row.

    `None` rather than a falsy stand-in: every caller of these two reads asks
    `is None`, and an empty object would sail past that and be rendered as an
    incident with no fields.
    """
    def assertion(found: IncidentStanding | None) -> bool:
        if found is not None:
            raise AssertionError(f"Expected nothing to come back, got [{found}].")

        return True

    return assertion


def _it_stands_at(incident_id: str,
                  expected: IncidentStatus) -> Assertion[IncidentStanding | None]:
    def assertion(standing: IncidentStanding | None) -> bool:
        found = None if standing is None else (standing.id, standing.status)

        if found != (incident_id, expected):
            raise AssertionError(
                f"Expected incident [{incident_id}] to stand at [{expected}], got {found}."
            )

        return True

    return assertion


def _it_found(expected: str) -> Assertion[IncidentStanding | None]:
    """Which incident an alert arriving again would join."""
    def assertion(found: IncidentStanding | None) -> bool:
        if found is None:
            raise AssertionError(f"Expected incident [{expected}] to be found, got none.")

        if found.id != expected:
            raise AssertionError(
                f"Expected incident [{expected}] to be found, got [{found.id}]."
            )

        return True

    return assertion


def _each_found(expected: str | None) -> Assertion[tuple[IncidentStanding | None, ...]]:
    """That every lookup answered with this incident, or none of them with any."""
    def assertion(answered: tuple[IncidentStanding | None, ...]) -> bool:
        found = [str(each.id) if each is not None else None for each in answered]

        if any(each != expected for each in found):
            raise AssertionError(f"Expected every lookup to find [{expected}], got {found}.")

        return True

    return assertion


def _the_incident_records_an_end(conn: psycopg.Connection, incident_id: str) -> Assertion[Any]:
    def assertion(_result: Any) -> bool:
        incident = incidents.get(conn, incident_id)

        if incident is None:
            raise AssertionError(f"No incident found with id [{incident_id}].")

        if incident.ended_at is None:
            raise AssertionError(
                f"Expected incident [{incident_id}] to record when it ended, got none."
            )

        if incident.ended_at < incident.created_at:
            raise AssertionError(
                f"Expected an end at or after the start [{incident.created_at}], "
                f"got [{incident.ended_at}]."
            )

        return True

    return assertion


def _the_incident_records_no_end(conn: psycopg.Connection, incident_id: str) -> Assertion[Any]:
    def assertion(_result: Any) -> bool:
        incident = incidents.get(conn, incident_id)

        if incident is None:
            raise AssertionError(f"No incident found with id [{incident_id}].")

        if incident.ended_at is not None:
            raise AssertionError(
                f"Expected incident [{incident_id}] to record no end while it is still "
                f"being worked, got [{incident.ended_at}]."
            )

        return True

    return assertion


def _the_incidents_come_back(conn: psycopg.Connection,
                             newest: str,
                             before: str) -> Assertion[Any]:
    """That one incident is listed before another, wherever the rest are.

    Relative rather than positional: the page asked for holds every incident
    there is, so pinning the positions would be an assertion about whatever
    the tests before it left behind.
    """
    def assertion(_result: Any) -> bool:
        listed = [incident.id
                  for incident in incidents.get_recent(conn, MORE_THAN_THERE_ARE).incidents]

        for incident_id in (newest, before):
            if incident_id not in listed:
                raise AssertionError(f"Expected [{incident_id}] to come back at all.")

        if listed.index(newest) > listed.index(before):
            raise AssertionError(
                f"Expected [{newest}] before [{before}], the order was {listed}."
            )

        return True

    return assertion


def _a_resolved_incident_for(conn: psycopg.Connection, alert: Alert) -> str:
    incident_id = incidents.create(conn, alert, at=utc_now())
    incidents.transition(
        conn,
        incident_id,
        IncidentStatus.RESOLVED,
        at=utc_now()
    )

    return incident_id


def _an_incident_at(conn: psycopg.Connection, alert: Alert, status: IncidentStatus) -> str:
    """An incident still being worked, at `status`, committed."""
    incident_id = incidents.create(conn, alert, at=utc_now())
    incidents.transition(conn, incident_id, status, at=utc_now())
    conn.commit()

    return incident_id


def _an_incident_ended_as(conn: psycopg.Connection, alert: Alert, ending: IncidentStatus) -> str:
    """An incident that reached `ending`, committed - its end stamped before
    the resolution that follows gives a later one."""
    incident_id = incidents.create(conn, alert, at=utc_now())
    incidents.transition(conn, incident_id, ending, at=utc_now())
    conn.commit()

    return incident_id


def _the_resolution_reported(*, expected: bool) -> Assertion[bool]:
    def assertion(resolved: object) -> bool:
        if resolved != expected:
            raise AssertionError(
                f"Expected the resolution to report that it "
                f"{"took effect" if expected else "changed nothing"}, "
                f"got [{resolved!r}]."
            )

        return True

    return assertion


def _a_withdrawn_incident_for(conn: psycopg.Connection, alert: Alert) -> str:
    incident_id = incidents.create(conn, alert, at=utc_now())
    incidents.withdraw(conn, incident_id, at=utc_now())

    return incident_id


def _it_reported(*, expected: bool) -> Assertion[bool]:
    def assertion(withdrawn: object) -> bool:
        if withdrawn != expected:
            raise AssertionError(
                f"Expected the withdrawal to report that it "
                f"{"took effect" if expected else "changed nothing"}, "
                f"got [{withdrawn!r}]."
            )

        return True

    return assertion


def _the_transition_reported(*, expected: bool) -> Assertion[bool]:
    def assertion(moved: object) -> bool:
        if moved != expected:
            raise AssertionError(
                f"Expected the transition to report that it "
                f"{"took effect" if expected else "changed nothing"}, "
                f"got [{moved!r}]."
            )

        return True

    return assertion


def _when_it_ended(conn: psycopg.Connection, incident_id: str) -> datetime:
    incident = incidents.get(conn, incident_id)

    assert incident is not None and incident.ended_at is not None

    return incident.ended_at


def _the_incident_opened_at(conn: psycopg.Connection, moment: datetime) -> Assertion[str]:
    def assertion(incident_id: str) -> bool:
        incident = incidents.get(conn, incident_id)

        if incident is None:
            raise AssertionError(f"No incident found with id [{incident_id}].")

        if incident.created_at != moment:
            raise AssertionError(
                f"Expected incident [{incident_id}] to open at [{moment}], got "
                f"[{incident.created_at}]."
            )

        return True

    return assertion


def _the_incident_ended_at(conn: psycopg.Connection,
                           incident_id: str,
                           moment: datetime) -> Assertion[Any]:
    def assertion(_result: Any) -> bool:
        incident = incidents.get(conn, incident_id)

        if incident is None:
            raise AssertionError(f"No incident found with id [{incident_id}].")

        if incident.ended_at != moment:
            raise AssertionError(
                f"Expected incident [{incident_id}] to end at [{moment}], got "
                f"[{incident.ended_at}]."
            )

        return True

    return assertion


def _the_incident_still_ended_at(conn: psycopg.Connection,
                                 incident_id: str,
                                 moment: datetime) -> Assertion[bool]:
    """The end an incident already had is not restamped by a second withdrawal.

    How long an incident lasted is a figure Argus reports, and a withdrawal
    that re-stamped it would stretch that figure by however long it took
    somebody to press the button twice.
    """
    def assertion(_withdrawn: object) -> bool:
        incident = incidents.get(conn, incident_id)

        if incident is None:
            raise AssertionError(f"No incident found with id [{incident_id}].")

        if incident.ended_at != moment:
            raise AssertionError(
                f"Expected incident [{incident_id}] to still record its end at "
                f"[{moment}], got [{incident.ended_at}]."
            )

        return True

    return assertion
