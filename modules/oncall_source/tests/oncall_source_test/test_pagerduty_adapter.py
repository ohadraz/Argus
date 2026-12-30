"""Reading the on-call provider - one incident, three resources, one object.

PagerDuty dates the incident on the incident, records each acknowledgement in
the incident's log and holds the job title on the user, so an incident in
Argus's terms is composed from all three. That
composition is this module's whole job, and it is what this suite is about;
the arithmetic on top of it belongs to `test_engagement`.

It also answers what a person's resolution needs: which keys the incident
carries, which incident carries a key, and what the person wrote when they
resolved it - the last of which PagerDuty keeps only as a note among notes.

What is injected is the client factory, so the SDK's request path stays real
and only its answers are written. Whether that path reaches PagerDuty correctly
is proven in the e2e stack.
"""

from __future__ import annotations

import json
import logging
import traceback
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import Any
from unittest.mock import Mock

import httpx2
import pytest
from argus_testkit import (
    Assertion,
    Kept,
    Scenario,
    a_factory_that_must_not_be_called,
    all_of,
    as_handed,
    attempting,
    nothing_was_collected,
    one_record_was_logged,
    the_error_mentioned,
    the_same_error_reached_the_caller,
)
from core.models import Lifespan
from oncall_source import OnCallPlatformUnavailable
from oncall_source.pagerduty_adapter import (
    A_USER,
    ACKNOWLEDGE_LOG_ENTRY,
    AGENT,
    AGENT_TYPE,
    ALERT_KEY,
    ALERTS_OF_AN_INCIDENT,
    CONTENT,
    CREATED_AT,
    DATE_RANGE,
    EVERY_DATE,
    ID,
    INCIDENT_KEY,
    INCIDENT_LIST,
    JOB_TITLE,
    LAST_STATUS_CHANGE_AT,
    LOG_ENTRIES_OF_AN_INCIDENT,
    LOG_ENTRY_TYPE,
    LOGGED_AT,
    NOTES_ON_AN_INCIDENT,
    RESOLUTION_NOTE_PREFIX,
    RESOLVED,
    RESOLVED_AT,
    STATUS,
    USER_REFERENCE,
    PagerDuty,
    incidents_for,
    keys_of,
    pagerduty_from,
    reported_incident,
    resolution_note,
)
from oncall_source.pagerduty_settings import PagerDutySettings
from oncall_source.port import PagedIncident, ResolvedWithoutAPerson
from pagerduty import Error as PagerDutyError
from pagerduty import RestApiV2Client

from oncall_source_test.framework.pagerduty_deliveries import as_pagerduty_sends

SOME_INCIDENT = "incident-1"
SOME_RESPONDER = "responder-1"
SOME_OTHER_PERSON = "responder-2"

# Where every user's path begins, so a request can be told apart by it.
USERS = A_USER.format(responder_id="")
# A status the adapter never reads: an incident acknowledged and still open.
ACKNOWLEDGED = "acknowledged"
# Where a page of a PagerDuty listing says whether another follows it.
MORE = "more"
# Kinds of log entry that are not acknowledgements, though a person may be named
# on them: the incident opening, and a person being told of it.
TRIGGER_LOG_ENTRY = "trigger_log_entry"
NOTIFY_LOG_ENTRY = "notify_log_entry"
# An agent that is no person: a service, acknowledging on its own.
SERVICE_REFERENCE = "service_reference"
SOME_SERVICE = "service-1"

# A password a base URL carries.
SOME_PASSWORD = "shuki-password"
# One letter longer than a label of a host's name may be.
A_LABEL_TOO_LONG = "a" * 64
# A key with a letter that is not ASCII, which no header can carry.
A_KEY_NO_HEADER_CARRIES = "shuki-k\N{LATIN SMALL LETTER E WITH ACUTE}y"

# Everything the platform is asked, each through a client of its own.
EVERY_QUESTION = [
    pytest.param(lambda settings: incidents_for([SOME_INCIDENT], settings), id="incidents-for"),
    pytest.param(lambda settings: reported_incident(SOME_INCIDENT, settings),
                 id="reported-incident"),
    pytest.param(lambda settings: keys_of(SOME_INCIDENT, settings), id="keys-of"),
    pytest.param(lambda settings: resolution_note(SOME_INCIDENT, settings), id="resolution-note")
]


@pytest.mark.unit
def test_without_a_credential_the_provider_is_never_asked() -> None:
    # Two things, and the second is the one that matters. Reporting "could not
    # be read" keeps the minutes absent rather than zero, which is the
    # difference between a response nobody recorded and a response nobody made;
    # not building a client at all is what stops an unconfigured deployment
    # authenticating as nobody against whatever address it happens to hold.
    settings_without_a_key = _settings_with(api_key="")
    a_client_was_asked_for: Kept[bool] = Kept()

    Scenario() \
        .when(
            attempting(
                lambda: reported_incident(
                    SOME_INCIDENT,
                    settings=settings_without_a_key,
                    client_of=a_factory_that_must_not_be_called(a_client_was_asked_for))
            )
        ) \
        .then(
            all_of(
                _the_source_said_it_could_not_be_read(),
                nothing_was_collected(a_client_was_asked_for)
            )
        )


@pytest.mark.unit
def test_an_acknowledgement_is_composed_with_the_title_the_user_resource_holds() -> None:
    # The provider answers who acknowledged and when in one place, and what
    # that person is called in another. Above this module there is one object
    # carrying all three - which is the point of an adapter, and the reason
    # nothing upstream has to know that a title costs a second request.
    some_incident_began_at = datetime(2026, 9, 4, 2, 0, tzinfo=UTC)
    some_incident_lasted = timedelta(hours=1)
    some_responder_took_it_after = timedelta(minutes=12)
    some_incident_ended_at = some_incident_began_at + some_incident_lasted
    some_acknowledged_at = some_incident_began_at + some_responder_took_it_after
    some_title = "Senior Software Engineer"

    Scenario() \
        .given(
            a_provider := _a_provider_holding(
                incident=_a_reported_incident(began_at=some_incident_began_at,
                                              ended_at=some_incident_ended_at),
                log=_a_log_acknowledged(at={SOME_RESPONDER: some_acknowledged_at}),
                users={SOME_RESPONDER: {JOB_TITLE: some_title}})
        ) \
        .when(
            lambda: reported_incident(SOME_INCIDENT,
                                      settings=_settings_with(api_key="dont care"),
                                      client_of=a_provider)
        ) \
        .then(
            all_of(
                _the_incident_ended_at(some_incident_ended_at),
                _the_responder_acknowledged_at(SOME_RESPONDER, some_acknowledged_at),
                _the_responder_held(SOME_RESPONDER, some_title)
            )
        )


