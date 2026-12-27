"""What the fix loop asks of the repository, as shapes rather than as functions.

The read half of proposing a fix, and only the read half: what writes a branch
and opens a proposal is the write tier's, and stays beside the loop that reaches
it. Kept apart from the loop for the reason the investigator keeps its channels
apart: the loop is asked about a repository, and a test standing one of these
in should be standing in that.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from typing import Protocol

from agent_runtime import ToolDefinition
from fix_contract import CodeOutsideThePatch, SourceSearched

# `Protocol` rather than a `Callable` alias throughout, for the reason the
# investigator's retrieval channels are: a test stands each of these in with
# `create_autospec`, which needs something introspectable. Each is the read
# tier's own method's shape, so the worker's root binds the tier's methods to
# them as they stand. `service` is whose repository is read, and keyword-only
# because every argument beside it is a string too.


class SourceSearcher(Protocol):
    def __call__(self, query: str, ref: str, /, *, service: str) -> SourceSearched: ...


class MeaningSearcher(Protocol):
    """Finding code by describing what it does rather than by naming it.

    The other retrieval channel, and the same shape as the first on purpose:
    the loop answers both the same way, and a caller configured for one of
    them is offering the model a different tool rather than running different
    code.
    """

    def __call__(self, description: str, ref: str, /, *, service: str) -> SourceSearched: ...


class IndexNotice(Protocol):
    """What has to be said about the index before anything it answers is used.

    Asked once, before the conversation starts, rather than read off a search
    result: a model that learns the index is behind from a result it has
    already acted on has learned it a turn too late. Empty when there is
    nothing to say, which is the ordinary state.
    """

    def __call__(self, ref: str, /, *, service: str) -> str: ...


class FileLister(Protocol):
    def __call__(self, ref: str, /, *, service: str) -> list[str]: ...


class FileReader(Protocol):
    def __call__(self, path: str, ref: str, /, *, service: str) -> str: ...


class FileNotice(Protocol):
    """What has to be said beside a file that was read, given its path and what
    it holds: that it is not the file that ran. Empty when there is nothing to
    say, which is the ordinary state."""

    def __call__(self, path: str, content: str, /) -> str: ...


class BranchMembership(Protocol):
    """Whether the commit read contains the revision that ran.

    Asked once, before the conversation starts, like the index notice: a model
    that learns the files it read are not the files that ran has learned it
    after it described them. Asked at that commit rather than by the branch's
    name, so the answer is about the files the model reads, whatever the branch
    has done since.
    """

    def __call__(self, ref: str, revision: str, /, *, service: str) -> bool: ...


class BranchHead(Protocol):
    """The commit a branch points at now.

    Asked once, before anything else is read: every file is read at that
    commit and the claim writes the fix on it, so the patch is written against
    the files it replaces however far the branch moves while the model reads,
    and a push of the same claim writes the same tree.
    """

    def __call__(self, branch: str, /, *, service: str) -> str: ...


class CodeOutsideReader(Protocol):
    """How the code a patch does not touch uses what it changes, and every name
    that code defines.

    Asked of every submission before it is asked anything: what a line outside
    the patch does is the syntax tree's to say, and a sentence of the
    explanation speaking of several such lines at once goes back with them.
    """

    def __call__(self,
                 files: dict[str, str],
                 ref: str,
                 /,
                 *,
                 service: str) -> CodeOutsideThePatch: ...


class ReadTierTools(Protocol):
    """The tools `holds` names, as the read tier declares them, in the order it
    names them - each less the arguments `holds` says its caller fills in.

    Asked once, before the conversation starts, like the two above: what a tier
    serves does not change mid-fix, and the tool list is the start of every
    request's cached prefix.
    """

    def __call__(self, holds: Mapping[str, Collection[str]], /) -> list[ToolDefinition]: ...
