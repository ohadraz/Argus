"""Whether the double still compares two commits the way GitHub does.

Every e2e and replay walk reads a deployment's diff from `github_double` and
believes what it says. That belief is checked here the one way it can be: ask
GitHub for a comparison in the Target Service's own repository, ask the double
for one of its own, read both through the code host's GitHub adapter - the
reader the read tier uses - and require the two to read alike.

Alike as that reader reads them, not field by field. The two comparisons are of
different commits and name different files; what every caller depends on is
that each file arrives with a status in GitHub's own vocabulary and with the
change itself, written the way GitHub writes it. A double that sent the name
alone put a `KeyError` where an investigation's evidence should have been, and
no case noticed.

And whether each deployment a scenario stages reads exactly as GitHub reads
it. A recording is captured against GitHub and replayed against the double, so a
staged pair whose patch differs by one hunk header is a replay whose model input
differs from its recording's - which the double's divergence check reports, for
a reason that has nothing to do with the recording.

Read-only against a public repository, so this is behind the free contract
session (`nox -s contract`) and needs only a read token.
"""

from __future__ import annotations

from typing import Any, Final
from uuid import uuid4

import httpx2
import pytest
from argus_testkit import Assertion, Scenario, all_of, calling
from code_host import SourceDifference
from code_host.github import GitHubReads, GitHubReadSettings
from code_host.github.headers import AUTHORIZATION_HEADER, BEARER_SCHEME
from github_double.repository import DEFAULT_BASE_BRANCH, DEFAULT_FILES
from github_double.server import DEFAULT_BASE_URL

from tests.e2e.framework.deployments import (
    EVERY_PAIR,
    DeploymentPair,
    the_deployment_was_staged,
)

# Every status GitHub documents for a file in a comparison (its "diff-entry").
GITHUB_FILE_STATUSES: Final = frozenset({
    "added", "removed", "modified", "renamed", "copied", "changed", "unchanged"
})

# How GitHub begins a patch: at the first hunk, with no file headers above it.
HUNK_HEADER: Final = "@@"

# The head of the real repository's default branch and the commit before it, as
# git spells them - whatever was pushed last is a comparison that changed text.
THE_COMMIT_BEFORE_MAIN: Final = "main~1"
MAIN: Final = "main"

needs_a_real_repository = pytest.mark.skipif(
    not (GitHubReadSettings().github_read_token and GitHubReadSettings().github_repository),
    reason="no GITHUB_READ_TOKEN or GITHUB_REPOSITORY: "
           "the real half of the contract cannot be checked"
)


@pytest.mark.contract
@needs_a_real_repository
def test_a_comparison_reads_the_same_from_the_double_as_from_github() -> None:
    # The deployment-diff channel's whole answer. Each file's status is what
    # tells a reader a module arrived rather than changed, and the patch is
    # what tells them code moved rather than configuration - so a double
    # without either has every walk reading evidence GitHub would never send.
    Scenario() \
        .given(at_github := _the_code_host_at(
            GitHubReadSettings().github_api_url,
            GitHubReadSettings().github_repository,
            GitHubReadSettings().github_read_token
        )) \
        .when(lambda: at_github.difference_between(THE_COMMIT_BEFORE_MAIN, MAIN)) \
        .then(all_of(_it_names_some_file(), _it_reads_as(_the_double_compared())))


@pytest.mark.contract
@needs_a_real_repository
@pytest.mark.parametrize("pair", EVERY_PAIR, ids=lambda pair: pair.after[:7])
@pytest.mark.parametrize("backwards", [
    pytest.param(False, id="before-to-after"),
    pytest.param(True, id="after-to-before")
])
def test_every_staged_deployment_reads_exactly_as_github_compares_it(
    pair: DeploymentPair, *, backwards: bool
) -> None:
    # Exactly, unlike the case above: the same two commits, so the same files
    # in the same order with the same statuses and patches, the same standing
    # of one commit to the other and the same commit their lines part at.
    # Anything less is a replay reading a diff its recording never read. Both
    # ways round, since a deploy back to the earlier commit is the comparison
    # of a head behind its base - which lists nothing since the merge base.
    base, head = (pair.after, pair.before) if backwards else (pair.before, pair.after)

    Scenario() \
        .given(calling(lambda: _the_double_holds(pair))) \
        .when(lambda: _github_compares(base, head)) \
        .then(_it_is_what_the_double_compares(base, head))


@pytest.mark.contract
@needs_a_real_repository
@pytest.mark.parametrize("pair", EVERY_PAIR, ids=lambda pair: pair.after[:7])
def test_every_staged_deployment_stands_to_main_as_it_does_at_github(
    pair: DeploymentPair
) -> None:
    # The fact Code-Fix is told turns on: whether `main` holds what ran. Staged
    # per case as `on_main`, and checked here against the repository it is a
    # fact about. The standing alone - real `main` moves, so how many commits
    # lie between is GitHub's to know and no case's to stage.
    Scenario() \
        .given(calling(lambda: _the_double_holds(pair))) \
        .when(lambda: _github_compares(pair.after, MAIN)["status"]) \
        .then(_it_is_how_the_double_stands(pair))


