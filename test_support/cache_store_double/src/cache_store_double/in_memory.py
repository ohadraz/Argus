"""The cache store's port, answered from memory.

Built from a `CacheState`, and changed by what it is asked to discard.
Everything it says is what the port promises and the port's suite pins over both
adapters: where it is dialled; how many of the named keys it held, a key named
twice counted once; the named keys gone and every other left; naming nothing
none gone; and a store nothing reaches `CacheStoreUnavailable`, with nothing gone.

A discard failing once it was on its way is the Redis adapter's wire suite's:
nothing in memory fails part way.
"""

from __future__ import annotations

from collections.abc import Sequence

from cache_store import CacheStoreUnavailable

from cache_store_double.state import CacheState


class InMemoryCache:
    """A cache store held in memory: `CacheStore`.

    `unreachable` builds a store nothing reaches: every discard naming anything
    is `CacheStoreUnavailable`, and nothing goes.

    `held` is the keys still there, for a suite to read back.

    Refuses, as it is built, a key held twice - a store holds one entry under a
    key.
    """

    def __init__(self, state: CacheState, *, unreachable: bool = False) -> None:
        if len(set(state.keys)) != len(state.keys):
            raise ValueError(f"a key is held twice among {state.keys}")

        self._endpoint = state.endpoint
        self._held = list(state.keys)
        self._unreachable = unreachable

    @property
    def endpoint(self) -> str:
        return self._endpoint

    @property
    def held(self) -> tuple[str, ...]:
        """The keys still there, in the order they were held."""
        return tuple(self._held)

    def discard(self, keys: Sequence[str], /) -> int:
        """Removes `keys`, answering how many of them it held."""
        if not keys:
            return 0

        if self._unreachable:
            raise CacheStoreUnavailable(f"nothing answered at [{self._endpoint}]")

        named = set(keys)
        gone = [key for key in self._held if key in named]
        self._held = [key for key in self._held if key not in named]

        return len(gone)
