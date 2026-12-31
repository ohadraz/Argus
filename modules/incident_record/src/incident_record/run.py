"""One walk of an incident as the queue holds it, and the refusal of a second
change on it while its first is still being made."""

from __future__ import annotations

from datetime import datetime

from core import UuidStr
from postgres import RunState
from pydantic import BaseModel


class Run(BaseModel):
    """One walk of the graph, as the queue holds it.

    `incident_id` rather than the incident: a worker needs the thread to invoke
    the graph on, and reading the incident is the graph's own business. The
    alert is already on the incident row, so carrying a copy here would be a
    second version of it to keep in step.

    `epoch` is which claim of the run this is: every claim moves it on, so a
    holder whose run was taken back holds an epoch the row no longer has.

    `failure_reason` is why its walk failed, kept before anything the walk
    changed is put back: on a run not settled yet, the walk is over and the
    putting back is not known to be.

    `retries` is how many times the run was requeued to be tried again, and
    `not_before` when it may next be taken - see `RunQueue.try_again_later`.

    `handed_back` is how many times a claim gave the run back with nothing wrong: its
    worker was told to stop (`RunQueue.hand_back`), or the incident is over and a rule that
    joined it has time left to stop firing (`RunQueue.wait_before_settling`).
    """

    id: UuidStr
    incident_id: UuidStr
    state: RunState
    claimed_by: str | None
    leased_until: datetime | None
    epoch: int
    failure_reason: str | None
    created_at: datetime
    retries: int
    not_before: datetime | None
    handed_back: int

    @property
    def taken_back(self) -> int:
        """How many earlier claims of this run ended with nothing settled: the
        worker died, or could not write how the run ended.

        Worked out, since the row holds it already. Every claim moves `epoch` on,
        this one included, and every one that asked for a later try, or gave the
        run back with nothing wrong, moved that count on as well. A settled run is
        never claimed again.
        """
        return self.epoch - 1 - self.retries - self.handed_back


class Waiting(BaseModel):
    """An incident no worker has taken up, and since when it has been in line."""

    incident_id: UuidStr
    since: datetime


class ChangeInFlight(Exception):
    """A run another change is already being made for, so this one is not.

    Raised rather than waited out. The one thing that asks for a second change
    on a run while its first is still being made is the first asked again - a
    tool call whose connection gave out while the tier was still making it -
    and waiting would have it made twice, once the first was done: a second
    rollback, one more revision back.
    """
