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

from http import HTTPStatus
from typing import Final

import httpx2
from http_applying import raise_for_status
from pydantic import Field

from code_host.github.answers import GitHubsShape, what_went_wrong
from code_host.github.api import GitHubApi
from code_host.github.headers import headers_for
from code_host.github.outages import unread
from code_host.github.settings import GitHubReadSettings, the_address_of

# GitHub's wire vocabulary for a comparison, named for the fields that carry
# it. `PREVIOUS_FILENAME_FIELD` is the one a reader forgets: it appears only on
# a rename or a copy, and it is the half of a rename the index has to be told
# about.
FILES_FIELD: Final = "files"
FILENAME_FIELD: Final = "filename"
PREVIOUS_FILENAME_FIELD: Final = "previous_filename"
# How GitHub says whether a file arrived, left, moved or merely changed, how many of its
# lines did, and the change itself.
STATUS_FIELD: Final = "status"
CHANGES_FIELD: Final = "changes"
PATCH_FIELD: Final = "patch"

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


class ComparedFile(GitHubsShape):
    """One file of a comparison, for the fields read here.

    The path and the status are required: a file sent without them, or with a null
    for either, is malformed rather than incomplete, and read as a file named `None`
    it would be put in front of a model as something it could go and open.

    The patch and the previous path are GitHub's to leave out: a file it draws no
    patch of has none, and only a rename says where the file was, or a copy what it
    was copied from. The count of lines changed is read alike: one GitHub did not send is
    not known, which is not a count of none.
    """

    path: str = Field(alias=FILENAME_FIELD)
    status: str = Field(alias=STATUS_FIELD)
    lines_changed: int | None = Field(default=None, alias=CHANGES_FIELD)
    patch: str | None = Field(default=None, alias=PATCH_FIELD)
    previous_path: str | None = Field(default=None, alias=PREVIOUS_FILENAME_FIELD)


class MergeBase(GitHubsShape):
    """The commit two lines of history part at, for its id."""

    sha: str = Field(alias=SHA_FIELD)


class Comparison(GitHubsShape):
    """GitHub's comparison of two commits, for the fields read here. Which files it
    lists is `files_listed_in`'s to say: `files` is empty both where it lists none and
    where it does not say."""

    relation: str = Field(alias=RELATION_FIELD)
    files: list[ComparedFile] = Field(default_factory=list, alias=FILES_FIELD)
    merge_base: MergeBase | None = Field(default=None, alias=MERGE_BASE_FIELD)


def paths_changed_between(base: str,
                          head: str,
                          settings: GitHubReadSettings,
                          github: GitHubApi,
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
    nobody updated. One out of the shape GitHub documents is refused for it too:
    one that does not say how the two stand hides that the other side has to be
    asked for, and one that lists a file without its name, or has a null where
    its files go, that a file changed.
    """
    compared = _paths_compared(base, head, settings, github, repository=repository)
    if compared is None:
        return None
    sides = [files_listed_in(compared)]

    if compared.relation in (BEHIND, DIVERGED):
        reversed_comparison = _paths_compared(head, base, settings, github, repository=repository)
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
        for listed in files
        for path in (listed.path, listed.previous_path)
        if path is not None
    ))


def files_listed_in(compared: Comparison) -> list[ComparedFile] | None:
    """The files a comparison lists, or `None` where it does not say which there
    are: GitHub documents the list as one it may leave out.

    None left out where the head is the base, or behind it: it changed nothing
    since the two parted, whether or not a list says so.
    """
    if "files" not in compared.model_fields_set and compared.relation not in (IDENTICAL, BEHIND):
        return None

    return compared.files


def _paths_compared(base: str,
                    head: str,
                    settings: GitHubReadSettings,
                    github: GitHubApi,
                    *,
                    repository: str) -> Comparison | None:
    return comparison_of(base, head, settings, github, repository=repository,
                         failing_to=f"compare [{base}] with [{head}] in [{repository}]")


def comparison_of(base: str,
                  head: str,
                  settings: GitHubReadSettings,
                  github: GitHubApi,
                  *,
                  repository: str,
                  failing_to: str,
                  timeout: float | None = None) -> Comparison | None:
    """GitHub's comparison of the two commits, or `None` where the repository holds no
    such commit. GitHub is given `timeout` seconds to answer, where a caller waits longer
    than a request here does.

    Raises `RepositoryUnreadable` where it could not be had for any other reason, one
    out of the shape GitHub documents included, saying what the caller was `failing_to`
    do: a model is told those words.
    """
    url = f"{the_address_of(repository, settings)}/compare/{base}{BETWEEN}{head}"

    try:
        response = github.get(url, headers=headers_for(settings), timeout=timeout)
        raise_for_status(response)

        return Comparison.model_validate(response.json())
    except Exception as error:
        if (isinstance(error, httpx2.HTTPStatusError)
                and error.response.status_code == HTTPStatus.NOT_FOUND):
            return None

        raise unread(f"could not {failing_to}: {what_went_wrong(error)}", error) from error
