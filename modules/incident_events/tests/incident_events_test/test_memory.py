"""What memory's events refuse to carry."""

from __future__ import annotations

import pytest
from argus_testkit import Scenario, attempting
from core import new_id
from core.models import RecalledIncident
from incident_events import SimilarIncidentsRecalled

from incident_events_test.framework.assertions import it_was_refused


@pytest.mark.unit
def test_a_recall_that_names_no_incident_is_refused() -> None:
    # The event exists to say memory found something, so a recall naming nothing
    # is not a quieter version of it - it is the case the publisher stays silent
    # on. Refused in the type rather than left to that one caller's guard,
    # because the narrator reads the nearest incident off the front of the list:
    # a row read back through `parse_event` with an empty one raises on the
    # incident page and in the postmortem, a long way from whoever wrote it.
    no_incidents_at_all: list[RecalledIncident] = []

    Scenario() \
        .given(no_incidents_at_all) \
        .when(attempting(lambda: SimilarIncidentsRecalled.model_validate({
            "incident_id": new_id(),
            "recalled": no_incidents_at_all
        }))) \
        .then(it_was_refused())
