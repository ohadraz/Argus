"""GitHub's push webhook, verified and read into a `Pushed`.

What it must get right is the order. GitHub signs the delivery, and the
signature covers the bytes that arrived rather than anything parsed out of
them, so verification comes before the body is read at all: a payload that was
decoded, validated and only then checked is a payload that already ran through
a parser on an unauthenticated caller's say-so.
"""

from __future__ import annotations

import json
import logging
from typing import Any
from urllib.parse import urlencode

import pytest
from argus_testkit import the_error_left_out
from argus_testkit.assertions import (
    all_of,
    an_error_was_raised,
    the_answer_was,
    the_error_mentioned,
)
from argus_testkit.logs import one_record_was_logged
from argus_testkit.scenario import Scenario, attempting, on_a_small_stack
from push_source import Pushed, PushUnreadable, PushUnverified
from push_source.github import (
    AFTER_FIELD,
    CONTENT_TYPE_HEADER,
    FORM_CONTENT_TYPE,
    FULL_NAME_FIELD,
    REF_FIELD,
    REPOSITORY_FIELD,
    SIGNATURE_HEADER,
    GitHubPushes,
)

from push_source_test.framework.github_world import as_github_sends, as_github_signs

THE_REPOSITORY = "ohadraz/Argus-Demo-Target-App"
THE_REF = "refs/heads/main"
THE_COMMIT_PUSHED = "77296acf1d2b4e5a6c7d8e9f0a1b2c3d4e5f6a7b"
# What a delivery naming no ref moved.
NO_BRANCH = ""
SOME_NUMBER = 7
THE_PUSH = Pushed(repository=THE_REPOSITORY, ref=THE_REF, after=THE_COMMIT_PUSHED)

SOME_SECRET = "a-webhook-secret"


@pytest.mark.unit
def test_a_signed_push_is_read_as_the_ref_it_moved_and_the_commit_it_moved_to() -> None:
    body, headers = as_github_sends(THE_PUSH, signed_with=SOME_SECRET)

    Scenario() \
        .when(lambda: GitHubPushes(SOME_SECRET).parse_delivery(body, headers)) \
        .then(the_answer_was(THE_PUSH))


@pytest.mark.unit
def test_a_signature_under_a_header_name_cased_otherwise_is_read() -> None:
    # Header names are case-insensitive, and a web framework may hand them on
    # lower-cased.
    body, headers = as_github_sends(THE_PUSH, signed_with=SOME_SECRET)
    lower_cased = {name.lower(): value for name, value in headers.items()}

    Scenario() \
        .when(lambda: GitHubPushes(SOME_SECRET).parse_delivery(body, lower_cased)) \
        .then(the_answer_was(THE_PUSH))


@pytest.mark.unit
def test_an_unsigned_delivery_is_refused() -> None:
    # This endpoint is open to the internet, and what it reads is what the
    # index chases.
    body, _ = as_github_sends(THE_PUSH, signed_with=SOME_SECRET)

    Scenario() \
        .when(attempting(lambda: GitHubPushes(SOME_SECRET).parse_delivery(body, {}))) \
        .then(an_error_was_raised(PushUnverified))


@pytest.mark.unit
def test_a_delivery_signed_with_the_wrong_secret_is_refused() -> None:
    body, headers = as_github_sends(THE_PUSH, signed_with="not-the-secret")

    Scenario() \
        .when(attempting(lambda: GitHubPushes(SOME_SECRET).parse_delivery(body, headers))) \
        .then(an_error_was_raised(PushUnverified))


@pytest.mark.unit
def test_a_signature_that_is_not_ascii_is_refused() -> None:
    # Whoever found the address chooses what is in this header, so whatever it
    # holds is a refusal and never an error of Argus's.
    body, _ = as_github_sends(THE_PUSH, signed_with=SOME_SECRET)

    Scenario() \
        .when(attempting(lambda: GitHubPushes(SOME_SECRET).parse_delivery(
            body, {SIGNATURE_HEADER: "sha256=d\xe9j\xe0-vu"}
        ))) \
        .then(an_error_was_raised(PushUnverified))


