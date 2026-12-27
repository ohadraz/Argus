"""The Slack double, and nothing else.

A case of the adapter on its wire runs it entire - the client it builds, the arguments
the SDK encodes, the answer it parses - and stands in for only what it cannot
be: Slack. The double is what the suites everywhere else already point at, so
what is exercised here is the same adapter the demo runs, reached the same way.

In a thread rather than a container (`serving_testkit`), because it is a Python
app and not a service: the SDK needs a real port to talk to, and that is the
whole of what the double requires. Emptied after each case that names it, so that
messages left by one case do not read back as another's.

Started only for a case that names it, so the suite's unit cases start
nothing.
"""

from __future__ import annotations

from collections.abc import Iterator

import httpx2
import pytest
from serving_testkit import served
from slack_double import app as slack_double_app


@pytest.fixture(scope="session")
def slack_serving() -> Iterator[str]:
    """The double's address, listening for the whole suite and stopped after
    it."""
    with served(slack_double_app) as base_url:
        yield base_url


@pytest.fixture
def slack(slack_serving: str) -> Iterator[str]:
    """The double's address, for a case that names it, and the double
    emptied after that case - after rather than before, so a case leaves it as
    it found it, and what a failed case posted is still there to read while the
    failure is."""
    yield slack_serving

    httpx2.post(f"{slack_serving}/double-control/reset").raise_for_status()
