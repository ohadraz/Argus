"""The doors the chat platform knocks on, from the outside.

Two of them, because a platform may be configured with one address for what is
posted in a channel and another for what is pressed on a message - and both lead
to the same handling. What a person's words and a person's press do to the
incident record, and what each other outcome is answered with: the platform waits
three seconds and retries what it is not answered for, so everything Argus
receives intact is answered as received, and only a forgery, or a delivery the
platform signed in none of its shapes, is refused.

The platform is stood in through the application's own dependency seam: it is somebody
else's API, and what it says is decided in the adapter's suite. The incident
record is real, because whether the person's word reaches the incident is the
question.
"""

from __future__ import annotations

import logging
from collections.abc import Generator, Mapping
from contextlib import contextmanager
from datetime import UTC, datetime
from http import HTTPStatus as HttpStatus
from typing import Any
from unittest.mock import create_autospec
from uuid import uuid4

import httpx2
import pytest
from argus_testkit import Assertion, Scenario, all_of, calling, one_record_was_logged
from chat_platform import (
    ChatDeliveryUnreadable,
    ChatDeliveryUnverified,
    ChatPlatformReads,
    ChatPlatformUnavailable,
    Delivery,
    Handshake,
    Pressed,
    Written,
)
from conversation_contract import Meaning, OfferedEnding, Report, ReportChannel, ThreadMessage
from core import utc_now
from core.models import Alert, IncidentStatus, Reference, a_chat_message, a_chat_thread
from core.telemetry import ARGUS_INCIDENT_ID
from fastapi.testclient import TestClient
from incident_events import PersonWrote, StatusChanged
from incident_record import NO_TRACE_CONTEXT
from incident_record.repository import conversation, events, incidents, references
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from postgres import connect_from_env
from web_deliveries.webhooks import chat_platforms_of

from web_deliveries_test.framework.application import webhook_app
from web_deliveries_test.framework.assertions import (
    it_was_handed_nothing,
    the_incident_is,
    the_response_was,
)
from web_deliveries_test.framework.event_loop import handed_off_the_event_loop, on_an_event_loop
from web_deliveries_test.framework.observing import observing_the_app, the_span_named

# The chat platform's name, as its adapter gives it - what a reader is
# told a report came from, and what its references are filed under.
THE_CHAT_PLATFORM = "Slack"

# The name the platform is registered under, which its two addresses carry and
# nothing else reads, and one nobody is registered under.
SOME_PLATFORM = "some-platform"
SOME_OTHER_PLATFORM = "some-other-platform"

EVENTS_WEBHOOK = f"/webhooks/{SOME_PLATFORM}/events"
INTERACTIONS_WEBHOOK = f"/webhooks/{SOME_PLATFORM}/interactions"

DONT_CARE_BODY = b"{}"
SOME_PERSON = "U-some-person"
SOME_WORDS = "rolled the flag back by hand, we're fine"
DONT_CARE_TIME = datetime(2026, 10, 11, 1, 0, tzinfo=UTC)

# The context an incident kept from the span its alert was received in.
SOME_TRACE = "4bf92f3577b34da6a3ce929d0e0e4736"
SOME_SPAN = "00f067aa0ba902b7"
SOME_TRACE_CONTEXT = {"traceparent": f"00-{SOME_TRACE}-{SOME_SPAN}-01"}


@pytest.mark.component
def test_a_person_writing_in_an_incidents_thread_is_heard_on_that_incident() -> None:
    a_thread, a_message = _a_thread(), _a_message()
    incident_id = _an_incident_told_in(a_thread)

    with _the_platform_saying(Written(thread=a_thread, message=a_message,
                                      person_id=SOME_PERSON, text=SOME_WORDS)), \
            TestClient(webhook_app) as client:
        Scenario() \
            .when(lambda: client.post(EVENTS_WEBHOOK, content=DONT_CARE_BODY)) \
            .then(all_of(
                the_response_was(HttpStatus.OK),
                _the_incident_heard(incident_id, a_message, SOME_PERSON, SOME_WORDS)
            ))


@pytest.mark.component
@pytest.mark.parametrize("door", [EVENTS_WEBHOOK, INTERACTIONS_WEBHOOK],
                         ids=["events", "interactions"])
