"""The session this module's database and store are named by - each and its emptying being
`postgres_testkit`'s and `qdrant_testkit`'s.

Offered rather than imposed: almost every case here is about what a root builds or waits
out and asks neither for anything, so an autouse fixture would make each of them wait for
a container. The ones that need the database, or the store, ask for it.
"""

from __future__ import annotations

import pytest


@pytest.fixture(scope="session")
def this_suites_session() -> str:
    """The nox session that gives this suite a compose project of its own, which the two
    testkits name where they refuse the e2e stack's."""
    return "test_module(module='apps')"
