"""The files a page is drawn with: its stylesheet, its scripts and its pictures.

They are files of their own so that a browser keeps them, and is sent a page
alone when somebody moves to the next one. What it keeps can be out of date, so
it is told to ask before using it.
"""

from __future__ import annotations

from http import HTTPStatus as HttpStatus
from typing import Final

import httpx2
import pytest
from argus_testkit import Assertion, Scenario, all_of
from fastapi.testclient import TestClient

from web_pages_test.framework.application import app
from web_pages_test.framework.assertions import the_response_was
from web_pages_test.framework.incidents import an_incident_with_every_table
from web_pages_test.framework.reading import as_a_browser_builds, page_at, words_of

THE_HISTORY: Final = "/history"
A_POSTMORTEM: Final = "/incidents/{}/postmortem"

THE_STYLESHEET: Final = "/assets/page.css"
THE_SCRIPT: Final = "/assets/page.js"
HTMX: Final = "/assets/htmx.min.js"
IDIOMORPH: Final = "/assets/idiomorph.min.js"
THE_LOGO: Final = "/assets/argus.png"
THE_TAB_ICON: Final = "/assets/favicon.svg"

ASK_BEFORE_USING_A_KEPT_COPY: Final = "no-cache"


@pytest.mark.component
@pytest.mark.parametrize("address", [THE_HISTORY, A_POSTMORTEM], ids=["history", "postmortem"])
def test_a_page_names_its_stylesheet_before_its_scripts_and_carries_neither(address: str) -> None:
    # A script waits only for a stylesheet above it, and the page's script
    # scrolls tables that do not scroll until they have their style.
    incident_id = an_incident_with_every_table()

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at(address.format(incident_id))
        ) \
        .then(
            all_of(
                _it_names_in_order([THE_STYLESHEET, HTMX, IDIOMORPH, THE_SCRIPT]),
                _it_carries_no_style_and_no_script
            )
        )


@pytest.mark.component
@pytest.mark.parametrize("address", [THE_STYLESHEET, THE_SCRIPT, HTMX, IDIOMORPH, THE_LOGO,
                                     THE_TAB_ICON])
def test_a_browser_asks_before_it_uses_the_copy_it_kept(address: str) -> None:
    # Nothing in the address says which version is meant. A copy used without
    # asking would draw a newly deployed page with the stylesheet before it.
    Scenario() \
        .given() \
        .when(
            lambda: _what_is_served_at(address)
        ) \
        .then(
            all_of(
                the_response_was(HttpStatus.OK),
                _a_kept_copy_is(ASK_BEFORE_USING_A_KEPT_COPY)
            )
        )


@pytest.mark.component
def test_a_kept_copy_that_is_still_right_is_not_sent_again() -> None:
    kept = _what_is_served_at(THE_STYLESHEET).headers["etag"]

    Scenario() \
        .given(
            kept
        ) \
        .when(
            lambda: _what_is_served_at(THE_STYLESHEET, unless_it_is=kept)
        ) \
        .then(
            all_of(
                the_response_was(HttpStatus.NOT_MODIFIED),
                _a_kept_copy_is(ASK_BEFORE_USING_A_KEPT_COPY)
            )
        )


def _what_is_served_at(address: str, *, unless_it_is: str | None = None) -> httpx2.Response:
    asked_with = {"If-None-Match": unless_it_is} if unless_it_is else {}

    with TestClient(app) as client:
        return client.get(address, headers=asked_with)


def _it_names_in_order(expected: list[str]) -> Assertion[str]:
    """Every stylesheet and every script of the page, as one list, because which
    comes first is what decides whether a script waits for a stylesheet."""
    def assertion(page: str) -> bool:
        found = [element.get("src") or element.get("href")
                 for element in as_a_browser_builds(page).iter()
                 if element.tag == "script" or element.get("rel") == "stylesheet"]

        if found != expected:
            raise AssertionError(
                f"Expected the page's stylesheets and scripts to be {expected}, in that order, "
                f"got {found}."
            )

        return True

    return assertion


def _it_carries_no_style_and_no_script(page: str) -> bool:
    carried = [element.tag for element in as_a_browser_builds(page).iter()
               if element.tag in ("style", "script") and words_of(element)]

    if carried:
        raise AssertionError(f"Expected no style and no script in the page itself, got {carried}.")

    return True


def _a_kept_copy_is(expected: str) -> Assertion[httpx2.Response]:
    """What the answer tells a browser about using the copy it keeps."""
    def assertion(response: httpx2.Response) -> bool:
        found = response.headers.get("cache-control")

        if found != expected:
            raise AssertionError(f"Expected a [cache-control] of [{expected}], got [{found}].")

        return True

    return assertion