@pytest.mark.unit
def test_an_incident_not_yet_resolved_is_reported_unreadable() -> None:
    # PagerDuty dates an open incident's last move, not its end - its last
    # acknowledgement, say - and the minutes a responder spent are counted to
    # the end. Taken as one, the last to acknowledge would have spent none.
    some_began_at = datetime(2026, 9, 4, 2, 0, tzinfo=UTC)
    some_acknowledged_at = some_began_at + timedelta(minutes=12)

    Scenario() \
        .given(
            a_provider := _a_provider_holding(
                incident={STATUS: ACKNOWLEDGED,
                          CREATED_AT: some_began_at.isoformat(),
                          RESOLVED_AT: None,
                          LAST_STATUS_CHANGE_AT: some_acknowledged_at.isoformat()},
                log=_a_log_acknowledged(at={SOME_RESPONDER: some_acknowledged_at}),
                users={})
        ) \
        .when(
            attempting(lambda: reported_incident(SOME_INCIDENT,
                                                 settings=_settings_with(api_key="dont care"),
                                                 client_of=a_provider))
        ) \
        .then(
            _the_source_said_it_could_not_be_read()
        )


@pytest.mark.unit
def test_a_resolved_incident_with_no_resolution_time_ends_at_its_last_move() -> None:
    # Resolving is its last move, so the moment PagerDuty dates that is when
    # it ended.
    some_began_at = datetime(2026, 9, 4, 2, 0, tzinfo=UTC)
    some_last_move = some_began_at + timedelta(hours=1)

    Scenario() \
        .given(
            a_provider := _a_provider_holding(
                incident={STATUS: RESOLVED,
                          CREATED_AT: some_began_at.isoformat(),
                          RESOLVED_AT: None,
                          LAST_STATUS_CHANGE_AT: some_last_move.isoformat()},
                log=[],
                users={})
        ) \
        .when(
            lambda: reported_incident(SOME_INCIDENT,
                                      settings=_settings_with(api_key="dont care"),
                                      client_of=a_provider)
        ) \
        .then(
            _the_incident_ended_at(some_last_move)
        )


@pytest.mark.unit
def test_a_user_the_provider_will_not_answer_for_leaves_the_title_unknown() -> None:
    # The acknowledgement is already read: someone took the incident at a known
    # moment, and that is what the minutes are made of. Failing the whole
    # reading because the second request failed would throw away a measurement
    # over a description - and would report "nobody could say" about an
    # incident somebody demonstrably responded to.
    dont_care_began_at = datetime(2026, 9, 4, 2, 0, tzinfo=UTC)
    dont_care_length = timedelta(hours=1)
    some_responder_took_it_after = timedelta(minutes=12)
    dont_care_ended_at = dont_care_began_at + dont_care_length
    some_acknowledged_at = dont_care_began_at + some_responder_took_it_after

    Scenario() \
        .given(
            a_provider := _a_provider_holding(
                incident=_a_reported_incident(began_at=dont_care_began_at,
                                              ended_at=dont_care_ended_at),
                log=_a_log_acknowledged(at={SOME_RESPONDER: some_acknowledged_at}),
                users={})
        ) \
        .when(
            lambda: reported_incident(SOME_INCIDENT,
                                      settings=_settings_with(api_key="dont care"),
                                      client_of=a_provider)
        ) \
        .then(
            all_of(
                _the_responder_acknowledged_at(SOME_RESPONDER, some_acknowledged_at),
                _the_responder_held(SOME_RESPONDER, None)
            )
        )


@pytest.mark.unit
def test_a_user_the_provider_will_not_answer_for_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # The reading goes on without the title, and the postmortem prices what it
    # can - so the one place the gap is said is here, with who it was about.
    dont_care_began_at = datetime(2026, 9, 4, 2, 0, tzinfo=UTC)
    dont_care_ended_at = dont_care_began_at + timedelta(hours=1)
    dont_care_acknowledged_at = dont_care_began_at + timedelta(minutes=12)

    Scenario() \
        .given(
            a_provider := _a_provider_holding(
                incident=_a_reported_incident(began_at=dont_care_began_at,
                                              ended_at=dont_care_ended_at),
                log=_a_log_acknowledged(at={SOME_RESPONDER: dont_care_acknowledged_at}),
                users={})
        ) \
        .when(
            lambda: reported_incident(SOME_INCIDENT,
                                      settings=_settings_with(api_key="dont care"),
                                      client_of=a_provider)
        ) \
        .then(
            one_record_was_logged(caplog, "oncall_source.pagerduty_adapter", logging.WARNING,
                                  "job title unreadable",
                                  values={"responder_id": SOME_RESPONDER},
                                  failure=PagerDutyError)
        )


@pytest.mark.unit
def test_an_acknowledgement_with_no_moment_is_reported_unreadable() -> None:
    # An acknowledgement with no moment is "nobody could say", as a provider
    # that would not answer is - never a raw `KeyError`, which nothing above
    # here catches and which ended the postmortem's step with no write-up at
    # all. Said as what the provider left out, since a missing key alone says
    # nothing of what went wrong.
    dont_care_began_at = datetime(2026, 9, 4, 2, 0, tzinfo=UTC)
    dont_care_ended_at = dont_care_began_at + timedelta(hours=1)

    Scenario() \
        .given(
            a_provider := _a_provider_holding(
                incident=_a_reported_incident(began_at=dont_care_began_at,
                                              ended_at=dont_care_ended_at),
                log=[{LOG_ENTRY_TYPE: ACKNOWLEDGE_LOG_ENTRY,
                      AGENT: {AGENT_TYPE: USER_REFERENCE, ID: SOME_RESPONDER}}],
                users={SOME_RESPONDER: {JOB_TITLE: "dont care"}})
        ) \
        .when(
            attempting(lambda: reported_incident(SOME_INCIDENT,
                                                 settings=_settings_with(api_key="dont care"),
                                                 client_of=a_provider))
        ) \
        .then(
            all_of(
                _the_source_said_it_could_not_be_read(),
                _the_source_said(
                    "the on-call provider reported an acknowledgement with no moment, so "
                    "when its responder took the incident cannot be read"
                )
            )
        )


