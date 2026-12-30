"""Whether a branch or a commit contains a commit - whether the commit is in
its history, in git's own word for it (`git branch --contains`).

What Code-Fix is told before it reads anything, asked at the commit of the
branch it reads every file at. The revision running when the alert fired may
never have been merged into that branch - deployed from a branch of its own, so
the files read are not the files that ran. Asked rather than assumed either
way: a caveat said on every incident is one said on the ordinary case, where
the branch contains what ran.

GitHub answers it as part of a comparison, from where the second commit stands
to the first. Beside `comparing.py` rather than inside it, because that one
answers what changed and this one answers how two commits stand, and neither
reads the other's half of the answer.
"""

from __future__ import annotations

from typing import Final

import httpx2
from http_applying import raise_for_status

from code_host.github.answers import text_in, what_went_wrong
from code_host.github.comparing import AHEAD, BETWEEN, IDENTICAL, RELATION_FIELD
from code_host.github.headers import headers_for
from code_host.github.outages import unread
from code_host.github.reading import HttpGet
from code_host.github.settings import GitHubReadSettings

CONTAINING_TIMEOUT_SECONDS: Final = 10.0


def the_branch_contains(ref: str,
                        revision: str,
                        settings: GitHubReadSettings,
                        get: HttpGet = httpx2.get,
                        *,
                        repository: str) -> bool:
    """Whether `revision` is in `ref`'s history, a branch or a commit.

    Compared from the revision to the ref, and the order is the answer:
    reversed, `ahead` would say the revision had moved past the ref.

    Raises `RepositoryUnreadable` rather than answering `False`. Told that what
    ran is not on the branch, Code-Fix hedges every claim it makes about the
    code, and a repository nobody could reach established no such thing. Nor
    did an answer that does not say how the two stand.
    """
    url = (
        f"{settings.github_api_url}/repos/{repository}"
        f"/compare/{revision}{BETWEEN}{ref}"
    )

    try:
        response = get(url, headers=headers_for(settings), timeout=CONTAINING_TIMEOUT_SECONDS)
        raise_for_status(response)
        relation = text_in(response.json(), RELATION_FIELD)
    except Exception as error:
        raise unread(
            f"could not tell whether [{ref}] contains [{revision}] in "
            f"[{repository}]: {what_went_wrong(error)}",
            error
        ) from error

    # The two of the four words that put the revision in the ref's history: the
    # ref has moved past it, or is it.
    return relation in (AHEAD, IDENTICAL)
