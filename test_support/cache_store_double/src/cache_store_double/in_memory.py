"""The cache store's port, answered from memory.

Built from a `CacheState`, and changed by what it is asked to discard.
Everything it says is what the port promises and the port's suite pins over both
adapters: where it is dialled; how many of the named keys it held, a key named
twice counted once; the named keys gone and every other left; naming nothing
none gone; and a store nothing reaches `CacheStoreUnavailable`, with nothing gone.
Where the seed gives each service a cache of its own, a service is answered from its
own and no other, and one the seed does not name is `CacheStoreUnavailable` too.

A discard failing once it was on its way is the Redis adapter's wire suite's:
nothing in memory fails part way.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from cache_store import CacheStoreUnavailable

from cache_store_double.state import CacheState


class InMemoryCache:
    """A cache store held in memory: `CacheStore`.

    `unreachable` builds a store nothing reaches: every discard naming anything
    is `CacheStoreUnavailable`, and nothing goes.

    `held_for` is the keys still there, for a suite to read back.

    Refuses, as it is built, a key one cache holds twice - a store holds one entry
    under a key.
    """

    def __init__(self, state: CacheState, *, unreachable: bool = False) -> None:
        for keys in (state.keys, *(cache.keys for cache in state.of_services)):
            if len(set(keys)) != len(keys):
                raise ValueError(f"a key is held twice among {keys}")

        self._everybody_s = _Cache(state.endpoint, list(state.keys))
        self._of_services = {cache.service: _Cache(cache.endpoint, list(cache.keys))
                             for cache in state.of_services}
        self._unreachable = unreachable

    def endpoint_of(self, service: str, /) -> str:
        return self._cache_of(service).endpoint

    def held_for(self, service: str) -> tuple[str, ...]:
        """The keys still in `service`'s cache, in the order they were held."""
        return tuple(self._cache_of(service).held)

    def discard(self, service: str, keys: Sequence[str], /) -> int:
        """Removes `keys` from `service`'s cache, answering how many of them it held."""
        if not keys:
            return 0

        cache = self._cache_of(service)

        if self._unreachable:
            raise CacheStoreUnavailable(f"nothing answered at [{cache.endpoint}]")

        named = set(keys)
        gone = [key for key in cache.held if key in named]
        cache.held = [key for key in cache.held if key not in named]

        return len(gone)

    def _cache_of(self, service: str) -> _Cache:
        if not self._of_services:
            return self._everybody_s

        if service not in self._of_services:
            raise CacheStoreUnavailable(f"no cache is said to be [{service}]'s")

        return self._of_services[service]


@dataclass
class _Cache:
    """One cache as it stands: where it is, and what is still in it."""

    endpoint: str
    held: list[str]
