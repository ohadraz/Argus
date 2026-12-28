from __future__ import annotations

import logging
from collections.abc import Generator
from contextlib import contextmanager
from http import HTTPStatus as HttpStatus
from typing import Any
from unittest.mock import create_autospec

import pytest
from alert_source import AlertSource, AlertUnreadable, AlertUnverified
from argus_testkit import Assertion, Scenario, all_of, one_record_was_logged
from core.models import IncidentStatus
from core.telemetry import ARGUS_INCIDENT_ID
from fastapi.testclient import TestClient
from incident_record.repository import events, incidents, runs
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import SpanKind
from postgres import connect_from_env
from web_app.alerts import alert_sources_of

from web_app_test.framework.application import SOME_SENDER, app
from web_app_test.framework.assertions import the_response_was
from web_app_test.framework.builders import an_alert_delivery
from web_app_test.framework.observing import observing_the_app, the_span_named
from web_app_test.framework.senders import NOT_AN_ALERT, AlertsAsArgusWritesThem

# The state a run is in when nothing has picked it up yet. Named from the
# repository's own vocabulary rather than spelled out here, so a rename moves
# this with it.
QUEUED = runs.RunState.QUEUED

# What the span an alert is received in is called.
RECEIVE_ALERT = "receive alert"

# A name no text column holds, so taking its alert in fails.
A_SERVICE_POSTGRES_REFUSES = "kuki-\x00"


@pytest.mark.component
def test_an_accepted_alert_is_acknowledged_before_anyone_is_on_it() -> None:
    # The status is the incident's, not the graph's: Argus has the alert and
    # has committed to handling it, and nothing is investigating until a worker
    # takes the run. Saying `investigating` here would be claiming attention
    # that a queued incident does not have - and that a worker outage would
    # never correct.
    some_payload = an_alert_delivery(service="kuki-service")

    with TestClient(app) as client:
        Scenario() \
            .when(
                lambda: client.post("/webhooks/alerts", json=some_payload)
            ) \
            .then(all_of(
                _the_incident_is_acknowledged(),
                _the_account_says_only_that_the_alert_arrived()
            ))


@pytest.mark.component
def test_the_alert_is_answered_with_an_incident_that_has_not_been_walked() -> None:
    # The whole point of the handoff: the answer comes back while the
    # investigation has not started, so the connection that delivered the alert
    # is not what a run depends on. Proven by what the incident looks like at
    # the moment of the answer - one line of account, a queued run - because a
    # graph that had run would have left more of both.
    some_service = "kuki-service"
    some_payload = an_alert_delivery(service=some_service)

    with TestClient(app) as client:
        Scenario() \
            .when(
                lambda: client.post("/webhooks/alerts", json=some_payload)
            ) \
            .then(all_of(
                _the_alert_was_accepted(),
                _an_incident_was_created_for(some_service),
                _a_run_is_queued_for_it(),
                _the_graph_has_not_walked_it()
            ))


@pytest.mark.component
def test_a_resolved_alert_opens_no_incident() -> None:
    # A sender sends one when a rule stops firing. It is news about an incident
    # that may already be open, never the start of one - and whether a rule has
    # stopped firing is read from the rule, not from this.
    some_service = "kuki-resolved-only"
    a_resolution = an_alert_delivery(service=some_service, resolved=True)

    with TestClient(app) as client:
        Scenario() \
            .when(
                lambda: client.post("/webhooks/alerts", json=a_resolution)
            ) \
            .then(all_of(
                _it_was_answered_without_an_incident(),
                _no_incident_is_open_for(some_service)
            ))


