"""What the double remembers: one repository, and what was proposed to it.

Kept apart from the endpoints because the two answer different questions. The
server's job is to speak GitHub's wire shapes; this one's is to be a repository
that behaves like one - a branch points at a commit, a commit points at a tree,
a tree holds files, and a proposal names a branch that exists.

Held in memory and reset between runs. Nothing here is durable on purpose: a
double that remembered yesterday's branches would answer the question "did this
run open a pull request" with the accumulated answer of every run before it,
which is precisely the failure the real API had.

Needs the `git` binary on the path, 2.32 or later: a comparison's patches are
git's own, as GitHub's are.
"""

from __future__ import annotations

import hashlib
import io
import os
import subprocess
import tarfile
import tempfile
from pathlib import Path, PurePosixPath
from typing import Final

from pydantic import BaseModel

# The branch a repository starts on, and the fixture it starts holding: the
# Target Service's own source, copied in by `scripts/snapshot_the_shop.py`.
#
# Taken from the shop rather than written about it, because a list chosen by
# hand is a list that is right until the next scenario. It held four files
# once, and the two incidents whose faults live in modules that were not among
# them - the memory leak in `visits.py`, the canary share in `rollout.py` -
# sent Code-Fix searching for code that was not there until its bounds ran out.
# What that costs is not a red suite: the corpus before it had the model
# proposing a change to the one module it could reach, described as a memory
# fix, and everything went green on a fix to nothing.
#
# Read at import rather than kept as a literal, so a scenario added to the shop
# arrives here by re-running the snapshot and nothing in this file is edited
# for it. A file is stored under the path it has in the shop, with a suffix
# that keeps this repository's tools from reading it as code, and is served at
# that same path - which is the path a fix names.
#
# The tree is mirrored rather than flattened, because the shop's tests come
# with its source: a fix to code whose test still asserts the old behaviour
# fails the moment anybody runs it, so Code-Fix is shown both. Flattened,
# `visits.py` and `test_visits.py` would be fine and two files sharing a name
# across the two trees would silently become one.
_FIXTURE_DIR: Final = Path(__file__).parent / "fixture"

DEFAULT_BASE_BRANCH: Final = "main"
DEFAULT_FILES: Final = {
    stored.relative_to(_FIXTURE_DIR).with_suffix("").as_posix():
        stored.read_text(encoding="utf-8")
    for stored in sorted(_FIXTURE_DIR.rglob("*.txt"))
}

# How the archive names its own root. GitHub wraps a tarball in a directory
# named for the owner, the repository and the commit, and the read tier strips
# exactly one leading segment - so an archive without one loses a real segment
# of every path instead. What that segment says is never read, which is why it
# is nobody's name: the only thing that has to be true is that there is one.
_ARCHIVE_ROOT: Final = "a-repository-at-a-commit"

# GitHub's own words for a file's change in a comparison - the three of its
# seven a content comparison can tell apart.
ADDED_STATUS: Final = "added"
REMOVED_STATUS: Final = "removed"
MODIFIED_STATUS: Final = "modified"

# GitHub's own words for how two commits of a comparison stand to each other,
# read from where `head` stands: past `base`, short of it, the same commit, or
# on another line from it.
AHEAD_STATUS: Final = "ahead"
BEHIND_STATUS: Final = "behind"
IDENTICAL_STATUS: Final = "identical"
DIVERGED_STATUS: Final = "diverged"

# GitHub's patch is git's: three lines of context around each change, each hunk
# headed with the line above it that git's diff driver for the file's language
# picks, and none of the header lines before the first hunk. So it is asked of
# git, with the drivers GitHub switches on - a hand-made diff aligns a block
# among blank lines its own way, and heads a Python hunk with a docstring line
# where GitHub heads it with the `def` it sits in.
_CONTEXT_LINES: Final = 3
_DRIVERS: Final = "*.py diff=python\n"
_HUNK_MARK: Final = "@@"

# What `git diff --no-index` exits with when it has answered: the two sides are
# the same, or they differ.
_GIT_DIFF_ANSWERED: Final = (0, 1)


class Proposal(BaseModel):
    """One pull request, as the double recorded it being opened.

    Kept whole rather than counted, for the reason the Slack double keeps
    messages: what a test wants to know is not "was something proposed" but
    what a reviewer would have been shown - which branch onto which, under what
    title - and a tally could not answer it.
    """

    number: int
    title: str
    body: str
    head: str
    base: str
    draft: bool


class ChangedPath(BaseModel):
    """One path a comparison names: what happened to it, and the change itself.

    The status and the patch are both here because the real API sends both for
    every text file, and a reader of a deployment's diff branches on neither
    being missing - a comparison naming paths alone is one GitHub never sends.
    """

    path: str
    status: str
    patch: str


