"""The door the on-call platform knocks on, from the outside.

What a person's resolution in the platform does to the incident record, and what
each other outcome is answered with. The answers are for the platform, which
acts on them: a success is never sent again, a failure is sent again for two
days, and a refusal is dropped - so an outage of the platform's own API is a
failure here, and a forgery, or a delivery the platform signed in none of its
shapes, is a refusal.

The platform is stood in through the application's own dependency seam: it is somebody
else's API, and what it says is decided in the adapter's suite. The incident
record is real, because whether the person's word reaches the incident is the
question.
"""

from __future__ import annotations

import logging
from collections.abc import Generator, Mapping
from contextlib import contextmanager
from datetime import datetime, timedelta
from http import HTTPStatus as HttpStatus
from typing import Any
from unittest.mock import create_autospec
from uuid import uuid4

import httpx2
import pytest
from argus_testkit import Assertion, Scenario, all_of, calling, one_record_was_logged
from conversation_contract import Report, ReportChannel
from core import utc_now
from core.models import NOTIFICATION_KEY, Alert, IncidentStatus, Reference
from core.telemetry import ARGUS_INCIDENT_ID
from fastapi.testclient import TestClient
from incident_events import StatusChanged
from incident_record import NO_TRACE_CONTEXT
from incident_record.repository import events, incidents, references
from oncall_source import (
    Delivery,
    Irrelevant,
    OnCallDeliveryUnreadable,
    OnCallDeliveryUnverified,
    OnCallPlatform,
    OnCallPlatformUnavailable,
    ReportedIncident,
    ResolvedByAPerson,
)
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from postgres import connect_from_env
from web_deliveries.webhooks import oncall_platform_of

from web_deliveries_test.framework.application import webhook_app
from web_deliveries_test.framework.assertions import the_incident_is, the_response_was
from web_deliveries_test.framework.event_loop import handed_off_the_event_loop, on_an_event_loop
from web_deliveries_test.framework.observing import observing_the_app, the_span_named

# The on-call platform's name, as its adapter gives it.
THE_ON_CALL_PLATFORM = "PagerDuty"

ONCALL_WEBHOOK = "/webhooks/oncall"

DONT_CARE_BODY = b"{}"

# The context an incident kept from the span its alert was received in.
SOME_TRACE = "4bf92f3577b34da6a3ce929d0e0e4736"
SOME_SPAN = "00f067aa0ba902b7"
SOME_TRACE_CONTEXT = {"traceparent": f"00-{SOME_TRACE}-{SOME_SPAN}-01"}


@pytest.mark.component
def test_a_persons_resolution_in_the_platform_resolves_the_incident() -> None:
    some_person = "some person"
    some_note = "rolled the flag back by hand"
    some_key = _a_key()
    incident_id = _an_incident_known_by(some_key)

    with _the_platform_saying(ResolvedByAPerson(platform_incident=_a_platform_incident(),
                                                by=some_person),
                              keys=[some_key], note=some_note,
                              paged_at=_the_start_of(incident_id)), \
            TestClient(webhook_app) as client:
        Scenario() \
            .when(lambda: client.post(ONCALL_WEBHOOK, content=DONT_CARE_BODY)) \
            .then(all_of(
                the_response_was(HttpStatus.ACCEPTED),
                the_incident_is(incident_id, IncidentStatus.RESOLVED),
                _the_account_says_it_was_reported_as(
                    incident_id,
                    Report(by=some_person, channel=ReportChannel.ON_CALL_PLATFORM,
                           platform=THE_ON_CALL_PLATFORM, note=some_note)
                )
            ))


@pytest.mark.component
def test_a_resolution_from_the_platform_continues_the_incidents_trace() -> None:
    # As one from the page does: a person reporting it over is part of the
    # incident's story, wherever they said it.
    some_key = _a_key()
    incident_id = _an_incident_known_by(some_key, trace_context=SOME_TRACE_CONTEXT)

    with _the_platform_saying(ResolvedByAPerson(platform_incident=_a_platform_incident(),
                                                by="dont care"),
                              keys=[some_key], paged_at=_the_start_of(incident_id)), \
            observing_the_app() as spans, TestClient(webhook_app) as client:
        Scenario() \
            .when(lambda: client.post(ONCALL_WEBHOOK, content=DONT_CARE_BODY)) \
            .then(_it_was_resolved_inside_the_trace_it_kept(spans, incident_id))