@pytest.mark.component
def test_a_rule_firing_again_joins_the_incident_it_opened() -> None:
    # The rule resolved and fired again while Argus was still on it - which is
    # the incident going on, not a second one beside it.
    some_rule = "some-rule-firing-twice"
    some_service = "kuki-fires-twice"
    an_alert = an_alert_delivery(service=some_service, rule=some_rule)

    with TestClient(app) as client:
        Scenario() \
            .given(
                first := client.post("/webhooks/alerts", json=an_alert)
            ) \
            .when(
                lambda: client.post("/webhooks/alerts", json=an_alert)
            ) \
            .then(all_of(
                _it_was_answered_with(first.json()["incident_id"]),
                _incidents_were_opened_for(some_service, count=1)
            ))


@pytest.mark.component
def test_a_delivery_about_several_services_opens_an_incident_for_each() -> None:
    some_service, another_service = "kuki-one-of-two", "kuki-two-of-two"
    a_delivery = [an_alert_delivery(service=some_service),
                  an_alert_delivery(service=another_service)]

    with TestClient(app) as client:
        Scenario() \
            .when(
                lambda: client.post("/webhooks/alerts", json=a_delivery)
            ) \
            .then(all_of(
                _it_was_answered_with_an_incident_for_each_of(some_service, another_service),
                _incidents_were_opened_for(some_service, count=1),
                _incidents_were_opened_for(another_service, count=1)
            ))


@pytest.mark.component
def test_each_of_several_incidents_is_received_in_a_trace_of_its_own() -> None:
    # One incident is one trace. Two sharing the delivery's would be one trace of
    # two walks, and neither could be read on its own.
    a_delivery = [an_alert_delivery(service="kuki-traced-one"),
                  an_alert_delivery(service="kuki-traced-two")]

    with observing_the_app() as spans, TestClient(app) as client:
        Scenario() \
            .when(
                lambda: client.post("/webhooks/alerts", json=a_delivery)
            ) \
            .then(
                _each_incident_keeps_a_span_of_its_own_trace(spans)
            )


@pytest.mark.component
def test_an_alert_that_cannot_be_taken_in_keeps_no_other_from_being_and_is_a_failure() -> None:
    # A failure rather than an answer, so the sender sends the whole delivery
    # again - and what it opened the first time is joined, not opened twice.
    some_service = "kuki-beside-a-failure"
    a_delivery = [an_alert_delivery(service=A_SERVICE_POSTGRES_REFUSES),
                  an_alert_delivery(service=some_service, rule="some-rule")]

    with TestClient(app, raise_server_exceptions=False) as client:
        Scenario() \
            .given(
                first := client.post("/webhooks/alerts", json=a_delivery)
            ) \
            .when(
                lambda: client.post("/webhooks/alerts", json=a_delivery)
            ) \
            .then(all_of(
                the_response_was(HttpStatus.INTERNAL_SERVER_ERROR),
                lambda _: the_response_was(HttpStatus.INTERNAL_SERVER_ERROR)(first),
                _incidents_were_opened_for(some_service, count=1)
            ))


@pytest.mark.component
def test_every_failure_but_the_one_answered_with_is_logged(
    caplog: pytest.LogCaptureFixture
) -> None:
    # One failure can be raised, and whatever serves the application logs that
    # one. The second would be nowhere.
    another_postgres_refuses = f"another-{A_SERVICE_POSTGRES_REFUSES}"
    a_delivery = [an_alert_delivery(service=A_SERVICE_POSTGRES_REFUSES),
                  an_alert_delivery(service=another_postgres_refuses)]

    with TestClient(app, raise_server_exceptions=False) as client:
        Scenario() \
            .when(
                lambda: client.post("/webhooks/alerts", json=a_delivery)
            ) \
            .then(all_of(
                the_response_was(HttpStatus.INTERNAL_SERVER_ERROR),
                one_record_was_logged(caplog, "web_app.alerts", logging.ERROR,
                                      "alert could not be taken in",
                                      values={"service": another_postgres_refuses},
                                      failure=Exception)
            ))


