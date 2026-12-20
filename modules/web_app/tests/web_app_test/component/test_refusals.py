"""What somebody is shown where there is no page to show them.

A browser gets a page it can go on from, and every other caller the JSON it can
read a reason out of - the page's own script among them. And the front page,
which everybody opens first, survives the one incident it cannot read.
"""

from __future__ import annotations

import logging
from typing import Final

import pytest
from argus_testkit import Assertion, Scenario, all_of, calling, one_record_was_logged
from core import utc_now
from core.models import Alert
from core.telemetry import ARGUS_INCIDENT_ID
from fastapi.testclient import TestClient
from httpx2 import Response
from incident_record import CurrentIncidentUnreadable
from incident_record.repository import incidents
from postgres import connect_from_env

from web_app_test.framework.application import app

SOME_ALERT: Final = Alert(service="some-service", alert_name="SomeAlert")

AN_ID_NO_INCIDENT_HAS: Final = "00000000-0000-0000-0000-000000000000"
AN_UNKNOWN_INCIDENT: Final = f"/incidents/{AN_ID_NO_INCIDENT_HAS}"
AN_UNKNOWN_ADDRESS: Final = "/no-such-page"
AN_UNKNOWN_SENDER: Final = "/webhooks/alerts/no-such-sender"
# What somebody has who copied an id off a page, which shows this much of one.
NOT_A_WHOLE_ID: Final = AN_ID_NO_INCIDENT_HAS[:8]
THE_FRONT_PAGE: Final = "/"
ITS_POLL: Final = "/now"

# What a browser opening an address asks for, and what htmx asks for.
A_BROWSER: Final = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
THE_PAGES_SCRIPT: Final = "*/*"

THE_WAY_ON: Final = '<a href="/history"'
CANNOT_BE_READ: Final = "Argus has an incident it cannot read."
THE_APP: Final = "web_app.app"
CANNOT_BE_SHOWN: Final = "current incident cannot be shown: its row cannot be read"


@pytest.mark.component
@pytest.mark.parametrize("address", [
    AN_UNKNOWN_INCIDENT, f"{AN_UNKNOWN_INCIDENT}/postmortem", AN_UNKNOWN_ADDRESS
], ids=["incident", "postmortem", "no-such-address"])
def test_a_browser_is_shown_a_page_where_there_is_nothing_at_an_address(address: str) -> None:
    Scenario() \
        .given() \
        .when(
            lambda: _answer_to(address, accepting=A_BROWSER)
        ) \
        .then(all_of(
            _it_was_answered(404, "text/html"),
            _it_says("Not Found"),
            _it_says(THE_WAY_ON)
        ))


@pytest.mark.component
def test_the_page_says_which_incident_there_is_none_of() -> None:
    Scenario() \
        .given() \
        .when(
            lambda: _answer_to(AN_UNKNOWN_INCIDENT, accepting=A_BROWSER)
        ) \
        .then(all_of(
            _it_was_answered(404, "text/html"),
            _it_says(f"no incident {AN_ID_NO_INCIDENT_HAS}")
        ))


@pytest.mark.component
def test_everybody_else_is_refused_in_json() -> None:
    # The page's script reads a refused press's reason out of this.
    Scenario() \
        .given() \
        .when(
            lambda: _answer_to(AN_UNKNOWN_INCIDENT, accepting=THE_PAGES_SCRIPT)
        ) \
        .then(all_of(
            _it_was_answered(404, "application/json"),
            _its_reason_is(f"no incident {AN_ID_NO_INCIDENT_HAS}")
        ))


@pytest.mark.component
def test_whoever_posts_is_refused_in_json_whatever_it_says_it_accepts() -> None:
    # Some HTTP clients name HTML among what they accept unless told otherwise,
    # and a webhook's sender logs the reason it is given.
    Scenario() \
        .given() \
        .when(
            lambda: _answer_to(AN_UNKNOWN_SENDER, accepting=A_BROWSER, method="POST")
        ) \
        .then(
            _it_was_answered(404, "application/json")
        )


