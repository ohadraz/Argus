"""What Argus asks of whatever hosts the repositories it works on.

Split where the MCP servers are split (spec §12.1): one port that can only read
a repository, and one that can only put a proposed fix on a branch of its own
and propose it. The read server and the index are handed the first, so a write
typed there does not type-check; the write server the second, so a read typed
there does not either - and the line the two servers draw holds in the code
they run as well as in the processes they run in.

Every operation is named for what Argus wants rather than for the route that
answers it, and every answer is Argus's own value. Nothing here is a URL, a
token, a media type or an archive's layout; those are an adapter's, and an
adapter is named for its vendor.

Which repository is said with each call, as `repository`, its full name on the
host - so one adapter answers for every one of them. It has to: a host limits how
often a token may ask, whichever repository it asks about, and the wait a limit
asks for is kept by the adapter that was told of it. An adapter for each repository
would go on asking while another waited. It is keyword-only because it travels
beside refs, paths and branches, every one a string: two of them crossed would pass
the type checker.

There is no merge, and there will not be one. Merging is a deploy, and no
deploy is among the actions Argus may take unasked (§13): the port cannot say
it, so no adapter can be asked it.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from evidence_contract import FileStatus, RevisionPages
from fix_contract import OpenedPullRequest


class Relation(StrEnum):
    """How the head of a comparison stands to its base, in git's words.

    Past it, the same commit, short of it, or on another line from it. The first
    two put the base in the head's history.
    """

    AHEAD = "ahead"
    IDENTICAL = "identical"
    BEHIND = "behind"
    DIVERGED = "diverged"


@dataclass(frozen=True)
class ChangedFile:
    """One file a comparison names, and what happened inside it.

    `patch` is optional because the host omits it rather than sending an empty
    one: a file that is not text has no diff to show, and a diff the host judges
    too large is left out with every other field present. An empty string would
    say the file was touched and nothing happened to it, which is a different
    fact and one a reader counting changed source would count the wrong way.

    `previous_path` is set only on a rename, as where the file was, and on a copy,
    as what it was copied from. It is the half of a rename a reader otherwise never
    learns. Named only by where it went, a file that moved is
    indistinguishable from one that appeared - and the two say different things
    about what a deployment did.

    `status` is one of Argus's own words for what became of the file, whichever host
    was asked, and is turned round where the file is read in the other direction
    (`taken_away`). A host's word for something else is a comparison that could not be
    read: a model reads the word, and nobody knows what it would say.
    """

    path: str
    status: FileStatus
    patch: str | None = None
    previous_path: str | None = None
    # Where a copy the other side made was copied from, on the file the deploy
    # removed for not having it - which carries no patch, since the comparison
    # shows only how the copy differed from its source. Set there alone.
    copied_from: str | None = None
    # How many of its lines the host counts as changed, and `None` where it does not
    # say, which is not a count of none. What tells a file that was only moved from one
    # whose diff the host left out. A file that is not text has no lines to count.
    lines_changed: int | None = None


@dataclass(frozen=True)
class SourceDifference:
    """Everything that differs between two commits, as far as it could be listed.

    Carries the two revisions it is a difference of, because what reads it is a
    model rather than the caller that asked: a diff that does not say what it is a
    diff of is one the reader has to trust it was handed correctly.

    `more_files_than_listed` is the flag that keeps a cut-off answer from reading
    as a complete one. A short list is what both look like, and a deployment that
    rewrote a repository would otherwise arrive as one that touched the handful of
    files that happened to fit.

    `has_an_unlisted_side` is for a comparison that came with no list of files for
    either of the two directions it is asked in, which is not a list of none. Apart
    from the flag above, because a list that never came says nothing of how much
    changed.

    `relation` is how `head` stands to `base`, and `merge_base` where their lines
    of history part. `files` is what `head` changed since then - which, for a
    head not ahead of its base, is not all of what differs: `taken_away` is what
    `base` had changed since then and `head` does not have, each read as going
    from `base` to `head`, so every patch in the difference reads in one
    direction. Empty where `head` is ahead, since it then has all of it.
    """

    base: str
    head: str
    files: tuple[ChangedFile, ...]
    more_files_than_listed: bool
    has_an_unlisted_side: bool = False
    relation: Relation | None = None
    merge_base: str | None = None
    taken_away: tuple[ChangedFile, ...] = ()


class CodeHostReads(Protocol):
    """Repositories read, and nothing that could change one.

    Every read raises `RepositoryUnreadable` rather than answering emptily. A
    repository that could not be reached, a path that is not there and a
    listing the host gave up on are the same thing to a caller: it does not
    know what the code says, and each has an innocent-looking empty answer -
    no files, no matches, nothing changed - that would be read as a fact about
    the repository rather than about the attempt to read it.

    Where the host was out of reach for now, what is raised is that failure's
    kind `CodeHostUnavailable`, for a caller that will ask again later.
    """

    def files_at(self, ref: str, /, *, repository: str) -> list[str]:
        """Every file in the repository at `ref`, as paths from its root -
        directories left out, and a listing the host cut short refused."""
        ...

    def file_at(self, path: str, ref: str, /, *, repository: str) -> str:
        """What one file says at `ref`, as text - refused for a path that is
        not there and for a file that is not text."""
        ...

    def source_at(self, ref: str, /, *, repository: str) -> dict[str, str]:
        """Every readable file at `ref`, keyed by its path from the root; a
        file that is not text is passed over rather than refused."""
        ...

    def difference_between(self, base: str, head: str, /, *, repository: str) -> SourceDifference:
        """Every file that differs between the two commits, and what changed in
        each - in that order, since reversed it describes undoing the change."""
        ...

    def paths_changed_between(self,
                              base: str,
                              head: str,
                              /,
                              *,
                              repository: str) -> list[str] | None:
        """Every path that differs between the two commits, or `None` for "I
        cannot say" - a listing at the host's ceiling is not a complete one,
        and a commit the host does not hold has no changes to list since it."""
        ...

    def head_of(self, branch: str, /, *, repository: str) -> str:
        """The commit `branch` points at."""
        ...

    def looks_an_hour(self) -> int | None:
        """How many times in an hour the host may be asked where a branch points and
        answer that it is where it was, whichever process asks - or `None` where that
        is asked for nothing, or the host names no number.

        For a caller that asks on a timer: what is counted is counted for every
        process under one credential, or at one address where there is none, so a
        loop that found nothing to do can leave nothing for the ones that have."""
        ...

    def contains(self, ref: str, revision: str, /, *, repository: str) -> bool:
        """Whether `revision` is in the history of `ref` - a branch's, or a
        commit's."""
        ...

    def name_of(self, repo_url: str, /) -> str:
        """The repository a deployment platform names by `repo_url`, by the host's own
        name for it - what tells it from another, said to a reader who has no use for
        a whole address. How many parts of an address that is differs from host to
        host. Says nothing of whether this host serves it, which is `repository_at`'s.
        Reads nothing, as `where_to_read` does not."""
        ...

    def repository_at(self, repo_url: str, /) -> str | None:
        """The name of the repository a deployment platform names by `repo_url`, where
        this host serves it - what every other read takes as `repository` - or `None`
        where it does not: another host's, or no repository at all, as a chart's address
        is. Reads nothing, so it never says whether the repository is there."""
        ...

    def where_to_read(self,
                      repo_url: str,
                      revision: str,
                      path: str | None,
                      /) -> RevisionPages | None:
        """The pages a person opens a deployed revision at - the repository a
        deployment platform names by `repo_url`, the commit, its files, and the
        directory - or `None` for a repository on a host whose pages are not
        known, which this host may serve all the same (`repository_at`). Reads
        nothing: an address is worked out, not asked for. So it is handed the
        platform's address for the repository and no name for it."""
        ...


