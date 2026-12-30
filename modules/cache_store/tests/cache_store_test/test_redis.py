"""The cache store, as a Redis answers for it.

What the adapter decides is the order things are asked in and what each failure
is called. A store that is not there must be told apart from one that went once
the discard was on its way, because the first left the entries where they were
and the second may not have - and the client is let go whichever happened, since
nothing here holds a connection between actions.

The client itself is stood in for: that a real Redis answers to it is only true
or false against a real one, and the port's suite (`test_port.py`) asks
one. The one case here that dials the real client does so at a host no name can
be spelled as, which fails before anything is asked of any network.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any, override
from unittest.mock import create_autospec

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    as_handed,
    attempting,
    the_answer_was,
    the_error_mentioned,
    the_logged_error_left_out,
)
from cache_store import CacheStoreUnavailable, DiscardUnaccounted
from cache_store.redis import (
    RedisSettings,
    RedisStore,
    ServiceCache,
    StoreClient,
    a_redis_at,
)
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict
from redis.exceptions import RedisError

SOME_CACHE_URL = "redis://cache.invalid:6379"
SOME_SERVICE = "io-shop"
SOME_OTHER_SERVICE = "buki-service"
DONT_CARE_SERVICE = "dont-care-service"
DONT_CARE_URL = "redis://dont-care.invalid:6379"
# Spelled as the store spells them. A placeholder would hide the one mistake
# these tests exist to catch - a seam that reordered or dropped an address.
SOME_KEYS = ("io-shop:summary:shopper-7", "io-shop:summary:shopper-2")
# What a store answering in a shape the client never sees would hand back.
A_REPLY_THAT_IS_NO_COUNT = b"OK"
# The longest label a host name may carry (RFC 1035, 2.3.4).
THE_LONGEST_LABEL = 63
# Hosts no name can be spelled as: an empty label, and one a character too long.
# The client builds from either and fails only as it first dials.
AN_ADDRESS_WITH_AN_EMPTY_LABEL = "redis://cache..invalid:6379"
AN_ADDRESS_WITH_A_LABEL_TOO_LONG = f"redis://{'a' * (THE_LONGEST_LABEL + 1)}.invalid:6379"


@pytest.mark.unit
def test_a_store_that_does_not_answer_before_the_discard_is_not_reached() -> None:
    # Asked before the discard, so a store that is not there is told apart
    # from one that went once the discard was on its way.
    client = _a_store_client()
    client.ping.side_effect = ConnectionError("connection refused")

    Scenario() \
        .given(store := _a_redis_reached_through(client)) \
        .when(attempting(lambda: store.discard(SOME_SERVICE, SOME_KEYS))) \
        .then(all_of(
            an_error_was_raised(CacheStoreUnavailable),
            _nothing_was_unlinked(client),
            _it_was_closed(client)
        ))


@pytest.mark.unit
def test_a_store_whose_client_cannot_be_built_is_not_reached() -> None:
    # An address the client cannot be built from was never dialled, so nothing
    # was asked of the store.
    Scenario() \
        .given(store := RedisStore(_some_settings(),
                                   connect=_a_client_that_cannot_be_built)) \
        .when(attempting(lambda: store.discard(SOME_SERVICE, SOME_KEYS))) \
        .then(an_error_was_raised(CacheStoreUnavailable))


@pytest.mark.unit
@pytest.mark.parametrize("an_address", [
    pytest.param(AN_ADDRESS_WITH_AN_EMPTY_LABEL, id="an-empty-label"),
    pytest.param(AN_ADDRESS_WITH_A_LABEL_TOO_LONG, id="a-label-too-long")
])
def test_a_store_at_a_host_no_name_can_spell_is_not_reached(an_address: str) -> None:
    # The real client, which raises the host's encoding error as it first
    # dials: nothing was asked of the store, and nothing of any network.
    Scenario() \
        .given(store := RedisStore(_some_settings(an_address))) \
        .when(attempting(lambda: store.discard(SOME_SERVICE, SOME_KEYS))) \
        .then(an_error_was_raised(CacheStoreUnavailable))


@pytest.mark.unit
@pytest.mark.parametrize("a_failure", [
    pytest.param(ConnectionError("connection reset by peer"), id="the-connection-lost"),
    pytest.param(RedisError("the store refused it"), id="the-store-refusing")
])
def test_a_store_lost_once_the_discard_was_asked_for_is_unaccounted(
    a_failure: Exception
) -> None:
    # Not "not reached": the entries may have gone, and the caller must not
    # be told nothing changed.
    client = _a_store_client()
    client.unlink.side_effect = a_failure

    Scenario() \
        .given(store := _a_redis_reached_through(client)) \
        .when(attempting(lambda: store.discard(SOME_SERVICE, SOME_KEYS))) \
        .then(all_of(
            an_error_was_raised(DiscardUnaccounted),
            _it_was_closed(client)
        ))


@pytest.mark.unit
def test_a_reply_to_the_discard_that_is_no_count_is_unaccounted() -> None:
    # The discard was answered, so the entries may well have gone; what went is
    # what cannot be said.
    client = _a_store_client()
    client.unlink.return_value = A_REPLY_THAT_IS_NO_COUNT

    Scenario() \
        .given(store := _a_redis_reached_through(client)) \
        .when(attempting(lambda: store.discard(SOME_SERVICE, SOME_KEYS))) \
        .then(an_error_was_raised(DiscardUnaccounted))


@pytest.mark.unit
def test_a_reply_that_is_no_count_is_said_with_the_type_of_what_failed() -> None:
    # Nothing the store said, so its words alone read as the store's.
    client = _a_store_client()
    client.unlink.return_value = A_REPLY_THAT_IS_NO_COUNT

    Scenario() \
        .given(store := _a_redis_reached_through(client)) \
        .when(attempting(lambda: store.discard(SOME_SERVICE, SOME_KEYS))) \
        .then(the_error_mentioned("ValueError: "))


@pytest.mark.unit
def test_an_address_with_an_option_the_client_has_not_is_not_reached() -> None:
    # Taken as the client is built, and refused only as it first dials.
    an_address = "redis://cache.invalid:6379?kuki=1"

    Scenario() \
        .given(store := RedisStore(_some_settings(an_address))) \
        .when(attempting(lambda: store.discard(SOME_SERVICE, SOME_KEYS))) \
        .then(all_of(
            an_error_was_raised(CacheStoreUnavailable),
            the_error_mentioned("TypeError: ")
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("asked", "raised"), [
    pytest.param("ping", CacheStoreUnavailable, id="before-the-discard"),
    pytest.param("unlink", DiscardUnaccounted, id="once-it-was-asked-for")
])
def test_a_store_lost_with_no_words_is_said_by_the_type_of_what_failed(
        asked: str, raised: type[Exception]) -> None:
    # A bare timeout says nothing, and a failure that says nothing reaches a
    # person as a sentence stopping at its own colon.
    client = _a_store_client()
    getattr(client, asked).side_effect = TimeoutError()

    Scenario() \
        .given(store := _a_redis_reached_through(client)) \
        .when(attempting(lambda: store.discard(SOME_SERVICE, SOME_KEYS))) \
        .then(all_of(
            an_error_was_raised(raised),
            the_error_mentioned(TimeoutError.__name__)
        ))


@pytest.mark.unit
def test_a_client_that_cannot_be_let_go_after_a_count_keeps_the_count() -> None:
    # The store answered how many went, which is known whatever the client does
    # after it.
    client = _a_store_client()
    client.unlink.return_value = len(SOME_KEYS)
    client.close.side_effect = ConnectionError("connection reset by peer")

    Scenario() \
        .given(store := _a_redis_reached_through(client)) \
        .when(lambda: store.discard(SOME_SERVICE, SOME_KEYS)) \
        .then(the_answer_was(len(SOME_KEYS)))


@pytest.mark.unit
def test_a_client_that_cannot_be_let_go_before_the_discard_leaves_it_not_reached() -> None:
    client = _a_store_client()
    client.ping.side_effect = ConnectionError("connection refused")
    client.close.side_effect = ConnectionError("connection reset by peer")

    Scenario() \
        .given(store := _a_redis_reached_through(client)) \
        .when(attempting(lambda: store.discard(SOME_SERVICE, SOME_KEYS))) \
        .then(an_error_was_raised(CacheStoreUnavailable))


@pytest.mark.unit
def test_naming_nothing_never_dials_the_store() -> None:
    # Redis refuses an `UNLINK` of nothing, after which a failure would be one
    # once the discard was on its way; asked nothing, it is never dialled.
    connect = create_autospec(a_redis_at)

    Scenario() \
        .given(store := RedisStore(_some_settings(), connect=connect)) \
        .when(lambda: store.discard(SOME_SERVICE, ())) \
        .then(all_of(
            the_answer_was(0),
            _it_was_never_dialled(connect)
        ))


@pytest.mark.unit
def test_a_store_that_answered_says_how_many_went_and_is_let_go() -> None:
    client = _a_store_client()
    client.unlink.return_value = len(SOME_KEYS) - 1

    Scenario() \
        .given(store := _a_redis_reached_through(client)) \
        .when(lambda: store.discard(SOME_SERVICE, SOME_KEYS)) \
        .then(all_of(
            the_answer_was(len(SOME_KEYS) - 1),
            _it_was_closed(client)
        ))


@pytest.mark.unit
def test_every_key_is_unlinked_in_one_call_and_in_the_order_it_was_given() -> None:
    # The order is the evidence's, and a call per key would be a partial
    # discard whenever any of them failed.
    client = _a_store_client()
    client.unlink.return_value = len(SOME_KEYS)

    Scenario() \
        .given(store := _a_redis_reached_through(client)) \
        .when(lambda: store.discard(SOME_SERVICE, SOME_KEYS)) \
        .then(_it_unlinked_once(client, SOME_KEYS))


@pytest.mark.unit
def test_the_store_is_dialled_at_the_address_the_deployment_configured() -> None:
    # The address a refusal names is the endpoint, so the endpoint has to be
    # the address that was actually dialled - or a reader comparing the two is
    # comparing the wrong thing.
    client = _a_store_client()
    connect = create_autospec(a_redis_at, return_value=client)

    Scenario() \
        .given(store := RedisStore(_some_settings(SOME_CACHE_URL), connect=connect)) \
        .when(lambda: store.discard(SOME_SERVICE, SOME_KEYS)) \
        .then(all_of(
            _it_was_dialled_at(connect, SOME_CACHE_URL),
            _its_endpoint_is(store, SOME_CACHE_URL)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("settings", [
    pytest.param(lambda address: _some_settings(address), id="one-for-every-service"),
    pytest.param(lambda address: RedisSettings(
        cache_urls=(ServiceCache(service=SOME_SERVICE, url=address),)
    ), id="one-of-its-own")
])
def test_a_store_is_dialled_with_its_password_and_said_without_it(
    settings: Callable[[str], RedisSettings]
) -> None:
    some_password = "kuki-password"
    an_address = f"redis://:{some_password}@cache.invalid:6379/1"
    connect = create_autospec(_a_client_that_cannot_be_built, return_value=_a_store_client())
    connect.return_value.unlink.return_value = 1

    Scenario() \
        .given(store := RedisStore(settings(an_address), connect=connect)) \
        .when(lambda: store.discard(SOME_SERVICE, SOME_KEYS)) \
        .then(all_of(
            _it_was_dialled_at(connect, an_address),
            _its_endpoint_is(store, "redis://cache.invalid:6379/1")
        ))


@pytest.mark.unit
def test_the_settings_carry_the_endpoint_and_no_credential() -> None:
    # A cache the shop keeps needs an address and nothing else here has a use
    # for one - and settings that named the platform's token would be this
    # adapter able to reach the deployment platform, which it has no business
    # touching.
    Scenario() \
        .given(
            settings := _some_settings()
        ) \
        .when(lambda: set(settings.model_dump())) \
        .then(_it_carries_exactly({"cache_url", "cache_urls"}))


@pytest.mark.unit
def test_the_store_is_configured_by_the_variable_a_deployment_sets(tmp_path: Path) -> None:
    # The name a deployment sets it by: renamed, that deployment silently
    # falls back to the default.
    some_cache_url = "redis://kuki.invalid:6380"
    an_env_file = tmp_path / ".env"
    an_env_file.write_text(f"CACHE_URL={some_cache_url}\n", encoding="utf-8")

    Scenario() \
        .given(an_env_file) \
        .when(lambda: _settings_read_from(an_env_file).model_dump()) \
        .then(the_answer_was(as_handed(RedisSettings)(cache_url=some_cache_url).model_dump()))


@pytest.mark.unit
def test_the_one_store_is_said_to_tell_no_services_apart() -> None:
    # A key names no service, so an entry discarded may be another service's. Named by
    # the variable, which is what whoever is refused a start looks for.
    Scenario() \
        .given(settings := _some_settings()) \
        .when(lambda: settings.why_it_tells_no_services_apart((DONT_CARE_SERVICE,))) \
        .then(_it_says("CACHE_URL"))


@pytest.mark.unit
def test_a_cache_for_each_service_is_said_to_tell_them_apart() -> None:
    Scenario() \
        .given(settings := _declaring(SOME_SERVICE, SOME_OTHER_SERVICE)) \
        .when(lambda: settings.why_it_tells_no_services_apart((SOME_SERVICE,
                                                               SOME_OTHER_SERVICE))) \
        .then(the_answer_was(None))


@pytest.mark.unit
def test_a_service_left_out_of_the_caches_is_said_by_name_and_by_the_setting() -> None:
    Scenario() \
        .given(settings := _declaring(SOME_SERVICE)) \
        .when(lambda: [
            why((SOME_SERVICE, SOME_OTHER_SERVICE))
            for why in (settings.why_it_leaves_a_service_out,
                        settings.why_it_tells_no_services_apart)
        ]) \
        .then(the_answer_was(
            [f"CACHE_URLS declares no cache for [{SOME_OTHER_SERVICE}]"] * 2
        ))


@pytest.mark.unit
def test_no_caches_declared_leaves_no_service_out() -> None:
    Scenario() \
        .given(settings := _some_settings()) \
        .when(lambda: settings.why_it_leaves_a_service_out((DONT_CARE_SERVICE,))) \
        .then(the_answer_was(None))


@pytest.mark.unit
@pytest.mark.parametrize("cache_urls", [
    pytest.param((ServiceCache(service=SOME_SERVICE, url=SOME_CACHE_URL),
                  ServiceCache(service=SOME_SERVICE, url=DONT_CARE_URL)), id="one-service-twice"),
    pytest.param((ServiceCache(service=SOME_SERVICE, url=SOME_CACHE_URL),
                  ServiceCache(service=SOME_OTHER_SERVICE, url=SOME_CACHE_URL)),
                 id="one-address-for-two-services"),
    pytest.param((ServiceCache(service=SOME_SERVICE, url=SOME_CACHE_URL),
                  ServiceCache(service=SOME_OTHER_SERVICE, url="redis://cache.invalid:6379/")),
                 id="a-slash-after-it"),
    pytest.param((ServiceCache(service=SOME_SERVICE, url=SOME_CACHE_URL),
                  ServiceCache(service=SOME_OTHER_SERVICE, url="redis://CACHE.invalid:6379")),
                 id="its-host-in-capitals"),
    pytest.param((ServiceCache(service=SOME_SERVICE, url=SOME_CACHE_URL),
                  ServiceCache(service=SOME_OTHER_SERVICE, url="redis://cache.invalid")),
                 id="its-port-left-out"),
    pytest.param((ServiceCache(service=SOME_SERVICE, url=SOME_CACHE_URL),
                  ServiceCache(service=SOME_OTHER_SERVICE, url="redis://?host=CACHE.invalid")),
                 id="its-host-in-the-query-in-capitals"),
    pytest.param((ServiceCache(service=SOME_SERVICE, url=SOME_CACHE_URL),
                  ServiceCache(service=SOME_OTHER_SERVICE, url="redis://cache.invalid:6379/0")),
                 id="its-database-in-the-path"),
    pytest.param((ServiceCache(service=SOME_SERVICE, url=SOME_CACHE_URL),
                  ServiceCache(service=SOME_OTHER_SERVICE, url="redis://cache.invalid:6379?db=0")),
                 id="its-database-in-the-query"),
    pytest.param((ServiceCache(service=SOME_SERVICE, url=SOME_CACHE_URL),
                  ServiceCache(service=SOME_OTHER_SERVICE, url="redis://kuki:buki@cache.invalid:6379")),
                 id="another-user-of-it"),
    pytest.param((ServiceCache(service=SOME_SERVICE, url=SOME_CACHE_URL),
                  ServiceCache(service=SOME_OTHER_SERVICE, url="rediss://cache.invalid:6379")),
                 id="over-tls")
])
def test_caches_that_tell_no_key_s_service_are_refused(
    cache_urls: tuple[ServiceCache, ...]
) -> None:
    Scenario() \
        .given(cache_urls) \
        .when(attempting(lambda: as_handed(RedisSettings)(cache_urls=cache_urls))) \
        .then(all_of(
            an_error_was_raised(ValueError),
            the_error_mentioned(f"[{SOME_SERVICE}]")
        ))


@pytest.mark.unit
@pytest.mark.parametrize("another_address", [
    pytest.param("redis://other-cache.invalid:6379", id="another-host"),
    pytest.param("redis://cache.invalid:6380", id="another-port"),
    pytest.param("redis://cache.invalid:6379/1", id="another-database-in-the-path"),
    pytest.param("redis://cache.invalid:6379?db=1", id="another-database-in-the-query"),
    pytest.param("rediss://other-cache.invalid:6379", id="another-host-over-tls"),
    pytest.param("unix:///run/cache.sock", id="a-socket")
])
def test_a_database_of_its_own_for_each_service_is_accepted(another_address: str) -> None:
    Scenario() \
        .given(cache_urls := (
            ServiceCache(service=SOME_SERVICE, url=SOME_CACHE_URL),
            ServiceCache(service=SOME_OTHER_SERVICE, url=another_address)
        )) \
        .when(lambda: as_handed(RedisSettings)(cache_urls=cache_urls).cache_urls) \
        .then(the_answer_was(cache_urls))


@pytest.mark.unit
def test_an_address_naming_no_host_is_the_local_one() -> None:
    Scenario() \
        .given(cache_urls := (
            ServiceCache(service=SOME_SERVICE, url="redis://localhost:6379"),
            ServiceCache(service=SOME_OTHER_SERVICE, url="redis://")
        )) \
        .when(attempting(lambda: as_handed(RedisSettings)(cache_urls=cache_urls))) \
        .then(an_error_was_raised(ValueError))


@pytest.mark.unit
@pytest.mark.parametrize(("one_address", "another_address"), [
    pytest.param("unix:///run/cache.sock", "unix:///run/other-cache.sock", id="sockets"),
    pytest.param("redis://cache.invalid?db=kuki", "redis://cache.invalid?db=buki",
                 id="ones-the-client-cannot-read")
])
def test_two_addresses_at_no_port_are_two_databases(one_address: str,
                                                    another_address: str) -> None:
    Scenario() \
        .given(cache_urls := (
            ServiceCache(service=SOME_SERVICE, url=one_address),
            ServiceCache(service=SOME_OTHER_SERVICE, url=another_address)
        )) \
        .when(lambda: as_handed(RedisSettings)(cache_urls=cache_urls).cache_urls) \
        .then(the_answer_was(cache_urls))


@pytest.mark.unit
@pytest.mark.parametrize("a_place", [
    pytest.param("cache.invalid:6379", id="one-the-client-reads"),
    pytest.param("cache.invalid?db=kuki", id="one-the-client-cannot-read")
])
def test_an_address_two_services_share_is_refused_without_being_said(a_place: str) -> None:
    # An address may carry its password, and what refuses a start is printed.
    some_password = "kuki-password"
    one_address = f"redis://:{some_password}@{a_place}"

    Scenario() \
        .given(cache_urls := tuple(ServiceCache(service=service, url=one_address)
                                   for service in (SOME_SERVICE, SOME_OTHER_SERVICE))) \
        .when(attempting(lambda: as_handed(RedisSettings)(cache_urls=cache_urls))) \
        .then(_it_never_says(some_password))


@pytest.mark.unit
@pytest.mark.parametrize("scheme", ["http", "reddis"])
def test_an_address_the_client_does_not_dial_is_refused_without_being_said(scheme: str) -> None:
    some_password = "kuki-password"

    Scenario() \
        .given(an_address := f"{scheme}://:{some_password}@cache.invalid:6379") \
        .when(attempting(lambda: as_handed(RedisSettings)(cache_url=an_address))) \
        .then(all_of(
            an_error_was_raised(ValueError),
            the_error_mentioned("cache_url"),
            the_error_mentioned("redis://host:port"),
            the_logged_error_left_out(some_password)
        ))


@pytest.mark.unit
def test_an_unconfigured_store_is_the_demos() -> None:
    # Spelled out, because a default derived from the declaration would agree
    # with it whatever it said. Read off the declared default rather than off
    # a `RedisSettings()`, which would read the developer's own environment.
    # The port the demo's cache is published on, which is not the address the
    # shop dials it at.
    the_demos_cache = "redis://localhost:6379"

    Scenario() \
        .when(lambda: RedisSettings.model_construct().model_dump()) \
        .then(the_answer_was({"cache_url": the_demos_cache, "cache_urls": ()}))


def _some_settings(cache_url: str = SOME_CACHE_URL) -> RedisSettings:
    return as_handed(RedisSettings)(cache_url=cache_url)


def _declaring(*services: str) -> RedisSettings:
    """Settings with a cache of its own for each of `services`."""
    return as_handed(RedisSettings)(cache_urls=tuple(
        ServiceCache(service=service, url=f"redis://{service}.invalid:6379")
        for service in services
    ))


def _a_redis_reached_through(client: StoreClient) -> RedisStore:
    """A store whose every connection is `client`."""
    return RedisStore(_some_settings(), connect=lambda dont_care_url: client)


def _a_store_client() -> Any:
    """A store's client, answering every ping. `Any` because what a test needs
    back is both the client and the record of how it was called, and the
    protocol describes only the first."""
    return create_autospec(StoreClient, instance=True)


def _a_client_that_cannot_be_built(dont_care_url: str) -> StoreClient:
    """What Redis's client does with an address in a scheme it does not know."""
    raise ValueError("Redis URL must specify one of the following schemes")


