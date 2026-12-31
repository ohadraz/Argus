"""A repository as GitHub names it, out of the address it is cloned from.

Over HTTPS or SSH, with or without the `.git` a clone address ends in. GitHub's
name for one is its owner and its own - the last two parts of the address, since
nothing on it nests deeper.
"""

from __future__ import annotations


def owner_and_name(repo_url: str) -> str:
    """`owner/name` out of a repository's address, over HTTPS or SSH, with or
    without the `.git` a clone address ends in - its last two parts."""
    return "/".join(the_parts_of(repo_url)[-2:])


def the_parts_of(repo_url: str) -> list[str]:
    """The address cut at every separator, the host included: an SSH address
    puts a colon where an HTTPS one puts a slash."""
    address = repo_url.rstrip("/").removesuffix(".git").replace(":", "/")

    return [part for part in address.split("/") if part]
