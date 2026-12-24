"""The index catch-up's root: what keeps the repository index at the deployed
commit (spec §11.5).

`python -m apps.indexer`, and `--once` for the pass a stack makes before its
services start. What a pass decides is `repository_index.catching_up`'s; this
decides what it runs against - the code host, the store's writing side, the
pool and the embedder - and starts the loop.
"""

from __future__ import annotations

import logging
import time
from argparse import ArgumentParser
from collections.abc import Callable
from typing import Final, NoReturn

from background_loop import once_it_answers, pass_forever
from code_host import RepositoryUnavailable
from core import TelemetrySettings, the_clock
from core.vector_store import VectorStoreUnavailable, VectorStoreUnreachable
from postgres import DatabaseSettings, Pool, StoreUnavailable, open_pool
from repository_index import IndexSettings, catch_up, index_repository
from repository_index.records import get
from target_repository import RepositorySettings
from telemetry import start_telemetry

from apps.adapters.code_host import CodeHostReadSettings, the_code_host_read
from apps.adapters.embedding import (
    ModelNotFetched,
    load_the_model,
    the_embedder_for,
    the_fit_check_for,
)
from apps.adapters.trace_backend import TraceBackendSettings, to_the_trace_backend
from apps.adapters.vector_index import VectorStoreSettings, the_index_of

logger = logging.getLogger(__name__)

# What this process is called in its telemetry, and the directory its runs are
# written under.
_SERVICE: Final = "argus-index"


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
    service_source_paths = repository_settings.service_source_paths

    # Started before anything is decided, so that a process which decides to do
    # nothing says so in this run's logs as well as on the console.
    with start_telemetry(TelemetrySettings(), _SERVICE,
                         also=to_the_trace_backend(TraceBackendSettings())):
        # Before a pool, a store or a model. A deployment searching by grep
        # alone has no reader for any of this, and an index built for nobody
        # costs a repository download and an ONNX runtime to sit unread.
        # It exits rather than building one nobody can search: the read tier
        # registers no tool for it, so every passage embedded here would be
        # embedded for no caller.
        if not repository_settings.searches_by_meaning:
            logger.info("no index kept", extra={"code_search": repository_settings.code_search})

            return

        # The code host's reading side, built here and nowhere else in this
        # process - under the read credential alone, since building an index
        # changes a repository in no way.
        code = the_code_host_read(CodeHostReadSettings())
        repository = code.repository
        database = DatabaseSettings()
        model = index_settings.repository_index_embedding_model
        pause = index_settings.repository_index_interval_seconds

        # The store's writing side likewise: a pass writes through a
        # `VectorIndex`. The collection is this recipe's (`repository_index.recipe`), and so is
        # the mark a pass reads and writes. The model it embeds with is the one
        # the read server embeds a question with, which is what makes the two
        # comparable - and the read server names the collection by the same
        # recipe, so it searches this one.
        with (
            the_index_of(VectorStoreSettings(),
                         collection=index_settings.collection(service_source_paths)) as store,
            the_pool_to_start_with(lambda: open_pool(database, holding=None),
                                   once=once, pause=pause) as pool
        ):
            # The vectors and the window a passage is cut to fit, from the one
            # setting and so the one model - the adapter caches it by name, so
            # the two cannot come from two models.
            embed = the_embedder_for(model)
            fits = the_fit_check_for(model)

            def catch_up_once() -> bool:
                """One pass, with a connection of its own.

                Per pass rather than held for the life of the loop: most passes
                find nothing to do and end in seconds, and a connection kept
                open between them is one the pool cannot give to anybody else
                while this process sleeps.

                Never says to look again at once: a pass that caught up has left
                nothing behind it.
                """
                built_with = index_settings.recipe(service_source_paths)

                with pool.connection() as work:
                    catch_up(
                        deployed_branch=repository_settings.deployed_branch,
                        # A lambda rather than a `partial`: mypy checks the call a
                        # lambda makes, and says nothing of a `partial` that leaves
                        # an argument out.
                        recorded=lambda: get(work, repository=repository, built_with=built_with),
                        head_of=code.head_of,
                        changed_between=code.paths_changed_between,
                        index=lambda sha, paths: index_repository(
                            sha,
                            settings=index_settings,
                            service_source_paths=service_source_paths,
                            work=work,
                            store=store,
                            embed=embed,
                            fits=fits,
                            code=code,
                            paths=paths
                        )
                    )

                return False

            logger.info("index catch-up started", extra={"repository": repository, "once": once})

            if once:
                catch_up_once()

                return

            # Before the first pass and not by it, so that no pass can fail of it.
            the_model_once_it_loads(lambda: load_the_model(model), pause=pause)
            keep_catching_up(catch_up_once, pause=pause)


def the_pool_to_start_with(opens: Callable[[], Pool],
                           *,
                           once: bool,
                           pause: float,
                           sleep: Callable[[float], None] = time.sleep) -> Pool:
    """The process's pool, asked of `opens` again every `pause` seconds while the
    database is out of reach. Nothing else is waited for: a database with no
    schema ends the process as it starts. And a process making its one pass,
    `once`, asks one time and fails with what it was told."""
    if once:
        return opens()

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


def keep_catching_up(pass_once: Callable[[], bool],
                     *,
                     pause: float,
                     sleep: Callable[[float], None] = time.sleep) -> NoReturn:
    """Catches up for as long as the process lives, on a timer rather than when
    told: a push only ever shortens the wait. The database, the vector store and
    the code host out of reach are waited out, and nothing else is: a credential
    the host refuses is refused on every pass."""
    pass_forever(pass_once, called="catching up", pause=pause,
                 transient=(StoreUnavailable, VectorStoreUnavailable, VectorStoreUnreachable,
                            RepositoryUnavailable),
                 sleep=sleep)


if __name__ == "__main__":
    main()
