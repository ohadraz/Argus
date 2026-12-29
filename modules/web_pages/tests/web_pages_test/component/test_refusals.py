"""What somebody is shown where there is no page to show them.

A browser gets a page it can go on from, and every other caller the JSON it can
read a reason out of - the page's own script among them. The front page, which
everybody opens first, survives the one incident it cannot read, and that
incident's own pages say it is the incident that cannot be read. A database
that does not answer is neither: it says nothing about any incident, and whoever
asked is told that something went wrong and not what.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Final

import psycopg
import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    calling,
    one_record_was_logged,
)
from core import utc_now
from core.models import Alert
from core.stored import NewerShape, RowUnreadable
from core.telemetry import ARGUS_INCIDENT_ID
from fastapi.testclient import TestClient
from httpx2 import Response
from incident_events import OnsetDetected
from incident_record import CurrentIncidentUnreadable
from incident_record.repository import events, incidents, runs
from incident_record.repository.shapes import ALERT, RECORD_SHAPES
from postgres import StoreUnavailable, UnitOfWork, connect_from_env, translating
from psycopg import sql
from web_serving import connections_of

from web_pages_test.framework.application import app

SOME_ALERT: Final = Alert(service="some-service", alert_name="SomeAlert")

AN_ID_NO_INCIDENT_HAS: Final = "00000000-0000-0000-0000-000000000000"
AN_UNKNOWN_INCIDENT: Final = f"/incidents/{AN_ID_NO_INCIDENT_HAS}"
AN_UNKNOWN_ADDRESS: Final = "/no-such-page"
AN_UNKNOWN_SENDER: Final = "/webhooks/alerts/no-such-sender"
# What somebody has who copied an id off a page, which shows this much of one.
NOT_A_WHOLE_ID: Final = AN_ID_NO_INCIDENT_HAS[:8]
THE_FRONT_PAGE: Final = "/"
ITS_POLL: Final = "/now"

# What a browser opening an address asks for, and what htmx asks for.
A_BROWSER: Final = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
THE_PAGES_SCRIPT: Final = "*/*"

THE_WAY_ON: Final = '<a href="/history"'
CANNOT_BE_SHOWN_NOW: Final = "Argus could not show this page"
THE_SERVERS_OWN_WORDS: Final = "Internal Server Error"
# What the store says went wrong, which is the log's to say.
WHAT_WENT_WRONG: Final = "some-database-is-not-there"
CANNOT_BE_READ: Final = "Argus has an incident it cannot read."
THE_APP: Final = "web_pages.pages"
CANNOT_BE_SHOWN: Final = "current incident cannot be shown: its record cannot be read"
ITS_PAGE_CANNOT_BE_SHOWN: Final = "incident cannot be shown: its record cannot be read"

# A kind of event no release of this one publishes.
SOME_KIND_YET_TO_COME: Final = "some-kind-of-event-yet-to-come"
SOME_ONSET: Final = "2026-08-30T10:03:00Z"
# And a state none of its runs is left in.
SOME_STATE_YET_TO_COME: Final = "some-state-yet-to-come"

# The tables a page's reads are stopped at, and how long a read waits there
# before its database is taken not to have answered.
THE_INCIDENTS: Final = "incident"
THE_ACCOUNTS: Final = "incident_event"
A_MOMENT_TO_WAIT_FOR_A_LOCK: Final = "10ms"

ITS_PAGE: Final = "/incidents/{}"
ITS_WALK: Final = "/incidents/{}/walk"
ITS_POSTMORTEM: Final = "/incidents/{}/postmortem"
ITS_POSTMORTEM_PDF: Final = "/incidents/{}/postmortem.pdf"
ITS_SYNOPSIS_PDF: Final = "/incidents/{}/synopsis.pdf"


def _with_no_readable_alert(conn: psycopg.Connection, incident_id: str) -> None:
    """An empty object where the incident's alert was, missing the service and
    the name every alert has. By hand after the repository wrote it, as each of
    these is, since the repository writes nothing it cannot read."""
    conn.execute("UPDATE incident SET alert_payload = '{}' WHERE id = %s", (incident_id,))


def _with_an_alert_a_newer_argus_wrote(conn: psycopg.Connection, incident_id: str) -> None:
    conn.execute("UPDATE incident SET shape = %s WHERE id = %s",
                 (RECORD_SHAPES.current(ALERT) + 1, incident_id))


def _with_a_line_nobody_can_read(conn: psycopg.Connection, incident_id: str) -> None:
    events.record(conn, OnsetDetected(incident_id=incident_id, onset=SOME_ONSET))
    conn.execute("UPDATE incident_event SET payload = '{}' WHERE incident_id = %s",
                 (incident_id,))


def _with_a_line_a_newer_argus_wrote(conn: psycopg.Connection, incident_id: str) -> None:
    events.record(conn, OnsetDetected(incident_id=incident_id, onset=SOME_ONSET))
    conn.execute("UPDATE incident_event SET kind = %s WHERE incident_id = %s",
                 (SOME_KIND_YET_TO_COME, incident_id))


def _with_a_run_a_newer_argus_moved_on(conn: psycopg.Connection, incident_id: str) -> None:
    run_id = runs.enqueue(conn, incident_id)
    conn.execute("UPDATE incident_run SET state = %s WHERE id = %s",
                 (SOME_STATE_YET_TO_COME, run_id))


# What leaves an incident's record unreadable, written onto a readable one.
type Spoiling = Callable[[psycopg.Connection, str], None]


@pytest.mark.component
@pytest.mark.parametrize("address", [
    AN_UNKNOWN_INCIDENT, f"{AN_UNKNOWN_INCIDENT}/postmortem", AN_UNKNOWN_ADDRESS
], ids=["incident", "postmortem", "no-such-address"])
def test_a_browser_is_shown_a_page_where_there_is_nothing_at_an_address(address: str) -> None:
    Scenario() \
        .given() \
        .when(
            lambda: _answer_to(address, accepting=A_BROWSER)
        ) \
        .then(all_of(
            _it_was_answered(404, "text/html"),
            _it_says("Not Found"),
            _it_says(THE_WAY_ON)
        ))


@pytest.mark.component
def test_the_page_says_which_incident_there_is_none_of() -> None:
    Scenario() \
        .given() \
        .when(
            lambda: _answer_to(AN_UNKNOWN_INCIDENT, accepting=A_BROWSER)
        ) \
        .then(all_of(
            _it_was_answered(404, "text/html"),
            _it_says(f"no incident {AN_ID_NO_INCIDENT_HAS}")
        ))


@pytest.mark.component
def test_everybody_else_is_refused_in_json() -> None:
    # The page's script reads a refused press's reason out of this.
    Scenario() \
        .given() \
        .when(
            lambda: _answer_to(AN_UNKNOWN_INCIDENT, accepting=THE_PAGES_SCRIPT)
        ) \
        .then(all_of(
            _it_was_answered(404, "application/json"),
            _its_reason_is(f"no incident {AN_ID_NO_INCIDENT_HAS}")
        ))


@pytest.mark.component
def test_whoever_posts_is_refused_in_json_whatever_it_says_it_accepts() -> None:
    # Some HTTP clients name HTML among what they accept unless told otherwise,
    # and a webhook's sender logs the reason it is given.
    Scenario() \
        .given() \
        .when(
            lambda: _answer_to(AN_UNKNOWN_SENDER, accepting=A_BROWSER, method="POST")
        ) \
        .then(
            _it_was_answered(404, "application/json")
        )


@pytest.mark.component
@pytest.mark.parametrize(("method", "address"), [
    ("GET", "/incidents/{}"),
    ("GET", "/incidents/{}/walk"),
    ("GET", "/incidents/{}/postmortem"),
    ("GET", "/incidents/{}/postmortem.pdf"),
    ("GET", "/incidents/{}/synopsis.pdf"),
    ("POST", "/incidents/{}/withdraw"),
    ("POST", "/incidents/{}/resolve")
], ids=["page", "walk", "postmortem", "postmortem-pdf", "synopsis-pdf", "withdraw", "resolve"])
def test_there_is_no_incident_by_part_of_an_id(method: str, address: str) -> None:
    Scenario() \
        .given() \
        .when(
            lambda: _answer_to(address.format(NOT_A_WHOLE_ID),
                               accepting=THE_PAGES_SCRIPT, method=method)
        ) \
        .then(all_of(
            _it_was_answered(404, "application/json"),
            _its_reason_is(f"no incident {NOT_A_WHOLE_ID}")
        ))


@pytest.mark.component
@pytest.mark.parametrize("spoiled", [
    _with_no_readable_alert, _with_an_alert_a_newer_argus_wrote,
    _with_a_line_nobody_can_read, _with_a_line_a_newer_argus_wrote,
    _with_a_run_a_newer_argus_moved_on
], ids=["its-row", "its-row-newer", "a-line", "a-line-newer", "its-run-newer"])
@pytest.mark.parametrize("address", [THE_FRONT_PAGE, ITS_POLL], ids=["front-page", "its-poll"])
def test_the_front_page_says_there_is_an_incident_it_cannot_read(
    address: str, spoiled: Spoiling, caplog: pytest.LogCaptureFixture
) -> None:
    # Any line of its account, and how far its run has got, as much as its row:
    # any of them would otherwise take the page everybody opens down for as long
    # as that incident is current.
    _a_readable_incident()
    unreadable = _an_incident_left(spoiled)

    Scenario() \
        .given(
            calling(lambda: caplog.set_level(logging.WARNING, logger=THE_APP))
        ) \
        .when(
            lambda: _answer_to(address, accepting=A_BROWSER)
        ) \
        .then(all_of(
            _it_was_answered(200, "text/html"),
            _it_says(CANNOT_BE_READ),
            _it_says(THE_WAY_ON),
            _it_says(f'hx-get="{ITS_POLL}"'),
            one_record_was_logged(caplog, THE_APP, logging.WARNING, CANNOT_BE_SHOWN,
                                  {ARGUS_INCIDENT_ID: unreadable},
                                  failure=CurrentIncidentUnreadable)
        ))


@pytest.mark.component
@pytest.mark.parametrize(("spoiled", "said", "failure"), [
    (_with_no_readable_alert, "the record of incident {} cannot be read", RowUnreadable),
    (_with_an_alert_a_newer_argus_wrote,
     "the record of incident {} was written by a newer Argus than this one, "
     "which cannot read it", NewerShape)
], ids=["nobody-can-read-it", "a-newer-argus-wrote-it"])
@pytest.mark.parametrize("address", [
    ITS_PAGE, ITS_WALK, ITS_POSTMORTEM, ITS_POSTMORTEM_PDF, ITS_SYNOPSIS_PDF
], ids=["page", "walk", "postmortem", "postmortem-pdf", "synopsis-pdf"])
def test_an_incident_s_own_pages_say_its_record_cannot_be_read(
    address: str,
    spoiled: Spoiling,
    said: str,
    failure: type[RowUnreadable],
    caplog: pytest.LogCaptureFixture
) -> None:
    # Whether a newer Argus wrote it too: that one mends itself once the
    # upgrade is through, and the other needs somebody to look. An error either
    # way: the page is refused until somebody upgrades or mends the record.
    unreadable = _an_incident_left(spoiled)

    Scenario() \
        .given(
            calling(lambda: caplog.set_level(logging.WARNING, logger=THE_APP))
        ) \
        .when(
            lambda: _answer_to(address.format(unreadable), accepting=A_BROWSER)
        ) \
        .then(all_of(
            _it_was_answered(500, "text/html"),
            _it_says(said.format(unreadable)),
            _it_says(THE_WAY_ON),
            one_record_was_logged(caplog, THE_APP, logging.ERROR, ITS_PAGE_CANNOT_BE_SHOWN,
                                  {ARGUS_INCIDENT_ID: unreadable}, failure=failure)
        ))


@pytest.mark.component
@pytest.mark.parametrize(("spoiled", "said"), [
    (_with_a_line_nobody_can_read, "the record of incident {} cannot be read"),
    (_with_a_line_a_newer_argus_wrote,
     "the record of incident {} was written by a newer Argus than this one, "
     "which cannot read it"),
    (_with_a_run_a_newer_argus_moved_on,
     "the record of incident {} was written by a newer Argus than this one, "
     "which cannot read it")
], ids=["nobody-can-read-it", "a-newer-argus-wrote-it", "a-newer-argus-moved-its-run-on"])
@pytest.mark.parametrize("address", [ITS_PAGE, ITS_WALK, ITS_POSTMORTEM],
                         ids=["page", "walk", "postmortem"])
def test_a_page_telling_an_incident_s_account_says_where_a_part_of_it_cannot_be_read(
    address: str, spoiled: Spoiling, said: str
) -> None:
    unreadable = _an_incident_left(spoiled)

    Scenario() \
        .when(
            lambda: _answer_to(address.format(unreadable), accepting=THE_PAGES_SCRIPT)
        ) \
        .then(all_of(
            _it_was_answered(500, "application/json"),
            _its_reason_is(said.format(unreadable))
        ))


@pytest.mark.component
@pytest.mark.parametrize(("address", "stopped_at"), [
    (THE_FRONT_PAGE, THE_ACCOUNTS),
    (ITS_POLL, THE_ACCOUNTS),
    (ITS_PAGE, THE_ACCOUNTS),
    (ITS_WALK, THE_ACCOUNTS),
    (ITS_POSTMORTEM, THE_INCIDENTS),
    (ITS_POSTMORTEM_PDF, THE_INCIDENTS),
    (ITS_SYNOPSIS_PDF, THE_INCIDENTS)
], ids=["front-page", "its-poll", "page", "walk", "postmortem", "postmortem-pdf", "synopsis-pdf"])
def test_a_database_that_does_not_answer_is_not_said_to_be_an_incident_that_cannot_be_read(
    address: str, stopped_at: str
) -> None:
    # It is nothing about this incident, and a page saying it was would send
    # somebody looking for a bad row while the database is down. Raised as the
    # store says it, through connections as the process's pool hands them out,
    # so the server answers it as any failure it did not foresee.
    readable = _a_readable_incident()
    app.dependency_overrides[connections_of] = lambda: translating(_giving_up_on_a_lock)

    try:
        with _held_by_somebody_else(stopped_at):
            Scenario() \
                .when(
                    attempting(lambda: _answer_to(address.format(readable), accepting=A_BROWSER))
                ) \
                .then(
                    an_error_was_raised(StoreUnavailable)
                )
    finally:
        app.dependency_overrides.pop(connections_of, None)


@pytest.mark.component
@pytest.mark.parametrize("address", [THE_FRONT_PAGE, AN_UNKNOWN_INCIDENT],
                         ids=["front-page", "incident"])
def test_a_browser_is_shown_a_page_where_something_went_wrong(address: str) -> None:
    with _the_database_gone():
        Scenario() \
            .when(
                lambda: _what_a_failure_is_answered_with(address, accepting=A_BROWSER)
            ) \
            .then(all_of(
                _it_was_answered(500, "text/html"),
                _it_says(CANNOT_BE_SHOWN_NOW),
                _it_says(THE_WAY_ON),
                _it_does_not_say(WHAT_WENT_WRONG)
            ))


@pytest.mark.component
@pytest.mark.parametrize(("method", "address", "accepting"), [
    ("GET", ITS_POLL, THE_PAGES_SCRIPT),
    ("POST", f"{AN_UNKNOWN_INCIDENT}/withdraw", A_BROWSER)
], ids=["a-poll", "whoever-posts"])
def test_everybody_else_is_told_of_a_failure_in_the_server_s_own_words(
    method: str, address: str, accepting: str
) -> None:
    with _the_database_gone():
        Scenario() \
            .when(
                lambda: _what_a_failure_is_answered_with(address, accepting=accepting,
                                                         method=method)
            ) \
            .then(all_of(
                _it_was_answered(500, "text/plain"),
                _it_says_no_more_than(THE_SERVERS_OWN_WORDS)
            ))


def _a_readable_incident() -> str:
    with connect_from_env() as conn:
        return incidents.create(conn, SOME_ALERT, at=utc_now())


def _an_incident_left(spoiled: Spoiling) -> str:
    """An incident the repository wrote, and `spoiled` then left unreadable."""
    with connect_from_env() as conn:
        incident_id = incidents.create(conn, SOME_ALERT, at=utc_now())
        spoiled(conn, incident_id)

        return incident_id


@contextmanager
def _giving_up_on_a_lock() -> Iterator[psycopg.Connection]:
    """A connection whose reads fail where they would wait on a table somebody
    else holds, as they do where a database stops answering."""
    with connect_from_env() as conn:
        conn.execute(sql.SQL("SET lock_timeout = {}").format(A_MOMENT_TO_WAIT_FOR_A_LOCK))
        conn.commit()

        yield conn


@contextmanager
def _the_database_gone() -> Iterator[None]:
    """No connection to be had by any route, for as long as the block is running."""
    app.dependency_overrides[connections_of] = lambda: _refusing_every_connection

    try:
        yield
    finally:
        app.dependency_overrides.pop(connections_of, None)


@contextmanager
def _refusing_every_connection() -> Iterator[UnitOfWork]:
    raise StoreUnavailable(WHAT_WENT_WRONG, sqlstate=None)
    yield


@contextmanager
def _held_by_somebody_else(table: str) -> Iterator[None]:
    """The table held so that nobody can read it, for as long as the block is
    running."""
    with connect_from_env() as conn:
        conn.execute(sql.SQL("LOCK TABLE {} IN ACCESS EXCLUSIVE MODE").format(
            sql.Identifier(table)))

        yield


def _answer_to(address: str, *, accepting: str, method: str = "GET") -> Response:
    with TestClient(app) as client:
        return client.request(method, address, headers={"Accept": accepting})


def _what_a_failure_is_answered_with(address: str,
                                     *,
                                     accepting: str,
                                     method: str = "GET") -> Response:
    """The answer to whoever asked, where `_answer_to` raises what the server
    logs once it has answered."""
    with TestClient(app, raise_server_exceptions=False) as client:
        return client.request(method, address, headers={"Accept": accepting})


def _it_was_answered(status: int, kind: str) -> Assertion[Response]:
    def assertion(response: Response) -> bool:
        answered = (response.status_code, response.headers["content-type"].partition(";")[0])

        if answered != (status, kind):
            raise AssertionError(f"Expected an answer of {(status, kind)}, got {answered}.")

        return True

    return assertion


def _it_says(expected: str) -> Assertion[Response]:
    def assertion(response: Response) -> bool:
        if expected not in response.text:
            raise AssertionError(f"Expected the answer to say [{expected}], got [{response.text}].")

        return True

    return assertion


def _it_does_not_say(unexpected: str) -> Assertion[Response]:
    def assertion(response: Response) -> bool:
        if unexpected in response.text:
            raise AssertionError(
                f"Expected the answer not to say [{unexpected}], got [{response.text}]."
            )

        return True

    return assertion


def _it_says_no_more_than(expected: str) -> Assertion[Response]:
    def assertion(response: Response) -> bool:
        if response.text != expected:
            raise AssertionError(f"Expected the answer [{expected}], got [{response.text}].")

        return True

    return assertion


def _its_reason_is(expected: str) -> Assertion[Response]:
    def assertion(response: Response) -> bool:
        reason = response.json()["detail"]

        if reason != expected:
            raise AssertionError(f"Expected the reason [{expected}], got [{reason}].")

        return True

    return assertion