@pytest.mark.unit
def test_a_signature_over_different_bytes_than_arrived_is_refused() -> None:
    # The signature covers what was sent, byte for byte. A body re-serialized
    # on the way in - a key reordered, a space added - is a different document
    # and has a different digest, which is why nothing may parse it first and
    # verify the result.
    body, headers = as_github_sends(THE_PUSH, signed_with=SOME_SECRET)

    Scenario() \
        .when(attempting(lambda: GitHubPushes(SOME_SECRET).parse_delivery(body + b" ", headers))) \
        .then(an_error_was_raised(PushUnverified))


@pytest.mark.unit
def test_an_unsigned_delivery_is_refused_before_its_body_is_read() -> None:
    # The order is the security property: a body that is not even JSON must
    # come back as a refused signature rather than as a parse error.
    not_even_json = b"not json at all"

    Scenario() \
        .when(attempting(lambda: GitHubPushes(SOME_SECRET).parse_delivery(not_even_json, {}))) \
        .then(an_error_was_raised(PushUnverified))


@pytest.mark.unit
def test_a_deployment_that_set_no_secret_refuses_even_a_delivery_signed_with_none() -> None:
    # A digest under an empty key is one anybody can compute. Without this, the
    # deployment that configured nothing would accept every delivery signed with
    # nothing - the wrong way round for an endpoint open to the internet.
    no_secret = ""
    body, headers = as_github_sends(THE_PUSH, signed_with=no_secret)

    Scenario() \
        .when(attempting(lambda: GitHubPushes(no_secret).parse_delivery(body, headers))) \
        .then(an_error_was_raised(PushUnverified))


@pytest.mark.unit
def test_a_signed_delivery_naming_no_commit_is_no_push() -> None:
    # GitHub's ping, sent when the webhook is created: signed, and news of
    # nothing.
    a_ping, headers = as_github_sends(None, signed_with=SOME_SECRET)

    Scenario() \
        .when(lambda: GitHubPushes(SOME_SECRET).parse_delivery(a_ping, headers)) \
        .then(the_answer_was(None))


@pytest.mark.unit
def test_a_delivery_signed_with_the_wrong_secret_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Two very different stories - a secret rotated on one side only, or
    # somebody who is not GitHub - and whether it was signed at all is the
    # first thing that tells them apart.
    body, headers = as_github_sends(THE_PUSH, signed_with="not-the-secret")

    Scenario() \
        .when(attempting(lambda: GitHubPushes(SOME_SECRET).parse_delivery(body, headers))) \
        .then(
            one_record_was_logged(caplog, "push_source.github", logging.WARNING,
                                  "push signature rejected",
                                  values={"signed": True})
        )


@pytest.mark.unit
def test_a_push_sent_as_a_form_is_read_from_its_payload_field() -> None:
    # The content type a webhook made through GitHub's API sends by default.
    # Encoded as a form is, so the spaces in the payload arrive as `+`: a
    # reader that unquoted the field rather than parsing the form would keep
    # them, and read no JSON.
    body, headers = as_github_sends(THE_PUSH, signed_with=SOME_SECRET, as_a_form=True)

    Scenario() \
        .when(lambda: GitHubPushes(SOME_SECRET).parse_delivery(body, headers)) \
        .then(the_answer_was(THE_PUSH))


@pytest.mark.unit
def test_a_signed_form_carrying_no_payload_is_unreadable() -> None:
    a_form_of_something_else = urlencode({"something_else": "dont-care"}).encode()

    Scenario() \
        .when(attempting(lambda: GitHubPushes(SOME_SECRET).parse_delivery(
            a_form_of_something_else,
            {CONTENT_TYPE_HEADER: FORM_CONTENT_TYPE,
             **as_github_signs(a_form_of_something_else, SOME_SECRET)}
        ))) \
        .then(an_error_was_raised(PushUnreadable))


@pytest.mark.unit
def test_a_signed_push_nested_deeper_than_python_reads_is_unreadable() -> None:
    some_delivery = b"[" * 100_000

    Scenario() \
        .when(attempting(on_a_small_stack(lambda: GitHubPushes(SOME_SECRET).parse_delivery(
            some_delivery, as_github_signs(some_delivery, SOME_SECRET)
        )))) \
        .then(an_error_was_raised(PushUnreadable))


