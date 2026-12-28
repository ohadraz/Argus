"""A refused request said by its status, the same way whichever vendor refused it.

Each adapter's own suite holds that it says its vendor's name; what the sentence is,
and that there is none where nothing was answered, is held here once.
"""

from __future__ import annotations

import httpx2
import pytest
from argus_testkit import Scenario, the_answer_was
from http_applying import the_status_said

SOME_VENDOR = "Grafana"


@pytest.mark.unit
@pytest.mark.parametrize(("status", "said"), [
    pytest.param(502, f"{SOME_VENDOR} answered 502 Bad Gateway", id="a-status-with-words"),
    pytest.param(599, f"{SOME_VENDOR} answered 599", id="a-status-with-none")
])
def test_a_refusal_is_said_by_its_status_and_the_words_for_it(status: int, said: str) -> None:
    # No address: the line it is said on names it already.
    Scenario() \
        .given(a_refusal := _a_request_refused_with(status)) \
        .when(lambda: the_status_said(a_refusal, SOME_VENDOR)) \
        .then(the_answer_was(said))


@pytest.mark.unit
def test_a_request_nothing_answered_has_no_status_to_say() -> None:
    # Left to the adapter, which says the failure in its own words.
    Scenario() \
        .given(nobody_answered := httpx2.ConnectError("no route to host")) \
        .when(lambda: the_status_said(nobody_answered, SOME_VENDOR)) \
        .then(the_answer_was(None))


def _a_request_refused_with(status: int) -> httpx2.HTTPStatusError:
    """The failure the client raises for an answer of this status."""
    dont_care_request = httpx2.Request("GET", "http://dont-care")

    return httpx2.HTTPStatusError("dont-care", request=dont_care_request,
                                  response=httpx2.Response(status, request=dont_care_request))
