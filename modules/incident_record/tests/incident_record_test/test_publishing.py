"""The first line of an incident's story.

The moment Argus has the alert and has looked at nothing yet. An account that
opens on the Investigator already working starts mid-sentence: the reader never
sees the thing that set it off.
"""

from __future__ import annotations

from typing import cast
from unittest.mock import create_autospec

import psycopg
import pytest
from argus_testkit import Assertion, Scenario, all_of, calling
from core import utc_now
from core.models import Alert
from incident_events import AlertAcknowledged, IncidentEvent
from incident_record.publishing import acknowledge_alert

SOME_INCIDENT_ID = "some-incident"


@pytest.mark.unit
def test_receiving_the_alert_is_the_first_line_of_the_incidents_story() -> None:
    published: list[IncidentEvent] = []
    some_alert = Alert(service="io-shop", alert_name="HighErrorRate")

    Scenario() \
        .given(
            calling(lambda: acknowledge_alert(_a_connection(),
                                              SOME_INCIDENT_ID,
                                              some_alert,
                                              lambda _conn: published.append,
                                              at=utc_now()))
        ) \
        .when(lambda: published) \
        .then(all_of(_exactly_one_event_was_published(),
                     _the_acknowledgement_is_about(SOME_INCIDENT_ID, some_alert)))


def _exactly_one_event_was_published() -> Assertion[list[IncidentEvent]]:
    def assertion(published: list[IncidentEvent]) -> bool:
        if len(published) != 1:
            raise AssertionError(
                f"Expected one event, got {len(published)}: {published}"
            )

        return True

    return assertion


def _the_acknowledgement_is_about(incident_id: str,
                                  alert: Alert) -> Assertion[list[IncidentEvent]]:
    def assertion(published: list[IncidentEvent]) -> bool:
        acknowledged = published[0]
        if not isinstance(acknowledged, AlertAcknowledged):
            raise AssertionError(
                f"Expected an AlertAcknowledged, got {type(acknowledged).__name__}"
            )

        if (acknowledged.incident_id, acknowledged.alert) != (incident_id, alert):
            raise AssertionError(
                f"Expected an acknowledgement of {alert} on [{incident_id}], got "
                f"{acknowledged.alert} on [{acknowledged.incident_id}]."
            )

        return True

    return assertion


def _a_connection() -> psycopg.Connection:
    """A connection that holds a savepoint open and writes nothing.

    The acknowledgement is published beside the row it belongs to, so it takes
    the connection that row was written on - and what this case is about is the
    sentence, not the transaction it commits in.
    """
    return cast(psycopg.Connection, create_autospec(psycopg.Connection, instance=True))
