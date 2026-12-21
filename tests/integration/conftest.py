"""The state this suite's tests leave behind them: the database's, which is
`postgres_testkit`'s, and the doubles'.

Postgres is the only infrastructure this suite cannot fake. The model answers
from a committed recording and retrieval answers from memory, so the kit's
database is the whole of what `integration` asks of docker - which is what lets the
session stay free and keyless.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Final

import httpx2
import pytest
from anthropic_double.server import DEFAULT_BASE_URL as ANTHROPIC_DOUBLE_BASE_URL
from github_double.server import DEFAULT_BASE_URL as GITHUB_DOUBLE_BASE_URL

# How long a call to a double's control seam may take.
_REQUEST_TIMEOUT_SECONDS: Final = 30.0


@pytest.fixture(scope="session")
def this_suites_session() -> str:
    """The nox session that gives this suite a compose project of its own, which
    `postgres_testkit` names where it refuses the e2e stack's."""
    return "integration"


@pytest.fixture(autouse=True)
def every_case_on_a_clean_database(a_clean_database: None) -> None:
    """Every test emptied after, rather than each one that writes remembering to
    ask: most here reach the database, and the rest cost it nothing but its one
    start."""


@pytest.fixture
def anthropic_double() -> Iterator[httpx2.Client]:
    """The Anthropic double's control seam, with nothing queued before the test
    and nothing left queued after it - so an answer a case left unasked is not
    the next case's first."""
    with httpx2.Client(base_url=ANTHROPIC_DOUBLE_BASE_URL,
                       timeout=_REQUEST_TIMEOUT_SECONDS) as control:
        control.post("/double-control/reset").raise_for_status()
        yield control
        control.post("/double-control/reset").raise_for_status()


@pytest.fixture
def github_double() -> Iterator[httpx2.Client]:
    """The GitHub double's control seam, its repository put back before the
    test and after it - so a branch or proposal a case wrote is not the next
    case's."""
    with httpx2.Client(base_url=GITHUB_DOUBLE_BASE_URL,
                       timeout=_REQUEST_TIMEOUT_SECONDS) as control:
        control.post("/double-control/reset").raise_for_status()
        yield control
        control.post("/double-control/reset").raise_for_status()