@pytest.mark.component
@pytest.mark.parametrize(("method", "address"), [
    ("GET", "/incidents/{}"),
    ("GET", "/incidents/{}/walk"),
    ("GET", "/incidents/{}/postmortem"),
    ("GET", "/incidents/{}/postmortem.pdf"),
    ("GET", "/incidents/{}/synopsis.pdf"),
    ("POST", "/incidents/{}/withdraw"),
    ("POST", "/incidents/{}/resolve")
], ids=["page", "walk", "postmortem", "postmortem-pdf", "synopsis-pdf", "withdraw", "resolve"])
def test_there_is_no_incident_by_part_of_an_id(method: str, address: str) -> None:
    Scenario() \
        .given() \
        .when(
            lambda: _answer_to(address.format(NOT_A_WHOLE_ID),
                               accepting=THE_PAGES_SCRIPT, method=method)
        ) \
        .then(all_of(
            _it_was_answered(404, "application/json"),
            _its_reason_is(f"no incident {NOT_A_WHOLE_ID}")
        ))


@pytest.mark.component
@pytest.mark.parametrize("address", [THE_FRONT_PAGE, ITS_POLL], ids=["front-page", "its-poll"])
def test_the_front_page_says_there_is_an_incident_it_cannot_read(
    address: str, caplog: pytest.LogCaptureFixture
) -> None:
    _a_readable_incident()
    unreadable = _an_incident_whose_row_cannot_be_read()

    Scenario() \
        .given(
            calling(lambda: caplog.set_level(logging.WARNING, logger=THE_APP))
        ) \
        .when(
            lambda: _answer_to(address, accepting=A_BROWSER)
        ) \
        .then(all_of(
            _it_was_answered(200, "text/html"),
            _it_says(CANNOT_BE_READ),
            _it_says(THE_WAY_ON),
            _it_says(f'hx-get="{ITS_POLL}"'),
            one_record_was_logged(caplog, THE_APP, logging.WARNING, CANNOT_BE_SHOWN,
                                  {ARGUS_INCIDENT_ID: unreadable},
                                  failure=CurrentIncidentUnreadable)
        ))


def _a_readable_incident() -> str:
    with connect_from_env() as conn:
        return incidents.create(conn, SOME_ALERT, at=utc_now())


def _an_incident_whose_row_cannot_be_read() -> str:
    """An incident with an empty object where its alert was, missing the service
    and the name every alert has. By hand after the repository wrote it, since
    the repository writes nothing it cannot read."""
    with connect_from_env() as conn:
        incident_id = incidents.create(conn, SOME_ALERT, at=utc_now())
        conn.execute("UPDATE incident SET alert_payload = '{}' WHERE id = %s", (incident_id,))

        return incident_id


def _answer_to(address: str, *, accepting: str, method: str = "GET") -> Response:
    with TestClient(app) as client:
        return client.request(method, address, headers={"Accept": accepting})


def _it_was_answered(status: int, kind: str) -> Assertion[Response]:
    def assertion(response: Response) -> bool:
        answered = (response.status_code, response.headers["content-type"].partition(";")[0])

        if answered != (status, kind):
            raise AssertionError(f"Expected an answer of {(status, kind)}, got {answered}.")

        return True

    return assertion


def _it_says(expected: str) -> Assertion[Response]:
    def assertion(response: Response) -> bool:
        if expected not in response.text:
            raise AssertionError(f"Expected the answer to say [{expected}], got [{response.text}].")

        return True

    return assertion


def _its_reason_is(expected: str) -> Assertion[Response]:
    def assertion(response: Response) -> bool:
        reason = response.json()["detail"]

        if reason != expected:
            raise AssertionError(f"Expected the reason [{expected}], got [{reason}].")

        return True

    return assertion
