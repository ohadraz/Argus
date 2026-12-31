"""One fault two rules see, from the second alert to what becomes of it.

Intake, the queue, the worker and what asks the rules, joined as the processes join them:
the web process keeps the second alert with the open incident, and the worker asks its rule
once the walk is over. The worker is on a pool logged in as its own role and fenced by the
run it holds, as its process is, so that opening an incident from there is something the
database lets it do. Only the walk and the alerting platform are stood in for. What each
part owes on its own is its module's suite to say; this is that the two processes agree on
what is kept between them.
"""

from __future__ import annotations

from collections.abc import Generator, Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from typing import Any, Final
from unittest.mock import create_autospec

import pytest
from argus_testkit import Assertion, Scenario, all_of, as_handed, calling, the_answer_was
from core import Holding, utc_now
from core.models import Alert, IncidentStatus
from evidence_contract import AlertRuleStanding, ServiceUnderRule
from incident_record import (
    ended_by_a_person_via,
    events_into_connection,
    incident_reads_over,
    start_incident,
)
from incident_record.repository import incidents
from mitigation import RuleReader
from orchestrator import JoinedRules, RunSettings, Worker
from postgres import (
    DatabaseSettings,
    ProcessRole,
    connect_from_env,
    open_pool,
    set_logins,
)

SOME_SERVICE = "kuki-service"
THE_FIRST_ALERT = Alert(service=SOME_SERVICE, alert_name="HighErrorRate", rule="errors-rule")
THE_SECOND_ALERT = Alert(service=SOME_SERVICE, alert_name="HighLatency", rule="latency-rule")

THE_ROLE: Final = ProcessRole.WORKER
SOME_PASSWORD: Final = "a password configured for this process"

# Long past the moment any rule would have stopped, so no run waits for one.
LONG_AFTER = timedelta(days=1)


@pytest.fixture(autouse=True)
def the_role_let_in(a_clean_database: None) -> Iterator[None]:
    """The worker's role, able to log in for the case and shut after it: a role is the
    server's rather than the schema's, so emptying the tables leaves its login."""
    with connect_from_env() as conn:
        set_logins(conn, {THE_ROLE: SOME_PASSWORD})

    yield

    with connect_from_env() as conn:
        set_logins(conn, {THE_ROLE: None})


@pytest.mark.component
def test_a_second_rule_that_stops_with_the_first_costs_no_second_walk() -> None:
    walked: list[Alert] = []

    with _a_worker(walked, the_second_rule_says=ServiceUnderRule.NORMAL) as a_worker:
        Scenario() \
            .given(
                calling(lambda: _received(THE_FIRST_ALERT)),
                calling(lambda: _received(THE_SECOND_ALERT))
            ) \
            .when(
                lambda: [a_worker.take_a_run(), a_worker.take_a_run()]
            ) \
            .then(all_of(
                the_answer_was([True, False]),
                _walked_for(walked, THE_FIRST_ALERT)
            ))


@pytest.mark.component
def test_a_second_rule_that_goes_on_firing_is_walked_as_an_incident_of_its_own() -> None:
    walked: list[Alert] = []

    with _a_worker(walked, the_second_rule_says=ServiceUnderRule.NOT_NORMAL) as a_worker:
        Scenario() \
            .given(
                calling(lambda: _received(THE_FIRST_ALERT)),
                calling(lambda: _received(THE_SECOND_ALERT))
            ) \
            .when(
                lambda: [a_worker.take_a_run(), a_worker.take_a_run(), a_worker.take_a_run()]
            ) \
            .then(all_of(
                the_answer_was([True, True, False]),
                _walked_for(walked, THE_FIRST_ALERT, THE_SECOND_ALERT)
            ))


@pytest.mark.component
def test_a_second_rule_firing_again_while_its_incident_is_settled_is_walked_once() -> None:
    # The monitor reminds of it in between: the reminder joins what goes on with it.
    walked: list[Alert] = []

    with _a_worker(walked, the_second_rule_says=ServiceUnderRule.NOT_NORMAL) as a_worker:
        Scenario() \
            .given(
                calling(lambda: _received(THE_FIRST_ALERT)),
                calling(lambda: _received(THE_SECOND_ALERT)),
                calling(a_worker.take_a_run),
                calling(lambda: _received(THE_SECOND_ALERT))
            ) \
            .when(
                lambda: [a_worker.take_a_run(), a_worker.take_a_run()]
            ) \
            .then(all_of(
                the_answer_was([True, False]),
                _walked_for(walked, THE_FIRST_ALERT, THE_SECOND_ALERT)
            ))


def _received(alert: Alert) -> str:
    return start_incident(alert, connect_from_env, events_into_connection)


@contextmanager
def _a_worker(walked: list[Alert], *,
              the_second_rule_says: ServiceUnderRule) -> Generator[Worker]:
    """A worker as its root wires it, whose walk notes the alert it was for in `walked` and
    ends the incident as mitigated."""
    holding = Holding()

    with open_pool(DatabaseSettings(database_user=THE_ROLE.value,
                                    database_password=SOME_PASSWORD), holding=holding) as pool:
        def walk(incident_id: str) -> None:
            with pool.connection() as conn:
                incident = incidents.get(conn, incident_id)
                assert incident is not None
                walked.append(incident.alert)
                incidents.transition(conn, incident_id, IncidentStatus.MITIGATED, at=utc_now())
                conn.commit()

        yield Worker(
            connections=pool.connection,
            walk=walk,
            unwind=lambda dont_care_incident_id: None,
            ended_by_a_person=ended_by_a_person_via(pool.connection),
            ask_after=JoinedRules(
                reads=incident_reads_over(pool.connection),
                read_rule=create_autospec(RuleReader, instance=True,
                                          return_value=_a_standing(the_second_rule_says)),
                reporting_lag_minutes=0, now=_long_after
            ),
            holding=holding,
            settings=as_handed(RunSettings)()
        )


def _long_after() -> datetime:
    return utc_now() + LONG_AFTER


def _a_standing(service_is: ServiceUnderRule) -> AlertRuleStanding:
    return AlertRuleStanding(rule="latency-rule", service_is=service_is, evaluated_at=utc_now(),
                             range_seconds=300, interval_seconds=60, keep_firing_for_seconds=0,
                             pending_seconds=0)


def _walked_for(walked: list[Alert], *expected: Alert) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        if walked != list(expected):
            raise AssertionError(f"Expected a walk for each of [{list(expected)}] and no other, "
                                 f"got [{walked}].")

        return True

    return assertion
