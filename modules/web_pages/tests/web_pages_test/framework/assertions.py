"""What a page had to say, and what an endpoint had to answer.

Read against the rendered document rather than the view's return value, on
purpose: what a reader gets is the HTML, and a template that stopped emitting a
field would leave every assertion about the view's data passing.
"""

from __future__ import annotations

from http import HTTPStatus as HttpStatus
from typing import Final

import httpx2
from argus_testkit import Assertion
from core.models import IncidentStatus
from incident_record.repository import incidents
from postgres import connect_from_env

from web_pages_test.framework.reading import as_a_browser_builds, attribute

# What a live page includes while there is more to come, and leaves out once
# there is not. Named here because two suites look for it and a literal copied
# into both is a literal one of them can get wrong.
POLLS_FOR_MORE = "hx-trigger"

# Each element that asks by itself, by the attribute htmx reads the address from.
WHAT_POLLS: Final = ".//*[@hx-get]"


def the_page_says(text: str) -> Assertion[str]:
    def assertion(page: str) -> bool:
        if text not in page:
            raise AssertionError(f"Expected the page to say [{text}], it did not.")

        return True

    return assertion


def the_page_does_not_say(text: str) -> Assertion[str]:
    def assertion(page: str) -> bool:
        if text in page:
            raise AssertionError(f"Expected the page not to say [{text}], it did.")

        return True

    return assertion


def the_page_links_to(href: str) -> Assertion[str]:
    def assertion(page: str) -> bool:
        if f'href="{href}"' not in page:
            raise AssertionError(f"Expected the page to link to [{href}], it did not.")

        return True

    return assertion


def the_page_shows(name: str, *values: str) -> Assertion[str]:
    """Exactly these values of one `data-` attribute, in this order.

    Order and completeness together, because both are claims the page makes: a
    reader takes the first row as the newest, and an extra row nobody expected
    is as wrong as a missing one.
    """
    def assertion(page: str) -> bool:
        shown = attribute(name, page)

        if shown != list(values):
            raise AssertionError(
                f"Expected [{name}] to be {list(values)}, got {shown}."
            )

        return True

    return assertion


def the_page_keeps_asking() -> Assertion[str]:
    """That the page will come back for more of its own accord.

    The half of a live page that no rendered value shows: an incident still
    being worked has to poll, and a page that stopped would sit there looking
    correct and never update again.
    """
    def assertion(page: str) -> bool:
        if POLLS_FOR_MORE not in page:
            raise AssertionError("Expected the page to keep asking for more, it did not.")

        return True

    return assertion


def it_is_at_another_version_than(earlier: str) -> Assertion[str]:
    """That the page has moved on from `earlier`, an answer of the same address: a
    page keeps what it shows at a reply under the version it is at."""
    def assertion(page: str) -> bool:
        was_at, now_at = attribute("version", earlier), attribute("version", page)

        if now_at == was_at:
            raise AssertionError(f"Expected the page at a new version, it is still at {now_at}.")

        return True

    return assertion


def no_redraw_takes_away(line: str) -> Assertion[str]:
    """One such line on the page, outside everything a poll replaces."""
    def assertion(page: str) -> bool:
        document = as_a_browser_builds(page)
        held = len(document.findall(f".//{line}"))
        replaced = len(document.findall(f"{WHAT_POLLS}//{line}"))

        if (held, replaced) != (1, 0):
            raise AssertionError(
                f"Expected one [{line}] that no poll replaces, got {held}, "
                f"{replaced} of them inside what a poll replaces."
            )

        return True

    return assertion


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


def the_incident_is(incident_id: str, status: IncidentStatus) -> Assertion[object]:
    """The incident stands at `status` in the record, whatever the endpoint that
    was asked to move it answered."""
    def assertion(_response: object) -> bool:
        with connect_from_env() as conn:
            incident = incidents.get(conn, incident_id)

        if incident is None:
            raise AssertionError(f"No incident found with id [{incident_id}].")

        if incident.status != status:
            raise AssertionError(
                f"Expected status [{status!r}], got [{incident.status!r}]."
            )

        return True

    return assertion
