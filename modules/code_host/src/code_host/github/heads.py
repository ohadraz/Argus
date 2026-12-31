"""Where a branch currently points (spec §11).

What a catch-up pass asks when nothing has told it anything. A push webhook
records where the repository went, but a deployment that has never received a
delivery - no tunnel, a webhook nobody configured, a secret that does not
match - has no record at all, and an index that waited to be told would then
never be built.

That is the difference between a reconciler and an edge-triggered handler
wearing the name: desired state is a fact about the repository, and where it
cannot be remembered it can be asked for.

It is asked on a timer, so it is asked as GitHub asks of a loop: with the last
answer's `ETag`, which under a token makes "not modified" cost none of the hour's
requests. Without a token it costs one all the same (docs.github.com, "Best practices
for using the REST API"), and how many there are is said (`the_looks_an_hour`).

One call, one string. Deliberately not a way to read anything - the answer is
a commit id, and everything that reads code at a commit is elsewhere here.
"""

from __future__ import annotations

from typing import Final

from http_applying import raise_for_status
from pydantic import Field

from code_host.github.answers import GitHubsShape, what_went_wrong
from code_host.github.api import GitHubApi
from code_host.github.headers import headers_for
from code_host.github.outages import unread
from code_host.github.settings import GITHUB_S_OWN_ADDRESS, GitHubReadSettings, the_address_of

SHA_FIELD: Final = "sha"

# How a branch is named to an endpoint that also takes tags and commit ids. A
# bare name would leave the API to choose, and a repository holding a `main`
# tag from some release would have the index built at whatever that tag froze
# rather than at what is deployed.
BRANCH_REF_PREFIX: Final = "heads/"

# How many requests GitHub answers in an hour at one address, for everybody there who
# asks without a token (docs.github.com, "Rate limits for the REST API").
REQUESTS_AN_HOUR_WITHOUT_A_TOKEN: Final = 60


class _Commit(GitHubsShape):
    """GitHub's answer for a commit, for the one field read here: its id."""

    sha: str = Field(alias=SHA_FIELD)


def the_head_of(branch: str,
                settings: GitHubReadSettings,
                github: GitHubApi,
                *,
                repository: str) -> str:
    """The commit `branch` points at.

    Raises `RepositoryUnreadable` rather than answering emptily. Nothing
    sensible is available instead: an empty string compared against the
    indexed commit would differ from it, and a catch-up pass would then try to
    build an index at a commit that does not exist, every pass, forever. An
    answer that names no commit, or a null one, is refused for the same reason.
    """
    url = f"{the_address_of(repository, settings)}/commits/{BRANCH_REF_PREFIX}{branch}"

    try:
        response = github.get_if_changed(url, headers=headers_for(settings))
        raise_for_status(response)

        return _Commit.model_validate(response.json()).sha
    except Exception as error:
        raise unread(
            f"could not read where [{branch}] points in "
            f"[{repository}]: {what_went_wrong(error)}",
            error
        ) from error


def the_looks_an_hour(settings: GitHubReadSettings) -> int | None:
    """How often in an hour a branch that has not moved may be asked after: GitHub's
    own number where there is no token, and `None` where there is one, since such an
    answer is then not counted - or where the address is another than GitHub's own,
    whose limits are its operator's."""
    if settings.github_read_token or settings.github_api_url.rstrip("/") != GITHUB_S_OWN_ADDRESS:
        return None

    return REQUESTS_AN_HOUR_WITHOUT_A_TOKEN