@pytest.mark.unit
def test_a_signed_push_that_is_not_utf_8_is_unreadable_without_what_it_held() -> None:
    # The refusal is logged and answered with. By its `repr`, a failed decoding
    # holds every byte it was given.
    some_held_words = "kuki-secret"
    some_delivery = f'{{"message": "{some_held_words}'.encode() + b'\xff"}'

    Scenario() \
        .when(attempting(lambda: GitHubPushes(SOME_SECRET).parse_delivery(
            some_delivery, as_github_signs(some_delivery, SOME_SECRET)
        ))) \
        .then(all_of(
            an_error_was_raised(PushUnreadable),
            the_error_mentioned("UnicodeDecodeError:"),
            the_error_left_out(some_held_words)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("instead", [
    pytest.param({REPOSITORY_FIELD: None}, id="a-null-repository"),
    pytest.param({REPOSITORY_FIELD: [THE_REPOSITORY]}, id="a-repository-that-is-a-list"),
    pytest.param({REPOSITORY_FIELD: {}}, id="a-repository-with-no-name"),
    pytest.param({REPOSITORY_FIELD: {FULL_NAME_FIELD: None}}, id="a-repository-named-null"),
    pytest.param({REF_FIELD: None}, id="a-null-ref"),
    pytest.param({AFTER_FIELD: SOME_NUMBER}, id="a-commit-that-is-no-text")
])
def test_a_signed_push_holding_no_text_where_it_is_read_is_unreadable(
    instead: dict[str, Any]
) -> None:
    # Turned into text, a null is the word `None`: a repository like any other,
    # which nobody declared, and the push dropped as somebody else's.
    a_push = json.dumps({
        REF_FIELD: THE_REF,
        AFTER_FIELD: THE_COMMIT_PUSHED,
        REPOSITORY_FIELD: {FULL_NAME_FIELD: THE_REPOSITORY},
        **instead
    }).encode()

    Scenario() \
        .when(attempting(lambda: GitHubPushes(SOME_SECRET).parse_delivery(
            a_push, as_github_signs(a_push, SOME_SECRET)
        ))) \
        .then(an_error_was_raised(PushUnreadable))


@pytest.mark.unit
def test_a_signed_delivery_naming_a_commit_and_no_ref_is_a_push_to_no_branch() -> None:
    # GitHub's `pull_request` event for a branch that moved is one, where a webhook is
    # subscribed to more than pushes. It is no broken push to refuse, and it still says
    # whose repository it is, so a webhook pointed at the wrong deployment is noticed.
    a_moved_pull_request = json.dumps({
        AFTER_FIELD: THE_COMMIT_PUSHED,
        REPOSITORY_FIELD: {FULL_NAME_FIELD: THE_REPOSITORY}
    }).encode()

    Scenario() \
        .when(lambda: GitHubPushes(SOME_SECRET).parse_delivery(
            a_moved_pull_request, as_github_signs(a_moved_pull_request, SOME_SECRET)
        )) \
        .then(the_answer_was(Pushed(repository=THE_REPOSITORY, ref=NO_BRANCH,
                                    after=THE_COMMIT_PUSHED)))


@pytest.mark.unit
def test_a_signed_push_whose_repository_is_no_object_is_unreadable() -> None:
    # GitHub names a repository by an object holding its full name; one named
    # by anything else is a delivery whose repository nothing here can read.
    a_repository_named_bare = json.dumps({
        REF_FIELD: THE_REF,
        AFTER_FIELD: THE_COMMIT_PUSHED,
        REPOSITORY_FIELD: THE_REPOSITORY
    }).encode()

    Scenario() \
        .when(attempting(lambda: GitHubPushes(SOME_SECRET).parse_delivery(
            a_repository_named_bare, as_github_signs(a_repository_named_bare, SOME_SECRET)
        ))) \
        .then(an_error_was_raised(PushUnreadable))