class Repository:
    """One repository, as much of it as Argus ever touches.

    Refs, commits and trees are separate maps rather than one object graph
    because the API exposes them separately, and the write tier walks them in
    that order: a ref gives a commit, a commit gives a tree, a tree is written
    over. Collapsing them would let the double answer a step the real API would
    have refused.
    """

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        """Back to one branch holding the fixture, and nothing proposed.

        Called between runs rather than at import, so a suite can say when a
        repository is fresh instead of depending on which test imported first.
        """
        self._trees: dict[str, dict[str, str]] = {}
        self._commits: dict[str, str] = {}
        self._parents: dict[str, list[str]] = {}
        self._refs: dict[str, str] = {}
        self.proposals: list[Proposal] = []

        base_tree = self.write_tree(dict(DEFAULT_FILES))
        base_commit = self.write_commit(base_tree, parents=[])
        self._refs[DEFAULT_BASE_BRANCH] = base_commit

    def write_tree(self, files: dict[str, str]) -> str:
        """Stores a tree whole and answers with the sha it was given.

        The sha is derived from the content rather than counted, so that writing
        the same tree twice is the same tree - which is what the real API does,
        and what stops a test asserting on a sha that changes with call order.
        """
        sha = _sha_of("tree", sorted(files.items()))
        self._trees[sha] = files

        return sha

    def write_commit(self, tree: str, parents: list[str]) -> str:
        """Stores a commit pointing at a tree, and answers with its sha."""
        sha = _sha_of("commit", [tree, *parents])
        self._commits[sha] = tree
        self._parents[sha] = list(parents)

        return sha

    def stage_commit(self, sha: str,
                     files: dict[str, str],
                     parents: list[str] | None = None) -> None:
        """Registers a commit under a sha somebody else chose.

        The one place a sha is taken rather than derived, and it exists for the
        one caller that cannot use a derived one: a scenario's deployment
        history names real commits of the Target Service, and nothing here can
        produce those by hashing a tree it made up. Reached over
        `/double-control/stage-commit`, so the case that chose those commits is
        what names them - this double depends on nothing in the workspace and
        would otherwise be keeping a copy of another repository's history.

        The commit holds the files given and nothing else, as a commit holds
        its tree: a path it was not staged with is a 404 at it, as at GitHub,
        where the fixture's copy would answer for a file the commit never had.

        `parents` is the commit's history, as the case knows it: which commit
        it was made on is as much a fact of the scenario as what it holds, and
        it is what a comparison reads to say how two commits stand.
        """
        self._commits[sha] = self.write_tree(dict(files))
        self._parents[sha] = list(parents or [])

    def stage_history_of(self, branch: str, parents: list[str]) -> None:
        """Puts these commits in the history of a branch's head, which keeps
        its sha and its files.

        How a case says a commit it staged is on a branch. The head is not
        moved: the index's catch-up reads where a branch points, and a head
        that moved mid-run would have it catch up to a tree that did not
        change. Only the history the head reaches back through grows.
        """
        head = self.head_of(branch)
        self._parents[head] = [*self._parents.get(head, []), *parents]

    def relation_between(self, base: str, head: str) -> str:
        """How `head` stands to `base`, in GitHub's words - read from history,
        as GitHub reads it, and never from what the two trees hold."""
        was = self._refs.get(base, base)
        now = self._refs.get(head, head)

        if was == now:
            return IDENTICAL_STATUS

        if was in self._history_of(now):
            return AHEAD_STATUS

        if now in self._history_of(was):
            return BEHIND_STATUS

        return DIVERGED_STATUS

    def merge_base_of(self, base: str, head: str) -> str | None:
        """Where the two commits' lines of history part, as git and GitHub find
        it: the common ancestor no other common ancestor has in its history -
        or `None` for two commits with no common ancestor.

        Every commit's own history includes it, so for a head ahead of its base
        this is the base, for one behind it the head, and for the same commit
        that commit. Where more than one qualifies - two lines merged into each
        other - the first by sha, so the answer never turns on call order.
        """
        was = self._refs.get(base, base)
        now = self._refs.get(head, head)
        common = {
            commit for commit in self._history_of(was) & self._history_of(now)
            if commit in self._commits
        }
        nearest = sorted(
            commit for commit in common
            if not any(commit in self._history_of(other) for other in common - {commit})
        )

        return nearest[0] if nearest else None

    def _history_of(self, commit: str) -> set[str]:
        """The commit and every commit it reaches back through."""
        seen: set[str] = set()
        waiting = [commit]

        while waiting:
            each = waiting.pop()

            if each not in seen:
                seen.add(each)
                waiting.extend(self._parents.get(each, []))

        return seen

    def create_ref(self, branch: str, at: str) -> None:
        """Points a new branch at a commit.

        Refuses a branch that exists, which is the one refusal the write tier is
        written against: a re-run proposing the same incident's fix twice has to
        fail here rather than silently move somebody else's branch.
        """
        if branch in self._refs:
            raise BranchAlreadyExists(f"reference already exists: refs/heads/{branch}")

        if at not in self._commits:
            raise NoSuchObject(f"no commit [{at}] to point [{branch}] at")

        self._refs[branch] = at

    def point_branch(self, branch: str, at: str) -> None:
        """Points a branch at a commit, moving it if it exists and creating it
        if it does not.

        The one place a branch moves with no commit made on it, and it exists
        for the one caller that needs a sha somebody else chose at the head of
        `main`: a stack whose write tier is real GitHub. Code-Fix reads its base
        commit off this double's read side and hands it to that write tier, and
        GitHub refuses a sha this double derived. So the stack stages the commit
        the fixture was snapshotted from and points `main` at it, here. Reached
        over `/double-control/point-branch`; a reset puts the branch back.

        Unlike `create_ref`, an existing branch is no refusal: moving one is the
        point. A commit this repository does not hold still is, as at GitHub.
        """
        if at not in self._commits:
            raise NoSuchObject(f"no commit [{at}] to point [{branch}] at")

        self._refs[branch] = at

    def branches(self) -> list[str]:
        """Every branch the repository has, base included.

        The base among them rather than filtered out: what a suite checks is
        what a fix wrote, and "which branches are there" is only an answer if
        the one that was always there is in it.
        """
        return sorted(self._refs)

    def head_of(self, branch: str) -> str:
        """The commit a branch points at."""
        if branch not in self._refs:
            raise NoSuchObject(f"no branch [{branch}]")

        return self._refs[branch]

    def tree_of(self, commit: str) -> str:
        """The tree a commit points at."""
        if commit not in self._commits:
            raise NoSuchObject(f"no commit [{commit}]")

        return self._commits[commit]

    def files_at(self, ref: str) -> dict[str, str]:
        """Every file readable at a ref, which may name a branch or a commit.

        Both, because the two tiers ask differently: the read tier asks for
        `main` and the write tier for the sha it just wrote. A double accepting
        only one of them would fail on whichever the caller happened to use.
        """
        commit = self._refs.get(ref, ref)

        if commit not in self._commits:
            raise NoSuchObject(f"no ref or commit [{ref}]")

        return self._trees[self._commits[commit]]

    def changed_between(self, base: str, head: str) -> list[ChangedPath]:
        """Every path `head` changed since the two refs' lines of history
        parted - arrived, gone or edited - as GitHub lists a comparison.

        From the merge base rather than from `base`, as GitHub lists one: a
        head behind its base changed nothing since then, and a diverged one
        only what its own line did. Two commits with no common ancestor are
        compared tree to tree: no history GitHub holds is staged for that
        pair, and the stacks stage one (a revision never merged, against
        `main`) whose answer no case may lose.

        Content compared rather than tree shas, because a differing tree says
        only that something moved and the caller's whole question is what. Both
        sides go through `files_at`, so either may be named by a branch or by a
        commit, exactly as the real comparison accepts both.

        A path present on one side only counts as changed. The index has to be
        told about a file that went as much as about one that arrived -
        otherwise it answers for years with code the repository no longer has.
        """
        self.files_at(base)
        now = self.files_at(head)
        was = self.files_at(self.merge_base_of(base, head) or base)

        return [
            ChangedPath(
                path=path,
                status=_status_of(path, was, now),
                patch=_patch_between(path, was.get(path, ""), now.get(path, ""))
            )
            for path in sorted({*was, *now})
            if was.get(path) != now.get(path)
        ]

    def written_over(self, base_tree: str, files: dict[str, str]) -> str:
        """A new tree: the base's files, with these written over them.

        Over rather than instead of, which is the whole reason the write tier
        reads the base tree first - a tree built from the patch alone describes
        a repository containing only the files the fix touched.
        """
        if base_tree not in self._trees:
            raise NoSuchObject(f"no tree [{base_tree}] to write over")

        return self.write_tree({**self._trees[base_tree], **files})

    def propose(self, title: str, body: str, head: str, base: str, *, draft: bool) -> Proposal:
        """Opens a pull request, numbered as the repository would number it.

        One counter for the whole repository, climbing and never reused - the
        real API's behaviour, and worth copying precisely because it is the
        behaviour that made a live run expensive. A double that restarted at one
        would hide a suite proposing the same fix five times.

        A head or a base that is no branch is refused as GitHub refuses it: the
        request is understood and invalid, not aimed at something missing.
        """
        if head not in self._refs:
            raise NotABranch(f"no branch [{head}] to propose from")

        if base not in self._refs:
            raise NotABranch(f"no branch [{base}] to propose onto")

        proposal = Proposal(
            number=len(self.proposals) + 1,
            title=title,
            body=body,
            head=head,
            base=base,
            draft=draft
        )
        self.proposals.append(proposal)

        return proposal

    def archive_of(self, ref: str) -> bytes:
        """The repository at a ref, as the tar.gz the read tier searches.

        Built rather than stored, because it is a rendering of the tree and not
        a thing the repository holds - and wrapped in a root directory, since
        the read tier strips one segment from every path on the way in.
        """
        buffer = io.BytesIO()

        with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
            for path, source in sorted(self.files_at(ref).items()):
                held = source.encode()
                member = tarfile.TarInfo(name=f"{_ARCHIVE_ROOT}/{path}")
                member.size = len(held)
                archive.addfile(member, io.BytesIO(held))

        return buffer.getvalue()


