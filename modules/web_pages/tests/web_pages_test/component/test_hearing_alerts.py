"""That the application an incident is read on hears alerts too.

What becomes of an alert, at either address and whatever it says, is `web_serving`'s,
which both of Argus's web applications hear one through. This is that the pages' one
does.
"""

from __future__ import annotations

from http import HTTPStatus as HttpStatus
from unittest.mock import create_autospec

import httpx2
import pytest
from alert_source import AlertSource
from argus_testkit import Assertion, Scenario, all_of
from core.models import Alert
from fastapi.testclient import TestClient
from incident_record.repository import incidents
from postgres import DatabaseSettings, connect_from_env
from web_pages import a_page_app

from web_pages_test.framework.assertions import the_response_was

SOME_SENDER = "some-sender"


@pytest.mark.component
def test_an_alert_delivered_to_it_opens_an_incident() -> None:
    some_service = "some-service"
    a_sender = create_autospec(AlertSource, instance=True)
    a_sender.parse_delivery.return_value = (
        Alert(service=some_service, alert_name="DontCareAlert"),
    )

    with TestClient(a_page_app(database=DatabaseSettings(),
                               alert_sources={SOME_SENDER: a_sender})) as client:
        Scenario() \
            .when(lambda: client.post(f"/webhooks/alerts/{SOME_SENDER}", content=b"dont-care")) \
            .then(all_of(
                the_response_was(HttpStatus.ACCEPTED),
                _the_incident_opened_is_about(some_service)
            ))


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
