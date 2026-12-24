"""What the index catch-up's process waits out, as it starts and after, and what it
ends of.

What a pass decides is `repository_index.catching_up`'s, and tested there; how
often one is made is `background_loop`'s.
"""

from __future__ import annotations

from contextlib import nullcontext
from unittest.mock import Mock, sentinel

import pytest
from apps.adapters.embedding import ModelNotFetched
from apps.indexer import keep_catching_up, the_model_once_it_loads, the_pool_to_start_with
from argus_testkit import (
    Kept,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    dont_care_sleep,
    nothing_was_collected,
    the_answer_was,
    these_were_collected,
)
from code_host import RepositoryUnavailable, RepositoryUnreadable
from core.vector_store import (
    VectorStoreUnavailable,
    VectorStoreUnreachable,
    VectorStoreUnreadable,
)
from postgres import SchemaNotApplied, StoreUnavailable

from apps_test.framework.passes import (
    A_REFUSAL,
    MORE_THAN_THE_TRIES,
    THE_DATABASE_OUT_OF_REACH,
    TheCaseIsOver,
    passes_that_fail_with,
)


@pytest.mark.unit
@pytest.mark.parametrize("transient", [
    pytest.param(THE_DATABASE_OUT_OF_REACH, id="the-database"),
    pytest.param(VectorStoreUnavailable("service unavailable"), id="a-store-failing-for-itself"),
    pytest.param(VectorStoreUnreachable("connection refused"), id="a-store-not-reached"),
    pytest.param(RepositoryUnavailable("rate limited"), id="the-code-host")
])
def test_the_index_catch_up_waits_out_what_it_cannot_reach_for_now(transient: Exception) -> None:
    # The two commits still differ, so the next pass finds the same work. One that
    # ended of an outage would leave the index behind every deployment after it
    # until something started it again.
    some_pause = 2.5
    waited = Kept[float]()

    Scenario() \
        .given(the_passes := passes_that_fail_with(transient, times=MORE_THAN_THE_TRIES)) \
        .when(attempting(lambda: keep_catching_up(the_passes, pause=some_pause,
                                                  sleep=waited.take),
                         even=TheCaseIsOver)) \
        .then(all_of(
            an_error_was_raised(TheCaseIsOver),
            these_were_collected(waited, [some_pause] * MORE_THAN_THE_TRIES)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("lasting", [
    pytest.param(A_REFUSAL, id="the-database-refuses"),
    pytest.param(VectorStoreUnreadable("not an answer of the store's"),
                 id="a-store-not-understood"),
    pytest.param(RepositoryUnreadable("bad credentials"), id="the-code-host-refuses")
])
def test_the_index_catch_up_ends_of_what_no_wait_mends(lasting: Exception) -> None:
    # The same on every pass, and a process that went on would leave the index
    # where it was and look alive.
    dont_care_pause = 2.5

    Scenario() \
        .given(the_passes := passes_that_fail_with(lasting, times=MORE_THAN_THE_TRIES)) \
        .when(attempting(lambda: keep_catching_up(the_passes, pause=dont_care_pause,
                                                  sleep=dont_care_sleep),
                         even=TheCaseIsOver)) \
        .then(an_error_was_raised(type(lasting)))


@pytest.mark.unit
def test_a_database_out_of_reach_as_the_index_catch_up_starts_is_waited_for() -> None:
    # Ended instead, the process would be started again only so many times, and an
    # outage would leave it down once the database was back.
    some_pause = 2.5
    a_pool = nullcontext(sentinel.pool)
    waited = Kept[float]()

    Scenario() \
        .given(opens := Mock(side_effect=[THE_DATABASE_OUT_OF_REACH, a_pool])) \
        .when(lambda: the_pool_to_start_with(opens, once=False, pause=some_pause,
                                             sleep=waited.take)) \
        .then(all_of(
            the_answer_was(a_pool),
            these_were_collected(waited, [some_pause])
        ))


@pytest.mark.unit
def test_the_one_pass_does_not_wait_for_a_database_out_of_reach() -> None:
    # Somebody is waiting for it to end - a stack, before it starts what reads the
    # index - and one that waited would hold them up and say nothing.
    dont_care_pause = 2.5
    dont_care_pool = nullcontext(sentinel.pool)
    waited = Kept[float]()

    Scenario() \
        .given(opens := Mock(side_effect=[THE_DATABASE_OUT_OF_REACH, dont_care_pool])) \
        .when(attempting(lambda: the_pool_to_start_with(opens, once=True, pause=dont_care_pause,
                                                        sleep=waited.take))) \
        .then(all_of(
            an_error_was_raised(StoreUnavailable),
            nothing_was_collected(waited)
        ))


@pytest.mark.unit
def test_a_database_with_no_schema_ends_the_index_catch_up_as_it_starts() -> None:
    # It holds none a minute later, and a process that waited would look like one
    # sitting out an outage.
    dont_care_pause = 2.5
    dont_care_pool = nullcontext(sentinel.pool)
    waited = Kept[float]()

    Scenario() \
        .given(opens := Mock(side_effect=[SchemaNotApplied(), dont_care_pool])) \
        .when(attempting(lambda: the_pool_to_start_with(opens, once=False,
                                                        pause=dont_care_pause,
                                                        sleep=waited.take))) \
        .then(all_of(
            an_error_was_raised(SchemaNotApplied),
            nothing_was_collected(waited)
        ))


@pytest.mark.unit
def test_a_model_that_could_not_be_downloaded_as_the_index_catch_up_starts_is_waited_for(
) -> None:
    some_pause = 2.5
    loaded = None
    waited = Kept[float]()

    Scenario() \
        .given(loads := Mock(side_effect=[ModelNotFetched("no route to host"), loaded])) \
        .when(lambda: the_model_once_it_loads(loads, pause=some_pause, sleep=waited.take)) \
        .then(these_were_collected(waited, [some_pause]))


@pytest.mark.unit
def test_a_model_nobody_knows_ends_the_index_catch_up_as_it_starts() -> None:
    # A name mistyped in the settings, which no wait mends.
    dont_care_pause = 2.5
    dont_care_loaded = None
    waited = Kept[float]()

    Scenario() \
        .given(loads := Mock(side_effect=[ValueError("no embedding model is named [x]"),
                                          dont_care_loaded])) \
        .when(attempting(lambda: the_model_once_it_loads(loads, pause=dont_care_pause,
                                                         sleep=waited.take))) \
        .then(all_of(
            an_error_was_raised(ValueError),
            nothing_was_collected(waited)
        ))
