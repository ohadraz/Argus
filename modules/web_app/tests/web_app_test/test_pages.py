"""What the application an incident is read on decides as it is built, and what it hands
its routes.

What each route does with what arrives is `component/`'s. These are what `a_page_app`
refuses outright, a second sender of alerts; what a page is handed to read on
(`a_moment_of`), a connection holding one read-only snapshot; and what becomes of a
page that names something it was not handed (`templates`): it fails.
"""

from __future__ import annotations

from typing import NamedTuple
from unittest.mock import create_autospec

import pytest
from alert_source import AlertSource
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    as_handed,
    attempting,
    the_error_mentioned,
)
from core.models import Alert
from jinja2 import UndefinedError
from postgres import Connections, DatabaseSettings, connect_from_env
from postgres.driver import driver_of
from web_app.pages import a_moment_of, a_page_app, templates

SOME_SENDER = "some-sender"
SOME_OTHER_SENDER = "some-other-sender"

DONT_CARE_DATABASE = as_handed(DatabaseSettings)(database_host="dont-care")

# What `SHOW transaction_isolation` and `SHOW transaction_read_only` answer
# inside a moment, as Postgres spells them.
REPEATABLE_READ = "repeatable read"
READ_ONLY = "on"

DONT_CARE_ALERT = Alert(service="dont-care-service", alert_name="DontCareAlert")

# `severity`, misspelt.
A_MISSPELT_FIELD = "sevrity"


class _Moment(NamedTuple):
    isolation: str
    read_only: str


@pytest.mark.unit
def test_a_page_app_handed_a_second_sender_of_alerts_is_refused() -> None:
    # Its rules would be looked up on the platform of the first, which has never heard
    # of them - so an alert it sent would be walked against nothing.
    Scenario() \
        .when(attempting(lambda: a_page_app(
            database=DONT_CARE_DATABASE,
            alert_sources={name: create_autospec(AlertSource, instance=True)
                           for name in (SOME_SENDER, SOME_OTHER_SENDER)}
        ))) \
        .then(all_of(
            an_error_was_raised(ValueError),
            the_error_mentioned("sender of alerts"),
            the_error_mentioned(f"'{SOME_SENDER}'"),
            the_error_mentioned(f"'{SOME_OTHER_SENDER}'")
        ))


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
