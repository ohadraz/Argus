"""That the application other systems deliver to has nothing an incident is read on.

Everything a page, an ending or a PDF is asked for at is another application's, asked
for here by that application's own list of routes, so a page added to it later is one
this suite already asks for.

Across modules because it takes both applications: the pages' says what there is
(`web_pages`), and the deliveries' has to have none of it (`web_deliveries`), and
neither installs the other. Both are built here as their roots build them, and neither
needs its database: what is asked is what is not there.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from http import HTTPStatus
from unittest.mock import create_autospec

import httpx2
import pytest
from alert_source import AlertSource
from argus_testkit import Assertion, Scenario, all_of
from chat_platform import ChatPlatformDeliveries, ChatPlatformReads
from fastapi import FastAPI
from fastapi.testclient import TestClient
from oncall_source import OnCallPlatformDeliveries, OnCallPlatformReads
from postgres import DatabaseSettings
from push_source import PushSource
from target_repository import CodeSearch
from web_deliveries import HeardChat, HeardOnCall, WatchedRepositories, a_webhook_app
from web_pages import a_page_app

SOME_SENDER = "some-sender"
SOME_INCIDENT = "7c1c2c0e-6a0f-4b51-9a43-0d6f7f4b2a10"
# What both applications hear, by decision.
THE_ALERTS_ROUTES = ["/webhooks/alerts", "/webhooks/alerts/{source}"]

# What a browser says it reads.
AS_A_BROWSER = {"accept": "text/html"}


def _the_page_app() -> FastAPI:
    return a_page_app(database=DatabaseSettings(), alert_sources={})


def _the_webhook_app() -> FastAPI:
    """The webhook application of a deployment that has one of everything."""
    return a_webhook_app(
        database=DatabaseSettings(),
        watched=WatchedRepositories(repositories=(), code_search=CodeSearch.BOTH),
        alert_sources={SOME_SENDER: create_autospec(AlertSource, instance=True, verifies=True)},
        push_sources={SOME_SENDER: create_autospec(PushSource, instance=True)},
        oncall_platform=HeardOnCall(
            deliveries=create_autospec(OnCallPlatformDeliveries, instance=True),
            platform=create_autospec(OnCallPlatformReads, instance=True)
        ),
        chat_platforms={SOME_SENDER: HeardChat(
            deliveries=create_autospec(ChatPlatformDeliveries, instance=True),
            platform=create_autospec(ChatPlatformReads, instance=True)
        )}
    )


def _what_the_page_app_serves() -> Iterator[tuple[str, str]]:
    """Each method and address of the application an incident is read on, the alerts'
    aside, with an id in place of an incident's."""
    for address, methods in _the_page_app().openapi()["paths"].items():
        if address in THE_ALERTS_ROUTES:
            continue

        for method in methods:
            yield method.upper(), re.sub(r"\{\w+\}", SOME_INCIDENT, address)


@pytest.mark.component
@pytest.mark.parametrize(("method", "address"), [
    *_what_the_page_app_serves(),
    ("GET", "/assets/page.css"),
    ("GET", "/openapi.json"),
    ("GET", "/docs"),
    ("GET", "/redoc")
])
def test_nothing_of_the_pages_is_there(method: str, address: str) -> None:
    # Asked as a browser asks, and told as a vendor is: a page saying there is no page
    # would be a page.
    client = TestClient(_the_webhook_app())

    Scenario() \
        .when(lambda: client.request(method, address, headers=AS_A_BROWSER)) \
        .then(all_of(_it_was_answered(HTTPStatus.NOT_FOUND), _it_was_told_in_json()))


def _it_was_answered(expected: HTTPStatus) -> Assertion[httpx2.Response]:
    def assertion(response: httpx2.Response) -> bool:
        if response.status_code != expected:
            raise AssertionError(
                f"Expected [{expected.value}], got [{response.status_code}]: {response.text}"
            )

        return True

    return assertion


def _it_was_told_in_json() -> Assertion[httpx2.Response]:
    def assertion(response: httpx2.Response) -> bool:
        told_in = response.headers.get("content-type")

        if told_in != "application/json":
            raise AssertionError(f"Expected the refusal as JSON, got [{told_in}].")

        return True

    return assertion
