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
from typing import Any, Final, Protocol

from core import AdapterSettings, said_in_its_words, said_with_its_type
from redis.exceptions import RedisError

from cache_store.port import CacheStoreUnavailable, DiscardUnaccounted

logger = logging.getLogger(__name__)

# How long to wait for a store that may not be there. Short on purpose: losing a
# cache is a slowdown by design, and a connect attempt that hangs for seconds
# turns it into a timeout - which is the shop's own reason for a short one, and
# the same reason here, since an action that cannot reach the store should say so
# while the walk still has time to try something else.
CONNECT_TIMEOUT_SECONDS: Final = 0.25


class RedisSettings(AdapterSettings):
    """Where the cache is, and nothing else.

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
    cache_url: str = "redis://localhost:6379"

    def why_it_tells_no_services_apart(self, services: Sequence[str]) -> str:
        """Why this source takes several services for one, as whoever is refused a
        start by it is told. Said whatever the address and whichever `services`
        there are: a key names no service."""
        return "the cache at CACHE_URL is one for every service"


class StoreClient(Protocol):
    """The three things `RedisStore` asks of a store's client - a `Protocol` so
    a test can stand one in with `create_autospec`."""

    def ping(self) -> Any: ...

    def unlink(self, *names: str) -> Any: ...

    def close(self) -> None: ...


def a_redis_at(cache_url: str) -> StoreClient:
    """A client for the Redis at `cache_url`, and the only code in Argus that
    imports a store's client.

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

    Holds where the store is and how a client is made for it, and no
    connection: one is made per call, for the reason the port gives. Built
    where the write server is wired, and handed on typed as `CacheStore`.
    `connect` is where a test puts the store.
    """

    def __init__(self,
                 settings: RedisSettings,
                 connect: Callable[[str], StoreClient] = a_redis_at) -> None:
        self._cache_url = settings.cache_url
        self._connect = connect

    @property
    def endpoint(self) -> str:
        """The address the store is dialled at, as the deployment configured it."""
        return self._cache_url

    def discard(self, keys: Sequence[str], /) -> int:
        """Removes `keys` from the Redis at `endpoint`, answering how many went.

        Naming nothing dials nothing: Redis refuses an `UNLINK` of no keys, and
        that refusal, arriving after the store was asked, would read as a store
        lost with the discard on its way.
        """
        if not keys:
            return 0

        # An address the client cannot be built from was never dialled, so nothing
        # was asked of the store.
        try:
            client = self._connect(self._cache_url)
        except (RedisError, ValueError) as error:
            raise CacheStoreUnavailable(said_in_its_words(error)) from error

        # Asked before the discard, so a store that is not there is told apart
        # from one that went once the discard was on its way - after which the
        # entries may well be gone.
        try:
            client.ping()
        except (RedisError, OSError, ValueError) as error:
            # `ValueError` too: a host no name can be spelled as - an empty
            # label, or one over 63 characters - fails to encode only as the
            # client first dials it, which is here.
            _let_go(client)
            raise CacheStoreUnavailable(said_in_its_words(error)) from error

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