class CodeHostWrites(Protocol):
    """What proposing a fix can ask, and nothing else.

    Not the reads port as well: the write tier reads nothing of the repository
    but what a write needs to know - the tree its base commit holds, whether
    its branch or proposal already landed - and that is the adapter's own
    business. A write port that also read would put a read under the token
    that pushes, which is the credential the tier split keeps out of every
    read.

    Both writes are safe to ask again. A call whose answer was lost on its way
    back is asked a second time over a new session, by which point the first
    may have landed - so a branch already holding the tree this call writes, or
    a draft already open from the branch onto the base, is the answer rather
    than a refusal. A branch holding anything else is somebody's work under
    the name, and is refused and left as it is.
    """

    def commit_to_new_branch(self,
                             branch: str,
                             base_commit: str,
                             files: Mapping[str, str],
                             message: str,
                             /,
                             *,
                             repository: str) -> str:
        """Commits `files` - each path's whole new content - as one change on
        `base_commit`, and creates `branch` pointing at it, last. Returns the
        branch.

        On a commit rather than a branch's head, so every asking of one fix
        writes one tree: asked again after the base moved on, it finds its own
        branch rather than refusing it as somebody else's work.

        A file that could be run at `base_commit` still can be. No other can, a
        new one included.

        Raises `BranchNotWritten`; a failure leaves no branch behind.
        """
        ...

    def propose(self,
                head: str,
                base: str,
                title: str,
                body: str,
                /,
                *,
                repository: str) -> OpenedPullRequest:
        """Proposes `head` onto `base` as a draft. Always a draft: there is no
        parameter that makes it anything else.

        Raises `PullRequestNotOpened` unless the host answered with a proposal
        that can be read back.
        """
        ...