@pytest.mark.unit
def test_a_user_answered_in_a_shape_this_cannot_read_leaves_the_title_unknown() -> None:
    # The same measurement is kept as for a user the provider will not answer
    # for: somebody acknowledged at a known moment, and only the description of
    # them is lost.
    dont_care_began_at = datetime(2026, 9, 4, 2, 0, tzinfo=UTC)
    dont_care_ended_at = dont_care_began_at + timedelta(hours=1)
    some_acknowledged_at = dont_care_began_at + timedelta(minutes=12)
    some_user_that_is_no_object = [JOB_TITLE]

    Scenario() \
        .given(
            a_provider := _a_provider_holding(
                incident=_a_reported_incident(began_at=dont_care_began_at,
                                              ended_at=dont_care_ended_at),
                log=_a_log_acknowledged(at={SOME_RESPONDER: some_acknowledged_at}),
                users={SOME_RESPONDER: some_user_that_is_no_object})
        ) \
        .when(
            lambda: reported_incident(SOME_INCIDENT,
                                      settings=_settings_with(api_key="dont care"),
                                      client_of=a_provider)
        ) \
        .then(
            all_of(
                _the_responder_acknowledged_at(SOME_RESPONDER, some_acknowledged_at),
                _the_responder_held(SOME_RESPONDER, None)
            )
        )


@pytest.mark.unit
def test_only_what_the_log_records_as_an_acknowledgement_is_one() -> None:
    # A log records every move made on the incident, and a person is named on
    # more of them than their acknowledgements: told of it, say. Only a person's
    # acknowledgements are responses - a service acknowledging on its own is
    # nobody responding.
    dont_care_began_at = datetime(2026, 9, 4, 2, 0, tzinfo=UTC)
    dont_care_ended_at = dont_care_began_at + timedelta(hours=1)
    some_acknowledged_at = dont_care_began_at + timedelta(minutes=12)

    Scenario() \
        .given(
            a_provider := _a_provider_holding(
                incident=_a_reported_incident(began_at=dont_care_began_at,
                                              ended_at=dont_care_ended_at),
                log=[
                    {LOG_ENTRY_TYPE: TRIGGER_LOG_ENTRY, LOGGED_AT: dont_care_began_at.isoformat()},
                    {LOG_ENTRY_TYPE: NOTIFY_LOG_ENTRY, LOGGED_AT: dont_care_began_at.isoformat(),
                     AGENT: {AGENT_TYPE: USER_REFERENCE, ID: SOME_OTHER_PERSON}},
                    {LOG_ENTRY_TYPE: ACKNOWLEDGE_LOG_ENTRY,
                     LOGGED_AT: dont_care_began_at.isoformat(),
                     AGENT: {AGENT_TYPE: SERVICE_REFERENCE, ID: SOME_SERVICE}},
                    *_a_log_acknowledged(at={SOME_RESPONDER: some_acknowledged_at})
                ],
                users={})
        ) \
        .when(
            lambda: reported_incident(SOME_INCIDENT,
                                      settings=_settings_with(api_key="dont care"),
                                      client_of=a_provider)
        ) \
        .then(
            _only_they_acknowledged(SOME_RESPONDER)
        )


@pytest.mark.unit
def test_an_incident_whose_log_the_provider_will_not_give_is_reported_unreadable() -> None:
    # Who responded is the log's to say, so a log nobody could read is "nobody
    # could say" - never an incident nobody responded to.
    dont_care_began_at = datetime(2026, 9, 4, 2, 0, tzinfo=UTC)
    dont_care_ended_at = dont_care_began_at + timedelta(hours=1)

    Scenario() \
        .given(
            a_provider := _a_provider_holding(
                incident=_a_reported_incident(began_at=dont_care_began_at,
                                              ended_at=dont_care_ended_at),
                log=None,
                users={})
        ) \
        .when(
            attempting(lambda: reported_incident(SOME_INCIDENT,
                                                 settings=_settings_with(api_key="dont care"),
                                                 client_of=a_provider))
        ) \
        .then(
            _the_source_said_it_could_not_be_read()
        )


@pytest.mark.unit
def test_a_log_in_a_shape_this_cannot_read_is_reported_unreadable() -> None:
    dont_care_began_at = datetime(2026, 9, 4, 2, 0, tzinfo=UTC)
    dont_care_ended_at = dont_care_began_at + timedelta(hours=1)
    some_agent_that_is_no_object = SOME_RESPONDER

    Scenario() \
        .given(
            a_provider := _a_provider_holding(
                incident=_a_reported_incident(began_at=dont_care_began_at,
                                              ended_at=dont_care_ended_at),
                log=[{LOG_ENTRY_TYPE: ACKNOWLEDGE_LOG_ENTRY,
                      LOGGED_AT: dont_care_began_at.isoformat(),
                      AGENT: some_agent_that_is_no_object}],
                users={})
        ) \
        .when(
            attempting(lambda: reported_incident(SOME_INCIDENT,
                                                 settings=_settings_with(api_key="dont care"),
                                                 client_of=a_provider))
        ) \
        .then(
            _the_source_said_it_could_not_be_read()
        )


