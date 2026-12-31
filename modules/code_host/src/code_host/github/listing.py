"""What files a repository holds at a ref, and what one of them says.

The two primitives a model localizes a fault with: between them it can find a
bug in a repository small enough to hold in mind. Each one request - a tree
listed recursively, a file's contents - and each refusing rather than answering
emptily, because a repository that could not be reached, a path that is not
there and a listing the API gave up on are all the same thing to a caller: it
does not know what the code says, and must not proceed as though the code said
nothing.

Which of the files are the service's own is not decided here. That is the
deployment's to say and the read tier's to apply; this answers what the
repository holds.
"""

from __future__ import annotations

import base64
import logging
from typing import Any, Final
from urllib.parse import quote

from http_applying import raise_for_status

from code_host.failures import RepositoryUnreadable
from code_host.github.answers import text_in, what_went_wrong
from code_host.github.api import GitHubApi
from code_host.github.headers import headers_for
from code_host.github.outages import unread
from code_host.github.settings import GitHubReadSettings, the_address_of

logger = logging.getLogger(__name__)

# GitHub's wire vocabulary, named for the fields that carry it. `TRUNCATED_FIELD`
# is the load-bearing one: it is how the API says the answer is incomplete, and
# it arrives beside a perfectly well-formed list of entries.
TREE_FIELD: Final = "tree"
TRUNCATED_FIELD: Final = "truncated"
PATH_FIELD: Final = "path"
ENTRY_TYPE_FIELD: Final = "type"
FILE_ENTRY_TYPE: Final = "blob"
CONTENT_FIELD: Final = "content"
# How that content is written. Of a file over 1 MB there is none: GitHub answers
# with an empty one, in an encoding that is no encoding.
ENCODING_FIELD: Final = "encoding"
BASE64_ENCODING: Final = "base64"
REF_FIELD: Final = "ref"

# How a tree is asked for whole rather than one directory deep. Without it the
# listing names a directory's files and stops, and a model is told a file one
# level down is not there.
RECURSIVE_PARAMETER: Final = "recursive"
RECURSIVELY: Final = "1"

# The part of a path that leaves the directory it is in.
_THE_DIRECTORY_ABOVE: Final = ".."


def list_repository_files(ref: str,
                          settings: GitHubReadSettings,
                          github: GitHubApi,
                          *,
                          repository: str) -> list[str]:
    """Every file in the repository at `ref`, as paths from its root.

    Directories are left out. The tree answers with both, and a directory is not
    something anybody can read - offering one as a file spends a call to be told
    so, and spends another on the next one.

    Raises `RepositoryUnreadable` when the API truncated its answer. A tree it
    considers too large comes back well-formed, complete-looking and short, with
    the fact that it gave up recorded in a flag beside the entries; a caller that
    missed the flag would conclude that a file it cannot see is a file that does
    not exist. Raises too for an answer with no tree in it or without the flag,
    and for an entry that does not say what it is or where: read past, each is a
    file nobody hears of.
    """
    url = f"{the_address_of(repository, settings)}/git/trees/{ref}"

    try:
        response = github.get(
            url,
            headers=headers_for(settings),
            params={RECURSIVE_PARAMETER: RECURSIVELY}
        )
        raise_for_status(response)
        answered: dict[str, Any] = response.json()
        files = [
            text_in(entry, PATH_FIELD)
            for entry in answered[TREE_FIELD]
            if text_in(entry, ENTRY_TYPE_FIELD) == FILE_ENTRY_TYPE
        ]
        truncated = answered.get(TRUNCATED_FIELD)
        if not isinstance(truncated, bool):
            raise RepositoryUnreadable(
                f"GitHub's answer has no true or false for [{TRUNCATED_FIELD}]"
            )
    except Exception as error:
        raise unread(
            f"could not list the files of [{repository}] at "
            f"[{ref}]: {what_went_wrong(error)}",
            error
        ) from error

    if truncated:
        logger.warning("repository listing truncated",
                       extra={"repository": repository, "ref": ref})

        raise RepositoryUnreadable(
            f"[{repository}] at [{ref}] is too large to list: the "
            f"listing came back truncated, so what it does not name cannot be "
            f"taken to be absent"
        )

    return files


def read_repository_file(path: str,
                         ref: str,
                         settings: GitHubReadSettings,
                         github: GitHubApi,
                         *,
                         repository: str) -> str:
    """What one file says, at `ref`, as text.

    Raises `RepositoryUnreadable` for a path that is not there rather than
    answering with an empty string: a file that exists and says nothing is a
    real thing a repository holds, and a model handed one for a path that does
    not exist concludes the module is empty and patches a file that is not the
    file.

    Raises, asking nothing, for a path with a `..` in it: the address it is put in
    would be read as another repository's.

    Raises for a directory, and says it is one: GitHub answers it with a list of
    what it holds rather than refusing it, and whoever asked can only do better
    next time for knowing which it was.

    Raises for a file GitHub answers without its content, as it does for one over
    1 MB. The answer is a success with an empty content, which is what a file that
    says nothing looks like too, so it is told by the encoding.

    Raises for a file that is not text, too. A repository holds images and
    archives beside its source, and decoding one as UTF-8 yields replacement
    characters that reach a model looking like code.
    """
    if _THE_DIRECTORY_ABOVE in path.split("/"):
        raise RepositoryUnreadable(
            f"could not read [{path}] at [{ref}]: a path is written from the repository's "
            f"root, with no [{_THE_DIRECTORY_ABOVE}] in it"
        )

    # Quoted, all but its slashes: a `#` or a `?` left in it ends the path early.
    url = f"{the_address_of(repository, settings)}/contents/{quote(path)}"

    try:
        response = github.get(
            url,
            headers=headers_for(settings),
            params={REF_FIELD: ref}
        )
        raise_for_status(response)
        answered: dict[str, Any] | list[Any] = response.json()
        held = None if isinstance(answered, list) else _the_bytes_in(answered)
    except Exception as error:
        raise unread(
            f"could not read [{path}] at [{ref}]: {what_went_wrong(error)}",
            error
        ) from error

    if held is None:
        raise RepositoryUnreadable(
            f"could not read [{path}] at [{ref}]: it is a directory, not a file"
        )

    return _as_text(held, path)


def _the_bytes_in(answered: dict[str, Any]) -> bytes:
    """What the file holds, or the failure that the answer came without it."""
    content = answered[CONTENT_FIELD]
    encoding = text_in(answered, ENCODING_FIELD)

    if encoding != BASE64_ENCODING:
        raise RepositoryUnreadable(
            f"GitHub sent none of its content, as it does for a file over 1 MB "
            f"(encoding [{encoding}])"
        )

    return base64.b64decode(content)


def _as_text(held: bytes, path: str) -> str:
    """The file's bytes as source, or the failure that they are not source."""
    try:
        return held.decode()
    except UnicodeDecodeError as error:
        raise RepositoryUnreadable(
            f"[{path}] is not text and cannot be read as source: {error}"
        ) from error
