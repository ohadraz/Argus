"""The one way an adapter opens the client it asks its vendor through."""

from __future__ import annotations

from collections.abc import Mapping
from http.cookiejar import CookieJar, DefaultCookiePolicy
from typing import Final

import httpx2

# How long after its last answer a connection is still asked on, in seconds. Past it the
# next request opens another. Shorter than the servers here wait before they close an idle
# one, since a request sent as its server closes fails, read or write: uvicorn waits 5,
# which is httpx2's own figure too, and gunicorn 2 for the workers that keep one at all.
_ASKED_ON_AGAIN_FOR_SECONDS: Final = 1.0


def open_client(*,
                timeout: float,
                base_url: str = "",
                headers: Mapping[str, str] | None = None,
                transport: httpx2.BaseTransport | None = None) -> httpx2.Client:
    """A client that keeps its connections, for whoever opens it to close. Threads may
    share it.

    `timeout`, in seconds, bounds each request that names none of its own. `transport` is
    where a suite puts the vendor; left out, requests go over the network.

    It takes no cookie, so what one answer sets is never sent with the next request.
    Nor does it bound how many requests are out at once: whoever shares it does, by how
    many threads it asks from.
    """
    return httpx2.Client(
        base_url=base_url,
        headers=headers,
        timeout=timeout,
        cookies=CookieJar(DefaultCookiePolicy(allowed_domains=())),
        limits=httpx2.Limits(keepalive_expiry=_ASKED_ON_AGAIN_FOR_SECONDS),
        transport=transport
    )
