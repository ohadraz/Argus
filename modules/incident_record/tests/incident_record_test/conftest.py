"""The database this module's tests run against, and its state between them.

Autouse, unlike the same fixtures in the modules that keep a database at arm's
length: writing rows and reading them back is what this module does, so nearly
every test here needs one and asking per test is ceremony. The tests marked
`unit` touch no database, and neither bring one up nor wait for one.

The database and its emptying are `postgres_testkit`'s, as every suite's that
needs one: this conftest names the session that gives this suite a compose
project of its own, and which of its cases are emptied after.
"""

from __future__ import annotations

import pytest


@pytest.fixture(scope="session")
def this_suites_session() -> str:
    """The nox session that gives this suite a compose project of its own, which
    `postgres_testkit` names where it refuses the e2e stack's."""
    return "test_module(module='incident_record')"


@pytest.fixture(autouse=True)
def every_case_on_a_clean_database(request: pytest.FixtureRequest) -> None:
    """Every case on a database emptied after it, but for a `unit` one, which
    has none to empty. `a_clean_database` is asked for by name rather than as a
    parameter, since a parameter would bring the database up for those too."""
    if request.node.get_closest_marker("unit") is None:
        request.getfixturevalue("a_clean_database")
