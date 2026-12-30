"""Grafana as the wire suite reaches it: one that answers every request alike, whatever it
is asked, and one no connection reaches."""

from __future__ import annotations

from collections.abc import Callable

import httpx2

type Answers = Callable[[httpx2.Request], httpx2.Response]


def a_grafana_answering(status: int, body: str = "{}") -> Answers:
    """A Grafana answering every read with `body`, at `status`."""

    def answer(_: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(status, text=body)

    return answer


def a_grafana_nothing_reaches() -> Answers:
    """A Grafana no connection reaches."""

    def answer(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("connection refused", request=request)

    return answer
