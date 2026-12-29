"""The door the code host knocks on when a branch moves, from the outside.

Which pushes are news is decided in `pushes`' own suite, and whether a delivery
is GitHub's in the push source's. What is left here is the door: whose it is,
what the source is handed, where the work after it runs, and what the sender is
told.

The source is stood in through the application's own dependency seam: it is somebody
else's signature scheme, decided in the adapter's suite.
"""

from __future__ import annotations

from collections.abc import Generator, Mapping
from contextlib import contextmanager
from http import HTTPStatus as HttpStatus
from typing import Any
from unittest.mock import create_autospec

import pytest
from argus_testkit import Scenario, all_of
from fastapi.testclient import TestClient
from push_source import Pushed, PushSource, PushUnreadable, PushUnverified
from web_deliveries.webhooks import push_sources_of

from web_deliveries_test.framework.application import webhook_app
from web_deliveries_test.framework.assertions import it_was_handed_nothing, the_response_was
from web_deliveries_test.framework.event_loop import handed_off_the_event_loop, on_an_event_loop

# The name the sender of pushes is registered under, which its address carries,
# and one nobody is registered under.
SOME_SENDER = "some-sender"
SOME_OTHER_SENDER = "some-other-sender"

PUSH_WEBHOOK = f"/webhooks/{SOME_SENDER}/push"

DONT_CARE_BODY = b"dont-care"


@pytest.mark.component
def test_the_source_is_handed_the_bytes_that_arrived_off_the_event_loop() -> None:
    # The signature is over those bytes. And the watermark's write after them
    # blocks, so it runs in the threadpool: on the loop it would hold every
    # other request being served.
    some_body = b'{"zen": "Keep it logically awesome."}'
    asked: list[tuple[bytes, bool]] = []

    def parse_delivery(body: bytes, headers: Mapping[str, str], /) -> Pushed | None:
        asked.append((body, on_an_event_loop()))

        return None

    a_source = create_autospec(PushSource, instance=True)
    a_source.parse_delivery.side_effect = parse_delivery

    with _the_sender_of_pushes_being(a_source), TestClient(webhook_app) as client:
        Scenario() \
            .when(lambda: client.post(PUSH_WEBHOOK, content=some_body)) \
            .then(all_of(
                the_response_was(HttpStatus.ACCEPTED),
                handed_off_the_event_loop(asked, some_body)
            ))


@pytest.mark.component
def test_a_delivery_that_fails_its_signature_is_refused_as_unauthorized() -> None:
    a_source = create_autospec(PushSource, instance=True)
    a_source.parse_delivery.side_effect = PushUnverified("dont-care")

    with _the_sender_of_pushes_being(a_source), TestClient(webhook_app) as client:
        Scenario() \
            .when(lambda: client.post(PUSH_WEBHOOK, content=DONT_CARE_BODY)) \
            .then(the_response_was(HttpStatus.UNAUTHORIZED))


@pytest.mark.component
def test_a_delivery_the_source_cannot_read_is_refused_as_unprocessable() -> None:
    # Neither accepted - a push it cannot read is news it needs - nor failed:
    # the sender's input, refused as the alert door refuses an alert it cannot
    # read, so the sender's log of deliveries shows whoever configured it why.
    a_source = create_autospec(PushSource, instance=True)
    a_source.parse_delivery.side_effect = PushUnreadable("dont-care")

    with _the_sender_of_pushes_being(a_source), TestClient(webhook_app) as client:
        Scenario() \
            .when(lambda: client.post(PUSH_WEBHOOK, content=DONT_CARE_BODY)) \
            .then(the_response_was(HttpStatus.UNPROCESSABLE_ENTITY))


@pytest.mark.component
def test_a_sender_of_pushes_is_heard_at_no_other_name_s_address() -> None:
    # Handed to the one sender there is whatever the name, another host's push
    # would be refused as forged - and whoever configured it would chase the
    # secret rather than the address.
    a_source = create_autospec(PushSource, instance=True)

    with _the_sender_of_pushes_being(a_source), TestClient(webhook_app) as client:
        Scenario() \
            .when(lambda: client.post(f"/webhooks/{SOME_OTHER_SENDER}/push",
                                      content=DONT_CARE_BODY)) \
            .then(all_of(
                the_response_was(HttpStatus.NOT_FOUND),
                it_was_handed_nothing(a_source)
            ))


@contextmanager
def _the_sender_of_pushes_being(source: Any) -> Generator[None]:
    """FastAPI's own seam for standing something in, put back as the block ends:
    `source`, registered as `SOME_SENDER`."""
    webhook_app.dependency_overrides[push_sources_of] = lambda: {SOME_SENDER: source}

    try:
        yield
    finally:
        webhook_app.dependency_overrides.pop(push_sources_of, None)