def _nothing_was_unlinked(client: Any) -> Assertion[object]:
    def assertion(dont_care: object) -> bool:
        if client.unlink.called:
            raise AssertionError(
                f"Expected nothing to be discarded from a store that did not answer, "
                f"and it was asked {client.unlink.call_args_list}."
            )

        return True

    return assertion


def _it_was_closed(client: Any) -> Assertion[object]:
    def assertion(dont_care: object) -> bool:
        if client.close.call_count != 1:
            raise AssertionError(
                f"Expected the client closed once, and it was closed "
                f"{client.close.call_count} times."
            )

        return True

    return assertion


def _it_was_never_dialled(connect: Any) -> Assertion[object]:
    def assertion(dont_care: object) -> bool:
        if connect.called:
            raise AssertionError(
                f"Expected a discard of nothing never to dial the store, and it was "
                f"dialled {connect.call_args_list}."
            )

        return True

    return assertion


def _it_unlinked_once(client: Any, keys: tuple[str, ...]) -> Assertion[object]:
    def assertion(dont_care: object) -> bool:
        asked = [each.args for each in client.unlink.call_args_list]

        if asked != [keys]:
            raise AssertionError(
                f"Expected one unlink naming {keys} in that order, and the client "
                f"was asked {asked}."
            )

        return True

    return assertion