@pytest.mark.component
def test_an_alert_is_received_in_a_span_its_incident_keeps() -> None:
    # Where the incident's trace begins. The incident keeps this span's
    # context, and every walk of it continues from there - so a trace read in
    # a backend starts at the alert, not at whichever worker took the run.
    some_payload = an_alert_delivery(service="kuki-traced")

    with observing_the_app() as spans, TestClient(app) as client:
        Scenario() \
            .when(
                lambda: client.post("/webhooks/alerts", json=some_payload)
            ) \
            .then(all_of(
                _it_was_received_in_a_span_naming_its_incident(spans),
                _the_incident_keeps_the_span_it_was_received_in(spans)
            ))


@pytest.mark.component
def test_a_resolved_alert_is_received_in_a_span_naming_no_incident() -> None:
    # Received all the same - a request came in, and a trace of it is a trace
    # of what this process did - but it opened nothing, and says so.
    a_resolution = an_alert_delivery(service="kuki-resolved-traced", resolved=True)

    with observing_the_app() as spans, TestClient(app) as client:
        Scenario() \
            .when(
                lambda: client.post("/webhooks/alerts", json=a_resolution)
            ) \
            .then(
                _it_was_received_in_a_span_naming_no_incident(spans)
            )


@pytest.mark.component
def test_an_alert_that_cannot_be_read_is_refused_and_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Bad input rather than a fault in Argus, so a refusal the sender is told
    # about and a warning rather than an error. Refused rather than failed, too:
    # a sender sends a failure again and a refusal once, and a payload that could
    # not be read the first time reads no better the tenth.
    some_payload_naming_no_service = {"alerts": [{"status": "firing"}]}

    with TestClient(app) as client:
        Scenario() \
            .when(
                lambda: client.post("/webhooks/alerts", json=some_payload_naming_no_service)
            ) \
            .then(all_of(
                the_response_was(HttpStatus.UNPROCESSABLE_ENTITY),
                _it_was_refused_saying(f"the alert could not be read: {NOT_AN_ALERT}"),
                one_record_was_logged(caplog, "web_app.alerts", logging.WARNING,
                                      "alert payload rejected", failure=AlertUnreadable)
            ))


@pytest.mark.component
@pytest.mark.parametrize("address", ["/webhooks/alerts", f"/webhooks/alerts/{SOME_SENDER}"],
                         ids=["with-no-name", "on-its-own-route"])
def test_an_alert_its_sender_did_not_sign_is_refused_as_unauthorized(address: str) -> None:
    # Told apart from one that cannot be read: this is about who sent it, and
    # whoever configured the sender has a secret to look at and not a payload.
    some_refusal = "some reason it is not believed"
    a_sender = create_autospec(AlertSource, instance=True)
    a_sender.parse_delivery.side_effect = AlertUnverified(some_refusal)

    with _the_sender_of_alerts_being(a_sender), TestClient(app) as client:
        Scenario() \
            .when(lambda: client.post(address, content=b"dont-care")) \
            .then(all_of(
                the_response_was(HttpStatus.UNAUTHORIZED),
                _it_was_refused_saying(some_refusal)
            ))


@pytest.mark.component
def test_an_alert_delivered_on_its_sender_s_own_route_opens_an_incident() -> None:
    # One route per sender, named for it, and read by the adapter that knows
    # its shape. The route that names nobody is the same sender's.
    some_service = "kuki-named-route"
    some_payload = an_alert_delivery(service=some_service)

    with TestClient(app) as client:
        Scenario() \
            .when(
                lambda: client.post(f"/webhooks/alerts/{SOME_SENDER}", json=some_payload)
            ) \
            .then(all_of(
                _the_alert_was_accepted(),
                _an_incident_was_created_for(some_service)
            ))


