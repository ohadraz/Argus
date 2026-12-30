"""The cache store, as a Redis answers for it - and the only module in Argus that
knows its commands, its client or its address.

Spoken to directly, over the protocol the store publishes, because no control
plane offers this write: a platform's built-in resource actions reach a
workload's lifecycle and its size, and none of them reaches what a cache holds.
That is also what a responder doing it by hand would do.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from typing import Annotated, Any, Final, Protocol, Self

from core import (
    AdapterSettings,
    WrittenStr,
    an_address_over,
    said_in_its_words,
    said_with_its_type,
    services_left_out,
    without_a_password,
)
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator
from redis.connection import ConnectionPool
from redis.exceptions import RedisError

from cache_store.port import CacheStoreUnavailable, DiscardUnaccounted

logger = logging.getLogger(__name__)

# How long to wait for a store that may not be there. Short on purpose: losing a
# cache is a slowdown by design, and a connect attempt that hangs for seconds
# turns it into a timeout - which is the shop's own reason for a short one, and
# the same reason here, since an action that cannot reach the store should say so
# while the walk still has time to try something else.
CONNECT_TIMEOUT_SECONDS: Final = 0.25

# Where the client dials what an address leaves out.
DEFAULT_HOST: Final = "localhost"
DEFAULT_PORT: Final = 6379
DEFAULT_DATABASE: Final = 0

# What a setting that holds a cache's address is declared as: any the client dials, and it
# dials its own host where one names none.
CacheAddressStr = Annotated[str, AfterValidator(an_address_over(
    "redis", "rediss", "unix",
    written_as="redis://host:port, rediss://host:port or unix:///path/to/the/socket",
    may_name_no_host=True
))]


class ServiceCache(BaseModel):
    """The address one service's cache answers at.

    No other key is accepted. One misspelled would be ignored, and what it said lost.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    # The service, by the name its alerts call it.
    service: WrittenStr
    url: CacheAddressStr = Field(min_length=1)


class RedisSettings(AdapterSettings):
    """Where each service's cache is, and nothing else.

    `cache_urls` is where each one's is, for a deployment that watches several.
    Empty, `cache_url` is where every service's is. Not empty, nothing is looked for
    at `cache_url`, and a service left out has no cache Argus can ask. Refused as it
    is read: a service declared twice, and one database for two services, however its
    address is written, where a key of one could not be told from the other's. Two host
    names of one server are not seen to be one.

    No credential, for the reason the service register has none: what is in
    here is a figure the account page would have worked out for itself, and a
    store holding a cheaper copy of public arithmetic is not a secret.
    """

    # Where the Target Service's rendered-summary cache answers. The first
    # address Argus holds that is a datastore rather than a control plane: every
    # other write goes through a platform that acts on Argus's behalf, and this
    # one is spoken to directly, in the store's own protocol.
    #
    # The shop holds a different address for the same cache, and that is correct
    # rather than drift. The shop reads its own deployment configuration and
    # dials the cluster service name there; Argus runs beside the environment
    # rather than inside it and reaches the published port, exactly as the shop's
    # own monitoring posts to `host.docker.internal` to reach a host Argus runs
    # on. Two addresses for one cache, because the two parties are in different
    # places.
    cache_url: CacheAddressStr = "redis://localhost:6379"
    cache_urls: tuple[ServiceCache, ...] = ()

    @model_validator(mode="after")
    def _each_service_has_a_cache_of_its_own(self) -> Self:
        declared: set[str] = set()
        whose: dict[tuple[str, ...], str] = {}

        for entry in self.cache_urls:
            if entry.service in declared:
                raise ValueError(f"[{entry.service}] is declared twice, and a service's cache "
                                 f"is at one address")

            database = _the_database_at(entry.url)

            # The address is left unsaid: one may carry a password.
            if database in whose:
                raise ValueError(f"one address is declared for [{whose[database]}] and "
                                 f"[{entry.service}], and nothing would say whose a key in it is")

            declared.add(entry.service)
            whose[database] = entry.service

        return self

    def why_it_tells_no_services_apart(self, services: Sequence[str]) -> str | None:
        """Why this source takes several of `services` for one, as whoever is refused
        a start by it is told, or `None` where each has a cache of its own. A key
        names no service."""
        if not self.cache_urls:
            return "the cache at CACHE_URL is one for every service"

        return self.why_it_leaves_a_service_out(services)

    def why_it_leaves_a_service_out(self, services: Sequence[str]) -> str | None:
        """Which of `services` have no cache Argus can ask, as whoever is refused a
        start by it is told: the ones left out of a list that names others. `None`
        where none is, and where there is no list."""
        left_out = services_left_out(services, [entry.service for entry in self.cache_urls])

        return f"CACHE_URLS declares no cache for {left_out}" if left_out else None


def _the_database_at(url: str) -> tuple[str, ...]:
    """Which database `url` leads the client to, the same for every way of writing it:
    the socket or the host and port, and the database's number. Who signs in, and
    whether over TLS, make it no other database.

    An address the client cannot read is only ever itself. It is refused when it is
    dialled."""
    try:
        read = ConnectionPool.from_url(url).connection_kwargs
        port = int(read.get("port", DEFAULT_PORT))
    except (RedisError, ValueError):
        return (url,)

    return (read.get("path", ""),
            read.get("host", DEFAULT_HOST).casefold(),
            str(port),
            str(read.get("db", DEFAULT_DATABASE)))


