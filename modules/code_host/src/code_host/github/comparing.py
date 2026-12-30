"""What changed between two commits, as paths (spec §11).

The question that keeps a catch-up pass from considering a repository entire.
Everything unchanged is already in the index under an id derived from what it
says, so a full pass embeds nothing it has seen before - but it still asks the
store, once per file, whether it holds it. At forty files that is free; at a
hundred thousand it is a hundred thousand round trips a cycle, and this turns
them into the handful that moved.

Beside `reading.py` rather than inside it: both read the same repository with
the same credential and raise the same failure, and one answers what the code
says where the other answers what about it is new.

Two answers here are not the same and must never be confused. Nothing changed
is a fact. Not being able to say what changed is the absence of one, and the
caller's move for it is to reconsider everything - which is why it comes back
as `None` rather than as an empty list nobody can tell from the first.
"""

from __future__ import annotations

from collections.abc import Mapping
from http import HTTPStatus
from typing import Any, Final

import httpx2
from http_applying import raise_for_status

from code_host.failures import RepositoryUnreadable
from code_host.github.answers import text_in, what_went_wrong
from code_host.github.headers import headers_for
from code_host.github.outages import unread
from code_host.github.reading import HttpGet
from code_host.github.settings import GitHubReadSettings, the_address_of

# GitHub's wire vocabulary for a comparison, named for the fields that carry
# it. `PREVIOUS_FILENAME_FIELD` is the one a reader forgets: it appears only on
# a rename, and it is the half of that rename the index has to be told about.
FILES_FIELD: Final = "files"
FILENAME_FIELD: Final = "filename"
PREVIOUS_FILENAME_FIELD: Final = "previous_filename"

# How the two commits are named in the path: base first, three dots, head.
# Ordered, and it matters - reversed, the comparison describes undoing the push
# rather than making it.
BETWEEN: Final = "..."

# How the head of a comparison stands to its base, in GitHub's words: past it,
# the same commit, short of it, or on another line from it. The first two put
# the base in the head's history.
RELATION_FIELD: Final = "status"
AHEAD: Final = "ahead"
IDENTICAL: Final = "identical"
BEHIND: Final = "behind"
DIVERGED: Final = "diverged"

# Where the two commits' lines of history part: the commit the comparison's
# files are listed from.
MERGE_BASE_FIELD: Final = "merge_base_commit"
SHA_FIELD: Final = "sha"

# How many files one comparison will list. GitHub's own number: "the list of
# changed files is only shown on the first page of results, and it includes up
# to 300 changed files for the entire comparison" - and there is no flag saying
# it stopped there. A list this long is therefore not a list of what changed,
# it is the first three hundred of them, and the two are indistinguishable from
# here.
MOST_FILES_A_COMPARISON_LISTS: Final = 300

COMPARISON_TIMEOUT_SECONDS: Final = 10.0


def paths_changed_between(base: str,
                          head: str,
                          settings: GitHubReadSettings,
                          get: HttpGet = httpx2.get,
                          *,
                          repository: str) -> list[str] | None:
    """Every path that differs between the two commits, or `None` for "I cannot
    say".

    A rename contributes both of its paths. It is a deletion and an addition
    wearing one entry, and named only by where the file went, the passages
    under where it was are never forgotten - so the index goes on answering
    with a file the repository no longer has.

    Where the head is not ahead of the base, asked the other way round as
    well. A comparison lists what the head changed since the two commits'
    lines parted, and a force-push that dropped the base's side lists nothing
    of what it dropped - so the passages for it were left standing, and the
    index recorded itself current over them. Both sides are named: every path
    that can differ between the two.

    `None` where either side is at the ceiling of what the API will list.
    Read as complete, a rebase or a formatting sweep would leave most of the
    repository unindexed while the watermark recorded the index as current -
    absence of evidence arriving as evidence of absence, which this codebase
    refuses everywhere else. `None` for the same reason where either side
    arrives with no list of files at all.

    `None` too where the repository does not hold one of the commits - GitHub
    answers that comparison 404. The commit an index was last built from can
    be gone for good, dropped by a force-push or never pushed at all, and
    raised as unreadable, every pass would fail the same way forever: the
    index could never catch up again. What changed since a commit nobody holds
    cannot be said, and reconsidering everything is the answer for that.

    Raises `RepositoryUnreadable` when the comparison could not be made for any
    other reason, for the reason reading the source does: an empty answer
    would have a catch-up pass record the index as current over passages
    nobody updated. One that does not say how the two stand, or lists a file
    without its name, is refused for it too: the first hides that the other
    side has to be asked for, and the second that a file changed. So is one with
    a null where its files go.
    """
    compared = _paths_compared(base, head, settings, get, repository=repository)
    if compared is None:
        return None
    sides = [files_listed_in(compared)]

    if compared[RELATION_FIELD] in (BEHIND, DIVERGED):
        reversed_comparison = _paths_compared(head, base, settings, get, repository=repository)
        if reversed_comparison is None:
            return None
        sides.append(files_listed_in(reversed_comparison))

    whole = [files for files in sides
             if files is not None and len(files) < MOST_FILES_A_COMPARISON_LISTS]
    if len(whole) < len(sides):
        return None

    return list(dict.fromkeys(
        path
        for files in whole
        for entry in files
        for path in (text_in(entry, FILENAME_FIELD), entry.get(PREVIOUS_FILENAME_FIELD))
        if isinstance(path, str)
    ))


def files_listed_in(compared: Mapping[str, Any]) -> list[Any] | None:
    """The files a comparison lists, or `None` where it does not say which there
    are: GitHub documents the list as one it may leave out.

    None left out where the head is the base, or behind it: it changed nothing
    since the two parted, whether or not a list says so.

    Raises `RepositoryUnreadable` for a null or anything else that is no list,
    which GitHub never documents there.
    """
    if FILES_FIELD not in compared:
        return [] if compared[RELATION_FIELD] in (IDENTICAL, BEHIND) else None

    files = compared[FILES_FIELD]
    if not isinstance(files, list):
        raise RepositoryUnreadable(f"GitHub's answer has no list for [{FILES_FIELD}]")

    return files


def _paths_compared(base: str,
                    head: str,
                    settings: GitHubReadSettings,
                    get: HttpGet,
                    *,
                    repository: str) -> dict[str, Any] | None:
    return comparison_of(base, head, settings, get, repository=repository,
                         timeout=COMPARISON_TIMEOUT_SECONDS,
                         failing_to=f"compare [{base}] with [{head}] in [{repository}]")


def comparison_of(base: str,
                  head: str,
                  settings: GitHubReadSettings,
                  get: HttpGet,
                  *,
                  repository: str,
                  timeout: float,
                  failing_to: str) -> dict[str, Any] | None:
    """GitHub's comparison of the two commits, as it sent it and checked for how
    they stand and for its files, or `None` where the repository holds no such
    commit. GitHub is given `timeout` seconds to answer.

    Raises `RepositoryUnreadable` where it could not be had for any other reason,
    saying what the caller was `failing_to` do: a model is told those words.
    """
    url = f"{the_address_of(repository, settings)}/compare/{base}{BETWEEN}{head}"

    try:
        response = get(url, headers=headers_for(settings), timeout=timeout)
        raise_for_status(response)
        compared: dict[str, Any] = response.json()
        text_in(compared, RELATION_FIELD)
        files_listed_in(compared)
    except Exception as error:
        if (isinstance(error, httpx2.HTTPStatusError)
                and error.response.status_code == HTTPStatus.NOT_FOUND):
            return None

        raise unread(f"could not {failing_to}: {what_went_wrong(error)}", error) from error

    return compared
