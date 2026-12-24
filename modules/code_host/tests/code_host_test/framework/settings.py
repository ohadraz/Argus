"""The settings these suites reach GitHub under."""

from __future__ import annotations

from typing import Final

from argus_testkit import as_handed
from code_host.github import GitHubReadSettings, GitHubSettings

# The repository a case asks about where which one is beside its point.
DONT_CARE_REPOSITORY: Final = "dont-care/dont-care"

# The one the settings name, which no adapter reads: each call says which
# repository it is about, so a request addressed here took it from the settings.
_THE_REPOSITORY_NO_REQUEST_IS_ABOUT: Final = "some-owner/named-by-the-settings-alone"


def some_settings(api_url: str = "https://api.github.invalid",
                  read_token: str = "ghp_dont-care-token") -> GitHubReadSettings:
    """One credential, which never reaches GitHub.

    The credential is the reading one: these settings cannot push, which is
    the boundary the read settings exist to hold rather than a naming
    preference.

    The host is deliberately unresolvable: every test here injects its own
    transport, so a request that escaped the double would fail as a connection
    error rather than quietly succeed against something real.
    """
    return as_handed(GitHubReadSettings)(
        github_api_url=api_url,
        github_repository=_THE_REPOSITORY_NO_REQUEST_IS_ABOUT,
        github_read_token=read_token
    )


def some_repository_settings(api_url: str = "https://api.github.invalid",
                             token: str = "ghp_dont-care-token",
                             retries: int = 0,
                             retry_wait_ms: int = 0) -> GitHubSettings:
    """The settings both halves of Code-Fix's act write under - one credential
    that pushes, and the retry policy.

    No retries unless a test asks for them, so a test about a refusal or an
    unreachable repository makes the one request it is about - and a test that
    asks waits nothing between them.
    """
    return as_handed(GitHubSettings)(
        github_api_url=api_url,
        github_repository=_THE_REPOSITORY_NO_REQUEST_IS_ABOUT,
        github_token=token,
        github_write_retries=retries,
        github_write_retry_wait_ms=retry_wait_ms
    )
