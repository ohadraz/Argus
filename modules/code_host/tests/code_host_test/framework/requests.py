"""GitHub asked as its adapters ask it, and what reached it.

A suite puts its GitHub under the adapters' own client, so what a case reads back is the
request that arrived: its method, its whole address, its headers, its body, and how long it
was ready to wait.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from http import HTTPMethod
from typing import Any
from unittest.mock import Mock

import httpx2
from code_host.github.api import GitHubApi

# A GitHub as a suite writes one: what it answers each request that arrives.
type Answers = Callable[[httpx2.Request], httpx2.Response]


def an_api_over(github: Answers) -> GitHubApi:
    """What GitHub's modules ask through, with `github` answering."""
    return GitHubApi(httpx2.MockTransport(github))


def reads_and_writes(*, get: Answers, post: Answers) -> Answers:
    """One GitHub, whose reads are answered by `get` and whose writes by `post`: so a case
    stages, and counts, each apart. A request of any other method is a `KeyError`."""
    answering = {HTTPMethod.GET.value: get, HTTPMethod.POST.value: post}

    return lambda request: answering[request.method](request)


def the_requests_to(github: Mock) -> list[httpx2.Request]:
    """Every request that reached `github`, in the order they came."""
    return [each.args[0] for each in github.call_args_list]


def the_last_request_to(github: Mock) -> httpx2.Request:
    """The request that reached `github` last; an `AssertionError` where none did."""
    arrived = the_requests_to(github)

    if not arrived:
        raise AssertionError("Expected GitHub to be asked, and no request reached it.")

    return arrived[-1]


def the_addresses_asked_of(github: Mock) -> list[str]:
    """The whole address of every request that reached `github`, its query with it."""
    return [str(each.url) for each in the_requests_to(github)]


def what_was_sent_in(request: httpx2.Request) -> Any:
    """The JSON a write carried."""
    return json.loads(request.content)
