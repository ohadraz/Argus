"""What is said beside a file Code-Fix reads that is not the file that ran.

Code-Fix reads a branch at one commit, and the branch can have moved on since
the revision running when the alert fired: it holds that revision, so the
opening says nothing of it, and the file read may still be a later one. An
explanation then said every request had paid for a loop the branch gained after
the incident's revision - true of the file read, false of what ran, and with
nothing in front of the model to tell the two apart. So a read of a file that
changed since says so, beside the file it is true of.

Said with the file rather than in the opening: most of a repository's files
change over time, and a list of them all is one nobody reads on the file it
matters for. And only where the branch holds the revision that ran - where it
does not, the opening says so of everything it holds.
"""

from __future__ import annotations

import logging
from functools import partial

from codefix_agent.retrieval import FileLister, FileNotice, FileReader

logger = logging.getLogger(__name__)


def nothing_to_say(path: str, content: str, /) -> str:
    """No notice: the file is read as it is."""
    return ""


def how_files_changed_since(*,
                            read_at: str,
                            deployed: str | None,
                            branch: str,
                            holds_what_ran: bool | None,
                            service: str,
                            list_files: FileLister,
                            read_file: FileReader) -> FileNotice:
    """What says of each file read whether it is the one `deployed` held, both in
    `service`'s repository.

    `nothing_to_say` where there is nothing to compare: no revision is known to
    have run, the commit read is that revision, or the commit read was not
    established to hold it. And where the revision's files could not be listed,
    since a file it lacks could not then be told from one that failed to read.
    """
    if deployed is None or deployed == read_at or holds_what_ran is not True:
        return nothing_to_say

    try:
        held = frozenset(list_files(deployed, service=service))
    except Exception:
        logger.warning("could not list the revision that ran", exc_info=True)

        return nothing_to_say

    return partial(_how_it_changed, deployed=deployed, branch=branch, held=held,
                   service=service, read_file=read_file)


def _how_it_changed(path: str,
                    content: str,
                    /,
                    *,
                    deployed: str,
                    branch: str,
                    held: frozenset[str],
                    service: str,
                    read_file: FileReader) -> str:
    """That the file at `path` is not the one `deployed` held, or nothing where
    it is - or where it could not be read there, which establishes neither."""
    if path not in held:
        return _said(f"held no file at this path: {branch} has gained it since", deployed, branch)

    try:
        ran = read_file(path, deployed, service=service)
    except Exception:
        logger.warning("could not read a file as it ran", extra={"path": path}, exc_info=True)

        return ""

    if ran == content:
        return ""

    return _said(f"held a different version of this file: {branch} has changed it since",
                 deployed, branch)


def _said(how: str, deployed: str, branch: str) -> str:
    return (f"This is the file as {branch} holds it now. The revision that was running when "
            f"the alert fired, {deployed}, {how}. Say which of the two each claim about "
            f"this file is about.")
