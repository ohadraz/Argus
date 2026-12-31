"""A repository as GitHub names it, out of the address it is cloned from.

Over HTTPS or SSH, with or without the `.git` a clone address ends in. GitHub's
name for one is its owner and its own - the last two parts of the address, since
nothing on it nests deeper.

Named so on any host, for a sentence that says where a deployment came from
(`owner_and_name`); and only where it is a repository of a host that is served, for
whoever will ask that host about it (`repository_at`).
"""

from __future__ import annotations

from collections.abc import Collection
from typing import Final
from urllib.parse import urlsplit

# What tells an address with a scheme from SSH's short one, `git@host:owner/name`.
_AFTER_A_SCHEME: Final = "://"
# Under a company's own host this is not an owner: it is where the pages an owner
# publishes are served, and a chart may be kept there.
_NO_OWNER: Final = "pages"


def owner_and_name(repo_url: str) -> str:
    """`owner/name` out of a repository's address, over HTTPS or SSH, with or
    without the `.git` a clone address ends in - its last two parts."""
    # An SSH address puts a colon where an HTTPS one puts a slash.
    return "/".join(_the_parts_in(repo_url.replace(":", "/"))[-2:])


def repository_at(repo_url: str, served: Collection[str]) -> str | None:
    """`owner/name` of the repository at `repo_url`, or `None` where its host is none of
    `served` or its address is no repository's.

    The host alone decides whose it is, in whichever case, as whichever user and on
    whichever port it is written: SSH through GitHub's port 443 names all three. An
    owner and a name are all that may follow it. What has more under a served host is
    something else kept there, such as a chart among a repository's releases, and its
    last two parts would name a repository it is not.
    """
    host, path = _the_host_and_path_of(repo_url)
    parts = _the_parts_in(path)

    if host not in served or len(parts) != 2 or parts[0].lower() == _NO_OWNER:
        return None

    return "/".join(parts)


def _the_host_and_path_of(repo_url: str) -> tuple[str | None, str]:
    """The host an address names, in lower case and without a user or a port, and what
    follows it - no host where it names none, or cannot be read as an address."""
    if _AFTER_A_SCHEME in repo_url:
        try:
            address = urlsplit(repo_url)
        except ValueError:
            return None, ""

        return address.hostname, address.path

    # Without a scheme the host ends at the first colon or slash, whichever is first.
    host, _, path = repo_url.replace(":", "/", 1).partition("/")

    return host.rpartition("@")[2].lower(), path


def _the_parts_in(path: str) -> list[str]:
    return [part for part in path.rstrip("/").removesuffix(".git").split("/") if part]
