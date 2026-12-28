"""Which Argus incidents an on-call platform's page is about, and which of the
platform's pages are about one incident.

Those an earlier read already linked to the page, and those holding one of the
keys its senders stamped on it that were going on while it was open. A key does
not name one incident. Every firing of an alert group pages under the group's
one key, so an alert that stopped and started again leaves two Argus incidents
holding it - and the platform opened a page for each. What tells them apart is
time: the page is about the incidents going on while it was. Never an older one
that merely shares the key, which is how a resolution of today's page used to
resolve last week's incident and leave today's open.

When the page was open is the platform's to say, and is read only where some
incident holds a key to weigh against it: most pages are about incidents Argus
never opened, and a platform that cannot say must not fail a match the link
alone settled.

Asked the other way round, of an incident being written up, a page already
linked is the whole answer. Only without one are the pages under its keys read,
and time tells them apart again.

The names are stood in for, because their rows are asserted against a real
database in their own suite. What belongs here is the decision made on them.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import Mock, call, create_autospec

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    the_answer_was,
)
from core.models import NOTIFICATION_KEY, ON_CALL_INCIDENT, IncidentStatus, Lifespan, Reference
from incident_record import (
    IncidentNames,
    IncidentReads,
    IncidentStanding,
    ReadPagesLife,
    ReadPagesUnder,
    incidents_a_page_is_about,
    pages_about_an_incident,
)

# The on-call platform's name, as its adapter gives it.
SOME_PLATFORM = "PagerDuty"
SOME_PAGE = "Q2FJZEW25HFSAW"
SOME_OTHER_PAGE = "Q0N5RRK7RT1Q46"
SOME_ARGUS_INCIDENT = "4c1e2a50-0000-4000-8000-000000000001"
SOME_OTHER_ARGUS_INCIDENT = "4c1e2a50-0000-4000-8000-000000000002"
SOME_KEY = "61118811129051d2ae8f1e4a0e1ba2b37f38f44a73bf44cb0b29ce81df1f57d3"

# When the page was open: from the moment the platform opened it to the moment
# the person resolved it.
THE_PAGE_OPENED = datetime(2026, 10, 14, 16, 0, tzinfo=UTC)
THE_PAGE_RESOLVED = THE_PAGE_OPENED + timedelta(minutes=40)
THE_PAGES_LIFE = Lifespan(began_at=THE_PAGE_OPENED, ended_at=THE_PAGE_RESOLVED)
A_MINUTE = timedelta(minutes=1)
A_DAY = timedelta(days=1)

NO_KEYS: list[str] = []


class _TheLifeUnreadable(Exception):
    """The platform failing to say when its page was open."""


class _ThePagesUnreadable(Exception):
    """The platform failing to say which pages it holds under a key."""


@pytest.mark.unit
def test_an_incident_holding_the_pages_key_while_the_page_was_open_is_about_it() -> None:
    names = _names_holding({(NOTIFICATION_KEY, SOME_KEY): [_an_incident_during_the_page()]})

    Scenario() \
        .when(lambda: incidents_a_page_is_about(names, SOME_PAGE, [SOME_KEY],
                                                _the_pages_life())) \
        .then(_it_is_about([SOME_ARGUS_INCIDENT]))


@pytest.mark.unit
def test_an_incident_already_linked_to_the_page_is_about_it() -> None:
    # An earlier read matched the two, and that match stands whatever the keys
    # say now.
    names = _names_holding({(ON_CALL_INCIDENT, SOME_PAGE): [_an_incident_during_the_page()]})

    Scenario() \
        .when(lambda: incidents_a_page_is_about(names, SOME_PAGE, NO_KEYS,
                                                _the_pages_life())) \
        .then(_it_is_about([SOME_ARGUS_INCIDENT]))


@pytest.mark.unit
def test_an_incident_both_linked_and_keyed_is_named_once() -> None:
    the_incident = _an_incident_during_the_page()
    names = _names_holding({(ON_CALL_INCIDENT, SOME_PAGE): [the_incident],
                            (NOTIFICATION_KEY, SOME_KEY): [the_incident]})

    Scenario() \
        .when(lambda: incidents_a_page_is_about(names, SOME_PAGE, [SOME_KEY],
                                                _the_pages_life())) \
        .then(_it_is_about([SOME_ARGUS_INCIDENT]))


@pytest.mark.unit
def test_of_incidents_sharing_the_key_only_the_one_the_page_was_open_for_is_about_it() -> None:
    # The alert fired, Argus escalated, the alert stopped and the platform
    # closed its page; then it fired again, under the same key, and the
    # platform opened another. That page is about today's incident - and not
    # last week's, escalated and still resolvable.
    names = _names_holding({(NOTIFICATION_KEY, SOME_KEY): [
        _an_incident_over_before_the_page(SOME_OTHER_ARGUS_INCIDENT),
        _an_incident_during_the_page()
    ]})

    Scenario() \
        .when(lambda: incidents_a_page_is_about(names, SOME_PAGE, [SOME_KEY],
                                                _the_pages_life())) \
        .then(_it_is_about([SOME_ARGUS_INCIDENT]))


@pytest.mark.unit
def test_every_incident_the_page_was_open_for_is_about_it() -> None:
    # Argus said it mitigated the first and the alarm went on, so its reminder
    # opened a second - while the platform kept the one page open across both.
    names = _names_holding({(NOTIFICATION_KEY, SOME_KEY): [
        _an_incident(SOME_OTHER_ARGUS_INCIDENT, IncidentStatus.MITIGATED,
                     created_at=THE_PAGE_OPENED, ended_at=THE_PAGE_OPENED + 10 * A_MINUTE),
        _an_incident(SOME_ARGUS_INCIDENT, IncidentStatus.ESCALATED,
                     created_at=THE_PAGE_OPENED + 20 * A_MINUTE,
                     ended_at=THE_PAGE_OPENED + 25 * A_MINUTE)
    ]})

    Scenario() \
        .when(lambda: incidents_a_page_is_about(names, SOME_PAGE, [SOME_KEY],
                                                _the_pages_life())) \
        .then(_it_is_about([SOME_ARGUS_INCIDENT, SOME_OTHER_ARGUS_INCIDENT]))


@pytest.mark.unit
def test_a_page_opened_after_every_incident_under_its_key_ended_is_about_none() -> None:
    # Argus never had today's firing - it arrived nowhere, or was refused -
    # and the key's only holder is an incident that was over before the page
    # opened. Naming that one would carry a person's word to the wrong
    # incident.
    names = _names_holding({(NOTIFICATION_KEY, SOME_KEY): [
        _an_incident_over_before_the_page(SOME_ARGUS_INCIDENT)
    ]})

    Scenario() \
        .when(lambda: incidents_a_page_is_about(names, SOME_PAGE, [SOME_KEY],
                                                _the_pages_life())) \
        .then(_it_is_about([]))


@pytest.mark.unit
def test_a_page_no_incident_is_known_by_is_about_none() -> None:
    # The webhook covers every incident on the services it watches, and Argus
    # opened only some of them.
    names = _names_holding({})

    Scenario() \
        .when(lambda: incidents_a_page_is_about(names, SOME_PAGE, [SOME_KEY],
                                                _the_pages_life())) \
        .then(_it_is_about([]))


@pytest.mark.unit
def test_the_pages_life_is_not_read_where_no_incident_holds_one_of_its_keys() -> None:
    # Linked, so the page is about it - and nothing keyed to weigh, so when the
    # page was open is never asked: a platform that cannot say must not fail a
    # match the link alone settled.
    names = _names_holding({(ON_CALL_INCIDENT, SOME_PAGE): [_an_incident_during_the_page()]})
    the_pages_life = _the_pages_life()

    Scenario() \
        .when(lambda: incidents_a_page_is_about(names, SOME_PAGE, [SOME_KEY],
                                                the_pages_life)) \
        .then(all_of(
            _it_is_about([SOME_ARGUS_INCIDENT]),
            _the_pages_life_was_read(the_pages_life, times=0)
        ))


@pytest.mark.unit
def test_the_pages_life_is_read_once_however_many_incidents_hold_its_keys() -> None:
    # One page, open once: asking the platform again for each incident would
    # be a call to somebody else's API per incident for the same answer.
    names = _names_holding({(NOTIFICATION_KEY, SOME_KEY): [
        _an_incident_over_before_the_page(SOME_OTHER_ARGUS_INCIDENT),
        _an_incident_during_the_page()
    ]})
    the_pages_life = _the_pages_life()

    Scenario() \
        .when(lambda: incidents_a_page_is_about(names, SOME_PAGE, [SOME_KEY],
                                                the_pages_life)) \
        .then(_the_pages_life_was_read(the_pages_life, times=1))


@pytest.mark.unit
def test_a_failing_read_of_the_pages_life_is_raised() -> None:
    # Raised rather than swallowed, so the delivery is answered as a failure
    # and sent again - a match lost to a blip would be a person's word Argus
    # never heard.
    names = _names_holding({(NOTIFICATION_KEY, SOME_KEY): [_an_incident_during_the_page()]})
    the_pages_life = create_autospec(ReadPagesLife, instance=True,
                                     side_effect=_TheLifeUnreadable("unreachable"))

    Scenario() \
        .when(attempting(lambda: incidents_a_page_is_about(names, SOME_PAGE, [SOME_KEY],
                                                           the_pages_life))) \
        .then(an_error_was_raised(_TheLifeUnreadable))


@pytest.mark.unit
def test_a_page_already_linked_to_the_incident_is_the_answer_and_the_platform_is_not_asked(
) -> None:
    # Another page is open under the same key, and could only turn the one answer
    # an earlier match settled into two nobody can tell apart.
    pages_under = _a_platform_holding({SOME_OTHER_PAGE: THE_PAGES_LIFE})

    Scenario() \
        .given(names := _names_of_the_incident(pages=[SOME_PAGE], keys=[SOME_KEY])) \
        .when(lambda: pages_about_an_incident(names, _reads_of_an_incident_during_the_page(),
                                              SOME_ARGUS_INCIDENT,
                                              platform=SOME_PLATFORM,
                                              pages_under=pages_under)) \
        .then(all_of(
            the_answer_was([SOME_PAGE]),
            _the_platform_was_asked_for(pages_under, []),
            _the_incident_was_linked_to(names, [])
        ))


@pytest.mark.unit
def test_the_one_page_open_under_the_incidents_key_is_about_it_and_is_linked() -> None:
    # Linked, so that the next question goes straight to it, and so that a second
    # incident the page stays open for is counted as sharing it.
    pages_under = _a_platform_holding({SOME_PAGE: THE_PAGES_LIFE})

    Scenario() \
        .given(names := _names_of_the_incident(pages=[], keys=[SOME_KEY])) \
        .when(lambda: pages_about_an_incident(names, _reads_of_an_incident_during_the_page(),
                                              SOME_ARGUS_INCIDENT,
                                              platform=SOME_PLATFORM,
                                              pages_under=pages_under)) \
        .then(all_of(
            the_answer_was([SOME_PAGE]),
            _the_platform_was_asked_for(pages_under, [[SOME_KEY]]),
            _the_incident_was_linked_to(names, [
                Reference(source=SOME_PLATFORM, kind=ON_CALL_INCIDENT, value=SOME_PAGE)
            ])
        ))


@pytest.mark.unit
def test_of_the_pages_under_the_key_the_one_open_during_the_incident_is_about_it() -> None:
    # The alert fired last week too, under the same key, and that page closed
    # when its alert stopped. Last week's minutes are last week's incident's.
    pages_under = _a_platform_holding({SOME_OTHER_PAGE: _a_life_last_week(),
                                       SOME_PAGE: THE_PAGES_LIFE})

    Scenario() \
        .given(names := _names_of_the_incident(pages=[], keys=[SOME_KEY])) \
        .when(lambda: pages_about_an_incident(names, _reads_of_an_incident_during_the_page(),
                                              SOME_ARGUS_INCIDENT,
                                              platform=SOME_PLATFORM,
                                              pages_under=pages_under)) \
        .then(all_of(
            the_answer_was([SOME_PAGE]),
            _the_incident_was_linked_to(names, [
                Reference(source=SOME_PLATFORM, kind=ON_CALL_INCIDENT, value=SOME_PAGE)
            ])
        ))


@pytest.mark.unit
def test_two_pages_open_during_the_incident_are_both_answered_and_neither_is_linked() -> None:
    # Nothing here can say which of the two was opened for this incident, and a
    # link to either would be read ever after as somebody having said so.
    pages_under = _a_platform_holding({SOME_PAGE: THE_PAGES_LIFE,
                                       SOME_OTHER_PAGE: THE_PAGES_LIFE})

    Scenario() \
        .given(names := _names_of_the_incident(pages=[], keys=[SOME_KEY])) \
        .when(lambda: pages_about_an_incident(names, _reads_of_an_incident_during_the_page(),
                                              SOME_ARGUS_INCIDENT,
                                              platform=SOME_PLATFORM,
                                              pages_under=pages_under)) \
        .then(all_of(
            the_answer_was([SOME_PAGE, SOME_OTHER_PAGE]),
            _the_incident_was_linked_to(names, [])
        ))


@pytest.mark.unit
def test_a_page_that_closed_before_the_incident_began_is_not_about_it() -> None:
    # Only last week's firing paged anybody. This incident was not paged for,
    # and last week's page is not evidence that it was.
    pages_under = _a_platform_holding({SOME_PAGE: _a_life_last_week()})

    Scenario() \
        .given(names := _names_of_the_incident(pages=[], keys=[SOME_KEY])) \
        .when(lambda: pages_about_an_incident(names, _reads_of_an_incident_during_the_page(),
                                              SOME_ARGUS_INCIDENT,
                                              platform=SOME_PLATFORM,
                                              pages_under=pages_under)) \
        .then(all_of(
            the_answer_was([]),
            _the_incident_was_linked_to(names, [])
        ))


@pytest.mark.unit
def test_an_incident_no_monitor_paged_for_under_a_key_is_behind_no_page() -> None:
    # Nothing to ask the platform by: every page it holds would be somebody
    # else's.
    pages_under = _a_platform_holding({SOME_PAGE: THE_PAGES_LIFE})

    Scenario() \
        .given(names := _names_of_the_incident(pages=[], keys=NO_KEYS)) \
        .when(lambda: pages_about_an_incident(names, _reads_of_an_incident_during_the_page(),
                                              SOME_ARGUS_INCIDENT,
                                              platform=SOME_PLATFORM,
                                              pages_under=pages_under)) \
        .then(all_of(
            the_answer_was([]),
            _the_platform_was_asked_for(pages_under, [])
        ))


@pytest.mark.unit
def test_an_incident_that_is_not_there_is_behind_no_page() -> None:
    # Nothing says when it was going on, so no page can be said to have been open
    # while it was - and a key alone names no incident.
    pages_under = _a_platform_holding({SOME_PAGE: THE_PAGES_LIFE})

    Scenario() \
        .given(names := _names_of_the_incident(pages=[], keys=[SOME_KEY])) \
        .when(lambda: pages_about_an_incident(names, _reads_of_no_incident(),
                                              SOME_ARGUS_INCIDENT,
                                              platform=SOME_PLATFORM,
                                              pages_under=pages_under)) \
        .then(all_of(
            the_answer_was([]),
            _the_platform_was_asked_for(pages_under, []),
            _the_incident_was_linked_to(names, [])
        ))


@pytest.mark.unit
def test_a_failing_read_of_the_pages_under_a_key_is_raised() -> None:
    # Raised rather than answered with none: no page and nobody able to say are
    # two different things to whoever writes the incident up.
    pages_under = create_autospec(ReadPagesUnder, instance=True,
                                  side_effect=_ThePagesUnreadable("unreachable"))

    Scenario() \
        .given(names := _names_of_the_incident(pages=[], keys=[SOME_KEY])) \
        .when(attempting(
            lambda: pages_about_an_incident(names, _reads_of_an_incident_during_the_page(),
                                            SOME_ARGUS_INCIDENT,
                                            platform=SOME_PLATFORM,
                                            pages_under=pages_under)
        )) \
        .then(an_error_was_raised(_ThePagesUnreadable))


def _names_of_the_incident(*, pages: list[str], keys: list[str]) -> Any:
    """What `SOME_ARGUS_INCIDENT` is known by: the pages linked to it, and the
    keys its monitor paged under."""
    known_by = {ON_CALL_INCIDENT: pages, NOTIFICATION_KEY: keys}
    names = create_autospec(IncidentNames, instance=True)
    names.values_for.side_effect = lambda incident_id, kind: (
        known_by[kind] if incident_id == SOME_ARGUS_INCIDENT else []
    )

    return names


def _reads_of_an_incident_during_the_page() -> Any:
    """The record, holding `SOME_ARGUS_INCIDENT` as it stood while the page was
    open, and no other incident."""
    reads = create_autospec(IncidentReads, instance=True)
    reads.standing.side_effect = lambda incident_id: (
        _an_incident_during_the_page() if incident_id == SOME_ARGUS_INCIDENT else None
    )

    return reads


def _reads_of_no_incident() -> Any:
    """The record, holding no incident at all."""
    reads = create_autospec(IncidentReads, instance=True)
    reads.standing.return_value = None

    return reads


def _a_platform_holding(pages: Mapping[str, Lifespan]) -> Mock:
    """The platform's pages under whichever keys it is asked for, counting each
    time it is asked."""
    pages_under: Mock = create_autospec(ReadPagesUnder, instance=True, return_value=pages)

    return pages_under


def _a_life_last_week() -> Lifespan:
    """When a page an earlier firing opened was open: over long before
    `SOME_ARGUS_INCIDENT` began."""
    return Lifespan(began_at=THE_PAGE_OPENED - 7 * A_DAY,
                    ended_at=THE_PAGE_RESOLVED - 7 * A_DAY)


def _the_platform_was_asked_for(pages_under: Mock, keys: list[list[str]]) -> Assertion[object]:
    """The keys the platform was asked for, one list for each time it was."""
    def assertion(_: object) -> bool:
        if pages_under.call_args_list != [call(asked) for asked in keys]:
            raise AssertionError(
                f"Expected the platform asked for its pages under {keys}, one list a time, "
                f"got {pages_under.call_args_list}"
            )

        return True

    return assertion


def _the_incident_was_linked_to(names: Any, links: list[Reference]) -> Assertion[object]:
    def assertion(_: object) -> bool:
        given = [(asked.args[0], list(asked.args[1])) for asked in names.give.call_args_list]
        expected = [(SOME_ARGUS_INCIDENT, links)] if links else []

        if given != expected:
            raise AssertionError(f"Expected the incident given the names {expected}, got {given}")

        return True

    return assertion


def _the_pages_life() -> Mock:
    """When the page was open, as the platform would say it, counting each
    time it is asked."""
    the_pages_life: Mock = create_autospec(ReadPagesLife, instance=True,
                                           return_value=THE_PAGES_LIFE)

    return the_pages_life


def _an_incident(incident_id: str,
                 status: IncidentStatus,
                 created_at: datetime,
                 ended_at: datetime | None) -> IncidentStanding:
    return IncidentStanding(id=incident_id, status=status,
                            created_at=created_at, ended_at=ended_at)


def _an_incident_during_the_page() -> IncidentStanding:
    """`SOME_ARGUS_INCIDENT`, opened with the page and still being worked."""
    return _an_incident(SOME_ARGUS_INCIDENT, IncidentStatus.INVESTIGATING,
                        created_at=THE_PAGE_OPENED + A_MINUTE, ended_at=None)


def _an_incident_over_before_the_page(incident_id: str) -> IncidentStanding:
    """An incident Argus escalated, which ended an hour before the page opened."""
    return _an_incident(incident_id, IncidentStatus.ESCALATED,
                        created_at=THE_PAGE_OPENED - 120 * A_MINUTE,
                        ended_at=THE_PAGE_OPENED - 60 * A_MINUTE)


def _names_holding(knowing: dict[tuple[str, str], list[IncidentStanding]]) -> Any:
    """The incidents' names, each as (kind, value) -> its holders."""
    names = create_autospec(IncidentNames, instance=True)

    def incidents_known_as(kind: str, values: list[str]) -> list[IncidentStanding]:
        found = {incident.id: incident
                 for value in values
                 for incident in knowing.get((kind, value), [])}

        return list(found.values())

    names.incidents_known_as.side_effect = incidents_known_as

    return names


def _it_is_about(incident_ids: list[str]) -> Assertion[list[str]]:
    """These, each once, and nothing else - in no order, since nothing about
    ending several depends on which ends first."""
    def assertion(about: list[str]) -> bool:
        if sorted(about) != sorted(incident_ids):
            raise AssertionError(
                f"Expected the page to be about {sorted(incident_ids)}, each once, got {about}"
            )

        return True

    return assertion


def _the_pages_life_was_read(the_pages_life: Mock, times: int) -> Assertion[object]:
    def assertion(_: object) -> bool:
        if the_pages_life.call_count != times:
            raise AssertionError(
                f"Expected when the page was open to be read [{times}] times, it was read "
                f"[{the_pages_life.call_count}]."
            )

        return True

    return assertion
