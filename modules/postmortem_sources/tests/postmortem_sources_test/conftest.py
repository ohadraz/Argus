"""The session this module's database is named by - the database and its
emptying being `postgres_testkit`'s, as every suite's that needs one.

Offered rather than imposed: the `unit` cases read no row, and a case or a file
that needs the database asks for `a_clean_database`.
"""

from __future__ import annotations

import pytest


@pytest.fixture(scope="session")
def this_suites_session() -> str:
    """The nox session that gives this suite a compose project of its own, which
    `postgres_testkit` names where it refuses the e2e stack's."""
    return "test_module(module='postmortem_sources')"
