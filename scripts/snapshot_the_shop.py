#!/usr/bin/env python3
"""
Copies the Target Service's source and deployment into the fixture the GitHub
double serves.

The double stands in for the repository Argus reads and proposes fixes to, so
what it holds decides what Code-Fix can find. It held four files chosen by
hand, and two incidents - the memory leak and the slow canary - are faults in
modules that were not among them. Code-Fix searched for code that was not
there, read until its bounds ran out, and the recordings captured from those
walks are of an agent giving up. The corpus before them was worse: with only
the flag scenario's module in reach, the model proposed a change to *that*,
described as a memory fix, and the suite went green on a fix to nothing.

So the fixture is taken from the shop rather than written about it. A list
chosen by hand is a list that is right until the next scenario, and wrong in a
way nothing reports - the file simply is not there, and an agent that cannot
find code reports that it found no fix.

Run when the shop's source changes:

    uv run python -m scripts.snapshot_the_shop

Both repositories are checked out side by side - here, and on CI - so the shop
is found next door rather than configured. It refuses rather than guesses if it
is not there: a snapshot silently taken of nothing would empty the fixture, and
every code-fix recording would then be of an agent finding an empty repository.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Final

HERE: Final = Path(__file__).resolve().parent.parent
THE_SHOP: Final = HERE.parent / "Argus-Demo-Target-App"

# What the shop is, as far as Argus is concerned: the module tree and the tests
# over it. Both, because a fix to code whose test still asserts the old
# behaviour is a fix that fails the moment anybody runs it - so the tests are
# not context for the change, they are part of it, and a repository that showed
# Code-Fix the one without the other would be asking for a broken pull request.
#
# And how it is deployed, because a fault can live there rather than in code: a
# misconfigured cache is a port in `deploy/values-production.yaml`, and with the
# module tree alone Code-Fix's read of that file at `main` was a 404 in every
# replay, where the paid run that recorded it had read the file.
#
# `tests/target_app/` is deliberately absent. That tree tests the machinery
# that stages incidents - scenarios, generators, flags - which is the harness
# around the shop rather than the shop, and no incident is ever a fault in it.
# It is also three thousand lines for Code-Fix to read past.
THE_SHOP_IS: Final = ("src/io_shop", "tests/io_shop", "deploy")

FIXTURE_DIR: Final = (
    HERE / "test_support" / "github_double" / "src" / "github_double" / "fixture"
)

# Stored with a suffix rather than as `.py`, so nothing in this repo imports,
# lints or typechecks the shop's source by accident - it is data here, and a
# module that is data in one repository and code in another is a module two
# tools disagree about.
NOT_CODE_HERE: Final = ".txt"

# The commit the fixture was taken at, beside it. A stack whose write tier is
# real GitHub points the double's `main` at this sha, because a fix is committed
# onto the commit the read side names and GitHub refuses one it does not hold.
# Written by the snapshot rather than looked up later, so it names the commit
# these files came from however far the shop has moved on since. No `.txt`
# suffix, so the double never serves it as a file of the repository.
SNAPSHOT_COMMIT_FILE: Final = FIXTURE_DIR / "snapshot-commit"


def what_the_shop_holds() -> dict[str, bytes]:
    """Every file of the shop, by the path it has in its own repository, as
    its checked-out commit holds it.

    Keyed by repository path rather than by name, because that is what the
    double serves and what Code-Fix asks for: a fix names
    `src/io_shop/visits.py`, and a fixture that knew the file only as `visits`
    could not answer. It is also the reason the fixture mirrors the tree rather
    than flattening it - two files may share a name across `src` and `tests`,
    and flattened they would be one file with whichever content was copied
    last.

    Every file of each tree, not its Python alone: `deploy/` holds none.

    Read from the commit rather than from the working tree, because the commit
    is what GitHub serves. A checkout on Windows writes every line ending as
    CRLF, so a copy of the working tree was a repository whose every line is a
    byte longer than GitHub's - and a file nobody committed is one GitHub never
    had.
    """
    listed = subprocess.run(
        ["git", "-C", str(THE_SHOP), "ls-tree", "-r", "-z", "--name-only", "HEAD", "--",
         *THE_SHOP_IS],
        check=True, capture_output=True
    ).stdout.decode()

    return {
        path: subprocess.run(["git", "-C", str(THE_SHOP), "show", f"HEAD:{path}"],
                             check=True, capture_output=True).stdout
        for path in sorted(filter(None, listed.split("\0")))
    }


def the_commit_snapshotted() -> str:
    """The sha of the shop's checked-out commit, which `what_the_shop_holds`
    reads from."""
    return subprocess.run(
        ["git", "-C", str(THE_SHOP), "rev-parse", "HEAD"],
        check=True, capture_output=True, text=True
    ).stdout.strip()


def is_pushed(commit: str) -> bool:
    """Whether a branch on the shop's remote holds this commit, so GitHub does."""
    return bool(subprocess.run(
        ["git", "-C", str(THE_SHOP), "branch", "-r", "--contains", commit],
        check=True, capture_output=True, text=True
    ).stdout.strip())


def what_is_missing() -> list[str]:
    """The halves of the shop that are not where this expects them."""
    return [tree for tree in THE_SHOP_IS if not (THE_SHOP / tree).is_dir()]


def main() -> None:
    missing = what_is_missing()
    if missing:
        print(
            f"The shop is not beside this repository: no "
            f"[{', '.join(missing)}] under [{THE_SHOP}].\n"
            f"Both are expected side by side. Nothing was written: an empty "
            f"fixture is a repository Code-Fix would report as having no code "
            f"in it.",
            file=sys.stderr
        )
        sys.exit(1)

    held = what_the_shop_holds()
    commit = the_commit_snapshotted()

    # Cleared rather than written over. A file deleted from the shop would
    # otherwise stay in the fixture for ever, and Code-Fix would keep finding a
    # module the shop no longer has - a snapshot that only ever grows is not a
    # snapshot.
    for stale in FIXTURE_DIR.rglob(f"*{NOT_CODE_HERE}"):
        stale.unlink()

    # Byte for byte, as bytes rather than text. Written as text on Windows, the
    # line endings are translated, and what would land in the fixture is the
    # shop's source with every line a byte longer than the shop has it - a
    # snapshot that is not one, in the one dimension the large-file case
    # actually measures.
    for path, content in held.items():
        into = FIXTURE_DIR / f"{path}{NOT_CODE_HERE}"
        into.parent.mkdir(parents=True, exist_ok=True)
        into.write_bytes(content)

    SNAPSHOT_COMMIT_FILE.write_bytes(f"{commit}\n".encode())

    print(f"{len(held)} files from [{THE_SHOP}] at its checked-out commit [{commit}]:")
    for path in held:
        print(f"  {path}")

    # Warned rather than refused: the double serves an unpushed snapshot as
    # well as any, and only a stack whose write tier is real GitHub needs the
    # commit to be there.
    if not is_pushed(commit):
        print(
            f"[{commit}] is on no branch of the shop's remote, so GitHub does not "
            f"hold it: push it before running a stack whose write tier is real "
            f"GitHub.",
            file=sys.stderr
        )


if __name__ == "__main__":
    main()
