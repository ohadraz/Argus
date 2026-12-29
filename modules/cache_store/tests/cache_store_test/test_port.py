"""The cache store's port, as every adapter of it answers.

What the port promises, asked of each adapter over one seed: the Redis adapter,
against a Redis the conftest brings up and empties after each case, its keys
written there; and the in-memory double (`cache_store_double`). A promise one
keeps and the other does not fails here, so the double cannot drift from the
port, and the port names nothing only Redis's wire could answer.

The promises and nothing beyond them. That the store is asked whether it is
there before the discard, that every key goes in one command in the order
given, that the client is let go on every path, that a failure once the discard
was on its way is `DiscardUnaccounted`, and an address the client cannot be
built from, are the wire suite's (`test_redis.py`).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Final, Protocol

import pytest
from argus_testkit import (
    Scenario,
    an_error_was_raised,
    as_handed,
    attempting,
    calling,
    the_answer_was,
)
from cache_store import CacheStore, CacheStoreUnavailable
from cache_store.redis import RedisSettings, RedisStore, ServiceCache
from cache_store_double import AServicesCache, CacheState, InMemoryCache
from redis import Redis

SOME_SERVICE: Final = "io-shop"
SOME_OTHER_SERVICE: Final = "buki-service"
A_SERVICE_WITH_NO_CACHE_DECLARED: Final = "kuki-service"

SOME_KEY: Final = "io-shop:summary:shopper-7"
SOME_OTHER_KEY: Final = "io-shop:summary:shopper-2"
A_THIRD_KEY: Final = "io-shop:summary:shopper-9"
A_KEY_NOBODY_HOLDS: Final = "io-shop:summary:shopper-404"

# Where nothing listens, by address rather than by name: the client's connect
# times out (a quarter of a second, the adapter's own) rather than waiting on a
# name to resolve.
AN_ADDRESS_NOTHING_LISTENS_AT: Final = "redis://127.0.0.1:9"

# What a cached entry holds, which no promise is about.
DONT_CARE_VALUE: Final = "1"
# Where a double nothing dials is said to be, which its cases are not about.
DONT_CARE_ENDPOINT: Final = "redis://cache.invalid:6379"


class _StandsUp(Protocol):
    def __call__(self, state: CacheState, redis: Redis) -> CacheStore:
        ...


def _in_memory(state: CacheState, redis: Redis) -> CacheStore:
    return InMemoryCache(state, unreachable=state.endpoint == AN_ADDRESS_NOTHING_LISTENS_AT)


def _redis(state: CacheState, redis: Redis) -> CacheStore:
    """The adapter at the endpoint the seed names, its keys written into the
    suite's store first."""
    for key in state.keys:
        redis.set(key, DONT_CARE_VALUE)

    for cache in state.of_services:
        with Redis.from_url(cache.endpoint) as its:
            for key in cache.keys:
                its.set(key, DONT_CARE_VALUE)

    return RedisStore(as_handed(RedisSettings)(
        cache_url=state.endpoint,
        cache_urls=tuple(ServiceCache(service=cache.service, url=cache.endpoint)
                         for cache in state.of_services)
    ))


EVERY_ADAPTER = pytest.mark.parametrize("stand_up", [
    pytest.param(_in_memory, id="in-memory"),
    pytest.param(_redis, id="redis")
])


@pytest.fixture
def the_store(redis_url: str) -> str:
    """The address the suite's store is dialled at, as each row is configured."""
    return redis_url


@pytest.fixture
def each_with_its_own(the_store: str) -> CacheState:
    """One key in each of two services' caches: two databases of the suite's store,
    which a Redis keeps as apart as two stores. And in the one it is dialled at by
    default, where nobody's cache is."""
    return CacheState(
        endpoint=the_store,
        keys=(SOME_KEY,),
        of_services=(
            AServicesCache(SOME_SERVICE, f"{the_store}/1", keys=(SOME_KEY,)),
            AServicesCache(SOME_OTHER_SERVICE, f"{the_store}/2", keys=(SOME_KEY,))
        )
    )


@pytest.mark.integration
@EVERY_ADAPTER
def test_a_key_in_two_services_caches_goes_from_the_one_asked_about(
    stand_up: _StandsUp, redis: Redis, each_with_its_own: CacheState
) -> None:
    # Counted once for each: gone from the first, still in the second, and gone from
    # there only once it is asked about.
    def discarded_from_each() -> list[int]:
        return [store.discard(service, (SOME_KEY,))
                for service in (SOME_SERVICE, SOME_SERVICE, SOME_OTHER_SERVICE)]

    Scenario() \
        .given(store := stand_up(each_with_its_own, redis)) \
        .when(discarded_from_each) \
        .then(the_answer_was([1, 0, 1]))


@pytest.mark.integration
@EVERY_ADAPTER
def test_each_service_s_endpoint_is_its_own(stand_up: _StandsUp, redis: Redis,
                                            each_with_its_own: CacheState) -> None:
    Scenario() \
        .given(store := stand_up(each_with_its_own, redis)) \
        .when(lambda: [store.endpoint_of(service)
                       for service in (SOME_SERVICE, SOME_OTHER_SERVICE)]) \
        .then(the_answer_was([cache.endpoint for cache in each_with_its_own.of_services]))


