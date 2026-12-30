"""Where a branch currently points (spec §11).

What a catch-up pass asks when nothing has told it anything. A push webhook
records where the repository went, but a deployment that has never received a
delivery - no tunnel, a webhook nobody configured, a secret that does not
match - has no record at all, and an index that waited to be told would then
never be built.

That is the difference between a reconciler and an edge-triggered handler
wearing the name: desired state is a fact about the repository, and where it
cannot be remembered it can be asked for.

One call, one string. Deliberately not a way to read anything - the answer is
a commit id, and everything that reads code at a commit is elsewhere here.
"""

from __future__ import annotations

from typing import Final

import httpx2
from http_applying import raise_for_status
from pydantic import Field

from code_host.github.answers import GitHubsShape, what_went_wrong
from code_host.github.headers import headers_for
from code_host.github.outages import unread
from code_host.github.reading import HttpGet
from code_host.github.settings import GitHubReadSettings

SHA_FIELD: Final = "sha"

# How a branch is named to an endpoint that also takes tags and commit ids. A
# bare name would leave the API to choose, and a repository holding a `main`
# tag from some release would have the index built at whatever that tag froze
# rather than at what is deployed.
BRANCH_REF_PREFIX: Final = "heads/"

HEAD_TIMEOUT_SECONDS: Final = 10.0


class _Commit(GitHubsShape):
    """GitHub's answer for a commit, for the one field read here: its id."""

    sha: str = Field(alias=SHA_FIELD)


def the_head_of(branch: str,
                settings: GitHubReadSettings,
                get: HttpGet = httpx2.get,
                *,
                repository: str) -> str:
    """The commit `branch` points at.

    Raises `RepositoryUnreadable` rather than answering emptily. Nothing
    sensible is available instead: an empty string compared against the
    indexed commit would differ from it, and a catch-up pass would then try to
    build an index at a commit that does not exist, every pass, forever. An
    answer that names no commit, or a null one, is refused for the same reason.
    """
    url = (
        f"{settings.github_api_url}/repos/{repository}"
        f"/commits/{BRANCH_REF_PREFIX}{branch}"
    )

    try:
        response = get(
            url, headers=headers_for(settings), timeout=HEAD_TIMEOUT_SECONDS
        )
        raise_for_status(response)

        return _Commit.model_validate(response.json()).sha
    except Exception as error:
        raise unread(
            f"could not read where [{branch}] points in "
            f"[{repository}]: {what_went_wrong(error)}",
            error
        ) from error
