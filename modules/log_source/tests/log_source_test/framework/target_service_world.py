"""The Target Service's `/logs` as this module's suites have it answer: the one
writer of its answer, served through the adapter's `get` seam.

The service answers `GET /logs` with a JSON list of the lines it wrote. Each
answer here is a real `httpx2.Response` for the request asked, so the adapter
reads it as it reads the service's - its status checked, its body parsed - and
a service nothing reaches raises what the client raises for a connection
refused.
"""

from __future__ import annotations

from http import HTTPStatus
from typing import Any, Final

import httpx2
from log_source.target_service import HttpGet

# The method the adapter asks with.
GET: Final = "GET"


def a_service_answering(body: Any, status: HTTPStatus = HTTPStatus.OK) -> HttpGet:
    """A service answering every read with `body` as JSON, at `status`."""

    def get(url: str, **_: Any) -> httpx2.Response:
        return httpx2.Response(status, json=body, request=httpx2.Request(GET, url))

    return get


def a_service_holding(lines: tuple[str, ...]) -> HttpGet:
    """A service that wrote `lines`, serving them as it serves its log."""
    return a_service_answering(list(lines))


def a_service_nothing_reaches() -> HttpGet:
    """A service no connection reaches."""

    def get(url: str, **_: Any) -> httpx2.Response:
        raise httpx2.ConnectError("connection refused", request=httpx2.Request(GET, url))

    return get
