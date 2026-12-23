"""What every repository here does with a row it was answered with.

A statement that always answers with a row is held to it. An `INSERT ...
RETURNING`, an aggregate, a row just written read back: each answers with a row
whatever the table holds, and psycopg types every fetch as possibly none. Said
once here rather than asserted at each, since an `assert` is gone under
`python -O` and a `None` passed on fails later, saying nothing of why.

And a row that cannot be read is said to be one, by whichever reader raises
rather than passing it over.

And where an incident stands is read from its row one way, whichever table's
lookup found the incident.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from core import said_with_its_type
from core.models import IncidentStatus
from core.stored import RowUnreadable, the_word

from incident_record.incident import IncidentStanding


class RowNotReturned(Exception):
    """A statement that always answers with a row answered with none."""


def the_row_returned[T](row: T | None) -> T:
    """`row`, raising `RowNotReturned` where it is `None`."""
    if row is None:
        raise RowNotReturned("a statement that always answers with a row answered with none")

    return row


def the_status_held(row: dict[str, Any]) -> IncidentStatus:
    """The status an incident's row holds, raising `NewerShape` at one this
    reader does not know."""
    return the_word(IncidentStatus, row["status"], "an incident's [status]")


def where_it_stands(row: dict[str, Any]) -> IncidentStanding:
    """Where the incident of a row stands, from its id, its status and when it
    began and ended - raising `NewerShape` at a status this reader does not
    know."""
    with reading_what_was_stored():
        return IncidentStanding.model_validate({**row, "status": the_status_held(row)})


@contextmanager
def reading_what_was_stored() -> Iterator[None]:
    """Raises `RowUnreadable` from whatever stops the block reading rows it
    already holds - and `NewerShape`, which is one, as it stands.

    Around the reading alone, never the statement that fetched the rows: a
    database that does not answer is no unreadable row, and is raised as itself.

    Any failure, not a list of them: bringing a row up runs steps written for
    whatever an older release stored, and what one of them raises over a row
    it was not written for is not known in advance.
    """
    try:
        yield
    except RowUnreadable:
        raise
    except Exception as failure:
        raise RowUnreadable(said_with_its_type(failure)) from failure
