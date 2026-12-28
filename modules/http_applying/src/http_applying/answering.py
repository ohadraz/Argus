"""What a vendor answered a request it refused with, said by its status."""

from __future__ import annotations

import httpx2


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