def test_the_platform_is_handed_the_bytes_that_arrived_off_the_event_loop(door: str) -> None:
    # The signature is over those bytes. And what follows them - the incident
    # record's writes, the platform's reads - blocks, so it runs in the
    # threadpool: on the loop it would hold every other request being served,
    # and the platform's three seconds with them.
    some_body = b'{"type": "url_verification", "challenge": "some-challenge"}'
    asked: list[tuple[bytes, bool]] = []

    def parse_delivery(body: bytes, headers: Mapping[str, str]) -> Delivery:
        asked.append((body, on_an_event_loop()))

        return Handshake(answer={"challenge": "some-challenge"})

    platform = create_autospec(ChatPlatformReads, instance=True)
    platform.parse_delivery.side_effect = parse_delivery

    with _the_platform_being(platform), TestClient(webhook_app) as client:
        Scenario() \
            .when(lambda: client.post(door, content=some_body)) \
            .then(all_of(
                the_response_was(HttpStatus.OK),
                handed_off_the_event_loop(asked, some_body)
            ))


@pytest.mark.component
def test_the_person_an_offer_was_made_to_pressing_it_resolves_the_incident() -> None:
    some_name = "Some Person"
    a_thread, a_message = _a_thread(), _a_message()
    incident_id = _an_incident_told_in(a_thread, offering=(a_message, SOME_PERSON, some_name))

    with _the_platform_saying(Pressed(thread=a_thread, person_id=SOME_PERSON,
                                      message=a_message)), \
            TestClient(webhook_app) as client:
        Scenario() \
            .when(lambda: client.post(INTERACTIONS_WEBHOOK, content=DONT_CARE_BODY)) \
            .then(all_of(
                the_response_was(HttpStatus.OK),
                the_incident_is(incident_id, IncidentStatus.RESOLVED),
                _the_account_says_it_was_reported_as(
                    incident_id,
                    Report(by=some_name, channel=ReportChannel.CHAT_PLATFORM,
                           platform=THE_CHAT_PLATFORM, note=SOME_WORDS)
                )
            ))


@pytest.mark.component
def test_the_person_a_withdrawal_offer_was_made_to_pressing_it_withdraws_the_incident() -> None:
    some_name = "Some Person"
    a_thread, a_message = _a_thread(), _a_message()
    incident_id = _an_incident_told_in(a_thread, offering=(a_message, SOME_PERSON, some_name),
                                       offered=IncidentStatus.WITHDRAWN)

    with _the_platform_saying(Pressed(thread=a_thread, person_id=SOME_PERSON,
                                      message=a_message)), \
            TestClient(webhook_app) as client:
        Scenario() \
            .when(lambda: client.post(INTERACTIONS_WEBHOOK, content=DONT_CARE_BODY)) \
            .then(all_of(
                the_response_was(HttpStatus.OK),
                the_incident_is(incident_id, IncidentStatus.WITHDRAWN),
                _the_account_says_it_was_reported_as(
                    incident_id,
                    Report(by=some_name, channel=ReportChannel.CHAT_PLATFORM,
                           platform=THE_CHAT_PLATFORM, note=SOME_WORDS),
                    ending=IncidentStatus.WITHDRAWN
                )
            ))


@pytest.mark.component
@pytest.mark.parametrize(("offered", "span_name"),
                         [(IncidentStatus.RESOLVED, "resolve incident"),
                          (IncidentStatus.WITHDRAWN, "withdraw incident")],
                         ids=["resolution", "withdrawal"])
def test_an_ending_from_the_thread_continues_the_incidents_trace(offered: OfferedEnding,
                                                                 span_name: str) -> None:
    # As one from the page does: a person ending it is part of the incident's
    # story, wherever they said it.
    a_thread, a_message = _a_thread(), _a_message()
    incident_id = _an_incident_told_in(a_thread, offering=(a_message, SOME_PERSON, "dont care"),
                                       trace_context=SOME_TRACE_CONTEXT, offered=offered)

    with _the_platform_saying(Pressed(thread=a_thread, person_id=SOME_PERSON,
                                      message=a_message)), \
            observing_the_app() as spans, TestClient(webhook_app) as client:
        Scenario() \
            .when(lambda: client.post(INTERACTIONS_WEBHOOK, content=DONT_CARE_BODY)) \
            .then(_it_ended_inside_the_trace_it_kept(spans, incident_id, span_name))


