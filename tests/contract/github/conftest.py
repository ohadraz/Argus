"""What every GitHub contract test stands on: a double put back around it."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Final

import httpx2
import pytest
from github_double.server import DEFAULT_BASE_URL

RESET_TIMEOUT_SECONDS: Final = 30.0


@pytest.fixture(autouse=True)
def _a_clean_double() -> Iterator[None]:
    """The double put back before each test, and again after it: a test leaves
    nothing staged for the next one to find."""
    _the_double_put_back()
    yield
    _the_double_put_back()


def _the_double_put_back() -> None:
    httpx2.post(f"{DEFAULT_BASE_URL}/double-control/reset",
                timeout=RESET_TIMEOUT_SECONDS).raise_for_status()
