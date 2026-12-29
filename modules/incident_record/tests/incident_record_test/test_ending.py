"""The one question a walk asks about itself: has a person ended this incident,
and how.

Two people's endings and two answers, because the walk does opposite things
with them. A withdrawal sends it out at once and has its changes put back; a
resolution sends it on to remember and write the incident up, and puts nothing
back. A plain "no longer wanted" would have to be one of those, and either is
the wrong one half the time.

And the question the walk asks of its own claim, put to the database that
holds it: a run is still held while its claim is the one the run is at, and
no longer once another worker has taken it back.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from argus_testkit import Assertion, Scenario, an_error_was_raised, attempting, calling
from core import Fence, Holding, RunLost, utc_now
from core.models import Alert, IncidentStatus
from incident_record.ending import (
    EndedByAPerson,
    StillHeld,
    still_held_via,
    wanted_until_a_person_ends_it,
)
from incident_record.repository import incidents, runs
from postgres import connect_from_env

DONT_CARE_INCIDENT_ID = "buki-123"

# The first claim's lease is over before it begins, which is what lets the
# second claim take the run back; the second's outlasts the test.
A_LEASE_ALREADY_OVER = timedelta(seconds=-1)
A_GENEROUS_LEASE = timedelta(minutes=5)


@pytest.mark.unit
def test_an_incident_nobody_ended_is_still_wanted() -> None:
    # The yes-or-no the agents and the nodes ask between their steps. Unless
    # told otherwise they stop for either ending alike, so they need only
    # whether there is one.
    Scenario() \
        .given(
            nobody_ended_it := _an_ending_of(None)
        ) \
        .when(
            lambda: wanted_until_a_person_ends_it(nobody_ended_it, _held(still=True))(
                DONT_CARE_INCIDENT_ID
            )
        ) \
        .then(
            _it_is_wanted(expected=True)
        )


@pytest.mark.unit
@pytest.mark.parametrize("ending", [IncidentStatus.WITHDRAWN, IncidentStatus.RESOLVED])
def test_an_incident_a_person_ended_is_no_longer_wanted(ending: IncidentStatus) -> None:
    # A resolution is as much a reason to stop the next step as a withdrawal
    # is. What happens after the stop differs, and is decided where the ending
    # itself is read.
    Scenario() \
        .given(
            a_person_ended_it := _an_ending_of(ending)
        ) \
        .when(
            lambda: wanted_until_a_person_ends_it(a_person_ended_it, _held(still=True))(
                DONT_CARE_INCIDENT_ID
            )
        ) \
        .then(
            _it_is_wanted(expected=False)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("ending", "wanted"),
                         [(IncidentStatus.RESOLVED, True), (IncidentStatus.WITHDRAWN, False)],
                         ids=["resolved", "withdrawn"])
def test_a_step_only_a_withdrawal_stops_is_still_wanted_after_a_resolution(
    ending: IncidentStatus, *, wanted: bool
) -> None:
    # The investigation's question. A person who reported the incident
    # resolved is owed the write-up, and its cause is what the investigation
    # finds - so a resolution lets the investigation reach its answer. A
    # withdrawal is owed nothing, and stops it as it stops every other step.
    Scenario() \
        .given(
            a_person_ended_it := _an_ending_of(ending)
        ) \
        .when(
            lambda: wanted_until_a_person_ends_it(a_person_ended_it, _held(still=True),
                                                  stops_for=frozenset({IncidentStatus.WITHDRAWN}))(
                DONT_CARE_INCIDENT_ID
            )
        ) \
        .then(
            _it_is_wanted(expected=wanted)
        )


@pytest.mark.unit
def test_the_question_asks_about_the_incident_it_was_asked_about() -> None:
    asked: list[str] = []

    Scenario() \
        .given(
            recording := _an_ending_recording_who_it_asks_about(asked)
        ) \
        .when(
            lambda: wanted_until_a_person_ends_it(recording, _held(still=True))("some-incident")
        ) \
        .then(
            _it_asked_about(asked, "some-incident")
        )


@pytest.mark.unit
def test_an_incident_whose_run_was_taken_back_is_not_answered_but_told_lost() -> None:
    # Asked between model turns, so a walk that lost its run stops at its next
    # turn rather than paying for every turn left in its budget - and the
    # incident is not the question any more: the run is somebody else's.
    Scenario() \
        .given(
            nobody_ended_it := _an_ending_of(None),
            taken_back := _held(still=False)
        ) \
        .when(attempting(
            lambda: wanted_until_a_person_ends_it(nobody_ended_it, taken_back)(
                DONT_CARE_INCIDENT_ID
            ),
            even=RunLost
        )) \
        .then(
            an_error_was_raised(RunLost)
        )


@pytest.mark.unit
def test_a_process_holding_no_run_has_none_to_lose() -> None:
    # A suite, or anything else asking with no run in hand: nothing is held,
    # so nothing was taken back, and the database is never asked.
    Scenario() \
        .given(
            holding := Holding()
        ) \
        .when(
            lambda: still_held_via(_no_connections_at_all, holding)()
        ) \
        .then(
            _the_run_is_held(expected=True)
        )


@pytest.mark.integration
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
            _the_run_is_held(expected=not taken_back)
        )


def _held(*, still: bool) -> StillHeld:
    def still_held() -> bool:
        return still

    return still_held


def _no_connections_at_all() -> Any:
    raise AssertionError("Expected nothing asked of the database, and it was.")


def _an_ending_of(ending: IncidentStatus | None) -> EndedByAPerson:
    def ended_by_a_person(dont_care_incident_id: str, /) -> IncidentStatus | None:
        return ending

    return ended_by_a_person


def _an_ending_recording_who_it_asks_about(asked: list[str]) -> EndedByAPerson:
    def ended_by_a_person(incident_id: str, /) -> IncidentStatus | None:
        asked.append(incident_id)
        return None

    return ended_by_a_person


def _it_is_wanted(*, expected: bool) -> Assertion[bool]:
    def assertion(wanted: object) -> bool:
        if wanted is not expected:
            raise AssertionError(
                f"Expected the incident {"still" if expected else "no longer"} wanted, "
                f"got [{wanted!r}]."
            )

        return True

    return assertion


def _it_asked_about(asked: list[str], incident_id: str) -> Assertion[bool]:
    def assertion(dont_care_wanted: object) -> bool:
        if asked != [incident_id]:
            raise AssertionError(
                f"Expected one question about [{incident_id}], got {asked}."
            )

        return True

    return assertion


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

        if claimed is None or claimed.id != held.run_id:
            raise AssertionError(
                f"Expected the run [{held.run_id}] to be the one taken back, got {claimed}."
            )


def _asked_while_holding(holding: Holding, held: Fence, still_held: StillHeld) -> bool:
    with holding.of(held, incident_id=DONT_CARE_INCIDENT_ID):
        return still_held()


def _the_run_is_held(*, expected: bool) -> Assertion[bool]:
    """Whether this claim still holds its run."""
    def assertion(held: object) -> bool:
        if held is not expected:
            raise AssertionError(
                f"Expected the run {"still" if expected else "no longer"} held by this "
                f"claim, got [{held!r}]."
            )

        return True

    return assertion