@pytest.mark.component
@pytest.mark.parametrize("as_another_address_ends", ["events", "interactions", "push"])
def test_a_sender_of_alerts_named_as_another_webhook_s_address_ends_is_still_heard(
    as_another_address_ends: str
) -> None:
    # `/webhooks/alerts/events` is this sender's address, and has the shape of a
    # chat platform's named `alerts` too, as `/webhooks/alerts/push` has of a
    # sender of pushes'. Which of the two answers is decided by nothing but
    # which route is declared first - and the wrong one would lose every alert
    # the sender sends, answered as a platform nobody has.
    some_service = f"kuki-named-{as_another_address_ends}"
    some_payload = an_alert_delivery(service=some_service)

    with _the_sender_of_alerts_being_named(as_another_address_ends), TestClient(app) as client:
        Scenario() \
            .when(
                lambda: client.post(f"/webhooks/alerts/{as_another_address_ends}",
                                    json=some_payload)
            ) \
            .then(all_of(
                _the_alert_was_accepted(),
                _an_incident_was_created_for(some_service)
            ))


@pytest.mark.component
def test_an_alert_delivered_on_a_route_no_sender_is_named_by_is_not_found() -> None:
    # Read by an adapter that does not know its shape, it would be refused as
    # unreadable - and whoever configured the sender would chase the payload
    # rather than the address.
    some_service = "kuki-unknown-sender"
    some_payload = an_alert_delivery(service=some_service)

    with TestClient(app) as client:
        Scenario() \
            .when(
                lambda: client.post("/webhooks/alerts/somebody-nobody-configured",
                                    json=some_payload)
            ) \
            .then(all_of(
                the_response_was(HttpStatus.NOT_FOUND),
                _no_incident_is_open_for(some_service)
            ))


@pytest.mark.component
@pytest.mark.parametrize("address", ["/webhooks/alerts", f"/webhooks/alerts/{SOME_SENDER}"],
                         ids=["with-no-name", "on-its-own-route"])
def test_where_no_sender_of_alerts_is_heard_neither_address_is_there(address: str) -> None:
    with _no_sender_of_alerts(), TestClient(app) as client:
        Scenario() \
            .when(lambda: client.post(address, content=b"dont-care")) \
            .then(the_response_was(HttpStatus.NOT_FOUND))


@contextmanager
def _no_sender_of_alerts() -> Generator[None]:
    """No sender at all, put back as the block ends."""
    app.dependency_overrides[alert_sources_of] = lambda: {}

    try:
        yield
    finally:
        app.dependency_overrides.pop(alert_sources_of, None)


@contextmanager
def _the_sender_of_alerts_being_named(name: str) -> Generator[None]:
    """FastAPI's own seam for standing something in, put back as the block ends:
    the suite's sender of alerts, registered as `name`."""
    app.dependency_overrides[alert_sources_of] = lambda: {name: AlertsAsArgusWritesThem()}

    try:
        yield
    finally:
        app.dependency_overrides.pop(alert_sources_of, None)


@contextmanager
def _the_sender_of_alerts_being(source: AlertSource) -> Generator[None]:
    """`source`, heard at the suite's sender's own route and with no name, put
    back as the block ends."""
    app.dependency_overrides[alert_sources_of] = lambda: {SOME_SENDER: source}

    try:
        yield
    finally:
        app.dependency_overrides.pop(alert_sources_of, None)


def _it_was_refused_saying(expected: str) -> Assertion[Any]:
    """The detail the sender is told, which names the field that was missing."""
    def assertion(response: Any) -> bool:
        said = response.json().get("detail")

        if said != expected:
            raise AssertionError(f"Expected the refusal to say [{expected}], got [{said}].")

        return True

    return assertion


def _the_incident_is_acknowledged() -> Assertion[Any]:
    def assertion(response: Any) -> bool:
        with connect_from_env() as conn:
            incident = incidents.get(conn, response.json()["incident_id"])

        if incident is None:
            raise AssertionError(
                "Expected the answered id to name an incident, found none."
            )

        if incident.status != IncidentStatus.ACKNOWLEDGED:
            raise AssertionError(
                f"Expected an accepted alert to leave the incident "
                f"[{IncidentStatus.ACKNOWLEDGED}], got [{incident.status}]."
            )

        return True

    return assertion


