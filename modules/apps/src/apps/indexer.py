"""The index catch-up's root: what keeps the repository index at the deployed
commit (spec §11.5).

`python -m apps.indexer`, and `--once` for the pass a stack makes before its
services start. What a pass decides is `repository_index.catching_up`'s; this
decides what it runs against - the code host, the store's writing side, the
pool and the embedder - and starts the loop.
"""

from __future__ import annotations

import logging
from argparse import ArgumentParser
from typing import Final

from code_host.github import GitHubReads, GitHubReadSettings
from core import TelemetrySettings, the_clock
from embedding_fastembed import a_fit_check, an_embedder
from postgres import DatabaseSettings, open_pool
from repository_index import IndexSettings, catch_up, catch_up_forever, index_repository
from repository_index.records import get
from target_repository import RepositorySettings
from telemetry import start_telemetry
from telemetry.langfuse import LangfuseSettings, to_langfuse
from vector_store_qdrant import QdrantSettings
from vector_store_qdrant.indexing import the_index_at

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
    place that knows a pool exists, that Qdrant has an address, or that the
    embedder loads a model. A `main` rather than module-level code, so that
    importing this module starts nothing.

    The schema is checked before the first pass. A process that indexed a
    repository and then found no table to record the commit in would have
    spent the whole build and left the index looking as though it had never
    run.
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
                         also=to_langfuse(LangfuseSettings())):
        # Before a pool, a store or a model. A deployment searching by grep
        # alone has no reader for any of this, and an index built for nobody
        # costs a repository download and an ONNX runtime to sit unread.
        # It exits rather than building one nobody can search: the read tier
        # registers no tool for it, so every passage embedded here would be
        # embedded for no caller.
        if not repository_settings.searches_by_meaning:
            logger.info("no index kept", extra={"code_search": repository_settings.code_search})

            return

        # The code host's adapter, built here and nowhere else in this process
        # and handed on as its reads port - the read credential alone, since
        # building an index changes a repository in no way.
        code = GitHubReads(GitHubReadSettings())
        repository = code.repository

        # The store's adapter likewise, handed on as the port: a pass writes
        # through a `VectorIndex`, and the vendor is this line's alone. The
        # collection is this recipe's (`repository_index.recipe`), and so is
        # the mark a pass reads and writes. The model it embeds with is the one
        # the read server embeds a question with, which is what makes the two
        # comparable - and the read server names the collection by the same
        # recipe, so it searches this one.
        with (
            the_index_at(QdrantSettings().qdrant_url,
                         index_settings.collection(service_source_paths)) as store,
            open_pool(DatabaseSettings(), holding=None) as pool
        ):
            # The vectors and the window a passage is cut to fit, from the one
            # setting and so the one model - the adapter caches it by name, so
            # the two cannot come from two models.
            embed = an_embedder(index_settings.repository_index_embedding_model)
            fits = a_fit_check(index_settings.repository_index_embedding_model)

            def pass_over() -> str | None:
                """One pass, with a connection of its own.

                Per pass rather than held for the life of the loop: most passes
                find nothing to do and end in seconds, and a connection kept
                open between them is one the pool cannot give to anybody else
                while this process sleeps.
                """
                built_with = index_settings.recipe(service_source_paths)

                with pool.connection() as work:
                    return catch_up(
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

            logger.info("index catch-up started", extra={"repository": repository, "once": once})

            if once:
                pass_over()
            else:
                catch_up_forever(
                    index_settings.repository_index_interval_seconds, pass_over
                )


if __name__ == "__main__":
    main()
