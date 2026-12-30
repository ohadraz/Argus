"""Whether the double still answers Argus's other seven reads the way GitHub does.

The comparison is `test_github_double.py`'s. These are the rest of what the two
tiers read: the listing, one file, the whole source, where a branch points - by
the commits API and by the git one - the tree a commit holds, and the pull
requests open from a branch.

Both are asked about one commit of the Target Service's own repository, whose
files the double is staged with, so what they say can be compared rather than
how they say it. Every field the double answers with has to be one GitHub
answers with, saying the same. Fields GitHub sends and the double does not are
not looked at: the double answers the part of GitHub that Argus reads. Two
things cannot be the same, and are compared another way - what the double makes
up for itself, a tree's sha and a proposal's number, and where its `main`
points, which is at its own fixture.

What each says of something that is not there is compared by its status alone.
The words are GitHub's own, and nothing reads them.

Its writes are not compared: they would open branches and pull requests in a
real repository.

Read-only against a public repository, so this is behind the free contract
session (`nox -s contract`) and needs only a read token.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from functools import cache
from typing import Any, Final

import httpx2
import pytest
from argus_testkit import Assertion, Scenario, all_of, calling
from code_host.github import GitHubReads, GitHubReadSettings
from core import AUTHORIZATION_HEADER, BEARER_SCHEME
from github_double.repository import DEFAULT_BASE_BRANCH
from github_double.server import DEFAULT_BASE_URL

from tests.e2e.framework.deployments import THE_CACHE_PORT_MOVED
from tests.framework.repository import the_shops_repository

# Any commit of the shop would do. This one is on its `main`, so it is never
# collected, and what it holds can never change.
SOME_COMMIT: Final = THE_CACHE_PORT_MOVED.after
SOME_FILE: Final = "src/io_shop/summary_cache.py"
SOME_DIRECTORY: Final = "src"

NO_SUCH_FILE: Final = "no/such/file.py"
NO_SUCH_REF: Final = "no-such-ref"
# A sha in shape and no commit's, so it is refused for naming nothing rather
# than for what it looks like.
NO_SUCH_COMMIT: Final = "0" * 40

# Where the double is asked. It takes any owner and repository for its own.
A_REPOSITORY_AT_THE_DOUBLE: Final = "some-owner/some-repository"

REQUEST_TIMEOUT_SECONDS: Final = 30.0

# The most GitHub lists on one page.
EVERY_ON_A_PAGE: Final = "100"

# How much of a value that differs is quoted in a failure. A file's content is
# one of them, and whole it buries everything else the failure says.
ENOUGH_TO_SEE_HOW_IT_DIFFERS: Final = 80

needs_a_real_repository = pytest.mark.skipif(
    not GitHubReadSettings().github_read_token,
    reason="no GITHUB_READ_TOKEN: the real half of the contract cannot be checked"
)


@dataclass(frozen=True)
class _Host:
    """One of the two parties: where it answers, and for which repository."""

    api_url: str
    repository: str
    token: str

    def asked(self, path: str, **query: str) -> httpx2.Response:
        """What it answers `path` of its repository with, whatever that is."""
        return httpx2.get(
            f"{self.api_url}/repos/{self.repository}{path}",
            params=query,
            headers={AUTHORIZATION_HEADER: f"{BEARER_SCHEME} {self.token}"},
            timeout=REQUEST_TIMEOUT_SECONDS,
            follow_redirects=True
        )

    def said(self, path: str, **query: str) -> Any:
        """What it answers `path` with, where it answers at all."""
        return self.asked(path, **query).raise_for_status().json()

    def source_as_the_read_tier_reads_it(self, commit: str) -> dict[str, str]:
        """Every file of its repository at `commit`, by path."""
        with closing(GitHubReads(GitHubReadSettings(
            github_api_url=self.api_url,
            github_read_token=self.token
        ))) as host:
            return host.source_at(commit, repository=self.repository)


# Named only where there is a token to read it with: without one every case here is
# skipped, and a machine that declares no repository still has to collect them.
GITHUB: Final = _Host(
    api_url=GitHubReadSettings().github_api_url,
    repository=the_shops_repository().name if GitHubReadSettings().github_read_token else "",
    token=GitHubReadSettings().github_read_token
)
THE_DOUBLE: Final = _Host(
    api_url=DEFAULT_BASE_URL,
    repository=A_REPOSITORY_AT_THE_DOUBLE,
    token="the-double-never-reads-this"
)


@pytest.mark.contract
@needs_a_real_repository
@pytest.mark.parametrize(("path", "query"), [
    pytest.param(f"/git/trees/{SOME_COMMIT}", {"recursive": "1"}, id="every path at a commit"),
    pytest.param(f"/contents/{SOME_FILE}", {"ref": SOME_COMMIT}, id="one file"),
    pytest.param(f"/contents/{SOME_DIRECTORY}", {"ref": SOME_COMMIT},
                 id="a directory asked for as a file"),
    pytest.param(f"/commits/{SOME_COMMIT}", {}, id="the commit a sha names")
])
def test_what_the_double_says_of_a_commit_is_what_github_says_of_it(
    path: str, query: dict[str, str]
) -> None:
    Scenario() \
        .given(calling(_the_double_holds_the_commit)) \
        .when(lambda: GITHUB.said(path, **query)) \
        .then(_it_says_everything_the_double_does(lambda: THE_DOUBLE.said(path, **query)))


@pytest.mark.contract
@needs_a_real_repository
def test_the_whole_source_reads_the_same_from_the_double_as_from_github() -> None:
    # As the read tier reads it, since an archive's bytes are never the same
    # twice. What can drift is the wrapping: GitHub puts the repository in a
    # directory of its own, and the reader takes exactly one off every path.
    Scenario() \
        .given(calling(_the_double_holds_the_commit)) \
        .when(_the_source_at_github) \
        .then(all_of(
            _it_holds_some_file(),
            _it_is_the_source(
                lambda: THE_DOUBLE.source_as_the_read_tier_reads_it(SOME_COMMIT))
        ))


@pytest.mark.contract
@needs_a_real_repository
@pytest.mark.parametrize("host", [
    pytest.param(GITHUB, id="github"), pytest.param(THE_DOUBLE, id="the double")
])
def test_both_ways_of_asking_where_a_branch_points_name_one_commit(host: _Host) -> None:
    # The two `main`s are different commits, so each party is held to itself:
    # the branch's ref under its full name, at the commit the other API names.
    Scenario() \
        .given(calling(_the_double_holds_the_commit)) \
        .when(lambda: host.said(f"/git/ref/heads/{DEFAULT_BASE_BRANCH}")) \
        .then(_it_is_the_branch_at(
            lambda: host.said(f"/commits/heads/{DEFAULT_BASE_BRANCH}")["sha"]
        ))


@pytest.mark.contract
@needs_a_real_repository
def test_a_commit_names_its_tree_at_the_double_as_at_github() -> None:
    # The tree's sha is the double's own, so each answer is compared with it
    # replaced by whether it is one.
    path = f"/git/commits/{SOME_COMMIT}"

    Scenario() \
        .given(calling(_the_double_holds_the_commit)) \
        .when(lambda: _with_its_tree_as_a_shape(GITHUB.said(path))) \
        .then(_it_says_everything_the_double_does(
            lambda: _with_its_tree_as_a_shape(THE_DOUBLE.said(path))
        ))


@pytest.mark.contract
@needs_a_real_repository
def test_a_proposal_is_listed_by_the_double_as_github_lists_it() -> None:
    # The last pull request opened there from one of its own branches, opened
    # again at the double: the same branch, title, body and draft, found by the
    # same filter. Any state, since GitHub's are closed by now and the double
    # never closes one.
    real = _the_last_pull_request_at_github()
    branch, base = real["head"]["ref"], real["base"]["ref"]

    Scenario() \
        .given(
            calling(_the_double_holds_the_commit),
            calling(lambda: _the_double_was_proposed(real))
        ) \
        .when(lambda: _the_pulls_from(GITHUB, branch, base)) \
        .then(_it_says_everything_the_double_does(
            lambda: _the_pulls_from(THE_DOUBLE, branch, base)
        ))


@pytest.mark.contract
@needs_a_real_repository
def test_a_branch_nothing_was_proposed_from_lists_no_pull_request_at_either() -> None:
    Scenario() \
        .given(calling(_the_double_holds_the_commit)) \
        .when(lambda: [
            _the_pulls_from(host, NO_SUCH_REF, DEFAULT_BASE_BRANCH)
            for host in (GITHUB, THE_DOUBLE)
        ]) \
        .then(_neither_lists_any())


@pytest.mark.contract
@needs_a_real_repository
@pytest.mark.parametrize(("path", "query"), [
    pytest.param(f"/git/trees/{NO_SUCH_REF}", {"recursive": "1"}, id="the paths at no ref"),
    pytest.param(f"/contents/{NO_SUCH_FILE}", {"ref": SOME_COMMIT}, id="no file"),
    pytest.param(f"/contents/{SOME_FILE}", {"ref": NO_SUCH_REF}, id="a file at no ref"),
    pytest.param(f"/tarball/{NO_SUCH_REF}", {}, id="the source at no ref"),
    pytest.param(f"/commits/heads/{NO_SUCH_REF}", {}, id="the head of no branch"),
    pytest.param(f"/commits/{NO_SUCH_COMMIT}", {}, id="no commit"),
    pytest.param(f"/git/ref/heads/{NO_SUCH_REF}", {}, id="the ref of no branch"),
    pytest.param(f"/git/commits/{NO_SUCH_COMMIT}", {}, id="the tree of no commit")
])
def test_what_is_not_there_is_refused_by_the_double_as_github_refuses_it(
    path: str, query: dict[str, str]
) -> None:
    Scenario() \
        .given(calling(_the_double_holds_the_commit)) \
        .when(lambda: GITHUB.asked(path, **query).status_code) \
        .then(_it_is_the_double_s_refusal(path, query))


def _the_double_holds_the_commit() -> None:
    """The double staged with every file GitHub has at the commit."""
    httpx2.post(
        f"{DEFAULT_BASE_URL}/double-control/stage-commit",
        json={"sha": SOME_COMMIT, "files": _the_source_at_github(), "parents": []},
        timeout=REQUEST_TIMEOUT_SECONDS
    ).raise_for_status()


@cache
def _the_source_at_github() -> dict[str, str]:
    """Every file at the commit. Downloaded once: a commit cannot change."""
    return GITHUB.source_as_the_read_tier_reads_it(SOME_COMMIT)


def _the_last_pull_request_at_github() -> dict[str, Any]:
    """The newest pull request from a branch of the repository itself. One from a
    fork is filtered by its own owner, which the write tier never asks by. GitHub
    takes a repository's name in any case, so it is compared casefolded."""
    listed: list[dict[str, Any]] = GITHUB.said("/pulls", state="all", per_page=EVERY_ON_A_PAGE)
    own = [
        pull for pull in listed
        if ((pull["head"]["repo"] or {}).get("full_name") or "").casefold()
        == GITHUB.repository.casefold()
    ]

    if not own:
        pytest.fail("Expected GitHub to have some pull request from one of the repository's own "
                    f"branches to compare with, it lists none among its last {len(listed)}.")

    return own[0]