class NoSuchObject(Exception):
    """Something was asked for that this repository does not hold - answered as
    a 404, which is what the real API says everywhere but where a commit is
    asked for by a ref, and what both tiers are written to treat as an absence
    rather than a fault."""


class BranchAlreadyExists(Exception):
    """A branch was created twice - answered as a 422, the status the write
    tier's own test seeds to check that a refused branch stops a proposal."""


class NotABranch(Exception):
    """A pull request was asked for from a head, or onto a base, that is no
    branch - answered as a 422, GitHub's status for it."""


def blob_sha_of(source: str) -> str:
    """The sha git gives a file holding this, and so the one GitHub answers with:
    of the content behind git's own header, and of nothing about where it is."""
    held = source.encode()

    return hashlib.sha1(b"blob %d\x00%b" % (len(held), held)).hexdigest()


def _sha_of(kind: str, of: object) -> str:
    """Forty hex characters, derived from what the object is.

    Real-looking on purpose: both tiers pass these back as opaque strings, and
    a double answering `tree-1` would pass every test here and none of the
    assumptions the code makes about what a sha is.
    """
    return hashlib.sha1(f"{kind}:{of}".encode()).hexdigest()


def _status_of(path: str, was: dict[str, str], now: dict[str, str]) -> str:
    """What GitHub calls this path's change, in GitHub's own words.

    Three of its seven, the three a content comparison can tell apart. A rename
    is not among them: the real API detects one by similarity, and a double that
    guessed at it would be guessing differently from GitHub.
    """
    if path not in was:
        return ADDED_STATUS

    if path not in now:
        return REMOVED_STATUS

    return MODIFIED_STATUS


