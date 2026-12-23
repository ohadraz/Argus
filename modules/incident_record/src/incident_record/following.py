"""Following the event log: what has been published since a place, and the
place itself, kept in the row that outlives the reader.

Every process that follows the log reads it through these two seams - today
the relay telling the chat platform, whose place is kept as `CHAT_RELAY`. Here
rather than in the relay, because the seams are a fact about the log rather
than about what any one reader does with it, and a second reader would
otherwise reimplement them.

And whether a reader has passed an incident's first line (`has_passed`), which
is asked without following the log at all: a write-up waits on it, so that an
incident over within seconds is not written up before anybody was told of it.

A connection per call rather than one held open. A reader spends almost all of
its life asleep between looks, and a connection held across that is a
transaction-less session pinning a snapshot for nothing - which for a reader is
worse than idle, because a reader holding an old transaction cannot see what
has committed since (`events.get_since`).
"""

from __future__ import annotations

from typing import Final, Protocol

from incident_events import RecordedEvent, UnreadableEvent
from postgres import Connections
from postgres.driver import driver_of

from incident_record.repository import cursors, events

# The relay telling the chat platform, as its place is kept in `event_cursor`.
# Named for the destination rather than for the process, so a second relay to a
# second destination is a second row keeping its own pace - not a second
# deployment fighting over one place. Here rather than with the relay, because
# a reader's name is a fact about the log: a write-up waits on this reader
# (`has_passed`) from a process that must not install the chat platform.
CHAT_RELAY: Final = "chat"


class Backlog(Protocol):
    """What has been published since a place, oldest first and capped.

    A reader's whole view of the log: no incident to ask about, because a
    reader follows everything rather than watching one thing. An event it
    cannot read comes back in its place, as what stopped it.
    """

    def __call__(self, since: int, batch: int, /) -> list[RecordedEvent | UnreadableEvent]: ...


class Place(Protocol):
    """Where a reader got to, kept somewhere that outlives the process.

    Two methods rather than a value passed in and out, because the keeping is
    the point: a reader that returned its new place and trusted its caller to
    store it would lose everything the moment a caller forgot.
    """

    def where(self) -> int: ...

    def move_to(self, seq: int, /) -> None: ...


def events_since(connections: Connections) -> Backlog:
    """The log, read through the repository that owns it.

    A function returning one rather than a function taking both, for the reason
    `publishing.events_into` works that way: what a reader depends on is a
    backlog - a place and a batch - and the database has no business appearing
    in the signature of the thing that decides what to do with what it read.
    """

    def read_since(since: int, batch: int, /) -> list[RecordedEvent | UnreadableEvent]:
        with connections() as work:
            conn = driver_of(work)
            return events.get_since(conn, since, batch)

    return read_since


def place_for(connections: Connections, reader: str) -> Place:
    """Where this reader got to, kept in the row that outlives it."""
    return _AKeptPlace(connections, reader)


def has_passed(connections: Connections, reader: str, incident_id: str) -> bool:
    """Whether `reader` has dealt with the incident's first line.

    A reader moves its place past a line only once it is done with it - said
    it, or recorded that it never will be said - so a place at or past the
    incident's first line means whatever the reader makes of that line is on
    record. One that never kept a place is at the beginning of the log, as
    `cursors.get` reads it, and has passed nothing yet.

    An incident that published nothing has been passed: there is no line for
    a reader to be behind.
    """
    with connections() as work:
        conn = driver_of(work)
        first = events.get_first_seq_of(conn, incident_id)

        if first is None:
            return True

        return cursors.get(conn, reader) >= first


class _AKeptPlace:
    """A place in the log, read and moved through the cursor repository.

    A class rather than two functions because the two halves are one thing: a
    reader that could be asked where it is without being able to move, or the
    other way round, is half a bookmark.
    """

    def __init__(self, connections: Connections, reader: str) -> None:
        self._connections = connections
        self._reader = reader

    def where(self) -> int:
        with self._connections() as work:
            conn = driver_of(work)
            return cursors.get(conn, self._reader)

    def move_to(self, seq: int, /) -> None:
        """Moves the place on, and commits it before the next event is dealt
        with.

        Its own transaction, deliberately: a reader acts and then records that
        it acted, and a place still sitting uncommitted when the next action
        fails is a place that never moved at all.
        """
        with self._connections() as work:
            conn = driver_of(work)
            cursors.advance(conn, self._reader, seq)
