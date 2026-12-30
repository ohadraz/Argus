"""The shape a finished incident is kept in.

That a record is written and read in it is asked where that is done (`test_filing`,
`test_keeping`, `test_recalling`).
"""

from __future__ import annotations

import pytest
from argus_testkit import Scenario, WrittenDown, the_number_says_what_it_holds, what_it_holds
from incident_memory.records import (
    HELD_AT,
    MEMORY_SHAPES,
    REMEMBERED_INCIDENT,
    RememberedIncident,
)


@pytest.mark.unit
def test_a_record_that_holds_something_new_has_taken_a_step() -> None:
    # Two releases search one store while one replaces the other, and the older would
    # misread a record that does not say it is newer.
    Scenario() \
        .when(lambda: what_it_holds(RememberedIncident)) \
        .then(the_number_says_what_it_holds(
            REMEMBERED_INCIDENT, MEMORY_SHAPES.current(REMEMBERED_INCIDENT), WrittenDown(*HELD_AT)
        ))
