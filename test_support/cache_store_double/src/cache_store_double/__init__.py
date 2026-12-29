"""The cache store, held in memory: a double of the port, for suites.

A second adapter of `cache_store.CacheStore`, and never one a process runs: an
entry discarded in memory would have Argus report a cache put right that still
serves the wrong figure, so it lives where nothing that ships can install it. It
is held to the port by the port's own suite, which runs it beside the Redis
adapter, against a Redis brought up for the suite, over one seed.

`CacheState` is the seed - where the store is dialled and the keys it holds, or an
`AServicesCache` of each service's own - and `InMemoryCache` answers the port from
it, its `held_for` the keys still there.
"""

from __future__ import annotations

from cache_store_double.in_memory import InMemoryCache
from cache_store_double.state import AServicesCache, CacheState

__all__ = [
    "AServicesCache",
    "CacheState",
    "InMemoryCache"
]
