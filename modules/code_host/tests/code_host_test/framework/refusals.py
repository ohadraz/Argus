"""What GitHub refusing a read looks like to whoever made it."""

from __future__ import annotations

from http import HTTPStatus
from unittest.mock import Mock

import httpx2


def a_refusal_of(status: HTTPStatus) -> Mock:
    """GitHub turning a comparison down with `status`, worded as it words it."""
    return Mock(return_value=httpx2.Response(status, json={"message": status.phrase}))
