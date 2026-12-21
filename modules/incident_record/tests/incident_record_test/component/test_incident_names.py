"""What other tools call an incident, given through the role built over
connections.

Built that way, the role opens nothing until asked, and a name it gives is its
own unit of work: kept once it has answered, and there for a connection other
than the one that gave it.
"""

from __future__ import annotations

import pytest
from argus_testkit import Scenario, calling, the_answer_was
from core.models import NOTIFICATION_KEY, Alert
from incident_record import incident_names_on, incident_names_over
from postgres import connect_from_env

from incident_record_test.framework.builders import a_key, an_incident_created_for
from incident_record_test.framework.opening import connections_never_opened, it_was_built

DONT_CARE_ALERT = Alert(service="kuki-service", alert_name="HighErrorRate")
SOME_KEY = "the-alert-groups-key"
SOME_MONITOR = "Grafana"


@pytest.mark.component
def test_names_over_connections_open_nothing_when_built() -> None:
    Scenario() \
        .when(lambda: incident_names_over(connections_never_opened())) \
        .then(it_was_built())


@pytest.mark.component
def test_a_name_given_over_connections_is_kept_once_it_is_given() -> None:
    # Its own unit of work: read back on a connection that is not the one that
    # gave it, it is there.
    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, DONT_CARE_ALERT)

    Scenario() \
        .given(calling(lambda: incident_names_over(connect_from_env).give(
            incident_id, [a_key(SOME_MONITOR, SOME_KEY)]))) \
        .when(lambda: _the_keys_read_afresh(incident_id)) \
        .then(the_answer_was([SOME_KEY]))


def _the_keys_read_afresh(incident_id: str) -> list[str]:
    with connect_from_env() as conn:
        return incident_names_on(conn).values_for(incident_id, NOTIFICATION_KEY)
