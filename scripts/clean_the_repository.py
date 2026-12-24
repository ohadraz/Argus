"""Closes the pull requests Argus opened, and deletes the branches under them.

A demo leaves things behind. Every scenario staged from the shop's console ends
with Code-Fix proposing a fix, and a proposal is a real pull request on a real
repository with a real branch under it - so a morning of rehearsal leaves a
dozen, and the next demo opens number thirteen in front of an audience.

The Target Environment already has a reset for the rest of it: the shop puts its
scenario back, the flags go back to their boot state, the provider forgets what
changed. This is that reset's missing half, and it lives here rather than behind
an endpoint on Argus for a reason that is not convenience. Argus may propose a
fix and may never dispose of one (spec §13). An endpoint that closed pull
requests would be a destructive capability in the one process that must not have
it, reachable by anything that can reach Argus - and the fact that a person
happened to be the caller today is not a property of the system.

So: a script, run by whoever is running the demo. `nox -s stack` calls it on the
way down, and it can be run on its own between two scenarios in one sitting:

    uv run python -m scripts.clean_the_repository

Only Argus's own branches, matched by prefix. A repository has branches that
people are working on, and a cleanup that read "not main" as "mine" would delete
one of those the first time it ran anywhere real.

Never fails the caller. This runs in a teardown, where the interesting failure
is the one that already happened - a cleanup that raised over a pull request
somebody had closed by hand would replace that failure with its own.
"""

from __future__ import annotations

import io
import sys
from typing import Any, Final

import httpx2
from code_host.github import GitHubSettings, write_headers_for
from pydantic import ValidationError
from target_repository import RepositorySettings

# What Argus names a branch it cuts, and the only thing this deletes. Kept in
# step with `codefix_agent` by being the prefix that module writes rather than a
# pattern that happens to match it today.
ARGUS_BRANCH_PREFIX: Final = "argus/"

REQUEST_TIMEOUT_SECONDS: Final = 15.0

# GitHub's wire vocabulary, named for the fields that carry it.
_NUMBER_FIELD: Final = "number"
_HEAD_FIELD: Final = "head"
_REF_FIELD: Final = "ref"
_STATE_FIELD: Final = "state"
_TITLE_FIELD: Final = "title"
_OPEN_STATE: Final = "open"
_CLOSED_STATE: Final = "closed"


def main() -> int:
    """Says what it removed, and answers zero whatever happened.

    A teardown's exit code is the session's, so a cleanup that reported its own
    trouble as failure would turn a green demo red for having tidied up
    imperfectly.

    A title is whatever its author typed, and a console whose code page cannot
    spell one of its characters must not stop the cleanup half way - so what it
    cannot spell is escaped rather than raised.
    """
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(errors="backslashreplace")

    try:
        settings = GitHubSettings()
        # Each once: a repository that holds two services is declared twice.
        names = sorted({declared.name for declared in RepositorySettings().repositories})
    except ValueError as refused:
        # Settings that are missing, retired or misspelled, whichever class refused
        # them.
        print(f"nothing cleaned, the settings were refused - {_why(refused)}")

        return 0

    if not names or not settings.github_token:
        print("no repository configured - nothing to clean")

        return 0

    for name in names:
        _clean(name, settings)

    return 0


def _why(refused: ValueError) -> str:
    """What the settings were refused for, and never what they held: pydantic's own
    message quotes its input, the tokens among it."""
    if not isinstance(refused, ValidationError):
        return str(refused)

    return "; ".join(
        ": ".join(filter(None, (".".join(str(part) for part in problem["loc"]), problem["msg"])))
        for problem in refused.errors(include_url=False, include_input=False)
    )


def _clean(repository: str, settings: GitHubSettings) -> None:
    """Closes and deletes what Argus left on one repository, and says so - or says
    what stopped it, which stops the cleaning of no other."""
    base = f"{settings.github_api_url}/repos/{repository}"
    # Sent as the write tier sends its own: the same credential and media type,
    # spelled once in the code host's adapter.
    headers = write_headers_for(settings)

    try:
        with httpx2.Client(timeout=REQUEST_TIMEOUT_SECONDS, headers=headers) as github:
            closed = _close_what_argus_proposed(github, base)
            deleted = _delete_what_argus_branched(github, base, closed)
    except Exception as error:
        print(f"could not clean [{repository}]: {error!r}")

        return

    print(
        f"closed {len(closed)} pull request(s) and deleted {len(deleted)} branch(es) "
        f"on [{repository}]"
    )


def _close_what_argus_proposed(github: httpx2.Client, base: str) -> list[str]:
    """Closes every open pull request Argus opened, and says which branches they were on.

    Closed rather than deleted, because a pull request cannot be deleted at all -
    GitHub has no such call, and the number it was given is spent for good. What
    a reset can restore is the repository's state, never its history.

    By the head branch rather than by the author: the token Argus writes under
    may be a person's, and "everything this credential opened" would sweep up
    pull requests somebody opened themselves.
    """
    answered = github.get(f"{base}/pulls", params={_STATE_FIELD: _OPEN_STATE})
    answered.raise_for_status()

    on_branches: list[str] = []

    for proposal in answered.json():
        branch = proposal.get(_HEAD_FIELD, {}).get(_REF_FIELD, "")

        if not branch.startswith(ARGUS_BRANCH_PREFIX):
            continue

        number = proposal.get(_NUMBER_FIELD)
        closing = github.patch(
            f"{base}/pulls/{number}", json={_STATE_FIELD: _CLOSED_STATE}
        )
        closing.raise_for_status()
        print(f"  closed #{number} {proposal.get(_TITLE_FIELD, '')}")
        on_branches.append(branch)

    return on_branches


def _delete_what_argus_branched(github: httpx2.Client,
                                base: str,
                                closed: list[str]) -> list[str]:
    """Deletes every branch Argus cut, whether or not a proposal sat on it.

    Both, because the two come apart: a run that wrote a branch and then failed
    to open the pull request leaves the branch with nothing pointing at it, and
    a cleanup that only followed proposals would never find it.

    A branch already gone is not a failure. Somebody may have deleted it from
    the pull request page, which is the ordinary way, and a reset that refused
    over work already done would be a reset nobody runs twice.
    """
    answered = github.get(f"{base}/branches", params={"per_page": 100})
    answered.raise_for_status()

    mine = {
        _the_name_of(branch)
        for branch in answered.json()
        if _the_name_of(branch).startswith(ARGUS_BRANCH_PREFIX)
    }

    deleted: list[str] = []

    for branch in sorted(mine | set(closed)):
        removing = github.delete(f"{base}/git/refs/heads/{branch}")

        if removing.status_code in (httpx2.codes.NO_CONTENT, httpx2.codes.OK):
            print(f"  deleted {branch}")
            deleted.append(branch)

    return deleted


def _the_name_of(branch: dict[str, Any]) -> str:
    return str(branch.get("name", ""))


if __name__ == "__main__":
    sys.exit(main())
