"""What a held session is opened over, where none is held.

What a held session promises, against a real MCP server this suite can take away
and put back, is `component/test_transport.py`'s.
"""

from __future__ import annotations

import httpx2
import pytest
from argus_testkit.assertions import Assertion
from argus_testkit.scenario import Scenario
from mcp_transport import an_http_client_waiting


@pytest.mark.unit
def test_a_held_session_s_http_client_waits_to_read_as_long_as_an_answer_may() -> None:
    # A tool written as a plain function says nothing on its stream until it
    # returns. Read with httpx's own five seconds, or the SDK's five minutes,
    # an answer the tier is still working on is dropped - and the SDK, which
    # swallows a stream that ends, leaves the call waiting for it for ever.
    some_bound = 690.0

    Scenario() \
        .when(
            lambda: an_http_client_waiting(some_bound)
        ) \
        .then(
            _it_waits_to_read_for(some_bound)
        )


def _it_waits_to_read_for(seconds: float) -> Assertion[httpx2.AsyncClient]:
    def assertion(http_client: httpx2.AsyncClient) -> bool:
        waits = http_client.timeout.read

        if waits != seconds:
            raise AssertionError(
                f"Expected the HTTP client to wait [{seconds}]s to read, it waits [{waits}]s."
            )

        return True

    return assertion
