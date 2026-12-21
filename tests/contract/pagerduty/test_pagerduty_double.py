"""Whether the PagerDuty double still answers in the shapes PagerDuty publishes.

Every suite that reads an incident reads it from `pagerduty_double`. There is
no free PagerDuty to ask the same question of, so the other half of this
comparison is the schema PagerDuty publishes for its REST API, read where it
publishes it: each of the six reads the double answers, asked of the double,
and the answer held to that read's schema, closed (`PublishedSchema`). The
schema is loose - an incident requires no field at all - and the double answers
the part of PagerDuty Argus reads.

Where PagerDuty's own words for a field say more than its schema does, the
words win: where they say a field may be null, each place is listed in
`WHERE_THE_WORDS_SAY_MORE`, with them, and where they say a list is empty, a
case of its own holds the double to them. Where the schema says two things of
one field, the one PagerDuty answers with is in `WHERE_THE_SCHEMA_SAYS_TWO`.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from functools import cache
from typing import Any, Final

import httpx2
import pytest
from argus_testkit import Assertion, Scenario, calling
from fastapi.testclient import TestClient
from pagerduty_double.server import app

from tests.framework.published_schema import Field, PublishedSchema

# Where PagerDuty publishes the schema, and the branch it publishes from: a
# change PagerDuty makes is a change this has to see.
THE_SCHEMA: Final = (
    "https://raw.githubusercontent.com/PagerDuty/api-schema/main/reference/REST/openapiv3.json"
)

# The fields whose description says they may be null where their type says
# nothing of it, by schema and field, with PagerDuty's words.
WHERE_THE_WORDS_SAY_MORE: Final = frozenset({
    # "The time the incident became "resolved" or `null` if the incident is not
    # resolved."
    ("Incident", "resolved_at")
})

# The fields the schema declares twice, in two ways no answer could meet at
# once, by schema and field, with the one PagerDuty answers with. An
# acknowledgement's log entry is a `LogEntry`, whose type is one of a list
# naming it `acknowledge_log_entry`, and declares its type again as
# `acknowledgement_log_entry` alone. PagerDuty's own staff give the first, as
# what a real log answers with (May 2023):
# https://community.pagerduty.com/ask-a-product-question-2/preserve-incident-acknowledgements-list-after-it-has-been-resolved-triggered-216
WHERE_THE_SCHEMA_SAYS_TWO: Final[Mapping[Field, Mapping[str, Any]]] = {
    ("AcknowledgeLogEntry", "type"): {"type": "string", "enum": ["acknowledge_log_entry"]}
}

REQUEST_TIMEOUT_SECONDS: Final = 30.0

# The schema's routes, as PagerDuty spells them, and the query its incidents are
# found by key under.
INCIDENT: Final = "/incidents/{id}"
INCIDENTS: Final = "/incidents"
ALERTS_OF_AN_INCIDENT: Final = "/incidents/{id}/alerts"
NOTES_OF_AN_INCIDENT: Final = "/incidents/{id}/notes"
LOG_OF_AN_INCIDENT: Final = "/incidents/{id}/log_entries"
PERSON: Final = "/users/{id}"
INCIDENT_KEY: Final = "incident_key"

# The double's own routes that put it back and stage an incident whole.
RESET: Final = "/double-control/reset"
STAGE_AN_INCIDENT: Final = "/double-control/incident"

# The two people who acknowledged: one holding a title, and one holding none.
A_PERSON_WITH_A_TITLE: Final = "PTITLED"
A_PERSON_WITHOUT_ONE: Final = "PUNTITL"

# Three incidents between them answering every field the double writes: one
# resolved, acknowledged by somebody with a title, with alerts and notes; one
# open, with an alert, acknowledged by somebody without one; and one nobody has
# touched.
A_RESOLVED_INCIDENT: Final = {
    "id": "PRESOLV",
    "created_at": "2026-12-01T10:00:00Z",
    "resolved_at": "2026-12-01T11:00:00Z",
    "alert_keys": ["some-alert-key", "another-alert-key"],
    "acknowledgements": [
        {"at": "2026-12-01T10:05:00Z", "user_id": A_PERSON_WITH_A_TITLE,
         "job_title": "Site Reliability Lead"}
    ],
    "notes": ["Looking at the checkout errors."],
    "resolution_note": "Rolled back."
}
AN_ACKNOWLEDGED_INCIDENT: Final = {
    "id": "PACKED1",
    "created_at": "2026-12-01T12:00:00Z",
    "alert_keys": ["an-open-alert-key"],
    "acknowledgements": [{"at": "2026-12-01T12:03:00Z", "user_id": A_PERSON_WITHOUT_ONE}]
}
A_TRIGGERED_INCIDENT: Final = {"id": "PTRIGGR", "created_at": "2026-12-01T13:00:00Z"}

NO_SUCH_INCIDENT: Final = "PNOSUCH"
NO_SUCH_PERSON: Final = "PNOBODY"


@pytest.fixture
def double() -> Iterator[TestClient]:
    """The double, asked in-process, holding the three incidents - and put back
    after, so the next case finds nothing."""
    with TestClient(app) as client:
        client.post(RESET).raise_for_status()

        for incident in (A_RESOLVED_INCIDENT, AN_ACKNOWLEDGED_INCIDENT, A_TRIGGERED_INCIDENT):
            client.post(STAGE_AN_INCIDENT, json=incident).raise_for_status()

        yield client

        client.post(RESET).raise_for_status()


@pytest.mark.contract
@pytest.mark.parametrize(("route", "asked", "query"), [
    pytest.param(INCIDENT, INCIDENT.format(id=A_RESOLVED_INCIDENT["id"]), {},
                 id="a resolved incident"),
    pytest.param(INCIDENT, INCIDENT.format(id=AN_ACKNOWLEDGED_INCIDENT["id"]), {},
                 id="an acknowledged incident"),
    pytest.param(INCIDENT, INCIDENT.format(id=A_TRIGGERED_INCIDENT["id"]), {},
                 id="a triggered incident"),
    pytest.param(INCIDENTS, INCIDENTS, {INCIDENT_KEY: A_RESOLVED_INCIDENT["alert_keys"][1]},
                 id="the incidents carrying a key"),
    pytest.param(INCIDENTS, INCIDENTS, {}, id="every incident"),
    pytest.param(ALERTS_OF_AN_INCIDENT,
                 ALERTS_OF_AN_INCIDENT.format(id=A_RESOLVED_INCIDENT["id"]), {},
                 id="a resolved incident's alerts"),
    pytest.param(ALERTS_OF_AN_INCIDENT,
                 ALERTS_OF_AN_INCIDENT.format(id=AN_ACKNOWLEDGED_INCIDENT["id"]), {},
                 id="an open incident's alerts"),
    pytest.param(NOTES_OF_AN_INCIDENT, NOTES_OF_AN_INCIDENT.format(id=A_RESOLVED_INCIDENT["id"]),
                 {}, id="an incident's notes"),
    pytest.param(LOG_OF_AN_INCIDENT, LOG_OF_AN_INCIDENT.format(id=A_RESOLVED_INCIDENT["id"]), {},
                 id="a resolved incident's log"),
    pytest.param(LOG_OF_AN_INCIDENT,
                 LOG_OF_AN_INCIDENT.format(id=AN_ACKNOWLEDGED_INCIDENT["id"]), {},
                 id="an open incident's log"),
    pytest.param(PERSON, PERSON.format(id=A_PERSON_WITH_A_TITLE), {},
                 id="a person with a title"),
    pytest.param(PERSON, PERSON.format(id=A_PERSON_WITHOUT_ONE), {}, id="a person without one")
])
def test_what_the_double_reads_back_is_in_the_shape_pagerduty_publishes(
    double: TestClient, route: str, asked: str, query: dict[str, str]
) -> None:
    Scenario() \
        .given(calling(_the_schema)) \
        .when(lambda: double.get(asked, params=query)) \
        .then(_it_is_the_published_answer(route, httpx2.codes.OK))


# The alerts of no incident are not asked: PagerDuty publishes no 404 for that
# read, so there is no published refusal to hold the double's to.
@pytest.mark.contract
@pytest.mark.parametrize(("route", "asked"), [
    pytest.param(INCIDENT, INCIDENT.format(id=NO_SUCH_INCIDENT), id="no incident"),
    pytest.param(NOTES_OF_AN_INCIDENT, NOTES_OF_AN_INCIDENT.format(id=NO_SUCH_INCIDENT),
                 id="the notes of no incident"),
    pytest.param(LOG_OF_AN_INCIDENT, LOG_OF_AN_INCIDENT.format(id=NO_SUCH_INCIDENT),
                 id="the log of no incident"),
    pytest.param(PERSON, PERSON.format(id=NO_SUCH_PERSON), id="nobody")
])
def test_what_is_not_there_is_refused_in_the_shape_pagerduty_publishes(
    double: TestClient, route: str, asked: str
) -> None:
    Scenario() \
        .given(calling(_the_schema)) \
        .when(lambda: double.get(asked)) \
        .then(_it_is_the_published_answer(route, httpx2.codes.NOT_FOUND))


# PagerDuty's words for an incident's acknowledgements, which its schema types
# as a list and no more: "This list will be empty if the `Incident.status` is
# `resolved` or `triggered`."
@pytest.mark.contract
@pytest.mark.parametrize(("incident", "listed"), [
    pytest.param(A_RESOLVED_INCIDENT, 0, id="resolved"),
    pytest.param(A_TRIGGERED_INCIDENT, 0, id="triggered"),
    pytest.param(AN_ACKNOWLEDGED_INCIDENT, len(AN_ACKNOWLEDGED_INCIDENT["acknowledgements"]),
                 id="acknowledged")
])
def test_an_incident_lists_its_acknowledgements_only_while_acknowledged(
    double: TestClient, incident: dict[str, Any], listed: int
) -> None:
    Scenario() \
        .when(lambda: double.get(INCIDENT.format(id=incident["id"])).raise_for_status()
              .json()) \
        .then(_it_lists_acknowledgements(listed))


@cache
def _the_schema() -> PublishedSchema:
    """PagerDuty's schema, read once a run, with what its own words add."""
    return PublishedSchema(
        httpx2.get(THE_SCHEMA, timeout=REQUEST_TIMEOUT_SECONDS).raise_for_status().json(),
        null_where=WHERE_THE_WORDS_SAY_MORE,
        declared_twice=WHERE_THE_SCHEMA_SAYS_TWO
    )


def _it_is_the_published_answer(route: str, status: int) -> Assertion[Any]:
    def assertion(answer: Any) -> bool:
        schema = _the_schema()
        responses = schema.document["paths"][route]["get"]["responses"]

        if answer.status_code != status or str(status) not in responses:
            raise AssertionError(
                f"Expected the double to answer {route} with [{status}], which PagerDuty "
                f"publishes for it, and it answered [{answer.status_code}]; PagerDuty publishes "
                f"{sorted(responses)}."
            )

        published = schema.resolved(responses[str(status)])["content"]["application/json"]
        apart = schema.where_apart(published["schema"], answer.json())

        if apart:
            raise AssertionError(
                f"Expected the double's answer to {route} to be in PagerDuty's shape, and "
                f"{'; '.join(apart)}."
            )

        return True

    return assertion


def _it_lists_acknowledgements(expected: int) -> Assertion[Any]:
    def assertion(answer: Any) -> bool:
        listed = answer["incident"]["acknowledgements"]

        if len(listed) != expected:
            raise AssertionError(
                f"Expected the incident to list [{expected}] acknowledgements, as PagerDuty "
                f"says it does, and it lists [{len(listed)}]: {listed}."
            )

        return True

    return assertion
