"""The session this suite's database is named by - the database being
`postgres_testkit`'s, brought up for whichever of this suite's cases asks for it.

Asked for by every component case, through `component/`'s own conftest, and by
the cases outside it that read a connection - never brought up for a case that
does not.
"""

from __future__ import annotations

import pytest


@pytest.fixture(scope="session")
def this_suites_session() -> str:
    """The nox session that gives this suite a compose project of its own, which
    `postgres_testkit` names where it refuses the e2e stack's."""
    return "test_module(module='web_pages')"
