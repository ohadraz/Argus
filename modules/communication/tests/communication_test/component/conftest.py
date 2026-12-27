"""The Slack double, and nothing else.

A component test runs `communication` entire - the adapter, the client it
builds, the arguments the SDK encodes - and stands in for only what it cannot
be: Slack. The double is what the suites everywhere else already point at, so
what is exercised here is the same adapter the demo runs, reached the same way.

In a thread rather than a container (`serving_testkit`), because it is a Python
app and not a service: the SDK needs a real port to talk to, and that is the
whole of what the double requires. Emptied after each test for the reason the
database is - messages left by one test read back as another test's.
"""

from __future__ import annotations

from collections.abc import Iterator

import httpx2
import pytest
from serving_testkit import served
from slack_double import app as slack_double_app


@pytest.fixture(scope="session", autouse=True)
def slack() -> Iterator[str]:
    """The double's address, listening for the whole suite and stopped after
    it."""
    with served(slack_double_app) as base_url:
        yield base_url


@pytest.fixture(autouse=True)
def nothing_left_posted(slack: str) -> Iterator[None]:
    """Empties the double after each test, so the next reads back only its own
    messages.

    After rather than before, so a test leaves the double as it found it - the
    last test of the suite included - and what a failed test posted is still
    there to read while the failure is.
    """
    yield

    httpx2.post(f"{slack}/double-control/reset").raise_for_status()
