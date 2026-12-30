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

    return f"{vendor} {_its_status_said(error.response)}"


def raise_for_status(response: httpx2.Response) -> httpx2.Response:
    """`response`, or the library's `HTTPStatusError` where its status is an error, as the
    library's own method of this name has it - but in words that name no address.

    The library's quote the whole one asked, with the password it may carry, and they are
    in every traceback the failure is logged with, whatever the adapter then says.
    """
    if response.is_success:
        return response

    raise httpx2.HTTPStatusError(_its_status_said(response),
                                 request=response.request, response=response)


def _its_status_said(response: httpx2.Response) -> str:
    return f"answered {response.status_code} {response.reason_phrase}".rstrip()
