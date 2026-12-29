"""What an endpoint had to answer."""

from __future__ import annotations

from http import HTTPStatus as HttpStatus

import httpx2
from argus_testkit import Assertion


def the_response_was(expected: HttpStatus) -> Assertion[httpx2.Response]:
    """The status an endpoint answered with.

    Named for the response rather than for the answer, because `the_answer_was`
    in `argus_testkit` is a value equality and this is not one - it reaches
    into the response for a status and reports the body when it disagrees,
    which is the part that says why.
    """
    def assertion(response: httpx2.Response) -> bool:
        if response.status_code != expected:
            raise AssertionError(
                f"Expected [{expected}], got [{response.status_code}]: {response.text}."
            )

        return True

    return assertion
