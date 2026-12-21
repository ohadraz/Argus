"""Every party of the stack reads one clock, whatever rate it runs at.

`e2e_replay` runs the stack faster than real time, so that the minutes a case
waits for cost a fraction of themselves. That is only safe if every party agrees
what time it is: Argus's processes and the Target Service work it out from the
epoch and speed they were handed, and the parties whose code is not ours - its
Postgres, the flag provider and the provider's Postgres - are put there by
libfaketime. A party left on the wall's clock would be minutes adrift within a
minute of the stack coming up, and the symptom would be a verdict gone wrong
somewhere else entirely.

So this asserts the agreement itself, the rate, and the one consequence two
databases can show between them: a change the flag provider stamped during an
incident lands inside the incident Argus's own database stamped. It holds on the
real clock as well, which is what the paid `e2e` runs on.

And that faking the clock took nothing else from Argus's Postgres: a deadlock
there is still ended within a second or so of forming, whatever the clock reads.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import Final

import httpx2
import psycopg
import pytest
from argus_testkit import Assertion, Scenario, all_of, calling, eventually
from core import the_clock_named_by, utc_now
from core.models import IncidentStatus
from flag_provider.unleash import UnleashSettings
from psycopg.errors import DeadlockDetected

from tests.e2e.framework.argus import (
    DATABASE_URL,
    MITIGATION_TIMEOUT_SECONDS,
    RECORDED_FALLBACK_DISABLED,
    REQUEST_TIMEOUT_SECONDS,
    TARGET_SERVICE_BASE_URL,
    THE_SERVICE_NAME,
    argus_ended_with_status,
    argus_is_triggered_with_alert,
    incident_id_from,
    the_model_answers_from,
)
from tests.e2e.framework.builders import a_grafana_style_alert_with
from tests.e2e.framework.flags import FLAG_PROVIDER_DATABASE_URL, THE_FALLBACK_FLAG
from tests.e2e.framework.world import a_scenario_was_seeded

# How fast this stack's clock runs, read the way every process of it reads it.
THE_SPEED: Final = the_clock_named_by(os.environ).speed

# How far a database's clock may read from this process's, in simulated seconds.
# A reading takes up to a fifth of a real second to come back, and the clock
# writer refreshes the containers' offset every tenth of one - each worth `speed`
# times itself here. A party on the wall's clock is minutes outside this.
A_DATABASE_MAY_DIFFER_BY: Final = timedelta(seconds=1 + 0.3 * THE_SPEED)

# The same for a party read through its HTTP `Date` header, which is truncated to
# the second, and which Node refreshes about once a real second - so it trails the
# clock by up to `speed` simulated seconds without being wrong.
A_DATE_HEADER_MAY_DIFFER_BY: Final = A_DATABASE_MAY_DIFFER_BY + timedelta(
    seconds=1 + THE_SPEED
)

# How far the measured rate may stray from the configured one. Two readings a real
# second apart, each taking some milliseconds to come back, so not exact.
THE_RATE_MAY_STRAY_BY: Final = 0.2

# How long, in real seconds, a deadlock on Argus's Postgres may stand before it
# is ended. Postgres looks for one `deadlock_timeout` - a second - after a wait
# begins, so ten is room for a slow runner and nothing more. When libfaketime
# handed Postgres the wall's clock inside a wait, the look came as many real
# seconds late as the simulated clock was ahead: twenty minutes, on a CI shard
# whose stack had been up for two.
A_DEADLOCK_IS_ENDED_WITHIN: Final = 10.0

# The provider's records of a flag being switched, which is what Argus's revert is.
A_FLAG_SWITCHED: Final = ("feature-environment-enabled", "feature-environment-disabled")


@pytest.mark.e2e
def test_every_party_of_the_stack_reads_the_clock_argus_reads() -> None:
    Scenario() \
        .given(
            the_parties := {
                "Argus's Postgres": (
                    lambda: _a_database_clock(DATABASE_URL), A_DATABASE_MAY_DIFFER_BY
                ),
                "the flag provider's Postgres": (
                    lambda: _a_database_clock(FLAG_PROVIDER_DATABASE_URL),
                    A_DATABASE_MAY_DIFFER_BY
                ),
                "the flag provider": (
                    lambda: _a_date_header(f"{UnleashSettings().base_url}/health"),
                    A_DATE_HEADER_MAY_DIFFER_BY
                ),
                "the Target Service": (
                    lambda: _a_date_header(f"{TARGET_SERVICE_BASE_URL}/health"),
                    A_DATE_HEADER_MAY_DIFFER_BY
                )
            }
        ) \
        .when(
            lambda: _how_far_each_reads_from_argus(the_parties)
        ) \
        .then(
            all_of(*(
                _reads_within(party, allowed)
                for party, (_, allowed) in the_parties.items()
            ))
        )


@pytest.mark.e2e
def test_the_stacks_clock_runs_at_the_speed_it_was_given() -> None:
    # Read off Argus's Postgres, which is faked through libfaketime: agreement at
    # one instant could be a fixed offset that happened to match, and this is what
    # says the offset grows at the rate it should.
    some_real_seconds = 1.0

    Scenario() \
        .given(
            some_real_seconds
        ) \
        .when(
            lambda: _the_rate_argus_postgres_runs_at_over(some_real_seconds)
        ) \
        .then(
            _the_rate_is(THE_SPEED)
        )


@pytest.mark.e2e
def test_a_deadlock_on_argus_postgres_is_ended_within_seconds() -> None:
    # Two sessions, each holding the lock the other then asks for. Advisory
    # locks, so no table of Argus's is touched and no case's rows are waited on.
    some_lock = 7_340_001
    some_other_lock = 7_340_002

    Scenario() \
        .given(
            (some_lock, some_other_lock)
        ) \
        .when(
            lambda: _the_seconds_a_deadlock_stood_between(some_lock, some_other_lock)
        ) \
        .then(
            _it_was_ended_within(A_DEADLOCK_IS_ENDED_WITHIN)
        )


@pytest.mark.e2e
def test_a_flag_argus_switched_is_dated_inside_the_incident_argus_recorded() -> None:
    # Two databases, each faked on its own: the provider's stamps the flag Argus
    # switched back on, Argus's stamps the incident and the action. On one clock
    # the first lies between the action and the incident's end; on two, it lies
    # wherever the gap between them puts it.
    some_alert = a_grafana_style_alert_with(service=THE_SERVICE_NAME,
                                            alert_name="HighErrorRate",
                                            severity="critical")

    Scenario() \
        .given(
            calling(a_scenario_was_seeded("fallback-disabled",
                                          as_recorded_in=RECORDED_FALLBACK_DISABLED)),
            calling(the_model_answers_from(RECORDED_FALLBACK_DISABLED))
        ) \
        .when(
            argus_is_triggered_with_alert(some_alert)
        ) \
        .then(
            eventually(
                all_of(
                    argus_ended_with_status(IncidentStatus.MITIGATED),
                    _argus_switched_the_flag_inside_the_incident(THE_FALLBACK_FLAG)
                ),
                timeout=MITIGATION_TIMEOUT_SECONDS
            )
        )


def _a_database_clock(url: str) -> datetime:
    with psycopg.connect(url) as conn:
        row = conn.execute("SELECT clock_timestamp()").fetchone()

    if row is None:
        raise AssertionError(f"The database at [{url}] answered no time at all.")

    instant: datetime = row[0]

    return instant


def _a_date_header(url: str) -> datetime:
    response = httpx2.get(url, timeout=REQUEST_TIMEOUT_SECONDS)

    return parsedate_to_datetime(response.headers["date"])


def _how_far_each_reads_from_argus(
    parties: dict[str, tuple[Callable[[], datetime], timedelta]]
) -> dict[str, timedelta]:
    """Each party's reading less this process's, taken just before it."""
    offsets = {}

    for party, (read, _) in parties.items():
        argus_reads = utc_now()
        offsets[party] = read() - argus_reads

    return offsets


def _the_rate_argus_postgres_runs_at_over(real_seconds: float) -> float:
    real_before = time.monotonic()
    first = _a_database_clock(DATABASE_URL)
    time.sleep(real_seconds)
    second = _a_database_clock(DATABASE_URL)

    return (second - first).total_seconds() / (time.monotonic() - real_before)


def _the_seconds_a_deadlock_stood_between(one_lock: int, another_lock: int) -> float:
    """How many real seconds two sessions deadlocked on Argus's Postgres waited
    before Postgres ended one of them.

    Each takes one lock, then asks for the other's. The one Postgres ends gives
    its lock up as its transaction fails, and the other is then granted it - so
    both asks are over once the deadlock is. Where they are not within twice the
    bound, both are cancelled rather than waited out, so a deadlock nobody ends
    fails this case and does not hold the run for as long as it stands.
    """
    with psycopg.connect(DATABASE_URL) as one, psycopg.connect(DATABASE_URL) as another:
        try:
            _takes(one, one_lock)
            _takes(another, another_lock)
            started = time.monotonic()

            with ThreadPoolExecutor(max_workers=2) as both:
                asks = [both.submit(_asks_for, one, another_lock),
                        both.submit(_asks_for, another, one_lock)]
                _, standing = wait(asks, timeout=2 * A_DEADLOCK_IS_ENDED_WITHIN)

                if standing:
                    one.cancel_safe()
                    another.cancel_safe()

                wait(asks)

            return time.monotonic() - started
        finally:
            one.rollback()
            another.rollback()


def _takes(conn: psycopg.Connection, lock: int) -> None:
    conn.execute("SELECT pg_advisory_xact_lock(%s)", (lock,))


def _asks_for(conn: psycopg.Connection, lock: int) -> None:
    """Waits for `lock`, and takes being ended for the deadlock as an answer."""
    try:
        _takes(conn, lock)
    except DeadlockDetected:
        return


def _the_incident_and_its_first_action(incident_id: str) -> tuple[datetime, datetime, datetime]:
    """When Argus's database says the incident began, ended, and was first acted on.

    Raises while the incident has not ended, which `eventually` reads as not yet.
    """
    with psycopg.connect(DATABASE_URL) as conn:
        row = conn.execute(
            "SELECT i.created_at, i.ended_at, min(a.taken_at) "
            "FROM incident i JOIN action a ON a.incident_id = i.id "
            "WHERE i.id = %s GROUP BY i.id",
            (incident_id,)
        ).fetchone()

    if row is None or row[1] is None:
        raise AssertionError(
            f"Incident [{incident_id}] has not ended with an action taken yet: {row}."
        )

    return row[0], row[1], row[2]


def _the_flag_switches_argus_made(flag: str) -> list[datetime]:
    with psycopg.connect(FLAG_PROVIDER_DATABASE_URL) as conn:
        rows = conn.execute(
            "SELECT created_at FROM events "
            "WHERE feature_name = %s AND created_by = %s AND type = ANY(%s) "
            "ORDER BY id",
            (flag, UnleashSettings().actor, list(A_FLAG_SWITCHED))
        ).fetchall()

    return [row[0] for row in rows]


def _reads_within(party: str, allowed: timedelta) -> Assertion[dict[str, timedelta]]:
    def assertion(offsets: dict[str, timedelta]) -> bool:
        offset = offsets[party]

        if abs(offset) > allowed:
            raise AssertionError(
                f"Expected {party} to read within [{allowed.total_seconds():.1f}s] of "
                f"Argus's clock, running at [{THE_SPEED:g}] times real time, and it "
                f"read [{offset.total_seconds():+.1f}s] from it."
            )

        return True

    return assertion


def _the_rate_is(expected: float) -> Assertion[float]:
    def assertion(rate: float) -> bool:
        if abs(rate - expected) > THE_RATE_MAY_STRAY_BY * expected:
            raise AssertionError(
                f"Expected Argus's Postgres to run at [{expected:g}] times real time, "
                f"and it ran at [{rate:.2f}]."
            )

        return True

    return assertion


def _it_was_ended_within(seconds: float) -> Assertion[float]:
    def assertion(stood: float) -> bool:
        if stood > seconds:
            raise AssertionError(
                f"Expected a deadlock on Argus's Postgres to be ended within "
                f"[{seconds:g}s], and it stood for [{stood:.1f}s]."
            )

        return True

    return assertion


def _argus_switched_the_flag_inside_the_incident(flag: str) -> Assertion[httpx2.Response]:
    def assertion(response: httpx2.Response) -> bool:
        created_at, ended_at, first_action_at = _the_incident_and_its_first_action(
            incident_id_from(response)
        )
        switches = _the_flag_switches_argus_made(flag)
        outside = [
            at for at in switches
            if not (first_action_at - A_DATABASE_MAY_DIFFER_BY
                    <= at
                    <= ended_at + A_DATABASE_MAY_DIFFER_BY)
        ]

        if not switches or outside:
            raise AssertionError(
                f"Expected the flag provider to date Argus's switches of [{flag}] "
                f"between the first action [{first_action_at}] and the end "
                f"[{ended_at}] of the incident created [{created_at}], and it dated "
                f"them {switches}."
            )

        return True

    return assertion
