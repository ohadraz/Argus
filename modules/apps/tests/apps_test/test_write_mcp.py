"""What the write tier's process may not be started on, what it waits out as it
starts, and what it ends of.

What the tier changes, and the hold a change is made under, are `write_mcp_server`'s
and tested there; what is waited for is `apps.starting`'s.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager
from unittest.mock import Mock

import pytest
from apps.write_mcp import (
    DeclaredForTheTier,
    fit_to_start_on,
    holds_once_the_database_answers,
)
from argus_testkit import (
    Kept,
    Scenario,
    all_of,
    an_error_was_raised,
    as_handed,
    attempting,
    nothing_was_collected,
    the_answer_was,
    the_error_mentioned,
    these_were_collected,
)
from cache_store.redis import RedisSettings, ServiceCache
from flag_provider.unleash import ServiceProject, UnleashSettings
from postgres import DatabaseSettings, SchemaNotApplied

from apps_test.framework.passes import THE_DATABASE_OUT_OF_REACH
from apps_test.framework.repositories import SOME_OTHER_SERVICE, SOME_SERVICE, declaring

# What asking answers where the schema is there.
IT_ANSWERED = None

# Where the flags are, which has to be said and which nothing here asks.
DONT_CARE_FLAGS_URL = "http://dont-care:4242"
DONT_CARE_FLAGS_TOKEN = "dont-care-token"

# Which database is asked: any, since what asks it is stood in for.
DONT_CARE_DATABASE = as_handed(DatabaseSettings)()


@pytest.mark.unit
def test_the_tier_is_refused_several_services_whose_flags_and_cache_are_one() -> None:
    # The rule is `test_services`'s. This one holds that the tier's start asks it, and
    # of the flags and the cache it is about to change.
    Scenario() \
        .given(a_deployment := _declared_for(SOME_SERVICE, SOME_OTHER_SERVICE)) \
        .when(attempting(lambda: fit_to_start_on(a_deployment))) \
        .then(all_of(
            an_error_was_raised(ValueError),
            the_error_mentioned("UNLEASH_PROJECT"),
            the_error_mentioned("CACHE_URL")
        ))


@pytest.mark.unit
@pytest.mark.parametrize("services", [
    pytest.param((SOME_SERVICE,), id="the-only-service"),
    pytest.param((SOME_SERVICE, SOME_OTHER_SERVICE), id="one-of-several")
])
def test_the_tier_is_refused_a_service_its_flags_projects_leave_out(
    services: tuple[str, ...]
) -> None:
    # Declared for another, the list tells one service from no other - and this one's
    # every flag would be looked for nowhere.
    projects_of_another = (ServiceProject(service="buki-service", project="buki-project"),)

    Scenario() \
        .given(a_deployment := _declared_for(*services, projects=projects_of_another)) \
        .when(attempting(lambda: fit_to_start_on(a_deployment))) \
        .then(all_of(
            an_error_was_raised(ValueError),
            the_error_mentioned("UNLEASH_PROJECTS"),
            the_error_mentioned(f"[{SOME_SERVICE}]")
        ))


@pytest.mark.unit
@pytest.mark.parametrize("services", [
    pytest.param((SOME_SERVICE,), id="the-only-service"),
    pytest.param((SOME_SERVICE, SOME_OTHER_SERVICE), id="one-of-several")
])
def test_the_tier_is_refused_a_service_its_caches_leave_out(services: tuple[str, ...]) -> None:
    a_cache_of_another = (ServiceCache(service="buki-service", url="redis://dont-care:6379"),)

    Scenario() \
        .given(a_deployment := _declared_for(*services, caches=a_cache_of_another)) \
        .when(attempting(lambda: fit_to_start_on(a_deployment))) \
        .then(all_of(
            an_error_was_raised(ValueError),
            the_error_mentioned("CACHE_URLS"),
            the_error_mentioned(f"[{SOME_SERVICE}]")
        ))


@pytest.mark.unit
@pytest.mark.parametrize("a_deployment", [
    pytest.param(lambda: _declared_for(SOME_SERVICE), id="one-service"),
    pytest.param(lambda: _declared_for(
        SOME_SERVICE, SOME_OTHER_SERVICE,
        projects=tuple(ServiceProject(service=service, project=f"{service}-project")
                       for service in (SOME_SERVICE, SOME_OTHER_SERVICE)),
        caches=tuple(ServiceCache(service=service, url=f"redis://{service}:6379")
                     for service in (SOME_SERVICE, SOME_OTHER_SERVICE))
    ), id="several-told-apart")
])
def test_what_the_tier_may_start_on_is_handed_back(
    a_deployment: Callable[[], DeclaredForTheTier]
) -> None:
    Scenario() \
        .given(declared := a_deployment()) \
        .when(lambda: fit_to_start_on(declared)) \
        .then(the_answer_was(declared))


@pytest.mark.unit
def test_a_database_out_of_reach_as_the_tier_starts_is_waited_for() -> None:
    # Ended instead, the process would be started again only so many times, and an
    # outage would leave an incident with nobody to act on it once the database was
    # back.
    some_pause = 2.5
    waited = Kept[float]()

    Scenario() \
        .given(asks := Mock(side_effect=[THE_DATABASE_OUT_OF_REACH, IT_ANSWERED])) \
        .when(lambda: _opened(holds_once_the_database_answers(DONT_CARE_DATABASE, asks=asks,
                                                              pause=some_pause,
                                                              sleep=waited.take))) \
        .then(these_were_collected(waited, [some_pause]))


@pytest.mark.unit
def test_a_database_with_no_schema_ends_the_tier_as_it_starts() -> None:
    # It holds none a minute later, and a tier that waited would look like one
    # sitting out an outage.
    dont_care_pause = 2.5
    waited = Kept[float]()

    Scenario() \
        .given(asks := Mock(side_effect=[SchemaNotApplied(), IT_ANSWERED])) \
        .when(attempting(lambda: _opened(
            holds_once_the_database_answers(DONT_CARE_DATABASE, asks=asks,
                                            pause=dont_care_pause, sleep=waited.take)))) \
        .then(all_of(
            an_error_was_raised(SchemaNotApplied),
            nothing_was_collected(waited)
        ))


def _declared_for(*services: str,
                  projects: tuple[ServiceProject, ...] = (),
                  caches: tuple[ServiceCache, ...] = ()) -> DeclaredForTheTier:
    """A deployment that declares these services, these projects for their flags and
    these caches, and everything else as it is by default."""
    return DeclaredForTheTier(repository=declaring(*services),
                              flags=as_handed(UnleashSettings)(
                                  base_url=DONT_CARE_FLAGS_URL,
                                  frontend_token=DONT_CARE_FLAGS_TOKEN,
                                  projects=projects
                              ),
                              cache=as_handed(RedisSettings)(cache_urls=caches))


def _opened(holds: AbstractContextManager[object]) -> None:
    """Opens `holds` and lets it go, as the process does around serving."""
    with holds:
        pass
