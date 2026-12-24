"""What the application decides as it is built, and what it hands its routes.

What each route does with what arrives is `component/`'s. These are the things
`an_app` refuses outright: a sender heard at `/webhooks/alerts` that it is not
handed - which would otherwise start, and answer every alert posted there with a
failure - and a second chat platform or a second sender of pushes, which would
be heard and then lost, since the rest of Argus knows one of each. And what a
page is handed to read on (`a_moment_of`): a connection holding one read-only
snapshot. And what becomes of a page that names something it was not handed
(`templates`): it fails.
"""

from __future__ import annotations

from typing import NamedTuple
from unittest.mock import create_autospec

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    as_handed,
    attempting,
    the_error_mentioned,
)
from chat_platform import ChatPlatformReads
from core.models import Alert
from jinja2 import UndefinedError
from postgres import Connections, DatabaseSettings, connect_from_env
from postgres.driver import driver_of
from push_source import PushSource
from target_repository import PYTEST_COLLECTS, CodeSearch, SuiteNaming, TargetRepository
from web_app.app import a_moment_of, an_app, templates
from web_app.pushes import WatchedRepositories

from web_app_test.framework.senders import AlertsAsArgusWritesThem

SOME_SENDER = "some-sender"
SOME_OTHER_SENDER = "some-other-sender"

DONT_CARE_DATABASE = as_handed(DatabaseSettings)(database_host="dont-care")
DONT_CARE_WATCHED = WatchedRepositories(
    repositories=(TargetRepository(name="dont-care/repository",
                                   deployed_branch="dont-care-branch",
                                   source_paths=(),
                                   suite_naming=SuiteNaming(PYTEST_COLLECTS)),),
    code_search=CodeSearch.BOTH
)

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
def test_an_app_told_to_hear_unnamed_a_sender_it_was_not_handed_is_refused() -> None:
    Scenario() \
        .given(senders_heard := {SOME_SENDER: AlertsAsArgusWritesThem()}) \
        .when(attempting(lambda: an_app(
            database=DONT_CARE_DATABASE,
            watched=DONT_CARE_WATCHED,
            alert_sources=senders_heard,
            the_unnamed_senders_name=SOME_OTHER_SENDER,
            push_sources={},
            oncall_platform=None,
            chat_platforms={}
        ))) \
        .then(all_of(
            an_error_was_raised(ValueError),
            the_error_mentioned(SOME_OTHER_SENDER)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("what", "senders_of_pushes", "chat_platforms"), [
    ("sender of pushes", [SOME_SENDER, SOME_OTHER_SENDER], []),
    ("chat platform", [], [SOME_SENDER, SOME_OTHER_SENDER])
], ids=["pushes", "chat"])
def test_an_app_handed_a_second_of_what_the_rest_of_argus_knows_one_of_is_refused(
    what: str, senders_of_pushes: list[str], chat_platforms: list[str]
) -> None:
    # Heard, a person's words on the second platform would be in no thread
    # Argus opened, and answered as received: lost, with nothing to say so. And
    # a commit pushed to the second host is one the watched repository's own
    # host has never heard of, which fails every pass of the index.
    Scenario() \
        .when(attempting(lambda: an_app(
            database=DONT_CARE_DATABASE,
            watched=DONT_CARE_WATCHED,
            alert_sources={SOME_SENDER: AlertsAsArgusWritesThem()},
            the_unnamed_senders_name=SOME_SENDER,
            push_sources={name: create_autospec(PushSource, instance=True)
                          for name in senders_of_pushes},
            oncall_platform=None,
            chat_platforms={name: create_autospec(ChatPlatformReads, instance=True)
                            for name in chat_platforms}
        ))) \
        .then(all_of(
            an_error_was_raised(ValueError),
            the_error_mentioned(what),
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