class StoreClient(Protocol):
    """The three things `RedisStore` asks of a store's client - a `Protocol` so
    a test can stand one in with `create_autospec`."""

    def ping(self) -> Any: ...

    def unlink(self, *names: str) -> Any: ...

    def close(self) -> None: ...


def a_redis_at(cache_url: str) -> StoreClient:
    """A client for the Redis at `cache_url`, and the only code in Argus that
    makes one.

    `decode_responses` is not asked for, because nothing here reads a value - the
    command answers with an integer and the keys go out as the text they arrived
    as. Nothing is read back either, so there is no reply to decode.

    Not unit-tested, and deliberately: what there would be to assert is that the
    client was built with these arguments, which is this function's body written
    twice. That a real store answers to it is only true or false against a real
    store, and the port's suite (`test_port.py`) asks one.
    """
    from redis import Redis

    return Redis.from_url(cache_url, socket_connect_timeout=CONNECT_TIMEOUT_SECONDS)


class RedisStore:
    """A Redis, behind the port.

    Holds where each service's store is and how a client is made for it, and no
    connection: one is made per call, for the reason the port gives. Built
    where the write server is wired, and handed on typed as `CacheStore`.
    `connect` is where a test puts the store.
    """

    def __init__(self,
                 settings: RedisSettings,
                 connect: Callable[[str], StoreClient] = a_redis_at) -> None:
        self._settings = settings
        self._connect = connect

    def endpoint_of(self, service: str, /) -> str:
        """The address `service`'s store is dialled at, as the deployment configured
        it but for a password it may carry: its own where addresses are declared, and
        the one there is where none is. Raises as `_address_of` does.
        """
        return without_a_password(
            self._address_of(service),
            configured_in="CACHE_URLS" if self._settings.cache_urls else "CACHE_URL"
        )

    def _address_of(self, service: str) -> str:
        """The address to dial `service`'s store at, password and all.

        Raises `CacheStoreUnavailable` for a service left out of the ones declared:
        its keys looked for in another's store would be found gone, or be another's."""
        if not self._settings.cache_urls:
            return self._settings.cache_url

        for entry in self._settings.cache_urls:
            if entry.service == service:
                return entry.url

        raise CacheStoreUnavailable(f"CACHE_URLS declares no cache for [{service}]")

    def discard(self, service: str, keys: Sequence[str], /) -> int:
        """Removes `keys` from the Redis `service`'s cache is in, answering how many
        went.

        Naming nothing dials nothing: Redis refuses an `UNLINK` of no keys, and
        that refusal, arriving after the store was asked, would read as a store
        lost with the discard on its way.
        """
        if not keys:
            return 0

        address = self._address_of(service)

        # An address the client cannot be built from was never dialled, so nothing
        # was asked of the store.
        try:
            client = self._connect(address)
        except (RedisError, ValueError) as error:
            raise CacheStoreUnavailable(said_in_its_words(error)) from error

        # Asked before the discard, so a store that is not there is told apart
        # from one that went once the discard was on its way - after which the
        # entries may well be gone.
        try:
            client.ping()
        except (RedisError, OSError, ValueError, TypeError) as error:
            # Two more of an address, which fail only as the client first dials
            # it, which is here. `ValueError`: a host no name can be spelled as -
            # an empty label, or one over 63 characters - does not encode.
            # `TypeError`: an option in it the client does not know, said with
            # its type, since its words are of a call and not of an address.
            _let_go(client)
            said = (said_with_its_type(error) if isinstance(error, TypeError)
                    else said_in_its_words(error))
            raise CacheStoreUnavailable(said) from error

        # Redis's own way of removing keys without blocking on the memory,
        # and the one place in Argus that asks for it; everything above
        # this module says "discard".
        #
        # `UNLINK` rather than `DEL` because the two differ in who waits.
        # `DEL` frees each key's memory on the connection's own thread, so
        # one call naming many keys blocks the store - and the shop reading
        # that store is the service this is trying to put right. `UNLINK`
        # detaches the keys and reclaims the memory elsewhere, so the call
        # costs the shop nothing it would notice.
        #
        # Everything raised once it is sent is `DiscardUnaccounted`, whatever it
        # is: the entries may have gone, and "may have gone" said of a discard
        # that did nothing over-reports harmlessly, where an error crossing the
        # port raw would say nothing of them at all. The store's failure and the
        # connection's are in words of their own; a reply that is no count fails
        # here, and is said with its type.
        try:
            discarded = int(client.unlink(*keys))
        except Exception as error:
            _let_go(client)
            said = (said_in_its_words(error) if isinstance(error, RedisError | OSError)
                    else said_with_its_type(error))
            raise DiscardUnaccounted(said) from error

        _let_go(client)

        return discarded


def _let_go(client: StoreClient) -> None:
    """Closes `client`, saying so rather than raising where it will not close.

    Never raised: before the discard, the failure being reported is the store's,
    and after it, a count the store answered is known whatever the client does
    next - a close failing then is no reason to report an error instead.
    """
    try:
        client.close()
    except Exception:
        logger.warning("the cache store's client could not be closed", exc_info=True)
