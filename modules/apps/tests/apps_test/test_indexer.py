"""What the index catch-up's process waits out once it is started, what it ends of,
what one lost repository does to the others, and which of its two runs waits for the
database as it starts.

What a pass decides is `repository_index.catching_up`'s, and tested there, as going
over every repository is `repository_index.every_repository`'s; how often a pass is
made is `background_loop`'s; what waiting for the database is, is `apps.starting`'s.
"""

from __future__ import annotations

from contextlib import nullcontext
from unittest.mock import Mock, sentinel

import pytest
from apps.indexer import (
    keep_catching_up,
    the_pass_over_all,
    the_pause_the_host_allows,
    the_pool_to_start_with,
    why_no_index_is_kept,
)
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
    the_same_error_reached_the_caller,
    these_were_collected,
)
from argus_testkit.assertions import Assertion
from code_host import CodeHostUnavailable, RepositoryUnreadable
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

THE_CODE_HOST_REFUSES = RepositoryUnreadable("bad credentials")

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
    pytest.param(CodeHostUnavailable("rate limited"), id="the-code-host")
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
    pytest.param(THE_CODE_HOST_REFUSES, id="the-code-host-refuses")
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
@pytest.mark.parametrize("failure", [
    pytest.param(THE_CODE_HOST_REFUSES, id="a-refusal"),
    pytest.param(ValueError("not a failure anybody named"), id="one-nobody-foresaw")
])
def test_a_repository_lost_for_good_does_not_end_the_catch_up_of_the_others(
    failure: Exception
) -> None:
    # It fails on every pass, and a process that ended of it would leave the index
    # of every other behind as well.
    some_pause = 2.5
    lost = [failure]
    one_more_than_was_lost = len(lost) + 1
    waited = Kept[float]()

    Scenario() \
        .given(catch_up := Mock(side_effect=passes_that_fail_with(
            ExceptionGroup("dont-care", lost), times=MORE_THAN_THE_TRIES
        ))) \
        .when(attempting(
            lambda: keep_catching_up(
                lambda: the_pass_over_all(catch_up, declared=one_more_than_was_lost, once=False),
                pause=some_pause,
                sleep=waited.take
            ),
            even=TheCaseIsOver
        )) \
        .then(all_of(
            an_error_was_raised(TheCaseIsOver),
            these_were_collected(waited, [some_pause] * MORE_THAN_THE_TRIES)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("lost", [
    pytest.param([THE_CODE_HOST_REFUSES, A_REFUSAL], id="each-of-two"),
    pytest.param([THE_CODE_HOST_REFUSES], id="the-only-one")
])
def test_the_index_catch_up_ends_where_every_repository_is_lost_for_good(
    lost: list[Exception]
) -> None:
    # No index is kept up to date by then, and a process that went on would look
    # alive.
    dont_care_pause = 2.5
    the_first_of_them = lost[0]

    Scenario() \
        .given(catch_up := Mock(side_effect=passes_that_fail_with(
            ExceptionGroup("dont-care", lost), times=MORE_THAN_THE_TRIES
        ))) \
        .when(attempting(
            lambda: keep_catching_up(
                lambda: the_pass_over_all(catch_up, declared=len(lost), once=False),
                pause=dont_care_pause,
                sleep=dont_care_sleep
            ),
            even=TheCaseIsOver
        )) \
        .then(the_same_error_reached_the_caller(the_first_of_them))


@pytest.mark.unit
@pytest.mark.parametrize("lost", [
    pytest.param([THE_CODE_HOST_REFUSES, THE_DATABASE_OUT_OF_REACH],
                 id="a-refusal-then-an-outage"),
    pytest.param([THE_DATABASE_OUT_OF_REACH, THE_CODE_HOST_REFUSES],
                 id="an-outage-then-a-refusal")
])
def test_a_pass_no_repository_came_through_fails_with_an_outage_where_there_was_one(
    lost: list[Exception]
) -> None:
    # An outage passes, and a process that ended of the refusal beside it would not
    # be there when it did.
    Scenario() \
        .given(catch_up := Mock(side_effect=ExceptionGroup("dont-care", lost))) \
        .when(attempting(
            lambda: the_pass_over_all(catch_up, declared=len(lost), once=False)
        )) \
        .then(the_same_error_reached_the_caller(THE_DATABASE_OUT_OF_REACH))


@pytest.mark.unit
def test_the_one_pass_fails_where_any_repository_was_lost() -> None:
    # What reads the index is started next, and would find one missing.
    lost = [THE_CODE_HOST_REFUSES]
    one_more_than_was_lost = len(lost) + 1
    all_that_failed = ExceptionGroup("dont-care", lost)

    Scenario() \
        .given(catch_up := Mock(side_effect=all_that_failed)) \
        .when(attempting(
            lambda: the_pass_over_all(catch_up, declared=one_more_than_was_lost, once=True)
        )) \
        .then(the_same_error_reached_the_caller(all_that_failed))


@pytest.mark.unit
def test_a_pass_every_repository_came_through_is_not_made_again_at_once() -> None:
    # It left nothing behind it, and a loop told to look again would never pause.
    dont_care_how_many = 2

    Scenario() \
        .given(catch_up := Mock(return_value=None)) \
        .when(lambda: the_pass_over_all(catch_up, declared=dont_care_how_many, once=False)) \
        .then(the_answer_was(expected=False))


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
@pytest.mark.parametrize(("asked_for", "looks_an_hour", "repositories", "kept_to"), [
    pytest.param(60.0, None, 5, 60.0, id="nothing-is-counted"),
    pytest.param(60.0, 60, 1, 120.0, id="one-repository"),
    pytest.param(60.0, 60, 3, 360.0, id="several"),
    pytest.param(300.0, 60, 1, 300.0, id="longer-already")
])
def test_an_idle_index_asks_for_half_of_what_the_code_host_answers_in_an_hour_at_most(
    asked_for: float, looks_an_hour: int | None, repositories: int, kept_to: float
) -> None:
    # The read tier asks from the same address. An idle loop that took the whole hour
    # would leave an incident with nobody to say what a deployment changed.
    Scenario() \
        .when(lambda: the_pause_the_host_allows(asked_for, looks_an_hour=looks_an_hour,
                                                repositories=repositories)) \
        .then(the_answer_was(kept_to))


@pytest.mark.unit
@pytest.mark.parametrize(("asked_for", "warned"), [
    pytest.param(5.0, True, id="lengthened"),
    pytest.param(120.0, False, id="as-it-was-asked-for")
])
def test_a_pause_longer_than_was_asked_for_is_said(
    asked_for: float, *, warned: bool, caplog: pytest.LogCaptureFixture
) -> None:
    Scenario() \
        .when(lambda: the_pause_the_host_allows(asked_for, looks_an_hour=60, repositories=1)) \
        .then(_it_was_warned_of(caplog, warned=warned))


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


def _it_was_warned_of(caplog: pytest.LogCaptureFixture, *, warned: bool) -> Assertion[float]:
    def assertion(dont_care_pause: float) -> bool:
        said = [record.message for record in caplog.records
                if "less often than it was told to" in record.message]

        if bool(said) != warned:
            raise AssertionError(
                f"Expected a longer pause to be warned of [{warned}], got {said}."
            )

        return True

    return assertion