def _the_account_says_only_that_the_alert_arrived() -> Assertion[Any]:
    """One line, and it is the alert being received.

    Acknowledging is an event rather than a status - it adds nowhere for the
    incident to go - so a queued incident's whole account is that first line,
    and any transition at all would mean the graph had already run.
    """
    def assertion(response: Any) -> bool:
        with connect_from_env() as conn:
            recorded = events.get_by_incident(conn, response.json()["incident_id"])

        said = [event.kind for event in recorded]

        if said != ["alert-acknowledged"]:
            raise AssertionError(
                f"Expected the account of a queued incident to be the alert "
                f"arriving and nothing else, got {said}."
            )

        return True

    return assertion


def _the_alert_was_accepted() -> Assertion[Any]:
    def assertion(response: Any) -> bool:
        if response.status_code != 202:
            raise AssertionError(
                f"Expected the alert to be accepted with [202], got "
                f"[{response.status_code}]: {response.text}"
            )

        if not response.json().get("incident_id"):
            raise AssertionError(
                f"Expected the answer to carry the incident's id, got "
                f"{response.json()}."
            )

        return True

    return assertion


def _an_incident_was_created_for(service: str) -> Assertion[Any]:
    def assertion(response: Any) -> bool:
        with connect_from_env() as conn:
            incident = incidents.get(conn, response.json()["incident_id"])

        if incident is None:
            raise AssertionError(
                "Expected the answered id to name an incident, found none."
            )

        if incident.alert.service != service:
            raise AssertionError(
                f"Expected the incident to be for [{service}], got "
                f"[{incident.alert.service}]."
            )

        return True

    return assertion


def _a_run_is_queued_for_it() -> Assertion[Any]:
    def assertion(response: Any) -> bool:
        with connect_from_env() as conn:
            run = runs.get_run_for_incident(
                conn, response.json()["incident_id"])

        if run is None:
            raise AssertionError(
                "Expected the alert to leave a run for a worker to take, "
                "found none."
            )

        if run.state != QUEUED:
            raise AssertionError(
                f"Expected the run to be waiting to be taken [{QUEUED}], got "
                f"[{run.state}]."
            )

        return True

    return assertion


def _the_graph_has_not_walked_it() -> Assertion[Any]:
    def assertion(response: Any) -> bool:
        with connect_from_env() as conn:
            recorded = events.get_by_incident(conn, response.json()["incident_id"])

        if len(recorded) != 1:
            raise AssertionError(
                f"Expected the answer to come back before the graph walked "
                f"anything - one line, the alert arriving - got "
                f"{[event.kind for event in recorded]}."
            )

        return True

    return assertion


def _it_was_answered_without_an_incident() -> Assertion[Any]:
    def assertion(response: Any) -> bool:
        if response.status_code != 202 or response.json() != {"incident_id": None,
                                                              "incident_ids": []}:
            raise AssertionError(
                f"Expected a resolved alert to be accepted with no incident, got "
                f"[{response.status_code}] {response.json()}."
            )

        return True

    return assertion


def _it_was_answered_with_an_incident_for_each_of(*services: str) -> Assertion[Any]:
    """In the order the delivery names them, the first also under the name a
    sender of one alert reads."""
    def assertion(response: Any) -> bool:
        answered = response.json()
        incident_ids = answered.get("incident_ids") or []

        with connect_from_env() as conn:
            opened = [incidents.get(conn, incident_id) for incident_id in incident_ids]

        opened_for = [incident.alert.service for incident in opened if incident is not None]

        if opened_for != list(services) or answered.get("incident_id") != incident_ids[0]:
            raise AssertionError(
                f"Expected an incident for each of {list(services)}, the first of them "
                f"answered as the incident too, got {answered} for {opened_for}."
            )

        return True

    return assertion