@pytest.mark.unit
def test_an_acknowledgement_by_nobody_the_provider_named_is_dropped_and_the_rest_kept() -> None:
    # A responder nobody can tell apart from another cannot be counted, which is
    # the one thing the count depends on - and the acknowledgements beside it
    # are still a measurement, so the reading goes on without it.
    dont_care_began_at = datetime(2026, 9, 4, 2, 0, tzinfo=UTC)
    dont_care_ended_at = dont_care_began_at + timedelta(hours=1)
    some_acknowledged_at = dont_care_began_at + timedelta(minutes=12)

    Scenario() \
        .given(
            a_provider := _a_provider_holding(
                incident=_a_reported_incident(began_at=dont_care_began_at,
                                              ended_at=dont_care_ended_at),
                log=[
                    {LOG_ENTRY_TYPE: ACKNOWLEDGE_LOG_ENTRY,
                     LOGGED_AT: some_acknowledged_at.isoformat(),
                     AGENT: {AGENT_TYPE: USER_REFERENCE}},
                    *_a_log_acknowledged(at={SOME_RESPONDER: some_acknowledged_at})
                ],
                users={})
        ) \
        .when(
            lambda: reported_incident(SOME_INCIDENT,
                                      settings=_settings_with(api_key="dont care"),
                                      client_of=a_provider)
        ) \
        .then(
            _only_they_acknowledged(SOME_RESPONDER)
        )


@pytest.mark.unit
def test_the_keys_an_incident_carries_are_its_alerts_keys() -> None:
    # Every alert on a PagerDuty incident carries the key its sender stamped
    # on it - several, once incidents were merged into it, because their alerts
    # moved with them. Any one of them may be Argus's.
    Scenario() \
        .given(
            a_provider := _a_provider_answering({
                _the_alerts_of(SOME_INCIDENT): [{ALERT_KEY: "k-1"}, {ALERT_KEY: "k-2"}]
            })
        ) \
        .when(
            lambda: keys_of(SOME_INCIDENT, settings=_settings_with(api_key="dont care"),
                            client_of=a_provider)
        ) \
        .then(
            _it_answers(["k-1", "k-2"])
        )


@pytest.mark.unit
def test_keys_the_provider_will_not_give_are_reported_unreadable() -> None:
    # "Unreadable" and "no keys" are different answers: the first is retried,
    # the second is a platform incident Argus never had.
    Scenario() \
        .given(
            a_provider := _a_provider_answering({})
        ) \
        .when(
            attempting(lambda: keys_of(SOME_INCIDENT,
                                       settings=_settings_with(api_key="dont care"),
                                       client_of=a_provider))
        ) \
        .then(
            _the_source_said_it_could_not_be_read()
        )


@pytest.mark.unit
def test_alerts_in_a_shape_this_cannot_read_are_reported_unreadable() -> None:
    some_alert_that_is_no_object = "k-1"

    Scenario() \
        .given(
            a_provider := _a_provider_answering({
                _the_alerts_of(SOME_INCIDENT): [some_alert_that_is_no_object]
            })
        ) \
        .when(
            attempting(lambda: keys_of(SOME_INCIDENT,
                                       settings=_settings_with(api_key="dont care"),
                                       client_of=a_provider))
        ) \
        .then(
            _the_source_said_it_could_not_be_read()
        )


@pytest.mark.integration
def test_a_page_of_alerts_the_sdk_cannot_read_is_reported_unreadable() -> None:
    # The SDK reads each page as it asks for the next, so a page in a shape it
    # cannot read fails inside the asking - raw, and outside the provider's own
    # error. Read by the SDK itself, over a transport answering that page.
    Scenario() \
        .given(
            a_provider := _the_sdk_answering_every_page_with(
                {_the_wrapper_of(ALERTS_OF_AN_INCIDENT): None, MORE: False}
            )
        ) \
        .when(
            attempting(lambda: keys_of(SOME_INCIDENT,
                                       settings=_settings_with(api_key="dont care"),
                                       client_of=a_provider))
        ) \
        .then(
            _the_source_said_it_could_not_be_read()
        )


@pytest.mark.unit
def test_every_incident_carrying_any_one_of_the_keys_is_found_with_when_it_was_open() -> None:
    # PagerDuty finds an incident by any of its alerts' keys, resolved or not
    # (checked against a real account). A key is the alert group's, so every
    # firing of the group opened an incident under it - the last one resolved
    # when its alert stopped, today's still open. Which one an Argus incident
    # is, is told by when each was open, so that comes back with each.
    some_key = "k-1"
    an_earlier_one_opened = datetime(2026, 10, 7, 9, 0, tzinfo=UTC)
    an_earlier_one_resolved = an_earlier_one_opened + timedelta(hours=2)
    todays_opened = datetime(2026, 10, 14, 16, 0, tzinfo=UTC)

    Scenario() \
        .given(
            a_provider := _a_provider_answering({}, by_incident_key={
                some_key: [
                    {ID: "incident-earlier", CREATED_AT: an_earlier_one_opened.isoformat(),
                     RESOLVED_AT: an_earlier_one_resolved.isoformat()},
                    {ID: "incident-today", CREATED_AT: todays_opened.isoformat(),
                     RESOLVED_AT: None}
                ]
            })
        ) \
        .when(
            lambda: incidents_for(["some-unknown-key", some_key],
                                  settings=_settings_with(api_key="dont care"),
                                  client_of=a_provider)
        ) \
        .then(
            _it_answers([
                PagedIncident(id="incident-earlier",
                              lifespan=Lifespan(began_at=an_earlier_one_opened,
                                                ended_at=an_earlier_one_resolved)),
                PagedIncident(id="incident-today",
                              lifespan=Lifespan(began_at=todays_opened, ended_at=None))
            ])
        )


@pytest.mark.unit
def test_an_incident_carrying_several_of_the_keys_is_found_once() -> None:
    # Incidents merged into it brought their alerts' keys with them.
    some_opened = datetime(2026, 10, 14, 16, 0, tzinfo=UTC)
    the_incident = {ID: SOME_INCIDENT, CREATED_AT: some_opened.isoformat()}

    Scenario() \
        .given(
            a_provider := _a_provider_answering({}, by_incident_key={
                "k-1": [the_incident], "k-2": [the_incident]
            })
        ) \
        .when(
            lambda: incidents_for(["k-1", "k-2"],
                                  settings=_settings_with(api_key="dont care"),
                                  client_of=a_provider)
        ) \
        .then(
            _it_answers([PagedIncident(id=SOME_INCIDENT,
                                       lifespan=Lifespan(began_at=some_opened, ended_at=None))])
        )


