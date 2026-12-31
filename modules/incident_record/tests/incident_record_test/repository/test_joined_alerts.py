"""The alerts of other rules kept with an incident: one for a rule at a time, the rule's
newest, until the incident's run settles."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg
import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    calling,
    the_answer_was,
)
from core import utc_now
from core.models import Alert, IncidentStatus
from core.stored import Shapes, Stored, Unreadable
from incident_record.incident import JoinedAlert, KeptAlert
from incident_record.repository import incidents, joined_alerts
from incident_record.repository.shapes import ALERT
from postgres import connect_from_env

SOME_SERVICE = "kuki-service"
SOME_RULE = "latency-rule"
# The alert the incident was opened for, by another rule than those that join.
THE_FIRST_RULE_S = Alert(service=SOME_SERVICE, alert_name="HighErrorRate", rule="errors-rule")
SOME_ALERT = Alert(service=SOME_SERVICE, alert_name="HighLatency", rule=SOME_RULE)
WHEN_IT_JOINED = datetime(2026, 10, 14, 16, 2, tzinfo=UTC)
A_MOMENT_LATER = WHEN_IT_JOINED + timedelta(minutes=3)


@pytest.mark.integration
def test_an_alert_kept_is_read_back_whole_with_when_it_arrived() -> None:
    with connect_from_env() as conn:
        incident_id = incidents.create(conn, THE_FIRST_RULE_S, at=utc_now())

        Scenario() \
            .given(calling(lambda: joined_alerts.keep(conn, incident_id, SOME_ALERT,
                                                      at=WHEN_IT_JOINED))) \
            .when(lambda: joined_alerts.get_unsettled_by_incident(conn, incident_id)) \
            .then(_they_are((SOME_RULE, WHEN_IT_JOINED, SOME_ALERT)))


@pytest.mark.integration
def test_an_alert_that_takes_the_kept_one_s_place_is_the_one_read_back() -> None:
    a_newer_one = SOME_ALERT.model_copy(update={"summary": "slower still"})

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, THE_FIRST_RULE_S, at=utc_now())

        Scenario() \
            .given(
                calling(lambda: joined_alerts.keep(conn, incident_id, SOME_ALERT,
                                                   at=WHEN_IT_JOINED)),
                calling(lambda: joined_alerts.replace(conn, _the_one_kept(conn).id, a_newer_one,
                                                      at=A_MOMENT_LATER))
            ) \
            .when(lambda: joined_alerts.get_unsettled_by_incident(conn, incident_id)) \
            .then(_they_are((SOME_RULE, A_MOMENT_LATER, a_newer_one)))


@pytest.mark.integration
def test_an_incident_keeps_one_unsettled_alert_of_a_rule() -> None:
    with connect_from_env() as conn:
        incident_id = incidents.create(conn, THE_FIRST_RULE_S, at=utc_now())

        Scenario() \
            .given(calling(lambda: joined_alerts.keep(conn, incident_id, SOME_ALERT,
                                                      at=WHEN_IT_JOINED))) \
            .when(attempting(lambda: joined_alerts.keep(conn, incident_id, SOME_ALERT,
                                                        at=A_MOMENT_LATER))) \
            .then(an_error_was_raised(psycopg.errors.UniqueViolation))


@pytest.mark.integration
def test_alerts_are_read_back_in_the_order_their_rules_joined() -> None:
    the_second = Alert(service=SOME_SERVICE, alert_name="Saturation", rule="a-rule-after")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, THE_FIRST_RULE_S, at=utc_now())

        Scenario() \
            .given(
                calling(lambda: joined_alerts.keep(conn, incident_id, the_second,
                                                   at=A_MOMENT_LATER)),
                calling(lambda: joined_alerts.keep(conn, incident_id, SOME_ALERT,
                                                   at=WHEN_IT_JOINED))
            ) \
            .when(lambda: joined_alerts.get_unsettled_by_incident(conn, incident_id)) \
            .then(_they_are((SOME_RULE, WHEN_IT_JOINED, SOME_ALERT),
                            ("a-rule-after", A_MOMENT_LATER, the_second)))


@pytest.mark.integration
@pytest.mark.parametrize("ending", [None, IncidentStatus.MITIGATED, IncidentStatus.WITHDRAWN],
                         ids=["still-going-on", "mitigated", "withdrawn"])
def test_a_rule_s_unsettled_alert_is_found_however_its_incident_stands(
        ending: IncidentStatus | None) -> None:
    with connect_from_env() as conn:
        incident_id = incidents.create(conn, THE_FIRST_RULE_S, at=utc_now())

        Scenario() \
            .given(
                calling(lambda: joined_alerts.keep(conn, incident_id, SOME_ALERT,
                                                   at=WHEN_IT_JOINED)),
                calling(lambda: ending is None
                        or incidents.transition(conn, incident_id, ending, at=utc_now()))
            ) \
            .when(lambda: joined_alerts.get_unsettled_by_rule_and_service(
                conn, SOME_RULE, SOME_SERVICE)) \
            .then(_it_is_kept_with(incident_id))


@pytest.mark.integration
@pytest.mark.parametrize(("rule", "service"), [("some-other-rule", SOME_SERVICE),
                                               (SOME_RULE, "buki-service")],
                         ids=["another-rule", "another-service"])
def test_a_rule_with_no_alert_kept_for_the_service_has_none_found(rule: str,
                                                                  service: str) -> None:
    with connect_from_env() as conn:
        incident_id = incidents.create(conn, THE_FIRST_RULE_S, at=utc_now())

        Scenario() \
            .given(calling(lambda: joined_alerts.keep(conn, incident_id, SOME_ALERT,
                                                      at=WHEN_IT_JOINED))) \
            .when(lambda: joined_alerts.get_unsettled_by_rule_and_service(conn, rule, service)) \
            .then(the_answer_was(None))


@pytest.mark.integration
def test_an_alert_settled_is_neither_read_back_nor_found() -> None:
    with connect_from_env() as conn:
        incident_id = incidents.create(conn, THE_FIRST_RULE_S, at=utc_now())
        another = incidents.create(conn, SOME_ALERT, at=utc_now())

        Scenario() \
            .given(
                calling(lambda: joined_alerts.keep(conn, incident_id, SOME_ALERT,
                                                   at=WHEN_IT_JOINED)),
                calling(lambda: joined_alerts.settle(conn, _the_one_kept(conn).id,
                                                     at=A_MOMENT_LATER, taken_up_by=another))
            ) \
            .when(lambda: (joined_alerts.get_unsettled_by_incident(conn, incident_id),
                           joined_alerts.get_unsettled_by_rule_and_service(
                               conn, SOME_RULE, SOME_SERVICE))) \
            .then(the_answer_was(([], None)))


@pytest.mark.integration
def test_an_alert_an_older_argus_kept_is_brought_up_to_date() -> None:
    # Of the kind an incident's own alert is, so by the steps that kind takes.
    a_step_to_come = Shapes(upcasters={ALERT: (_with_no_step, _with_a_summary)})

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, THE_FIRST_RULE_S, at=utc_now())

        Scenario() \
            .given(
                calling(lambda: joined_alerts.keep(conn, incident_id, SOME_ALERT,
                                                   at=WHEN_IT_JOINED)),
                calling(lambda: conn.execute("UPDATE joined_alert SET shape = 2"))
            ) \
            .when(lambda: joined_alerts.get_unsettled_by_incident(conn, incident_id,
                                                                  a_step_to_come)) \
            .then(_they_are((SOME_RULE, WHEN_IT_JOINED,
                             SOME_ALERT.model_copy(update={"summary": "brought up"}))))


@pytest.mark.integration
@pytest.mark.parametrize(("spoiled", "newer"), [("shape = 999", True),
                                                ("alert_payload = '{}'", False)],
                         ids=["a-newer-argus-wrote-it", "nobody-can-read-it"])
def test_an_alert_that_cannot_be_read_is_there_by_its_rule_and_with_why(spoiled: str,
                                                                        *,
                                                                        newer: bool) -> None:
    with connect_from_env() as conn:
        incident_id = incidents.create(conn, THE_FIRST_RULE_S, at=utc_now())

        Scenario() \
            .given(
                calling(lambda: joined_alerts.keep(conn, incident_id, SOME_ALERT,
                                                   at=WHEN_IT_JOINED)),
                calling(lambda: conn.execute(f"UPDATE joined_alert SET {spoiled}"))
            ) \
            .when(lambda: joined_alerts.get_unsettled_by_incident(conn, incident_id)) \
            .then(_the_only_one_is_unreadable(SOME_RULE, newer=newer))


@pytest.mark.integration
def test_an_alert_kept_leaves_committing_it_to_the_caller() -> None:
    with connect_from_env() as conn:
        incident_id = incidents.create(conn, THE_FIRST_RULE_S, at=utc_now())
        conn.commit()

        Scenario() \
            .given(
                calling(lambda: joined_alerts.keep(conn, incident_id, SOME_ALERT,
                                                   at=WHEN_IT_JOINED)),
                calling(conn.rollback)
            ) \
            .when(lambda: joined_alerts.get_unsettled_by_incident(conn, incident_id)) \
            .then(all_of(the_answer_was([])))


def _with_no_step(raw: Stored) -> Stored:
    return raw


def _with_a_summary(raw: Stored) -> Stored:
    assert isinstance(raw, dict)

    return {**raw, "summary": "brought up"}


def _the_one_kept(conn: psycopg.Connection) -> KeptAlert:
    kept = joined_alerts.get_unsettled_by_rule_and_service(conn, SOME_RULE, SOME_SERVICE)
    assert kept is not None

    return kept


def _they_are(*expected: tuple[str, datetime, Alert]) -> Assertion[list[JoinedAlert]]:
    def assertion(kept: list[JoinedAlert]) -> bool:
        found = [(each.rule, each.received_at, each.alert) for each in kept]

        if found != list(expected):
            raise AssertionError(f"Expected the alerts kept to be [{list(expected)}], "
                                 f"got [{found}].")

        return True

    return assertion


def _it_is_kept_with(incident_id: str) -> Assertion[Any]:
    def assertion(kept: Any) -> bool:
        if kept is None or kept.incident_id != incident_id:
            raise AssertionError(f"Expected the rule's alert to be found with the incident "
                                 f"[{incident_id}], got [{kept}].")

        return True

    return assertion


def _the_only_one_is_unreadable(rule: str, *, newer: bool) -> Assertion[list[JoinedAlert]]:
    def assertion(kept: list[JoinedAlert]) -> bool:
        found = [(each.rule, each.alert.newer if isinstance(each.alert, Unreadable) else None)
                 for each in kept]

        if found != [(rule, newer)]:
            raise AssertionError(
                f"Expected one alert, of rule [{rule}], unreadable as one a newer Argus "
                f"{'wrote' if newer else 'did not write'}, got (rule, newer) [{found}]."
            )

        return True

    return assertion