def _the_double_was_proposed(real: dict[str, Any]) -> None:
    """The pull request opened at the double as Argus opens one: a branch at a
    commit it holds, then the proposal from it."""
    for path, body in (
        ("/git/refs", {"ref": f"refs/heads/{real['head']['ref']}", "sha": SOME_COMMIT}),
        ("/pulls", {
            "title": real["title"],
            "body": real["body"],
            "head": real["head"]["ref"],
            "base": real["base"]["ref"],
            "draft": real["draft"]
        })
    ):
        httpx2.post(f"{DEFAULT_BASE_URL}/repos/{A_REPOSITORY_AT_THE_DOUBLE}{path}", json=body,
                    timeout=REQUEST_TIMEOUT_SECONDS).raise_for_status()


def _the_pulls_from(host: _Host, branch: str, base: str) -> list[dict[str, Any]]:
    """The pull requests from `branch` onto `base`, asked for by the filter the
    write tier asks by, with what each party numbers for itself left as a shape."""
    owner = host.repository.split("/")[0]
    listed = host.said("/pulls", head=f"{owner}:{branch}", base=base, state="all")

    return [
        {
            **pull,
            "number": type(pull["number"]).__name__,
            "html_url": "its own page" if pull["html_url"].endswith(
                f"/{host.repository}/pull/{pull['number']}"
            ) else pull["html_url"]
        }
        for pull in listed
    ]


