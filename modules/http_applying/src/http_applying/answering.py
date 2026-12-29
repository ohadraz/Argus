"""What a request to a vendor fails with, and a refusal said by its status."""

from __future__ import annotations

from typing import Final

import httpx2

# What asking a vendor fails with, whoever is asked and however it is read
# (`core.UNREADABLE` is an answer's own). Three, because two are no `HTTPError`:
# `InvalidURL`, for an address the client cannot parse, which is refused before anything
# is sent; and `ValueError`, for a host no name can be spelled as, which fails to encode
# only as it is dialled. Each is a vendor that could not be asked, as much as one that
# did not answer.
REQUEST_FAILED: Final = (httpx2.HTTPError, httpx2.InvalidURL, ValueError)


def the_status_said(error: BaseException, vendor: str) -> str | None:
    """`Grafana answered 502 Bad Gateway`, for a request `vendor` answered with an
    error status, or `None` where `error` is no answer at all - which each adapter
    then says in the failure's own words.

    The HTTP library's sentence for a status names the address again, on a line that
    already says it, and sends a reader to a page about status codes.
    """
    if not isinstance(error, httpx2.HTTPStatusError):
        return None

    answered = error.response

    return f"{vendor} answered {answered.status_code} {answered.reason_phrase}".rstrip()
