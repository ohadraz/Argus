"""How long an adapter is ready to wait for GitHub to answer."""

from __future__ import annotations

from unittest.mock import Mock

from argus_testkit.assertions import Assertion

from code_host_test.framework.requests import the_last_request_to


def it_waited_for_an_answer_for(github: Mock, seconds: float) -> Assertion[object]:
    """Asserts the bound the last request arrived under: each part of a request - finding a
    connection, making one, sending and reading - is given `seconds`."""
    def assertion(_: object) -> bool:
        waited = the_last_request_to(github).extensions["timeout"]

        if set(waited.values()) != {seconds}:
            raise AssertionError(
                f"Expected GitHub to be given [{seconds}] seconds to answer, got [{waited}]."
            )

        return True

    return assertion