@pytest.mark.component
def test_a_press_on_an_offer_that_expired_leaves_the_incident_as_it_was() -> None:
    # The expiry is read from the incident's record of what people wrote,
    # where the walk that stopped waiting kept it.
    a_thread, a_message = _a_thread(), _a_message()
    incident_id = _an_incident_told_in(a_thread, offering=(a_message, SOME_PERSON, "dont care"),
                                       expired=True)

    with _the_platform_saying(Pressed(thread=a_thread, person_id=SOME_PERSON,
                                      message=a_message)), \
            TestClient(webhook_app) as client:
        Scenario() \
            .when(lambda: client.post(INTERACTIONS_WEBHOOK, content=DONT_CARE_BODY)) \
            .then(all_of(
                the_response_was(HttpStatus.OK),
                the_incident_is(incident_id, IncidentStatus.ACKNOWLEDGED)
            ))


@pytest.mark.component
def test_a_press_in_one_incidents_thread_on_anothers_message_ends_neither() -> None:
    # A message is found by its own name, and belongs to one incident. A press
    # that named another incident's message from this thread would otherwise
    # end this incident on an offer made in someone else's.
    a_thread, another_thread, a_message = _a_thread(), _a_thread(), _a_message()
    the_incident_pressed_in = _an_incident_told_in(a_thread)
    the_incident_offered_on = _an_incident_told_in(
        another_thread, offering=(a_message, SOME_PERSON, "dont care")
    )

    with _the_platform_saying(Pressed(thread=a_thread, person_id=SOME_PERSON,
                                      message=a_message)), \
            TestClient(webhook_app) as client:
        Scenario() \
            .when(lambda: client.post(INTERACTIONS_WEBHOOK, content=DONT_CARE_BODY)) \
            .then(all_of(
                the_response_was(HttpStatus.OK),
                the_incident_is(the_incident_pressed_in, IncidentStatus.ACKNOWLEDGED),
                the_incident_is(the_incident_offered_on, IncidentStatus.ACKNOWLEDGED)
            ))


@pytest.mark.component
def test_the_platform_checking_the_address_is_answered_as_it_asks_to_be() -> None:
    # In the platform's own words, whatever they are: its adapter says the whole answer.
    some_answer = {"some-word-of-the-platform": "some-challenge"}

    with _the_platform_saying(Handshake(answer=some_answer)), TestClient(webhook_app) as client:
        Scenario() \
            .when(lambda: client.post(EVENTS_WEBHOOK, content=DONT_CARE_BODY)) \
            .then(all_of(the_response_was(HttpStatus.OK),
                         _it_was_answered_with(some_answer)))


@pytest.mark.component
@pytest.mark.parametrize("webhook", [EVENTS_WEBHOOK, INTERACTIONS_WEBHOOK])
def test_a_forged_delivery_is_refused_and_logged(webhook: str,
                                                 caplog: pytest.LogCaptureFixture) -> None:
    # The likeliest way to meet a refusal is a deployment holding the wrong
    # secret, and a refusal nobody can see is one nobody can fix.
    with _the_platform_refusing(ChatDeliveryUnverified("forged")), \
            TestClient(webhook_app) as client:
        Scenario() \
            .given(calling(lambda: caplog.set_level(logging.WARNING))) \
            .when(lambda: client.post(webhook, content=DONT_CARE_BODY)) \
            .then(all_of(
                the_response_was(HttpStatus.UNAUTHORIZED),
                one_record_was_logged(caplog, "web_deliveries.webhooks", logging.WARNING,
                                      "chat delivery refused")
            ))


@pytest.mark.component
@pytest.mark.parametrize("webhook", [EVENTS_WEBHOOK, INTERACTIONS_WEBHOOK])
def test_an_unreadable_delivery_is_refused_as_unprocessable_and_logged(
    webhook: str, caplog: pytest.LogCaptureFixture
) -> None:
    # Signed by the platform, so its input rather than a fault here: refused
    # as the alert and push doors refuse theirs, not failed - and logged, since
    # whoever configured the app learns of it nowhere else.
    with _the_platform_refusing(ChatDeliveryUnreadable("unreadable")), \
            TestClient(webhook_app) as client:
        Scenario() \
            .given(calling(lambda: caplog.set_level(logging.WARNING))) \
            .when(lambda: client.post(webhook, content=DONT_CARE_BODY)) \
            .then(all_of(
                the_response_was(HttpStatus.UNPROCESSABLE_ENTITY),
                one_record_was_logged(caplog, "web_deliveries.webhooks", logging.WARNING,
                                      "chat delivery rejected")
            ))