def _patch_between(path: str, was: str, now: str) -> str:
    """The change as GitHub writes it: git's unified hunks, from the first `@@`.

    GitHub omits the header lines a diff starts with - the entry already names
    the file - so everything before the first hunk is dropped here. Kept, every
    walk would read a patch shaped like no patch the real API sends.

    The two sides are written under the file's own suffix, which is what git
    picks a diff driver by. Bytes in and out, so a line ending is compared as
    the commit holds it rather than as this platform would translate it.

    Hermetic: no system or global git configuration is read and no external
    diff tool runs, so a developer's `diff.algorithm` cannot make this double
    answer differently on their machine. Exit 1 is git saying the two differ;
    anything above it is git failing, and is raised rather than answered as an
    empty patch - a file that changed with no change shown.
    """
    suffix = PurePosixPath(path).suffix

    with tempfile.TemporaryDirectory() as scratch:
        held = Path(scratch)
        (held / "drivers").write_text(_DRIVERS, encoding="utf-8")
        (held / f"was{suffix}").write_bytes(was.encode())
        (held / f"now{suffix}").write_bytes(now.encode())

        diffed = subprocess.run(
            ["git", "-c", f"core.attributesFile={(held / 'drivers').as_posix()}",
             "diff", "--no-index", "--no-ext-diff", "--no-color", f"-U{_CONTEXT_LINES}",
             f"was{suffix}", f"now{suffix}"],
            capture_output=True,
            cwd=held,
            env={**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}
        )

    if diffed.returncode not in _GIT_DIFF_ANSWERED:
        raise RuntimeError(
            f"git could not diff [{path}] (exit {diffed.returncode}): "
            f"{diffed.stderr.decode(errors='replace')}"
        )

    lines = diffed.stdout.decode().split("\n")
    first = next((at for at, line in enumerate(lines) if line.startswith(_HUNK_MARK)),
                 len(lines))

    return "\n".join(lines[first:]).rstrip("\n")


repository = Repository()
