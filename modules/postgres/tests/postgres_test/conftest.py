"""The session this module's database is named by - the database and its
emptying being `postgres_testkit`'s, a kit of the tests', since a helper in
`postgres` itself would put docker in a production package.

Offered rather than imposed. Some of this module's tests ask the database
nothing - whether a schema is required, which is a question for a stand-in - and
an autouse fixture would make each of them wait for a container to come up. A
test that needs the database asks for it - the fence, which is a promise the
database keeps, and the pool, which hands its connections out.
"""

from __future__ import annotations

import pytest


@pytest.fixture(scope="session")
def this_suites_session() -> str:
    """The nox session that gives this suite a compose project of its own, which
    `postgres_testkit` names where it refuses the e2e stack's."""
    return "test_module(module='postgres')"
