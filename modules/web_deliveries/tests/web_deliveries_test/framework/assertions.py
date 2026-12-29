"""What an endpoint had to answer, what a sender was asked to read, and where an
incident stands afterwards.
"""

from __future__ import annotations

from http import HTTPStatus as HttpStatus
from typing import Any

import httpx2
from argus_testkit import Assertion
from core.models import IncidentStatus
from incident_record.repository import incidents
from postgres import connect_from_env


def the_response_was(expected: HttpStatus) -> Assertion[httpx2.Response]:
    """The status an endpoint answered with.

    Named for the response rather than for the answer, because `the_answer_was`
    in `argus_testkit` is a value equality and this is not one - it reaches
    into the response for a status and reports the body when it disagrees,
    which is the part that says why.
    """
    def assertion(response: httpx2.Response) -> bool:
        if response.status_code != expected:
            raise AssertionError(
                f"Expected [{expected}], got [{response.status_code}]: {response.text}."
            )

        return True

    return assertion


def it_was_handed_nothing(sender: Any) -> Assertion[httpx2.Response]:
    """That a stand-in for whoever sends deliveries, a chat platform or a
    sender of pushes, was asked to read none."""
    def assertion(_response: httpx2.Response) -> bool:
        handed = sender.parse_delivery.call_args_list

        if handed:
            raise AssertionError(
                f"Expected the sender's adapter to be handed no delivery, got {handed}."
            )

        return True

    return assertion


def the_incident_is(incident_id: str, status: IncidentStatus) -> Assertion[object]:
    """The incident stands at `status` in the record, whatever the endpoint that
    was asked to move it answered."""
    def assertion(_response: object) -> bool:
        with connect_from_env() as conn:
            incident = incidents.get(conn, incident_id)

        if incident is None:
            raise AssertionError(f"No incident found with id [{incident_id}].")

        if incident.status != status:
            raise AssertionError(
                f"Expected status [{status!r}], got [{incident.status!r}]."
            )

        return True

    return assertion
