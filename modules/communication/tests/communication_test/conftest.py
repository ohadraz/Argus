"""The session this module's database is named by - the database and its
emptying being `postgres_testkit`'s, as every suite's that needs one.

Offered rather than imposed. Most of this module's tests never touch a database
- a message is formatted and posted, and the double it is posted to is brought
up by the `component` suite's own conftest - so an autouse fixture here would
make every one of them wait for a container. The relay is the exception: it
follows the event log, and a log needs somewhere to be. So is a line said, which
is remembered against the incident it was said in, and an incident needs
somewhere to be filed. Those tests ask for `a_clean_database`.
"""

from __future__ import annotations

import pytest


@pytest.fixture(scope="session")
def this_suites_session() -> str:
    """The nox session that gives this suite a compose project of its own, which
    `postgres_testkit` names where it refuses the e2e stack's."""
    return "test_module(module='communication')"
