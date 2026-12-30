"""Proposing a code fix as a draft pull request (spec §7.4, §12.1, §13).

The write tier's second action on the repository, and the one that stops short
on purpose. A pull request opened here is a *proposal*: it is always a draft,
there is no parameter that makes it anything else, and nothing in this module -
or anywhere in the port it answers - can merge one. Merging is a deploy, and no
deploy is among the mitigations Argus may take unasked (§13), so the enforcement
is that the function does not exist rather than that a check refuses to run.

Opening the pull request is all this does. Putting the patch on the branch it is
opened from is a different job with a different failure, and a module that did
both would report a push that failed and a proposal that was never made with one
exception between them.

The credential is its own, separate from the flag provider's although both are
configured on the write tier's process: one can change a flag in the provider
and the other can push code to the target service's repository, and they are
scoped to those two things so that neither becomes the other by being nearby
(§14, §15.1).
"""

from __future__ import annotations

import logging
import time
from typing import Any, Final

import httpx2
from core import Sleep
from fix_contract import OpenedPullRequest
from http_applying import raise_for_status

from code_host.failures import PullRequestNotOpened
from code_host.github.answers import what_went_wrong
from code_host.github.headers import write_headers_for
from code_host.github.retries import (
    HttpGet,
    HttpPost,
    said_of,
    what_the_repository_said,
    with_retries,
)
from code_host.github.settings import GitHubSettings, as_a_failure_says_it, the_address_of

logger = logging.getLogger(__name__)

REQUEST_TIMEOUT_SECONDS = 10.0

# GitHub's wire vocabulary, named for the fields that carry it rather than for
# the spellings. `DRAFT_FIELD` is the guardrail's own word: the request says
# `draft` and means "not mergeable by one click", and a later reader looking for
# where §13 is enforced finds it by this name.
DRAFT_FIELD: Final = "draft"
HEAD_FIELD: Final = "head"
BASE_FIELD: Final = "base"
TITLE_FIELD: Final = "title"
BODY_FIELD: Final = "body"
NUMBER_FIELD: Final = "number"
READABLE_AT_FIELD: Final = "html_url"
# How the open pull requests are looked for, before each request for one:
# from a branch, said as `owner:branch`, onto a base.
STATE_FIELD: Final = "state"
OPEN_STATE: Final = "open"


def open_pull_request(head_branch: str,
                      base_branch: str,
                      title: str,
                      body: str,
                      settings: GitHubSettings,
                      post: HttpPost = httpx2.post,
                      get: HttpGet = httpx2.get,
                      sleep: Sleep = time.sleep,
                      *,
                      repository: str) -> OpenedPullRequest:
    """Opens a draft pull request from `head_branch` onto `base_branch`.

    `title` and `body` are the agent's own words and are passed through
    unaltered: a human is the entire audience for something nobody may merge,
    and a proposal retitled on the way out is one with its reasoning removed.

    Draft is not a parameter. Every pull request this opens is one, which is
    what keeps the step from proposal to deploy a thing a person does
    deliberately (§13).

    Raises `PullRequestNotOpened` unless the repository accepted the request
    *and* answered with a pull request that can be read back.

    The pull request open from the branch, where one is, is taken instead of
    opening one - looked for before every try, the first included: this call
    can be the second asking of one whose answer was lost after the pull
    request was opened, and asked for again GitHub refuses one that exists.
    Asked again where GitHub failed it for a moment, as configured: a 500 can
    come back for one GitHub opened.
    """
    url = f"{the_address_of(repository, settings)}/pulls"

    def asked() -> OpenedPullRequest:
        response = post(
            url,
            headers=write_headers_for(settings),
            json={
                TITLE_FIELD: title,
                BODY_FIELD: body,
                HEAD_FIELD: head_branch,
                BASE_FIELD: base_branch,
                DRAFT_FIELD: True
            },
            timeout=REQUEST_TIMEOUT_SECONDS
        )
        raise_for_status(response)

        return _as_an_opened_pull_request(response, head_branch, url)

    try:
        opened = with_retries(
            asked,
            asked_for=f"a pull request from [{head_branch}] in [{repository}]",
            retries=settings.github_write_retries,
            wait_ms=settings.github_write_retry_wait_ms,
            landed=lambda: _the_one_open(head_branch, base_branch, url, settings, get,
                                         repository=repository),
            sleep=sleep
        )
    except PullRequestNotOpened:
        raise
    except Exception as error:
        raise PullRequestNotOpened(
            f"could not open a pull request from [{head_branch}] onto "
            f"[{base_branch}] at [{as_a_failure_says_it(url)}]: {said_of(error)}"
            f"{what_the_repository_said(error)}"
        ) from error

    logger.info("pull request opened", extra={"pull_request": opened.url})

    return opened


def _the_one_open(head_branch: str,
                  base_branch: str,
                  url: str,
                  settings: GitHubSettings,
                  get: HttpGet,
                  *,
                  repository: str) -> OpenedPullRequest | None:
    """The pull request open from `head_branch` onto `base_branch`, or `None`
    where there is none.

    By the branch, said with its owner as GitHub filters on it: every open pull
    request read back would pass another proposal off as this one.
    """
    owner = repository.split("/")[0]
    response = get(
        url,
        params={HEAD_FIELD: f"{owner}:{head_branch}", BASE_FIELD: base_branch,
                STATE_FIELD: OPEN_STATE},
        headers=write_headers_for(settings),
        timeout=REQUEST_TIMEOUT_SECONDS
    )
    raise_for_status(response)
    open_now = response.json()

    if not isinstance(open_now, list) or not open_now:
        return None

    number = open_now[0].get(NUMBER_FIELD)
    readable_at = open_now[0].get(READABLE_AT_FIELD)

    if not isinstance(number, int) or not isinstance(readable_at, str):
        return None

    return OpenedPullRequest(number=number, url=readable_at, branch=head_branch)


def _as_an_opened_pull_request(response: httpx2.Response,
                               head_branch: str,
                               url: str) -> OpenedPullRequest:
    """What came back, or the failure that it was not a pull request.

    A 200 carrying nothing usable is the failure that looks most like success -
    a proxy, a rate-limit page, an API that moved - and reading the number as
    absent-but-acceptable would record a proposal with no proposal behind it.
    """
    try:
        answered: dict[str, Any] = response.json()
    except Exception as error:
        raise PullRequestNotOpened(
            f"[{as_a_failure_says_it(url)}] answered {response.status_code} with something "
            f"that was not a pull request: {what_went_wrong(error)}"
        ) from error

    number = answered.get(NUMBER_FIELD)
    readable_at = answered.get(READABLE_AT_FIELD)

    if not isinstance(number, int) or not isinstance(readable_at, str):
        raise PullRequestNotOpened(
            f"[{as_a_failure_says_it(url)}] answered {response.status_code} without a pull "
            f"request to read back: got [{answered}]"
        )

    return OpenedPullRequest(
        number=number, url=readable_at, branch=head_branch
    )
