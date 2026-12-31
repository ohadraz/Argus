"""The events an incident produced, as a human would be told them, an incident
written up, and a destination that remembers being told with a relay that says
everything to it."""

from __future__ import annotations

from unittest.mock import create_autospec

import psycopg
from chat_platform import ChatPlatformWrites, Link
from communication.offers import OfferFacts
from communication.policy import Register
from communication.relaying import Destination, Outcome, Relay
from core import utc_now
from core.models import Alert, IncidentStatus
from incident_events import ActionTaken, IncidentEvent, OnsetDetected, StatusChanged
from incident_record import Backlog, Place
from incident_record.repository import incidents, postmortems, synopses
from investigation_contract import ChannelReading
from narration import NarrationLine
from postmortem_contract import ExecutiveSynopsisDocument, PostmortemDocument

# Nothing a case asserts reads any of these.
DONT_CARE_ALERT = Alert(service="io-shop", alert_name="HighErrorRate")
DONT_CARE_PROSE = "dont care"
DONT_CARE_OVERVIEW = "dont care what the overview says"


def three_steps_of(incident_id: str) -> list[IncidentEvent]:
    """An incident's onset, the action taken for it, and where it ended.

    Three things a human is meant to hear, so that what these tests measure is
    the reading, the order and the place rather than the policy. Three rather
    than one because the questions worth asking of a relay - did it keep the
    order, did it stop where it said it stopped - cannot be asked of a single
    event.
    """
    return [
        OnsetDetected(incident_id=incident_id, onset="2026-08-30T10:03:00Z"),
        ActionTaken(
            incident_id=incident_id,
            hypothesis_id=None,
            action_type="revert-feature-flag",
            subject="monthly-spend-feature",
            enabled=False,
            candidate_number=None
        ),
        StatusChanged(incident_id=incident_id, to_status=IncidentStatus.RESOLVED, reported=None)
    ]


def an_incident_with_a_synopsis(conn: psycopg.Connection,
                                overview: str = DONT_CARE_OVERVIEW) -> str:
    """An incident with its postmortem and the synopsis written from it, as the
    walk leaves them before it publishes that the synopsis was written."""
    incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
    postmortems.record(conn, incident_id, _a_postmortem(), at=utc_now())
    synopses.record(conn, incident_id,
                    ExecutiveSynopsisDocument(overview=overview, withheld_because=None,
                                              cost_by_title=[]),
                    at=utc_now())
    conn.commit()

    return incident_id


def _a_postmortem() -> PostmortemDocument:
    """A postmortem with nothing measured - all a synopsis needs to be read."""
    return PostmortemDocument(
        root_cause=DONT_CARE_PROSE,
        executive_summary=DONT_CARE_PROSE,
        customer_loss_estimate=None,
        estimate_currency=None,
        engineer_minutes=None,
        responders=None,
        responder_titles=[],
        tokens_spent=None,
        assumptions=[],
        pull_request=None,
        deploys_reading=ChannelReading.READ,
        flags_reading=ChannelReading.READ,
        logs_reading=ChannelReading.READ
    )


def a_relay_saying_everything_to(destination: Destination,
                                 *,
                                 backlog: Backlog,
                                 place: Place) -> Relay:
    """A relay whose every line goes to `destination`, which posts nowhere - so
    the chat platform it is handed is one nobody asks anything of."""
    return Relay(backlog=backlog, place=place,
                 chat=create_autospec(ChatPlatformWrites, instance=True),
                 saying_through=lambda _: destination)


class ADestination:
    """A destination that remembers what it was told, and can refuse.

    Hand-written rather than a mock because every test of the relay asks the
    same three questions - what was said, how loudly, and in what order - and a
    recorder answers them in the language of the subject rather than in call
    tuples.
    """

    def __init__(self,
                 gives_up_after: int | None = None,
                 gives_up_with: Outcome = Outcome.NOT_NOW) -> None:
        self.told: list[tuple[str, NarrationLine, Register]] = []
        self._gives_up_after = gives_up_after
        self._gives_up_with = gives_up_with

    def __call__(self,
                 incident_id: str,
                 line: NarrationLine,
                 offers: OfferFacts,
                 register: Register,
                 link: Link | None, /) -> Outcome:
        if (self._gives_up_after is not None
                and len(self.told) >= self._gives_up_after):
            return self._gives_up_with

        self.told.append((incident_id, line, register))

        return Outcome.SAID


def a_destination_that_takes_everything() -> ADestination:
    return ADestination()


def a_destination_that_cannot_say_more_now(landed: int) -> ADestination:
    return ADestination(gives_up_after=landed, gives_up_with=Outcome.NOT_NOW)


def a_destination_that_will_never_say_more(landed: int) -> ADestination:
    return ADestination(gives_up_after=landed, gives_up_with=Outcome.NEVER)
