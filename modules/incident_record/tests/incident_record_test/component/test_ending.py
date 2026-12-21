"""Whether a person ended an incident, and how, asked of the record itself.

The question `test_ending` puts to the walk's own reading, put here to the
incident's row in a real database: an ending of nobody's, a withdrawal and a
resolution each read as what they are, a row whose alert cannot be read still
known to be withdrawn, a missing row read as withdrawn - and the run still held
while its claim is the one the run is at.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from argus_testkit import Assertion, Scenario, calling
from core import Fence, Holding, utc_now
from core.models import Alert, IncidentStatus
from incident_record.ending import StillHeld, ended_by_a_person_via, still_held_via
from incident_record.repository import incidents, runs
from postgres import connect_from_env

from incident_record_test.framework.assertions import the_run_is_held
from incident_record_test.framework.builders import an_incident_whose_alert_cannot_be_read

# The first claim's lease is over before it begins, which is what lets the
# second claim take the run back; the second's outlasts the test.
A_LEASE_ALREADY_OVER = timedelta(seconds=-1)
A_GENEROUS_LEASE = timedelta(minutes=5)


@pytest.mark.component
def test_an_incident_argus_is_working_on_was_ended_by_nobody(a_clean_database: None) -> None:
    some_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, some_alert, at=utc_now())
        incidents.transition(conn, incident_id, IncidentStatus.MITIGATING, at=utc_now())
        conn.commit()

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: ended_by_a_person_via(connect_from_env)(incident_id)
        ) \
        .then(
            _it_answers(None)
        )


@pytest.mark.component
def test_an_incident_argus_ended_itself_was_ended_by_nobody(a_clean_database: None) -> None:
    # Argus's own endings are not a person's. A mitigated incident read as
    # ended by somebody would have the walk skip the Code-Fix it goes on to.
    some_alert = Alert(service="buki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, some_alert, at=utc_now())
        incidents.transition(conn, incident_id, IncidentStatus.MITIGATED, at=utc_now())
        conn.commit()

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: ended_by_a_person_via(connect_from_env)(incident_id)
        ) \
        .then(
            _it_answers(None)
        )


@pytest.mark.component
def test_an_incident_somebody_withdrew_was_ended_by_a_withdrawal(a_clean_database: None) -> None:
    some_alert = Alert(service="muki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, some_alert, at=utc_now())
        incidents.withdraw(conn, incident_id, at=utc_now())

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: ended_by_a_person_via(connect_from_env)(incident_id)
        ) \
        .then(
            _it_answers(IncidentStatus.WITHDRAWN)
        )


@pytest.mark.component
def test_an_incident_somebody_resolved_was_ended_by_a_resolution(a_clean_database: None) -> None:
    some_alert = Alert(service="tuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, some_alert, at=utc_now())
        incidents.resolve(conn, incident_id, at=utc_now())

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: ended_by_a_person_via(connect_from_env)(incident_id)
        ) \
        .then(
            _it_answers(IncidentStatus.RESOLVED)
        )


@pytest.mark.component
def test_an_incident_whose_alert_cannot_be_read_is_still_known_to_be_withdrawn(
    a_clean_database: None
) -> None:
    # The answer is the status alone. Not answered, the changes a withdrawal
    # promises to put back would be left standing.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        incident_id = an_incident_whose_alert_cannot_be_read(conn, dont_care_alert)
        incidents.withdraw(conn, incident_id, at=utc_now())

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: ended_by_a_person_via(connect_from_env)(incident_id)
        ) \
        .then(
            _it_answers(IncidentStatus.WITHDRAWN)
        )


@pytest.mark.component
def test_an_incident_with_no_row_at_all_reads_as_withdrawn(a_clean_database: None) -> None:
    # Reading a missing incident as "carry on" is how a walk goes on writing
    # rows for something that no longer exists - which is the state a suite
    # leaves behind when it empties the database between cases. Withdrawn
    # rather than resolved, because a walk stopped by a withdrawal writes
    # nothing more, and one stopped by a resolution goes on to write a
    # postmortem for an incident that is not there.
    some_incident_id_nobody_created = "5ff3b8e4-6d2a-4b1e-9a77-0c9a1d2e3f40"

    Scenario() \
        .given(
            some_incident_id_nobody_created
        ) \
        .when(
            lambda: ended_by_a_person_via(connect_from_env)(some_incident_id_nobody_created)
        ) \
        .then(
            _it_answers(IncidentStatus.WITHDRAWN)
        )


@pytest.mark.component
@pytest.mark.parametrize("taken_back", [False, True], ids=["still-its-claim", "taken-back"])
def test_a_run_is_still_held_while_its_claim_is_the_one_the_run_is_at(
    *, taken_back: bool, a_clean_database: None
) -> None:
    holding = Holding()

    Scenario() \
        .given(
            held := _a_claimed_run(),
            calling(lambda: _the_run_taken_back(held) if taken_back else None)
        ) \
        .when(
            lambda: _asked_while_holding(holding, held, still_held_via(connect_from_env, holding))
        ) \
        .then(
            the_run_is_held(expected=not taken_back)
        )


def _a_claimed_run() -> Fence:
    """An incident whose run a worker has claimed, as the claim it holds."""
    some_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, some_alert, at=utc_now())
        runs.enqueue(conn, incident_id)
        claimed = runs.claim(conn, "worker-that-was-paused", A_LEASE_ALREADY_OVER)
        assert claimed is not None

    return Fence(run_id=claimed.id, epoch=claimed.epoch)


def _the_run_taken_back(held: Fence) -> None:
    """Its lease already over, so the next worker to look takes it."""
    with connect_from_env() as conn:
        claimed = runs.claim(conn, "worker-that-came-after", A_GENEROUS_LEASE)
        assert claimed is not None and claimed.id == held.run_id


def _asked_while_holding(holding: Holding, held: Fence, still_held: StillHeld) -> bool:
    with holding.of(held):
        return still_held()


def _it_answers(expected: IncidentStatus | None) -> Assertion[IncidentStatus | None]:
    def assertion(ending: IncidentStatus | None) -> bool:
        if ending is not expected:
            raise AssertionError(
                f"Expected the incident to read as ended by [{expected}], got [{ending!r}]."
            )

        return True

    return assertion