@pytest.mark.component
@pytest.mark.parametrize("webhook", [EVENTS_WEBHOOK, INTERACTIONS_WEBHOOK])
def test_a_platform_that_cannot_be_asked_who_sent_a_delivery_is_answered_as_unavailable(
    webhook: str, caplog: pytest.LogCaptureFixture
) -> None:
    # A platform whose signing keys are read over the network. Refused as a forgery
    # while they are out of reach, a person's word would be turned away for good; as
    # a failure, the platform sends it again.
    with _the_platform_refusing(ChatPlatformUnavailable("its keys are out of reach")), \
            TestClient(webhook_app) as client:
        Scenario() \
            .given(calling(lambda: caplog.set_level(logging.WARNING))) \
            .when(lambda: client.post(webhook, content=DONT_CARE_BODY)) \
            .then(all_of(
                the_response_was(HttpStatus.SERVICE_UNAVAILABLE),
                one_record_was_logged(caplog, "web_deliveries.webhooks", logging.WARNING,
                                      "chat platform unreadable")
            ))


@pytest.mark.component
@pytest.mark.parametrize("webhook", [EVENTS_WEBHOOK, INTERACTIONS_WEBHOOK])
def test_without_a_chat_platform_there_is_no_door(webhook: str) -> None:
    # The platform is optional, and a deployment without one behaves as though
    # the feature did not exist.
    with _the_platforms_being({}), TestClient(webhook_app) as client:
        Scenario() \
            .when(lambda: client.post(webhook, content=DONT_CARE_BODY)) \
            .then(the_response_was(HttpStatus.NOT_FOUND))


@pytest.mark.component
@pytest.mark.parametrize("webhook", [
    f"/webhooks/{SOME_OTHER_PLATFORM}/events",
    f"/webhooks/{SOME_OTHER_PLATFORM}/interactions"
], ids=["events", "interactions"])
def test_a_chat_platform_is_heard_at_no_other_name_s_addresses(webhook: str) -> None:
    # Handed to the one platform there is whatever the name, another platform's
    # deliveries would be refused as forged - and whoever configured it would
    # chase the secret rather than the address.
    a_platform = create_autospec(ChatPlatformReads, instance=True)

    with _the_platform_being(a_platform), TestClient(webhook_app) as client:
        Scenario() \
            .when(lambda: client.post(webhook, content=DONT_CARE_BODY)) \
            .then(all_of(
                the_response_was(HttpStatus.NOT_FOUND),
                it_was_handed_nothing(a_platform)
            ))


def _a_thread() -> Reference:
    """A thread no other case has used. This suite keeps its rows between
    cases, and a thread shared with an earlier one would find that case's
    incident."""
    return a_chat_thread(THE_CHAT_PLATFORM, "C-some-channel", f"{uuid4().int % 10**10}.000100")


def _a_message() -> Reference:
    """A message no other case has used, for the same reason."""
    return a_chat_message(THE_CHAT_PLATFORM, "C-some-channel", f"{uuid4().int % 10**10}.000200")


def _an_incident_told_in(thread: Reference,
                         offering: tuple[Reference, str, str] | None = None,
                         trace_context: Mapping[str, str] = NO_TRACE_CONTEXT,
                         *, expired: bool = False,
                         offered: OfferedEnding = IncidentStatus.RESOLVED) -> str:
    """An incident whose war room is `thread`, and - where `offering` names a
    message, a person and their name - that message kept with an offer of the
    `offered` ending made back to them, through the record's own writes."""
    some_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, some_alert, trace_context, at=utc_now())
        references.add(conn, incident_id, [thread])
        conn.commit()

        if offering is not None:
            message, person_id, person_name = offering
            conversation.write(conn, ThreadMessage(incident_id=incident_id, message=message,
                                                   person_id=person_id, text=SOME_WORDS,
                                                   written_at=DONT_CARE_TIME))
            conn.commit()
            conversation.understood(conn, message, _THE_MEANING_OF[offered])
            conversation.named(conn, message, person_name)
            conversation.offered(conn, message, offered)

            if expired:
                conversation.expired(conn, message)

    return incident_id