@pytest.mark.component
def test_a_delivery_about_anything_else_is_accepted() -> None:
    # Received intact, and nothing to do. Answered as received, because a
    # platform told "error" about news Argus does not need disables the hook.
    with _the_platform_saying(Irrelevant(event="incident.annotated"), keys=[]), \
            TestClient(webhook_app) as client:
        Scenario() \
            .when(lambda: client.post(ONCALL_WEBHOOK, content=DONT_CARE_BODY)) \
            .then(all_of(
                the_response_was(HttpStatus.ACCEPTED),
                _it_said({"received": True})
            ))


@pytest.mark.component
def test_the_platform_is_handed_the_bytes_that_arrived_off_the_event_loop() -> None:
    # The signature is over those bytes. And what follows them - the platform's
    # API read, the incident record's writes - blocks, so it runs in the
    # threadpool: on the loop it would hold every other request being served.
    some_body = b'{"event": {"event_type": "incident.annotated"}}'
    asked: list[tuple[bytes, bool]] = []

    def parse_delivery(body: bytes, headers: Mapping[str, str]) -> Delivery:
        asked.append((body, on_an_event_loop()))

        return Irrelevant(event="incident.annotated")

    platform = create_autospec(OnCallPlatform, instance=True)
    platform.parse_delivery.side_effect = parse_delivery

    with _the_platform_being(platform), TestClient(webhook_app) as client:
        Scenario() \
            .when(lambda: client.post(ONCALL_WEBHOOK, content=some_body)) \
            .then(all_of(
                the_response_was(HttpStatus.ACCEPTED),
                handed_off_the_event_loop(asked, some_body)
            ))


@pytest.mark.component
def test_a_forged_delivery_is_refused() -> None:
    # A refusal, not a failure: the platform drops it rather than send a
    # forgery again for two days.
    with _the_platform_refusing(OnCallDeliveryUnverified("forged")), \
            TestClient(webhook_app) as client:
        Scenario() \
            .when(lambda: client.post(ONCALL_WEBHOOK, content=DONT_CARE_BODY)) \
            .then(the_response_was(HttpStatus.UNAUTHORIZED))


@pytest.mark.component
def test_a_forged_delivery_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    # The likeliest way to meet a refusal is a deployment holding the wrong
    # secret, and a refusal nobody can see is one nobody can fix.
    with _the_platform_refusing(OnCallDeliveryUnverified("forged")), \
            TestClient(webhook_app) as client:
        Scenario() \
            .given(calling(lambda: caplog.set_level(logging.WARNING))) \
            .when(lambda: client.post(ONCALL_WEBHOOK, content=DONT_CARE_BODY)) \
            .then(one_record_was_logged(caplog, "web_deliveries.webhooks", logging.WARNING,
                                        "on-call delivery refused"))


@pytest.mark.component
def test_an_unreadable_delivery_is_refused_as_unprocessable_and_logged(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Signed by the platform, so its input rather than a fault here: refused
    # as the alert, push and chat doors refuse theirs, not failed - and logged,
    # since whoever configured the subscription learns of it nowhere else.
    with _the_platform_refusing(OnCallDeliveryUnreadable("unreadable")), \
            TestClient(webhook_app) as client:
        Scenario() \
            .given(calling(lambda: caplog.set_level(logging.WARNING))) \
            .when(lambda: client.post(ONCALL_WEBHOOK, content=DONT_CARE_BODY)) \
            .then(all_of(
                the_response_was(HttpStatus.UNPROCESSABLE_ENTITY),
                one_record_was_logged(caplog, "web_deliveries.webhooks", logging.WARNING,
                                      "on-call delivery rejected")
            ))


@pytest.mark.component
def test_a_platform_that_cannot_be_read_is_answered_as_unavailable() -> None:
    # A failure, so the platform sends the person's word again once its API is
    # back, rather than Argus never hearing it.
    with _the_platform_saying(ResolvedByAPerson(platform_incident=_a_platform_incident(),
                                                by="dont care"),
                              keys=OnCallPlatformUnavailable("unreachable")), \
            TestClient(webhook_app) as client:
        Scenario() \
            .when(lambda: client.post(ONCALL_WEBHOOK, content=DONT_CARE_BODY)) \
            .then(the_response_was(HttpStatus.SERVICE_UNAVAILABLE))


@pytest.mark.component
def test_without_an_on_call_platform_there_is_no_door() -> None:
    # The platform is optional, and a deployment without one behaves as though
    # the feature did not exist.
    with _no_platform(), TestClient(webhook_app) as client:
        Scenario() \
            .when(lambda: client.post(ONCALL_WEBHOOK, content=DONT_CARE_BODY)) \
            .then(the_response_was(HttpStatus.NOT_FOUND))


def _a_key() -> str:
    """A key no other case has used. This suite keeps its rows between cases,
    and a key shared with an earlier one would find that case's incident."""
    return f"key-{uuid4()}"


def _a_platform_incident() -> str:
    """A platform incident id no other case has used, for the same reason."""
    return f"P{uuid4().hex[:13].upper()}"


def _an_incident_known_by(key: str,
                          trace_context: Mapping[str, str] = NO_TRACE_CONTEXT) -> str:
    """An incident the monitor paged the platform for under `key`."""
    some_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, some_alert, trace_context, at=utc_now())
        references.add(conn, incident_id, [
            Reference(source="grafana", kind=NOTIFICATION_KEY, value=key)
        ])
        conn.commit()

    return incident_id


