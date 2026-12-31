from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from core import UuidStr
from core.models import Alert, IncidentStatus, Lifespan
from core.stored import Unreadable
from pydantic import BaseModel, Field


class IncidentStanding(BaseModel):
    """Which incident it is, where it stands, and when it was going on - what
    the doors matching a delivery to an incident decide by, and whoever asks
    whether an incident has ended, and nothing they do not read.

    Apart from the whole incident, so a lookup that decides only by these
    reads no stored alert: an incident whose alert cannot be read then stops
    no later delivery from finding the incident it is about, and its ending
    is still known.
    """

    id: UuidStr
    status: IncidentStatus
    created_at: datetime
    # Absent while the incident is still being worked, which is a state it
    # spends most of its life in and `fixing` keeps it in despite reading like
    # an ending.
    ended_at: datetime | None

    @property
    def lifespan(self) -> Lifespan:
        """From the moment Argus heard of the incident to the moment it ended,
        or to now while it is still being worked."""
        return Lifespan(began_at=self.created_at, ended_at=self.ended_at)


class Incident(IncidentStanding):
    """An incident whole: where it stands, and the alert it was opened for."""

    alert: Alert
    # The trace the alert arrived in, as the propagator wrote it, which every
    # walk of the incident continues. Empty for one started outside any trace.
    trace_context: dict[str, str] = Field(default_factory=dict)


@dataclass(frozen=True)
class KeptAlert:
    """Which alert of another rule is kept, and with which incident."""

    id: str
    incident_id: str


@dataclass(frozen=True)
class JoinedAlert:
    """An alert of another rule that joined an incident, as it is kept until the
    incident's run settles.

    `alert` is the rule's newest, which arrived at `received_at`, or what stopped it being
    read. The rule is known either way.
    """

    id: str
    rule: str
    received_at: datetime
    alert: Alert | Unreadable


class CurrentIncidentUnreadable(Exception):
    """The incident a live view opens on is there, and its record - its row, or
    a line of its account - cannot be read.

    Told apart from every other failure of that read, such as a database that
    does not answer: this one is about a single incident, and a page can say so
    and go on.
    """

    def __init__(self, incident_id: str) -> None:
        super().__init__(f"the record of incident {incident_id} cannot be read")
        self.incident_id = incident_id


@dataclass(frozen=True)
class HistoryPage:
    """Some of the incidents there have been, newest first, and where the older
    ones go on from."""

    incidents: list[Incident]
    # The incident to ask for those `before`, or `None` where none is older. The
    # last one read, which is not always the last of `incidents`: one that cannot
    # be read is passed over, and the pages go on from it all the same.
    older: str | None
