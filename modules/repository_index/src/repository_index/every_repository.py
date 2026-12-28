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
from repository_index.catching_up import catch_up, whose_index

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
    then raises every failure there was, together.

    One that fails does not stop the others: a repository whose access was withdrawn
    does not keep one declared after it from being brought up to date. What it does
    to the pass is for whoever asked for the pass to say, who is handed one failure
    for each repository not caught up. One with nothing to do is not among them.

    Each failure is said as it happens, with the repository it is of, which what is
    raised does not name: as a warning where it is among `out_of_reach`, the failures
    a wait mends, and as an error otherwise.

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
                       extra=whose_index(repository))
            failures.append(failure)

    if failures:
        raise ExceptionGroup("repositories not caught up", failures)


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
        on_record = records.get(work, repository=repository.name, built_with=built_with)

        catch_up(
            repository,
            # Lambdas rather than `partial`s: mypy checks the call a lambda makes,
            # and says nothing of a `partial` that leaves an argument out.
            recorded=lambda: on_record,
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

        # Reached, by this pass or an earlier one: from here the branch is asked
        # about, so the next push is found whether or not its delivery arrives.
        if on_record is not None and on_record.pending_sha is not None:
            records.forget_pushed(work, repository.name, on_record.pending_sha)
