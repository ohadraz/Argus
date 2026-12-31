"""Where a deployed revision can be read, as a person opens it.

A deployment platform names the repository it synced from by the address it
clones, which is not the address a reader opens. On GitHub the two are close:
the clone address over HTTPS, less its `.git` - and the commit and the
directory at that commit are pages under it. A host whose pages this does not
know gets no addresses at all, rather than ones that lead nowhere. A file at that
commit is a page under it too, its path after the address its files open at.

Which repository an address is, and which directory a deployment came from, are not said
here: both are known where no page is (`test_naming`, and the read tier's deploy history).
"""

from __future__ import annotations

import pytest
from argus_testkit import Scenario, the_answer_was
from code_host.github.pages import where_to_read
from evidence_contract import RevisionPages

SOME_REVISION = "7c3ca00c7528df68d533f6e87acd4f23a55ab342"

# The repository as a reader opens it.
THE_REPOSITORY = "https://github.com/ohadraz/Argus-Demo-Target-App"


@pytest.mark.unit
@pytest.mark.parametrize("cloned_from", [
    "https://github.com/ohadraz/Argus-Demo-Target-App",
    "https://github.com/ohadraz/Argus-Demo-Target-App.git",
    "https://github.com/ohadraz/Argus-Demo-Target-App.git/",
    "git@github.com:ohadraz/Argus-Demo-Target-App.git",
    "ssh://git@ssh.github.com:443/ohadraz/Argus-Demo-Target-App.git",
    "https://GitHub.com/ohadraz/Argus-Demo-Target-App"
], ids=["https", "a url ending in .git", "a url ending in .git and a slash", "ssh",
        "ssh on port 443", "a host in capitals"])
def test_a_revision_on_github_is_opened_at_its_commit_and_its_directory(cloned_from: str) -> None:
    Scenario() \
        .when(
            lambda: where_to_read(cloned_from, SOME_REVISION, "deploy")
        ) \
        .then(
            the_answer_was(RevisionPages(
                repository_address=THE_REPOSITORY,
                revision_address=f"{THE_REPOSITORY}/commit/{SOME_REVISION}",
                files_address=f"{THE_REPOSITORY}/blob/{SOME_REVISION}",
                directory_address=f"{THE_REPOSITORY}/tree/{SOME_REVISION}/deploy"))
        )


@pytest.mark.unit
def test_a_directory_is_opened_by_its_path_without_the_slashes_around_it() -> None:
    Scenario() \
        .when(
            lambda: where_to_read(THE_REPOSITORY, SOME_REVISION, "/apps/shop/")
        ) \
        .then(
            the_answer_was(RevisionPages(
                repository_address=THE_REPOSITORY,
                revision_address=f"{THE_REPOSITORY}/commit/{SOME_REVISION}",
                files_address=f"{THE_REPOSITORY}/blob/{SOME_REVISION}",
                directory_address=f"{THE_REPOSITORY}/tree/{SOME_REVISION}/apps/shop"))
        )


@pytest.mark.unit
@pytest.mark.parametrize("synced_from", [None, "", "/"],
                         ids=["not said", "empty", "a bare slash"])
def test_a_revision_synced_from_the_root_or_from_nowhere_said_has_no_directory_to_open(
    synced_from: str | None
) -> None:
    # The root is the repository itself, which has its own link; and where the
    # platform said nothing there is no directory to name.
    Scenario() \
        .when(
            lambda: where_to_read(THE_REPOSITORY, SOME_REVISION, synced_from)
        ) \
        .then(
            the_answer_was(RevisionPages(
                repository_address=THE_REPOSITORY,
                revision_address=f"{THE_REPOSITORY}/commit/{SOME_REVISION}",
                files_address=f"{THE_REPOSITORY}/blob/{SOME_REVISION}"))
        )


@pytest.mark.unit
@pytest.mark.parametrize("cloned_from", [
    "https://gitlab.example.com/team/shop.git",
    "https://github.some-company.example/team/shop.git"
], ids=["another vendor's", "a company's own GitHub"])
def test_a_repository_on_a_host_whose_pages_are_unknown_has_nothing_to_open(
    cloned_from: str
) -> None:
    Scenario() \
        .when(
            lambda: where_to_read(cloned_from, SOME_REVISION, "deploy")
        ) \
        .then(
            the_answer_was(None)
        )