# What a person meant, for each ending an offer can make back to them.
_THE_MEANING_OF: dict[OfferedEnding, Meaning] = {
    IncidentStatus.RESOLVED: Meaning.RESOLVE,
    IncidentStatus.WITHDRAWN: Meaning.WITHDRAW
}


@contextmanager
def _the_platform_saying(delivery: Delivery) -> Generator[None]:
    platform = create_autospec(ChatPlatformReads, instance=True)
    platform.name = THE_CHAT_PLATFORM
    platform.parse_delivery.return_value = delivery

    with _the_platform_being(platform):
        yield


@contextmanager
def _the_platform_refusing(refusal: Exception) -> Generator[None]:
    platform = create_autospec(ChatPlatformReads, instance=True)
    platform.parse_delivery.side_effect = refusal

    with _the_platform_being(platform):
        yield


@contextmanager
def _the_platform_being(platform: Any) -> Generator[None]:
    """`platform`, registered as `SOME_PLATFORM`."""
    with _the_platforms_being({SOME_PLATFORM: platform}):
        yield


@contextmanager
def _the_platforms_being(platforms: Mapping[str, Any]) -> Generator[None]:
    """FastAPI's own seam for standing something in, put back as the block ends."""
    webhook_app.dependency_overrides[chat_platforms_of] = lambda: platforms

    try:
        yield
    finally:
        webhook_app.dependency_overrides.pop(chat_platforms_of, None)


def _the_incident_heard(incident_id: str,
                        message: Reference,
                        person_id: str,
                        text: str) -> Assertion[httpx2.Response]:
    def assertion(_response: httpx2.Response) -> bool:
        with connect_from_env() as conn:
            recorded = events.get_by_incident(conn, incident_id)

        ingested = [(event.message, event.person_id, event.text) for event in recorded
                    if isinstance(event, PersonWrote)]

        if ingested != [(message, person_id, text)]:
            raise AssertionError(
                f"Expected the incident to have ingested {person_id} say [{text}] once, "
                f"got {ingested}."
            )

        return True

    return assertion


def _the_account_says_it_was_reported_as(
    incident_id: str,
    expected: Report,
    ending: IncidentStatus = IncidentStatus.RESOLVED
) -> Assertion[httpx2.Response]:
    def assertion(_response: httpx2.Response) -> bool:
        with connect_from_env() as conn:
            recorded = events.get_by_incident(conn, incident_id)

        reported = [event.reported for event in recorded
                    if isinstance(event, StatusChanged) and event.to_status == ending]

        if reported != [expected]:
            raise AssertionError(
                f"Expected one [{ending}] reported as [{expected}], got {reported}."
            )

        return True

    return assertion


def _it_was_answered_with(expected: dict[str, str]) -> Assertion[httpx2.Response]:
    def assertion(response: httpx2.Response) -> bool:
        answered = response.json()

        if answered != expected:
            raise AssertionError(
                f"Expected the platform to be answered with [{expected}], got [{answered}]."
            )

        return True

    return assertion


def _it_ended_inside_the_trace_it_kept(
    spans: InMemorySpanExporter, incident_id: str, span_name: str
) -> Assertion[httpx2.Response]:
    def assertion(_response: httpx2.Response) -> bool:
        ended = the_span_named(spans, span_name)
        parent = ended.parent
        continued = (f"{parent.trace_id:032x}", f"{parent.span_id:016x}") if parent else None
        named = (ended.attributes or {}).get(ARGUS_INCIDENT_ID)

        if continued != (SOME_TRACE, SOME_SPAN) or named != incident_id:
            raise AssertionError(
                f"Expected the [{span_name}] span to continue the trace the incident "
                f"kept, [{SOME_TRACE}/{SOME_SPAN}], and to name [{incident_id}]; it "
                f"continued [{continued}] and named [{named}]."
            )

        return True

    return assertion
