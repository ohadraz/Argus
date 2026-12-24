"""What a process that cannot start without the database waits out, and what it ends
of.

How often it asks and what it says on the log are `background_loop`'s, and tested
there.
"""

from __future__ import annotations

from contextlib import nullcontext
from unittest.mock import Mock, sentinel

import pytest
from apps.starting.database import once_the_database_answers
from argus_testkit import (
    Kept,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    nothing_was_collected,
    the_answer_was,
    these_were_collected,
)
from postgres import SchemaNotApplied

from apps_test.framework.passes import THE_DATABASE_OUT_OF_REACH


@pytest.mark.unit
def test_a_database_out_of_reach_as_a_process_starts_is_waited_for() -> None:
    # Ended instead, the process would be started again only so many times, and an
    # outage would leave it down once the database was back.
    some_pause = 2.5
    a_pool = nullcontext(sentinel.pool)
    waited = Kept[float]()

    Scenario() \
        .given(opens := Mock(side_effect=[THE_DATABASE_OUT_OF_REACH, a_pool])) \
        .when(lambda: once_the_database_answers(opens, pause=some_pause, sleep=waited.take)) \
        .then(all_of(
            the_answer_was(a_pool),
            these_were_collected(waited, [some_pause])
        ))


@pytest.mark.unit
def test_a_database_with_no_schema_ends_a_process_as_it_starts() -> None:
    # It holds none a minute later, and a process that waited would look like one
    # sitting out an outage.
    dont_care_pause = 2.5
    dont_care_pool = nullcontext(sentinel.pool)
    waited = Kept[float]()

    Scenario() \
        .given(opens := Mock(side_effect=[SchemaNotApplied(), dont_care_pool])) \
        .when(attempting(lambda: once_the_database_answers(opens, pause=dont_care_pause,
                                                           sleep=waited.take))) \
        .then(all_of(
            an_error_was_raised(SchemaNotApplied),
            nothing_was_collected(waited)
        ))