def _with_its_tree_as_a_shape(commit: dict[str, Any]) -> dict[str, Any]:
    sha = commit["tree"]["sha"]
    is_one = len(sha) == 40 and set(sha) <= set("0123456789abcdef")

    return {**commit, "tree": {"sha": "a sha" if is_one else sha}}


def _it_says_everything_the_double_does(at_the_double: Callable[[], Any]) -> Assertion[Any]:
    def assertion(from_github: Any) -> bool:
        apart = _where_they_part(from_github, at_the_double(), at="the answer")

        if apart:
            raise AssertionError(
                f"Expected everything the double says to be what GitHub says, and "
                f"{'; '.join(apart[:5])} ({len(apart)} in all)."
            )

        return True

    return assertion


def _where_they_part(github: Any, double: Any, at: str) -> list[str]:
    """Every place the double says something GitHub does not, a field or an
    entry at a time, down to the values."""
    if isinstance(github, dict) and isinstance(double, dict):
        return [
            apart
            for name, said in double.items()
            for apart in (
                _where_they_part(github[name], said, f"{at}.{name}") if name in github
                else [f"{at}.{name} is no field of GitHub's"]
            )
        ]

    if isinstance(github, list) and isinstance(double, list):
        if len(github) != len(double):
            return [f"{at} holds [{len(github)}] entries at GitHub and [{len(double)}] at the "
                    f"double"]

        return [
            apart
            for index, (real, stood_in) in enumerate(zip(github, double, strict=True))
            for apart in _where_they_part(real, stood_in, f"{at}[{index}]")
        ]

    if github == double:
        return []

    return [f"{at} is [{_the_start_of(github)}] at GitHub and [{_the_start_of(double)}] at the "
            f"double"]


