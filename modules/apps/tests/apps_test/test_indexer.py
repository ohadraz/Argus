"""What the index catch-up's process waits out once it is started, what it ends of,
and which of its two runs waits for the database as it starts.

What a pass decides is `repository_index.catching_up`'s, and tested there; how
often one is made is `background_loop`'s; what waiting for the database is, is
`apps.starting`'s.
"""

from __future__ import annotations

from contextlib import nullcontext
from unittest.mock import Mock, sentinel

import pytest
from apps.indexer import keep_catching_up, the_pool_to_start_with, why_no_index_is_kept
from argus_testkit import (
    Kept,
    Scenario,
    all_of,
    an_error_was_raised,
    as_handed,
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
from postgres import StoreUnavailable
from target_repository import CodeSearch, DeclaredRepository, RepositorySettings

from apps_test.framework.passes import (
    A_REFUSAL,
    MORE_THAN_THE_TRIES,
    THE_DATABASE_OUT_OF_REACH,
    TheCaseIsOver,
    passes_that_fail_with,
)

A_DECLARED_REPOSITORY = DeclaredRepository(service="dont-care",
                                           repository="dont-care/dont-care",
                                           deployed_branch="dont-care",
                                           source_paths=(),
                                           test_files=("test_*.py",))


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
def test_the_index_catch_up_that_goes_on_waits_for_a_database_out_of_reach() -> None:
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
@pytest.mark.parametrize(("code_search", "declared", "why_none"), [
    pytest.param(CodeSearch.BOTH, (A_DECLARED_REPOSITORY,), None, id="kept"),
    pytest.param(CodeSearch.GREP, (A_DECLARED_REPOSITORY,), "the code is searched by grep alone",
                 id="nobody-reads-one"),
    pytest.param(CodeSearch.BOTH, (), "no repository is declared", id="nothing-to-index")
])
def test_an_index_is_kept_where_one_is_read_and_there_is_something_to_index(
    code_search: CodeSearch, declared: tuple[DeclaredRepository, ...], why_none: str | None
) -> None:
    # Started all the same, it would hold a model in memory to go over nothing on
    # every pass, having said it was catching up.
    Scenario() \
        .given(settings := as_handed(RepositorySettings)(target_repositories=declared,
                                                         code_search=code_search)) \
        .when(lambda: why_no_index_is_kept(settings)) \
        .then(the_answer_was(why_none))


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
