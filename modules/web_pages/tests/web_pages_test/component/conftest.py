"""Postgres, and nothing else.

A component test runs `web_pages` entire - its routes, its reads, its
serialization - and stubs only what it genuinely cannot be: the database. There
is no in-memory Postgres for this workspace's Python, and a SQLite stand-in
would need a second dialect of the schema, which is precisely the thing a
component test is supposed to be checking against. So the real server comes up,
from the same `docker-compose.yml` the stack runs on, with the same DDL - the
suite's `postgres`, which every case here asks for through its emptying.
"""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def every_case_on_a_clean_database(a_clean_database: None) -> None:
    """Every test emptied after, so no test inherits another's rows.

    Every test here writes the incidents its page is read from, and a row one
    test leaves behind is one the next test's write can collide with - an
    action left open on a subject refuses the next test's claim on it. So every
    test is emptied after, rather than each one remembering to ask.
    """
