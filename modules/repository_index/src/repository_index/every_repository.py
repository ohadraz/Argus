"""One pass over every repository a deployment declares (spec §11.5).

A pass over one is `catching_up`'s, handed what is on record, where the branch
is and what building means. Here each declared repository is given those: its own
recipe's mark, its own store, and the code host asked about it.

Over the entries as they were declared, and not over the repositories' names. A
repository can hold several services, each in directories of its own, and each is
an index of its own - a collection and a mark - while the commit the repository is
at is one, on the repository's row. Gone over by name, all but one of them would
never be built.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence

from code_host import CodeHostReads
from core.embedding import Embedder, Fits
from core.vector_store import VectorIndex
from postgres import Connections
from target_repository import TargetRepository

from repository_index import records
from repository_index.building import IndexSettings, index_repository
from repository_index.catching_up import catch_up

logger = logging.getLogger(__name__)


def catch_up_every(repositories: Sequence[TargetRepository],
                   *,
                   settings: IndexSettings,
                   stores: Mapping[TargetRepository, VectorIndex],
                   connections: Connections,
                   code: CodeHostReads,
                   embed: Embedder,
                   fits: Fits,
                   out_of_reach: tuple[type[Exception], ...]) -> None:
    """Brings the index of each of `repositories` up to what is deployed, and
    then raises what one of them failed with, if any did.

    One that fails does not stop the others in this pass: a repository whose access
    was withdrawn does not keep one declared after it from being brought up to
    date. It is raised all the same, and whoever repeats the pass counts it: where
    nothing mends it the process ends, and once it is no longer restarted no index
    is brought up to date, the others' included.

    Each failure is said as it happens, with the repository it is of, since only
    one can be raised: an outage as a warning, and what no wait mends as an error.

    `out_of_reach` names the failures that a wait mends, as whoever repeats the pass
    counts them. A failure of any other kind is the one raised where both happened:
    raised in its place, an outage would be waited out on every pass, and what no
    wait mends would never be counted. The first of its kind, either way.

    `stores` holds each repository's collection (`IndexSettings.opened_for_each`).
    """
    failures: list[Exception] = []

    for repository in repositories:
        try:
            _catch_up_on(repository, settings, stores[repository], connections, code,
                         embed, fits)
        except Exception as failure:
            level = logging.WARNING if isinstance(failure, out_of_reach) else logging.ERROR
            logger.log(level, "repository not caught up", exc_info=True,
                       extra={"repository": repository.name,
                              "source_paths": repository.source_paths})
            failures.append(failure)

    lasting = [failure for failure in failures if not isinstance(failure, out_of_reach)]

    if failures:
        raise (lasting or failures)[0]


def _catch_up_on(repository: TargetRepository,
                 settings: IndexSettings,
                 store: VectorIndex,
                 connections: Connections,
                 code: CodeHostReads,
                 embed: Embedder,
                 fits: Fits) -> None:
    """One repository's pass, on a connection of its own.

    Per pass rather than held for the life of the loop: most passes find nothing to
    do and end in seconds, and a connection kept open between them is one the pool
    cannot give to anybody else while the process sleeps. And per repository, so a
    connection that broke under one is not the next one's failure too.
    """
    built_with = settings.recipe(repository)

    with connections() as work:
        catch_up(
            deployed_branch=repository.deployed_branch,
            # A lambda rather than a `partial`: mypy checks the call a lambda makes,
            # and says nothing of a `partial` that leaves an argument out.
            recorded=lambda: records.get(work, repository=repository.name,
                                         built_with=built_with),
            head_of=lambda branch: code.head_of(branch, repository=repository.name),
            changed_between=lambda base, head: code.paths_changed_between(
                base, head, repository=repository.name
            ),
            index=lambda sha, paths: index_repository(
                sha,
                settings=settings,
                repository=repository,
                work=work,
                store=store,
                embed=embed,
                fits=fits,
                code=code,
                paths=paths
            )
        )