@pytest.mark.unit
def test_keys_no_incident_carries_find_none() -> None:
    Scenario() \
        .given(
            a_provider := _a_provider_answering({})
        ) \
        .when(
            lambda: incidents_for(["some-unknown-key"],
                                  settings=_settings_with(api_key="dont care"),
                                  client_of=a_provider)
        ) \
        .then(
            _it_answers([])
        )


@pytest.mark.unit
def test_incidents_under_a_key_are_looked_for_across_every_date() -> None:
    # PagerDuty's list reaches back a month unless told otherwise, and an
    # incident is written up whenever it ends - so one escalated six weeks ago
    # and resolved today would be looked for where it is not.
    Scenario() \
        .given(
            a_provider := _a_provider_answering({})
        ) \
        .when(
            lambda: incidents_for(["some-key"],
                                  settings=_settings_with(api_key="dont care"),
                                  client_of=a_provider)
        ) \
        .then(
            _every_list_asked_across(a_provider, EVERY_DATE)
        )


@pytest.mark.unit
def test_incidents_the_provider_will_not_list_are_reported_unreadable() -> None:
    # "Unreadable" and "none carry the key" are different answers: the first
    # is "could not say", the second is an incident nobody was paged for.
    Scenario() \
        .given(
            a_provider := _a_provider_failing_to_list()
        ) \
        .when(
            attempting(lambda: incidents_for(["some-key"],
                                             settings=_settings_with(api_key="dont care"),
                                             client_of=a_provider))
        ) \
        .then(
            _the_source_said_it_could_not_be_read()
        )


@pytest.mark.unit
def test_a_listed_incident_with_no_id_is_reported_unreadable() -> None:
    some_key = "k-1"
    dont_care_opened = datetime(2026, 10, 14, 16, 0, tzinfo=UTC)

    Scenario() \
        .given(
            a_provider := _a_provider_answering({}, by_incident_key={
                some_key: [{CREATED_AT: dont_care_opened.isoformat()}]
            })
        ) \
        .when(
            attempting(lambda: incidents_for([some_key],
                                             settings=_settings_with(api_key="dont care"),
                                             client_of=a_provider))
        ) \
        .then(
            _the_source_said_it_could_not_be_read()
        )


@pytest.mark.integration
def test_a_page_of_incidents_the_sdk_cannot_read_is_reported_unreadable() -> None:
    # As a page of alerts: failing inside the SDK's own read, where nothing
    # above here would catch it, and the postmortem's step would end with no
    # write-up at all.
    some_key = "k-1"

    Scenario() \
        .given(
            a_provider := _the_sdk_answering_every_page_with(
                {_the_wrapper_of(INCIDENT_LIST): None, MORE: False}
            )
        ) \
        .when(
            attempting(lambda: incidents_for([some_key],
                                             settings=_settings_with(api_key="dont care"),
                                             client_of=a_provider))
        ) \
        .then(
            _the_source_said_it_could_not_be_read()
        )


@pytest.mark.unit
def test_the_resolution_note_is_the_note_pagerduty_marked_as_one() -> None:
    # PagerDuty keeps no field linking a resolution to what the person wrote:
    # the note is a note among the incident's notes, marked only by the prefix
    # PagerDuty writes into it. The prefix is PagerDuty's, not the person's, so
    # it is not part of what they said.
    some_note = "rolled the flag back by hand"

    Scenario() \
        .given(
            a_provider := _a_provider_answering({
                _the_notes_on(SOME_INCIDENT): [
                    {CONTENT: "some note added while it was going on"},
                    {CONTENT: f"{RESOLUTION_NOTE_PREFIX}{some_note}"}
                ]
            })
        ) \
        .when(
            lambda: resolution_note(SOME_INCIDENT,
                                    settings=_settings_with(api_key="dont care"),
                                    client_of=a_provider)
        ) \
        .then(
            _it_answers(some_note)
        )


@pytest.mark.unit
def test_a_resolution_without_a_note_has_none_though_other_notes_exist() -> None:
    # Why "the latest note" - the workaround PagerDuty's own forum accepted -
    # is not used: resolved without a note, it would present something written
    # mid-incident as what the person said when they ended it.
    Scenario() \
        .given(
            a_provider := _a_provider_answering({
                _the_notes_on(SOME_INCIDENT): [
                    {CONTENT: "some note added while it was going on"}
                ]
            })
        ) \
        .when(
            lambda: resolution_note(SOME_INCIDENT,
                                    settings=_settings_with(api_key="dont care"),
                                    client_of=a_provider)
        ) \
        .then(
            _it_answers(None)
        )


@pytest.mark.unit
def test_notes_in_a_shape_this_cannot_read_are_reported_unreadable() -> None:
    # Unreadable, not "no note": a note this cannot read may be the one the
    # person wrote.
    some_note_that_is_no_object = f"{RESOLUTION_NOTE_PREFIX}rolled the flag back by hand"

    Scenario() \
        .given(
            a_provider := _a_provider_answering({
                _the_notes_on(SOME_INCIDENT): [some_note_that_is_no_object]
            })
        ) \
        .when(
            attempting(lambda: resolution_note(SOME_INCIDENT,
                                               settings=_settings_with(api_key="dont care"),
                                               client_of=a_provider))
        ) \
        .then(
            _the_source_said_it_could_not_be_read()
        )


@pytest.mark.unit
def test_an_answer_out_of_shape_is_logged_without_what_it_held() -> None:
    # A failure is logged with everything that caused it, the model's refusal
    # among it - and a note is what a person wrote.
    what_a_person_wrote = "rolled the flag back by hand"

    Scenario() \
        .given(
            a_provider := _a_provider_answering({
                _the_notes_on(SOME_INCIDENT): [{CONTENT: [what_a_person_wrote]}]
            })
        ) \
        .when(
            attempting(lambda: resolution_note(SOME_INCIDENT,
                                               settings=_settings_with(api_key="dont care"),
                                               client_of=a_provider))
        ) \
        .then(all_of(
            _the_source_said_it_could_not_be_read(),
            _its_logged_chain_left_out(what_a_person_wrote)
        ))


