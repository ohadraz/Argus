"""The session this module's database is named by - the database and its
emptying being `postgres_testkit`'s, as every suite's that needs one.

Offered rather than imposed. Nearly every case here stands in for the record and
touches no database, so an autouse fixture would make each of them wait for a
container. The reader taken whole, in `component`, is the exception: what it is
owed is a question it asks the record's own tables.
"""

from __future__ import annotations

import pytest


@pytest.fixture(scope="session")
def this_suites_session() -> str:
    """The nox session that gives this suite a compose project of its own, which
    `postgres_testkit` names where it refuses the e2e stack's."""
    return "test_module(module='message_intent')"
