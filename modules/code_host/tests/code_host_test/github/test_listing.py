"""What files a repository holds at a ref, and what one of them says.

The two primitives Code-Fix localizes a fault with. That is enough to find a bug
in a repository that fits in a context window, and it is deliberately *not*
enough for one that does not - which is the question the index exists to answer,
and which the benchmark is meant to settle rather than assert.

Credential-wise this stays a read: the token named here can read a repository
and cannot write to one, so the read tier's claim - that its process cannot
mutate - survives the repository arriving in it.

Which of the files are the service's own is not this module's to decide, so
every file the tree names comes back; the read tier scopes them.
"""

from __future__ import annotations

import base64
import logging
from typing import Any
from unittest.mock import Mock

import httpx2
import pytest
from argus_testkit.assertions import (
    Assertion,
    all_of,
    an_error_was_raised,
    the_error_mentioned,
)
from argus_testkit.logs import one_record_was_logged
from argus_testkit.scenario import Scenario, attempting
from code_host import RepositoryUnreadable
from code_host.github.headers import ACCEPT_HEADER, GITHUB_MEDIA_TYPE
from code_host.github.listing import (
    BASE64_ENCODING,
    CONTENT_FIELD,
    ENCODING_FIELD,
    ENTRY_TYPE_FIELD,
    FILE_ENTRY_TYPE,
    PATH_FIELD,
    RECURSIVE_PARAMETER,
    RECURSIVELY,
    REF_FIELD,
    TREE_FIELD,
    TRUNCATED_FIELD,
    list_repository_files,
    read_repository_file,
)
from core import AUTHORIZATION_HEADER, BEARER_SCHEME

from code_host_test.framework.assertions import github_was_asked
from code_host_test.framework.requests import (
    an_api_over,
    the_addresses_asked_of,
    the_last_request_to,
)
from code_host_test.framework.settings import DONT_CARE_REPOSITORY, some_settings

DONT_CARE_REF = "main"
DONT_CARE_PATH = "src/io_shop/spend_summary.py"

# What GitHub calls a directory's entry in a tree. The module reads only files'
# entries, so it names no constant for this one.
A_DIRECTORY_ENTRY_TYPE = "tree"

# What GitHub says a file's content is written in where it sends none. The module
# knows only the encoding it can read, so it names no constant for this one.
NO_ENCODING = "none"


@pytest.mark.unit
def test_the_files_of_a_repository_are_listed_from_the_ref_asked_about() -> None:
    some_ref = "main"
    repository = a_repository_holding(
        "src/io_shop/spend_summary.py", "src/io_shop/accounts.py"
    )

    Scenario() \
        .when(
            lambda: list_repository_files(some_ref, some_settings(), an_api_over(repository),
                                          repository=DONT_CARE_REPOSITORY)
        ) \
        .then(
            all_of(
                _the_files_listed_are(
                    ["src/io_shop/spend_summary.py", "src/io_shop/accounts.py"]
                ),
                _a_request_ended_with(
                    repository,
                    f"/git/trees/{some_ref}?{RECURSIVE_PARAMETER}={RECURSIVELY}"
                )
            )
        )


@pytest.mark.unit
def test_the_tree_is_asked_for_whole_rather_than_one_directory_deep() -> None:
    # Asked one level deep, GitHub names a directory's files and stops - and a
    # model is told a file one directory down is not in the repository.
    repository = a_repository_holding("src/io_shop/spend_summary.py")

    Scenario() \
        .when(
            lambda: list_repository_files(DONT_CARE_REF, some_settings(), an_api_over(repository),
                                          repository=DONT_CARE_REPOSITORY)
        ) \
        .then(_the_request_was_asked_with(repository, RECURSIVE_PARAMETER, RECURSIVELY))


