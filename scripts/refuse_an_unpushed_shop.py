"""Refuses a paid run whose Target Service is not the one Code-Fix will read.

The scenario is staged from the sibling checkout on this machine; the source
Code-Fix reads comes from GitHub, over the read tier's repository channel.
Those are two different copies, and when they differ the run is asking a model
to fix a world nobody is running. What comes back is not nonsense, which is
what makes it expensive: the model searches correctly for the module the
incident is about, does not find it, and bounds the nearest thing that looks
like the same fault. The answer reads perfectly and is about a dependency the
incident was never about.

Checked rather than remembered, because remembering is what failed: this cost
two paid recordings, and the preflight checklist it should have been on was
read both times.

Two conditions, and both are the same question - is what is on disk what is on
the branch. A dirty tree is a scenario staged from source nobody pushed; a HEAD
that is not the remote tip is source the model cannot fetch. Asked of the remote
directly rather than of `origin/main`, which is only as fresh as the last fetch
and would pass while the push was still missing.

Only for runs against the real repository: under the double the repository is a
fixture the double holds, and nothing about this checkout reaches it. Two
callers, and one check between them: `noxfile.py`, before `e2e`, `record` and
`stack` start anything, and the paid compose demo's `preflight` service, before
its index pass. So the remote is asked over HTTPS, which a container can do with
no SSH key, and every git call trusts the checkout whoever owns it, which a
checkout mounted into a container needs:

    python scripts/refuse_an_unpushed_shop.py [<checkout>]

The checkout defaults to the Target Service's beside this repository. The
branch is the one `TARGET_REPOSITORIES` says is deployed of the checkout's own
repository - as the environment has it, or this repository's `.env` where the
environment has none, which is where Argus's own processes find it under nox. A
declaration that cannot be read, or that does not name the checkout's repository, is
refused: Code-Fix would then read another repository than the one staged, or none.
Exits 0 when the two agree, and 1 with the reason on stderr when they do not. The
standard library only, so it runs wherever there is a Python and a git.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Final

# The Target Service's own checkout, beside this one.
THE_TARGET_SERVICE_REPOSITORY: Final = "Argus-Demo-Target-App"

# Where a deployment declares its repositories, and the two keys of an entry read
# here (`target_repository.DeclaredRepository`, spelled out because this runs where
# no package of Argus's is installed).
_DECLARED_IN: Final = "TARGET_REPOSITORIES"
_REPOSITORY_KEY: Final = "repository"
_BRANCH_KEY: Final = "deployed_branch"

# Where a developer's machine keeps the declaration. Not there in the container the
# paid compose demo runs this in, which is handed the file's settings as its
# environment.
_THE_ENV_FILE: Final = Path(__file__).resolve().parent.parent / ".env"

# A GitHub remote spelled for SSH (`git@github.com:owner/repo.git`), and the
# HTTPS address of the same repository.
_GITHUB_OVER_SSH: Final = re.compile(r"^(?:ssh://)?git@github\.com[:/](?P<path>.+)$")
_GITHUB_OVER_HTTPS: Final = "https://github.com/{path}"

# What a remote's address may hold of whoever asks it: `user:token@`, after the scheme.
_WHO_ASKS: Final = re.compile(r"(?<=://)[^/\s]*@")


def _as_any_platform_wrote_it(shop: Path) -> list[str]:
    """The settings every git call here runs with, for a checkout that another
    platform's git may have written.

    The checkout is trusted whoever owns it: mounted into a container, it belongs
    to a user the container does not have, and git refuses such a repository.
    And its text is compared with line endings normalised (`core.autocrlf=input`):
    Git for Windows checks text out with CRLF by default, and git elsewhere,
    reading that checkout, would call every such file changed.
    """
    return ["-c", f"safe.directory={shop.as_posix()}", "-c", "core.autocrlf=input"]


class Refused(Exception):
    """The checkout is not what the deployed branch says, with the reason why."""


def over_https(remote: str) -> str:
    """The remote as HTTPS, when it is GitHub spelled for SSH; as it is, otherwise."""
    matched = _GITHUB_OVER_SSH.match(remote)

    return _GITHUB_OVER_HTTPS.format(path=matched["path"]) if matched else remote


def with_no_credential(said: str) -> str:
    """`said` with every address in it free of the name and the token it was written
    with, since what is refused goes to a console and into a run's log."""
    return _WHO_ASKS.sub("", said)