def _the_start_of(value: Any) -> str:
    said = repr(value)

    return said if len(said) <= ENOUGH_TO_SEE_HOW_IT_DIFFERS else (
        f"{said[:ENOUGH_TO_SEE_HOW_IT_DIFFERS]}... {len(said)} characters"
    )


def _it_holds_some_file() -> Assertion[dict[str, str]]:
    """Without this the comparison holds vacuously: the double is staged with
    what GitHub answered, so nothing from one is nothing from the other."""
    def assertion(from_github: dict[str, str]) -> bool:
        if SOME_FILE not in from_github:
            raise AssertionError(
                f"Expected GitHub's source at [{SOME_COMMIT}] to hold [{SOME_FILE}], it holds "
                f"{sorted(from_github)}."
            )

        return True

    return assertion


def _it_is_the_source(at_the_double: Callable[[], dict[str, str]]) -> Assertion[dict[str, str]]:
    def assertion(from_github: dict[str, str]) -> bool:
        stood_in = at_the_double()
        apart = sorted(
            path for path in {*from_github, *stood_in}
            if from_github.get(path) != stood_in.get(path)
        )

        if apart:
            raise AssertionError(
                f"Expected the double's source to read as GitHub's, and these differ: {apart}."
            )

        return True

    return assertion


def _it_is_the_branch_at(the_commit: Callable[[], str]) -> Assertion[dict[str, Any]]:
    def assertion(ref: dict[str, Any]) -> bool:
        said = (ref["ref"], ref["object"]["sha"])
        expected = (f"refs/heads/{DEFAULT_BASE_BRANCH}", the_commit())

        if said != expected:
            raise AssertionError(f"Expected the branch's ref to be {expected}, it is {said}.")

        return True

    return assertion


def _neither_lists_any() -> Assertion[list[list[dict[str, Any]]]]:
    def assertion(listed: list[list[dict[str, Any]]]) -> bool:
        if listed != [[], []]:
            raise AssertionError(
                f"Expected no pull request from [{NO_SUCH_REF}] at GitHub or at the double, "
                f"they list {listed}."
            )

        return True

    return assertion


def _it_is_the_double_s_refusal(path: str, query: dict[str, str]) -> Assertion[int]:
    def assertion(at_github: int) -> bool:
        at_the_double = THE_DOUBLE.asked(path, **query).status_code

        if at_github != at_the_double or at_github < httpx2.codes.BAD_REQUEST:
            raise AssertionError(
                f"Expected [{path}] asked with {query} to be refused by both alike: GitHub answers "
                f"[{at_github}] and the double [{at_the_double}]."
            )

        return True

    return assertion