@pytest.mark.unit
def test_a_listing_asks_for_the_api_s_own_media_type() -> None:
    # Without it GitHub answers in its default, which it is free to change
    # under this reader.
    repository = a_repository_holding("src/io_shop/spend_summary.py")

    Scenario() \
        .when(
            lambda: list_repository_files(DONT_CARE_REF, some_settings(), an_api_over(repository),
                                          repository=DONT_CARE_REPOSITORY)
        ) \
        .then(_the_request_accepted(repository, GITHUB_MEDIA_TYPE))


@pytest.mark.unit
def test_a_file_read_asks_for_the_api_s_own_media_type() -> None:
    repository = a_repository_whose_file_says("dont care source")

    Scenario() \
        .when(
            lambda: read_repository_file(DONT_CARE_PATH, DONT_CARE_REF, some_settings(),
                                         an_api_over(repository), repository=DONT_CARE_REPOSITORY)
        ) \
        .then(_the_request_accepted(repository, GITHUB_MEDIA_TYPE))


@pytest.mark.unit
def test_every_file_the_repository_holds_is_listed_whatever_directory_it_is_in() -> None:
    # Which directories hold the service is the deployment's to say and the read
    # tier's to apply; a host that decided it would be a second place deciding.
    repository = a_repository_holding(
        "src/io_shop/spend_summary.py", "src/target_app/scenarios.py", "README.md"
    )

    Scenario() \
        .when(
            lambda: list_repository_files(DONT_CARE_REF, some_settings(), an_api_over(repository),
                                          repository=DONT_CARE_REPOSITORY)
        ) \
        .then(_the_files_listed_are(
            ["src/io_shop/spend_summary.py", "src/target_app/scenarios.py", "README.md"]
        ))


@pytest.mark.unit
def test_the_directories_a_repository_contains_are_not_listed_as_files() -> None:
    # The tree answers with both, and a directory is not something anyone can
    # read. Offering one as a file would have Code-Fix spend a call to be told
    # so, and spend it again on the next directory.
    repository = a_repository_holding("src/io_shop/spend_summary.py")
    repository.return_value = _a_tree_answer(
        blobs=["src/io_shop/spend_summary.py"], trees=["src", "src/io_shop"]
    )

    Scenario() \
        .when(
            lambda: list_repository_files(DONT_CARE_REF, some_settings(), an_api_over(repository),
                                          repository=DONT_CARE_REPOSITORY)
        ) \
        .then(
            all_of(
                _the_files_listed_are(["src/io_shop/spend_summary.py"])
            )
        )


@pytest.mark.unit
def test_a_listing_the_repository_could_not_finish_is_not_offered_as_the_whole() -> None:
    # THE ONE THAT MATTERS ON A BIG REPOSITORY. The API truncates a tree it
    # considers too large and says so in a flag beside the entries. A truncated
    # listing read as complete would have Code-Fix conclude that the file it
    # needs does not exist - absence of evidence arriving as evidence of
    # absence, which is the failure this codebase refuses everywhere else.
    repository = a_repository_holding("src/io_shop/spend_summary.py")
    repository.return_value = _a_tree_answer(
        blobs=["src/io_shop/spend_summary.py"], truncated=True
    )

    Scenario() \
        .when(
            attempting(
                lambda: list_repository_files(DONT_CARE_REF, some_settings(),
                                              an_api_over(repository),
                                              repository=DONT_CARE_REPOSITORY)
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(RepositoryUnreadable)
            )
        )


@pytest.mark.unit
def test_a_listing_the_repository_could_not_finish_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # A repository grown past what the API will list, which no retry fixes and
    # which only somebody reading this tier's log would learn.
    repository = a_repository_holding("src/io_shop/spend_summary.py")
    repository.return_value = _a_tree_answer(
        blobs=["src/io_shop/spend_summary.py"], truncated=True
    )

    Scenario() \
        .when(
            attempting(
                lambda: list_repository_files(DONT_CARE_REF, some_settings(),
                                              an_api_over(repository),
                                              repository=DONT_CARE_REPOSITORY)
            )
        ) \
        .then(
            one_record_was_logged(caplog, "code_host.github.listing", logging.WARNING,
                                  "repository listing truncated",
                                  values={"repository": DONT_CARE_REPOSITORY,
                                          "ref": DONT_CARE_REF})
        )