def _its_logged_chain_left_out(held: str) -> Assertion[Any]:
    def assertion(error: Any) -> bool:
        logged = "".join(traceback.format_exception(error)) if error is not None else ""

        if held in logged:
            raise AssertionError(f"Expected the logged failure to leave out [{held}], got {logged}")

        return True

    return assertion


@pytest.mark.unit
@pytest.mark.parametrize("asking", EVERY_QUESTION)
@pytest.mark.parametrize("some_base_url", [
    pytest.param("http://pagerduty.invalid", id="not-https"),
    pytest.param(f"https://{A_LABEL_TOO_LONG}.invalid", id="a-host-that-cannot-be-spelled")
])
def test_a_base_url_nothing_can_be_asked_at_is_reported_unreadable_and_not_repeated(
    some_base_url: str, asking: Callable[[PagerDutySettings], object]
) -> None:
    # A deployment's typo, which the SDK refuses as it is built or as it asks. Whoever
    # reads this has to correct the setting, so it is named.
    Scenario() \
        .given(
            settings := as_handed(PagerDutySettings)(pagerduty_api_key="dont care",
                                                     pagerduty_base_url=some_base_url)
        ) \
        .when(attempting(lambda: asking(settings))) \
        .then(all_of(
            _the_source_said_it_could_not_be_read(),
            the_error_mentioned("PAGERDUTY_BASE_URL"),
            _its_logged_chain_left_out(some_base_url)
        ))


