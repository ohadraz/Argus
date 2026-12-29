"""Keeping a walk whose run was taken back from acting as though it still held it.

A lease says when a worker may be presumed gone, and nothing stops a worker that
was only paused from carrying on once it wakes. Each claim of a run moves the
run's epoch on, so whatever that worker does after the run was taken back
carries an epoch the run no longer has - and what learns so says it here.

The database is what learns it. A worker's connection says which run and epoch
it writes for - its fence - and every table but the run's own refuses a write
whose run has since moved on, share-locking the run's row for the rest of the
transaction, so the run cannot be taken back under a write still being made. A
worker's connection that names no run is refused too: a walk writing for no run
is a worker that forgot to fence, and a fence nobody is made to put up is one a
stale walk gets round. Anything else - the web process, the relay, the schema
job - walks no run, and writes as it always did.

What a claim is and what holds one are the kernel's, here; saying one on a
connection is the database's, in `postgres.fencing`.
"""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass


class RunLost(BaseException):
    """The run this process was walking is no longer its own.

    A newer claim holds it: the lease ran out while this process was paused,
    and another worker took the run back. Whatever this process does after
    learning so is a second walk of an incident somebody else is walking, so
    the one answer is to stop - nothing settled, nothing escalated, nothing put
    back.

    A `BaseException`, so that no handler of a failure takes it for one: what
    survives a failed read, a refused action or a line it could not write lets
    this by, and it arrives at the worker, the one place that answers it.
    """


@dataclass(frozen=True)
class Fence:
    """Which claim of which run a connection writes for, or a call to the
    write tier changes the world for."""

    run_id: str
    epoch: int

    def spoken(self) -> str:
        """This claim as it is said to another party: `<run id>:<epoch>`.

        Said on a worker's connections and in its calls to the write tier, and
        heard back by the database and by the tier - so one spelling, here.
        """
        return f"{self.run_id}:{self.epoch}"

    @staticmethod
    def heard(spoken: str) -> Fence | None:
        """The claim `spoken` names, or `None` where it names none.

        `None` rather than raised, because what is heard is whatever a caller
        sent, and a caller that sent something else named no run - which is the
        hearer's to refuse, not a run to be made up for it.
        """
        run_id, _, epoch = spoken.rpartition(":")

        # ASCII digits alone: they are what `spoken` writes and the database
        # reads, and `isdigit` alone passes a "²" that `int` then refuses.
        if not run_id or not (epoch.isascii() and epoch.isdigit()):
            return None

        return Fence(run_id=run_id, epoch=int(epoch))


class Holding:
    """The run this process is walking, as the claim it holds - or none, between
    runs - with what sits beside the claim for as long as it is held: the
    incident the run walks, whether it is the run's last try, and the action a
    change is being made for.

    One per process rather than per thread: a walk is one run at a time, and its
    writes are made from threads it never sees - a checkpoint LangGraph saves in
    the background is as much the run's as a node's own.
    """

    def __init__(self) -> None:
        self._held: Fence | None = None
        self._incident_id: str | None = None
        self._last_try = False
        self._acting_for: str | None = None

    def current(self) -> Fence | None:
        """The claim held now, or `None`."""
        return self._held

    def current_incident(self) -> str | None:
        """The incident the run held now walks, by its id, or `None` between
        runs."""
        return self._incident_id

    def on_its_last_try(self) -> bool:
        """Whether the claim held now is its run's last try - `False` between
        runs.

        Beside the claim because it is a fact about the claim: a run that fails
        for want of a model or a database now, or of a release that can read a
        row, is tried again unless this is its last try, and what is written on
        the last one has no later one to wait for."""
        return self._held is not None and self._last_try

    @contextmanager
    def of(self,
           held: Fence,
           *,
           incident_id: str,
           last_try: bool = False) -> Generator[None]:
        """`held` for as long as the block runs, and nothing after - however it
        ends; and the incident its run walks, and whether it is that run's last
        try (`last_try`), the same way.

        `incident_id` has no default: a run held without it would be walked with
        none of its calls to a tool server logged (`core.replay.Receipts`), and
        nothing would say so.
        """
        self._held = held
        self._incident_id = incident_id
        self._last_try = last_try

        try:
            yield
        finally:
            self._held = None
            self._incident_id = None
            self._last_try = False

    def current_action(self) -> str | None:
        """The action a change is being made for now, by its row's id, or `None`."""
        return self._acting_for

    @contextmanager
    def acting_for(self, action_id: str) -> Generator[None]:
        """`action_id` as the action changes are made for while the block runs,
        and none after - however it ends.

        Beside the run rather than inside it: a walk holds its run throughout,
        and takes one action at a time within it. The write tier marks what it
        writes with this, so that whoever reads the platform afterwards can tell
        which action a change was.
        """
        self._acting_for = action_id

        try:
            yield
        finally:
            self._acting_for = None
