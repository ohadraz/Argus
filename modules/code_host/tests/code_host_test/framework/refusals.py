"""What GitHub refusing a read looks like to whoever made it."""

from __future__ import annotations

from http import HTTPStatus
from typing import Any
from unittest.mock import create_autospec

import httpx2


def a_refusal_of(status: HTTPStatus) -> Any:
    """GitHub turning a comparison down with `status`, worded as it words it."""
    refused = create_autospec(httpx2.get)
    refused.return_value = httpx2.Response(
        status_code=status,
        json={"message": status.phrase},
        request=httpx2.Request("GET", "http://github.invalid/")
    )

    return refused
