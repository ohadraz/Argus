"""GitHub's API, asked over one client and held to one rate limit."""

from __future__ import annotations

import time
from collections.abc import Mapping
from http import HTTPMethod, HTTPStatus
from typing import Any, Final

import httpx2
from core import Stopwatch
from http_applying import open_client

from code_host.github.rate_limits import RateLimit

# How long GitHub is given to answer a request that names no longer wait, in seconds.
_TIMEOUT_SECONDS: Final = 10.0

# What an answer goes by, and how it is asked for only if it is no longer that one.
ETAG_HEADER: Final = "etag"
UNLESS_IT_IS_STILL_HEADER: Final = "if-none-match"


class GitHubApi:
    """What every module here asks GitHub through, under whichever credential each
    request carries.

    One client, so that requests one after another share a connection, and one
    `RateLimit`, so that a limit told to any of them holds them all until it is over.

    `transport` and `now` are where a test puts GitHub and the clock a limit is waited out
    by; left out, requests go over the network and the wait is real.
    """

    def __init__(self,
                 transport: httpx2.BaseTransport | None = None,
                 now: Stopwatch = time.monotonic) -> None:
        limit = RateLimit(now)

        self._client = open_client(timeout=_TIMEOUT_SECONDS, transport=transport)
        self._get = limit.kept_by(HTTPMethod.GET, self._client.get)
        self._post = limit.kept_by(HTTPMethod.POST, self._client.post)
        # The last answer to each address asked `get_if_changed`: one for each branch
        # followed, so as many as a deployment declares.
        self._last_answers: dict[str, httpx2.Response] = {}

    def get(self,
            url: str,
            *,
            headers: Mapping[str, str],
            params: Mapping[str, str | int] | None = None,
            timeout: float | None = None,
            follow_redirects: bool = False) -> httpx2.Response:
        """GitHub's answer to a read, or its last one where a limit is not over.
        `timeout`, in seconds, is for a read that waits longer than the rest."""
        return self._get(url, headers=headers, params=params,
                         timeout=httpx2.USE_CLIENT_DEFAULT if timeout is None else timeout,
                         follow_redirects=follow_redirects)

    def get_if_changed(self, url: str, *, headers: Mapping[str, str]) -> httpx2.Response:
        """GitHub's answer to a read asked again and again, the last one where GitHub
        says that it still holds."""
        last = self._last_answers.get(url)
        unless = {} if last is None else {UNLESS_IT_IS_STILL_HEADER: last.headers[ETAG_HEADER]}
        answered = self.get(url, headers={**headers, **unless})

        if last is not None and answered.status_code == HTTPStatus.NOT_MODIFIED:
            return last

        if answered.is_success and ETAG_HEADER in answered.headers:
            self._last_answers[url] = answered

        return answered

    def post(self,
             url: str,
             *,
             headers: Mapping[str, str],
             json: Any) -> httpx2.Response:
        """GitHub's answer to a write, or its last one where a limit is not over."""
        return self._post(url, headers=headers, json=json)

    def close(self) -> None:
        """Closes the client every request here is made through."""
        self._client.close()
