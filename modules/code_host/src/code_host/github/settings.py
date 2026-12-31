"""What is needed to reach a repository over GitHub's API, in two settings.

Which repository is in neither: each call says which one it is about, and which one
holds a service is declared in Argus's own settings
(`target_repository.RepositorySettings`).

Two because the two credentials are not interchangeable. The read token reads
source and cannot push; the write token pushes a branch and opens a pull
request, and can never merge one (§13). Read settings with no field for the
second is what lets the source be read from a process that must remain
incapable of writing anywhere - which is the read tier, and the index - and
write settings with no field for the first keep the write tier to the one
credential its writes need.
"""

from __future__ import annotations

from typing import Final, Self
from urllib.parse import urlsplit

from core import AdapterSettings, AddressStr, refuse_two_credentials, without_a_password
from pydantic import Field, model_validator

# The environment variable a service's source paths were once read from, and the
# one whose entries say them now. Refused where set, never read: a setting nobody
# declares is ignored, so whoever set it would go on thinking it narrows what is
# read. GitHub's to refuse because the name is spelled in GitHub's namespace.
RETIRED_SOURCE_PATHS: Final = "GITHUB_SOURCE_PATHS"
THE_REPOSITORIES_DECLARED_IN: Final = "TARGET_REPOSITORIES"

# Where GitHub itself answers, for a deployment that names no other.
GITHUB_S_OWN_ADDRESS: Final = "https://api.github.com"

# Where GitHub's own repositories are cloned from: over HTTPS or SSH, and over SSH where
# only port 443 is open.
GITHUB_S_OWN_HOSTS: Final = frozenset({"github.com", "ssh.github.com"})

# What the API's host has before the host it serves, where the two are not one.
_API_AT: Final = "api."

# The setting the API's address is read from, as whoever set it knows it.
THE_ADDRESS_IS_CONFIGURED_IN: Final = "GITHUB_API_URL"


class GitHubApiSettings(AdapterSettings):
    """Where GitHub's API answers, which every caller of it has to be told."""

    github_api_url: AddressStr = Field(default=GITHUB_S_OWN_ADDRESS)
    # The name a service's source paths once went by. Read only to be refused
    # (`_no_retired_names`): what is read is what the service's entry says, whatever
    # this holds.
    retired_source_paths: str | None = Field(default=None,
                                             validation_alias=RETIRED_SOURCE_PATHS,
                                             exclude=True)

    @model_validator(mode="after")
    def _no_retired_names(self) -> Self:
        """Refuses to start on a setting spelled by a name it no longer has.

        Set at all, empty included: the old name says the deployment meant to
        configure this, and whatever it holds is not what is read.
        """
        if self.retired_source_paths is not None:
            raise ValueError(
                f"{RETIRED_SOURCE_PATHS} is set and is no longer read: the directories "
                f"of a repository that hold a service are said by its entry in "
                f"{THE_REPOSITORIES_DECLARED_IN} now. Take it out"
            )

        return self


def the_address_of(repository: str, settings: GitHubApiSettings) -> str:
    """Where GitHub's API answers for `repository`, which every request about one is
    made under."""
    return f"{settings.github_api_url}/repos/{repository}"


def the_hosts_served(settings: GitHubApiSettings) -> frozenset[str]:
    """The hosts of a clone address that are asked of the API at `settings`: GitHub's own
    two, and the API's own where it is a company's.

    A company's server answers its API under a path of the host it serves
    (`https://HOST/api/v3`). GitHub's cloud answers it at a host of its own, `api.`
    before the one it serves, whether that is github.com or a company's own domain.

    GitHub's own two count whatever the API, because a stack's API is at an address of
    its own. So a deployment from github.com is asked of a company's API where that is
    the one set, though a company's API does not answer for github.com.
    """
    api = urlsplit(settings.github_api_url)
    host = api.hostname or ""

    return GITHUB_S_OWN_HOSTS | {host if api.path.strip("/") else host.removeprefix(_API_AT)}


class GitHubReadSettings(GitHubApiSettings):
    """What is needed to read a repository, and nothing that could change one.

    The credential here reads source and cannot push. That is the boundary
    rather than a naming preference: it is what lets the source be read from a
    process that must remain incapable of writing anywhere (§13) - the same
    argument that keeps the flag evaluation token there and the admin token out.
    """

    github_read_token: str = Field(default="")

    @model_validator(mode="after")
    def _one_credential_at_most(self) -> Self:
        refuse_two_credentials(self.github_api_url, self.github_read_token,
                               address_in=THE_ADDRESS_IS_CONFIGURED_IN,
                               token_in="GITHUB_READ_TOKEN")

        return self


class GitHubSettings(GitHubApiSettings):
    """What the write tier is allowed to know about the host it proposes
    to: where it is, the credential that pushes there, and how often a write
    GitHub failed for a moment is made again, and how long before each.

    No read token: the write tier reads nothing of the repository beyond what
    a write itself asks on the way - the tree of the commit it writes on,
    whether the branch or the proposal already landed - and those go under the
    token that makes the write.
    """

    # Scoped to the repositories Argus was given and to nothing else: "Argus cannot touch
    # its own codebase" is a property of what this token reaches, not of what
    # the agent was told (§15.1). Empty by default for the same reason the admin
    # token is - a misconfigured write server should fail loudly rather than
    # quietly authenticate as nobody. It can never merge what it opens (§13).
    github_token: str = Field(default="")
    # Retries, tries after the first: two is three in all. Made again only where
    # GitHub failed the write for a moment - never reached, or answered with a
    # 5xx; a refusal, a 4xx, is never made again.
    github_write_retries: int = Field(default=2, ge=0)
    github_write_retry_wait_ms: int = Field(default=200, ge=0)

    @model_validator(mode="after")
    def _one_credential_at_most(self) -> Self:
        refuse_two_credentials(self.github_api_url, self.github_token,
                               address_in=THE_ADDRESS_IS_CONFIGURED_IN, token_in="GITHUB_TOKEN")

        return self


def as_a_failure_says_it(url: str) -> str:
    """A `url` of GitHub's API, without a password the configured address may carry."""
    return without_a_password(url, configured_in=THE_ADDRESS_IS_CONFIGURED_IN)
