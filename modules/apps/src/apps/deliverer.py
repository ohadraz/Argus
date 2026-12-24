"""The deliverer's root: what carries filed records into long-term memory.

`python -m apps.deliverer`. What a pass does is `incident_memory.delivering`'s;
this decides what it runs against - the pool, the store's writing side, the
embedder - and starts the loop.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Final, NoReturn

from background_loop import once_it_answers, pass_forever
from core import TelemetrySettings, new_id, the_clock
from core.embedding import collection_for
from core.vector_store import VectorStoreUnavailable, VectorStoreUnreachable
from incident_memory import IncidentMemorySettings
from incident_memory.delivering import deliver_on
from incident_memory.keeping import kept_in
from postgres import DatabaseSettings, Pool, StoreUnavailable, open_pool
from telemetry import start_telemetry

from apps.adapters.embedding import ModelNotFetched, load_the_model, the_embedder_for
from apps.adapters.trace_backend import TraceBackendSettings, to_the_trace_backend
from apps.adapters.vector_index import VectorStoreSettings, the_index_of

logger = logging.getLogger(__name__)

# What this process is called in its telemetry, and the directory its runs are
# written under.
_SERVICE: Final = "argus-memory"


def main() -> None:
    """The process: a pool, a store, a model, then deliver until killed.

    Everything this process needs is built here and nowhere else. A `main`
    rather than module-level code, so that importing this module starts
    nothing.

    Nothing at all where this deployment keeps no memory. The walks still file
    their records, so switching memory on later delivers every incident filed
    while it was off - and until then, an embedding model loaded to deliver
    nothing would be loaded for nobody.

    The pool is not fenced: this process walks no run, so the fence lets it
    mark rows as every process but a worker writes. Opening it checks the
    schema before the first pass, as it does for every process here.

    An identity of its own, minted as it starts, is what it parks a record it
    cannot read under: a deliverer started later - by the release that may hold
    the step that record needed - has another, and tries it again.

    A database out of reach, and a model that could not be downloaded, are waited
    for. The model is loaded here and not by the first record, so that no pass
    can fail of it.
    """

    the_clock()
    delivery = IncidentMemorySettings()

    with start_telemetry(TelemetrySettings(), _SERVICE,
                         also=to_the_trace_backend(TraceBackendSettings())):
        if not delivery.incident_memory_enabled:
            logger.info("incident memory disabled")

            return

        database = DatabaseSettings()
        model = delivery.incident_memory_embedding_model
        pause = delivery.incident_memory_delivery_interval_seconds

        with (
            the_pool_once_it_opens(lambda: open_pool(database, holding=None),
                                   pause=pause) as pool,
            # The store's writing side, opened here and nowhere else in this
            # process: what `keeping` writes through is a `VectorIndex`.
            # The collection the model builds, so the vectors kept there are
            # only ever this model's (`core.embedding.collection_for`).
            the_index_of(VectorStoreSettings(),
                         collection=collection_for(delivery.incident_memory_collection,
                                                   model)) as store
        ):
            the_model_once_it_loads(lambda: load_the_model(model), pause=pause)

            keep = kept_in(store, the_embedder_for(model))
            deliverer = new_id()

            def deliver_a_batch() -> bool:
                """One pass, on a connection of its own for the whole of it -
                which is what the delivery's lock is held on.

                Never says to look again at once: a backlog is delivered a batch
                an interval, since no walk waits on it.
                """
                with pool.connection() as work:
                    deliver_on(work, keep, deliverer=deliverer, embedded_with=model)

                return False

            logger.info("delivery started")
            keep_delivering(deliver_a_batch, pause=pause)


def the_pool_once_it_opens(opens: Callable[[], Pool],
                           *,
                           pause: float,
                           sleep: Callable[[float], None] = time.sleep) -> Pool:
    """The process's pool, asked of `opens` again every `pause` seconds while the
    database is out of reach. Nothing else is waited for: a database with no
    schema ends the process as it starts."""
    return once_it_answers(opens, called="opening the database", pause=pause,
                           transient=(StoreUnavailable,), sleep=sleep)


def the_model_once_it_loads(loads: Callable[[], None],
                            *,
                            pause: float,
                            sleep: Callable[[float], None] = time.sleep) -> None:
    """Has the model ready, asked of `loads` again every `pause` seconds while it
    cannot be downloaded. Nothing else is waited for: a name no model has ends
    the process as it starts."""
    once_it_answers(loads, called="loading the embedding model", pause=pause,
                    transient=(ModelNotFetched,), sleep=sleep)


def keep_delivering(pass_once: Callable[[], bool],
                    *,
                    pause: float,
                    sleep: Callable[[float], None] = time.sleep) -> NoReturn:
    """Delivers for as long as the process lives. The database and the vector
    store out of reach are waited out, and nothing else is: an answer of the
    store's that nothing here can read is the same one on every pass."""
    pass_forever(pass_once, called="delivering", pause=pause,
                 transient=(StoreUnavailable, VectorStoreUnavailable, VectorStoreUnreachable),
                 sleep=sleep)


if __name__ == "__main__":
    main()
