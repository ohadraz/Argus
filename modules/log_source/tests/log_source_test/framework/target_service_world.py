"""The Target Service's `/logs` as this module's suites have it answer: the one
writer of its answer, served through the adapter's `transport` seam.

The service answers `GET /logs` with a JSON list of the lines it wrote. Each
answer here is a real `httpx2.Response` for the request asked, so the adapter
reads it as it reads the service's - its status checked, its body parsed - and
a service nothing reaches raises what the client raises for a connection
refused.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from http import HTTPStatus
from typing import Any

import httpx2

# How the service answers a request, as `httpx2.MockTransport` is handed it.
type Answers = Callable[[httpx2.Request], httpx2.Response]


def a_service_answering(body: Any, status: HTTPStatus = HTTPStatus.OK) -> Answers:
    """A service answering every read with `body` as JSON, at `status`: escaped, as a
    character the wire has no bytes for has to be."""

    def answer(_: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(status, content=json.dumps(body),
                               headers={"Content-Type": "application/json"})

    return answer


def a_service_holding(lines: tuple[str, ...]) -> Answers:
    """A service that wrote `lines`, serving them as it serves its log."""
    return a_service_answering(list(lines))


def a_service_nothing_reaches() -> Answers:
    """A service no connection reaches."""

    def answer(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("connection refused", request=request)

    return answer