def _each_incident_keeps_a_span_of_its_own_trace(spans: InMemorySpanExporter) -> Assertion[Any]:
    def assertion(response: Any) -> bool:
        received = {
            str((span.attributes or {}).get(ARGUS_INCIDENT_ID)):
                f"{span.context.trace_id:032x}"
            for span in spans.get_finished_spans()
            if span.name == RECEIVE_ALERT and span.context is not None
        }
        answered = response.json().get("incident_ids") or []

        with connect_from_env() as conn:
            read = {incident_id: incidents.get(conn, incident_id) for incident_id in answered}

        kept = {
            incident_id: incident.trace_context.get("traceparent", "--").split("-")[1]
            for incident_id, incident in read.items() if incident is not None
        }

        if len(answered) < 2 or kept != received or len(set(kept.values())) != len(answered):
            raise AssertionError(
                f"Expected each of {answered} to keep the trace of a span naming it, each "
                f"another's, got {kept} kept and {received} received."
            )

        return True

    return assertion


def _it_was_answered_with(incident_id: str) -> Assertion[Any]:
    def assertion(response: Any) -> bool:
        answered = response.json().get("incident_id")

        if answered != incident_id:
            raise AssertionError(
                f"Expected the alert to be answered with the open incident "
                f"[{incident_id}], got [{answered}]."
            )

        return True

    return assertion


def _incidents_were_opened_for(service: str, count: int) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        with connect_from_env() as conn:
            opened = [
                incident
                for incident in incidents.get_recent(conn)
                if incident.alert.service == service
            ]

        if len(opened) != count:
            raise AssertionError(
                f"Expected [{count}] incidents for [{service}], got [{len(opened)}]."
            )

        return True

    return assertion


def _no_incident_is_open_for(service: str) -> Assertion[Any]:
    return _incidents_were_opened_for(service, count=0)


def _it_was_received_in_a_span_naming_its_incident(spans: InMemorySpanExporter) -> Assertion[Any]:
    def assertion(response: Any) -> bool:
        received = the_span_named(spans, RECEIVE_ALERT)
        named = (received.attributes or {}).get(ARGUS_INCIDENT_ID)
        answered = response.json()["incident_id"]

        if received.kind != SpanKind.SERVER or named != answered:
            raise AssertionError(
                f"Expected the alert to be received in a server span naming the "
                f"incident [{answered}], and it was a [{received.kind}] span naming "
                f"[{named}]."
            )

        return True

    return assertion


def _the_incident_keeps_the_span_it_was_received_in(
    spans: InMemorySpanExporter
) -> Assertion[Any]:
    def assertion(response: Any) -> bool:
        received = the_span_named(spans, RECEIVE_ALERT).get_span_context()

        with connect_from_env() as conn:
            incident = incidents.get(conn, response.json()["incident_id"])

        traceparent = incident.trace_context.get("traceparent", "") if incident else ""
        # Version, trace, span, flags: the trace and the span are what make it
        # this span's context, and the flags are the propagator's business.
        kept = traceparent.split("-")[1:3]
        expected = [f"{received.trace_id:032x}", f"{received.span_id:016x}"] \
            if received is not None else ["a span with a context"]

        if kept != expected:
            raise AssertionError(
                f"Expected the incident to keep the context of the span its alert "
                f"was received in, [{expected}], and it kept [{kept}]."
            )

        return True

    return assertion


def _it_was_received_in_a_span_naming_no_incident(
    spans: InMemorySpanExporter
) -> Assertion[Any]:
    def assertion(_response: Any) -> bool:
        named = (the_span_named(spans, RECEIVE_ALERT).attributes or {}).get(ARGUS_INCIDENT_ID)

        if named is not None:
            raise AssertionError(
                f"Expected an alert that opened nothing to name no incident, "
                f"and its span named [{named}]."
            )

        return True

    return assertion