@pytest.mark.unit
def test_a_password_in_the_base_url_is_refused_without_being_said() -> None:
    # The SDK would send it in the key's place, and say it where nothing answered.
    Scenario() \
        .given(an_address := f"https://bobi:{SOME_PASSWORD}@pagerduty.invalid") \
        .when(attempting(lambda: as_handed(PagerDutySettings)(
            pagerduty_api_key="dont care", pagerduty_base_url=an_address))) \
        .then(all_of(
            the_error_mentioned("pagerduty_base_url"),
            _its_logged_chain_left_out(SOME_PASSWORD)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("asking", EVERY_QUESTION)
def test_a_key_no_header_can_carry_is_reported_unreadable_and_not_repeated(
    asking: Callable[[PagerDutySettings], object]
) -> None:
    # It fails as a host nobody can spell does, before anything is dialled, and nothing
    # tells the two apart: whoever reads this is told of both settings.
    Scenario() \
        .given(
            settings := as_handed(PagerDutySettings)(
                pagerduty_api_key=A_KEY_NO_HEADER_CARRIES,
                pagerduty_base_url="https://pagerduty.invalid"
            )
        ) \
        .when(attempting(lambda: asking(settings))) \
        .then(all_of(
            _the_source_said_it_could_not_be_read(),
            the_error_mentioned("PAGERDUTY_BASE_URL"),
            the_error_mentioned("PAGERDUTY_API_KEY"),
            _its_logged_chain_left_out(A_KEY_NO_HEADER_CARRIES)
        ))


@pytest.mark.unit
def test_a_slip_in_the_reading_of_an_answer_is_not_said_to_be_the_address() -> None:
    # Said as a wrong setting, it would send whoever reads it to a setting that is
    # right, with nothing to say where the slip is.
    the_slip = ValueError("not enough values to unpack")

    Scenario() \
        .given(
            a_provider := _a_provider_whose_answer_raises(the_slip)
        ) \
        .when(
            attempting(lambda: reported_incident(SOME_INCIDENT,
                                                 settings=_settings_with(api_key="dont care"),
                                                 client_of=a_provider))
        ) \
        .then(the_same_error_reached_the_caller(the_slip))


@pytest.mark.unit
def test_an_answer_that_cannot_be_decoded_is_reported_unreadable() -> None:
    # A proxy's doing, and the SDK hands on the HTTP library's own error for it: neither
    # the SDK's, which everything else that fails here is, nor the port's.
    Scenario() \
        .given(
            a_provider := _a_provider_whose_answer_raises(
                httpx2.DecodingError("incorrect header check")
            )
        ) \
        .when(
            attempting(lambda: reported_incident(SOME_INCIDENT,
                                                 settings=_settings_with(api_key="dont care"),
                                                 client_of=a_provider))
        ) \
        .then(all_of(
            _the_source_said_it_could_not_be_read(),
            the_error_mentioned("incorrect header check")
        ))


@pytest.mark.unit
def test_a_provider_that_does_not_answer_is_given_up_on_soon() -> None:
    # A document being written and a webhook's thread both wait on it. Left to the
    # SDK's own patience, a silent provider holds either for minutes, and one that
    # limits the rate holds it for as long as it goes on limiting.
    Scenario() \
        .given(
            built := Kept[RestApiV2Client](),
            a_provider := _the_sdk_answering_every_page_with(
                {_the_wrapper_of(ALERTS_OF_AN_INCIDENT): [], MORE: False}
            )
        ) \
        .when(
            lambda: keys_of(SOME_INCIDENT,
                            settings=_settings_with(api_key="dont care"),
                            client_of=_keeping_what_it_builds(a_provider, built))
        ) \
        .then(
            _its_patience_is(built,
                             seconds_a_request=10.0,
                             tries_again_unanswered=1,
                             tries_again_by_status={HTTPStatus.TOO_MANY_REQUESTS: 1})
        )


@pytest.mark.unit
def test_without_a_credential_there_is_no_platform() -> None:
    # PagerDuty is optional. A deployment that holds no key has no on-call
    # platform at all - which is how "no platform" reaches every caller - and
    # builds no client on the way to saying so.
    a_client_was_asked_for: Kept[bool] = Kept()

    Scenario() \
        .when(
            lambda: pagerduty_from(_settings_with(api_key=""),
                                   webhook_secret="dont care",
                                   client_of=a_factory_that_must_not_be_called(
                                       a_client_was_asked_for))
        ) \
        .then(
            all_of(
                _it_answers(None),
                nothing_was_collected(a_client_was_asked_for)
            )
        )


@pytest.mark.unit
def test_a_report_through_pagerduty_is_said_to_come_from_pagerduty() -> None:
    # Spelled out rather than imported: the name is what a postmortem's model
    # is told a person's resolution came from, so its bytes are the claim.
    the_name_people_know_it_by = "PagerDuty"

    Scenario() \
        .when(
            lambda: pagerduty_from(_settings_with(api_key="dont care"),
                                   webhook_secret="dont care")
        ) \
        .then(
            _its_name_is(the_name_people_know_it_by)
        )


@pytest.mark.unit
def test_the_platform_reads_a_delivery_under_the_secret_it_was_given() -> None:
    some_secret = "some-signing-secret"
    some_resolution = ResolvedWithoutAPerson(platform_incident=SOME_INCIDENT, resolved_by=None)

    Scenario() \
        .given(
            platform := _a_platform(webhook_secret=some_secret),
            delivery := as_pagerduty_sends(some_resolution, signed_with=some_secret)
        ) \
        .when(
            lambda: platform.parse_delivery(*delivery)
        ) \
        .then(
            _it_answers(some_resolution)
        )


def _a_platform(webhook_secret: str) -> PagerDuty:
    platform = pagerduty_from(_settings_with(api_key="dont care"), webhook_secret=webhook_secret)

    if platform is None:
        raise AssertionError("Expected a platform to be built for a deployment holding a key.")

    return platform


def _the_alerts_of(incident_id: str) -> str:
    return ALERTS_OF_AN_INCIDENT.format(incident_id=incident_id)


def _the_notes_on(incident_id: str) -> str:
    return NOTES_ON_AN_INCIDENT.format(incident_id=incident_id)


def _a_provider_answering(by_path: Mapping[str, Any],
                          by_incident_key: Mapping[str, Any] | None = None) -> Any:
    """A client factory answering these paths, and the incident list by key.

    A path it holds no answer for raises the vendor's own error, which is what
    a real 404 does through this SDK; a key no incident carries lists none,
    which is what the real list does.
    """
    incidents_by_key = by_incident_key or {}

    def rget(path: str, *dont_care_args: Any, **dont_care_kwargs: Any) -> Any:
        if path not in by_path:
            raise _NotFound(f"nothing at {path}")

        return by_path[path]

    def list_all(path: str, *dont_care_args: Any,
                 params: Mapping[str, Any] | None = None, **dont_care_kwargs: Any) -> Any:
        """The SDK's own read of an index, every page of it: the incident list
        by key, or any other index this holds."""
        if path == INCIDENT_LIST and params is not None:
            return incidents_by_key.get(params[INCIDENT_KEY], [])

        if path not in by_path:
            raise _NotFound(f"no index at {path}")

        return by_path[path]

    client = Mock(rget=Mock(side_effect=rget), list_all=Mock(side_effect=list_all))

    return lambda *dont_care_args, **dont_care_kwargs: client


def _the_sdk_answering_every_page_with(page: Mapping[str, Any]) -> Any:
    """A client factory building the SDK's own client, every request it sends
    answered with `page` - so a listing is read as the SDK itself reads one,
    page by page, rather than as a stand-in for it would.

    The page is sent as a stream, as a network sends one: the SDK times every
    answer, and a response built holding its body is never streamed, so the
    client never times it."""
    def answer(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, headers={"Content-Type": "application/json"},
                               stream=httpx2.ByteStream(json.dumps(page).encode()))

    def client_of(api_key: str, **settings: Any) -> RestApiV2Client:
        return RestApiV2Client(api_key, transport=httpx2.MockTransport(answer), **settings)

    return client_of


def _keeping_what_it_builds(client_of: Any, built: Kept[RestApiV2Client]) -> Any:
    """`client_of`, with each client it builds kept to be looked at afterwards."""
    def keeping(*args: Any, **settings: Any) -> RestApiV2Client:
        client: RestApiV2Client = client_of(*args, **settings)
        built.take(client)

        return client

    return keeping


def _its_patience_is(built: Kept[RestApiV2Client],
                     *,
                     seconds_a_request: float,
                     tries_again_unanswered: int,
                     tries_again_by_status: Mapping[int, int]) -> Assertion[object]:
    """How long the SDK waits for one answer and how often it asks again, read off
    the client it was told on: waiting any of it out would take the time itself."""
    expected = {"timeout": seconds_a_request,
                "max_network_attempts": tries_again_unanswered,
                "retry": dict(tries_again_by_status)}

    def assertion(_: object) -> bool:
        client = built.only()
        held = {name: getattr(client, name) for name in expected}

        if held != expected:
            raise AssertionError(f"Expected the client to be built with {expected}, got {held}")

        return True

    return assertion


def _the_wrapper_of(listing: str) -> str:
    """The key a page of `listing` carries its items under: the last segment of
    its path, as PagerDuty names it and the SDK expects it."""
    return listing.rsplit("/", 1)[-1]


def _a_provider_whose_answer_raises(slip: Exception) -> Any:
    client = Mock(rget=Mock(side_effect=slip))

    return lambda *dont_care_args, **dont_care_kwargs: client


def _a_provider_failing_to_list() -> Any:
    client = Mock(list_all=Mock(side_effect=_NotFound("the list is unavailable")))

    return lambda *dont_care_args, **dont_care_kwargs: client


def _every_list_asked_across(provider: Any, date_range: str) -> Assertion[object]:
    def assertion(_: object) -> bool:
        asked = [kwargs.get("params", {}).get(DATE_RANGE)
                 for _args, kwargs in provider().list_all.call_args_list]

        if not asked or any(each != date_range for each in asked):
            raise AssertionError(
                f"Expected every list of incidents to be asked across [{date_range}], "
                f"and they were asked across {asked}."
            )

        return True

    return assertion


def _it_answers(expected: object) -> Assertion[object]:
    def assertion(answer: object) -> bool:
        if answer != expected:
            raise AssertionError(f"Expected [{expected!r}], got [{answer!r}].")

        return True

    return assertion


def _its_name_is(expected: str) -> Assertion[PagerDuty | None]:
    def assertion(platform: PagerDuty | None) -> bool:
        if platform is None:
            raise AssertionError(
                "Expected a platform for a deployment holding a key, got none."
            )

        if platform.name != expected:
            raise AssertionError(
                f"Expected reports through it to be said to come from [{expected}], "
                f"got [{platform.name}]."
            )

        return True

    return assertion


def _settings_with(api_key: str) -> PagerDutySettings:
    """The settings this reader runs under.

    Only the credential matters here; the client is injected, so no address is
    ever dialled and no certificate is ever checked.
    """
    dont_care_base_url = ""
    dont_care_verify_tls = True

    return as_handed(PagerDutySettings)(
        pagerduty_api_key=api_key,
        pagerduty_base_url=dont_care_base_url,
        pagerduty_verify_tls=dont_care_verify_tls
    )


def _a_reported_incident(began_at: datetime, ended_at: datetime) -> dict[str, Any]:
    """One resolved incident in the provider's own shape, instants as text."""
    return {
        STATUS: RESOLVED,
        CREATED_AT: began_at.isoformat(),
        RESOLVED_AT: ended_at.isoformat()
    }


def _a_log_acknowledged(at: Mapping[str, datetime]) -> list[dict[str, Any]]:
    """An incident's log entries in the provider's own shape: one acknowledgement
    by each person, at the moment given, naming them rather than carrying them."""
    return [
        {LOG_ENTRY_TYPE: ACKNOWLEDGE_LOG_ENTRY, LOGGED_AT: moment.isoformat(),
         AGENT: {AGENT_TYPE: USER_REFERENCE, ID: responder}}
        for responder, moment in at.items()
    ]


class _NotFound(PagerDutyError):
    """The vendor's own error, raised without its untyped constructor.

    The SDK's `Error.__init__` carries no annotations, so calling it from typed
    code is a mypy error rather than a style question. Subclassing and setting
    what the base sets keeps this a real PagerDuty error - which is what the
    adapter catches - without the untyped call.
    """

    def __init__(self, message: str) -> None:
        self.msg = message
        self.response = None
        Exception.__init__(self, message)


def _a_provider_holding(incident: Mapping[str, Any],
                        log: list[Any] | None,
                        users: Mapping[str, Any]) -> Any:
    """A client factory answering these resources, and failing on any other.

    Stood in by hand rather than by `create_autospec`, because what is stood in
    for is a method whose answer depends on the path it is given - which is a
    behaviour rather than a signature, and a spec would assert nothing about
    it. A user the provider does not hold raises the vendor's own error, which
    is what a real 404 does through this SDK; so does the incident's log, where
    `log` is `None`.
    """
    incident_s_log = LOG_ENTRIES_OF_AN_INCIDENT.format(incident_id=SOME_INCIDENT)

    def list_all(path: str, *dont_care_args: Any, **dont_care_kwargs: Any) -> Any:
        if path != incident_s_log or log is None:
            raise _NotFound(f"no index at {path}")

        return log

    def rget(path: str, *dont_care_args: Any, **dont_care_kwargs: Any) -> Any:
        if not path.startswith(USERS):
            return incident

        responder = path.removeprefix(USERS)

        if responder not in users:
            raise _NotFound(f"no such user: {responder}")

        return users[responder]

    client = Mock(rget=Mock(side_effect=rget), list_all=Mock(side_effect=list_all))

    return lambda *dont_care_args, **dont_care_kwargs: client


def _the_source_said_it_could_not_be_read() -> Assertion[Any]:
    def assertion(error: Any) -> bool:
        if not isinstance(error, OnCallPlatformUnavailable):
            raise AssertionError(
                f"Expected the source to report that it could not be read, but "
                f"what came back was {error!r}."
            )

        return True

    return assertion


def _the_source_said(expected: str) -> Assertion[Any]:
    def assertion(error: Any) -> bool:
        if str(error) != expected:
            raise AssertionError(
                f"Expected the source to say [{expected}], but it said [{error}]."
            )

        return True

    return assertion


def _the_incident_ended_at(ended_at: datetime) -> Assertion[Any]:
    def assertion(incident: Any) -> bool:
        if incident.ended_at != ended_at:
            raise AssertionError(
                f"Expected the incident to have ended at [{ended_at}], but what "
                f"was reported was [{incident.ended_at}]."
            )

        return True

    return assertion


def _the_responder_acknowledged_at(responder_id: str, at: datetime) -> Assertion[Any]:
    def assertion(incident: Any) -> bool:
        acknowledged = _acknowledgements_by(incident, responder_id)

        if not acknowledged:
            raise AssertionError(
                f"Expected an acknowledgement by [{responder_id}], but the "
                f"incident reported none by them."
            )

        if acknowledged[0].at != at:
            raise AssertionError(
                f"Expected [{responder_id}] to have acknowledged at [{at}], but "
                f"what was reported was [{acknowledged[0].at}]."
            )

        return True

    return assertion


def _the_responder_held(responder_id: str, title: str | None) -> Assertion[Any]:
    def assertion(incident: Any) -> bool:
        acknowledged = _acknowledgements_by(incident, responder_id)

        if not acknowledged:
            raise AssertionError(
                f"Expected an acknowledgement by [{responder_id}], but the "
                f"incident reported none by them."
            )

        if acknowledged[0].job_title != title:
            raise AssertionError(
                f"Expected [{responder_id}] to have been reported holding "
                f"[{title}], but what was reported was "
                f"[{acknowledged[0].job_title}]."
            )

        return True

    return assertion


def _only_they_acknowledged(*responder_ids: str) -> Assertion[Any]:
    def assertion(incident: Any) -> bool:
        acknowledged = [acknowledgement.responder_id
                        for acknowledgement in incident.acknowledgements]

        if acknowledged != list(responder_ids):
            raise AssertionError(
                f"Expected acknowledgements by {list(responder_ids)} alone, but the "
                f"incident reported them by {acknowledged}."
            )

        return True

    return assertion


def _acknowledgements_by(incident: Any, responder_id: str) -> list[Any]:
    return [acknowledgement for acknowledgement in incident.acknowledgements
            if acknowledgement.responder_id == responder_id]