def what_is_declared(environment: Mapping[str, str], env_file: Path) -> str:
    """The declaration as `environment` has it or, where it has none, as `env_file`
    does - the order Argus's own settings are read in. Empty where neither has it."""
    if _DECLARED_IN in environment:
        return environment[_DECLARED_IN]

    if not env_file.is_file():
        return ""

    declared = ""

    for line in env_file.read_text(encoding="utf-8").splitlines():
        name, _, value = line.partition("=")

        if name.strip() == _DECLARED_IN:
            declared = value.strip()

    quoted = len(declared) > 1 and declared[0] == declared[-1] and declared[0] in "'\""

    return declared[1:-1] if quoted else declared


def the_deployed_branch_of(remote: str, declared: str) -> str:
    """The branch `declared`, the repositories as a deployment declares them, says is
    deployed of the repository at `remote`.

    Raises `Refused` where `declared` cannot be read, and where it does not name that
    repository."""
    here = remote.removesuffix("/").removesuffix(".git").casefold()

    for name, branch in _each_declared(declared):
        # After a slash, or the colon a remote spelled for SSH has there.
        if here.endswith((f"/{name}".casefold(), f":{name}".casefold())):
            return branch

    raise Refused(
        f"{_DECLARED_IN} has no entry for [{with_no_credential(remote)}], the repository "
        f"this run stages the Target Service from, so Code-Fix would read another one or "
        f"none. Declare it, in the environment or in [{_THE_ENV_FILE}]."
    )


def _each_declared(declared: str) -> list[tuple[str, str]]:
    """Each repository declared and the branch deployed of it. Raises `Refused` for a
    declaration that is not a JSON list of entries holding both."""
    try:
        entries = json.loads(declared or "[]")

        if not isinstance(entries, list):
            raise TypeError(f"it is no list but a {type(entries).__name__}")

        return [(str(entry[_REPOSITORY_KEY]), str(entry[_BRANCH_KEY])) for entry in entries]
    except KeyError as missing:
        raise Refused(
            f"{_DECLARED_IN} has an entry with no {missing}, so there is no telling "
            f"which branch of the Target Service Code-Fix will read."
        ) from missing
    except (ValueError, TypeError) as unreadable:
        raise Refused(
            f"{_DECLARED_IN} is not a JSON list of repositories, so there is no telling "
            f"which branch of the Target Service Code-Fix will read: {unreadable}."
        ) from unreadable


def refuse_an_unpushed(shop: Path, declared: str) -> None:
    """Raises `Refused` unless `shop` is clean and at the tip, on its remote, of the
    branch `declared` says is deployed (`the_deployed_branch_of`), and where the remote
    does not answer."""
    if not (shop / ".git").exists():
        raise Refused(
            f"[{shop}] is not a checkout, so there is no way to tell whether "
            f"what Code-Fix will read is what this run stages. Clone the Target "
            f"Service beside this repository."
        )

    def git(*arguments: str) -> str:
        return subprocess.run(
            ["git", *_as_any_platform_wrote_it(shop), "-C", str(shop), *arguments],
            capture_output=True, text=True, check=True
        ).stdout.strip()

    if git("status", "--porcelain"):
        raise Refused(
            f"[{shop}] has uncommitted changes, so the scenario this run stages "
            f"is not the source Code-Fix will be given. Commit and push them "
            f"first - a paid run against a stale Target Service spends money to "
            f"watch a model fix the wrong file."
        )

    here = git("rev-parse", "HEAD")
    origin = git("remote", "get-url", "origin")
    remote = over_https(origin)
    branch = the_deployed_branch_of(origin, declared)

    try:
        there = git("ls-remote", remote, f"refs/heads/{branch}").split("\t")[0]
    except subprocess.CalledProcessError as unanswered:
        # From nothing, because the error it would name holds the command, and the
        # command holds the remote as it is written.
        raise Refused(
            f"[{with_no_credential(remote)}] did not say where {branch} is, so there is "
            f"no telling whether what Code-Fix will read is what this run stages: "
            f"{with_no_credential(unanswered.stderr.strip())}"
        ) from None

    if here != there:
        raise Refused(
            f"[{shop}] is at [{here[:8]}] and origin/{branch} is at "
            f"[{there[:8] or 'nothing'}], so Code-Fix would read a different "
            f"Target Service from the one this run stages. Push first: the "
            f"module an incident is about is invisible to the model until it is "
            f"on the branch, and what comes back is a confident fix to whatever "
            f"else looked similar."
        )


def main() -> int:
    """Checks the checkout named on the command line, or the sibling one."""
    shop = (Path(sys.argv[1]) if len(sys.argv) > 1
            else Path(__file__).resolve().parent.parent.parent / THE_TARGET_SERVICE_REPOSITORY)

    try:
        refuse_an_unpushed(shop, what_is_declared(os.environ, _THE_ENV_FILE))
    except Refused as refused:
        print(refused, file=sys.stderr)

        return 1

    print(f"[{shop}] is what Code-Fix will read")

    return 0


if __name__ == "__main__":
    sys.exit(main())