def _it_was_dialled_at(connect: Any, expected: str) -> Assertion[object]:
    def assertion(dont_care: object) -> bool:
        dialled = [each.args for each in connect.call_args_list]

        if dialled != [(expected,)]:
            raise AssertionError(
                f"Expected the store dialled once at [{expected}], and it was "
                f"dialled {dialled}."
            )

        return True

    return assertion


def _its_endpoint_is(store: RedisStore, expected: str) -> Assertion[object]:
    def assertion(dont_care: object) -> bool:
        endpoint = store.endpoint_of(SOME_SERVICE)

        if endpoint != expected:
            raise AssertionError(
                f"Expected the store's endpoint to be said as [{expected}], and it is "
                f"[{endpoint}]."
            )

        return True

    return assertion


def _it_carries_exactly(fields: set[str]) -> Assertion[set[str]]:
    def assertion(carried: set[str]) -> bool:
        if carried != fields:
            raise AssertionError(
                f"Expected the settings to carry exactly {sorted(fields)}, and they "
                f"carry {sorted(carried)}."
            )

        return True

    return assertion


def _settings_read_from(env_file: Path) -> RedisSettings:
    """The store's settings as read from `env_file` alone - everything else
    inherited, and nothing from the environment the suite runs in."""
    class ReadFromThatFile(RedisSettings):
        model_config = SettingsConfigDict(env_file=env_file)

        @classmethod
        @override
        def settings_customise_sources(cls,
                                       settings_cls: type[BaseSettings],
                                       init_settings: PydanticBaseSettingsSource,
                                       env_settings: PydanticBaseSettingsSource,
                                       dotenv_settings: PydanticBaseSettingsSource,
                                       file_secret_settings: PydanticBaseSettingsSource
                                       ) -> tuple[PydanticBaseSettingsSource, ...]:
            """What is handed over and what the file says, and never the
            process's own environment, which would outrank the file."""
            return init_settings, dotenv_settings

    return ReadFromThatFile()


def _it_never_says(secret: str) -> Assertion[Exception | None]:
    def assertion(error: Exception | None) -> bool:
        if error is None or secret in str(error):
            raise AssertionError(f"Expected a refusal that keeps the address to itself, got "
                                 f"[{error}].")

        return True

    return assertion


def _it_says(expected: str) -> Assertion[str | None]:
    def assertion(said: str | None) -> bool:
        if said is None or expected not in said:
            raise AssertionError(f"Expected [{expected}] said, got [{said}].")

        return True

    return assertion
