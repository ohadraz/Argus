"""Where Argus's own pages are, as whoever is sent a link reaches them.

That each is a route is asked where the routes are (`web_pages_test.test_pages`).
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from argus_testkit import Scenario, the_answer_was
from narration import the_incident_page, the_postmortem_page, the_synopsis_file

ARGUS_AT = "https://argus.example"
SOME_INCIDENT = "0191f3a2-7c44-7d1e-9b6a-3f2f5f0c8a11"


@pytest.mark.unit
@pytest.mark.parametrize("configured", [ARGUS_AT, f"{ARGUS_AT}/"],
                         ids=["bare", "with-a-slash-after-it"])
@pytest.mark.parametrize("linked_to", [the_incident_page, the_postmortem_page, the_synopsis_file])
def test_an_address_is_under_where_argus_is_reached_with_one_slash_between(
    configured: str, linked_to: Callable[[str, str], str]
) -> None:
    where_argus_was_given_no_address = linked_to("", SOME_INCIDENT)

    Scenario() \
        .given(configured) \
        .when(lambda: linked_to(configured, SOME_INCIDENT)) \
        .then(the_answer_was(expected=f"{ARGUS_AT}{where_argus_was_given_no_address}"))
