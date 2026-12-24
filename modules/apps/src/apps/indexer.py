"""The index catch-up's root: what keeps the repository index at the deployed
commit (spec §11.5).

`python -m apps.indexer`, and `--once` for the pass a stack makes before its
services start. What a pass decides is `repository_index`'s; this decides what it
runs against - the repositories, the code host, the store's writing side, the
pool and the embedder - and starts the loop.
"""

from __future__ import annotations

import logging
import time
from argparse import ArgumentParser
from collections.abc import Callable
from contextlib import ExitStack
from typing import Final, NoReturn

from background_loop import pass_forever
from code_host import RepositoryUnavailable
from core import TelemetrySettings, the_clock
from core.vector_store import VectorStoreUnavailable, VectorStoreUnreachable
from postgres import DatabaseSettings, Pool, StoreUnavailable, open_pool
from repository_index import IndexSettings, catch_up_every
from target_repository import RepositorySettings
from telemetry import start_telemetry

from apps.adapters.code_host import (
    CodeHostReadSettings,
    the_code_host_read,
)
from apps.adapters.embedding import the_embedder_for, the_fit_check_for
from apps.adapters.trace_backend import TraceBackendSettings, to_the_trace_backend
from apps.adapters.vector_index import VectorStoreSettings, the_index_of
from apps.starting.database import once_the_database_answers
from apps.starting.embedding import the_model_once_it_loads

logger = logging.getLogger(__name__)

# What this process is called in its telemetry, and the directory its runs are
# written under.
_SERVICE: Final = "argus-index"

# What this process waits out, however long it lasts: the database, the vector
# store and the code host out of reach. A pass over several repositories asks it
# too, to know which of their failures to raise.
_OUT_OF_REACH: Final = (StoreUnavailable, VectorStoreUnavailable, VectorStoreUnreachable,
                        RepositoryUnavailable)


def main(argv: list[str] | None = None) -> None:
    """The process: a pool, a store, a model, then catch up until killed.

    `--once` makes one pass and exits, which is what a stack runs before the
    services that read the index - in the slot the schema job already
    occupies, and for the same reason: nothing else may be the process that
    has to start first. Without it the first search of a run races the first
    pass, and a suite's answer depends on which won.

    Everything this process needs is built here and nowhere else - the one
    place that knows a pool exists, that the store has an address, or that the
    embedder loads a model. A `main` rather than module-level code, so that
    importing this module starts nothing.

    The schema is checked before the first pass. A process that indexed a
    repository and then found no table to record the commit in would have
    spent the whole build and left the index looking as though it had never
    run.

    A database out of reach, and a model that could not be downloaded, are waited
    for by the process that catches up until killed. The one pass waits for
    nothing: it fails with its failure, and whoever asked for it is told.
    """

    the_clock()
    parser = ArgumentParser(description="Keeps the index describing what is deployed.")
    parser.add_argument(
        "--once",
        action="store_true",
        help="make one pass and exit, rather than catching up until killed"
    )
    once = parser.parse_args(argv).once

    index_settings = IndexSettings()
    repository_settings = RepositorySettings()

    # Started before anything is decided, so that a process which decides to do
    # nothing says so in this run's logs as well as on the console.
    with start_telemetry(TelemetrySettings(), _SERVICE,
                         also=to_the_trace_backend(TraceBackendSettings())):
        # Before a pool, a store or a model, none of which an index nobody
        # keeps has a use for.
        why_none = why_no_index_is_kept(repository_settings)

        if why_none is not None:
            logger.info("no index kept",
                        extra={"why": why_none, "code_search": repository_settings.code_search})

            return

        # The code host's reading side, built here and nowhere else in this
        # process - under the read credential alone, since building an index
        # changes a repository in no way.
        code = the_code_host_read(CodeHostReadSettings())
        repositories = repository_settings.repositories
        database = DatabaseSettings()
        store = VectorStoreSettings()
        model = index_settings.repository_index_embedding_model
        pause = index_settings.repository_index_interval_seconds

        with (
            ExitStack() as held_open,
            the_pool_to_start_with(lambda: open_pool(database, holding=None),
                                   once=once, pause=pause) as pool
        ):
            # The store's writing side likewise, one for each repository's
            # collection: a pass writes through a `VectorIndex`. Each is named for
            # its recipe (`repository_index.recipe`), and so is the mark a pass
            # reads and writes. The model it embeds with is the one the read server
            # embeds a question with, which is what makes the two comparable - and
            # the read server pairs a repository with its collection the same way,
            # so it searches this one.
            stores = index_settings.opened_for_each(
                repositories,
                lambda collection: held_open.enter_context(
                    the_index_of(store, collection=collection)
                )
            )
            # The vectors and the window a passage is cut to fit, from the one
            # setting and so the one model - the adapter caches it by name, so
            # the two cannot come from two models.
            embed = the_embedder_for(model)
            fits = the_fit_check_for(model)

            def catch_up_once() -> bool:
                """One pass, over every repository.

                Never says to look again at once: a pass that caught up has left
                nothing behind it.
                """
                catch_up_every(repositories,
                               settings=index_settings,
                               stores=stores,
                               connections=pool.connection,
                               code=code,
                               embed=embed,
                               fits=fits,
                               out_of_reach=_OUT_OF_REACH)

                return False

            logger.info("index catch-up started",
                        extra={"repositories": [repository.name for repository in repositories],
                               "once": once})

            if once:
                catch_up_once()

                return

            # Before the first pass and not by it, so that no pass can fail of it.
            the_model_once_it_loads(model, pause=pause)
            keep_catching_up(catch_up_once, pause=pause)


def why_no_index_is_kept(settings: RepositorySettings) -> str | None:
    """Why this deployment keeps no index, or `None` where it keeps one.

    A deployment searching by grep alone has no reader for an index: the read tier
    registers no tool for it, so every passage embedded would be embedded for no
    caller, at the cost of a repository download and an ONNX runtime. One that
    declares no repository has nothing to index, and would hold a model in memory to
    go over nothing on every pass, having said it was catching up.
    """
    if not settings.code_search.keeps_an_index:
        return "the code is searched by grep alone"

    if not settings.repositories:
        return "no repository is declared"

    return None


def the_pool_to_start_with(opens: Callable[[], Pool],
                           *,
                           once: bool,
                           pause: float,
                           sleep: Callable[[float], None] = time.sleep) -> Pool:
    """The process's pool, waited for while the database is out of reach. A process
    making its one pass, `once`, asks one time and fails with what it was told."""
    if once:
        return opens()

    return once_the_database_answers(opens, pause=pause, sleep=sleep)


def keep_catching_up(pass_once: Callable[[], bool],
                     *,
                     pause: float,
                     sleep: Callable[[float], None] = time.sleep) -> NoReturn:
    """Catches up for as long as the process lives, on a timer rather than when
    told: a push only ever shortens the wait. The database, the vector store and
    the code host out of reach are waited out, and nothing else is: a credential
    the host refuses is refused on every pass."""
    pass_forever(pass_once, called="catching up", pause=pause, transient=_OUT_OF_REACH,
                 sleep=sleep)


if __name__ == "__main__":
    main()
