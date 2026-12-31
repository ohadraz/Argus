"""The marks saying which commit each build of the index describes.

Two tables. The commit the last push reported, until a pass has reached it, is
one row per repository, because it does not depend on how anybody indexes it.
Which commit the stored passages describe is one row per repository and recipe
(`built_with`), because each recipe is a collection of its own and a mark
shared between two would describe one of them wrongly. The difference between
where the repository is - the commit a push reported, or the branch's head where
none is waiting - and what the passages describe is the work list, the retry, and
what a reader is told when what it searched is not what is running.

Nothing here counts attempts. A pass that failed leaves that difference where it
was, so the next pass finds work waiting - which is why there is no attempt column,
no backoff and no queue of unprocessed notifications. One thing is written down of a
pass that has not ended: that it began. It rewrites the passages a file at a time, so
one that stopped leaves some of a commit nothing else names, and the difference
between the two commits no longer says which files those are.

The vectors live in the store and the marks live here, and that split is
deliberate: a store answers "what passages are near this" well and "what commit
is this collection as of" not at all.
"""

from __future__ import annotations

from datetime import datetime

from postgres import UnitOfWork
from postgres.driver import driver_of
from pydantic import BaseModel


class RepositoryIndex(BaseModel):
    """What is on record about one repository's index, as one recipe built it.

    Both commits are optional and mean different absences. No `indexed_sha` is
    an index this recipe has never built - a backfill, into a collection of its
    own. No `pending_sha` is a repository with no push waiting to be caught up
    with - none was ever reported, or a pass has reached the last one - which is
    the ordinary state, and means the catch-up pass must ask the provider for the
    deployed branch's head rather than wait to be told.

    `unfinished` is that a pass began and did not end, so some of the passages may be
    of another commit than `indexed_sha`.
    """

    repository: str
    indexed_sha: str | None = None
    pending_sha: str | None = None
    indexed_at: datetime | None = None
    unfinished: bool = False


def get(work: UnitOfWork, repository: str, built_with: str) -> RepositoryIndex | None:
    """What is on record about `repository`, with what `built_with` built of
    it, or nothing.

    A bare `get`, which the naming rule allows because the arguments are the
    identity: a repository is addressed as `owner/name`, and a build of it by
    the recipe it was built with.

    `None` is a repository nothing has been recorded about at all, which is a
    different thing from one this recipe has not built - and only the second
    is work.
    """
    conn = driver_of(work)

    with conn.cursor() as cursor:
        cursor.execute(
            """
            SELECT index.repository, build.indexed_sha, index.pending_sha, build.indexed_at,
                   coalesce(build.unfinished, false)
            FROM repository_index AS index
            LEFT JOIN repository_index_build AS build
                ON build.repository = index.repository AND build.built_with = %s
            WHERE index.repository = %s
            """,
            (built_with, repository)
        )
        found = cursor.fetchone()

    if found is None:
        return None

    repository_name, indexed_sha, pending_sha, indexed_at, unfinished = found

    return RepositoryIndex(
        repository=repository_name,
        indexed_sha=indexed_sha,
        pending_sha=pending_sha,
        indexed_at=indexed_at,
        unfinished=unfinished
    )


def record_pushed(work: UnitOfWork,
                  repository: str,
                  sha: str) -> None:
    """Records where the repository now is.

    Creates the row if there is none, because nothing registers a repository
    ahead of time and a write that required the row to exist would drop the
    first notification about every repository there is.

    Replaces rather than accumulates. Three pushes arriving before the index
    catches up must leave it aiming at the third, and keeping only the latest is
    what makes that true without a queue to drain. Every build's mark is left
    where it was: a push says where the repository is, not what anybody built.
    """
    conn = driver_of(work)

    with conn.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO repository_index (repository, pending_sha)
            VALUES (%s, %s)
            ON CONFLICT (repository) DO UPDATE SET pending_sha = EXCLUDED.pending_sha
            """,
            (repository, sha)
        )

    conn.commit()


def forget_pushed(work: UnitOfWork,
                  repository: str,
                  sha: str) -> None:
    """Forgets that `sha` was pushed, for a pass that has reached it.

    Kept, it would answer for where the repository is on every later pass, and the
    provider would never be asked again: a push whose delivery was lost would leave
    the index behind until another one arrived.

    That commit alone. A push reported while the pass ran is another commit, and is
    the next pass's to reach.
    """
    conn = driver_of(work)

    with conn.cursor() as cursor:
        cursor.execute(
            """
            UPDATE repository_index SET pending_sha = NULL
            WHERE repository = %s AND pending_sha = %s
            """,
            (repository, sha)
        )

    conn.commit()


def record_begun(work: UnitOfWork, repository: str, built_with: str) -> None:
    """Records that a pass over what `built_with` built has begun, until
    `record_indexed` says it ended.

    Nothing for a recipe never built, which has no row: its next pass considers
    everything whatever this one leaves.
    """
    conn = driver_of(work)

    with conn.cursor() as cursor:
        cursor.execute(
            """
            UPDATE repository_index_build SET unfinished = true
            WHERE repository = %s AND built_with = %s
            """,
            (repository, built_with)
        )

    conn.commit()


def record_indexed(work: UnitOfWork,
                   repository: str,
                   sha: str,
                   built_with: str) -> None:
    """Records that the passages `built_with` built now describe `sha`, every one of
    them: the pass that began has ended.

    Leaves `pending_sha` alone, which is the point. A push landing while an
    index is running would otherwise be overwritten by the pass that started
    before it: the index would record itself current while describing a commit
    that had already been superseded, and nothing would say so. Leaves every
    other recipe's mark alone as well, since each describes a collection of its
    own.

    Creates the repository's row where there is none, as `record_pushed` does:
    a first index finishes before any push has been reported.
    """
    conn = driver_of(work)

    with conn.cursor() as cursor:
        cursor.execute(
            "INSERT INTO repository_index (repository) VALUES (%s) ON CONFLICT DO NOTHING",
            (repository,)
        )
        cursor.execute(
            """
            INSERT INTO repository_index_build (repository, built_with, indexed_sha, indexed_at)
            VALUES (%s, %s, %s, now())
            ON CONFLICT (repository, built_with) DO UPDATE SET
                indexed_sha = EXCLUDED.indexed_sha,
                unfinished = false,
                indexed_at = EXCLUDED.indexed_at
            """,
            (repository, built_with, sha)
        )

    conn.commit()