def _it_is_how_the_double_stands(pair: DeploymentPair) -> Assertion[str]:
    def assertion(at_github: str) -> bool:
        at_the_double = _compared_at(DEFAULT_BASE_URL, "some-owner/some-repository",
                                     pair.after, DEFAULT_BASE_BRANCH, {})["status"]

        if at_github != at_the_double:
            raise AssertionError(
                f"Expected [{pair.after[:7]}] to stand to main at the double as it does "
                f"at GitHub, [{at_github}], and the double says [{at_the_double}]."
            )

        return True

    return assertion


def _the_double_holds(pair: DeploymentPair) -> None:
    httpx2.post(f"{DEFAULT_BASE_URL}/double-control/reset", timeout=10.0).raise_for_status()
    the_deployment_was_staged(pair)()


def _github_compares(base: str, head: str) -> dict[str, Any]:
    return _compared_at(
        GitHubReadSettings().github_api_url,
        GitHubReadSettings().github_repository,
        base,
        head,
        {AUTHORIZATION_HEADER: f"{BEARER_SCHEME} {GitHubReadSettings().github_read_token}"}
    )


def _it_is_what_the_double_compares(base: str, head: str) -> Assertion[dict[str, Any]]:
    def assertion(from_github: dict[str, Any]) -> bool:
        real = _as_compared(from_github)
        stood_in = _as_compared(_compared_at(
            DEFAULT_BASE_URL, "some-owner/some-repository", base, head, {}
        ))

        if real != stood_in:
            raise AssertionError(
                f"Expected the double to compare [{base[:7]}...{head[:7]}] "
                f"exactly as GitHub does, {real}, and it compared {stood_in}."
            )

        return True

    return assertion


def _compared_at(api_url: str,
                 repository: str,
                 base: str,
                 head: str,
                 headers: dict[str, str]) -> dict[str, Any]:
    answered = httpx2.get(
        f"{api_url}/repos/{repository}/compare/{base}...{head}",
        headers=headers,
        timeout=30.0
    )
    answered.raise_for_status()
    compared: dict[str, Any] = answered.json()

    return compared


def _as_compared(
    compared: dict[str, Any]
) -> tuple[str, str | None, list[tuple[str, str, str | None]]]:
    """The standing of the two commits, where their lines part, and each file
    as a reader is handed it."""
    return (
        str(compared["status"]),
        (compared.get("merge_base_commit") or {}).get("sha"),
        [(each["filename"], each["status"], each.get("patch")) for each in compared["files"]]
    )


def _the_double_compared() -> SourceDifference:
    """A comparison at the stand-in, of a commit staged for it.

    One fixture file edited and one file added, so the double is asked about
    both kinds of change a deployment makes. Staged rather than found: the
    double starts with one commit, and a comparison needs two.
    """
    httpx2.post(f"{DEFAULT_BASE_URL}/double-control/reset", timeout=10.0).raise_for_status()

    some_path, some_source = next(iter(DEFAULT_FILES.items()))
    some_commit = uuid4().hex
    httpx2.post(
        f"{DEFAULT_BASE_URL}/double-control/stage-commit",
        json={
            "sha": some_commit,
            "files": {
                **DEFAULT_FILES,
                some_path: f"{some_source}\n# edited by a contract check\n",
                "some_module_a_contract_check_added.py": "print('added')\n"
            }
        },
        timeout=10.0
    ).raise_for_status()

    return _the_code_host_at(
        DEFAULT_BASE_URL, "some-owner/some-repository", "the-double-never-reads-this"
    ).difference_between(DEFAULT_BASE_BRANCH, some_commit)


def _it_names_some_file() -> Assertion[SourceDifference]:
    """The comparison GitHub gave changed something.

    Without this the contract holds vacuously: two comparisons naming no file
    read alike whatever either party would have said about one.
    """
    def assertion(from_github: SourceDifference) -> bool:
        if not from_github.files:
            raise AssertionError(
                f"Expected GitHub to name a changed file between [{from_github.base}] "
                f"and [{from_github.head}], it named none."
            )

        return True

    return assertion


def _it_reads_as(at_the_double: SourceDifference) -> Assertion[SourceDifference]:
    """The two comparisons, as the read tier reads them.

    Not file by file: the two name different files of different commits. What
    is compared is what the read tier hands a model for every file - a status
    GitHub would use, and a patch beginning where GitHub begins one.
    """
    def assertion(from_github: SourceDifference) -> bool:
        real, stood_in = _as_read(from_github), _as_read(at_the_double)

        if real != stood_in:
            raise AssertionError(
                f"Expected every file at the double to read as GitHub's do {sorted(real)}, "
                f"they read {sorted(stood_in)}: "
                f"{[(each.path, each.status, each.patch) for each in at_the_double.files]}."
            )

        return True

    return assertion


def _as_read(difference: SourceDifference) -> set[tuple[str, str]]:
    """Each file's status and patch, as whether GitHub would have said them so."""
    return {
        (
            "a status GitHub uses" if changed.status in GITHUB_FILE_STATUSES
            else f"a status GitHub never uses [{changed.status}]",
            "a patch from the first hunk" if (changed.patch or "").startswith(HUNK_HEADER)
            else "no patch GitHub would send"
        )
        for changed in difference.files
    }


def _the_code_host_at(api_url: str, repository: str, token: str) -> GitHubReads:
    """The code host's adapter as the read tier builds it, reading `repository`
    at `api_url` - GitHub's, or the double's."""
    return GitHubReads(GitHubReadSettings(
        github_api_url=api_url,
        github_repository=repository,
        github_read_token=token
    ))