@pytest.mark.unit
def test_an_unreachable_repository_is_not_reported_as_an_empty_one() -> None:
    repository = a_repository_holding("dont/care.py")
    repository.side_effect = httpx2.ConnectError("connection refused")

    Scenario() \
        .when(
            attempting(
                lambda: list_repository_files(DONT_CARE_REF, some_settings(),
                                              an_api_over(repository),
                                              repository=DONT_CARE_REPOSITORY)
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(RepositoryUnreadable)
            )
        )


@pytest.mark.unit
def test_a_file_is_read_as_the_text_it_holds() -> None:
    some_source = "def average_spend_per_item_this_month(account):\n    return 0\n"
    repository = a_repository_whose_file_says(some_source)

    Scenario() \
        .when(
            lambda: read_repository_file(
                DONT_CARE_PATH, DONT_CARE_REF, some_settings(), an_api_over(repository),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(
            all_of(
                _the_file_read_says(some_source)
            )
        )


@pytest.mark.unit
def test_a_file_is_read_from_the_path_and_ref_asked_about() -> None:
    some_path = "src/io_shop/spend_summary.py"
    some_ref = "main"
    repository = a_repository_whose_file_says("dont care source")

    Scenario() \
        .when(
            lambda: read_repository_file(some_path, some_ref, some_settings(),
                                         an_api_over(repository), repository=DONT_CARE_REPOSITORY)
        ) \
        .then(
            all_of(
                _a_request_ended_with(repository,
                                      f"/contents/{some_path}?{REF_FIELD}={some_ref}"),
                _the_request_named_the_ref(repository, some_ref)
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize(("some_path", "as_it_is_asked_for"), [
    ("docs/C# client.md", "docs/C%23%20client.md"),
    ("docs/why?.md", "docs/why%3F.md"),
    ("docs/100%25.md", "docs/100%2525.md")
], ids=["a-hash", "a-question-mark", "a-percent-sign"])
def test_a_file_whose_name_means_something_in_an_address_is_asked_for_by_its_whole_name(
    some_path: str, as_it_is_asked_for: str
) -> None:
    # Unquoted, a `#` or a `?` ends the path there: another file is asked for, or the
    # same one with no ref - and what comes back is read as this one.
    some_ref = "main"
    repository = a_repository_whose_file_says("dont care source")

    Scenario() \
        .when(
            lambda: read_repository_file(some_path, some_ref, some_settings(),
                                         an_api_over(repository), repository=DONT_CARE_REPOSITORY)
        ) \
        .then(
            all_of(
                _a_request_ended_with(repository,
                                      f"/contents/{as_it_is_asked_for}?{REF_FIELD}={some_ref}"),
                _the_request_named_the_ref(repository, some_ref)
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize("some_path", ["../../../another/repository/contents/kuki.py",
                                       "src/../kuki.py", ".."])
def test_a_path_that_leaves_its_directory_is_refused_and_nothing_is_asked(some_path: str) -> None:
    # Put in the address, it would be read as another repository's. A name that only
    # holds two dots is a file's like any other.
    repository = a_repository_whose_file_says("dont care source")

    Scenario() \
        .when(
            attempting(lambda: read_repository_file(
                some_path, DONT_CARE_REF, some_settings(), an_api_over(repository),
                repository=DONT_CARE_REPOSITORY
            ))
        ) \
        .then(
            all_of(
                an_error_was_raised(RepositoryUnreadable),
                the_error_mentioned("a path is written from the repository's root"),
                github_was_asked(repository.get, times=0)
            )
        )


@pytest.mark.unit
def test_a_file_whose_name_holds_two_dots_is_read() -> None:
    some_source = "dont care source"
    repository = a_repository_whose_file_says(some_source)

    Scenario() \
        .when(
            lambda: read_repository_file(
                "docs/v1..v2.md", DONT_CARE_REF, some_settings(), an_api_over(repository),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(_the_file_read_says(some_source))


@pytest.mark.unit
def test_the_repository_is_read_under_a_credential_that_cannot_write() -> None:
    # The read tier's whole claim, restated for a new channel: this process
    # holds nothing that could change the repository it is reading. A token
    # that could push would make `argus-read-mcp` capable of mutation, which is
    # the one thing the tier split exists to prevent (§13).
    some_read_token = "ghp_some-read-only-token"
    repository = a_repository_whose_file_says("dont care source")

    Scenario() \
        .when(
            lambda: read_repository_file(
                DONT_CARE_PATH,
                DONT_CARE_REF,
                some_settings(read_token=some_read_token),
                an_api_over(repository),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(
            all_of(
                _the_request_was_authorized_with(
                    repository, f"{BEARER_SCHEME} {some_read_token}"
                )
            )
        )


@pytest.mark.unit
def test_a_repository_read_with_no_credential_configured_carries_none() -> None:
    # A public repository reads without one. "Bearer" with nothing after it is
    # refused before the request leaves, so every read failed wherever the
    # token was left unset - CI's included.
    repository = a_repository_whose_file_says("dont care source")

    Scenario() \
        .when(
            lambda: read_repository_file(
                DONT_CARE_PATH, DONT_CARE_REF, some_settings(read_token=""),
                an_api_over(repository), repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(
            all_of(
                _the_request_was_authorized_with(repository, None)
            )
        )


@pytest.mark.unit
def test_a_file_that_is_not_there_is_said_to_be_missing_rather_than_empty() -> None:
    # An empty string is a file that exists and says nothing, which is a real
    # thing a repository can hold. A model handed one for a path that does not
    # exist would conclude the module is empty and write a fix for a file that
    # is not the file.
    repository = a_repository_whose_file_says("dont care source")
    repository.return_value = httpx2.Response(status_code=404, json={"message": "Not Found"})

    Scenario() \
        .when(
            attempting(
                lambda: read_repository_file(
                    DONT_CARE_PATH, DONT_CARE_REF, some_settings(), an_api_over(repository),
                    repository=DONT_CARE_REPOSITORY
                )
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(RepositoryUnreadable)
            )
        )


@pytest.mark.unit
def test_a_file_too_large_for_github_to_send_is_not_read_as_an_empty_one() -> None:
    # GitHub does not refuse it: it answers 200 with an empty content, and only
    # the encoding says that this is not what the file holds.
    repository = a_repository_whose_file_says("dont care source")
    repository.return_value = httpx2.Response(
        status_code=200,
        json={CONTENT_FIELD: "", ENCODING_FIELD: NO_ENCODING}
    )

    Scenario() \
        .when(
            attempting(
                lambda: read_repository_file(
                    DONT_CARE_PATH, DONT_CARE_REF, some_settings(), an_api_over(repository),
                    repository=DONT_CARE_REPOSITORY
                )
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(RepositoryUnreadable),
                _it_said(f"could not read [{DONT_CARE_PATH}] at [{DONT_CARE_REF}]: "
                         f"GitHub sent none of its content, as it does for a file over 1 MB "
                         f"(encoding [{NO_ENCODING}])")
            )
        )


@pytest.mark.unit
def test_a_file_that_is_empty_is_read_as_one() -> None:
    # A package's `__init__.py`, most often.
    an_empty_file = ""
    repository = a_repository_whose_file_says(an_empty_file)

    Scenario() \
        .when(
            lambda: read_repository_file(
                DONT_CARE_PATH, DONT_CARE_REF, some_settings(), an_api_over(repository),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(
            _the_file_read_says(an_empty_file)
        )


@pytest.mark.unit
def test_a_directory_read_as_a_file_is_said_to_be_one() -> None:
    # GitHub does not refuse it: it answers 200 with a list of what the
    # directory holds. What is said of it reaches the model that asked, which
    # can ask for a file next only if it is told that this was not one.
    some_directory = "src/some_service"
    some_ref = "some-branch"
    repository = a_repository_whose_file_says("dont care source")
    repository.return_value = httpx2.Response(
        status_code=200,
        json=[{"name": "main.py", "path": f"{some_directory}/main.py", "type": "file"}]
    )

    Scenario() \
        .when(
            attempting(
                lambda: read_repository_file(
                    some_directory, some_ref, some_settings(), an_api_over(repository),
                    repository=DONT_CARE_REPOSITORY
                )
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(RepositoryUnreadable),
                _it_said(f"could not read [{some_directory}] at [{some_ref}]: "
                         f"it is a directory, not a file")
            )
        )


@pytest.mark.unit
def test_a_file_that_is_not_text_is_refused_rather_than_mangled() -> None:
    # A repository holds images and archives as well as source. Decoding one as
    # UTF-8 either raises somewhere unhelpful or produces replacement
    # characters that reach a model as though they were code.
    repository = a_repository_whose_file_says("dont care source")
    repository.return_value = httpx2.Response(
        status_code=200,
        json={CONTENT_FIELD: base64.b64encode(b"\x89PNG\r\n\x1a\n").decode(),
              ENCODING_FIELD: BASE64_ENCODING}
    )

    Scenario() \
        .when(
            attempting(
                lambda: read_repository_file(
                    "docs/diagram.png", DONT_CARE_REF, some_settings(), an_api_over(repository),
                    repository=DONT_CARE_REPOSITORY
                )
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(RepositoryUnreadable)
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize(("answer", "said"), [
    ({TRUNCATED_FIELD: False}, "KeyError: 'tree'"),
    ({TRUNCATED_FIELD: False, TREE_FIELD: [{ENTRY_TYPE_FIELD: FILE_ENTRY_TYPE}]},
     "GitHub's answer has no text for [path]"),
    ({TRUNCATED_FIELD: False,
      TREE_FIELD: [{PATH_FIELD: None, ENTRY_TYPE_FIELD: FILE_ENTRY_TYPE}]},
     "GitHub's answer has no text for [path]"),
    ({TRUNCATED_FIELD: False, TREE_FIELD: [{PATH_FIELD: DONT_CARE_PATH}]},
     "GitHub's answer has no text for [type]"),
    ({TRUNCATED_FIELD: False, TREE_FIELD: [{PATH_FIELD: DONT_CARE_PATH, ENTRY_TYPE_FIELD: None}]},
     "GitHub's answer has no text for [type]"),
    ({TREE_FIELD: []}, "GitHub's answer has no true or false for [truncated]"),
    ({TREE_FIELD: [], TRUNCATED_FIELD: None},
     "GitHub's answer has no true or false for [truncated]")
], ids=["no-tree", "a-file-with-no-path", "a-file-with-a-null-path", "an-entry-of-no-kind",
        "an-entry-of-a-null-kind", "no-word-on-whether-it-is-whole", "a-null-for-whether-it-is"])
def test_a_listing_missing_what_it_is_read_by_is_refused(answer: dict[str, Any],
                                                         said: str) -> None:
    # Read past, the first is a repository with nothing in it, a null path is a
    # file called `None`, an entry of no kind is a file nobody hears of, and a
    # listing that never says it is whole is taken for one.
    repository = a_repository_holding("dont/care.py")
    repository.return_value = httpx2.Response(status_code=200, json=answer)

    Scenario() \
        .when(
            attempting(
                lambda: list_repository_files(DONT_CARE_REF, some_settings(),
                                              an_api_over(repository),
                                              repository=DONT_CARE_REPOSITORY)
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(RepositoryUnreadable),
                the_error_mentioned(said)
            )
        )


@pytest.mark.unit
def test_a_file_answered_with_no_content_is_said_with_the_type_of_what_failed() -> None:
    # The key alone says nothing of what went wrong.
    repository = a_repository_whose_file_says("dont care source")
    repository.return_value = httpx2.Response(status_code=200, json={})

    Scenario() \
        .when(
            attempting(
                lambda: read_repository_file(
                    DONT_CARE_PATH, DONT_CARE_REF, some_settings(), an_api_over(repository),
                    repository=DONT_CARE_REPOSITORY
                )
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(RepositoryUnreadable),
                _it_said(f"could not read [{DONT_CARE_PATH}] at [{DONT_CARE_REF}]: "
                         f"KeyError: 'content'")
            )
        )


def _the_files_listed_are(paths: list[str]) -> Assertion[Any]:
    def assertion(listed: Any) -> bool:
        if list(listed) != paths:
            raise AssertionError(f"Expected the files {paths}, got {list(listed)}.")

        return True

    return assertion


def _it_said(expected: str) -> Assertion[Any]:
    def assertion(raised: Any) -> bool:
        if str(raised) != expected:
            raise AssertionError(f"Expected the failure to say [{expected}], it said [{raised}].")

        return True

    return assertion


def _the_file_read_says(source: str) -> Assertion[Any]:
    def assertion(read: Any) -> bool:
        if read != source:
            raise AssertionError(f"Expected [{source!r}], got [{read!r}].")

        return True

    return assertion


def _a_request_ended_with(repository: Mock, path: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        addressed = the_addresses_asked_of(repository)

        if not any(url.endswith(path) for url in addressed):
            raise AssertionError(
                f"Expected a request ending [{path}], got {addressed}."
            )

        return True

    return assertion


def _the_request_named_the_ref(repository: Mock, ref: str) -> Assertion[Any]:
    return _the_request_was_asked_with(repository, REF_FIELD, ref)


def _the_request_was_asked_with(repository: Mock,
                                parameter: str,
                                value: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        asked = the_last_request_to(repository).url.params.get(parameter)

        if asked != value:
            raise AssertionError(
                f"Expected the request to ask with [{parameter}] as [{value}], got [{asked}]."
            )

        return True

    return assertion


def _the_request_was_authorized_with(repository: Mock,
                                     credential: str | None) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        sent = the_last_request_to(repository).headers.get(AUTHORIZATION_HEADER)

        if sent != credential:
            raise AssertionError(
                f"Expected the read to authorize with [{credential}], got [{sent}]."
            )

        return True

    return assertion


def _the_request_accepted(repository: Mock, media_type: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        accepted = the_last_request_to(repository).headers.get(ACCEPT_HEADER)

        if accepted != media_type:
            raise AssertionError(
                f"Expected the read to accept [{media_type}], it asked for [{accepted}]."
            )

        return True

    return assertion


def _a_tree_answer(blobs: list[str],
                   trees: list[str] | None = None,
                   *, truncated: bool = False) -> httpx2.Response:
    return httpx2.Response(
        status_code=200,
        json={
            TRUNCATED_FIELD: truncated,
            TREE_FIELD: [
                *({PATH_FIELD: path, ENTRY_TYPE_FIELD: A_DIRECTORY_ENTRY_TYPE}
                  for path in trees or []),
                *({PATH_FIELD: path, ENTRY_TYPE_FIELD: FILE_ENTRY_TYPE} for path in blobs)
            ]
        }
    )


def a_repository_holding(*paths: str) -> Mock:
    repository = Mock()
    repository.return_value = _a_tree_answer(blobs=list(paths))

    return repository


def a_repository_whose_file_says(source: str) -> Mock:
    repository = Mock()
    repository.return_value = httpx2.Response(
        status_code=200,
        json={CONTENT_FIELD: base64.b64encode(source.encode()).decode(),
              ENCODING_FIELD: BASE64_ENCODING}
    )

    return repository
