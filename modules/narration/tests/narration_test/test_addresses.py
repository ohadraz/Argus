"""Where Argus's own pages are, as whoever is sent a link reaches them.

That each is a route is asked where the routes are (`web_pages_test.test_pages`).
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from argus_testkit import (
    Scenario,
    all_of,
    an_error_was_raised,
    as_handed,
    attempting,
    the_answer_was,
    the_error_mentioned,
)
from narration import (
    ArgusAddressSettings,
    the_incident_page,
    the_postmortem_page,
    the_synopsis_file,
)
from pydantic import ValidationError

ARGUS_AT = "https://argus.example"
SOME_INCIDENT = "0191f3a2-7c44-7d1e-9b6a-3f2f5f0c8a11"


@pytest.mark.unit
@pytest.mark.parametrize("linked_to", [the_incident_page, the_postmortem_page, the_synopsis_file])
def test_an_address_is_under_where_argus_is_reached_with_one_slash_between(
    linked_to: Callable[[str, str], str]
) -> None:
    where_argus_was_given_no_address = linked_to("", SOME_INCIDENT)

    Scenario() \
        .given(ARGUS_AT) \
        .when(lambda: linked_to(ARGUS_AT, SOME_INCIDENT)) \
        .then(the_answer_was(expected=f"{ARGUS_AT}{where_argus_was_given_no_address}"))


@pytest.mark.unit
@pytest.mark.parametrize(("configured", "read"), [
    pytest.param(ARGUS_AT, ARGUS_AT, id="bare"),
    pytest.param(f"{ARGUS_AT}/", ARGUS_AT, id="with-a-slash-after-it"),
    pytest.param("", "", id="left-empty-which-is-no-links")
])
def test_where_argus_is_reached_is_read_with_no_slash_after_it(
    configured: str, read: str
) -> None:
    Scenario() \
        .given(configured) \
        .when(lambda: as_handed(ArgusAddressSettings)(argus_base_url=configured)
              .argus_base_url) \
        .then(the_answer_was(read))


@pytest.mark.unit
def test_an_address_of_argus_s_own_that_is_none_is_refused_as_it_is_read() -> None:
    # A link under it leads nowhere, and the first to find out would be whoever
    # clicked it in the channel.
    an_address_with_no_scheme = "argus.example"

    Scenario() \
        .given(an_address_with_no_scheme) \
        .when(attempting(lambda: as_handed(ArgusAddressSettings)(
            argus_base_url=an_address_with_no_scheme
        ))) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            the_error_mentioned("argus_base_url")
        ))