@pytest.mark.integration
@EVERY_ADAPTER
@pytest.mark.parametrize("asked", [
    pytest.param(lambda store: store.discard(A_SERVICE_WITH_NO_CACHE_DECLARED, (SOME_KEY,)),
                 id="a-discard"),
    pytest.param(lambda store: store.endpoint_of(A_SERVICE_WITH_NO_CACHE_DECLARED),
                 id="its-address")
])
def test_a_service_no_cache_is_declared_for_is_not_looked_for_in_another_s(
    stand_up: _StandsUp, redis: Redis, each_with_its_own: CacheState,
    asked: Callable[[CacheStore], object]
) -> None:
    # Looked for in the default's, a key there under the same name would go, and the
    # discard be counted as this service's.
    Scenario() \
        .given(store := stand_up(each_with_its_own, redis)) \
        .when(attempting(lambda: asked(store))) \
        .then(an_error_was_raised(CacheStoreUnavailable))


@pytest.mark.integration
@EVERY_ADAPTER
def test_the_endpoint_is_the_address_the_store_is_dialled_at(stand_up: _StandsUp,
                                                             redis: Redis,
                                                             the_store: str) -> None:
    Scenario() \
        .given(store := stand_up(CacheState(endpoint=the_store), redis)) \
        .when(lambda: store.endpoint_of(SOME_SERVICE)) \
        .then(the_answer_was(the_store))


@pytest.mark.integration
@EVERY_ADAPTER
def test_the_count_is_of_the_named_keys_the_store_held_each_once(stand_up: _StandsUp,
                                                                 redis: Redis,
                                                                 the_store: str) -> None:
    # A key named twice is one entry, and a key nobody holds is no entry: what
    # the count says is how many entries went, which is what a reader weighs.
    Scenario() \
        .given(store := stand_up(CacheState(endpoint=the_store,
                                            keys=(SOME_KEY, SOME_OTHER_KEY, A_THIRD_KEY)), redis)) \
        .when(lambda: store.discard(SOME_SERVICE, (SOME_KEY, A_KEY_NOBODY_HOLDS,
                                                   SOME_OTHER_KEY, SOME_KEY))) \
        .then(the_answer_was(len((SOME_KEY, SOME_OTHER_KEY))))


@pytest.mark.integration
@EVERY_ADAPTER
def test_the_named_keys_go_and_every_other_stays(stand_up: _StandsUp, redis: Redis,
                                                 the_store: str) -> None:
    # Asked again for all three, the store holds only the one not named before.
    Scenario() \
        .given(store := stand_up(CacheState(endpoint=the_store,
                                            keys=(SOME_KEY, SOME_OTHER_KEY, A_THIRD_KEY)), redis)) \
        .given(calling(lambda: store.discard(SOME_SERVICE, (SOME_KEY, SOME_OTHER_KEY)))) \
        .when(lambda: store.discard(SOME_SERVICE, (SOME_KEY, SOME_OTHER_KEY, A_THIRD_KEY))) \
        .then(the_answer_was(len((A_THIRD_KEY,))))


@pytest.mark.integration
@EVERY_ADAPTER
@pytest.mark.parametrize("an_endpoint", [
    pytest.param(None, id="a-store-there"),
    pytest.param(AN_ADDRESS_NOTHING_LISTENS_AT, id="a-store-nothing-reaches")
])
def test_naming_nothing_asks_the_store_nothing_and_none_go(stand_up: _StandsUp, redis: Redis,
                                                           the_store: str,
                                                           an_endpoint: str | None) -> None:
    Scenario() \
        .given(store := stand_up(CacheState(endpoint=an_endpoint or the_store,
                                            keys=(SOME_KEY,)), redis)) \
        .when(lambda: store.discard(SOME_SERVICE, ())) \
        .then(the_answer_was(0))


@pytest.mark.integration
@EVERY_ADAPTER
def test_a_store_nothing_reaches_is_not_reached(stand_up: _StandsUp, redis: Redis) -> None:
    # Said apart from a store lost once the discard was on its way, because
    # here nothing went, and a caller can narrow away from the store at once.
    Scenario() \
        .given(store := stand_up(CacheState(endpoint=AN_ADDRESS_NOTHING_LISTENS_AT,
                                            keys=(SOME_KEY,)), redis)) \
        .when(attempting(lambda: store.discard(SOME_SERVICE, (SOME_KEY,)))) \
        .then(an_error_was_raised(CacheStoreUnavailable))


@pytest.mark.unit
def test_the_double_holds_what_is_left_for_a_suite_to_read() -> None:
    Scenario() \
        .given(store := InMemoryCache(CacheState(endpoint=DONT_CARE_ENDPOINT,
                                                 keys=(SOME_KEY, SOME_OTHER_KEY)))) \
        .given(calling(lambda: store.discard(SOME_SERVICE, (SOME_KEY,)))) \
        .when(lambda: store.held_for(SOME_SERVICE)) \
        .then(the_answer_was((SOME_OTHER_KEY,)))


@pytest.mark.unit
def test_the_double_refuses_a_key_held_twice() -> None:
    # A store holds one entry under a key.
    Scenario() \
        .when(attempting(lambda: InMemoryCache(CacheState(endpoint=DONT_CARE_ENDPOINT,
                                                          keys=(SOME_KEY, SOME_KEY))))) \
        .then(an_error_was_raised(ValueError))
