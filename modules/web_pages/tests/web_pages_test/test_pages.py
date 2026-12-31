"""What the application an incident is read on decides as it is built, and what it hands
its routes.

What each route does with what arrives is `component/`'s. These are what a page is
handed to read on (`a_moment_of`), a connection holding one read-only snapshot; and
what becomes of a page that names something it was not handed (`templates`): it fails.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import NamedTuple

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    the_answer_was,
    the_error_mentioned,
)
from core.models import Alert
from jinja2 import UndefinedError
from narration import the_incident_page, the_postmortem_page, the_synopsis_file
from postgres import Connections, connect_from_env
from postgres.driver import driver_of
from web_pages.pages import a_moment_of, page_router, templates

# What `SHOW transaction_isolation` and `SHOW transaction_read_only` answer
# inside a moment, as Postgres spells them.
REPEATABLE_READ = "repeatable read"
READ_ONLY = "on"

DONT_CARE_ALERT = Alert(service="dont-care-service", alert_name="DontCareAlert")

# `severity`, misspelt.
A_MISSPELT_FIELD = "sevrity"


# An incident's id as an address holds one, and the address a link is written under
# where Argus was given none of its own: what is left is the route.
SOME_INCIDENT = "0191f3a2-7c44-7d1e-9b6a-3f2f5f0c8a11"
NO_ADDRESS = ""


class _Moment(NamedTuple):
    isolation: str
    read_only: str


@pytest.mark.unit
@pytest.mark.parametrize("written", [
    f"{{{{ alert.{A_MISSPELT_FIELD} }}}}",
    f"{{{{ {A_MISSPELT_FIELD} }}}}"
], ids=["a-field-of-what-it-was-handed", "a-name-of-its-own"])
def test_a_page_naming_what_it_was_not_handed_fails_rather_than_leaving_it_out(
    written: str
) -> None:
    Scenario() \
        .given(
            page := templates.env.from_string(written)
        ) \
        .when(
            attempting(lambda: page.render(alert=DONT_CARE_ALERT))
        ) \
        .then(all_of(
            an_error_was_raised(UndefinedError),
            the_error_mentioned(A_MISSPELT_FIELD)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("route", "linked_to"), [
    ("incident_page", the_incident_page),
    ("postmortem_page", the_postmortem_page),
    ("synopsis_pdf", the_synopsis_file)
])
def test_an_address_argus_sends_is_one_of_its_routes(
    route: str, linked_to: Callable[[str, str], str]
) -> None:
    # A link in a channel is followed by somebody else, long after it was sent, and
    # neither the chat nor the synopsis asks this process whether it leads anywhere.
    Scenario() \
        .given(
            served_at := str(page_router.url_path_for(route, incident_id=SOME_INCIDENT))
        ) \
        .when(
            lambda: linked_to(NO_ADDRESS, SOME_INCIDENT)
        ) \
        .then(
            the_answer_was(expected=served_at)
        )


@pytest.mark.integration
def test_a_moment_handed_to_a_page_reads_one_snapshot_and_writes_nothing(
    postgres: None
) -> None:
    Scenario() \
        .when(
            lambda: _the_moment_of(a_moment_of(connect_from_env))
        ) \
        .then(
            _the_moment_is(_Moment(isolation=REPEATABLE_READ, read_only=READ_ONLY))
        )


def _the_moment_of(connections: Connections) -> _Moment:
    with connections() as work, driver_of(work).cursor() as cursor:
        cursor.execute("SHOW transaction_isolation")
        isolation = cursor.fetchone()
        cursor.execute("SHOW transaction_read_only")
        read_only = cursor.fetchone()

    return _Moment(isolation=isolation[0] if isolation else "",
                   read_only=read_only[0] if read_only else "")


def _the_moment_is(expected: _Moment) -> Assertion[_Moment]:
    def assertion(found: _Moment) -> bool:
        if found != expected:
            raise AssertionError(
                f"Expected a page's connection to read as {expected}, got {found}."
            )

        return True

    return assertion