def _the_start_of(incident_id: str) -> datetime:
    """When the incident began, by the database's clock - the moment the
    monitor paged the platform for it, near enough."""
    with connect_from_env() as conn:
        incident = incidents.get(conn, incident_id)

    assert incident is not None

    return incident.created_at


@contextmanager
def _the_platform_saying(delivery: Delivery,
                         keys: list[str] | Exception,
                         note: str | None = None,
                         paged_at: datetime | None = None) -> Generator[None]:
    """The platform saying `delivery` about a page under `keys`, opened at
    `paged_at` and resolved an hour later."""
    platform = create_autospec(OnCallPlatform, instance=True)
    platform.name = THE_ON_CALL_PLATFORM
    platform.parse_delivery.return_value = delivery
    platform.resolution_note.return_value = note

    if paged_at is not None:
        platform.reported_incident.return_value = ReportedIncident(
            began_at=paged_at, ended_at=paged_at + timedelta(hours=1), acknowledgements=[]
        )

    if isinstance(keys, Exception):
        platform.keys_of.side_effect = keys
    else:
        platform.keys_of.return_value = keys

    with _the_platform_being(platform):
        yield


@contextmanager
def _the_platform_refusing(refusal: Exception) -> Generator[None]:
    platform = create_autospec(OnCallPlatform, instance=True)
    platform.parse_delivery.side_effect = refusal

    with _the_platform_being(platform):
        yield


@contextmanager
def _no_platform() -> Generator[None]:
    with _the_platform_being(None):
        yield


@contextmanager
def _the_platform_being(platform: Any) -> Generator[None]:
    """FastAPI's own seam for standing something in, put back as the block ends."""
    webhook_app.dependency_overrides[oncall_platform_of] = lambda: platform

    try:
        yield
    finally:
        webhook_app.dependency_overrides.pop(oncall_platform_of, None)


def _it_said(expected: dict[str, object]) -> Assertion[httpx2.Response]:
    """The answer's body, whole: a boolean told from the word for it."""
    def assertion(response: httpx2.Response) -> bool:
        if response.json() != expected:
            raise AssertionError(f"Expected the answer {expected}, got {response.json()}.")

        return True

    return assertion


def _the_account_says_it_was_reported_as(incident_id: str,
                                         expected: Report) -> Assertion[httpx2.Response]:
    def assertion(_response: httpx2.Response) -> bool:
        with connect_from_env() as conn:
            recorded = events.get_by_incident(conn, incident_id)

        reported = [event.reported for event in recorded
                    if isinstance(event, StatusChanged)
                    and event.to_status == IncidentStatus.RESOLVED]

        if reported != [expected]:
            raise AssertionError(
                f"Expected one resolution reported as [{expected}], got {reported}."
            )

        return True

    return assertion


def _it_was_resolved_inside_the_trace_it_kept(
    spans: InMemorySpanExporter, incident_id: str
) -> Assertion[httpx2.Response]:
    def assertion(_response: httpx2.Response) -> bool:
        resolved = the_span_named(spans, "resolve incident")
        parent = resolved.parent
        continued = (f"{parent.trace_id:032x}", f"{parent.span_id:016x}") if parent else None
        named = (resolved.attributes or {}).get(ARGUS_INCIDENT_ID)

        if continued != (SOME_TRACE, SOME_SPAN) or named != incident_id:
            raise AssertionError(
                f"Expected the resolution's span to continue the trace the incident "
                f"kept, [{SOME_TRACE}/{SOME_SPAN}], and to name [{incident_id}]; it "
                f"continued [{continued}] and named [{named}]."
            )

        return True

    return assertion
