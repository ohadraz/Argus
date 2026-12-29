"""Postgres, and nothing else.

A component test runs `web_serving` entire - the pool it holds, its routes, its
answers - and stubs only what it genuinely cannot be: the database, which comes up
as the suite's `postgres` and which every case here asks for through its emptying.
"""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def every_case_on_a_clean_database(a_clean_database: None) -> None:
    """Every test emptied after, so no test inherits another's rows: an incident one
    leaves open is one the next one's alert would join."""
