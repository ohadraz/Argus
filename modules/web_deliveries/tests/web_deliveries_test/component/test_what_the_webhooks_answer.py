"""What the webhook application answers, whichever of its webhooks is asked.

It says whether it is up, reads no more of a delivery than there can be, and tells
apart the addresses two of its routes fit. That nothing of the pages is there is asked
of both applications together, in the root `tests/integration`.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from http import HTTPStatus
from unittest.mock import create_autospec

import httpx2
import pytest
from alert_source import AlertSource
from argus_testkit import Assertion, Scenario, all_of
from chat_platform import ChatPlatformReads
from core.models import Alert
from fastapi import FastAPI
from fastapi.testclient import TestClient
from incident_record.repository import incidents
from oncall_source import OnCallPlatform
from postgres import DatabaseSettings, connect_from_env
from push_source import PushSource
from target_repository import CodeSearch
from web_deliveries.pushes import WatchedRepositories
from web_deliveries.webhooks import a_webhook_app
from web_serving import LONGEST_DELIVERY

SOME_SENDER = "some-sender"
THE_ALERTS_ADDRESSES = ["/webhooks/alerts", f"/webhooks/alerts/{SOME_SENDER}"]
# Every address a vendor delivers to.
EVERY_WEBHOOK = [
    *THE_ALERTS_ADDRESSES,
    f"/webhooks/{SOME_SENDER}/push",
    "/webhooks/oncall",
    f"/webhooks/{SOME_SENDER}/events",
    f"/webhooks/{SOME_SENDER}/interactions"
]

A_CHUNK = b"x" * 1024 * 1024


def _the_webhook_app(alert_sources: Mapping[str, AlertSource] | None = None) -> FastAPI:
    """The webhook application of a deployment that has one of everything, hearing its
    alerts from `alert_sources` where a case names them."""
    return a_webhook_app(
        database=DatabaseSettings(),
        watched=WatchedRepositories(repositories=(), code_search=CodeSearch.BOTH),
        alert_sources=alert_sources or {
            SOME_SENDER: create_autospec(AlertSource, instance=True, verifies=True)
        },
        push_sources={SOME_SENDER: create_autospec(PushSource, instance=True)},
        oncall_platform=create_autospec(OnCallPlatform, instance=True),
        chat_platforms={SOME_SENDER: create_autospec(ChatPlatformReads, instance=True)}
    )


@pytest.mark.component
def test_it_says_it_is_up_and_asks_its_database_nothing() -> None:
    # No lifespan is run here, so there is no pool: a probe that asked the database
    # anything would fail.
    client = TestClient(_the_webhook_app())

    Scenario() \
        .when(lambda: client.get("/health")) \
        .then(all_of(_it_was_answered(HTTPStatus.OK), _it_said({"status": "up"})))


@pytest.mark.component
@pytest.mark.parametrize("address", EVERY_WEBHOOK)
def test_a_delivery_that_never_says_how_long_it_is_is_refused_once_too_long(
    address: str
) -> None:
    client = TestClient(_the_webhook_app())

    Scenario() \
        .when(lambda: client.post(address, content=_a_body_longer_than_any_delivery())) \
        .then(_it_was_answered(HTTPStatus.CONTENT_TOO_LARGE))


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
    a_sender = create_autospec(AlertSource, instance=True, verifies=True)
    a_sender.parse_delivery.return_value = (
        Alert(service=some_service, alert_name="DontCareAlert"),
    )

    with TestClient(_the_webhook_app({as_another_address_ends: a_sender})) as client:
        Scenario() \
            .when(
                lambda: client.post(f"/webhooks/alerts/{as_another_address_ends}",
                                    content=b"dont-care")
            ) \
            .then(all_of(
                _it_was_answered(HTTPStatus.ACCEPTED),
                _the_incident_opened_is_about(some_service)
            ))


def _a_body_longer_than_any_delivery() -> Iterator[bytes]:
    """Sent in chunks, so with no length said ahead of it."""
    for _ in range(LONGEST_DELIVERY // len(A_CHUNK) + 1):
        yield A_CHUNK


def _it_was_answered(expected: HTTPStatus) -> Assertion[httpx2.Response]:
    def assertion(response: httpx2.Response) -> bool:
        if response.status_code != expected:
            raise AssertionError(
                f"Expected [{expected.value}], got [{response.status_code}]: {response.text}"
            )

        return True

    return assertion


def _the_incident_opened_is_about(service: str) -> Assertion[httpx2.Response]:
    def assertion(response: httpx2.Response) -> bool:
        with connect_from_env() as conn:
            incident = incidents.get(conn, response.json()["incident_id"])

        if incident is None or incident.alert.service != service:
            raise AssertionError(
                f"Expected the answered id to name an incident of [{service}], got "
                f"[{incident}]."
            )

        return True

    return assertion


def _it_said(expected: dict[str, str]) -> Assertion[httpx2.Response]:
    def assertion(response: httpx2.Response) -> bool:
        if response.json() != expected:
            raise AssertionError(f"Expected [{expected}], got [{response.text}].")

        return True

    return assertion
