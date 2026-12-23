"""What every event carries, whatever it is about.

Internal to `incident_events`: each context's events are built on it, and a
caller names the events, never the base.
"""

from __future__ import annotations

from datetime import datetime
from typing import ClassVar

from core import UuidStr, new_id, utc_now
from pydantic import BaseModel, Field


class Event(BaseModel):
    """What every event carries, whatever it is about.

    `at` is the moment of the thing that happened, because a narration ordered
    by when rows reached the database is a narration of the database's day
    rather than the incident's. Taken here by default, which is that moment for
    everything Argus does itself; an event reporting something another party
    stamped - a message, written when its platform says - is handed that
    moment instead.

    `MAY_RULE_OUT` is whether a line said from an event of this kind may be
    what a document rests a rule-out on, declared by every kind: a write-up
    saying a cause was ruled out on lines that rule nothing out - the metrics
    read, the onset - has said nothing, and is dropped. False here, so a kind
    added later supports no rule-out until it says it may. A class fact rather
    than a field, so no event's row, dump or schema carries it. Readers ask
    `may_rule_out`, the line's own answer; `MAY_RULE_OUT` is what a kind says
    without its line.
    """

    MAY_RULE_OUT: ClassVar[bool] = False

    id: UuidStr = Field(default_factory=new_id)
    incident_id: UuidStr
    at: datetime = Field(default_factory=utc_now)

    @property
    def may_rule_out(self) -> bool:
        """Whether a line said from this event may be what a rule-out rests on -
        its kind's `MAY_RULE_OUT`, unless the kind says it depends on more."""
        return self.MAY_RULE_OUT
